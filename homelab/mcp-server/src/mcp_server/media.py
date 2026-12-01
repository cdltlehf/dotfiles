# SPDX-License-Identifier: MIT
"""Shared media artifact storage, HTTP serving, and async job runner."""

import asyncio
from collections.abc import Awaitable, Sequence
import contextlib
import dataclasses
import enum
import pathlib
import re
from typing import Annotated, Final, Literal
import urllib.parse
import uuid

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic
from starlette import requests
from starlette import responses

from mcp_server import net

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


MAX_JOBS: Final[int] = 8
_ARTIFACT_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{32}$")
MEDIA_TYPES: Final[dict[MediaKind, tuple[str, str]]] = {
    "images": ("png", "image/png"),
    "audio": ("wav", "audio/wav"),
    "videos": ("mp4", "video/mp4"),
}

JOB_ID_FIELD = pydantic.Field(
    description="Identifier of an async media job (for status checking).",
)
WAIT_SECONDS_FIELD = pydantic.Field(
    ge=0.0,
    le=30.0,
    description="Maximum seconds to wait for job completion.",
)


class JobStatus(pydantic.BaseModel):
    """Represents the serialized status of an asynchronous media job."""

    job_id: str
    status: JobState
    media_url: str | None = None
    error: str | None = None


class MediaResult(pydantic.BaseModel):
    """Represents a generated media file URL."""

    url: str


def with_resource_link(
    result: pydantic.BaseModel,
    uri: str | None,
    mime_type: str,
) -> mcp_types.CallToolResult:
    """Return a structured tool result that also links its file, if any."""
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


def media_url_for(
    store: MediaStore,
    ctx: object,
    kind: MediaKind,
    artifact_id: str,
) -> str:
    """Build the public or request-scoped URL for a stored media artifact."""
    extension, _ = MEDIA_TYPES[kind]
    base_url = net.resolve_base_url(
        net.request_headers(ctx),
        store.allowed_hosts,
        store.public_url,
    )
    return f"{base_url}/media/{kind}/{artifact_id}.{extension}"


def artifact_result(
    store: MediaStore,
    ctx: object,
    kind: MediaKind,
    artifact_id: str,
) -> mcp_types.CallToolResult:
    """Build a CallToolResult with a MediaResult and resource link."""
    _, mime_type = MEDIA_TYPES[kind]
    uri = media_url_for(store, ctx, kind, artifact_id)
    return with_resource_link(MediaResult(url=uri), uri, mime_type)


def artifact_path(
    store: MediaStore,
    kind: MediaKind,
    artifact_id: str,
) -> pathlib.Path | None:
    """Return the validated artifact path for a hex ID, or None if invalid."""
    if not _ARTIFACT_ID_PATTERN.fullmatch(artifact_id):
        return None
    extension, _ = MEDIA_TYPES[kind]
    return store.dirs[kind] / f"{artifact_id}.{extension}"


def new_artifact(
    store: MediaStore,
    kind: MediaKind,
) -> tuple[str, pathlib.Path]:
    """Allocate a new hex artifact ID and its target filesystem path."""
    artifact_id = uuid.uuid4().hex
    extension, _ = MEDIA_TYPES[kind]
    return artifact_id, store.dirs[kind] / f"{artifact_id}.{extension}"


def find_artifact(
    store: MediaStore,
    artifact_id: str,
    kinds: Sequence[MediaKind] = ("images", "videos"),
) -> tuple[MediaKind, pathlib.Path] | None:
    """Locate an existing persisted artifact across the given media kinds."""
    for kind in kinds:
        path = artifact_path(store, kind, artifact_id)
        if path is not None and path.is_file():
            return kind, path
    return None


def _local_media_path(
    store: MediaStore,
    source: str,
    expected_kind: MediaKind,
) -> pathlib.Path | None:
    extension, _ = MEDIA_TYPES[expected_kind]
    prefix = f"/media/{expected_kind}/"
    suffix = f".{extension}"

    artifact_id: str | None = None
    if source.startswith(prefix) and source.endswith(suffix):
        artifact_id = source.removeprefix(prefix).removesuffix(suffix)
    elif not source.startswith(("http://", "https://")):
        artifact_id = source
    else:
        parsed = urllib.parse.urlsplit(source)
        hostname = (parsed.hostname or "").lower()
        if (
            hostname in store.allowed_hosts
            and parsed.path.startswith(prefix)
            and parsed.path.endswith(suffix)
        ):
            artifact_id = parsed.path.removeprefix(prefix).removesuffix(suffix)

    if artifact_id is None:
        return None
    source_job = store.jobs.get(artifact_id)
    if source_job is not None and source_job.status != JobState.COMPLETED:
        raise ValueError(f"Job {artifact_id} is not completed.")
    path = artifact_path(store, expected_kind, artifact_id)
    if path is None or not path.is_file():
        raise ValueError(f"Media {artifact_id} not found.")
    return path


async def fetch_media(
    store: MediaStore,
    http_client: httpx.AsyncClient,
    source: str,
    *,
    expected_kind: MediaKind,
    max_bytes: int,
) -> tuple[bytes, str, str]:
    """Read local server media directly, or fetch external public URLs."""
    extension, default_mime = MEDIA_TYPES[expected_kind]
    local_path = _local_media_path(store, source, expected_kind)
    if local_path is not None:
        size = await asyncio.to_thread(lambda: local_path.stat().st_size)
        if size > max_bytes:
            raise ValueError("Media file exceeds size limit.")
        data = await asyncio.to_thread(local_path.read_bytes)
        return data, local_path.name, default_mime

    data, final_url, content_type, _ = await net.fetch_limited(
        http_client,
        source,
        max_bytes=max_bytes,
    )
    url_path = urllib.parse.urlsplit(final_url).path
    filename = pathlib.PurePosixPath(url_path).name or f"media.{extension}"
    return data, filename, content_type


async def fetch_any_media(
    store: MediaStore,
    http_client: httpx.AsyncClient,
    source: str,
    *,
    max_bytes: int,
) -> tuple[bytes, str]:
    """Fetch an image, audio, or video from a local ID/URL or public URL."""
    if not source.startswith(("http://", "https://")) and not source.startswith(
        "/media/",
    ):
        found = find_artifact(store, source, ("images", "audio", "videos"))
        if found is None:
            raise ValueError(f"Media {source} not found.")
        kind, _ = found
        data, name, _ = await fetch_media(
            store,
            http_client,
            source,
            expected_kind=kind,
            max_bytes=max_bytes,
        )
        return data, name

    parsed_path = (
        urllib.parse.urlsplit(source).path
        if source.startswith(("http://", "https://"))
        else source
    )
    for kind in MEDIA_TYPES:
        if parsed_path.startswith(f"/media/{kind}/"):
            data, name, _ = await fetch_media(
                store,
                http_client,
                source,
                expected_kind=kind,
                max_bytes=max_bytes,
            )
            return data, name

    data, final_url, _, _ = await net.fetch_limited(
        http_client,
        source,
        max_bytes=max_bytes,
    )
    url_path = urllib.parse.urlsplit(final_url).path
    return data, pathlib.PurePosixPath(url_path).name or "media.bin"


def create_job(
    jobs: dict[str, MediaJob],
    job_id: str,
    *,
    kind: AsyncMediaKind,
) -> MediaJob:
    """Register a new async media job, evicting a finished one if full."""
    if len(jobs) >= MAX_JOBS:
        finished = {JobState.COMPLETED, JobState.FAILED}
        evictable = (
            existing_id
            for existing_id, existing_job in jobs.items()
            if existing_job.status in finished
        )
        evictable_id = next(evictable, None)
        if evictable_id is None:
            raise RuntimeError("Server is busy.")
        jobs.pop(evictable_id)
    job = MediaJob(job_id=job_id, kind=kind)
    jobs[job_id] = job
    return job


async def run_job(
    job: MediaJob,
    work: Awaitable[None],
    *,
    handled_errors: tuple[type[Exception], ...],
) -> None:
    """Execute ``work`` and transition ``job`` through its lifecycle."""
    job.status = JobState.PROCESSING
    try:
        await work
        job.status = JobState.COMPLETED
    except handled_errors as error:
        job.status = JobState.FAILED
        job.error = str(error)
    finally:
        if job.status != JobState.COMPLETED:
            job.status = JobState.FAILED
            if not job.error:
                job.error = "Job failed unexpectedly."
        job.event.set()


def submit_job(
    store: MediaStore,
    job_id: str,
    kind: AsyncMediaKind,
    work: Awaitable[None],
    *,
    handled_errors: tuple[type[Exception], ...],
) -> JobStatus:
    """Create, schedule, and return the initial status of an async job."""
    job = create_job(store.jobs, job_id, kind=kind)
    task = asyncio.create_task(
        run_job(job, work, handled_errors=handled_errors),
    )
    store.running_tasks.add(task)
    task.add_done_callback(store.running_tasks.discard)
    return JobStatus(job_id=job_id, status=job.status)


async def settle_job(job: MediaJob, wait_seconds: float) -> None:
    """Wait up to ``wait_seconds`` for an in-flight job to finish."""
    if wait_seconds > 0 and job.status in {
        JobState.PENDING,
        JobState.PROCESSING,
    }:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(job.event.wait(), timeout=wait_seconds)


def _not_found() -> responses.Response:
    return responses.Response(
        content="Media not found.",
        status_code=404,
        media_type="text/plain",
    )


def register_routes(
    server: mcpserver.MCPServer[object],
    store: MediaStore,
) -> None:
    """Register the shared HTTP route that serves generated media files."""

    @server.custom_route("/media/{kind}/{filename}", methods=["GET"])
    async def serve_media(request: requests.Request) -> responses.Response:
        """Serve a generated media file by kind and hex ID."""
        await asyncio.sleep(0)
        kind = str(request.path_params.get("kind", ""))
        filename = str(request.path_params.get("filename", ""))
        media_kind = next((k for k in MEDIA_TYPES if k == kind), None)
        if media_kind is None:
            return _not_found()
        extension, mime_type = MEDIA_TYPES[media_kind]
        suffix = f".{extension}"
        if not filename.endswith(suffix):
            return _not_found()
        artifact_id = filename.removesuffix(suffix)
        path = artifact_path(store, media_kind, artifact_id)
        if path is not None and path.is_file():
            return responses.FileResponse(path, media_type=mime_type)
        return _not_found()


def register(
    server: mcpserver.MCPServer[object],
    store: MediaStore,
) -> None:
    """Register the shared ``get_media_url`` tool on ``server``."""

    @server.tool()
    async def get_media_url(
        job_id: Annotated[str, JOB_ID_FIELD],
        wait_seconds: Annotated[float, WAIT_SECONDS_FIELD] = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, JobStatus]:
        """Return an async media job's status and full-resolution URL."""
        job = store.jobs.get(job_id)
        if job is None:
            found = find_artifact(store, job_id, ("images", "videos"))
            if found is not None:
                kind, _ = found
                uri = media_url_for(store, ctx, kind, job_id)
                _, mime_type = MEDIA_TYPES[kind]
                return with_resource_link(
                    JobStatus(
                        job_id=job_id,
                        status=JobState.COMPLETED,
                        media_url=uri,
                    ),
                    uri,
                    mime_type,
                )
            return with_resource_link(
                JobStatus(
                    job_id=job_id,
                    status=JobState.FAILED,
                    error=f"Job {job_id} not found.",
                ),
                None,
                "application/octet-stream",
            )

        await settle_job(job, wait_seconds)
        _, mime_type = MEDIA_TYPES[job.kind]
        uri = (
            media_url_for(store, ctx, job.kind, job_id)
            if job.status == JobState.COMPLETED
            else None
        )
        return with_resource_link(
            JobStatus(
                job_id=job_id,
                status=job.status,
                media_url=uri,
                error=job.error,
            ),
            uri,
            mime_type,
        )
