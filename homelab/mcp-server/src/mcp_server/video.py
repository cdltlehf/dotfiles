# SPDX-License-Identifier: MIT
"""Atomic FFmpeg video tools: probe, image-to-video, concat, and audio merge."""

import asyncio
import dataclasses
import json
import pathlib
import shutil
import tempfile
from typing import Annotated, Final, Literal

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic

from mcp_server import media

_MAX_IMAGE_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_AUDIO_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_VIDEO_BYTES: Final[int] = 200 * 1024 * 1024
_FFMPEG_TIMEOUT: Final[float] = 600.0
_H264_ARGS: Final[tuple[str, ...]] = (
    "-c:v",
    "libx264",
    "-preset",
    "veryfast",
    "-pix_fmt",
    "yuv420p",
    "-movflags",
    "+faststart",
)
_MEDIA_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    RuntimeError,
    TimeoutError,
    ValueError,
)


class MediaInfo(pydantic.BaseModel):
    """Probed metadata for a media file."""

    duration: float
    width: int | None = None
    height: int | None = None
    has_video: bool
    has_audio: bool


FitMode = Literal["contain", "cover", "stretch"]
TransitionKind = Literal[
    "none",
    "fade",
    "fadeblack",
    "dissolve",
    "slideleft",
    "slideright",
    "wipeleft",
    "wiperight",
]

_IMAGE_SOURCE_FIELD = pydantic.Field(
    description="Source image: an HTTP/HTTPS URL or a completed image ID.",
)
_AUDIO_SOURCE_FIELD = pydantic.Field(
    description="Source audio: an HTTP/HTTPS URL or a generated audio ID.",
)
_VIDEO_SOURCE_FIELD = pydantic.Field(
    description="Source video: an HTTP/HTTPS URL or a completed video ID.",
)
_ANY_MEDIA_SOURCE_FIELD = pydantic.Field(
    description="Media HTTP/HTTPS URL or generated media ID.",
)
_AUDIO_LIST_FIELD = pydantic.Field(
    min_length=2,
    max_length=20,
    description="Ordered list of audio URLs or audio IDs to concatenate.",
)
_GAP_SECONDS_FIELD = pydantic.Field(
    ge=0.0,
    le=10.0,
    description="Silence gap in seconds inserted between audio clips.",
)
_VIDEO_LIST_FIELD = pydantic.Field(
    min_length=2,
    max_length=20,
    description="Ordered list of video URLs or video IDs to concatenate.",
)
_TRANSITION_SECONDS_FIELD = pydantic.Field(
    gt=0.0,
    le=2.0,
    description="Transition duration in seconds when transition is 'fade'.",
)


class ClipOptions(pydantic.BaseModel):
    """Rendering options for turning an image or color into an MP4 clip."""

    duration: float = pydantic.Field(
        default=3.0,
        gt=0.0,
        le=300.0,
        description="Clip duration in seconds.",
    )
    width: int = pydantic.Field(
        default=1280,
        gt=0,
        le=1920,
        multiple_of=2,
        description="Output video width in pixels (even, max 1920).",
    )
    height: int = pydantic.Field(
        default=720,
        gt=0,
        le=1920,
        multiple_of=2,
        description="Output video height in pixels (even, max 1920).",
    )
    fps: int = pydantic.Field(
        default=24,
        ge=1,
        le=60,
        description="Output video frame rate.",
    )
    fit: FitMode = "contain"
    background_color: str = pydantic.Field(
        default="#000000",
        pattern=r"^#[0-9a-fA-F]{6}$",
        description="Padding color as #RRGGBB hex for 'contain' fit.",
    )


@dataclasses.dataclass(frozen=True)
class _ConcatOptions:
    videos: list[str]
    transition: TransitionKind
    transition_seconds: float


async def _run_process(*args: str) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(_FFMPEG_TIMEOUT):
            stdout, stderr = await proc.communicate()
    except (TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        detail = stderr.decode(errors="replace").strip()
        raise RuntimeError(f"{args[0]} failed: {detail or proc.returncode}")
    return stdout


async def _probe_path(path: pathlib.Path) -> MediaInfo:
    stdout = await _run_process(
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    )
    payload = json.loads(stdout.decode())
    fmt = payload.get("format", {})
    raw_duration = fmt.get("duration")
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"Media duration unavailable ({raw_duration or 'empty'}).",
        ) from error
    if duration <= 0:
        raise ValueError("Media duration must be positive.")

    streams = payload.get("streams", [])
    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"),
        None,
    )
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    return MediaInfo(
        duration=duration,
        width=video_stream.get("width") if video_stream else None,
        height=video_stream.get("height") if video_stream else None,
        has_video=video_stream is not None,
        has_audio=has_audio,
    )


def _scale_filter(options: ClipOptions) -> str:
    w, h = options.width, options.height
    if options.fit == "cover":
        return (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},setsar=1,fps={options.fps},format=yuv420p"
        )
    if options.fit == "stretch":
        return f"scale={w}:{h},setsar=1,fps={options.fps},format=yuv420p"
    return (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={options.background_color},"
        f"setsar=1,fps={options.fps},format=yuv420p"
    )


async def _render_image_clip(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    image: str | None,
    options: ClipOptions,
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        rendered = tmp / "output.mp4"
        if image is None:
            color_src = (
                f"color=c={options.background_color}:"
                f"s={options.width}x{options.height}:"
                f"r={options.fps}:d={options.duration:.6f}"
            )
            await _run_process(
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                color_src,
                *_H264_ARGS,
                str(rendered),
            )
        else:
            data, _, _ = await media.fetch_media(
                store,
                http_client,
                image,
                expected_kind="images",
                max_bytes=_MAX_IMAGE_BYTES,
            )
            img_path = tmp / "input.png"
            await asyncio.to_thread(img_path.write_bytes, data)
            await _run_process(
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-t",
                f"{options.duration:.6f}",
                "-i",
                str(img_path),
                "-vf",
                _scale_filter(options),
                *_H264_ARGS,
                str(rendered),
            )
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def _build_concat_command(
    clip_paths: list[pathlib.Path],
    infos: list[MediaInfo],
    rendered: pathlib.Path,
    options: _ConcatOptions,
) -> list[str]:
    base_w = infos[0].width or 1280
    base_h = infos[0].height or 720
    cmd = ["ffmpeg", "-y"]
    for path in clip_paths:
        cmd.extend(["-i", str(path)])

    filters = [
        f"[{i}:v]scale={base_w}:{base_h}:force_original_aspect_ratio=decrease,"
        f"pad={base_w}:{base_h}:(ow-iw)/2:(oh-ih)/2:color=#000000,"
        f"setsar=1,format=yuv420p[v{i}]"
        for i in range(len(clip_paths))
    ]
    if options.transition != "none":
        prev = "[v0]"
        elapsed = 0.0
        for index in range(1, len(clip_paths)):
            prev_dur = infos[index - 1].duration
            fade = min(
                options.transition_seconds,
                prev_dur * 0.4,
                infos[index].duration * 0.4,
            )
            elapsed += prev_dur - fade
            out = "[vout]" if index == len(clip_paths) - 1 else f"[vx{index}]"
            filters.append(
                f"{prev}[v{index}]xfade=transition={options.transition}:"
                f"duration={fade:.6f}:offset={max(0.0, elapsed):.6f}{out}",
            )
            prev = out
    else:
        inputs = "".join(f"[v{i}]" for i in range(len(clip_paths)))
        filters.append(f"{inputs}concat=n={len(clip_paths)}:v=1:a=0[vout]")

    cmd.extend([
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        *_H264_ARGS,
        str(rendered),
    ])
    return cmd


async def _render_concat(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    options: _ConcatOptions,
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        clip_paths: list[pathlib.Path] = []
        infos: list[MediaInfo] = []
        for index, source in enumerate(options.videos):
            data, _, _ = await media.fetch_media(
                store,
                http_client,
                source,
                expected_kind="videos",
                max_bytes=_MAX_VIDEO_BYTES,
            )
            clip_path = tmp / f"clip_{index}.mp4"
            await asyncio.to_thread(clip_path.write_bytes, data)
            clip_paths.append(clip_path)
            infos.append(await _probe_path(clip_path))

        rendered = tmp / "output.mp4"
        cmd = _build_concat_command(clip_paths, infos, rendered, options)
        await _run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def _register_probe(
    server: mcpserver.MCPServer[object],
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> None:
    @server.tool()
    async def probe_media(
        source: Annotated[str, _ANY_MEDIA_SOURCE_FIELD],
    ) -> MediaInfo:
        """Inspect duration, dimensions, and stream presence of media."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data, name = await media.fetch_any_media(
                store,
                http_client,
                source,
                max_bytes=_MAX_VIDEO_BYTES,
            )
            suffix = pathlib.PurePosixPath(name).suffix or ".bin"
            path = pathlib.Path(tmpdir) / f"probe{suffix}"
            await asyncio.to_thread(path.write_bytes, data)
            return await _probe_path(path)


def _register_clips(
    server: mcpserver.MCPServer[object],
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> None:
    @server.tool()
    async def start_image_to_video(
        image: Annotated[str | None, _IMAGE_SOURCE_FIELD] = None,
        *,
        options: ClipOptions | None = None,
    ) -> media.JobStatus:
        """Start an async job turning an image (or blank color) into MP4."""
        await asyncio.sleep(0)
        job_id, output_path = media.new_artifact(store, "videos")
        work = _render_image_clip(
            store,
            http_client,
            output_path,
            image,
            options or ClipOptions(),
        )
        return media.submit_job(
            store,
            job_id,
            "videos",
            work,
            handled_errors=_MEDIA_JOB_ERRORS,
        )

    @server.tool()
    async def start_concat_videos(
        videos: Annotated[list[str], _VIDEO_LIST_FIELD],
        *,
        transition: TransitionKind = "none",
        transition_seconds: Annotated[float, _TRANSITION_SECONDS_FIELD] = 0.5,
    ) -> media.JobStatus:
        """Start an async job concatenating video clips in sequence."""
        await asyncio.sleep(0)
        job_id, output_path = media.new_artifact(store, "videos")
        options = _ConcatOptions(
            videos=videos,
            transition=transition,
            transition_seconds=transition_seconds,
        )
        work = _render_concat(store, http_client, output_path, options)
        return media.submit_job(
            store,
            job_id,
            "videos",
            work,
            handled_errors=_MEDIA_JOB_ERRORS,
        )


async def _concat_audio_files(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    audio_list: list[str],
    gap_seconds: float,
    output_path: pathlib.Path,
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        cmd = ["ffmpeg", "-y"]
        filters: list[str] = []
        inputs: list[str] = []
        for index, source in enumerate(audio_list):
            data, name, _ = await media.fetch_media(
                store,
                http_client,
                source,
                expected_kind="audio",
                max_bytes=_MAX_AUDIO_BYTES,
            )
            suffix = pathlib.PurePosixPath(name).suffix or ".wav"
            clip_path = tmp / f"audio_{index}{suffix}"
            await asyncio.to_thread(clip_path.write_bytes, data)
            cmd.extend(["-i", str(clip_path)])
            filters.append(
                f"[{index}:a]aresample=44100,"
                f"aformat=channel_layouts=stereo[a{index}]",
            )
            inputs.append(f"[a{index}]")
            if gap_seconds > 0 and index < len(audio_list) - 1:
                gap_idx = len(audio_list) + index
                cmd.extend([
                    "-f",
                    "lavfi",
                    "-t",
                    f"{gap_seconds:.6f}",
                    "-i",
                    "anullsrc=r=44100:cl=stereo",
                ])
                inputs.append(f"[{gap_idx}:a]")

        filters.append(
            f"{''.join(inputs)}concat=n={len(inputs)}:v=0:a=1[aout]",
        )
        rendered = tmp / "output.wav"
        cmd.extend([
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[aout]",
            str(rendered),
        ])
        await _run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def _register_audio_merge(
    server: mcpserver.MCPServer[object],
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> None:
    @server.tool()
    async def merge_video_audio(
        video: Annotated[str, _VIDEO_SOURCE_FIELD],
        audio: Annotated[str, _AUDIO_SOURCE_FIELD],
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.MediaResult]:
        """Mux an audio track onto a video without re-encoding video."""
        video_id, output_path = media.new_artifact(store, "videos")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = pathlib.Path(tmpdir)
            vid_bytes, _, _ = await media.fetch_media(
                store,
                http_client,
                video,
                expected_kind="videos",
                max_bytes=_MAX_VIDEO_BYTES,
            )
            aud_bytes, aud_name, _ = await media.fetch_media(
                store,
                http_client,
                audio,
                expected_kind="audio",
                max_bytes=_MAX_AUDIO_BYTES,
            )
            vid_path = tmp / "input.mp4"
            aud_suffix = pathlib.PurePosixPath(aud_name).suffix or ".wav"
            aud_path = tmp / f"audio{aud_suffix}"
            await asyncio.to_thread(vid_path.write_bytes, vid_bytes)
            await asyncio.to_thread(aud_path.write_bytes, aud_bytes)
            rendered = tmp / "output.mp4"
            await _run_process(
                "ffmpeg",
                "-y",
                "-i",
                str(vid_path),
                "-i",
                str(aud_path),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(rendered),
            )
            await asyncio.to_thread(
                shutil.move,
                str(rendered),
                str(output_path),
            )

        return media.artifact_result(store, ctx, "videos", video_id)

    @server.tool()
    async def concat_audio(
        audio_list: Annotated[list[str], _AUDIO_LIST_FIELD],
        *,
        gap_seconds: Annotated[float, _GAP_SECONDS_FIELD] = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.MediaResult]:
        """Concatenate audio files into one WAV with optional silence gaps."""
        audio_id, output_path = media.new_artifact(store, "audio")
        await _concat_audio_files(
            store,
            http_client,
            audio_list,
            gap_seconds,
            output_path,
        )
        return media.artifact_result(store, ctx, "audio", audio_id)


def register(
    server: mcpserver.MCPServer[object],
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> None:
    """Register atomic video tools on ``server``."""
    _register_probe(server, store, http_client)
    _register_clips(server, store, http_client)
    _register_audio_merge(server, store, http_client)
