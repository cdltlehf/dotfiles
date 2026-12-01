# SPDX-License-Identifier: MIT
"""Text-to-speech synthesis tool for mcp-server."""

import asyncio
from typing import Annotated

from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic

from mcp_server import media
from mcp_server import tool

_TEXT_FIELD = pydantic.Field(
    description="Text to synthesize into speech audio.",
)
_VOICE_FIELD = pydantic.Field(description="Optional voice identifier.")


def build_tools(
    openai_client: openai.AsyncClient,
    store: media.MediaStore,
    *,
    speech_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build the speech synthesis tool."""

    async def generate_speech(
        text: Annotated[str, _TEXT_FIELD],
        voice: Annotated[str | None, _VOICE_FIELD] = None,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.MediaResult]:
        """Synthesize speech from text and return its WAV audio URL."""
        audio_id, output_path = media.allocate_artifact(store, "audio")
        response = await openai_client.audio.speech.create(
            model=speech_model,
            voice=voice or "default",
            input=text,
            response_format="wav",
        )
        await asyncio.to_thread(output_path.write_bytes, response.content)
        return media.build_artifact_result(store, ctx, "audio", audio_id)

    return (generate_speech,)
