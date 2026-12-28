# SPDX-License-Identifier: Beerware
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
from mcp_server import tool

MAX_VIDEO_BYTES: Final[int] = 200 * 1024 * 1024
_MAX_CLIP_DIMENSION: Final[int] = 1920
_DEFAULT_FPS: Final = 24
_MAX_FADE_RATIO: Final[float] = 0.4
_MOTION_ZOOM_DELTA: Final[float] = 0.15
H264_ARGS: Final[tuple[str, ...]] = (
    "-c:v",
    "libx264",
    "-preset",
    "veryfast",
    "-pix_fmt",
    "yuv420p",
    "-movflags",
    "+faststart",
)
MEDIA_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    RuntimeError,
    TimeoutError,
    ValueError,
)


class MediaInfo(pydantic.BaseModel):
    """Probed metadata for a media file."""

    duration: float | None = None
    width: int | None = None
    height: int | None = None
    has_video: bool
    has_audio: bool


FitMode = Literal["contain", "cover", "stretch"]
MotionKind = Literal[
    "none",
    "zoom_in",
    "zoom_out",
    "pan_up",
    "pan_down",
    "pan_left",
    "pan_right",
]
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
    description="Source image URL or completed image ID.",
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
_VIDEO_LIST_FIELD = pydantic.Field(
    min_length=2,
    max_length=20,
    description="Ordered list of video URLs or video IDs to concatenate.",
)
_TRANSITION_SECONDS_FIELD = pydantic.Field(
    gt=0.0,
    le=2.0,
    description=(
        "Transition duration in seconds when transition is not 'none'."
    ),
)


class ClipOptions(pydantic.BaseModel):
    """Rendering options for turning an image into an MP4 clip."""

    duration: float = pydantic.Field(
        gt=0.0,
        le=300.0,
        description="Clip duration in seconds.",
    )
    width: int | None = pydantic.Field(
        default=None,
        gt=0,
        le=_MAX_CLIP_DIMENSION,
        multiple_of=2,
        description=(
            "Output video width in pixels (even, max 1920). "
            "Omit with height to use the source image's dimensions."
        ),
    )
    height: int | None = pydantic.Field(
        default=None,
        gt=0,
        le=_MAX_CLIP_DIMENSION,
        multiple_of=2,
        description=(
            "Output video height in pixels (even, max 1920). "
            "Omit with width to use the source image's dimensions."
        ),
    )
    fps: int = pydantic.Field(
        default=_DEFAULT_FPS,
        ge=1,
        le=60,
        description="Output video frame rate.",
    )
    fit: FitMode = "contain"
    motion: MotionKind = "none"
    background_color: str = pydantic.Field(
        default="#000000",
        pattern=r"^#[0-9a-fA-F]{6}$",
        description="Padding color as #RRGGBB hex for 'contain' fit.",
    )

    @pydantic.model_validator(mode="after")
    def _validate_dimensions(self) -> ClipOptions:
        if (self.width is None) != (self.height is None):
            msg = "Both width and height must be provided together."
            raise ValueError(msg)
        return self


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _ConcatOptions:
    videos: list[str]
    transition: TransitionKind
    transition_seconds: float


async def _probe_path(path: pathlib.Path) -> MediaInfo:
    stdout = await media.run_process(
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
    streams = payload.get("streams", [])
    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"),
        None,
    )
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    fmt = payload.get("format", {})
    raw_duration = fmt.get("duration")
    duration: float | None = None
    if raw_duration is not None:
        try:
            parsed = float(raw_duration)
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"Media duration unavailable ({raw_duration or 'empty'}).",
            ) from error
        if parsed > 0:
            duration = parsed
        elif video_stream is None or has_audio:
            raise ValueError("Media duration must be positive.")
    elif video_stream is None or has_audio:
        raise ValueError("Media duration unavailable (empty).")

    return MediaInfo(
        duration=duration,
        width=video_stream.get("width") if video_stream else None,
        height=video_stream.get("height") if video_stream else None,
        has_video=video_stream is not None,
        has_audio=has_audio,
    )


async def probe_dimensions(path: pathlib.Path) -> tuple[int, int]:
    """Return even video or image dimensions clamped to the clip limit."""
    stdout = await media.run_process(
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        str(path),
    )
    payload = json.loads(stdout.decode())
    streams = payload.get("streams", [])
    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"),
        None,
    )
    width = video_stream.get("width") if video_stream else None
    height = video_stream.get("height") if video_stream else None
    if (
        not isinstance(width, int)
        or not isinstance(height, int)
        or width <= 0
        or height <= 0
    ):
        raise ValueError("Image dimensions unavailable.")
    if max(width, height) > _MAX_CLIP_DIMENSION:
        scale = _MAX_CLIP_DIMENSION / max(width, height)
        width = round(width * scale)
        height = round(height * scale)
    even_w = max(2, (width // 2) * 2)
    even_h = max(2, (height // 2) * 2)
    return even_w, even_h


async def _probe_frame_rate(path: pathlib.Path) -> str:
    stdout = await media.run_process(
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=avg_frame_rate",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    )
    rate = stdout.decode().strip()
    return rate if rate and not rate.startswith("0/") else str(_DEFAULT_FPS)


def _build_fit_chain(options: ClipOptions, size: tuple[int, int]) -> str:
    w, h = size
    if options.fit == "cover":
        return (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
        )
    if options.fit == "stretch":
        return f"scale={w}:{h}"
    return (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={options.background_color}"
    )


def _build_scale_filter(options: ClipOptions, size: tuple[int, int]) -> str:
    fit_chain = _build_fit_chain(options, size)
    return f"{fit_chain},setsar=1,fps={options.fps},format=yuv420p"


def _build_motion_filter(options: ClipOptions, size: tuple[int, int]) -> str:
    w, h = size
    # Supersample 4x before zoompan so slow Ken Burns moves step cleanly
    # at quarter-pixel precision instead of snapping visibly per frame.
    fit_chain = _build_fit_chain(options, (w * 4, h * 4))
    total_frames = max(1, round(options.duration * options.fps))
    denom = max(1, total_frames - 1)
    progress = f"min(on/{denom},1)"
    max_zoom = 1.0 + _MOTION_ZOOM_DELTA
    center_x = "iw/2-(iw/zoom/2)"
    center_y = "ih/2-(ih/zoom/2)"
    pan_x = "iw-(iw/zoom)"
    pan_y = "ih-(ih/zoom)"

    expressions: dict[MotionKind, tuple[str, str, str]] = {
        "zoom_in": (
            f"1+{_MOTION_ZOOM_DELTA}*{progress}",
            center_x,
            center_y,
        ),
        "zoom_out": (
            f"{max_zoom}-{_MOTION_ZOOM_DELTA}*{progress}",
            center_x,
            center_y,
        ),
        "pan_left": (
            f"{max_zoom}",
            f"({pan_x})*(1-{progress})",
            f"({pan_y})/2",
        ),
        "pan_right": (
            f"{max_zoom}",
            f"({pan_x})*{progress}",
            f"({pan_y})/2",
        ),
        "pan_up": (
            f"{max_zoom}",
            f"({pan_x})/2",
            f"({pan_y})*(1-{progress})",
        ),
        "pan_down": (
            f"{max_zoom}",
            f"({pan_x})/2",
            f"({pan_y})*{progress}",
        ),
    }
    z_expr, x_expr, y_expr = expressions[options.motion]
    return (
        f"{fit_chain},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={total_frames}:s={w * 2}x{h * 2}:fps={options.fps},"
        f"scale={w}:{h}:flags=lanczos,"
        "setsar=1,format=yuv420p"
    )


def _build_clip_command(
    image_path: pathlib.Path,
    rendered: pathlib.Path,
    options: ClipOptions,
    size: tuple[int, int],
) -> list[str]:
    if options.motion == "none":
        return [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-t",
            f"{options.duration:.6f}",
            "-i",
            str(image_path),
            "-vf",
            _build_scale_filter(options, size),
            *H264_ARGS,
            str(rendered),
        ]
    return [
        "ffmpeg",
        "-y",
        "-i",
        str(image_path),
        "-vf",
        _build_motion_filter(options, size),
        *H264_ARGS,
        str(rendered),
    ]


async def _render_image_clip(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    spec: tuple[str, ClipOptions],
) -> None:
    image, options = spec
    if (options.width is None) != (options.height is None):
        raise ValueError("Both width and height must be provided together.")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        image_path = await media.fetch_media_file(
            store,
            http_client,
            media.FetchMediaArgs(
                source=image,
                expected_kind="images",
                max_bytes=media.MAX_IMAGE_BYTES,
            ),
            tmp,
        )
        if options.width is not None and options.height is not None:
            size = (options.width, options.height)
        else:
            size = await probe_dimensions(image_path)
        rendered = tmp / "output.mp4"
        cmd = _build_clip_command(image_path, rendered, options, size)
        await media.run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def _build_concat_filters(
    infos: list[MediaInfo],
    frame_rate: str,
    options: _ConcatOptions,
) -> list[str]:
    base_w = infos[0].width
    base_h = infos[0].height
    if base_w is None or base_h is None:
        raise ValueError("First video clip is missing stream dimensions.")
    filters = [
        f"[{i}:v]scale={base_w}:{base_h}:force_original_aspect_ratio=decrease,"
        f"pad={base_w}:{base_h}:(ow-iw)/2:(oh-ih)/2:color=#000000,"
        f"setsar=1,fps={frame_rate},settb=AVTB,format=yuv420p[v{i}]"
        for i in range(len(infos))
    ]
    if options.transition == "none":
        inputs = "".join(f"[v{i}]" for i in range(len(infos)))
        filters.append(f"{inputs}concat=n={len(infos)}:v=1:a=0[vout]")
        return filters
    prev = "[v0]"
    elapsed = 0.0
    for index in range(1, len(infos)):
        prev_dur = infos[index - 1].duration
        cur_dur = infos[index].duration
        if prev_dur is None or cur_dur is None:
            raise ValueError("Video clip duration is required for transitions.")
        max_fade = min(prev_dur, cur_dur) * _MAX_FADE_RATIO
        if options.transition_seconds > max_fade:
            raise ValueError(
                f"transition_seconds ({options.transition_seconds}s) exceeds "
                f"maximum allowed ({max_fade:.3f}s) for clip durations.",
            )
        fade = options.transition_seconds
        elapsed += prev_dur - fade
        out = "[vout]" if index == len(infos) - 1 else f"[vx{index}]"
        filters.append(
            f"{prev}[v{index}]xfade=transition={options.transition}:"
            f"duration={fade:.6f}:offset={max(0.0, elapsed):.6f}{out}",
        )
        prev = out
    return filters


def _build_concat_command(
    clip_paths: list[pathlib.Path],
    infos: list[MediaInfo],
    frame_rate: str,
    rendered: pathlib.Path,
    options: _ConcatOptions,
) -> list[str]:
    cmd = ["ffmpeg", "-y"]
    for path in clip_paths:
        cmd.extend(["-i", str(path)])
    filters = _build_concat_filters(infos, frame_rate, options)
    cmd.extend([
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        *H264_ARGS,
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
        clip_paths = [
            await media.fetch_media_file(
                store,
                http_client,
                media.FetchMediaArgs(
                    source=source,
                    expected_kind="videos",
                    max_bytes=MAX_VIDEO_BYTES,
                ),
                tmp,
            )
            for source in options.videos
        ]
        infos = [await _probe_path(path) for path in clip_paths]

        rendered = tmp / "output.mp4"
        frame_rate = await _probe_frame_rate(clip_paths[0])
        cmd = _build_concat_command(
            clip_paths,
            infos,
            frame_rate,
            rendered,
            options,
        )
        await media.run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def build_probe_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> tuple[tool.Tool, ...]:
    """Build media probing tools for images, audio, and video."""

    async def probe_media(
        source: Annotated[str, _ANY_MEDIA_SOURCE_FIELD],
    ) -> MediaInfo:
        """Inspect duration, dimensions, and stream presence of media."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = await media.fetch_media_file(
                store,
                http_client,
                media.FetchMediaArgs(
                    source=source,
                    max_bytes=MAX_VIDEO_BYTES,
                ),
                pathlib.Path(tmpdir),
            )
            return await _probe_path(path)

    return (probe_media,)


def _build_clip_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> tuple[tool.Tool, ...]:
    # Flattened so tool-calling clients do not drop nested options.
    async def start_image_to_video(
        image: Annotated[str, _IMAGE_SOURCE_FIELD],
        duration: Annotated[
            float,
            pydantic.Field(
                gt=0.0,
                le=300.0,
                description="Clip duration in seconds.",
            ),
        ],
        *,
        width: Annotated[
            int | None,
            pydantic.Field(
                gt=0,
                le=_MAX_CLIP_DIMENSION,
                multiple_of=2,
                description=(
                    "Output video width in pixels (even, max 1920). "
                    "Omit with height to use the source image's dimensions."
                ),
            ),
        ] = None,
        height: Annotated[
            int | None,
            pydantic.Field(
                gt=0,
                le=_MAX_CLIP_DIMENSION,
                multiple_of=2,
                description=(
                    "Output video height in pixels (even, max 1920). "
                    "Omit with width to use the source image's dimensions."
                ),
            ),
        ] = None,
        fps: Annotated[
            int,
            pydantic.Field(
                ge=1,
                le=60,
                description="Output video frame rate.",
            ),
        ] = _DEFAULT_FPS,
        fit: FitMode = "contain",
        motion: MotionKind = "none",
        background_color: Annotated[
            str,
            pydantic.Field(
                pattern=r"^#[0-9a-fA-F]{6}$",
                description="Padding color as #RRGGBB hex for 'contain' fit.",
            ),
        ] = "#000000",
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Start an async image-to-MP4 job; poll with get_job_result."""
        options = ClipOptions(
            duration=duration,
            width=width,
            height=height,
            fps=fps,
            fit=fit,
            motion=motion,
            background_color=background_color,
        )
        job_id, output_path = media.allocate_artifact(store, "videos")
        work = _render_image_clip(
            store,
            http_client,
            output_path,
            (image, options),
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="videos",
                work=work,
                handled_errors=MEDIA_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    async def start_concat_videos(
        videos: Annotated[list[str], _VIDEO_LIST_FIELD],
        *,
        transition: TransitionKind = "none",
        transition_seconds: Annotated[float, _TRANSITION_SECONDS_FIELD] = 0.5,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Start an async video concat job; poll with get_job_result."""
        job_id, output_path = media.allocate_artifact(store, "videos")
        options = _ConcatOptions(
            videos=videos,
            transition=transition,
            transition_seconds=transition_seconds,
        )
        work = _render_concat(store, http_client, output_path, options)
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="videos",
                work=work,
                handled_errors=MEDIA_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (start_image_to_video, start_concat_videos)


async def _mux_video_audio(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    video: str,
    audio: str,
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        vid_path = await media.fetch_media_file(
            store,
            http_client,
            media.FetchMediaArgs(
                source=video,
                expected_kind="videos",
                max_bytes=MAX_VIDEO_BYTES,
            ),
            tmp,
        )
        aud_path = await media.fetch_media_file(
            store,
            http_client,
            media.FetchMediaArgs(
                source=audio,
                expected_kind="audio",
                max_bytes=media.MAX_AUDIO_BYTES,
            ),
            tmp,
        )
        rendered = tmp / "output.mp4"
        await media.run_process(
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
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def _build_audio_merge_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> tuple[tool.Tool, ...]:
    async def start_merge_video_audio(
        video: Annotated[str, _VIDEO_SOURCE_FIELD],
        audio: Annotated[str, _AUDIO_SOURCE_FIELD],
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Mux an audio track onto a video; poll with get_job_result."""
        job_id, output_path = media.allocate_artifact(store, "videos")
        work = _mux_video_audio(store, http_client, output_path, video, audio)
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="videos",
                work=work,
                handled_errors=MEDIA_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (start_merge_video_audio,)


def build_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
) -> tuple[tool.Tool, ...]:
    """Build atomic video tools."""
    return (
        *build_probe_tools(store, http_client),
        *_build_clip_tools(store, http_client),
        *_build_audio_merge_tools(store, http_client),
    )
