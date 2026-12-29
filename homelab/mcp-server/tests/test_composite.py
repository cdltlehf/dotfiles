# SPDX-License-Identifier: Beerware
"""Unit tests for rule-based RGBA image compositing."""

import asyncio
import io
import pathlib

from PIL import Image as PilImage

from mcp_server import app
from mcp_server import settings
from mcp_server.image import composite


def _make_png(
    size: tuple[int, int],
    color: tuple[int, int, int, int],
) -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGBA", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_composite_places_foreground_and_handles_overflow() -> None:
    bg = _make_png((100, 100), (0, 0, 255, 255))
    fg = _make_png((20, 20), (255, 0, 0, 255))

    centered = composite.composite_image_bytes(
        bg,
        fg,
        composite.CompositeOptions(scale=0.5, x=0.5, y=0.5),
    )
    with PilImage.open(io.BytesIO(centered)) as img:
        assert img.mode == "RGBA"
        assert img.size == (100, 100)
        assert img.getpixel((5, 5)) == (0, 0, 255, 255)
        assert img.getpixel((50, 50)) == (255, 0, 0, 255)

    zoomed = composite.composite_image_bytes(
        bg,
        fg,
        composite.CompositeOptions(scale=1.5, x=0.5, y=1.0),
    )
    with PilImage.open(io.BytesIO(zoomed)) as img:
        assert img.size == (100, 100)
        assert img.getpixel((50, 95)) == (255, 0, 0, 255)


def test_composite_tool_is_always_registered(tmp_path: pathlib.Path) -> None:
    config = settings.Settings(
        media_dir=tmp_path,
        web_cache_dir=tmp_path / "cache",
    )

    async def tool_names() -> set[str]:
        mcp = app.create_mcp(config)
        return {item.name for item in await mcp.list_tools()}

    assert "start_image_composite" in asyncio.run(tool_names())
