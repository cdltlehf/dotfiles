# SPDX-License-Identifier: Beerware
"""ONNX-based image foreground and background separation tool."""

import asyncio
import dataclasses
import io
import pathlib
import threading
from typing import Annotated, Final, Literal, Protocol

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import numpy as np
import onnxruntime as ort
from PIL import Image as PilImage
from PIL import ImageOps as PilImageOps
import pydantic

from mcp_server import media
from mcp_server import tool

type BackgroundOutput = Literal["foreground", "background", "mask"]

_DEFAULT_INPUT_SIZE: Final[int] = 1024
_NORMALIZE_MEAN: Final[float] = 0.5
_NORMALIZE_STD: Final[float] = 1.0
_MIN_MASK_RANGE: Final[float] = 1e-6
_MAX_UINT8: Final[float] = 255.0
_EXPECTED_RANK_4: Final[int] = 4
_EXPECTED_RANK_2: Final[int] = 2
_BACKGROUND_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    ValueError,
)

_IMAGE_SOURCE_FIELD = pydantic.Field(
    description="Source image HTTP/HTTPS URL or completed image job ID.",
)
_OUTPUT_FIELD = pydantic.Field(
    description=(
        "Output image mode: 'foreground' returns an RGBA transparent PNG "
        "keeping the foreground; 'background' returns an RGBA transparent PNG "
        "keeping the background; 'mask' returns a grayscale alpha mask PNG."
    ),
)


class _InputMeta(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def shape(self) -> list[int | str | None]: ...


class OnnxSession(Protocol):
    """Minimal protocol for an ONNX Runtime inference session."""

    def get_inputs(self) -> list[_InputMeta]:
        """Return input tensor metadata."""

    def run(
        self,
        output_names: list[str] | None,
        input_feed: dict[str, np.ndarray],
    ) -> list[np.ndarray]:
        """Execute inference and return output tensors."""


@dataclasses.dataclass(slots=True, kw_only=True)
class _SessionState:
    model_path: pathlib.Path
    session: OnnxSession | None = None
    lock: threading.Lock = dataclasses.field(default_factory=threading.Lock)

    def get_session(self) -> OnnxSession:
        with self.lock:
            if self.session is None:
                self.session = ort.InferenceSession(
                    str(self.model_path),
                    providers=["CPUExecutionProvider"],
                )
            return self.session


def _resolve_input_size(input_meta: _InputMeta) -> tuple[int, int]:
    shape = input_meta.shape
    if len(shape) == _EXPECTED_RANK_4:
        height, width = shape[2], shape[3]
        if (
            isinstance(width, int)
            and width > 0
            and isinstance(height, int)
            and height > 0
        ):
            return width, height
    return _DEFAULT_INPUT_SIZE, _DEFAULT_INPUT_SIZE


def _preprocess(
    image: PilImage.Image,
    size: tuple[int, int],
) -> np.ndarray:
    resized = image.convert("RGB").resize(size, PilImage.Resampling.BILINEAR)
    array = np.asarray(resized, dtype=np.float32) / _MAX_UINT8
    normalized = (array - _NORMALIZE_MEAN) / _NORMALIZE_STD
    chw = np.transpose(normalized, (2, 0, 1))
    return np.expand_dims(chw, axis=0)


def _extract_mask(
    raw: np.ndarray,
    original_size: tuple[int, int],
) -> PilImage.Image:
    pred = np.asarray(raw, dtype=np.float32)
    while pred.ndim > _EXPECTED_RANK_2:
        pred = pred[0]
    if pred.ndim != _EXPECTED_RANK_2:
        raise ValueError(
            f"Unexpected ONNX mask output shape: {raw.shape}.",
        )
    low = float(pred.min())
    high = float(pred.max())
    if high - low < _MIN_MASK_RANGE:
        scaled = np.zeros_like(pred, dtype=np.uint8)
    else:
        scaled = ((pred - low) / (high - low) * _MAX_UINT8).astype(np.uint8)
    mask = PilImage.fromarray(scaled, mode="L")
    if mask.size != original_size:
        mask = mask.resize(original_size, PilImage.Resampling.BILINEAR)
    return mask


def remove_background_bytes(
    session: OnnxSession,
    image_bytes: bytes,
    output: BackgroundOutput = "foreground",
) -> bytes:
    """Separate foreground from background using ``session`` and return PNG."""
    input_meta = session.get_inputs()[0]
    input_size = _resolve_input_size(input_meta)
    with PilImage.open(io.BytesIO(image_bytes)) as opened:
        rgb = opened.convert("RGB")
        original_size = rgb.size
        tensor = _preprocess(rgb, input_size)
    outputs = session.run(None, {input_meta.name: tensor})
    if not outputs:
        raise ValueError("ONNX model returned no output tensors.")
    mask = _extract_mask(outputs[0], original_size)
    buf = io.BytesIO()
    if output == "mask":
        mask.save(buf, format="PNG")
    else:
        rgba = rgb.convert("RGBA")
        alpha = PilImageOps.invert(mask) if output == "background" else mask
        rgba.putalpha(alpha)
        rgba.save(buf, format="PNG")
    return buf.getvalue()


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _RemoveBackgroundRequest:
    source: str
    output: BackgroundOutput


async def _run_remove_background(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    state: _SessionState,
    output_path: pathlib.Path,
    request: _RemoveBackgroundRequest,
) -> None:
    image_bytes, _, _ = await media.fetch_media(
        store,
        http_client,
        media.FetchMediaArgs(
            source=request.source,
            expected_kind="images",
            max_bytes=media.MAX_IMAGE_BYTES,
        ),
    )

    def process() -> bytes:
        session = state.get_session()
        return remove_background_bytes(session, image_bytes, request.output)

    rendered = await asyncio.to_thread(process)
    await asyncio.to_thread(output_path.write_bytes, rendered)


def build_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    model_path: pathlib.Path,
) -> tuple[tool.Tool, ...]:
    """Build the ONNX image cutout MCP tool."""
    state = _SessionState(model_path=model_path)

    async def start_image_cutout(
        image: Annotated[str, _IMAGE_SOURCE_FIELD],
        output: Annotated[BackgroundOutput, _OUTPUT_FIELD] = "foreground",
        *,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Separate an image's foreground from its background as PNG."""
        job_id, output_path = media.allocate_artifact(store, "images")
        work = _run_remove_background(
            store,
            http_client,
            state,
            output_path,
            _RemoveBackgroundRequest(source=image, output=output),
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="images",
                work=work,
                handled_errors=_BACKGROUND_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (start_image_cutout,)
