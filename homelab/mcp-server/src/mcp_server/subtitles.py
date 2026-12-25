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
_WEBVTT_HEADER: Final[re.Pattern[str]] = re.compile(r"^WEBVTT(?:\s|$)")

_VIDEO_SOURCE_FIELD = pydantic.Field(
    description="Source video: an HTTP/HTTPS URL or a completed video ID.",
)
_SUBTITLES_FIELD = pydantic.Field(
    description="Raw SRT or WebVTT subtitle text to burn into the video.",
)


class SubtitleStyle(pydantic.BaseModel):
    """Styling options for burned-in subtitles with 9:16-safe defaults."""

    font: str | None = pydantic.Field(
        default=None,
        description=(
            "Font family name available in /data/fonts or system fonts. "
            "Omit to use the system default font."
        ),
    )
    font_size: int = pydantic.Field(
        default=24,
        ge=8,
        le=128,
        description="Subtitle font size in points.",
    )
    margin_v: int = pydantic.Field(
        default=120,
        ge=0,
        le=600,
        description="Vertical margin in pixels (bottom safe zone for 9:16).",
    )
    bold: bool = pydantic.Field(
        default=True,
        description="Render subtitle text in bold.",
    )
    outline: float = pydantic.Field(
        default=2.0,
        ge=0.0,
        le=10.0,
        description="Outline thickness around glyphs for legibility.",
    )
    shadow: float = pydantic.Field(
        default=1.0,
        ge=0.0,
        le=10.0,
        description="Drop shadow distance.",
    )
    alignment: int = pydantic.Field(
        default=2,
        ge=1,
        le=9,
        description="ASS alignment (2 = bottom center, 5 = middle, 8 = top).",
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


def _parse_font_families(raw: bytes) -> set[str]:
    families: set[str] = set()
    for line in raw.decode(errors="replace").splitlines():
        for part in line.split(","):
            name = part.strip().casefold()
            if name:
                families.add(name)
    return families


def _list_font_files(fonts_dir: pathlib.Path) -> list[pathlib.Path]:
    if not fonts_dir.is_dir():
        return []
    return sorted(
        path
        for path in fonts_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in _FONT_EXTENSIONS
    )


async def _list_font_families(fonts_dir: pathlib.Path) -> set[str]:
    families: set[str] = set()
    try:
        system_out = await media.run_process("fc-list", ":", "family")
    except (FileNotFoundError, RuntimeError) as error:
        raise ValueError(
            "Font lookup failed because fontconfig (fc-list) is unavailable.",
        ) from error
    families.update(_parse_font_families(system_out))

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
        families.update(_parse_font_families(query_out))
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
            f"Font '{cleaned}' was not found in {fonts_dir} or system fonts.",
        )
    return cleaned


def _build_force_style(style: SubtitleStyle, font_name: str | None) -> str:
    parts = [
        f"FontSize={style.font_size}",
        f"Bold={-1 if style.bold else 0}",
        f"Outline={style.outline:g}",
        f"Shadow={style.shadow:g}",
        f"MarginV={style.margin_v}",
        f"Alignment={style.alignment}",
    ]
    if font_name is not None:
        parts.insert(0, f"FontName={font_name}")
    return ",".join(parts)


def _build_subtitle_filter(
    subtitle_path: pathlib.Path,
    fonts_dir: pathlib.Path,
    style: SubtitleStyle,
    font_name: str | None,
) -> str:
    options = [f"filename={_escape_filter_value(str(subtitle_path))}"]
    if fonts_dir.is_dir():
        options.append(f"fontsdir={_escape_filter_value(str(fonts_dir))}")
    force_style = _build_force_style(style, font_name)
    options.append(f"force_style='{force_style}'")
    return f"subtitles={':'.join(options)}"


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


async def _burn_subtitles(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    request: tuple[str, str, SubtitleStyle],
) -> None:
    video_source, raw_subtitles, style = request
    extension = _detect_subtitle_extension(raw_subtitles)
    fonts_dir = store.media_dir / "fonts"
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
        rendered = tmp / "output.mp4"
        subtitle_filter = _build_subtitle_filter(
            subtitle_path,
            fonts_dir,
            style,
            font_name,
        )
        cmd = _build_burn_command(video_path, rendered, subtitle_filter)
        await media.run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def build_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> tuple[tool.Tool, ...]:
    """Build subtitle burn-in tools."""
    handled_errors = video.MEDIA_JOB_ERRORS

    async def start_burn_subtitles(
        video: Annotated[str, _VIDEO_SOURCE_FIELD],
        subtitles: Annotated[str, _SUBTITLES_FIELD],
        *,
        style: SubtitleStyle | None = None,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Burn SRT/VTT subtitles into a video; poll with get_job_result."""
        resolved_style = style or SubtitleStyle()
        job_id, output_path = media.allocate_artifact(store, "videos")
        work = _burn_subtitles(
            store,
            http_client,
            output_path,
            (video, subtitles, resolved_style),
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

    return (start_burn_subtitles,)
