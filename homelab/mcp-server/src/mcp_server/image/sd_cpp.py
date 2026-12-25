# SPDX-License-Identifier: Beerware
"""Non-OpenAI adapter helpers for stable-diffusion.cpp backends."""

import base64
import dataclasses
import json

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
    hr_steps: int | None = pydantic.Field(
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


@dataclasses.dataclass(frozen=True)
class HiresRequest:
    """Parameters for an sdapi /sdapi/v1/txt2img generation request."""

    prompt: str
    negative_prompt: str
    width: int
    height: int
    hires: HiresOptions | None = None
    seed: int | None = None


def inject_extra_args(
    prompt: str,
    *,
    negative_prompt: str = "",
    strength: float | None = None,
    seed: int | None = None,
) -> str:
    """Append stable-diffusion.cpp inline extra args to prompt when set."""
    candidates: tuple[tuple[str, pydantic.JsonValue | None], ...] = (
        ("negative_prompt", negative_prompt or None),
        ("strength", strength),
        ("seed", seed),
    )
    extra = {key: value for key, value in candidates if value is not None}
    if not extra:
        return prompt
    return (
        f"{prompt} <sd_cpp_extra_args>{json.dumps(extra)}</sd_cpp_extra_args>"
    )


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
        ("hr_steps", hires.hr_steps if hires is not None else None),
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


async def generate_hires(
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    spec: HiresRequest,
) -> bytes:
    """Generate an image via sd-server's /sdapi/v1/txt2img hires fix."""
    base_url = _build_sdapi_base_url(str(image_client.base_url))
    response = await http_client.post(
        f"{base_url}/sdapi/v1/txt2img",
        headers={"Authorization": f"Bearer {image_client.api_key}"},
        json=_build_hires_payload(spec),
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
