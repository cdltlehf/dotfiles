# SPDX-License-Identifier: MIT
"""Audio transcription and speech synthesis tools for mcp-server."""

import asyncio
import pathlib
from typing import Annotated, Final
import urllib.parse
import uuid

from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic
from starlette import requests
from starlette import responses

from mcp_server import models
from mcp_server import net

_MAX_AUDIO_BYTES: Final[int] = 20 * 1024 * 1024

AudioUrl = Annotated[
    str,
    pydantic.Field(description="HTTP or HTTPS URL of the source audio file."),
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
    state: models.AppState,
    audio_url: str,
) -> tuple[str, bytes, str]:
    audio_bytes, final_url, content_type, _ = await net.fetch_limited(
        state.http_client,
        audio_url,
        max_bytes=_MAX_AUDIO_BYTES,
    )
    filename = (
        pathlib.PurePosixPath(urllib.parse.urlsplit(final_url).path).name
        or "audio.wav"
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
        state = server.state
        file_tuple = await _fetch_audio_upload(state, audio_url)
        optional_args: dict[str, str] = {}
        if language is not None:
            optional_args["language"] = language
        transcription = await state.openai_client.audio.transcriptions.create(
            model=state.transcribe_model,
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
        state = server.state
        file_tuple = await _fetch_audio_upload(state, audio_url)
        translation = await state.openai_client.audio.translations.create(
            model=state.transcribe_model,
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
        state = server.state
        audio_id = uuid.uuid4().hex
        output_path = net.artifact_path(state.audio_dir, audio_id, "wav")
        if output_path is None:
            raise ValueError(f"Invalid audio ID: {audio_id}")

        response = await state.openai_client.audio.speech.create(
            model=state.speech_model,
            voice=voice or "default",
            input=text,
            response_format="wav",
        )
        await asyncio.to_thread(output_path.write_bytes, response.content)
        headers = ctx.headers if ctx else None
        base_url = net.resolve_base_url(
            headers,
            state.allowed_hosts,
            state.public_url,
        )
        audio_url = f"{base_url}/audio/{audio_id}.wav"
        return models.with_resource_link(
            models.SpeechResult(audio_id=audio_id, audio_url=audio_url),
            audio_url,
            "audio/wav",
        )

    @server.custom_route("/audio/{filename}", methods=["GET"])
    async def serve_audio(request: requests.Request) -> responses.Response:
        """Serve a generated speech clip as a WAV response."""
        await asyncio.sleep(0)
        filename = str(request.path_params.get("filename", ""))
        if not filename.endswith(".wav"):
            return responses.Response(
                content="Audio not found.",
                status_code=404,
                media_type="text/plain",
            )
        audio_id = filename.removesuffix(".wav")
        audio_path = net.artifact_path(server.state.audio_dir, audio_id, "wav")
        if audio_path is not None and audio_path.is_file():
            return responses.FileResponse(audio_path, media_type="audio/wav")
        return responses.Response(
            content="Audio not found.",
            status_code=404,
            media_type="text/plain",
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
