# SPDX-License-Identifier: MIT
"""Shared data models and server state for mcp-server."""

import asyncio
import dataclasses
import enum
import pathlib
from typing import Annotated, Literal

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
import pydantic


class JobState(enum.StrEnum):
    """Represents the execution state of an asynchronous media job."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


ImageDimension = Annotated[
    int,
    pydantic.Field(
        gt=0,
        le=4096,
        multiple_of=8,
        description=(
            "Output image dimension in pixels (multiple of 8, max 4096)."
        ),
    ),
]
AudioResponseFormat = Annotated[
    Literal["json", "text", "srt", "vtt"],
    pydantic.Field(description="Output format for the transcription response."),
]
MediaKind = Literal["images", "audio", "videos"]
AsyncMediaKind = Literal["images", "videos"]


class HiresOptions(pydantic.BaseModel):
    """Options for two-pass hires fix image generation."""

    scale: float | None = pydantic.Field(
        default=None,
        gt=1.0,
        le=4.0,
        description=(
            "Upscale multiplier (1.0 < scale <= 4.0); generates at "
            "size / scale and upscales back to target dimensions."
        ),
    )
    hr_steps: int | None = pydantic.Field(
        default=None,
        gt=0,
        le=50,
        description="Sampling steps for the second-pass hires fix.",
    )
    denoising_strength: float | None = pydantic.Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Denoising strength for the second-pass hires fix.",
    )
    upscaler: str | None = pydantic.Field(
        default=None,
        description="Upscaler name or filename for the second-pass hires fix.",
    )


class LoraOption(pydantic.BaseModel):
    """LoRA adapter name and weight to apply during image generation."""

    name: str = pydantic.Field(
        min_length=1,
        description="LoRA model filename without extension.",
    )
    weight: float = pydantic.Field(
        default=1.0,
        ge=-2.0,
        le=2.0,
        description="LoRA strength weight.",
    )


@dataclasses.dataclass
class MediaJob:
    """Represents an asynchronous media generation or editing job."""

    job_id: str
    kind: AsyncMediaKind = "images"
    status: JobState = JobState.PENDING
    event: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)
    error: str | None = None


class JobStatus(pydantic.BaseModel):
    """Represents the serialized status of an asynchronous media job."""

    job_id: str
    status: JobState
    media_url: str | None = None
    error: str | None = None


class SpeechResult(pydantic.BaseModel):
    """Represents a synthesized speech audio file and its URL."""

    audio_id: str
    audio_url: str


class VideoResult(pydantic.BaseModel):
    """Represents a generated or merged video file and its URL."""

    video_id: str
    video_url: str


class MediaInfo(pydantic.BaseModel):
    """Probed metadata for a media file."""

    duration: float
    width: int | None = None
    height: int | None = None
    has_video: bool
    has_audio: bool


def with_resource_link(
    result: pydantic.BaseModel,
    uri: str | None,
    mime_type: str,
) -> mcp_types.CallToolResult:
    """Return a structured tool result that also links its file, if any.

    Args:
        result: The structured result, also serialized as text content.
        uri: The URL of the file the result describes, or ``None``.
        mime_type: The media type of the file at ``uri``.
    """
    content: list[mcp_types.ContentBlock] = [
        mcp_types.TextContent(text=result.model_dump_json(indent=2)),
    ]
    if uri is not None:
        content.append(
            mcp_types.ResourceLink(
                name=uri.rsplit("/", 1)[-1],
                uri=uri,
                mime_type=mime_type,
            ),
        )
    return mcp_types.CallToolResult(
        content=content,
        structured_content=result.model_dump(mode="json", by_alias=True),
    )


class CurrentTimeResult(pydantic.BaseModel):
    """Represents the current local date, time, and weekday."""

    timezone: str
    iso_datetime: str
    weekday: str


class SearchResultItem(pydantic.BaseModel):
    """Represents a single web search result."""

    title: str
    url: str
    snippet: str
    engine: str | None = None


class MemoryItem(pydantic.BaseModel):
    """Represents a stored or recalled long-term memory entry."""

    memory_id: str
    content: str
    scope: str
    tags: list[str]
    created_at: str
    expires_at: str | None = None
    score: float | None = None


class MemoryRecallResult(pydantic.BaseModel):
    """Represents the result of a long-term memory search."""

    memories: list[MemoryItem]


class MemoryForgetResult(pydantic.BaseModel):
    """Represents the result of deleting a long-term memory entry."""

    memory_id: str
    deleted: bool


@dataclasses.dataclass
class WebState:
    """Holds HTTP client and SearXNG base URL for web tools."""

    http_client: httpx.AsyncClient
    searxng_base_url: str


@dataclasses.dataclass
class MediaState:
    """Manages media directories, URLs, and async media jobs."""

    http_client: httpx.AsyncClient
    allowed_hosts: frozenset[str]
    public_url: str
    image_dir: pathlib.Path
    audio_dir: pathlib.Path
    video_dir: pathlib.Path
    jobs: dict[str, MediaJob] = dataclasses.field(
        default_factory=dict[str, MediaJob],
    )
    running_tasks: set[asyncio.Task[None]] = dataclasses.field(
        default_factory=set[asyncio.Task[None]],
    )


@dataclasses.dataclass
class ImageState:
    """Holds image generation client and default prompt tags."""

    image_client: openai.AsyncClient
    default_positive_prompt: str
    default_negative_prompt: str


@dataclasses.dataclass
class AudioState:
    """Holds audio client and default speech/transcription models."""

    openai_client: openai.AsyncClient
    speech_model: str
    transcribe_model: str


@dataclasses.dataclass
class MemoryState:
    """Holds SQLite memory database path, embedding client, and lock."""

    database_path: pathlib.Path
    openai_client: openai.AsyncClient
    embedding_model: str
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)


@dataclasses.dataclass
class AppState:
    """Composes domain-scoped runtime states for mcp-server."""

    web: WebState
    media: MediaState
    image: ImageState
    audio: AudioState
    memory: MemoryState


class AppServer(mcpserver.MCPServer[AppState]):
    """MCP server that retains a reference to active app state."""

    state: AppState
