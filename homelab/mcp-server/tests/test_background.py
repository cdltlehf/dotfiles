# SPDX-License-Identifier: Beerware
"""Unit tests for ONNX background removal."""

import asyncio
import dataclasses
import io
import pathlib

import numpy as np
from PIL import Image as PilImage

from mcp_server import app
from mcp_server import settings
from mcp_server.image import background


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _FakeInput:
    name: str
    shape: list[int | str | None]


class _FakeSession:
    def __init__(self, shape: list[int | str | None]) -> None:
        self._input = _FakeInput(name="input", shape=shape)
        self.last_input_shape: tuple[int, ...] | None = None

    def get_inputs(self) -> list[_FakeInput]:
        return [self._input]

    def run(
        self,
        output_names: list[str] | None,
        input_feed: dict[str, np.ndarray],
    ) -> list[np.ndarray]:
        del output_names
        tensor = input_feed[self._input.name]
        self.last_input_shape = tensor.shape
        height, width = tensor.shape[2], tensor.shape[3]
        mask = np.zeros((1, 1, height, width), dtype=np.float32)
        mask[
            :,
            :,
            height // 4 : 3 * height // 4,
            width // 4 : 3 * width // 4,
        ] = 1.0
        return [mask]


def _make_png(size: tuple[int, int] = (40, 20)) -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGB", size, (255, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


def test_remove_background_respects_fixed_shape_and_preserves_size() -> None:
    session = _FakeSession(shape=[1, 3, 16, 16])
    raw = _make_png((40, 20))

    foreground_bytes = background.remove_background_bytes(
        session,
        raw,
        output="foreground",
    )
    assert session.last_input_shape == (1, 3, 16, 16)
    with PilImage.open(io.BytesIO(foreground_bytes)) as img:
        assert img.mode == "RGBA"
        assert img.size == (40, 20)
        assert img.getpixel((0, 0))[3] == 0
        assert img.getpixel((20, 10))[3] == 255

    background_bytes = background.remove_background_bytes(
        session,
        raw,
        output="background",
    )
    with PilImage.open(io.BytesIO(background_bytes)) as img:
        assert img.mode == "RGBA"
        assert img.size == (40, 20)
        assert img.getpixel((0, 0))[3] == 255
        assert img.getpixel((20, 10))[3] == 0

    mask_bytes = background.remove_background_bytes(
        session,
        raw,
        output="mask",
    )
    with PilImage.open(io.BytesIO(mask_bytes)) as mask:
        assert mask.mode == "L"
        assert mask.size == (40, 20)
        assert mask.getpixel((0, 0)) == 0
        assert mask.getpixel((20, 10)) == 255


def test_remove_background_dynamic_shape_defaults_to_1024() -> None:
    session = _FakeSession(shape=[1, 3, "height", "width"])
    background.remove_background_bytes(session, _make_png((16, 16)))
    assert session.last_input_shape == (1, 3, 1024, 1024)


def test_remove_background_registered_only_when_model_path_set(
    tmp_path: pathlib.Path,
) -> None:
    disabled = settings.Settings(
        media_dir=tmp_path,
        web_cache_dir=tmp_path / "cache",
    )
    enabled = settings.Settings(
        media_dir=tmp_path,
        web_cache_dir=tmp_path / "cache",
        background_remove_model_path=tmp_path / "model.onnx",
    )

    async def tool_names(config: settings.Settings) -> set[str]:
        mcp = app.create_mcp(config)
        listed = await mcp.list_tools()
        return {item.name for item in listed}

    assert "start_image_cutout" not in asyncio.run(tool_names(disabled))
    assert "start_image_cutout" in asyncio.run(tool_names(enabled))
