# SPDX-License-Identifier: Beerware
"""YouTube video upload tool backed by OAuth 2.0 refresh tokens."""

import asyncio
import dataclasses
import json
import mimetypes
import pathlib
import tempfile
import time
from typing import Annotated, Final, Literal

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import pydantic

from mcp_server import media
from mcp_server import tool

type PrivacyStatus = Literal["private", "unlisted", "public"]

_OAUTH_URL: Final[str] = "https://oauth2.googleapis.com/token"
_UPLOAD_URL: Final[str] = (
    "https://www.googleapis.com/upload/youtube/v3/videos"
    "?uploadType=resumable&part=snippet,status"
)
_TOKEN_REFRESH_MARGIN_SECONDS: Final[float] = 60.0
_MAX_VIDEO_BYTES: Final[int] = 512 * 1024 * 1024
_DEFAULT_CATEGORY_ID: Final[str] = "22"
_YOUTUBE_JOB_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,
    httpx.HTTPError,
    ValueError,
)

_VIDEO_FIELD = pydantic.Field(
    description="Source video: an HTTP/HTTPS URL or a completed video job ID.",
)
_TITLE_FIELD = pydantic.Field(
    min_length=1,
    max_length=100,
    description="Video title on YouTube (1-100 characters).",
)


class YouTubeUploadOptions(pydantic.BaseModel):
    """Metadata and visibility options for uploading a video to YouTube."""

    contains_synthetic_media: bool = pydantic.Field(
        description=(
            "Required disclosure of whether the video contains realistic "
            "altered or synthetic (AI-generated) media."
        ),
    )
    description: str = pydantic.Field(
        default="",
        max_length=5000,
        description="Video description shown on YouTube.",
    )
    tags: list[str] | None = pydantic.Field(
        default=None,
        description="Optional list of tags for the video.",
    )
    category_id: str = pydantic.Field(
        default=_DEFAULT_CATEGORY_ID,
        min_length=1,
        description="YouTube video category ID (default: 22, People & Blogs).",
    )
    privacy_status: PrivacyStatus = pydantic.Field(
        default="private",
        description=(
            "Video visibility on YouTube (default: private for safe review)."
        ),
    )
    made_for_kids: bool = pydantic.Field(
        default=False,
        description="Whether the video is declared as made for kids.",
    )


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class YouTubeCredentials:
    """OAuth 2.0 credentials used to mint short-lived access tokens."""

    client_id: str
    client_secret: str = dataclasses.field(repr=False)
    refresh_token: str = dataclasses.field(repr=False)


@dataclasses.dataclass(slots=True, kw_only=True)
class _TokenCache:
    """In-memory cache for the short-lived OAuth access token."""

    access_token: str = dataclasses.field(default="", repr=False)
    expires_at: float = 0.0
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _UploadRequest:
    video: str
    title: str
    options: YouTubeUploadOptions


async def _get_access_token(
    http_client: httpx.AsyncClient,
    credentials: YouTubeCredentials,
    cache: _TokenCache,
) -> str:
    async with cache.lock:
        if cache.access_token and time.monotonic() < cache.expires_at:
            return cache.access_token
        response = await http_client.post(
            _OAUTH_URL,
            data={
                "client_id": credentials.client_id,
                "client_secret": credentials.client_secret,
                "refresh_token": credentials.refresh_token,
                "grant_type": "refresh_token",
            },
        )
        response.raise_for_status()
        payload = response.json()
        access_token = (
            payload.get("access_token") if isinstance(payload, dict) else None
        )
        if not isinstance(access_token, str) or not access_token:
            raise ValueError("OAuth token response missing access_token.")
        expires_in_raw = payload.get("expires_in", 3600)
        expires_in = (
            float(expires_in_raw)
            if not isinstance(expires_in_raw, bool)
            and isinstance(expires_in_raw, int | float)
            else 3600.0
        )
        cache.access_token = access_token
        cache.expires_at = time.monotonic() + max(
            0.0,
            expires_in - _TOKEN_REFRESH_MARGIN_SECONDS,
        )
        return access_token


def _build_metadata(
    title: str,
    options: YouTubeUploadOptions,
) -> dict[str, object]:
    snippet: dict[str, object] = {
        "title": title,
        "description": options.description,
        "categoryId": options.category_id,
    }
    if options.tags:
        snippet["tags"] = options.tags
    return {
        "snippet": snippet,
        "status": {
            "privacyStatus": options.privacy_status,
            "selfDeclaredMadeForKids": options.made_for_kids,
            "containsSyntheticMedia": options.contains_synthetic_media,
        },
    }


def _guess_video_mime(path: pathlib.Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    if guessed and guessed.startswith("video/"):
        return guessed
    return "video/mp4"


async def _upload_video(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    credentials: YouTubeCredentials,
    cache: _TokenCache,
    request: _UploadRequest,
) -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        video_path = await media.fetch_media_file(
            store,
            http_client,
            media.FetchMediaArgs(
                source=request.video,
                expected_kind="videos",
                max_bytes=_MAX_VIDEO_BYTES,
            ),
            pathlib.Path(tmpdir),
        )
        video_bytes = await asyncio.to_thread(video_path.read_bytes)
        content_type = _guess_video_mime(video_path)

    access_token = await _get_access_token(http_client, credentials, cache)
    init_response = await http_client.post(
        _UPLOAD_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Upload-Content-Length": str(len(video_bytes)),
            "X-Upload-Content-Type": content_type,
        },
        json=_build_metadata(request.title, request.options),
    )
    init_response.raise_for_status()
    session_url = init_response.headers.get("location")
    if not session_url:
        raise ValueError("YouTube upload init response missing Location.")

    upload_response = await http_client.put(
        session_url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": content_type,
        },
        content=video_bytes,
    )
    upload_response.raise_for_status()
    payload = upload_response.json()
    video_id = payload.get("id") if isinstance(payload, dict) else None
    if not isinstance(video_id, str) or not video_id:
        raise ValueError("YouTube upload response missing video id.")
    result = {
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "privacy_status": request.options.privacy_status,
    }
    return json.dumps(result, ensure_ascii=False)


def build_tools(
    store: media.MediaStore,
    http_client: httpx.AsyncClient,
    credentials: YouTubeCredentials,
) -> tuple[tool.Tool, ...]:
    """Build the YouTube upload tool using in-memory access token caching."""
    cache = _TokenCache()

    async def start_youtube_upload(
        video: Annotated[str, _VIDEO_FIELD],
        title: Annotated[str, _TITLE_FIELD],
        options: YouTubeUploadOptions,
        *,
        wait_seconds: media.WaitSeconds = 0.0,
        ctx: mcpserver.Context[object] | None = None,
    ) -> Annotated[mcp_types.CallToolResult, media.JobStatus]:
        """Upload a video to YouTube (private by default)."""
        job_id = media.allocate_artifact(store, "videos")[0]
        work = _upload_video(
            store,
            http_client,
            credentials,
            cache,
            _UploadRequest(
                video=video,
                title=title,
                options=options,
            ),
        )
        return await media.submit_job(
            store,
            ctx,
            media.JobSpec(
                job_id=job_id,
                kind=None,
                work=work,
                handled_errors=_YOUTUBE_JOB_ERRORS,
                wait_seconds=wait_seconds,
            ),
        )

    return (start_youtube_upload,)
