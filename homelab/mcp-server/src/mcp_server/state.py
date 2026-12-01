# SPDX-License-Identifier: MIT
"""Runtime state and shared media job primitives for mcp-server."""

import asyncio
import dataclasses
import enum
import pathlib
from typing import Literal

import httpx
from mcp.server import mcpserver
import openai

type MediaKind = Literal["images", "audio", "videos"]
type AsyncMediaKind = Literal["images", "videos"]


class JobState(enum.StrEnum):
    """Represents the execution state of an asynchronous media job."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclasses.dataclass
class MediaJob:
    """Represents an asynchronous media generation or editing job."""

    job_id: str
    kind: AsyncMediaKind = "images"
    status: JobState = JobState.PENDING
    event: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)
    error: str | None = None


@dataclasses.dataclass(frozen=True)
class WebConfig:
    """Configuration for web search tools."""

    searxng_base_url: str


@dataclasses.dataclass
class MediaStore:
    """Manages media directories, public URLs, and async media jobs."""

    allowed_hosts: frozenset[str]
    public_url: str
    dirs: dict[MediaKind, pathlib.Path]
    jobs: dict[str, MediaJob] = dataclasses.field(
        default_factory=dict[str, MediaJob],
    )
    running_tasks: set[asyncio.Task[None]] = dataclasses.field(
        default_factory=set[asyncio.Task[None]],
    )


@dataclasses.dataclass(frozen=True)
class ImageConfig:
    """Client and default prompts for image generation and editing."""

    client: openai.AsyncClient
    default_positive_prompt: str
    default_negative_prompt: str


@dataclasses.dataclass(frozen=True)
class AudioConfig:
    """Model defaults for speech synthesis and transcription."""

    speech_model: str
    transcribe_model: str


@dataclasses.dataclass
class MemoryStore:
    """Database path, embedding model, and write lock for memory tools."""

    database_path: pathlib.Path
    embedding_model: str
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    schema_initialized: bool = False


@dataclasses.dataclass
class AppState:
    """Owns shared clients and domain-scoped configs for mcp-server."""

    http_client: httpx.AsyncClient
    openai_client: openai.AsyncClient
    web: WebConfig
    media: MediaStore
    image: ImageConfig
    audio: AudioConfig
    memory: MemoryStore


class AppServer(mcpserver.MCPServer[AppState]):
    """MCP server that retains a reference to active app state."""

    state: AppState
