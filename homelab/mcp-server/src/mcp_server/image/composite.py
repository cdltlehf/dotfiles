# SPDX-License-Identifier: Beerware
"""Rule-based RGBA foreground-onto-background image compositing tool."""

import asyncio
import dataclasses
import io
import pathlib
from typing import Annotated, Final

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
from PIL import Image as PilImage
import pydantic

from mcp_server import media
from mcp_server import tool

_COMPOSITE_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    ValueError,
)

_BACKGROUND_SOURCE_FIELD = pydantic.Field(
    description="Background image HTTP/HTTPS URL or image job ID.",
)
_FOREGROUND_SOURCE_FIELD = pydantic.Field(
    description=(
        "Foreground RGBA image HTTP/HTTPS URL or image job ID "
        "(for example from start_image_cutout output='foreground')."
    ),
)
_SCALE_FIELD = pydantic.Field(
    gt=0.0,
    le=4.0,
    description=(
        "Scale multiplier relative to fitting the foreground inside the "
        "background (default 1.0)."
    ),
)
_ANCHOR_X_FIELD = pydantic.Field(
    ge=0.0,
    le=1.0,
    description="Horizontal placement fraction: 0 left, 0.5 center, 1 right.",
)
_ANCHOR_Y_FIELD = pydantic.Field(
    ge=0.0,
    le=1.0,
    description="Vertical placement fraction: 0 top, 0.5 center, 1 bottom.",
)


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class CompositeOptions:
    """Placement options for compositing a foreground over a background."""

    scale: float = 1.0
    x: float = 0.5
    y: float = 1.0


def _fit_foreground(
    fg: PilImage.Image,
    bg_size: tuple[int, int],
    scale: float,
) -> PilImage.Image:
    fit = min(bg_size[0] / fg.size[0], bg_size[1] / fg.size[1]) * scale
    target = (max(1, round(fg.size[0] * fit)), max(1, round(fg.size[1] * fit)))
    if target != fg.size:
        return fg.resize(target, PilImage.Resampling.LANCZOS)
    return fg


def _alpha_composite_clipped(
    bg: PilImage.Image,
    fg: PilImage.Image,
    opts: CompositeOptions,
) -> None:
    fg = _fit_foreground(fg, bg.size, opts.scale)
    offset_x = round((bg.size[0] - fg.size[0]) * opts.x)
    offset_y = round((bg.size[1] - fg.size[1]) * opts.y)
    src_x = max(0, -offset_x)
    src_y = max(0, -offset_y)
    dest_x = max(0, offset_x)
    dest_y = max(0, offset_y)
    copy_w = min(fg.size[0] - src_x, bg.size[0] - dest_x)
    copy_h = min(fg.size[1] - src_y, bg.size[1] - dest_y)
    if copy_w > 0 and copy_h > 0:
        cropped = fg.crop((src_x, src_y, src_x + copy_w, src_y + copy_h))
        bg.alpha_composite(cropped, dest=(dest_x, dest_y))


def composite_image_bytes(
    background_bytes: bytes,
    foreground_bytes: bytes,
    options: CompositeOptions | None = None,
) -> bytes:
    """Composite ``foreground_bytes`` over ``background_bytes`` as PNG."""
    opts = options if options is not None else CompositeOptions()
    with (
        PilImage.open(io.BytesIO(background_bytes)) as bg_open,
        PilImage.open(io.BytesIO(foreground_bytes)) as fg_open,
    ):
        bg = bg_open.convert("RGBA")
        fg = fg_open.convert("RGBA")

    if min(*bg.size, *fg.size) <= 0:
        raise ValueError("Image dimensions must be positive.")
    _alpha_composite_clipped(bg, fg, opts)

    buf = io.BytesIO()
    bg.save(buf, format="PNG")
    return buf.getvalue()


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _CompositeRequest:
    background: str
    foreground: str
    options: CompositeOptions


async def _run_composite(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    request: _CompositeRequest,
) -> None:
    background_bytes, _, _ = await media.fetch_media(
        store,
        http_client,
        media.FetchMediaArgs(
            source=request.background,
            expected_kind="images",
            max_bytes=media.MAX_IMAGE_BYTES,
        ),
    )
    foreground_bytes, _, _ = await media.fetch_media(
        store,
        http_client,
        media.FetchMediaArgs(
            source=request.foreground,
            expected_kind="images",
            max_bytes=media.MAX_IMAGE_BYTES,
        ),
    )
    rendered = await asyncio.to_thread(
        composite_image_bytes,
        background_bytes,
        foreground_bytes,
        request.options,
    )
    await asyncio.to_thread(output_path.write_bytes, rendered)


def build_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> tuple[tool.Tool, ...]:
    """Build the rule-based image compositing MCP tool."""

    async def start_image_composite(  # ruff: ignore[too-many-parameters] - keeps placement args flat for tool callers
        background: Annotated[str, _BACKGROUND_SOURCE_FIELD],
        foreground: Annotated[str, _FOREGROUND_SOURCE_FIELD],
        *,
        scale: Annotated[float, _SCALE_FIELD] = 1.0,
        x: Annotated[float, _ANCHOR_X_FIELD] = 0.5,
        y: Annotated[float, _ANCHOR_Y_FIELD] = 1.0,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Composite an RGBA foreground image onto a background image as PNG."""
        job_id, output_path = media.allocate_artifact(store, "images")
        work = _run_composite(
            store,
            http_client,
            output_path,
            _CompositeRequest(
                background=background,
                foreground=foreground,
                options=CompositeOptions(scale=scale, x=x, y=y),
            ),
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="images",
                work=work,
                handled_errors=_COMPOSITE_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (start_image_composite,)
