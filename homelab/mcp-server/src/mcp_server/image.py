# SPDX-License-Identifier: MIT
"""Image generation, editing, and serving tools for mcp-server."""

import asyncio
import base64
import contextlib
import io
import json
import pathlib
from typing import Annotated, Any, cast, Final
import uuid

import httpx
from mcp.server import mcpserver
import openai
from PIL import Image as PilImage
import pydantic
from starlette import requests
from starlette import responses

from mcp_server import models
from mcp_server import net

_MAX_JOBS: Final[int] = 4
_MAX_IMAGE_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_INLINE_IMAGE_BYTES: Final[int] = 700 * 1024

ImagePrompt = Annotated[
    str,
    pydantic.Field(
        description=(
            "Visual description covering background/scene, subject, "
            "key details, style, and composition."
        )
    ),
]
EditPrompt = Annotated[
    str,
    pydantic.Field(
        description=(
            "Editing instruction specifying what to change and what to "
            "preserve from the source image."
        )
    ),
]
NegativePrompt = Annotated[
    str,
    pydantic.Field(
        description="Visual elements or subjects to exclude or remove."
    ),
]
EditStrength = Annotated[
    float,
    pydantic.Field(
        ge=0.0,
        le=1.0,
        description="Denoising strength between 0.0 and 1.0.",
    ),
]
JobId = Annotated[
    str,
    pydantic.Field(
        description="Identifier of an image job (for status checking)."
    ),
]
ImageSource = Annotated[
    str,
    pydantic.Field(
        description=(
            "Source image: an HTTP/HTTPS URL or a completed image job ID."
        )
    ),
]
WaitSeconds = Annotated[
    float,
    pydantic.Field(
        ge=0.0,
        le=30.0,
        description="Maximum seconds to wait for job completion.",
    ),
]
Seed = Annotated[
    int,
    pydantic.Field(
        ge=0,
        description="Optional random seed for reproducible generation.",
    ),
]


def _create_job(
    jobs: dict[str, models.ImageJob],
    job_id: str,
) -> models.ImageJob:
    if len(jobs) >= _MAX_JOBS:
        finished = {models.JobState.COMPLETED, models.JobState.FAILED}
        evictable = (
            existing_id
            for existing_id, existing_job in jobs.items()
            if existing_job.status in finished
        )
        evictable_id = next(evictable, None)
        if evictable_id is None:
            raise RuntimeError("Server is busy.")
        jobs.pop(evictable_id)
    job = models.ImageJob(job_id=job_id)
    jobs[job_id] = job
    return job


def _combine_prompt(user_val: str, default_val: str) -> str:
    stripped = user_val.strip()
    if stripped and default_val:
        return f"{stripped}, {default_val}"
    return stripped or default_val


def _snap_dim(value: int, scale: float) -> int:
    return max(round(value / scale / 8) * 8, 8)


def _with_extra_args(
    prompt: str,
    *,
    negative_prompt: str = "",
    strength: float | None = None,
    seed: int | None = None,
    hires: models.HiresOptions | None = None,
) -> str:
    extra: dict[str, pydantic.JsonValue] = {}
    if negative_prompt:
        extra["negative_prompt"] = negative_prompt
    if strength is not None:
        extra["strength"] = strength
    if seed is not None:
        extra["seed"] = seed
    if hires is not None:
        extra["enable_hr"] = True
        if hires.scale is not None:
            extra["hr_scale"] = hires.scale
        if hires.hr_steps is not None:
            extra["hr_steps"] = hires.hr_steps
        if hires.denoising_strength is not None:
            extra["denoising_strength"] = hires.denoising_strength
        if hires.upscaler is not None:
            extra["hr_upscaler"] = hires.upscaler
    if not extra:
        return prompt
    return (
        f"{prompt} <sd_cpp_extra_args>{json.dumps(extra)}</sd_cpp_extra_args>"
    )


def _format_prompt(
    state: models.AppState,
    prompt: str,
    *,
    negative_prompt: str,
    strength: float | None = None,
    seed: int | None = None,
    hires: models.HiresOptions | None = None,
) -> str:
    pos = _combine_prompt(prompt, state.default_positive_prompt)
    neg = _combine_prompt(negative_prompt, state.default_negative_prompt)
    return _with_extra_args(
        pos,
        negative_prompt=neg,
        strength=strength,
        seed=seed,
        hires=hires,
    )


async def _write_image(
    image_dir: pathlib.Path,
    job_id: str,
    image_bytes: bytes,
) -> None:
    output_path = net.artifact_path(image_dir, job_id, "png")
    if output_path is None:
        raise ValueError(f"Invalid job ID: {job_id}")
    await asyncio.to_thread(output_path.write_bytes, image_bytes)


def _decode_image_response(response: object) -> bytes:
    data = getattr(response, "data", None)
    if not data or not data[0].b64_json:
        raise ValueError("Missing image data in response.")
    return base64.b64decode(data[0].b64_json)


async def _generate_image_bytes(
    state: models.AppState,
    prompt: str,
    size: str,
) -> bytes:
    response = await state.image_client.images.generate(
        prompt=prompt,
        size=cast("Any", size),
        response_format="b64_json",
    )
    return _decode_image_response(response)


async def _run_generation(
    job: models.ImageJob,
    state: models.AppState,
    prompt: str,
    size: str,
) -> None:
    job.status = models.JobState.PROCESSING
    try:
        image_bytes = await _generate_image_bytes(state, prompt, size)
        await _write_image(state.image_dir, job.job_id, image_bytes)
        job.status = models.JobState.COMPLETED
    except (OSError, httpx.HTTPError, openai.OpenAIError, ValueError) as error:
        job.status = models.JobState.FAILED
        job.error = str(error)
    finally:
        if job.status != models.JobState.COMPLETED:
            job.status = models.JobState.FAILED
            if not job.error:
                job.error = "Job failed unexpectedly."
        job.event.set()


async def _resolve_input(
    state: models.AppState,
    source: str,
) -> bytes:
    if source.startswith(("http://", "https://")):
        body, _, _, _ = await net.fetch_limited(
            state.http_client, source, max_bytes=_MAX_IMAGE_BYTES
        )
        return body

    source_job = state.jobs.get(source)
    if (
        source_job is not None
        and source_job.status != models.JobState.COMPLETED
    ):
        raise ValueError(f"Job {source} is not completed.")
    source_path = net.artifact_path(state.image_dir, source, "png")
    if source_path is None or not source_path.is_file():
        raise ValueError(f"Job {source} not found.")
    return await asyncio.to_thread(source_path.read_bytes)


async def _run_edit(
    job: models.ImageJob,
    state: models.AppState,
    prompt: str,
    size: str,
    source: str,
) -> None:
    job.status = models.JobState.PROCESSING
    try:
        source_bytes = await _resolve_input(state, source)
        response = await state.image_client.images.edit(
            image=source_bytes,
            prompt=prompt,
            size=cast("Any", size),
            response_format="b64_json",
        )
        await _write_image(
            state.image_dir,
            job.job_id,
            _decode_image_response(response),
        )
        job.status = models.JobState.COMPLETED
    except (OSError, httpx.HTTPError, openai.OpenAIError, ValueError) as error:
        job.status = models.JobState.FAILED
        job.error = str(error)
    finally:
        if job.status != models.JobState.COMPLETED:
            job.status = models.JobState.FAILED
            if not job.error:
                job.error = "Job failed unexpectedly."
        job.event.set()


async def _settle(job: models.ImageJob, wait_seconds: float) -> None:
    if wait_seconds > 0 and job.status in {
        models.JobState.PENDING,
        models.JobState.PROCESSING,
    }:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(job.event.wait(), timeout=wait_seconds)


def _register_jobs(server: models.AppServer) -> None:
    @server.tool()
    async def start_image_generation(
        prompt: ImagePrompt,
        *,
        negative_prompt: NegativePrompt = "",
        width: models.ImageDimension = 1024,
        height: models.ImageDimension = 1024,
        seed: Seed | None = None,
        hires: models.HiresOptions | None = None,
    ) -> models.JobStatus:
        """Start an asynchronous image generation job."""
        state = server.state
        await asyncio.sleep(0)
        job_id = uuid.uuid4().hex
        job = _create_job(state.jobs, job_id)
        gen_width, gen_height = width, height
        if hires is not None and hires.scale is not None:
            gen_width = _snap_dim(width, hires.scale)
            gen_height = _snap_dim(height, hires.scale)
        formatted = _format_prompt(
            state,
            prompt,
            negative_prompt=negative_prompt,
            seed=seed,
            hires=hires,
        )
        task = asyncio.create_task(
            _run_generation(job, state, formatted, f"{gen_width}x{gen_height}")
        )
        state.running_tasks.add(task)
        task.add_done_callback(state.running_tasks.discard)
        return models.JobStatus(job_id=job_id, status=job.status)

    @server.tool()
    async def start_image_edit(  # ruff: ignore[too-many-arguments] - MCP tool flat parameters
        prompt: EditPrompt,
        source: ImageSource,
        *,
        negative_prompt: NegativePrompt = "",
        strength: EditStrength | None = None,
        width: models.ImageDimension = 1024,
        height: models.ImageDimension = 1024,
        seed: Seed | None = None,
    ) -> models.JobStatus:
        """Start an asynchronous image editing job from a job ID or URL."""
        state = server.state
        await asyncio.sleep(0)
        new_job_id = uuid.uuid4().hex
        job = _create_job(state.jobs, new_job_id)
        formatted = _format_prompt(
            state,
            prompt,
            negative_prompt=negative_prompt,
            strength=strength,
            seed=seed,
        )
        task = asyncio.create_task(
            _run_edit(
                job,
                state,
                formatted,
                f"{width}x{height}",
                source,
            )
        )
        state.running_tasks.add(task)
        task.add_done_callback(state.running_tasks.discard)
        return models.JobStatus(job_id=new_job_id, status=job.status)


def _encode_inline_image(image_path: pathlib.Path) -> mcpserver.Image:
    raw_bytes = image_path.read_bytes()
    if len(raw_bytes) <= _MAX_INLINE_IMAGE_BYTES:
        return mcpserver.Image(data=raw_bytes, format="png")

    with PilImage.open(io.BytesIO(raw_bytes)) as img:
        rgb = img.convert("RGB")
        for scale in (1.0, 0.75, 0.5, 0.35):
            candidate = rgb
            if scale < 1.0:
                size = (
                    max(1, int(rgb.width * scale)),
                    max(1, int(rgb.height * scale)),
                )
                candidate = rgb.resize(size, PilImage.Resampling.LANCZOS)
            for quality in (85, 70, 55):
                buf = io.BytesIO()
                candidate.save(
                    buf, format="JPEG", quality=quality, optimize=True
                )
                encoded = buf.getvalue()
                if len(encoded) <= _MAX_INLINE_IMAGE_BYTES:
                    return mcpserver.Image(data=encoded, format="jpeg")
    return mcpserver.Image(data=encoded, format="jpeg")


def _register_retrieval(server: models.AppServer) -> None:
    @server.tool()
    async def get_image_url(
        job_id: JobId,
        wait_seconds: WaitSeconds = 0.0,
        ctx: mcpserver.Context[models.AppState] | None = None,
    ) -> models.JobStatus:
        """Return an image job's status and full-resolution PNG URL."""
        state = server.state
        headers = ctx.headers if ctx else None
        base_url = net.resolve_base_url(
            headers, state.allowed_hosts, state.public_url
        )
        job = state.jobs.get(job_id)
        if job is None:
            persisted = net.artifact_path(state.image_dir, job_id, "png")
            if persisted is not None and persisted.is_file():
                return models.JobStatus(
                    job_id=job_id,
                    status=models.JobState.COMPLETED,
                    image_url=f"{base_url}/images/{job_id}.png",
                )
            return models.JobStatus(
                job_id=job_id,
                status=models.JobState.FAILED,
                error=f"Job {job_id} not found.",
            )

        await _settle(job, wait_seconds)
        image_url = (
            f"{base_url}/images/{job_id}.png"
            if job.status == models.JobState.COMPLETED
            else None
        )
        return models.JobStatus(
            job_id=job_id,
            status=job.status,
            image_url=image_url,
            error=job.error,
        )

    @server.tool()
    async def get_image_result(
        job_id: JobId,
        wait_seconds: WaitSeconds = 0.0,
    ) -> mcpserver.Image | models.JobStatus:
        """Return a compressed preview image, or the job status.

        The preview is meant for visual inspection.
        """
        state = server.state
        if job := state.jobs.get(job_id):
            await _settle(job, wait_seconds)
            if job.status != models.JobState.COMPLETED:
                return models.JobStatus(
                    job_id=job_id,
                    status=job.status,
                    error=job.error,
                )
        image_path = net.artifact_path(state.image_dir, job_id, "png")
        if image_path is None or not image_path.is_file():
            return models.JobStatus(
                job_id=job_id,
                status=models.JobState.FAILED,
                error=f"Job {job_id} not found.",
            )
        return await asyncio.to_thread(_encode_inline_image, image_path)


def _register_routes(server: models.AppServer) -> None:
    @server.custom_route("/images/{filename}", methods=["GET"])
    async def serve_image(request: requests.Request) -> responses.Response:
        """Serve a completed job image as a PNG response."""
        await asyncio.sleep(0)
        filename = str(request.path_params.get("filename", ""))
        if not filename.endswith(".png"):
            return responses.Response(
                content="Image not found.",
                status_code=404,
                media_type="text/plain",
            )
        job_id = filename.removesuffix(".png")
        image_path = net.artifact_path(server.state.image_dir, job_id, "png")
        if image_path is not None and image_path.is_file():
            return responses.FileResponse(image_path, media_type="image/png")
        return responses.Response(
            content="Image not found.",
            status_code=404,
            media_type="text/plain",
        )


def register(server: models.AppServer) -> None:
    """Register all image tools and HTTP routes on server."""
    _register_jobs(server)
    _register_retrieval(server)
    _register_routes(server)
