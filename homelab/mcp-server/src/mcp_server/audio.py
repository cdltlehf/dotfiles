# SPDX-License-Identifier: MIT
"""Audio transcription and speech synthesis tools for mcp-server."""

import asyncio
from typing import Annotated, Any, Final, Literal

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


class SpeechResult(pydantic.BaseModel):
    """Represents a synthesized speech audio file and its URL."""

    audio_id: str
    audio_url: str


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


def _register_transcribe(
    server: mcpserver.MCPServer[Any],
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    transcribe_model: str,
) -> None:
    @server.tool()
    async def transcribe_audio(
        audio_url: Annotated[str, _AUDIO_URL_FIELD],
        response_format: Annotated[
            AudioResponseFormat,
            _TRANSCRIPTION_FORMAT_FIELD,
        ] = "json",
        language: Annotated[
            str | None,
            pydantic.Field(description="Optional ISO-639-1 language code."),
        ] = None,
    ) -> str:
        """Transcribe an audio file from a URL into text or subtitles."""
        file_tuple = await _fetch_audio_upload(store, http_client, audio_url)
        optional_args: dict[str, str] = (
            {"language": language} if language is not None else {}
        )
        transcription = await openai_client.audio.transcriptions.create(
            model=transcribe_model,
            file=file_tuple,
            response_format=response_format,
            **optional_args,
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


def _register_speech(
    server: mcpserver.MCPServer[Any],
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    *,
    speech_model: str,
) -> None:
    text_field: Final = pydantic.Field(
        description="Text to synthesize into speech audio.",
    )

    @server.tool()
    async def generate_speech(
        text: Annotated[str, text_field],
        voice: Annotated[
            str | None,
            pydantic.Field(description="Optional voice identifier."),
        ] = None,
        ctx: mcpserver.Context[Any] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, SpeechResult]:
        """Synthesize speech from text and return its WAV audio URL."""
        audio_id, output_path = media.new_artifact(store, "audio")
        response = await openai_client.audio.speech.create(
            model=speech_model,
            voice=voice or "default",
            input=text,
            response_format="wav",
        )
        await asyncio.to_thread(output_path.write_bytes, response.content)
        audio_url = media.media_url_for(store, ctx, "audio", audio_id)
        result = SpeechResult(audio_id=audio_id, audio_url=audio_url)
        return media.artifact_result(store, ctx, "audio", audio_id, result)


def register(  # ruff: ignore[too-many-arguments]
    server: mcpserver.MCPServer[Any],
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    *,
    speech_model: str = "default",
    transcribe_model: str = "default",
    enable_transcribe: bool = True,
    enable_speech: bool = True,
) -> None:
    """Register enabled audio tools on server."""
    if enable_transcribe:
        _register_transcribe(
            server,
            openai_client,
            store,
            http_client,
            transcribe_model=transcribe_model,
        )
    if enable_speech:
        _register_speech(
            server,
            openai_client,
            store,
            speech_model=speech_model,
        )
