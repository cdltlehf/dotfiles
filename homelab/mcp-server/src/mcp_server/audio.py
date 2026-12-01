# SPDX-License-Identifier: MIT
"""Audio transcription, translation, and concatenation tools for mcp-server."""

import asyncio
import pathlib
import shutil
import tempfile
from typing import Annotated, Literal

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic

from mcp_server import media
from mcp_server import tool

type AudioResponseFormat = Literal["json", "text", "srt", "vtt"]

_AUDIO_URL_FIELD = pydantic.Field(
    description="Source audio: an HTTP/HTTPS URL or a generated audio ID.",
)
_TRANSCRIPTION_FORMAT_FIELD = pydantic.Field(
    description="Output format for the transcription response.",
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


def _build_audio_concat_command(
    clip_paths: list[pathlib.Path],
    rendered: pathlib.Path,
    gap_seconds: float,
) -> list[str]:
    cmd = ["ffmpeg", "-y"]
    filters: list[str] = []
    inputs: list[str] = []
    for index, clip_path in enumerate(clip_paths):
        cmd.extend(["-i", str(clip_path)])
        filters.append(
            f"[{index}:a]aresample=44100,"
            f"aformat=channel_layouts=stereo[a{index}]",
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
                "anullsrc=r=44100:cl=stereo",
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
        rendered = tmp / "output.wav"
        cmd = _build_audio_concat_command(clip_paths, rendered, gap_seconds)
        await media.run_process(*cmd)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))
    return audio_id


def build_tools(
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    transcribe_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build audio transcription, translation, and concat tools."""

    async def transcribe_audio(
        audio_url: Annotated[str, _AUDIO_URL_FIELD],
        response_format: Annotated[
            AudioResponseFormat,
            _TRANSCRIPTION_FORMAT_FIELD,
        ] = "json",
        language: Annotated[str | None, _LANGUAGE_FIELD] = None,
    ) -> str:
        """Transcribe an audio file from a URL into text or subtitles."""
        file_tuple = await _fetch_audio_upload(store, http_client, audio_url)
        transcription = await openai_client.audio.transcriptions.create(
            model=transcribe_model,
            file=file_tuple,
            response_format=response_format,
            language=language or openai.omit,
        )
        return (
            transcription
            if isinstance(transcription, str)
            else transcription.text
        )

    async def translate_audio(
        audio_url: Annotated[str, _AUDIO_URL_FIELD],
        response_format: Annotated[
            AudioResponseFormat,
            _TRANSCRIPTION_FORMAT_FIELD,
        ] = "json",
    ) -> str:
        """Translate a spoken audio file from a URL into English text."""
        file_tuple = await _fetch_audio_upload(store, http_client, audio_url)
        translation = await openai_client.audio.translations.create(
            model=transcribe_model,
            file=file_tuple,
            response_format=response_format,
        )
        return translation if isinstance(translation, str) else translation.text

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

    return (transcribe_audio, translate_audio, concat_audio)
