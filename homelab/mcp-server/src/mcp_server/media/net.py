# SPDX-License-Identifier: MIT
"""Shared HTTP fetching, SSRF validation, and URL/path helpers."""

import asyncio
from collections.abc import Mapping
import contextlib
import ipaddress
import pathlib
import re
import socket
from typing import Final
import urllib.parse

import httpx
from starlette import requests
from starlette import responses

from mcp_server import models

_ARTIFACT_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{32}$")


def artifact_path(
    base_dir: pathlib.Path,
    artifact_id: str,
    extension: str,
) -> pathlib.Path | None:
    """Return the validated artifact path for a hex ID, or None if invalid."""
    if not _ARTIFACT_ID_PATTERN.fullmatch(artifact_id):
        return None
    return base_dir / f"{artifact_id}.{extension}"


def request_headers(ctx: object) -> Mapping[str, str] | None:
    """Safely extract HTTP headers from an MCP context, if present."""
    if ctx is None:
        return None
    with contextlib.suppress(LookupError, ValueError):
        return getattr(ctx, "headers", None)
    return None


def resolve_base_url(
    headers: Mapping[str, str] | None,
    allowed_hosts: frozenset[str],
    public_url: str = "",
) -> str:
    """Resolve the effective base URL from config or request headers."""
    if public_url:
        return public_url
    if not headers:
        return ""
    raw_host = headers.get("x-forwarded-host") or headers.get("host")
    if not raw_host:
        return ""
    hostname = raw_host.split(":", 1)[0].lower()
    if hostname not in allowed_hosts:
        return ""
    scheme = headers.get("x-forwarded-proto") or "http"
    return f"{scheme}://{raw_host}"


def _check_public_host(hostname: str) -> None:
    """Verify that every resolved IP for hostname is globally routable."""
    try:
        addr_info = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise ValueError(f"Could not resolve host: {hostname}") from error
    if not addr_info:
        raise ValueError(f"Could not resolve host: {hostname}")
    for entry in addr_info:
        raw_ip = entry[4][0]
        ip = ipaddress.ip_address(raw_ip.split("%", 1)[0])
        if not ip.is_global:
            raise ValueError(f"Refusing non-public IP address: {ip}")


async def validate_public_url(url: str) -> None:
    """Validate that a URL uses HTTP or HTTPS and points to a public host."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"Invalid HTTP(S) URL: {url}")
    await asyncio.to_thread(_check_public_host, parsed.hostname)


async def fetch_limited(
    http_client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int,
) -> tuple[bytes, str, str, str]:
    """Fetch a public URL with redirect validation and a byte cap.

    Returns (body_bytes, final_url, content_type, encoding).
    """
    current_url = url
    for _ in range(5):
        await validate_public_url(current_url)
        async with http_client.stream(
            "GET",
            current_url,
            follow_redirects=False,
        ) as response:
            if response.is_redirect and "location" in response.headers:
                current_url = urllib.parse.urljoin(
                    current_url,
                    response.headers["location"],
                )
                continue
            response.raise_for_status()
            chunks: list[bytes] = []
            total_bytes = 0
            async for chunk in response.aiter_bytes():
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise ValueError("Response body exceeds size limit.")
                chunks.append(chunk)
            content_type = (
                response.headers
                .get("content-type", "")
                .split(";", 1)[0]
                .strip()
                .lower()
            )
            encoding = response.encoding or "utf-8"
            return b"".join(chunks), current_url, content_type, encoding
    raise ValueError(f"Too many redirects fetching: {url}")


def media_spec(
    state: models.MediaState,
    kind: str,
) -> tuple[pathlib.Path, str, str] | None:
    """Return ``(directory, extension, mime_type)`` for a media kind."""
    specs: dict[str, tuple[pathlib.Path, str, str]] = {
        "images": (state.image_dir, "png", "image/png"),
        "audio": (state.audio_dir, "wav", "audio/wav"),
        "videos": (state.video_dir, "mp4", "video/mp4"),
    }
    return specs.get(kind)


def _local_media_path(
    state: models.MediaState,
    source: str,
    expected_kind: models.MediaKind,
) -> pathlib.Path | None:
    spec = media_spec(state, expected_kind)
    if spec is None:
        return None
    directory, extension, _ = spec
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
            hostname in state.allowed_hosts
            and parsed.path.startswith(prefix)
            and parsed.path.endswith(suffix)
        ):
            artifact_id = parsed.path.removeprefix(prefix).removesuffix(suffix)

    if artifact_id is None:
        return None
    source_job = state.jobs.get(artifact_id)
    if (
        source_job is not None
        and source_job.status != models.JobState.COMPLETED
    ):
        raise ValueError(f"Job {artifact_id} is not completed.")
    path = artifact_path(directory, artifact_id, extension)
    if path is None or not path.is_file():
        raise ValueError(f"Media {artifact_id} not found.")
    return path


async def fetch_media(
    state: models.MediaState,
    source: str,
    *,
    expected_kind: models.MediaKind,
    max_bytes: int,
) -> tuple[bytes, str, str]:
    """Read local server media directly, or fetch external public URLs."""
    spec = media_spec(state, expected_kind)
    if spec is None:
        raise ValueError(f"Unsupported media kind: {expected_kind}")
    _, extension, default_mime = spec
    local_path = _local_media_path(state, source, expected_kind)
    if local_path is not None:
        size = await asyncio.to_thread(lambda: local_path.stat().st_size)
        if size > max_bytes:
            raise ValueError("Media file exceeds size limit.")
        data = await asyncio.to_thread(local_path.read_bytes)
        return data, local_path.name, default_mime

    data, final_url, content_type, _ = await fetch_limited(
        state.http_client,
        source,
        max_bytes=max_bytes,
    )
    filename = (
        pathlib.PurePosixPath(urllib.parse.urlsplit(final_url).path).name
        or f"media.{extension}"
    )
    return data, filename, content_type


def register_media_route(server: models.AppServer) -> None:
    """Register the shared HTTP route that serves generated media files."""

    @server.custom_route("/media/{kind}/{filename}", methods=["GET"])
    async def serve_media(request: requests.Request) -> responses.Response:
        """Serve a generated media file by kind and hex ID."""
        await asyncio.sleep(0)
        kind = str(request.path_params.get("kind", ""))
        filename = str(request.path_params.get("filename", ""))
        spec = media_spec(server.state.media, kind)
        if spec is None:
            return responses.Response(
                content="Media not found.",
                status_code=404,
                media_type="text/plain",
            )
        directory, extension, mime_type = spec
        suffix = f".{extension}"
        if not filename.endswith(suffix):
            return responses.Response(
                content="Media not found.",
                status_code=404,
                media_type="text/plain",
            )
        artifact_id = filename.removesuffix(suffix)
        path = artifact_path(directory, artifact_id, extension)
        if path is not None and path.is_file():
            return responses.FileResponse(path, media_type=mime_type)
        return responses.Response(
            content="Media not found.",
            status_code=404,
            media_type="text/plain",
        )
