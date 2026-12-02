# SPDX-License-Identifier: MIT
"""Audio transcription, translation, and concatenation tools for mcp-server."""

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
import openai
import pydantic

from mcp_server import media
from mcp_server import tool

type AudioResponseFormat = Literal["json", "text", "srt", "vtt"]

_AUDIO_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    openai.OpenAIError,
    ValueError,
)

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


async def _fetch_audio_upload(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    audio_url: str,
) -> tuple[str, bytes, str]:
    audio_bytes, filename, content_type = await media.fetch_media(
        store,
        http_client,
        audio_url,
        expected_kind="audio",
        max_bytes=media.MAX_AUDIO_BYTES,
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


def _build_audio_concat_command(
    clip_paths: list[pathlib.Path],
    rendered: pathlib.Path,
    gap_seconds: float,
    sample_rate: int,
    channel_layout: str,
) -> list[str]:
    cmd = ["ffmpeg", "-y"]
    filters: list[str] = []
    inputs: list[str] = []
    for index, clip_path in enumerate(clip_paths):
        cmd.extend(["-i", str(clip_path)])
        filters.append(
            f"[{index}:a]aresample={sample_rate},"
            f"aformat=channel_layouts={channel_layout}[a{index}]",
        )
        inputs.append(f"[a{index}]")
        if gap_seconds > 0 and index < len(clip_paths) - 1:
            gap_idx = len(clip_paths) + index
            cmd.extend([
                "-f",
                "lavfi",
                "-t",
                f"{gap_seconds:.6f}",
                "-i",
                f"anullsrc=r={sample_rate}:cl={channel_layout}",
            ])
            inputs.append(f"[{gap_idx}:a]")
    filters.append(f"{''.join(inputs)}concat=n={len(inputs)}:v=0:a=1[aout]")
    cmd.extend([
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[aout]",
        str(rendered),
    ])
    return cmd


async def _concat_audio_files(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    audio_list: list[str],
    gap_seconds: float,
) -> str:
    audio_id, output_path = media.allocate_artifact(store, "audio")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        clip_paths: list[pathlib.Path] = []
        for index, source in enumerate(audio_list):
            data, name, _ = await media.fetch_media(
                store,
                http_client,
                source,
                expected_kind="audio",
                max_bytes=media.MAX_AUDIO_BYTES,
            )
            suffix = pathlib.PurePosixPath(name).suffix or ".wav"
            clip_path = tmp / f"audio_{index}{suffix}"
            await asyncio.to_thread(clip_path.write_bytes, data)
            clip_paths.append(clip_path)
        sample_rate, channel_layout = await _probe_audio_format(clip_paths[0])
        rendered = tmp / "output.wav"
        cmd = _build_audio_concat_command(
            clip_paths,
            rendered,
            gap_seconds,
            sample_rate,
            channel_layout,
        )
        await media.run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))
    return audio_id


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
    if request.translate:
        result = await openai_client.audio.translations.create(
            model=request.model,
            file=file_tuple,
            response_format=request.response_format,
        )
    else:
        result = await openai_client.audio.transcriptions.create(
            model=request.model,
            file=file_tuple,
            response_format=request.response_format,
            language=request.language or openai.omit,
        )
    return result if isinstance(result, str) else result.text


def build_tools(
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    transcribe_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build audio transcription, translation, and concat tools."""

    def start_audio_transcription(
        audio_url: Annotated[str, _AUDIO_URL_FIELD],
        response_format: Annotated[
            AudioResponseFormat,
            _TRANSCRIPTION_FORMAT_FIELD,
        ] = "json",
        language: Annotated[str | None, _LANGUAGE_FIELD] = None,
    ) -> media.JobStatus:
        """Start an async transcription job; poll get_transcription_result."""
        work = _run_whisper(
            openai_client,
            store,
            http_client,
            _WhisperRequest(
                model=transcribe_model,
                audio_url=audio_url,
                response_format=response_format,
                language=language,
            ),
        )
        return store.jobs.submit(
            uuid.uuid4().hex,
            None,
            work,
            handled_errors=_AUDIO_JOB_ERRORS,
        )

    def start_audio_translation(
        audio_url: Annotated[str, _AUDIO_URL_FIELD],
        response_format: Annotated[
            AudioResponseFormat,
            _TRANSLATION_FORMAT_FIELD,
        ] = "json",
    ) -> media.JobStatus:
        """Translate audio to English; poll get_transcription_result."""
        work = _run_whisper(
            openai_client,
            store,
            http_client,
            _WhisperRequest(
                model=transcribe_model,
                audio_url=audio_url,
                response_format=response_format,
                translate=True,
            ),
        )
        return store.jobs.submit(
            uuid.uuid4().hex,
            None,
            work,
            handled_errors=_AUDIO_JOB_ERRORS,
        )

    async def get_transcription_result(
        job_id: media.JobId,
        wait_seconds: media.WaitSeconds = 10.0,
    ) -> media.JobStatus:
        """Return an async transcription job's status and text."""
        job = store.jobs.get(job_id)
        if job is None:
            return media.JobStatus(
                job_id=job_id,
                status=media.JobState.FAILED,
                error=f"Job {job_id} not found.",
            )
        await job.settle(wait_seconds)
        return media.JobStatus(
            job_id=job_id,
            status=job.status,
            text=job.text,
            error=job.error,
        )

    async def concat_audio(
        audio_list: Annotated[list[str], _AUDIO_LIST_FIELD],
        *,
        gap_seconds: Annotated[float, _GAP_SECONDS_FIELD] = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.MediaResult]:
        """Concatenate audio files into one WAV with optional silence gaps."""
        audio_id = await _concat_audio_files(
            store,
            http_client,
            audio_list,
            gap_seconds,
        )
        return media.build_artifact_result(store, ctx, "audio", audio_id)

    return (
        start_audio_transcription,
        start_audio_translation,
        get_transcription_result,
        concat_audio,
    )
