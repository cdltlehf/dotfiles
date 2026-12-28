# SPDX-License-Identifier: Beerware
"""Audio transcription, translation, and concatenation tools for mcp-server."""

import asyncio
from collections.abc import Sequence
import dataclasses
import json
import pathlib
import re
import shutil
import tempfile
from typing import Annotated, Final, Literal
import uuid

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic

from mcp_server import media
from mcp_server import tool

type AudioResponseFormat = Literal[
    "json",
    "text",
    "srt",
    "vtt",
    "verbose_json",
]

_AUDIO_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    openai.OpenAIError,
    ValueError,
)
_WHISPER_CPP_TRANSLATE: Final[dict[str, str]] = {"translate": "true"}

_AUDIO_URL_FIELD = pydantic.Field(
    description="Source audio: an HTTP/HTTPS URL or a generated audio ID.",
)
_TRANSCRIPTION_FORMAT_FIELD = pydantic.Field(
    description="Output format for the transcription response.",
)
_TRANSLATION_FORMAT_FIELD = pydantic.Field(
    description="Output format for the translation response.",
)
_LANGUAGE_FIELD = pydantic.Field(
    description="Optional ISO-639-1 language code.",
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
_NARRATION_FIELD = pydantic.Field(
    description="Primary narration audio URL or completed audio ID.",
)
_BACKGROUND_MUSIC_FIELD = pydantic.Field(
    description=(
        "Background music: preset name from list_background_music_tracks, HTTP/HTTPS URL, "
        "or completed audio ID."
    ),
)
_BACKGROUND_MUSIC_EXTENSIONS: Final[tuple[str, ...]] = (
    ".wav",
    ".mp3",
    ".ogg",
    ".flac",
    ".m4a",
)
_BACKGROUND_MUSIC_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
)


class BackgroundMusicTrackList(pydantic.BaseModel):
    """Represents preset background music tracks available for mixing."""

    tracks: list[str]


def _list_background_music_tracks(
    background_music_dir: pathlib.Path | None,
) -> list[str]:
    if background_music_dir is None or not background_music_dir.is_dir():
        return []
    names = {
        path.stem
        for path in background_music_dir.iterdir()
        if path.is_file()
        and path.suffix.lower() in _BACKGROUND_MUSIC_EXTENSIONS
        and _BACKGROUND_MUSIC_NAME_PATTERN.match(path.stem)
    }
    return sorted(names, key=str.casefold)


def _find_background_music_track(
    background_music_dir: pathlib.Path | None,
    name: str,
) -> pathlib.Path | None:
    if (
        background_music_dir is None
        or not _BACKGROUND_MUSIC_NAME_PATTERN.match(name)
        or not background_music_dir.is_dir()
    ):
        return None
    root = background_music_dir.resolve()
    for ext in _BACKGROUND_MUSIC_EXTENSIONS:
        candidate = (background_music_dir / f"{name}{ext}").resolve()
        if candidate.parent == root and candidate.is_file():
            return candidate
    return None


class MixAudioOptions(pydantic.BaseModel):
    """Options for mixing narration audio with background music."""

    background_music_volume: float = pydantic.Field(
        default=0.15,
        gt=0.0,
        le=2.0,
        description="Linear gain applied to background music before ducking.",
    )
    ducking: bool = pydantic.Field(
        default=True,
        description=(
            "Lower background music automatically while narration plays via sidechain "
            "compression."
        ),
    )
    fade_out_seconds: float = pydantic.Field(
        default=1.5,
        ge=0.0,
        le=30.0,
        description="Fade-out duration in seconds at the end of the background music track.",
    )


async def _fetch_audio_upload(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    audio_url: str,
) -> tuple[str, bytes, str]:
    audio_bytes, filename, content_type = await media.fetch_media(
        store,
        http_client,
        media.FetchMediaArgs(
            source=audio_url,
            expected_kind="audio",
            max_bytes=media.MAX_AUDIO_BYTES,
        ),
    )
    return filename, audio_bytes, content_type or "application/octet-stream"


_CHANNEL_LAYOUTS: Final[dict[int, str]] = {
    1: "mono",
    2: "stereo",
}


async def _probe_audio_format(path: pathlib.Path) -> tuple[int, str]:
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
    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"),
        None,
    )
    if audio_stream is None:
        raise ValueError("Audio stream format unavailable.")
    raw_rate = audio_stream.get("sample_rate")
    try:
        sample_rate = int(raw_rate)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"Audio sample rate unavailable ({raw_rate or 'empty'}).",
        ) from error
    if sample_rate <= 0:
        raise ValueError("Audio sample rate must be positive.")
    layout = audio_stream.get("channel_layout")
    if isinstance(layout, str) and layout:
        return sample_rate, layout
    channels = audio_stream.get("channels")
    if isinstance(channels, int) and channels > 0:
        return sample_rate, _CHANNEL_LAYOUTS.get(channels, f"{channels}c")
    raise ValueError("Audio channel layout unavailable.")


async def probe_audio_duration(path: pathlib.Path) -> float:
    """Return the duration in seconds of the audio file at ``path``."""
    stdout = await media.run_process(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    )
    raw = stdout.decode().strip()
    try:
        duration = float(raw)
    except ValueError as error:
        raise ValueError(
            f"Audio duration unavailable ({raw or 'empty'}).",
        ) from error
    if duration <= 0:
        raise ValueError("Audio duration must be positive.")
    return duration


def _build_mix_audio_command(
    narration_path: pathlib.Path,
    background_music_path: pathlib.Path,
    rendered: pathlib.Path,
    fmt: tuple[int, str, float],
    options: MixAudioOptions,
) -> list[str]:
    sample_rate, channel_layout, duration = fmt
    fade = min(options.fade_out_seconds, duration)
    fade_filter = (
        f",afade=t=out:st={max(0.0, duration - fade):.6f}:d={fade:.6f}"
        if fade > 0.0
        else ""
    )
    background_music_chain = (
        f"[1:a]aresample={sample_rate},"
        f"aformat=channel_layouts={channel_layout},"
        f"volume={options.background_music_volume:.6f},"
        f"atrim=0:{duration:.6f},asetpts=PTS-STARTPTS{fade_filter}[background_music_base]"
    )
    narr_base = (
        f"[0:a]aresample={sample_rate},aformat=channel_layouts={channel_layout}"
    )
    if options.ducking:
        duck_filter = (
            "[background_music_base][sc]sidechaincompress="
            "threshold=0.03:ratio=6:attack=20:release=250[background_music]"
        )
        amix = (
            "[narr][background_music]amix=inputs=2:duration=first:"
            "dropout_transition=0:normalize=0[aout]"
        )
        filters = [
            f"{narr_base},asplit=2[narr][sc]",
            background_music_chain,
            duck_filter,
            amix,
        ]
    else:
        amix = (
            "[narr][background_music_base]amix=inputs=2:duration=first:"
            "dropout_transition=0:normalize=0[aout]"
        )
        filters = [f"{narr_base}[narr]", background_music_chain, amix]
    return [
        "ffmpeg",
        "-y",
        "-i",
        str(narration_path),
        "-stream_loop",
        "-1",
        "-i",
        str(background_music_path),
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[aout]",
        str(rendered),
    ]


@dataclasses.dataclass(frozen=True)
class _MixAudioArgs:
    sources: tuple[str, str]
    options: MixAudioOptions
    background_music_dir: pathlib.Path | None = None


async def _mix_audio_files(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    args: _MixAudioArgs,
) -> None:
    narration, background_music = args.sources
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        narration_path = await media.fetch_media_file(
            store,
            http_client,
            media.FetchMediaArgs(
                source=narration,
                expected_kind="audio",
                max_bytes=media.MAX_AUDIO_BYTES,
            ),
            tmp,
        )
        preset_background_music = _find_background_music_track(
            args.background_music_dir,
            background_music,
        )
        if preset_background_music is not None:
            background_music_path = preset_background_music
        else:
            background_music_path = await media.fetch_media_file(
                store,
                http_client,
                media.FetchMediaArgs(
                    source=background_music,
                    expected_kind="audio",
                    max_bytes=media.MAX_AUDIO_BYTES,
                ),
                tmp,
            )
        sample_rate, channel_layout = await _probe_audio_format(narration_path)
        duration = await probe_audio_duration(narration_path)
        rendered = tmp / "output.wav"
        cmd = _build_mix_audio_command(
            narration_path,
            background_music_path,
            rendered,
            (sample_rate, channel_layout, duration),
            args.options,
        )
        await media.run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


def _build_audio_concat_command(
    clip_paths: list[pathlib.Path],
    rendered: pathlib.Path,
    gap_durations: Sequence[float],
    sample_rate: int,
    channel_layout: str,
) -> list[str]:
    if len(gap_durations) != len(clip_paths) - 1:
        msg = "gap_durations must have length len(clip_paths) - 1."
        raise ValueError(msg)
    cmd = ["ffmpeg", "-y"]
    filters: list[str] = []
    last = len(clip_paths) - 1
    for index, clip_path in enumerate(clip_paths):
        cmd.extend(["-i", str(clip_path)])
        gap = (
            f",apad=pad_dur={gap_durations[index]:.6f}" if index < last else ""
        )
        filters.append(
            f"[{index}:a]aresample={sample_rate},"
            f"aformat=channel_layouts={channel_layout}{gap}[a{index}]",
        )
    inputs = "".join(f"[a{index}]" for index in range(len(clip_paths)))
    filters.append(f"{inputs}concat=n={len(clip_paths)}:v=0:a=1[aout]")
    cmd.extend([
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[aout]",
        str(rendered),
    ])
    return cmd


async def concat_local_audio_files(
    clip_paths: list[pathlib.Path],
    output_path: pathlib.Path,
    *,
    gap_seconds: float = 0.0,
    gap_durations: Sequence[float] | None = None,
) -> None:
    """Concatenate local audio files into a single WAV at ``output_path``."""
    sample_rate, channel_layout = await _probe_audio_format(clip_paths[0])
    resolved_gaps = (
        gap_durations
        if gap_durations is not None
        else [gap_seconds] * (len(clip_paths) - 1)
    )
    cmd = _build_audio_concat_command(
        clip_paths,
        output_path,
        resolved_gaps,
        sample_rate,
        channel_layout,
    )
    await media.run_process(*cmd)


async def _concat_audio_files(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    output_path: pathlib.Path,
    audio_list: list[str],
    gap_seconds: float,
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        clip_paths = [
            await media.fetch_media_file(
                store,
                http_client,
                media.FetchMediaArgs(
                    source=source,
                    expected_kind="audio",
                    max_bytes=media.MAX_AUDIO_BYTES,
                ),
                tmp,
            )
            for source in audio_list
        ]
        rendered = tmp / "output.wav"
        await concat_local_audio_files(
            clip_paths,
            rendered,
            gap_seconds=gap_seconds,
        )
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


@dataclasses.dataclass(frozen=True)
class _WhisperRequest:
    model: str
    audio_url: str
    response_format: AudioResponseFormat
    language: str | None = None
    translate: bool = False


async def _run_whisper(
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    request: _WhisperRequest,
) -> str:
    file_tuple = await _fetch_audio_upload(
        store,
        http_client,
        request.audio_url,
    )
    result = await openai_client.audio.transcriptions.create(
        model=request.model,
        file=file_tuple,
        response_format=request.response_format,
        language=request.language or openai.omit,
        extra_body=_WHISPER_CPP_TRANSLATE if request.translate else None,
    )
    if isinstance(result, str):
        return result
    if request.response_format == "verbose_json":
        return json.dumps(
            result.model_dump(exclude_none=True),
            ensure_ascii=False,
        )
    return result.text


def build_tools(
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    transcribe_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build audio transcription, translation, and concat tools."""

    async def start_audio_transcription(
        audio: Annotated[str, _AUDIO_URL_FIELD],
        response_format: Annotated[
            AudioResponseFormat,
            _TRANSCRIPTION_FORMAT_FIELD,
        ] = "json",
        language: Annotated[str | None, _LANGUAGE_FIELD] = None,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Start an async transcription job; poll with get_job_result."""
        work = _run_whisper(
            openai_client,
            store,
            http_client,
            _WhisperRequest(
                model=transcribe_model,
                audio_url=audio,
                response_format=response_format,
                language=language,
            ),
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=uuid.uuid4().hex,
                kind=None,
                work=work,
                handled_errors=_AUDIO_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    async def start_audio_translation(
        audio: Annotated[str, _AUDIO_URL_FIELD],
        response_format: Annotated[
            AudioResponseFormat,
            _TRANSLATION_FORMAT_FIELD,
        ] = "json",
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Translate audio to English; poll with get_job_result.

        Whisper turbo models return the source language instead.
        """
        work = _run_whisper(
            openai_client,
            store,
            http_client,
            _WhisperRequest(
                model=transcribe_model,
                audio_url=audio,
                response_format=response_format,
                translate=True,
            ),
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=uuid.uuid4().hex,
                kind=None,
                work=work,
                handled_errors=_AUDIO_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (
        start_audio_transcription,
        start_audio_translation,
    )


def build_concat_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    background_music_dir: pathlib.Path | None = None,
) -> tuple[tool.Tool, ...]:
    """Build FFmpeg audio concat, background music listing, and mixing tools."""

    async def list_background_music_tracks() -> BackgroundMusicTrackList:
        """List preset background music track names available for mixing."""
        tracks = await asyncio.to_thread(
            _list_background_music_tracks,
            background_music_dir,
        )
        return BackgroundMusicTrackList(tracks=tracks)

    async def start_concat_audio(
        audios: Annotated[list[str], _AUDIO_LIST_FIELD],
        *,
        gap_seconds: Annotated[float, _GAP_SECONDS_FIELD] = 0.0,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Concatenate audio files into one WAV; poll with get_job_result."""
        job_id, output_path = media.allocate_artifact(store, "audio")
        work = _concat_audio_files(
            store,
            http_client,
            output_path,
            audios,
            gap_seconds,
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="audio",
                work=work,
                handled_errors=_AUDIO_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    async def start_mix_audio(
        narration: Annotated[str, _NARRATION_FIELD],
        background_music: Annotated[str, _BACKGROUND_MUSIC_FIELD],
        *,
        options: MixAudioOptions | None = None,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Mix narration with looping background music (duck and fade-out)."""
        opts = options or MixAudioOptions()
        job_id, output_path = media.allocate_artifact(store, "audio")
        work = _mix_audio_files(
            store,
            http_client,
            output_path,
            _MixAudioArgs(
                sources=(narration, background_music),
                options=opts,
                background_music_dir=background_music_dir,
            ),
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="audio",
                work=work,
                handled_errors=_AUDIO_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (list_background_music_tracks, start_concat_audio, start_mix_audio)
