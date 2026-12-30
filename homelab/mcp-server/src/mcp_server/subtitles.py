# SPDX-License-Identifier: Beerware
"""FFmpeg subtitle burn-in tool with 9:16-safe defaults and custom fonts."""

import asyncio
import pathlib
import re
import shutil
import tempfile
from typing import Annotated, Final

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic

from mcp_server import media
from mcp_server import tool
from mcp_server import video

_FONT_EXTENSIONS: Final[frozenset[str]] = frozenset({
    ".otf",
    ".ttc",
    ".ttf",
    ".woff",
    ".woff2",
})
_UNSAFE_FONT_CHARS: Final[re.Pattern[str]] = re.compile(r"[\r\n,:;'\"\\={}]")
_HEX_COLOR_PATTERN: Final[str] = r"^#[0-9a-fA-F]{6}$"
_LENGTH_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(%|px|vw|vh|vmin|vmax)?\s*$",
    re.IGNORECASE,
)
_SHADOW_ALPHA: Final[int] = 0x80
_WEBVTT_HEADER: Final[re.Pattern[str]] = re.compile(r"^WEBVTT(?:\s|$)")

_VIDEO_SOURCE_FIELD = pydantic.Field(
    description="Source video: an HTTP/HTTPS URL or a completed video ID.",
)
_SUBTITLES_FIELD = pydantic.Field(
    description="Raw SRT or WebVTT subtitle text to burn into the video.",
)


type SubtitleLength = int | str


class SubtitleStyle(pydantic.BaseModel):
    """Styling options for burned-in subtitles (centered by default)."""

    font: str | None = pydantic.Field(
        default=None,
        description=(
            "Optional font family name from list_subtitle_fonts. "
            "Omit to use the server default font."
        ),
    )
    font_size: SubtitleLength = pydantic.Field(
        default="3.7vh",
        description=(
            "Subtitle font size as pixels (int or '71px'), CSS viewport unit "
            "('3.7vh', '6.5vmin', '5vw', '3vmax'), or '%' of video height."
        ),
    )
    color: str = pydantic.Field(
        default="#FFFFFF",
        pattern=_HEX_COLOR_PATTERN,
        description="Subtitle text fill color as #RRGGBB hex.",
    )
    outline_color: str = pydantic.Field(
        default="#000000",
        pattern=_HEX_COLOR_PATTERN,
        description="Subtitle outline color as #RRGGBB hex.",
    )
    shadow_color: str = pydantic.Field(
        default="#000000",
        pattern=_HEX_COLOR_PATTERN,
        description="Subtitle drop shadow color as #RRGGBB hex (50% opacity).",
    )
    vertical_margin: SubtitleLength = pydantic.Field(
        default=0,
        description=(
            "Vertical margin as pixels (int or '180px'), CSS viewport unit "
            "('15vh', '5vmin'), or '%' of video height. "
            "0 keeps alignment=5 centered."
        ),
    )
    horizontal_margin: SubtitleLength = pydantic.Field(
        default=48,
        description=(
            "Left and right margin as pixels (int or '48px'), CSS viewport "
            "unit ('8vw', '5vmin'), or '%' of video width."
        ),
    )
    bold: bool = pydantic.Field(
        default=True,
        description="Render subtitle text in bold.",
    )
    outline: float = pydantic.Field(
        default=4.0,
        ge=0.0,
        le=20.0,
        description="Outline thickness in video pixels for legibility.",
    )
    shadow: float = pydantic.Field(
        default=1.5,
        ge=0.0,
        le=20.0,
        description="Drop shadow distance in video pixels.",
    )
    alignment: int = pydantic.Field(
        default=5,
        ge=1,
        le=9,
        description=(
            "ASS numpad alignment (5 = middle center default, "
            "2 = bottom center, 8 = top center)."
        ),
    )


def _detect_subtitle_extension(content: str) -> str:
    stripped = content.lstrip("\ufeff").lstrip()
    if not stripped:
        raise ValueError("Subtitles text must not be empty.")
    if _WEBVTT_HEADER.match(stripped):
        return ".vtt"
    return ".srt"


def _escape_filter_value(value: str) -> str:
    """Escape a filesystem path or value for FFmpeg filter options."""
    return (
        value
        .replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
        .replace(";", "\\;")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def _parse_font_families(raw: bytes) -> dict[str, str]:
    families: dict[str, str] = {}
    for line in raw.decode(errors="replace").splitlines():
        for part in line.split(","):
            display = part.strip()
            if display:
                families.setdefault(display.casefold(), display)
    return families


def _list_font_files(fonts_dir: pathlib.Path) -> list[pathlib.Path]:
    if not fonts_dir.is_dir():
        return []
    return sorted(
        path
        for path in fonts_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in _FONT_EXTENSIONS
    )


async def _list_font_families(fonts_dir: pathlib.Path) -> dict[str, str]:
    families: dict[str, str] = {}
    try:
        system_out = await media.run_process("fc-list", ":", "family")
    except (FileNotFoundError, RuntimeError) as error:
        raise ValueError(
            "Font lookup failed because fontconfig (fc-list) is unavailable.",
        ) from error
    for key, display in _parse_font_families(system_out).items():
        families.setdefault(key, display)

    font_files = await asyncio.to_thread(_list_font_files, fonts_dir)
    for font_file in font_files:
        try:
            query_out = await media.run_process(
                "fc-query",
                "--format=%{family}\n",
                str(font_file),
            )
        except FileNotFoundError, RuntimeError:
            continue
        for key, display in _parse_font_families(query_out).items():
            families.setdefault(key, display)
    return families


async def _validate_font(
    font: str | None,
    fonts_dir: pathlib.Path,
) -> str | None:
    if font is None:
        return None
    cleaned = font.strip()
    if not cleaned:
        return None
    if _UNSAFE_FONT_CHARS.search(cleaned):
        raise ValueError(
            f"Font name '{cleaned}' contains unsupported characters.",
        )
    available = await _list_font_families(fonts_dir)
    if cleaned.casefold() not in available:
        raise ValueError(
            f"Font '{cleaned}' was not found in {fonts_dir} or system fonts. "
            "Call list_subtitle_fonts to inspect available fonts.",
        )
    return cleaned


def _resolve_length(
    value: SubtitleLength,
    base_px: int,
    *,
    play_res: tuple[int, int],
    bounds: tuple[int, int],
    field_name: str,
) -> int:
    min_px, max_px = bounds
    width, height = play_res
    if isinstance(value, bool):
        raise TypeError(
            f"{field_name} must be a pixel integer or CSS length string.",
        )
    if isinstance(value, int):
        resolved = value
    else:
        match = _LENGTH_PATTERN.match(value)
        if not match:
            raise ValueError(
                f"Invalid {field_name} value '{value}'; use px int, 'Npx', "
                "'Nvw', 'Nvh', 'Nvmin', 'Nvmax', or 'N%'.",
            )
        amount = float(match.group(1))
        unit = (match.group(2) or "px").lower()
        unit_base = {
            "vw": width,
            "vh": height,
            "vmin": min(width, height),
            "vmax": max(width, height),
            "%": base_px,
        }.get(unit)
        resolved = (
            round(unit_base * (amount / 100.0))
            if unit_base is not None
            else round(amount)
        )
    if not (min_px <= resolved <= max_px):
        raise ValueError(
            f"{field_name} resolved to {resolved}px, outside "
            f"[{min_px}, {max_px}].",
        )
    return resolved


def _hex_to_ass_color(value: str, *, alpha: int = 0) -> str:
    red = value[1:3]
    green = value[3:5]
    blue = value[5:7]
    return f"&H{alpha:02X}{blue}{green}{red}".upper()


def _build_ass_style_line(
    style: SubtitleStyle,
    font_name: str | None,
    play_res: tuple[int, int],
) -> str:
    width, height = play_res
    family = font_name or "sans-serif"
    bold = -1 if style.bold else 0
    font_size = _resolve_length(
        style.font_size,
        height,
        play_res=play_res,
        bounds=(8, 200),
        field_name="font_size",
    )
    vertical_margin = _resolve_length(
        style.vertical_margin,
        height,
        play_res=play_res,
        bounds=(0, 800),
        field_name="vertical_margin",
    )
    horizontal_margin = _resolve_length(
        style.horizontal_margin,
        width,
        play_res=play_res,
        bounds=(0, 400),
        field_name="horizontal_margin",
    )
    primary = _hex_to_ass_color(style.color)
    outline = _hex_to_ass_color(style.outline_color)
    shadow = _hex_to_ass_color(style.shadow_color, alpha=_SHADOW_ALPHA)
    return (
        f"Style: Default,{family},{font_size},"
        f"{primary},{primary},{outline},{shadow},"
        f"{bold},0,0,0,100,100,0,0,1,"
        f"{style.outline:g},{style.shadow:g},{style.alignment},"
        f"{horizontal_margin},{horizontal_margin},{vertical_margin},1"
    )


def _patch_ass_document(
    ass_text: str,
    play_res: tuple[int, int],
    style: SubtitleStyle,
    font_name: str | None,
) -> str:
    width, height = play_res
    style_line = _build_ass_style_line(style, font_name, play_res)
    out: list[str] = []
    for line in ass_text.splitlines():
        if line.startswith(("PlayResX:", "PlayResY:", "WrapStyle:")):
            continue
        if line.startswith("Style: Default,"):
            out.append(style_line)
            continue
        out.append(line)
        if line.strip() == "[Script Info]":
            out.extend((
                f"PlayResX: {width}",
                f"PlayResY: {height}",
                "WrapStyle: 0",
            ))
    return "\n".join(out) + "\n"


def _build_subtitle_filter(
    subtitle_path: pathlib.Path,
    fonts_dir: pathlib.Path,
) -> str:
    options = [f"filename={_escape_filter_value(str(subtitle_path))}"]
    if fonts_dir.is_dir():
        options.append(f"fontsdir={_escape_filter_value(str(fonts_dir))}")
    return f"ass={':'.join(options)}"


def _build_burn_command(
    video_path: pathlib.Path,
    rendered_path: pathlib.Path,
    subtitle_filter: str,
) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-vf",
        subtitle_filter,
        *video.H264_ARGS,
        "-c:a",
        "copy",
        str(rendered_path),
    ]


async def _prepare_ass_file(
    subtitle_path: pathlib.Path,
    video_path: pathlib.Path,
    style: SubtitleStyle,
    font_name: str | None,
) -> pathlib.Path:
    play_res = await video.probe_dimensions(video_path)
    ass_path = subtitle_path.with_suffix(".ass")
    await media.run_process(
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(subtitle_path),
        str(ass_path),
    )
    raw_ass = await asyncio.to_thread(ass_path.read_text, encoding="utf-8")
    patched_ass = _patch_ass_document(raw_ass, play_res, style, font_name)
    await asyncio.to_thread(
        ass_path.write_text,
        patched_ass,
        encoding="utf-8",
    )
    return ass_path


async def _burn_subtitles(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    request: tuple[str, str, SubtitleStyle],
    fonts_dir: pathlib.Path,
) -> None:
    video_source, raw_subtitles, style = request
    extension = _detect_subtitle_extension(raw_subtitles)
    font_name = await _validate_font(style.font, fonts_dir)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        video_path = await media.fetch_media_file(
            store,
            http_client,
            media.FetchMediaArgs(
                source=video_source,
                expected_kind="videos",
                max_bytes=video.MAX_VIDEO_BYTES,
            ),
            tmp,
        )
        subtitle_path = tmp / f"subtitles{extension}"
        cleaned_text = raw_subtitles.lstrip("\ufeff")
        await asyncio.to_thread(
            subtitle_path.write_text,
            cleaned_text,
            encoding="utf-8",
        )
        ass_path = await _prepare_ass_file(
            subtitle_path,
            video_path,
            style,
            font_name,
        )
        rendered = tmp / "output.mp4"
        subtitle_filter = _build_subtitle_filter(ass_path, fonts_dir)
        cmd = _build_burn_command(video_path, rendered, subtitle_filter)
        await media.run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


class SubtitleFontList(pydantic.BaseModel):
    """Represents font families available for subtitle burn-in."""

    fonts: list[str]


def build_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    default_font: str = "",
    fonts_dir: pathlib.Path | None = None,
) -> tuple[tool.Tool, ...]:
    """Build subtitle font listing and burn-in tools."""
    handled_errors = video.MEDIA_JOB_ERRORS
    resolved_fonts_dir = fonts_dir or (store.media_dir / "fonts")

    async def list_subtitle_fonts() -> SubtitleFontList:
        """List font families available in fonts_dir and system fonts."""
        families = await _list_font_families(resolved_fonts_dir)
        return SubtitleFontList(
            fonts=sorted(families.values(), key=str.casefold),
        )

    async def start_burn_subtitles(
        video: Annotated[str, _VIDEO_SOURCE_FIELD],
        subtitles: Annotated[str, _SUBTITLES_FIELD],
        *,
        style: SubtitleStyle | None = None,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Burn SRT/VTT subtitles onto a video; defaults to centered white text.

        Use `style` to customize font, size, text/outline/shadow colors,
        thickness, alignment, and margins. Poll with get_job_result.
        """
        resolved_style = style or SubtitleStyle()
        if resolved_style.font is None and default_font:
            resolved_style = resolved_style.model_copy(
                update={"font": default_font},
            )
        job_id, output_path = media.allocate_artifact(store, "videos")
        work = _burn_subtitles(
            store,
            http_client,
            output_path,
            (video, subtitles, resolved_style),
            resolved_fonts_dir,
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="videos",
                work=work,
                handled_errors=handled_errors,
                wait_seconds=wait_seconds,
            ),
        )

    return (list_subtitle_fonts, start_burn_subtitles)
