# SPDX-License-Identifier: MIT
"""Atomic FFmpeg video tools: probe, image-to-video, concat, and audio merge."""

import asyncio
import dataclasses
import json
import pathlib
import shutil
import tempfile
from typing import Annotated, Final, Literal
import uuid

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic

from mcp_server import models
from mcp_server.media import jobs
from mcp_server.media import net

_MAX_IMAGE_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_AUDIO_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_VIDEO_BYTES: Final[int] = 200 * 1024 * 1024
_FFMPEG_TIMEOUT: Final[float] = 600.0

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

ImageSource = Annotated[
    str,
    pydantic.Field(
        description="Source image: an HTTP/HTTPS URL or a completed image ID.",
    ),
]
AudioSource = Annotated[
    str,
    pydantic.Field(
        description="Source audio: an HTTP/HTTPS URL or a generated audio ID.",
    ),
]
VideoSource = Annotated[
    str,
    pydantic.Field(
        description="Source video: an HTTP/HTTPS URL or a completed video ID.",
    ),
]
AnyMediaSource = Annotated[
    str,
    pydantic.Field(
        description="Media HTTP/HTTPS URL or generated media ID.",
    ),
]
AudioList = Annotated[
    list[str],
    pydantic.Field(
        min_length=2,
        max_length=20,
        description="Ordered list of audio URLs or audio IDs to concatenate.",
    ),
]
GapSeconds = Annotated[
    float,
    pydantic.Field(
        ge=0.0,
        le=10.0,
        description="Silence gap in seconds inserted between audio clips.",
    ),
]
VideoList = Annotated[
    list[str],
    pydantic.Field(
        min_length=2,
        max_length=20,
        description="Ordered list of video URLs or video IDs to concatenate.",
    ),
]
ClipDuration = Annotated[
    float,
    pydantic.Field(
        gt=0.0,
        le=300.0,
        description="Clip duration in seconds.",
    ),
]
VideoDimension = Annotated[
    int,
    pydantic.Field(
        gt=0,
        le=1920,
        multiple_of=2,
        description="Output video dimension in pixels (even, max 1920).",
    ),
]
VideoFps = Annotated[
    int,
    pydantic.Field(
        ge=1,
        le=60,
        description="Output video frame rate.",
    ),
]
HexColor = Annotated[
    str,
    pydantic.Field(
        pattern=r"^#[0-9a-fA-F]{6}$",
        description="Padding color as #RRGGBB hex for 'contain' fit.",
    ),
]
TransitionSeconds = Annotated[
    float,
    pydantic.Field(
        gt=0.0,
        le=2.0,
        description="Transition duration in seconds when transition is 'fade'.",
    ),
]


@dataclasses.dataclass(frozen=True)
class _ImageClipOptions:
    image: str | None
    duration: float
    width: int
    height: int
    fps: int
    fit: FitMode
    background_color: str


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


async def _probe_path(path: pathlib.Path) -> models.MediaInfo:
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
    return models.MediaInfo(
        duration=duration,
        width=video_stream.get("width") if video_stream else None,
        height=video_stream.get("height") if video_stream else None,
        has_video=video_stream is not None,
        has_audio=has_audio,
    )


async def _fetch_any_media(
    state: models.MediaState,
    source: str,
) -> tuple[bytes, str]:
    for kind in ("images", "audio", "videos"):
        try:
            data, name, _ = await net.fetch_media(
                state,
                source,
                expected_kind=kind,
                max_bytes=_MAX_VIDEO_BYTES,
            )
        except ValueError:
            if source.startswith(("http://", "https://")) and not any(
                f"/media/{k}/" in source for k in ("images", "audio", "videos")
            ):
                raise
            continue
        else:
            return data, name
    raise ValueError(f"Media {source} not found.")


def _scale_filter(options: _ImageClipOptions) -> str:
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
    state: models.MediaState,
    job_id: str,
    options: _ImageClipOptions,
) -> None:
    output_path = net.artifact_path(state.video_dir, job_id, "mp4")
    if output_path is None:
        raise ValueError(f"Invalid job ID: {job_id}")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        rendered = tmp / "output.mp4"
        if options.image is None:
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
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(rendered),
            )
        else:
            data, _, _ = await net.fetch_media(
                state,
                options.image,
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
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(rendered),
            )
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def _build_concat_command(
    clip_paths: list[pathlib.Path],
    infos: list[models.MediaInfo],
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
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(rendered),
    ])
    return cmd


async def _render_concat(
    state: models.MediaState,
    job_id: str,
    options: _ConcatOptions,
) -> None:
    output_path = net.artifact_path(state.video_dir, job_id, "mp4")
    if output_path is None:
        raise ValueError(f"Invalid job ID: {job_id}")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        clip_paths: list[pathlib.Path] = []
        infos: list[models.MediaInfo] = []
        for index, source in enumerate(options.videos):
            data, _, _ = await net.fetch_media(
                state,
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


def _register_probe(server: models.AppServer) -> None:
    @server.tool()
    async def probe_media(source: AnyMediaSource) -> models.MediaInfo:
        """Inspect duration, dimensions, and stream presence of media."""
        state = server.state.media
        with tempfile.TemporaryDirectory() as tmpdir:
            data, name = await _fetch_any_media(state, source)
            suffix = pathlib.PurePosixPath(name).suffix or ".bin"
            path = pathlib.Path(tmpdir) / f"probe{suffix}"
            await asyncio.to_thread(path.write_bytes, data)
            return await _probe_path(path)


def _register_clips(server: models.AppServer) -> None:
    @server.tool()
    async def start_image_to_video(  # ruff: ignore[too-many-arguments] - MCP tool flat parameters
        image: ImageSource | None = None,
        *,
        duration: ClipDuration = 3.0,
        width: VideoDimension = 1280,
        height: VideoDimension = 720,
        fps: VideoFps = 24,
        fit: FitMode = "contain",
        background_color: HexColor = "#000000",
    ) -> models.JobStatus:
        """Start an async job turning an image (or blank color) into MP4."""
        state = server.state.media
        await asyncio.sleep(0)
        job_id = uuid.uuid4().hex
        job = jobs.create_job(state.jobs, job_id, kind="videos")
        options = _ImageClipOptions(
            image=image,
            duration=duration,
            width=width,
            height=height,
            fps=fps,
            fit=fit,
            background_color=background_color,
        )
        jobs.spawn_job(
            state,
            jobs.run_job(
                job,
                _render_image_clip(state, job_id, options),
                handled_errors=(
                    OSError,
                    httpx.HTTPError,
                    RuntimeError,
                    TimeoutError,
                    ValueError,
                ),
            ),
        )
        return models.JobStatus(job_id=job_id, status=job.status)

    @server.tool()
    async def start_concat_videos(
        videos: VideoList,
        *,
        transition: TransitionKind = "none",
        transition_seconds: TransitionSeconds = 0.5,
    ) -> models.JobStatus:
        """Start an async job concatenating video clips in sequence."""
        state = server.state.media
        await asyncio.sleep(0)
        job_id = uuid.uuid4().hex
        job = jobs.create_job(state.jobs, job_id, kind="videos")
        options = _ConcatOptions(
            videos=videos,
            transition=transition,
            transition_seconds=transition_seconds,
        )
        jobs.spawn_job(
            state,
            jobs.run_job(
                job,
                _render_concat(state, job_id, options),
                handled_errors=(
                    OSError,
                    httpx.HTTPError,
                    RuntimeError,
                    TimeoutError,
                    ValueError,
                ),
            ),
        )
        return models.JobStatus(job_id=job_id, status=job.status)


async def _concat_audio_files(
    state: models.MediaState,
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
            data, name, _ = await net.fetch_media(
                state,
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


def _register_audio_merge(server: models.AppServer) -> None:
    @server.tool()
    async def merge_video_audio(
        video: VideoSource,
        audio: AudioSource,
        ctx: mcpserver.Context[models.AppState] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, models.VideoResult]:
        """Mux an audio track onto a video without re-encoding video."""
        state = server.state.media
        video_id = uuid.uuid4().hex
        output_path = net.artifact_path(state.video_dir, video_id, "mp4")
        if output_path is None:
            raise ValueError(f"Invalid video ID: {video_id}")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = pathlib.Path(tmpdir)
            vid_bytes, _, _ = await net.fetch_media(
                state,
                video,
                expected_kind="videos",
                max_bytes=_MAX_VIDEO_BYTES,
            )
            aud_bytes, aud_name, _ = await net.fetch_media(
                state,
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

        base_url = net.resolve_base_url(
            net.request_headers(ctx),
            state.allowed_hosts,
            state.public_url,
        )
        video_url = f"{base_url}/media/videos/{video_id}.mp4"
        return models.with_resource_link(
            models.VideoResult(video_id=video_id, video_url=video_url),
            video_url,
            "video/mp4",
        )

    @server.tool()
    async def concat_audio(
        audio_list: AudioList,
        *,
        gap_seconds: GapSeconds = 0.0,
        ctx: mcpserver.Context[models.AppState] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, models.SpeechResult]:
        """Concatenate audio files into one WAV with optional silence gaps."""
        state = server.state.media
        audio_id = uuid.uuid4().hex
        output_path = net.artifact_path(state.audio_dir, audio_id, "wav")
        if output_path is None:
            raise ValueError(f"Invalid audio ID: {audio_id}")
        await _concat_audio_files(state, audio_list, gap_seconds, output_path)
        base_url = net.resolve_base_url(
            net.request_headers(ctx),
            state.allowed_hosts,
            state.public_url,
        )
        audio_url = f"{base_url}/media/audio/{audio_id}.wav"
        return models.with_resource_link(
            models.SpeechResult(audio_id=audio_id, audio_url=audio_url),
            audio_url,
            "audio/wav",
        )


def register(server: models.AppServer) -> None:
    """Register atomic video tools on ``server``."""
    _register_probe(server)
    _register_clips(server)
    _register_audio_merge(server)
