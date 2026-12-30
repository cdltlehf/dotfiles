# SPDX-License-Identifier: Beerware
"""Non-OpenAI adapter helpers for stable-diffusion.cpp backends."""

import base64
import dataclasses
import http

import httpx
import openai
import pydantic


class HiresOptions(pydantic.BaseModel):
    """Options for two-pass hires fix image generation."""

    scale: float | None = pydantic.Field(
        default=None,
        gt=1.0,
        le=4.0,
        description=(
            "Upscale multiplier (1.0 < scale <= 4.0); generates at "
            "size / scale and upscales back to target dimensions."
        ),
    )
    hires_steps: int | None = pydantic.Field(
        default=None,
        gt=0,
        le=50,
        description="Sampling steps for the second-pass hires fix.",
    )
    denoising_strength: float | None = pydantic.Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Denoising strength for the second-pass hires fix.",
    )
    upscaler: str | None = pydantic.Field(
        default=None,
        description="Upscaler name or filename for the second-pass hires fix.",
    )


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class HiresRequest:
    """Parameters for an sdapi /sdapi/v1/txt2img generation request."""

    prompt: str
    negative_prompt: str
    width: int
    height: int
    hires: HiresOptions | None = None
    seed: int | None = None


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class EditRequest:
    """Parameters for an sdapi /sdapi/v1/img2img edit request."""

    prompt: str
    negative_prompt: str
    width: int
    height: int
    strength: float | None = None
    seed: int | None = None
    invert_mask: bool = False


def _build_sdapi_base_url(openai_base_url: str) -> str:
    return openai_base_url.rstrip("/").removesuffix("/v1")


def _snap_dim(value: int, scale: float) -> int:
    return max(round(value / scale / 8) * 8, 8)


def _build_hires_payload(spec: HiresRequest) -> dict[str, pydantic.JsonValue]:
    hires = spec.hires
    scale = hires.scale if hires is not None else None
    width = _snap_dim(spec.width, scale) if scale is not None else spec.width
    height = _snap_dim(spec.height, scale) if scale is not None else spec.height
    payload: dict[str, pydantic.JsonValue] = {
        "prompt": spec.prompt,
        "width": width,
        "height": height,
        "enable_hr": hires is not None,
    }
    optional_fields: tuple[tuple[str, pydantic.JsonValue | None], ...] = (
        ("hr_scale", scale),
        ("hr_steps", hires.hires_steps if hires is not None else None),
        (
            "denoising_strength",
            hires.denoising_strength if hires is not None else None,
        ),
        ("hr_upscaler", hires.upscaler if hires is not None else None),
        ("negative_prompt", spec.negative_prompt or None),
        ("seed", spec.seed),
    )
    payload.update({
        key: value for key, value in optional_fields if value is not None
    })
    return payload


def _build_edit_payload(
    source_bytes: bytes,
    spec: EditRequest,
    *,
    mask_bytes: bytes | None = None,
) -> dict[str, pydantic.JsonValue]:
    payload: dict[str, pydantic.JsonValue] = {
        "prompt": spec.prompt,
        "init_images": [base64.b64encode(source_bytes).decode("ascii")],
        "width": spec.width,
        "height": spec.height,
    }
    optional_fields: tuple[tuple[str, pydantic.JsonValue | None], ...] = (
        ("denoising_strength", spec.strength),
        ("negative_prompt", spec.negative_prompt or None),
        ("seed", spec.seed),
    )
    payload.update({
        key: value for key, value in optional_fields if value is not None
    })
    if mask_bytes is not None:
        payload["mask"] = base64.b64encode(mask_bytes).decode("ascii")
        payload["inpainting_mask_invert"] = int(spec.invert_mask)
    return payload


async def _post_sdapi_image(
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    endpoint: str,
    payload: dict[str, pydantic.JsonValue],
) -> bytes:
    base_url = _build_sdapi_base_url(str(image_client.base_url))
    response = await http_client.post(
        f"{base_url}{endpoint}",
        headers={"Authorization": f"Bearer {image_client.api_key}"},
        json=payload,
    )
    if response.status_code in {404, 405}:
        raise ValueError("Backend does not support sdapi image extensions.")
    response.raise_for_status()
    data = response.json()
    images = data.get("images") if isinstance(data, dict) else None
    if (
        not isinstance(images, list)
        or not images
        or not isinstance(images[0], str)
    ):
        raise ValueError("Missing image data in sdapi response.")
    return base64.b64decode(images[0])


async def generate_hires(
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    spec: HiresRequest,
) -> bytes:
    """Generate an image via sd-server's /sdapi/v1/txt2img hires fix."""
    return await _post_sdapi_image(
        image_client,
        http_client,
        "/sdapi/v1/txt2img",
        _build_hires_payload(spec),
    )


_PROGRESS_TIMEOUT_SECONDS: float = 2.0


async def fetch_progress(
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
) -> tuple[float, float | None] | None:
    """Return ``(progress, eta_relative)`` from ``/sdapi/v1/progress``."""
    base_url = _build_sdapi_base_url(str(image_client.base_url))
    response = await http_client.get(
        f"{base_url}/sdapi/v1/progress",
        params={"skip_current_image": "true"},
        headers={"Authorization": f"Bearer {image_client.api_key}"},
        timeout=_PROGRESS_TIMEOUT_SECONDS,
    )
    if response.status_code != http.HTTPStatus.OK:
        return None
    data = response.json()
    if not isinstance(data, dict):
        return None
    raw = data.get("progress")
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    raw_eta = data.get("eta_relative")
    eta = (
        float(raw_eta)
        if not isinstance(raw_eta, bool)
        and isinstance(raw_eta, int | float)
        and raw_eta > 0
        else None
    )
    return (min(1.0, max(0.0, float(raw))), eta)


async def edit_image(
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    source_bytes: bytes,
    spec: EditRequest,
    *,
    mask_bytes: bytes | None = None,
) -> bytes:
    """Edit an image via sd-server's /sdapi/v1/img2img endpoint."""
    return await _post_sdapi_image(
        image_client,
        http_client,
        "/sdapi/v1/img2img",
        _build_edit_payload(source_bytes, spec, mask_bytes=mask_bytes),
    )
