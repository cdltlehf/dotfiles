# SPDX-License-Identifier: MIT
"""Audio transcription and speech synthesis tools for mcp-server."""

import asyncio
from typing import Annotated, Final, Literal

from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic

from mcp_server import media
from mcp_server import state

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
    app_state: state.AppState,
    audio_url: str,
) -> tuple[str, bytes, str]:
    audio_bytes, filename, content_type = await media.fetch_media(
        app_state.media,
        app_state.http_client,
        audio_url,
        expected_kind="audio",
        max_bytes=_MAX_AUDIO_BYTES,
    )
    return filename, audio_bytes, content_type or "application/octet-stream"


def _register_transcribe(server: state.AppServer) -> None:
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
        app_state = server.state
        file_tuple = await _fetch_audio_upload(app_state, audio_url)
        optional_args: dict[str, str] = (
            {"language": language} if language is not None else {}
        )
        transcription = (
            await app_state.openai_client.audio.transcriptions.create(
                model=app_state.audio.transcribe_model,
                file=file_tuple,
                response_format=response_format,
                **optional_args,
            )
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
        app_state = server.state
        file_tuple = await _fetch_audio_upload(app_state, audio_url)
        translation = await app_state.openai_client.audio.translations.create(
            model=app_state.audio.transcribe_model,
            file=file_tuple,
            response_format=response_format,
        )
        return translation if isinstance(translation, str) else translation.text


def _register_speech(server: state.AppServer) -> None:
    @server.tool()
    async def generate_speech(
        text: Annotated[
            str,
            pydantic.Field(description="Text to synthesize into speech audio."),
        ],
        voice: Annotated[
            str | None,
            pydantic.Field(description="Optional voice identifier."),
        ] = None,
        ctx: mcpserver.Context[state.AppState] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, SpeechResult]:
        """Synthesize speech from text and return its WAV audio URL."""
        app_state = server.state
        audio_id, output_path = media.new_artifact(app_state.media, "audio")
        response = await app_state.openai_client.audio.speech.create(
            model=app_state.audio.speech_model,
            voice=voice or "default",
            input=text,
            response_format="wav",
        )
        await asyncio.to_thread(output_path.write_bytes, response.content)
        audio_url = media.media_url_for(
            app_state.media,
            ctx,
            "audio",
            audio_id,
        )
        result = SpeechResult(audio_id=audio_id, audio_url=audio_url)
        return media.artifact_result(
            app_state.media,
            ctx,
            "audio",
            audio_id,
            result,
        )


def register(
    server: state.AppServer,
    *,
    enable_transcribe: bool,
    enable_speech: bool,
) -> None:
    """Register enabled audio tools on server."""
    if enable_transcribe:
        _register_transcribe(server)
    if enable_speech:
        _register_speech(server)
