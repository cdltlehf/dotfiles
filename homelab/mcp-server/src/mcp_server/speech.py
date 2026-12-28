# SPDX-License-Identifier: Beerware
"""Text-to-speech synthesis and voice cloning tools for mcp-server."""

import asyncio
import base64
import dataclasses
import pathlib
import re
import shutil
import tempfile
from typing import Annotated, Final

from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic

from mcp_server import audio
from mcp_server import media
from mcp_server import tool

_SPEECH_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    openai.OpenAIError,
    ValueError,
)
_PARAGRAPH_SPLIT_PATTERN: Final[re.Pattern[str]] = re.compile(r"\n+")
_SENTENCE_SPLIT_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?<=[.!?。\uff01\uff1f])\s+",
)
_DEFAULT_SENTENCE_GAP_SECONDS: Final[float] = 0.4
_DEFAULT_PARAGRAPH_GAP_SECONDS: Final[float] = 0.8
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


class SpeechOptions(pydantic.BaseModel):
    """Optional pacing controls for speech synthesis."""

    sentence_gap_seconds: float = pydantic.Field(
        default=_DEFAULT_SENTENCE_GAP_SECONDS,
        ge=0.0,
        le=2.0,
        description="Optional silence gap in seconds inserted between sentences.",
    )
    paragraph_gap_seconds: float = pydantic.Field(
        default=_DEFAULT_PARAGRAPH_GAP_SECONDS,
        ge=0.0,
        le=5.0,
        description="Optional silence gap in seconds inserted between paragraphs.",
    )


class SpeechVoiceList(pydantic.BaseModel):
    """Represents the preset voices available for speech generation."""

    voices: list[str]


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _SpeechBackend:
    openai_client: openai.AsyncClient
    store: media.MediaStore
    speech_model: str
    voices_dir: pathlib.Path


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _SynthesisRequest:
    text: str
    voice: str | None = None
    lang: str | None = None
    speaker_ref: bytes | None = None
    speaker_ref_text: str | None = None
    sentence_gap_seconds: float = _DEFAULT_SENTENCE_GAP_SECONDS
    paragraph_gap_seconds: float = _DEFAULT_PARAGRAPH_GAP_SECONDS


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


def _list_preset_voices(voices_dir: pathlib.Path) -> list[str]:
    if not voices_dir.is_dir():
        return []
    found: set[str] = set()
    for path in sorted(voices_dir.iterdir()):
        if not path.is_file():
            continue
        if path.suffix.lower() not in _VOICE_EXTENSIONS:
            continue
        name = path.stem
        if _VOICE_NAME_PATTERN.match(name):
            found.add(name)
    return sorted(found)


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


def _split_paragraphs_and_sentences(
    text: str,
    *,
    sentence_gap: float,
    paragraph_gap: float,
) -> list[tuple[str, float]]:
    chunks: list[tuple[str, float]] = []
    paragraphs = [
        p.strip()
        for p in _PARAGRAPH_SPLIT_PATTERN.split(text.strip())
        if p.strip()
    ]
    for p_idx, paragraph in enumerate(paragraphs):
        sentences = [
            part.strip()
            for part in _SENTENCE_SPLIT_PATTERN.split(paragraph)
            if part.strip()
        ]
        last_paragraph = p_idx == len(paragraphs) - 1
        for s_idx, sentence in enumerate(sentences):
            last_sentence = s_idx == len(sentences) - 1
            if not last_sentence:
                gap_after = sentence_gap
            elif not last_paragraph:
                gap_after = paragraph_gap
            else:
                gap_after = 0.0
            chunks.append((sentence, gap_after))
    return chunks


async def _synthesize_and_save(
    backend: _SpeechBackend,
    output_path: pathlib.Path,
    request: _SynthesisRequest,
) -> None:
    chunks = _split_paragraphs_and_sentences(
        request.text,
        sentence_gap=request.sentence_gap_seconds,
        paragraph_gap=request.paragraph_gap_seconds,
    )
    if len(chunks) <= 1:
        await _synthesize_single(backend, output_path, request)
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        segments: list[audio.AudioSegment] = []
        previous_reference = request.speaker_ref
        previous_reference_text = request.speaker_ref_text
        for idx, (chunk, gap_after) in enumerate(chunks):
            chunk_path = tmp / f"chunk_{idx}.wav"
            chunk_request = dataclasses.replace(
                request,
                text=chunk,
                voice=(
                    None if previous_reference is not None else request.voice
                ),
                speaker_ref=previous_reference,
                speaker_ref_text=previous_reference_text,
            )
            await _synthesize_single(backend, chunk_path, chunk_request)
            segments.append(
                audio.AudioSegment(
                    path=chunk_path,
                    gap_after_seconds=gap_after,
                ),
            )
            if request.speaker_ref is None:
                # Chain each chunk to the previous one to keep prosody smooth.
                previous_reference = await asyncio.to_thread(
                    chunk_path.read_bytes,
                )
                previous_reference_text = chunk
        rendered = tmp / "output.wav"
        await audio.concat_local_audio_files(segments, rendered)
        await asyncio.to_thread(shutil.move, str(rendered), str(output_path))


async def _synthesize_single(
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
    req: _SynthesisRequest,
) -> None:
    lookup = req.voice or _DEFAULT_VOICE
    preset = await asyncio.to_thread(
        _read_preset_voice,
        backend.voices_dir,
        lookup,
    )
    if preset is not None:
        speaker_ref, speaker_ref_text = preset
        req = dataclasses.replace(
            req,
            voice=None,
            speaker_ref=speaker_ref,
            speaker_ref_text=speaker_ref_text,
        )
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

    async def start_speech_generation(  # ruff: ignore[too-many-parameters] - keeps voice and language at top level for callers
        text: Annotated[str, _TEXT_FIELD],
        voice: Annotated[str | None, _VOICE_FIELD] = None,
        language: Annotated[str | None, _LANG_FIELD] = None,
        *,
        options: SpeechOptions | None = None,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Start an async TTS job; returns audio URL on completion."""
        resolved_options = options or SpeechOptions()
        job_id, output_path = media.allocate_artifact(store, "audio")
        work = _synthesize_with_preset(
            backend,
            output_path,
            _SynthesisRequest(
                text=text,
                voice=voice,
                lang=language,
                sentence_gap_seconds=resolved_options.sentence_gap_seconds,
                paragraph_gap_seconds=resolved_options.paragraph_gap_seconds,
            ),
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
