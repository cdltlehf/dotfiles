# SPDX-License-Identifier: MIT
"""Text-to-speech synthesis tool for mcp-server."""

import asyncio
import pathlib
from typing import Annotated, Final

import openai
import pydantic

from mcp_server import media
from mcp_server import tool

_SPEECH_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    openai.OpenAIError,
)

_TEXT_FIELD = pydantic.Field(
    description="Text to synthesize into speech audio.",
)
_VOICE_FIELD = pydantic.Field(
    description="Optional voice identifier; omit to use the server default.",
)


async def _synthesize_and_save(
    output_path: pathlib.Path,
    openai_client: openai.AsyncClient,
    speech_model: str,
    text: str,
    voice: str | None,
) -> None:
    response = await openai_client.audio.speech.create(
        model=speech_model,
        voice=voice or "default",
        input=text,
        response_format="wav",
    )
    await asyncio.to_thread(output_path.write_bytes, response.content)


def build_tools(
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    *,
    speech_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build the speech synthesis tool."""

    def start_speech_generation(
        text: Annotated[str, _TEXT_FIELD],
        voice: Annotated[str | None, _VOICE_FIELD] = None,
    ) -> media.JobStatus:
        """Start an async TTS job; poll with get_media_url."""
        job_id, output_path = media.allocate_artifact(store, "audio")
        work = _synthesize_and_save(
            output_path,
            openai_client,
            speech_model,
            text,
            voice,
        )
        return store.jobs.submit(
            job_id,
            "audio",
            work,
            handled_errors=_SPEECH_JOB_ERRORS,
        )

    return (start_speech_generation,)
