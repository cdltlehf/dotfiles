# SPDX-License-Identifier: Beerware
"""Image generation, editing, and serving tools for mcp-server."""

import asyncio
import base64
import dataclasses
import pathlib
import time
from typing import Annotated, Final

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic

from mcp_server import media
from mcp_server import tool
from mcp_server.image import sd_cpp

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
_MASK_SOURCE_FIELD = pydantic.Field(
    description=(
        "Optional grayscale mask image HTTP/HTTPS URL or image job ID "
        "(white is regenerated, black is preserved)."
    ),
)
_INVERT_MASK_FIELD = pydantic.Field(
    description=(
        "Invert the mask so black areas are regenerated and white areas are "
        "preserved (useful with start_image_cutout output='mask' to replace "
        "the background)."
    ),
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
        description="Output width in pixels (max 4096).",
    )
    height: int = pydantic.Field(
        default=1024,
        gt=0,
        le=4096,
        description="Output height in pixels (max 4096).",
    )
    seed: int | None = pydantic.Field(
        default=None,
        ge=0,
        description="Optional random seed for reproducible generation.",
    )
    loras: list[LoraOption] | None = None


class ImageEditOptions(ImageOptions):
    """Optional parameters for editing an existing image."""

    strength: float | None = pydantic.Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Edit strength between 0.0 and 1.0.",
    )
    invert_mask: bool = pydantic.Field(
        default=False,
        description="Invert the mask before inpainting.",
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


def _decode_image_response(response: openai.types.ImagesResponse) -> bytes:
    if not response.data or not response.data[0].b64_json:
        raise ValueError("Missing image data in generation response.")
    return base64.b64decode(response.data[0].b64_json)


@dataclasses.dataclass(slots=True, kw_only=True)
class _ProgressTracker:
    job_id: str | None = None
    started_at: float = 0.0


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _ImageDeps:
    openai_client: openai.AsyncClient
    http_client: httpx.AsyncClient
    store: media.MediaStore
    model: str
    default_prompts: tuple[str, str]
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    tracker: _ProgressTracker = dataclasses.field(
        default_factory=_ProgressTracker,
    )


async def _probe_image_progress(
    deps: _ImageDeps,
    job_id: str,
) -> tuple[float, float | None] | None:
    if deps.tracker.job_id != job_id:
        return None
    sample = await sd_cpp.fetch_progress(
        deps.openai_client,
        deps.http_client,
    )
    if sample is None:
        return None
    progress, backend_remaining = sample
    if progress >= 1.0:
        # Sampling reached 100% while post-processing/saving is still running.
        return (0.99, None)
    if backend_remaining is not None:
        remaining: float | None = round(backend_remaining, 1)
    elif progress > 0.0:
        elapsed = max(0.0, time.monotonic() - deps.tracker.started_at)
        remaining = round(elapsed * (1.0 - progress) / progress, 1)
    else:
        remaining = None
    return (min(round(progress, 3), 0.99), remaining)


async def _generate_and_save(
    deps: _ImageDeps,
    job_id: str,
    output_path: pathlib.Path,
    spec: sd_cpp.HiresRequest | tuple[str, str],
) -> None:
    async with deps.lock:
        deps.tracker.job_id = job_id
        deps.tracker.started_at = time.monotonic()
        try:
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
        finally:
            deps.tracker.job_id = None
    await asyncio.to_thread(output_path.write_bytes, image_bytes)


def _build_generation_spec(
    prompt: str,
    opts: ImageOptions,
    hires: sd_cpp.HiresOptions | None,
    defaults: tuple[str, str],
) -> sd_cpp.HiresRequest | tuple[str, str]:
    default_pos, default_neg = defaults
    pos = _append_loras(_combine_prompt(prompt, default_pos), opts.loras)
    neg = _combine_prompt(opts.negative_prompt, default_neg)
    if hires is not None or neg or opts.seed is not None or opts.loras:
        return sd_cpp.HiresRequest(
            prompt=pos,
            negative_prompt=neg,
            width=opts.width,
            height=opts.height,
            hires=hires,
            seed=opts.seed,
        )
    return (pos, f"{opts.width}x{opts.height}")


def _build_edit_spec(
    prompt: str,
    opts: ImageEditOptions,
    defaults: tuple[str, str],
    *,
    has_mask: bool = False,
) -> sd_cpp.EditRequest | tuple[str, str]:
    default_pos, default_neg = defaults
    pos = _append_loras(_combine_prompt(prompt, default_pos), opts.loras)
    neg = _combine_prompt(opts.negative_prompt, default_neg)
    if (
        has_mask
        or opts.strength is not None
        or neg
        or opts.seed is not None
        or opts.loras
    ):
        return sd_cpp.EditRequest(
            prompt=pos,
            negative_prompt=neg,
            width=opts.width,
            height=opts.height,
            strength=opts.strength,
            seed=opts.seed,
            invert_mask=opts.invert_mask,
        )
    return (pos, f"{opts.width}x{opts.height}")


async def _edit_and_save(
    deps: _ImageDeps,
    job_id: str,
    output_path: pathlib.Path,
    sources: tuple[str, str | None],
    edit_spec: sd_cpp.EditRequest | tuple[str, str],
) -> None:
    source, mask_source = sources
    source_bytes, _, _ = await media.fetch_media(
        deps.store,
        deps.http_client,
        media.FetchMediaArgs(
            source=source,
            expected_kind="images",
            max_bytes=media.MAX_IMAGE_BYTES,
        ),
    )
    mask_bytes: bytes | None = None
    if mask_source is not None:
        mask_bytes, _, _ = await media.fetch_media(
            deps.store,
            deps.http_client,
            media.FetchMediaArgs(
                source=mask_source,
                expected_kind="images",
                max_bytes=media.MAX_IMAGE_BYTES,
            ),
        )
    async with deps.lock:
        deps.tracker.job_id = job_id
        deps.tracker.started_at = time.monotonic()
        try:
            if isinstance(edit_spec, sd_cpp.EditRequest):
                image_bytes = await sd_cpp.edit_image(
                    deps.openai_client,
                    deps.http_client,
                    source_bytes,
                    edit_spec,
                    mask_bytes=mask_bytes,
                )
            else:
                prompt, size = edit_spec
                response = await deps.openai_client.images.edit(
                    model=deps.model,
                    image=source_bytes,
                    prompt=prompt,
                    size=size,
                    response_format="b64_json",
                )
                image_bytes = _decode_image_response(response)
        finally:
            deps.tracker.job_id = None
    await asyncio.to_thread(output_path.write_bytes, image_bytes)


def _build_generation_tools(
    deps: _ImageDeps,
) -> tuple[tool.Tool, ...]:
    # Flattened so tool-calling clients do not drop nested options.
    async def start_image_generation(
        prompt: Annotated[str, _IMAGE_PROMPT_FIELD],
        *,
        negative_prompt: Annotated[
            str,
            pydantic.Field(
                description="Visual elements or subjects to exclude or remove.",
            ),
        ] = "",
        width: Annotated[
            int,
            pydantic.Field(
                gt=0,
                le=4096,
                description="Output width in pixels (max 4096).",
            ),
        ] = 1024,
        height: Annotated[
            int,
            pydantic.Field(
                gt=0,
                le=4096,
                description="Output height in pixels (max 4096).",
            ),
        ] = 1024,
        seed: Annotated[
            int | None,
            pydantic.Field(
                ge=0,
                description="Optional random seed for reproducible generation.",
            ),
        ] = None,
        loras: list[LoraOption] | None = None,
        hires: sd_cpp.HiresOptions | None = None,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Start an async image job; poll get_job_result or get_media."""
        opts = ImageOptions(
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            seed=seed,
            loras=loras,
        )
        job_id, output_path = media.allocate_artifact(deps.store, "images")
        spec = _build_generation_spec(prompt, opts, hires, deps.default_prompts)
        work = _generate_and_save(deps, job_id, output_path, spec)
        return await media.submit_job(
            deps.store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="images",
                work=work,
                handled_errors=_IMAGE_JOB_ERRORS,
                wait_seconds=wait_seconds,
                progress_probe=lambda jid=job_id: _probe_image_progress(
                    deps,
                    jid,
                ),
            ),
        )

    return (start_image_generation,)


def _build_edit_tools(deps: _ImageDeps) -> tuple[tool.Tool, ...]:
    # Flattened so tool-calling clients do not drop nested options.
    async def start_image_edit(
        prompt: Annotated[str, _EDIT_PROMPT_FIELD],
        image: Annotated[str, _IMAGE_SOURCE_FIELD],
        *,
        negative_prompt: Annotated[
            str,
            pydantic.Field(
                description="Visual elements or subjects to exclude or remove.",
            ),
        ] = "",
        width: Annotated[
            int,
            pydantic.Field(
                gt=0,
                le=4096,
                description="Output width in pixels (max 4096).",
            ),
        ] = 1024,
        height: Annotated[
            int,
            pydantic.Field(
                gt=0,
                le=4096,
                description="Output height in pixels (max 4096).",
            ),
        ] = 1024,
        seed: Annotated[
            int | None,
            pydantic.Field(
                ge=0,
                description="Optional random seed for reproducible generation.",
            ),
        ] = None,
        loras: list[LoraOption] | None = None,
        strength: Annotated[
            float | None,
            pydantic.Field(
                ge=0.0,
                le=1.0,
                description="Edit strength between 0.0 and 1.0.",
            ),
        ] = None,
        mask: Annotated[str | None, _MASK_SOURCE_FIELD] = None,
        invert_mask: Annotated[bool, _INVERT_MASK_FIELD] = False,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Edit an image (supports optional mask/invert_mask inpainting)."""
        opts = ImageEditOptions(
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            seed=seed,
            loras=loras,
            strength=strength,
            invert_mask=invert_mask,
        )
        job_id, output_path = media.allocate_artifact(deps.store, "images")
        edit_spec = _build_edit_spec(
            prompt,
            opts,
            deps.default_prompts,
            has_mask=mask is not None,
        )
        work = _edit_and_save(
            deps,
            job_id,
            output_path,
            (image, mask),
            edit_spec,
        )
        return await media.submit_job(
            deps.store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="images",
                work=work,
                handled_errors=_IMAGE_JOB_ERRORS,
                wait_seconds=wait_seconds,
                progress_probe=lambda jid=job_id: _probe_image_progress(
                    deps,
                    jid,
                ),
            ),
        )

    return (start_image_edit,)


def build_tools(
    openai_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    store: media.MediaStore,
    *,
    model: str,
    default_prompts: tuple[str, str] = ("", ""),
) -> tuple[tool.Tool, ...]:
    """Build image generation and editing tools."""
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
    )
