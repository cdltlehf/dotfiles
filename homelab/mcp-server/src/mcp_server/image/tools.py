# SPDX-License-Identifier: MIT
"""Image generation, editing, and serving tools for mcp-server."""

import asyncio
import base64
import io
import pathlib
from typing import Annotated, Any, cast, Final
import uuid

import httpx
from mcp.server import mcpserver
import openai
from PIL import Image as PilImage
import pydantic

from mcp_server import models
from mcp_server.image import sd_cpp
from mcp_server.media import jobs
from mcp_server.media import net

_MAX_IMAGE_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_INLINE_IMAGE_BYTES: Final[int] = 700 * 1024

ImagePrompt = Annotated[
    str,
    pydantic.Field(
        description=(
            "Visual description covering background/scene, subject, "
            "key details, style, and composition."
        ),
    ),
]
EditPrompt = Annotated[
    str,
    pydantic.Field(
        description=(
            "Editing instruction specifying what to change and what to "
            "preserve from the source image."
        ),
    ),
]
NegativePrompt = Annotated[
    str,
    pydantic.Field(
        description="Visual elements or subjects to exclude or remove.",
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
ImageSource = Annotated[
    str,
    pydantic.Field(
        description=(
            "Source image: an HTTP/HTTPS URL or a completed image job ID."
        ),
    ),
]
Seed = Annotated[
    int,
    pydantic.Field(
        ge=0,
        description="Optional random seed for reproducible generation.",
    ),
]


def _combine_prompt(user_val: str, default_val: str) -> str:
    stripped = user_val.strip()
    if stripped and default_val:
        return f"{stripped}, {default_val}"
    return stripped or default_val


def _append_loras(
    prompt: str,
    loras: list[models.LoraOption] | None,
) -> str:
    if not loras:
        return prompt
    tags = ", ".join(f"<lora:{lora.name}:{lora.weight}>" for lora in loras)
    return f"{prompt}, {tags}" if prompt else tags


def _format_prompt(
    image: models.ImageState,
    prompt: str,
    *,
    negative_prompt: str,
    strength: float | None = None,
    seed: int | None = None,
    loras: list[models.LoraOption] | None = None,
) -> str:
    pos = _append_loras(
        _combine_prompt(prompt, image.default_positive_prompt),
        loras,
    )
    neg = _combine_prompt(negative_prompt, image.default_negative_prompt)
    return sd_cpp.with_extra_args(
        pos,
        negative_prompt=neg,
        strength=strength,
        seed=seed,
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
    image: models.ImageState,
    http_client: httpx.AsyncClient,
    spec: sd_cpp.HiresRequest | tuple[str, str],
) -> bytes:
    if isinstance(spec, sd_cpp.HiresRequest):
        return await sd_cpp.generate_hires(
            image.image_client,
            http_client,
            spec,
        )
    formatted, size = spec
    response = await image.image_client.images.generate(
        prompt=formatted,
        size=cast("Any", size),
        response_format="b64_json",
    )
    return _decode_image_response(response)


async def _generate_and_save(
    job_id: str,
    image: models.ImageState,
    media: models.MediaState,
    spec: sd_cpp.HiresRequest | tuple[str, str],
) -> None:
    image_bytes = await _generate_image_bytes(image, media.http_client, spec)
    await _write_image(media.image_dir, job_id, image_bytes)


async def _resolve_input(
    media: models.MediaState,
    source: str,
) -> bytes:
    data, _, _ = await net.fetch_media(
        media,
        source,
        expected_kind="images",
        max_bytes=_MAX_IMAGE_BYTES,
    )
    return data


async def _edit_and_save(
    job_id: str,
    image: models.ImageState,
    media: models.MediaState,
    prompt: str,
    size: str,
    source: str,
) -> None:
    source_bytes = await _resolve_input(media, source)
    response = await image.image_client.images.edit(
        image=source_bytes,
        prompt=prompt,
        size=cast("Any", size),
        response_format="b64_json",
    )
    await _write_image(
        media.image_dir,
        job_id,
        _decode_image_response(response),
    )


def _register_generation(server: models.AppServer) -> None:
    @server.tool()
    async def start_image_generation(  # ruff: ignore[too-many-arguments] - MCP tool flat parameters
        prompt: ImagePrompt,
        *,
        negative_prompt: NegativePrompt = "",
        width: models.ImageDimension = 1024,
        height: models.ImageDimension = 1024,
        seed: Seed | None = None,
        hires: models.HiresOptions | None = None,
        loras: list[models.LoraOption] | None = None,
    ) -> models.JobStatus:
        """Start an asynchronous image generation job."""
        image = server.state.image
        media = server.state.media
        await asyncio.sleep(0)
        job_id = uuid.uuid4().hex
        job = jobs.create_job(media.jobs, job_id, kind="images")
        spec: sd_cpp.HiresRequest | tuple[str, str]
        if hires is not None:
            spec = sd_cpp.HiresRequest(
                prompt=_append_loras(
                    _combine_prompt(prompt, image.default_positive_prompt),
                    loras,
                ),
                negative_prompt=_combine_prompt(
                    negative_prompt,
                    image.default_negative_prompt,
                ),
                width=width,
                height=height,
                hires=hires,
                seed=seed,
            )
        else:
            spec = (
                _format_prompt(
                    image,
                    prompt,
                    negative_prompt=negative_prompt,
                    seed=seed,
                    loras=loras,
                ),
                f"{width}x{height}",
            )
        jobs.spawn_job(
            media,
            jobs.run_job(
                job,
                _generate_and_save(job_id, image, media, spec),
                handled_errors=(
                    OSError,
                    httpx.HTTPError,
                    openai.OpenAIError,
                    ValueError,
                ),
            ),
        )
        return models.JobStatus(job_id=job_id, status=job.status)


def _register_edit(server: models.AppServer) -> None:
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
        loras: list[models.LoraOption] | None = None,
    ) -> models.JobStatus:
        """Start an asynchronous image editing job from a job ID or URL."""
        image = server.state.image
        media = server.state.media
        await asyncio.sleep(0)
        new_job_id = uuid.uuid4().hex
        job = jobs.create_job(media.jobs, new_job_id, kind="images")
        formatted = _format_prompt(
            image,
            prompt,
            negative_prompt=negative_prompt,
            strength=strength,
            seed=seed,
            loras=loras,
        )
        jobs.spawn_job(
            media,
            jobs.run_job(
                job,
                _edit_and_save(
                    new_job_id,
                    image,
                    media,
                    formatted,
                    f"{width}x{height}",
                    source,
                ),
                handled_errors=(
                    OSError,
                    httpx.HTTPError,
                    openai.OpenAIError,
                    ValueError,
                ),
            ),
        )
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
                    buf,
                    format="JPEG",
                    quality=quality,
                    optimize=True,
                )
                encoded = buf.getvalue()
                if len(encoded) <= _MAX_INLINE_IMAGE_BYTES:
                    return mcpserver.Image(data=encoded, format="jpeg")
    return mcpserver.Image(data=encoded, format="jpeg")


def _register_retrieval(server: models.AppServer) -> None:
    @server.tool()
    async def get_image_result(
        job_id: jobs.JobId,
        wait_seconds: jobs.WaitSeconds = 0.0,
    ) -> mcpserver.Image | models.JobStatus:
        """Return a compressed preview image, or the job status.

        The preview is meant for visual inspection.
        """
        media = server.state.media
        if job := media.jobs.get(job_id):
            await jobs.settle_job(job, wait_seconds)
            if job.status != models.JobState.COMPLETED:
                return models.JobStatus(
                    job_id=job_id,
                    status=job.status,
                    error=job.error,
                )
        image_path = net.artifact_path(media.image_dir, job_id, "png")
        if image_path is None or not image_path.is_file():
            return models.JobStatus(
                job_id=job_id,
                status=models.JobState.FAILED,
                error=f"Job {job_id} not found.",
            )
        return await asyncio.to_thread(_encode_inline_image, image_path)


def register(
    server: models.AppServer,
    *,
    enable_generate: bool = True,
    enable_edit: bool = True,
) -> None:
    """Register enabled image tools on server."""
    if not (enable_generate or enable_edit):
        return
    if enable_generate:
        _register_generation(server)
    if enable_edit:
        _register_edit(server)
    _register_retrieval(server)
