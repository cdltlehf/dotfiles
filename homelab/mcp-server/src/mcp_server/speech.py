# SPDX-License-Identifier: Beerware
"""Text-to-speech synthesis and voice cloning tools for mcp-server."""

import asyncio
import base64
import dataclasses
import pathlib
import re
from typing import Annotated, Final

from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic

from mcp_server import media
from mcp_server import tool

_SPEECH_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    openai.OpenAIError,
    ValueError,
)
_VOICE_EXTENSIONS: Final[tuple[str, ...]] = (
    ".wav",
    ".mp3",
    ".flac",
    ".ogg",
    ".m4a",
)
_VOICE_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
)
_DEFAULT_VOICE: Final[str] = "default"

_TEXT_FIELD = pydantic.Field(
    description="Text to synthesize into speech audio.",
)
_VOICE_FIELD = pydantic.Field(
    description=(
        "Optional voice name from list_speech_voices or a model-defined voice;"
        " omit to use the default preset or server default."
    ),
)
_LANG_FIELD = pydantic.Field(
    description="Optional ISO-639-1 language code (for example, en, ko, ja).",
)


class SpeechVoice(pydantic.BaseModel):
    """Represents a preset voice stored in the server's voices directory."""

    name: str
    has_transcript: bool


class SpeechVoiceList(pydantic.BaseModel):
    """Represents the preset voices available for speech generation."""

    voices: list[SpeechVoice]


@dataclasses.dataclass(frozen=True)
class _SpeechBackend:
    openai_client: openai.AsyncClient
    store: media.MediaStore
    speech_model: str
    voices_dir: pathlib.Path


@dataclasses.dataclass(frozen=True, kw_only=True)
class _SynthesisRequest:
    text: str
    voice: str | None = None
    lang: str | None = None
    speaker_ref: bytes | None = None
    speaker_ref_text: str | None = None


def _find_voice_audio(
    voices_dir: pathlib.Path,
    name: str,
) -> pathlib.Path | None:
    if not _VOICE_NAME_PATTERN.match(name) or not voices_dir.is_dir():
        return None
    root = voices_dir.resolve()
    for ext in _VOICE_EXTENSIONS:
        candidate = (voices_dir / f"{name}{ext}").resolve()
        if candidate.parent == root and candidate.is_file():
            return candidate
    return None


def _list_preset_voices(voices_dir: pathlib.Path) -> list[SpeechVoice]:
    if not voices_dir.is_dir():
        return []
    found: dict[str, bool] = {}
    for path in sorted(voices_dir.iterdir()):
        if not path.is_file():
            continue
        if path.suffix.lower() not in _VOICE_EXTENSIONS:
            continue
        name = path.stem
        if name in found or not _VOICE_NAME_PATTERN.match(name):
            continue
        transcript_path = voices_dir / f"{name}.txt"
        found[name] = transcript_path.is_file()
    return [
        SpeechVoice(name=name, has_transcript=has_transcript)
        for name, has_transcript in sorted(found.items())
    ]


def _read_preset_voice(
    voices_dir: pathlib.Path,
    name: str,
) -> tuple[bytes, str | None] | None:
    audio_path = _find_voice_audio(voices_dir, name)
    if audio_path is None:
        return None
    if audio_path.stat().st_size > media.MAX_AUDIO_BYTES:
        msg = f"Preset voice '{name}' exceeds the maximum audio size."
        raise ValueError(msg)
    audio_bytes = audio_path.read_bytes()
    transcript_path = voices_dir / f"{name}.txt"
    transcript = (
        transcript_path.read_text(encoding="utf-8").strip() or None
        if transcript_path.is_file()
        else None
    )
    return audio_bytes, transcript


async def _synthesize_and_save(
    backend: _SpeechBackend,
    output_path: pathlib.Path,
    req: _SynthesisRequest,
) -> None:
    extra_body: dict[str, object] = {}
    if req.lang:
        extra_body["lang"] = req.lang
    if req.speaker_ref is not None:
        extra_body["speaker_ref_b64"] = base64.b64encode(
            req.speaker_ref,
        ).decode("ascii")
    if req.speaker_ref_text:
        extra_body["speaker_ref_text"] = req.speaker_ref_text
    response = await backend.openai_client.audio.speech.create(
        model=backend.speech_model,
        voice=req.voice or _DEFAULT_VOICE,
        input=req.text,
        response_format="wav",
        extra_body=extra_body or None,
    )
    await asyncio.to_thread(output_path.write_bytes, response.content)


async def _synthesize_with_preset(
    backend: _SpeechBackend,
    output_path: pathlib.Path,
    text: str,
    *,
    voice: str | None,
    lang: str | None,
) -> None:
    lookup = voice or _DEFAULT_VOICE
    preset = await asyncio.to_thread(
        _read_preset_voice,
        backend.voices_dir,
        lookup,
    )
    if preset is not None:
        speaker_ref, speaker_ref_text = preset
        req = _SynthesisRequest(
            text=text,
            lang=lang,
            speaker_ref=speaker_ref,
            speaker_ref_text=speaker_ref_text,
        )
    else:
        req = _SynthesisRequest(text=text, voice=voice, lang=lang)
    await _synthesize_and_save(backend, output_path, req)


def build_tools(
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    *,
    speech_model: str = "default",
    voices_dir: pathlib.Path | None = None,
) -> tuple[tool.Tool, ...]:
    """Build speech synthesis and preset voice listing tools."""
    backend = _SpeechBackend(
        openai_client=openai_client,
        store=store,
        speech_model=speech_model,
        voices_dir=voices_dir or (store.media_dir / "voices"),
    )

    async def list_speech_voices() -> SpeechVoiceList:
        """List preset voices available in the server's voices directory."""
        voices = await asyncio.to_thread(
            _list_preset_voices,
            backend.voices_dir,
        )
        return SpeechVoiceList(voices=voices)

    async def start_speech_generation(
        text: Annotated[str, _TEXT_FIELD],
        voice: Annotated[str | None, _VOICE_FIELD] = None,
        language: Annotated[str | None, _LANG_FIELD] = None,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Start an async TTS job; poll with get_job_result."""
        job_id, output_path = media.allocate_artifact(store, "audio")
        work = _synthesize_with_preset(
            backend,
            output_path,
            text,
            voice=voice,
            lang=language,
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind="audio",
                work=work,
                handled_errors=_SPEECH_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (list_speech_voices, start_speech_generation)
