# SPDX-License-Identifier: MIT
"""Shared asynchronous media job management and retrieval tools."""

import asyncio
from collections.abc import Coroutine
import contextlib
from typing import Annotated, Any, Final

from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic

from mcp_server import models
from mcp_server.media import net

MAX_JOBS: Final[int] = 8

JobId = Annotated[
    str,
    pydantic.Field(
        description="Identifier of an async media job (for status checking).",
    ),
]
WaitSeconds = Annotated[
    float,
    pydantic.Field(
        ge=0.0,
        le=30.0,
        description="Maximum seconds to wait for job completion.",
    ),
]


def create_job(
    jobs: dict[str, models.MediaJob],
    job_id: str,
    *,
    kind: models.AsyncMediaKind,
) -> models.MediaJob:
    """Register a new async media job, evicting a finished one if full."""
    if len(jobs) >= MAX_JOBS:
        finished = {models.JobState.COMPLETED, models.JobState.FAILED}
        evictable = (
            existing_id
            for existing_id, existing_job in jobs.items()
            if existing_job.status in finished
        )
        evictable_id = next(evictable, None)
        if evictable_id is None:
            raise RuntimeError("Server is busy.")
        jobs.pop(evictable_id)
    job = models.MediaJob(job_id=job_id, kind=kind)
    jobs[job_id] = job
    return job


def spawn_job(
    state: models.MediaState,
    coro: Coroutine[Any, Any, None],
) -> None:
    """Schedule a background job task and track it on app state."""
    task = asyncio.create_task(coro)
    state.running_tasks.add(task)
    task.add_done_callback(state.running_tasks.discard)


async def run_job(
    job: models.MediaJob,
    work: Coroutine[Any, Any, None],
    *,
    handled_errors: tuple[type[Exception], ...],
) -> None:
    """Execute ``work`` and transition ``job`` through its lifecycle."""
    job.status = models.JobState.PROCESSING
    try:
        await work
        job.status = models.JobState.COMPLETED
    except handled_errors as error:
        job.status = models.JobState.FAILED
        job.error = str(error)
    finally:
        if job.status != models.JobState.COMPLETED:
            job.status = models.JobState.FAILED
            if not job.error:
                job.error = "Job failed unexpectedly."
        job.event.set()


async def settle_job(job: models.MediaJob, wait_seconds: float) -> None:
    """Wait up to ``wait_seconds`` for an in-flight job to finish."""
    if wait_seconds > 0 and job.status in {
        models.JobState.PENDING,
        models.JobState.PROCESSING,
    }:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(job.event.wait(), timeout=wait_seconds)


def _find_persisted_kind(
    state: models.MediaState,
    job_id: str,
) -> tuple[models.AsyncMediaKind, str, str] | None:
    for kind in ("images", "videos"):
        spec = net.media_spec(state, kind)
        if spec is None:
            continue
        directory, extension, mime_type = spec
        path = net.artifact_path(directory, job_id, extension)
        if path is not None and path.is_file():
            return kind, extension, mime_type
    return None


def register(server: models.AppServer) -> None:
    """Register the shared ``get_media_url`` tool on ``server``."""

    @server.tool()
    async def get_media_url(
        job_id: JobId,
        wait_seconds: WaitSeconds = 0.0,
        ctx: mcpserver.Context[models.AppState] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, models.JobStatus]:
        """Return an async media job's status and full-resolution URL."""
        state = server.state.media
        base_url = net.resolve_base_url(
            net.request_headers(ctx),
            state.allowed_hosts,
            state.public_url,
        )
        job = state.jobs.get(job_id)
        if job is None:
            persisted = _find_persisted_kind(state, job_id)
            if persisted is not None:
                kind, extension, mime_type = persisted
                media_url = f"{base_url}/media/{kind}/{job_id}.{extension}"
                return models.with_resource_link(
                    models.JobStatus(
                        job_id=job_id,
                        status=models.JobState.COMPLETED,
                        media_url=media_url,
                    ),
                    media_url,
                    mime_type,
                )
            return models.with_resource_link(
                models.JobStatus(
                    job_id=job_id,
                    status=models.JobState.FAILED,
                    error=f"Job {job_id} not found.",
                ),
                None,
                "application/octet-stream",
            )

        await settle_job(job, wait_seconds)
        spec = net.media_spec(state, job.kind)
        if spec is None:
            raise ValueError(f"Unsupported media kind: {job.kind}")
        _, extension, mime_type = spec
        media_url = (
            f"{base_url}/media/{job.kind}/{job_id}.{extension}"
            if job.status == models.JobState.COMPLETED
            else None
        )
        return models.with_resource_link(
            models.JobStatus(
                job_id=job_id,
                status=job.status,
                media_url=media_url,
                error=job.error,
            ),
            media_url,
            mime_type,
        )
