# SPDX-License-Identifier: MIT
"""Audio transcription and speech synthesis tools for mcp-server."""

import asyncio
from typing import Annotated, Final, Literal

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic

from mcp_server import media

_MAX_AUDIO_BYTES: Final[int] = 20 * 1024 * 1024

type AudioResponseFormat = Literal["json", "text", "srt", "vtt"]

_AUDIO_URL_FIELD = pydantic.Field(
    description="Source audio: an HTTP/HTTPS URL or a generated audio ID.",
)
_TRANSCRIPTION_FORMAT_FIELD = pydantic.Field(
    description="Output format for the transcription response.",
)
_TEXT_FIELD = pydantic.Field(
    description="Text to synthesize into speech audio.",
)
_VOICE_FIELD = pydantic.Field(description="Optional voice identifier.")
_LANGUAGE_FIELD = pydantic.Field(
    description="Optional ISO-639-1 language code.",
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
        max_bytes=_MAX_AUDIO_BYTES,
    )
    return filename, audio_bytes, content_type or "application/octet-stream"


def register_transcribe(
    server: mcpserver.MCPServer[object],
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    transcribe_model: str = "default",
) -> None:
    """Register audio transcription and translation tools on server."""

    @server.tool()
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

    @server.tool()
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


def register_speech(
    server: mcpserver.MCPServer[object],
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    *,
    speech_model: str = "default",
) -> None:
    """Register speech synthesis tool on server."""

    @server.tool()
    async def generate_speech(
        text: Annotated[str, _TEXT_FIELD],
        voice: Annotated[str | None, _VOICE_FIELD] = None,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.MediaResult]:
        """Synthesize speech from text and return its WAV audio URL."""
        audio_id, output_path = media.new_artifact(store, "audio")
        response = await openai_client.audio.speech.create(
            model=speech_model,
            voice=voice or "default",
            input=text,
            response_format="wav",
        )
        await asyncio.to_thread(output_path.write_bytes, response.content)
        return media.artifact_result(store, ctx, "audio", audio_id)
