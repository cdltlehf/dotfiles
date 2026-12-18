# SPDX-License-Identifier: Beerware
"""Shared media artifact storage, HTTP serving, and async job runner."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Coroutine, Sequence
import concurrent.futures
import contextlib
import dataclasses
import enum
import io
import itertools
import pathlib
import re
from typing import Annotated, Final, Literal
import urllib.parse
import uuid

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
from mcp.server.mcpserver import exceptions as mcp_exceptions
from PIL import Image as PilImage
import pydantic
from starlette import requests
from starlette import responses

from mcp_server import net
from mcp_server import tool

type MediaKind = Literal["images", "audio", "videos"]


class JobState(enum.StrEnum):
    """Represents the execution state of an asynchronous media job."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


MEDIA_TYPES: Final[dict[MediaKind, tuple[str, str]]] = {
    "images": ("png", "image/png"),
    "audio": ("wav", "audio/wav"),
    "videos": ("mp4", "video/mp4"),
}

MAX_JOBS: Final[int] = 16
MAX_IMAGE_BYTES: Final[int] = 20 * 1024 * 1024
MAX_AUDIO_BYTES: Final[int] = 20 * 1024 * 1024
_MAX_INLINE_IMAGE_BYTES: Final[int] = 700 * 1024
_PREVIEW_SCALES: Final[tuple[float, ...]] = (1.0, 0.75, 0.5, 0.35)
_PREVIEW_QUALITIES: Final[tuple[int, ...]] = (85, 70, 55)


@dataclasses.dataclass
class MediaJob:
    """Represents an asynchronous media generation or editing job."""

    job_id: str
    kind: MediaKind | None = "images"
    status: JobState = JobState.PENDING
    event: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)
    text: str | None = None
    error: str | None = None

    async def run(
        self,
        work: Coroutine[object, object, str | None],
        *,
        handled_errors: tuple[type[Exception], ...],
    ) -> None:
        """Execute ``work`` and transition through the job lifecycle."""
        self.status = JobState.PROCESSING
        try:
            result = await work
            if isinstance(result, str):
                self.text = result
            self.status = JobState.COMPLETED
        except handled_errors as error:
            self.status = JobState.FAILED
            self.error = str(error)
        finally:
            if self.status != JobState.COMPLETED:
                self.status = JobState.FAILED
                if not self.error:
                    self.error = "Job failed unexpectedly."
            self.event.set()

    async def settle(self, wait_seconds: float) -> None:
        """Wait up to ``wait_seconds`` for the job to finish."""
        if wait_seconds > 0 and self.status in {
            JobState.PENDING,
            JobState.PROCESSING,
        }:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.event.wait(), timeout=wait_seconds)


class JobStatus(pydantic.BaseModel):
    """Represents the serialized status of an asynchronous media job."""

    job_id: str
    status: JobState
    url: str | None = None
    text: str | None = None
    error: str | None = None


class JobQueue:
    """Owns async media jobs and runs them on the server event loop."""

    def __init__(self) -> None:
        """Create an empty queue that is not yet running."""
        self._jobs: dict[str, MediaJob] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def get(self, job_id: str) -> MediaJob | None:
        """Return the job with ``job_id``, if it is still tracked."""
        return self._jobs.get(job_id)

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        """Bind the queue to the current loop and cancel jobs on exit."""
        self._loop = asyncio.get_running_loop()
        try:
            yield
        finally:
            pending = tuple(self._tasks)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            self._loop = None

    def submit(
        self,
        job_id: str,
        kind: MediaKind | None,
        work: Coroutine[object, object, str | None],
        *,
        handled_errors: tuple[type[Exception], ...],
    ) -> JobStatus:
        """Track and start ``work`` on the queue's loop from any thread."""
        loop = self._loop
        if loop is None:
            work.close()
            raise RuntimeError("Job queue is not running.")
        with contextlib.suppress(RuntimeError):
            if asyncio.get_running_loop() is loop:
                return self._enqueue(job_id, kind, work, handled_errors)
        result: concurrent.futures.Future[JobStatus] = (
            concurrent.futures.Future()
        )

        def enqueue() -> None:
            try:
                result.set_result(
                    self._enqueue(job_id, kind, work, handled_errors),
                )
            except (RuntimeError, mcp_exceptions.ToolError) as error:
                result.set_exception(error)

        loop.call_soon_threadsafe(enqueue)
        return result.result()

    def _enqueue(
        self,
        job_id: str,
        kind: MediaKind | None,
        work: Coroutine[object, object, str | None],
        handled_errors: tuple[type[Exception], ...],
    ) -> JobStatus:
        if len(self._jobs) >= MAX_JOBS:
            self._evict_finished(work)
        job = MediaJob(job_id=job_id, kind=kind)
        self._jobs[job_id] = job
        task = asyncio.create_task(
            job.run(work, handled_errors=handled_errors),
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return JobStatus(job_id=job_id, status=job.status)

    def _evict_finished(
        self,
        work: Coroutine[object, object, str | None],
    ) -> None:
        finished = {JobState.COMPLETED, JobState.FAILED}
        evictable_id = next(
            (
                existing_id
                for existing_id, existing_job in self._jobs.items()
                if existing_job.status in finished
            ),
            None,
        )
        if evictable_id is None:
            work.close()
            raise mcp_exceptions.ToolError("Server is busy.")
        self._jobs.pop(evictable_id)


@dataclasses.dataclass
class MediaStore:
    """Media directory, public URL, allowed hosts, and async media jobs."""

    allowed_hosts: frozenset[str]
    public_url: str
    media_dir: pathlib.Path
    jobs: JobQueue = dataclasses.field(default_factory=JobQueue)

    def ensure_dirs(self) -> None:
        """Create the per-kind media directories if they are missing."""
        for kind in MEDIA_TYPES:
            (self.media_dir / kind).mkdir(parents=True, exist_ok=True)


@dataclasses.dataclass(frozen=True, kw_only=True)
class MediaRequest:
    """Media source to fetch, with the size limit and kind it must match."""

    source: str
    max_bytes: int
    expected_kind: MediaKind | None = None


_PROCESS_TIMEOUT: Final[float] = 600.0
_ARTIFACT_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{32}$")

# Stays safely under the 60-second MCP SDK default client timeout.
POLL_WAIT_SECONDS: Final[float] = 50.0
_JOB_ID_FIELD = pydantic.Field(
    description="Async job ID (also usable as media ID once completed).",
)
_WAIT_SECONDS_FIELD = pydantic.Field(
    ge=0.0,
    le=POLL_WAIT_SECONDS,
    description=(
        "Optional seconds to wait for completion (0 returns immediately; "
        "up to 50s returns the completed result inline if finished in time)."
    ),
)

type JobId = Annotated[str, _JOB_ID_FIELD]
type WaitSeconds = Annotated[float, _WAIT_SECONDS_FIELD]


class MediaResult(pydantic.BaseModel):
    """Represents a generated media file URL."""

    url: str


def wrap_resource_link(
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


def build_media_url(
    store: MediaStore,
    ctx: object,
    kind: MediaKind,
    artifact_id: str,
) -> str:
    """Build the public or request-scoped URL for a stored media artifact."""
    extension, _ = MEDIA_TYPES[kind]
    base_url = net.resolve_base_url(
        net.get_request_headers(ctx),
        store.allowed_hosts,
        store.public_url,
    )
    return f"{base_url}/media/{kind}/{artifact_id}.{extension}"


def build_artifact_result(
    store: MediaStore,
    ctx: object,
    kind: MediaKind,
    artifact_id: str,
) -> mcp_types.CallToolResult:
    """Build a CallToolResult with a MediaResult and resource link."""
    _, mime_type = MEDIA_TYPES[kind]
    uri = build_media_url(store, ctx, kind, artifact_id)
    return wrap_resource_link(MediaResult(url=uri), uri, mime_type)


def resolve_artifact_path(
    store: MediaStore,
    kind: MediaKind,
    artifact_id: str,
) -> pathlib.Path | None:
    """Return the validated artifact path for a hex ID, or None if invalid."""
    if not _ARTIFACT_ID_PATTERN.fullmatch(artifact_id):
        return None
    extension, _ = MEDIA_TYPES[kind]
    return store.media_dir / kind / f"{artifact_id}.{extension}"


def allocate_artifact(
    store: MediaStore,
    kind: MediaKind,
) -> tuple[str, pathlib.Path]:
    """Allocate a new hex artifact ID and its target filesystem path."""
    artifact_id = uuid.uuid4().hex
    extension, _ = MEDIA_TYPES[kind]
    return artifact_id, store.media_dir / kind / f"{artifact_id}.{extension}"


def find_artifact(
    store: MediaStore,
    artifact_id: str,
    kinds: Sequence[MediaKind] = ("images", "videos"),
) -> tuple[MediaKind, pathlib.Path] | None:
    """Locate an existing persisted artifact across the given media kinds."""
    for kind in kinds:
        path = resolve_artifact_path(store, kind, artifact_id)
        if path is not None and path.is_file():
            return kind, path
    return None


def _parse_media_path(
    path: str,
    kinds: Sequence[MediaKind],
) -> tuple[MediaKind, str] | None:
    for kind in kinds:
        extension, _ = MEDIA_TYPES[kind]
        prefix = f"/media/{kind}/"
        suffix = f".{extension}"
        if path.startswith(prefix) and path.endswith(suffix):
            return kind, path.removeprefix(prefix).removesuffix(suffix)
    return None


def _local_media_path(
    store: MediaStore,
    source: str,
    kinds: Sequence[MediaKind],
) -> tuple[MediaKind, pathlib.Path] | None:
    if source.startswith(("http://", "https://")):
        parsed = urllib.parse.urlsplit(source)
        if (parsed.hostname or "").lower() not in store.allowed_hosts:
            return None
        matched = _parse_media_path(parsed.path, kinds)
        if matched is None:
            return None
        kind, artifact_id = matched
        search_kinds: Sequence[MediaKind] = (kind,)
    elif source.startswith("/media/"):
        matched = _parse_media_path(source, kinds)
        if matched is None:
            raise ValueError(f"Media {source} not found.")
        kind, artifact_id = matched
        search_kinds = (kind,)
    else:
        artifact_id = source
        search_kinds = kinds

    source_job = store.jobs.get(artifact_id)
    if source_job is not None and source_job.status != JobState.COMPLETED:
        raise ValueError(f"Job {artifact_id} is not completed.")
    found = find_artifact(store, artifact_id, search_kinds)
    if found is None:
        raise ValueError(f"Media {artifact_id} not found.")
    return found


async def _checked_local_media(
    store: MediaStore,
    request: MediaRequest,
) -> tuple[MediaKind, pathlib.Path] | None:
    expected_kind = request.expected_kind
    kinds: tuple[MediaKind, ...] = (
        (expected_kind,) if expected_kind is not None else tuple(MEDIA_TYPES)
    )
    local = _local_media_path(store, request.source, kinds)
    if local is not None:
        _, local_path = local
        size = await asyncio.to_thread(lambda: local_path.stat().st_size)
        if size > request.max_bytes:
            raise ValueError("Media file exceeds size limit.")
    return local


async def _fetch_external_media(
    http_client: httpx.AsyncClient,
    request: MediaRequest,
) -> tuple[bytes, str, str]:
    data, final_url, content_type, _ = await net.fetch_limited(
        http_client,
        request.source,
        max_bytes=request.max_bytes,
    )
    url_path = urllib.parse.urlsplit(final_url).path
    default_name = (
        f"media.{MEDIA_TYPES[request.expected_kind][0]}"
        if request.expected_kind is not None
        else "media.bin"
    )
    filename = pathlib.PurePosixPath(url_path).name or default_name
    return data, filename, content_type


async def fetch_media(
    store: MediaStore,
    http_client: httpx.AsyncClient,
    request: MediaRequest,
) -> tuple[bytes, str, str]:
    """Read local server media directly, or fetch external public URLs."""
    local = await _checked_local_media(store, request)
    if local is not None:
        kind, local_path = local
        _, default_mime = MEDIA_TYPES[kind]
        data = await asyncio.to_thread(local_path.read_bytes)
        return data, local_path.name, default_mime
    return await _fetch_external_media(http_client, request)


async def fetch_media_file(
    store: MediaStore,
    http_client: httpx.AsyncClient,
    request: MediaRequest,
    directory: pathlib.Path,
) -> pathlib.Path:
    """Return a file holding the media, for tools that read files.

    Local server media is returned in place; external URLs are downloaded
    into ``directory``.
    """
    local = await _checked_local_media(store, request)
    if local is not None:
        _, local_path = local
        return local_path
    data, filename, _ = await _fetch_external_media(http_client, request)
    path = (
        directory
        / f"{uuid.uuid4().hex}{pathlib.PurePosixPath(filename).suffix}"
    )
    await asyncio.to_thread(path.write_bytes, data)
    return path


async def run_process(*args: str) -> bytes:
    """Run an external media subprocess with a bounded timeout."""
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(_PROCESS_TIMEOUT):
            stdout, stderr = await proc.communicate()
    except TimeoutError, asyncio.CancelledError:
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        detail = stderr.decode(errors="replace").strip()
        raise RuntimeError(f"{args[0]} failed: {detail or proc.returncode}")
    return stdout


def _build_not_found() -> responses.Response:
    return responses.Response(
        content="Media not found.",
        status_code=404,
        media_type="text/plain",
    )


def build_media_handler(
    store: MediaStore,
) -> Callable[[requests.Request], responses.Response]:
    """Build the HTTP handler that serves generated media files."""

    def serve_media(request: requests.Request) -> responses.Response:
        """Serve a generated media file by kind and hex ID."""
        kind = str(request.path_params.get("kind", ""))
        filename = str(request.path_params.get("filename", ""))
        media_kind = next((k for k in MEDIA_TYPES if k == kind), None)
        if media_kind is None:
            return _build_not_found()
        extension, mime_type = MEDIA_TYPES[media_kind]
        suffix = f".{extension}"
        if not filename.endswith(suffix):
            return _build_not_found()
        artifact_id = filename.removesuffix(suffix)
        path = resolve_artifact_path(store, media_kind, artifact_id)
        if path is not None and path.is_file():
            return responses.FileResponse(path, media_type=mime_type)
        return _build_not_found()

    return serve_media


def _build_persisted_status(
    store: MediaStore,
    ctx: mcpserver.Context[object] | None,
    job_id: str,
) -> mcp_types.CallToolResult:
    found = find_artifact(store, job_id, ("images", "audio", "videos"))
    if found is None:
        return wrap_resource_link(
            JobStatus(
                job_id=job_id,
                status=JobState.FAILED,
                error=f"Job {job_id} not found.",
            ),
            None,
            "application/octet-stream",
        )
    kind, _ = found
    uri = build_media_url(store, ctx, kind, job_id)
    _, mime_type = MEDIA_TYPES[kind]
    status = JobStatus(job_id=job_id, status=JobState.COMPLETED, url=uri)
    return wrap_resource_link(status, uri, mime_type)


def _build_job_status(
    store: MediaStore,
    ctx: mcpserver.Context[object] | None,
    job: MediaJob,
) -> mcp_types.CallToolResult:
    _, mime_type = (
        MEDIA_TYPES[job.kind] if job.kind is not None else (None, "text/plain")
    )
    uri = (
        build_media_url(store, ctx, job.kind, job.job_id)
        if job.kind is not None and job.status == JobState.COMPLETED
        else None
    )
    status = JobStatus(
        job_id=job.job_id,
        status=job.status,
        url=uri,
        text=job.text,
        error=job.error,
    )
    return wrap_resource_link(status, uri, mime_type)


@dataclasses.dataclass(frozen=True, kw_only=True)
class JobSpec:
    """Specification for submitting an async media job."""

    job_id: str
    kind: MediaKind | None
    work: Coroutine[object, object, str | None]
    handled_errors: tuple[type[Exception], ...]
    wait_seconds: float = 0.0


async def submit_job(
    store: MediaStore,
    ctx: mcpserver.Context[object] | None,
    spec: JobSpec,
) -> mcp_types.CallToolResult:
    """Submit an async job and optionally wait up to ``spec.wait_seconds``."""
    status = store.jobs.submit(
        spec.job_id,
        spec.kind,
        spec.work,
        handled_errors=spec.handled_errors,
    )
    job = store.jobs.get(spec.job_id)
    if job is None:
        return wrap_resource_link(status, None, "text/plain")
    if spec.wait_seconds > 0:
        await job.settle(spec.wait_seconds)
    return _build_job_status(store, ctx, job)


def _encode_inline_image(image_path: pathlib.Path) -> mcpserver.Image:
    raw_bytes = image_path.read_bytes()
    if len(raw_bytes) <= _MAX_INLINE_IMAGE_BYTES:
        return mcpserver.Image(data=raw_bytes, format="png")

    encoded = b""
    with PilImage.open(io.BytesIO(raw_bytes)) as img:
        rgb = img.convert("RGB")
        for scale, quality in itertools.product(
            _PREVIEW_SCALES,
            _PREVIEW_QUALITIES,
        ):
            candidate = rgb
            if scale < 1.0:
                size = (
                    max(1, int(rgb.width * scale)),
                    max(1, int(rgb.height * scale)),
                )
                candidate = rgb.resize(size, PilImage.Resampling.LANCZOS)
            buf = io.BytesIO()
            candidate.save(buf, format="JPEG", quality=quality, optimize=True)
            encoded = buf.getvalue()
            if len(encoded) <= _MAX_INLINE_IMAGE_BYTES:
                break
    return mcpserver.Image(data=encoded, format="jpeg")


def build_tools(store: MediaStore) -> tuple[tool.Tool, ...]:
    """Build the shared ``get_job_result`` and ``get_media`` tools."""

    async def get_job_result(
        job_id: JobId,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, JobStatus]:
        """Return an async job's status, media URL, or text result."""
        job = store.jobs.get(job_id)
        if job is None:
            return _build_persisted_status(store, ctx, job_id)
        await job.settle(POLL_WAIT_SECONDS)
        return _build_job_status(store, ctx, job)

    async def get_media(
        media_id: JobId,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, JobStatus]:
        """Fetch a completed media artifact by ID."""
        if job := store.jobs.get(media_id):
            await job.settle(POLL_WAIT_SECONDS)
            if job.status != JobState.COMPLETED:
                return _build_job_status(store, ctx, job)
        found = find_artifact(store, media_id, ("images", "audio", "videos"))
        if found is None:
            return wrap_resource_link(
                JobStatus(
                    job_id=media_id,
                    status=JobState.FAILED,
                    error=f"Media {media_id} not found.",
                ),
                None,
                "application/octet-stream",
            )
        kind, path = found
        uri = build_media_url(store, ctx, kind, media_id)
        _, mime_type = MEDIA_TYPES[kind]
        status = JobStatus(job_id=media_id, status=JobState.COMPLETED, url=uri)
        if kind == "images":
            image = await asyncio.to_thread(_encode_inline_image, path)
            return mcp_types.CallToolResult(
                content=[
                    image.to_image_content(),
                    mcp_types.TextContent(
                        type="text",
                        text=f"Media {media_id} ({uri}).",
                    ),
                ],
                structured_content=status.model_dump(mode="json"),
            )
        return wrap_resource_link(status, uri, mime_type)

    return (get_job_result, get_media)
