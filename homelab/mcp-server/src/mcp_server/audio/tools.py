# SPDX-License-Identifier: MIT
"""Audio transcription and speech synthesis tools for mcp-server."""

import asyncio
from typing import Annotated, Final
import uuid

from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic

from mcp_server import models
from mcp_server.media import net

_MAX_AUDIO_BYTES: Final[int] = 20 * 1024 * 1024

AudioUrl = Annotated[
    str,
    pydantic.Field(
        description=(
            "Source audio: an HTTP/HTTPS URL or a generated audio ID."
        ),
    ),
]
AudioLanguage = Annotated[
    str,
    pydantic.Field(
        description="Optional ISO-639-1 language code (e.g., 'ko', 'en').",
    ),
]
SpeechText = Annotated[
    str,
    pydantic.Field(description="Text to synthesize into speech audio."),
]
SpeechVoice = Annotated[
    str,
    pydantic.Field(description="Optional voice identifier for speech output."),
]


async def _fetch_audio_upload(
    media: models.MediaState,
    audio_url: str,
) -> tuple[str, bytes, str]:
    audio_bytes, filename, content_type = await net.fetch_media(
        media,
        audio_url,
        expected_kind="audio",
        max_bytes=_MAX_AUDIO_BYTES,
    )
    return filename, audio_bytes, content_type or "application/octet-stream"


def _register_transcribe(server: models.AppServer) -> None:
    @server.tool()
    async def transcribe_audio(
        audio_url: AudioUrl,
        response_format: models.AudioResponseFormat = "json",
        language: AudioLanguage | None = None,
    ) -> str:
        """Transcribe an audio file from a URL into text or subtitles."""
        audio = server.state.audio
        file_tuple = await _fetch_audio_upload(server.state.media, audio_url)
        optional_args: dict[str, str] = {}
        if language is not None:
            optional_args["language"] = language
        transcription = await audio.openai_client.audio.transcriptions.create(
            model=audio.transcribe_model,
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
        audio_url: AudioUrl,
        response_format: models.AudioResponseFormat = "json",
    ) -> str:
        """Translate a spoken audio file from a URL into English text."""
        audio = server.state.audio
        file_tuple = await _fetch_audio_upload(server.state.media, audio_url)
        translation = await audio.openai_client.audio.translations.create(
            model=audio.transcribe_model,
            file=file_tuple,
            response_format=response_format,
        )
        return translation if isinstance(translation, str) else translation.text


def _register_speech(server: models.AppServer) -> None:
    @server.tool()
    async def generate_speech(
        text: SpeechText,
        voice: SpeechVoice | None = None,
        ctx: mcpserver.Context[models.AppState] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, models.SpeechResult]:
        """Synthesize speech from text and return its WAV audio URL."""
        audio = server.state.audio
        media = server.state.media
        audio_id = uuid.uuid4().hex
        output_path = net.artifact_path(media.audio_dir, audio_id, "wav")
        if output_path is None:
            raise ValueError(f"Invalid audio ID: {audio_id}")

        response = await audio.openai_client.audio.speech.create(
            model=audio.speech_model,
            voice=voice or "default",
            input=text,
            response_format="wav",
        )
        await asyncio.to_thread(output_path.write_bytes, response.content)
        base_url = net.resolve_base_url(
            net.request_headers(ctx),
            media.allowed_hosts,
            media.public_url,
        )
        audio_url = f"{base_url}/media/audio/{audio_id}.wav"
        return models.with_resource_link(
            models.SpeechResult(audio_id=audio_id, audio_url=audio_url),
            audio_url,
            "audio/wav",
        )


def register(
    server: models.AppServer,
    *,
    enable_transcribe: bool,
    enable_speech: bool,
) -> None:
    """Register enabled audio tools and routes on server."""
    if enable_transcribe:
        _register_transcribe(server)
    if enable_speech:
        _register_speech(server)
