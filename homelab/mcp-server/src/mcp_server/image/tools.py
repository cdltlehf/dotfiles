# SPDX-License-Identifier: Beerware
"""Image generation, editing, and serving tools for mcp-server."""

import asyncio
import base64
import dataclasses
import io
import itertools
import pathlib
from typing import Annotated, Final

import httpx
from mcp.server import mcpserver
import openai
from PIL import Image as PilImage
import pydantic

from mcp_server import media
from mcp_server import tool
from mcp_server.image import sd_cpp

_MAX_INLINE_IMAGE_BYTES: Final[int] = 700 * 1024
_PREVIEW_SCALES: Final[tuple[float, ...]] = (1.0, 0.75, 0.5, 0.35)
_PREVIEW_QUALITIES: Final[tuple[int, ...]] = (85, 70, 55)
_IMAGE_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    openai.OpenAIError,
    ValueError,
)

_IMAGE_PROMPT_FIELD = pydantic.Field(
    description=(
        "Visual description covering scene, subject, style, and composition."
    ),
)
_EDIT_PROMPT_FIELD = pydantic.Field(
    description=(
        "Visual description of the target edited image, including subject, "
        "changes, and style."
    ),
)
_IMAGE_SOURCE_FIELD = pydantic.Field(
    description="Source image HTTP/HTTPS URL or image job ID.",
)
_STRENGTH_FIELD = pydantic.Field(
    ge=0.0,
    le=1.0,
    description="Denoising strength.",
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


class ImageOptions(pydantic.BaseModel):
    """Optional parameters for image generation and editing."""

    negative_prompt: str = pydantic.Field(
        default="",
        description="Visual elements or subjects to exclude or remove.",
    )
    width: int = pydantic.Field(
        default=1024,
        gt=0,
        le=4096,
        multiple_of=8,
        description="Output width in pixels (multiple of 8, max 4096).",
    )
    height: int = pydantic.Field(
        default=1024,
        gt=0,
        le=4096,
        multiple_of=8,
        description="Output height in pixels (multiple of 8, max 4096).",
    )
    seed: int | None = pydantic.Field(
        default=None,
        ge=0,
        description="Optional random seed for reproducible generation.",
    )
    loras: list[LoraOption] | None = None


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
    opts: ImageOptions,
    *,
    strength: float | None = None,
) -> str:
    default_pos, default_neg = defaults
    pos = _append_loras(_combine_prompt(prompt, default_pos), opts.loras)
    neg = _combine_prompt(opts.negative_prompt, default_neg)
    return sd_cpp.inject_extra_args(
        pos,
        negative_prompt=neg,
        strength=strength,
        seed=opts.seed,
    )


def _decode_image_response(response: openai.types.ImagesResponse) -> bytes:
    if not response.data or not response.data[0].b64_json:
        raise ValueError("Missing image data in generation response.")
    return base64.b64decode(response.data[0].b64_json)


@dataclasses.dataclass(frozen=True)
class _ImageDeps:
    openai_client: openai.AsyncClient
    http_client: httpx.AsyncClient
    store: media.MediaStore
    model: str
    default_prompts: tuple[str, str]
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)


async def _generate_and_save(
    deps: _ImageDeps,
    output_path: pathlib.Path,
    spec: sd_cpp.HiresRequest | tuple[str, str],
) -> None:
    async with deps.lock:
        if isinstance(spec, sd_cpp.HiresRequest):
            image_bytes = await sd_cpp.generate_hires(
                deps.openai_client,
                deps.http_client,
                spec,
            )
        else:
            formatted, size = spec
            response = await deps.openai_client.images.generate(
                model=deps.model,
                prompt=formatted,
                size=size,
                response_format="b64_json",
            )
            image_bytes = _decode_image_response(response)
    await asyncio.to_thread(output_path.write_bytes, image_bytes)


def _build_generation_spec(
    prompt: str,
    opts: ImageOptions,
    hires: sd_cpp.HiresOptions | None,
    defaults: tuple[str, str],
) -> sd_cpp.HiresRequest | tuple[str, str]:
    default_pos, default_neg = defaults
    if hires is not None:
        return sd_cpp.HiresRequest(
            prompt=_append_loras(
                _combine_prompt(prompt, default_pos),
                opts.loras,
            ),
            negative_prompt=_combine_prompt(opts.negative_prompt, default_neg),
            width=opts.width,
            height=opts.height,
            hires=hires,
            seed=opts.seed,
        )
    formatted = _format_prompt(prompt, defaults, opts)
    return (formatted, f"{opts.width}x{opts.height}")


async def _edit_and_save(
    deps: _ImageDeps,
    output_path: pathlib.Path,
    source: str,
    edit_spec: tuple[str, str],
) -> None:
    prompt, size = edit_spec
    source_bytes, _, _ = await media.fetch_media(
        deps.store,
        deps.http_client,
        media.MediaRequest(
            source=source,
            expected_kind="images",
            max_bytes=media.MAX_IMAGE_BYTES,
        ),
    )
    async with deps.lock:
        response = await deps.openai_client.images.edit(
            model=deps.model,
            image=source_bytes,
            prompt=prompt,
            size=size,
            response_format="b64_json",
        )
    await asyncio.to_thread(
        output_path.write_bytes,
        _decode_image_response(response),
    )


def _build_generation_tools(
    deps: _ImageDeps,
) -> tuple[tool.Tool, ...]:
    def start_image_generation(
        prompt: Annotated[str, _IMAGE_PROMPT_FIELD],
        *,
        options: ImageOptions | None = None,
        hires: sd_cpp.HiresOptions | None = None,
    ) -> media.JobStatus:
        """Start an async image job; poll get_image_result or get_media_url."""
        opts = options or ImageOptions()
        job_id, output_path = media.allocate_artifact(deps.store, "images")
        spec = _build_generation_spec(prompt, opts, hires, deps.default_prompts)
        work = _generate_and_save(deps, output_path, spec)
        return deps.store.jobs.submit(
            job_id,
            "images",
            work,
            handled_errors=_IMAGE_JOB_ERRORS,
        )

    return (start_image_generation,)


def _build_edit_tools(deps: _ImageDeps) -> tuple[tool.Tool, ...]:
    def start_image_edit(
        prompt: Annotated[str, _EDIT_PROMPT_FIELD],
        source: Annotated[str, _IMAGE_SOURCE_FIELD],
        *,
        strength: Annotated[float | None, _STRENGTH_FIELD] = None,
        options: ImageOptions | None = None,
    ) -> media.JobStatus:
        """Start an async edit job; poll get_image_result or get_media_url."""
        opts = options or ImageOptions()
        job_id, output_path = media.allocate_artifact(deps.store, "images")
        formatted = _format_prompt(
            prompt,
            deps.default_prompts,
            opts,
            strength=strength,
        )
        work = _edit_and_save(
            deps,
            output_path,
            source,
            (formatted, f"{opts.width}x{opts.height}"),
        )
        return deps.store.jobs.submit(
            job_id,
            "images",
            work,
            handled_errors=_IMAGE_JOB_ERRORS,
        )

    return (start_image_edit,)


def _encode_inline_image(image_path: pathlib.Path) -> mcpserver.Image:
    raw_bytes = image_path.read_bytes()
    if len(raw_bytes) <= _MAX_INLINE_IMAGE_BYTES:
        return mcpserver.Image(data=raw_bytes, format="png")

    encoded = b""
    with PilImage.open(io.BytesIO(raw_bytes)) as img:
        rgb = img.convert("RGB")
        for scale, quality in itertools.product(
            _PREVIEW_SCALES,
            _PREVIEW_QUALITIES,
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


def _build_retrieval_tools(
    store: media.MediaStore,
) -> tuple[tool.Tool, ...]:
    async def get_image_result(
        job_id: media.JobId,
    ) -> list[mcpserver.Image | str] | media.JobStatus:
        """Return a compressed preview image with status text, or job status."""
        if job := store.jobs.get(job_id):
            await job.settle(media.POLL_WAIT_SECONDS)
            if job.status != media.JobState.COMPLETED:
                return media.JobStatus(
                    job_id=job_id,
                    status=job.status,
                    error=job.error,
                )
        image_path = media.resolve_artifact_path(store, "images", job_id)
        if image_path is None or not image_path.is_file():
            return media.JobStatus(
                job_id=job_id,
                status=media.JobState.FAILED,
                error=f"Job {job_id} not found.",
            )
        image = await asyncio.to_thread(_encode_inline_image, image_path)
        return [image, f"Completed image job {job_id}."]

    return (get_image_result,)


def build_tools(
    openai_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    store: media.MediaStore,
    *,
    model: str,
    default_prompts: tuple[str, str] = ("", ""),
) -> tuple[tool.Tool, ...]:
    """Build image generation, editing, and retrieval tools."""
    deps = _ImageDeps(
        openai_client=openai_client,
        http_client=http_client,
        store=store,
        model=model,
        default_prompts=default_prompts,
    )
    return (
        *_build_generation_tools(deps),
        *_build_edit_tools(deps),
        *_build_retrieval_tools(store),
    )
