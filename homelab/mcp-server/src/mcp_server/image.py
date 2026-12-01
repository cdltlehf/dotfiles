# SPDX-License-Identifier: MIT
"""Image generation, editing, and serving tools for mcp-server."""

import asyncio
import base64
import io
import itertools
import pathlib
from typing import Annotated, Any, cast, Final

import httpx
from mcp.server import mcpserver
import openai
from PIL import Image as PilImage
import pydantic

from mcp_server import media
from mcp_server import sd_cpp

_MAX_IMAGE_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_INLINE_IMAGE_BYTES: Final[int] = 700 * 1024
_IMAGE_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    openai.OpenAIError,
    ValueError,
)

_IMAGE_DIMENSION_FIELD = pydantic.Field(
    gt=0,
    le=4096,
    multiple_of=8,
    description="Output image dimension in pixels (multiple of 8, max 4096).",
)
_NEGATIVE_PROMPT_FIELD = pydantic.Field(
    description="Visual elements or subjects to exclude or remove.",
)
_SEED_FIELD = pydantic.Field(
    ge=0,
    description="Optional random seed for reproducible generation.",
)


class LoraOption(pydantic.BaseModel):
    """LoRA adapter name and weight to apply during image generation."""

    name: str = pydantic.Field(
        min_length=1,
        description="LoRA model filename without extension.",
    )
    weight: float = pydantic.Field(
        default=1.0,
        ge=-2.0,
        le=2.0,
        description="LoRA strength weight.",
    )


def _combine_prompt(user_val: str, default_val: str) -> str:
    stripped = user_val.strip()
    if stripped and default_val:
        return f"{stripped}, {default_val}"
    return stripped or default_val


def _append_loras(
    prompt: str,
    loras: list[LoraOption] | None,
) -> str:
    if not loras:
        return prompt
    tags = ", ".join(f"<lora:{lora.name}:{lora.weight}>" for lora in loras)
    return f"{prompt}, {tags}" if prompt else tags


def _format_prompt(
    prompt: str,
    defaults: tuple[str, str],
    *,
    negative_prompt: str,
    strength: float | None = None,
    seed: int | None = None,
    loras: list[LoraOption] | None = None,
) -> str:
    default_pos, default_neg = defaults
    pos = _append_loras(_combine_prompt(prompt, default_pos), loras)
    neg = _combine_prompt(negative_prompt, default_neg)
    return sd_cpp.with_extra_args(
        pos,
        negative_prompt=neg,
        strength=strength,
        seed=seed,
    )


def _decode_image_response(response: openai.types.ImagesResponse) -> bytes:
    if not response.data or not response.data[0].b64_json:
        raise ValueError("Missing image data in generation response.")
    return base64.b64decode(response.data[0].b64_json)


async def _generate_and_save(
    output_path: pathlib.Path,
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    spec: sd_cpp.HiresRequest | tuple[str, str],
) -> None:
    if isinstance(spec, sd_cpp.HiresRequest):
        image_bytes = await sd_cpp.generate_hires(
            image_client,
            http_client,
            spec,
        )
    else:
        formatted, size = spec
        response = await image_client.images.generate(
            prompt=formatted,
            size=cast("Any", size),
            response_format="b64_json",
        )
        image_bytes = _decode_image_response(response)
    await asyncio.to_thread(output_path.write_bytes, image_bytes)


async def _edit_and_save(
    output_path: pathlib.Path,
    image_client: openai.AsyncClient,
    source_bytes: bytes,
    prompt: str,
    size: str,
) -> None:
    response = await image_client.images.edit(
        image=source_bytes,
        prompt=prompt,
        size=cast("Any", size),
        response_format="b64_json",
    )
    await asyncio.to_thread(
        output_path.write_bytes,
        _decode_image_response(response),
    )


def _register_generation(
    server: mcpserver.MCPServer[Any],
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    store: media.MediaStore,
    *,
    default_positive_prompt: str,
    default_negative_prompt: str,
) -> None:
    @server.tool()
    async def start_image_generation(  # ruff: ignore[too-many-arguments, unused-async]
        prompt: Annotated[
            str,
            pydantic.Field(
                description=(
                    "Visual description covering scene, subject, "
                    "style, and composition."
                ),
            ),
        ],
        *,
        negative_prompt: Annotated[str, _NEGATIVE_PROMPT_FIELD] = "",
        width: Annotated[int, _IMAGE_DIMENSION_FIELD] = 1024,
        height: Annotated[int, _IMAGE_DIMENSION_FIELD] = 1024,
        seed: Annotated[int | None, _SEED_FIELD] = None,
        hires: sd_cpp.HiresOptions | None = None,
        loras: list[LoraOption] | None = None,
    ) -> media.JobStatus:
        """Start an asynchronous image generation job."""
        job_id, output_path = media.new_artifact(store, "images")
        spec: sd_cpp.HiresRequest | tuple[str, str]
        if hires is not None:
            spec = sd_cpp.HiresRequest(
                prompt=_append_loras(
                    _combine_prompt(prompt, default_positive_prompt),
                    loras,
                ),
                negative_prompt=_combine_prompt(
                    negative_prompt,
                    default_negative_prompt,
                ),
                width=width,
                height=height,
                hires=hires,
                seed=seed,
            )
        else:
            formatted = _format_prompt(
                prompt,
                (default_positive_prompt, default_negative_prompt),
                negative_prompt=negative_prompt,
                seed=seed,
                loras=loras,
            )
            spec = (formatted, f"{width}x{height}")
        work = _generate_and_save(output_path, image_client, http_client, spec)
        return media.submit_job(
            store,
            job_id,
            "images",
            work,
            handled_errors=_IMAGE_JOB_ERRORS,
        )


def _register_edit(
    server: mcpserver.MCPServer[Any],
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    store: media.MediaStore,
    *,
    default_positive_prompt: str,
    default_negative_prompt: str,
) -> None:
    @server.tool()
    async def start_image_edit(  # ruff: ignore[too-many-arguments, unused-async]
        prompt: Annotated[
            str,
            pydantic.Field(
                description="What to change and what to preserve.",
            ),
        ],
        source: Annotated[
            str,
            pydantic.Field(
                description="Source image HTTP/HTTPS URL or image job ID.",
            ),
        ],
        *,
        negative_prompt: Annotated[str, _NEGATIVE_PROMPT_FIELD] = "",
        strength: Annotated[
            float | None,
            pydantic.Field(ge=0.0, le=1.0, description="Denoising strength."),
        ] = None,
        width: Annotated[int, _IMAGE_DIMENSION_FIELD] = 1024,
        height: Annotated[int, _IMAGE_DIMENSION_FIELD] = 1024,
        seed: Annotated[int | None, _SEED_FIELD] = None,
        loras: list[LoraOption] | None = None,
    ) -> media.JobStatus:
        """Start an asynchronous image editing job from a job ID or URL."""
        job_id, output_path = media.new_artifact(store, "images")
        formatted = _format_prompt(
            prompt,
            (default_positive_prompt, default_negative_prompt),
            negative_prompt=negative_prompt,
            strength=strength,
            seed=seed,
            loras=loras,
        )

        async def _run_edit() -> None:
            source_bytes, _, _ = await media.fetch_media(
                store,
                http_client,
                source,
                expected_kind="images",
                max_bytes=_MAX_IMAGE_BYTES,
            )
            await _edit_and_save(
                output_path,
                image_client,
                source_bytes,
                formatted,
                f"{width}x{height}",
            )

        return media.submit_job(
            store,
            job_id,
            "images",
            _run_edit(),
            handled_errors=_IMAGE_JOB_ERRORS,
        )


def _encode_inline_image(image_path: pathlib.Path) -> mcpserver.Image:
    raw_bytes = image_path.read_bytes()
    if len(raw_bytes) <= _MAX_INLINE_IMAGE_BYTES:
        return mcpserver.Image(data=raw_bytes, format="png")

    encoded = b""
    with PilImage.open(io.BytesIO(raw_bytes)) as img:
        rgb = img.convert("RGB")
        for scale, quality in itertools.product(
            (1.0, 0.75, 0.5, 0.35),
            (85, 70, 55),
        ):
            candidate = rgb
            if scale < 1.0:
                size = (
                    max(1, int(rgb.width * scale)),
                    max(1, int(rgb.height * scale)),
                )
                candidate = rgb.resize(size, PilImage.Resampling.LANCZOS)
            buf = io.BytesIO()
            candidate.save(buf, format="JPEG", quality=quality, optimize=True)
            encoded = buf.getvalue()
            if len(encoded) <= _MAX_INLINE_IMAGE_BYTES:
                break
    return mcpserver.Image(data=encoded, format="jpeg")


def _register_retrieval(
    server: mcpserver.MCPServer[Any],
    store: media.MediaStore,
) -> None:
    @server.tool()
    async def get_image_result(
        job_id: Annotated[str, media.JOB_ID_FIELD],
        wait_seconds: Annotated[float, media.WAIT_SECONDS_FIELD] = 0.0,
    ) -> mcpserver.Image | media.JobStatus:
        """Return a compressed preview image, or the job status."""
        if job := store.jobs.get(job_id):
            await media.settle_job(job, wait_seconds)
            if job.status != media.JobState.COMPLETED:
                return media.JobStatus(
                    job_id=job_id,
                    status=job.status,
                    error=job.error,
                )
        image_path = media.artifact_path(store, "images", job_id)
        if image_path is None or not image_path.is_file():
            return media.JobStatus(
                job_id=job_id,
                status=media.JobState.FAILED,
                error=f"Job {job_id} not found.",
            )
        return await asyncio.to_thread(_encode_inline_image, image_path)


def register(  # ruff: ignore[too-many-arguments]
    server: mcpserver.MCPServer[Any],
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    store: media.MediaStore,
    *,
    default_positive_prompt: str = "",
    default_negative_prompt: str = "",
    enable_generate: bool = True,
    enable_edit: bool = True,
) -> None:
    """Register enabled image tools on server."""
    if not (enable_generate or enable_edit):
        return
    if enable_generate:
        _register_generation(
            server,
            image_client,
            http_client,
            store,
            default_positive_prompt=default_positive_prompt,
            default_negative_prompt=default_negative_prompt,
        )
    if enable_edit:
        _register_edit(
            server,
            image_client,
            http_client,
            store,
            default_positive_prompt=default_positive_prompt,
            default_negative_prompt=default_negative_prompt,
        )
    _register_retrieval(server, store)
