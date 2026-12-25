# SPDX-License-Identifier: Beerware
"""Shared HTTP fetching, SSRF validation, and request URL helpers."""

import asyncio
from collections.abc import Mapping
import contextlib
import ipaddress
import socket
from typing import Final
import urllib.parse

import httpx

_MAX_REDIRECTS: Final[int] = 5


def get_request_headers(ctx: object) -> Mapping[str, str] | None:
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


def _check_public_host(hostname: str) -> str:
    """Verify every resolved IP is globally routable and return the first."""
    try:
        addr_info = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise ValueError(f"Could not resolve host: {hostname}") from error
    if not addr_info:
        raise ValueError(f"Could not resolve host: {hostname}")
    first_ip: str | None = None
    for _, _, _, _, sockaddr in addr_info:
        match sockaddr:
            case (str() as raw_ip, *_):
                ip = ipaddress.ip_address(raw_ip.split("%", 1)[0])
            case _:
                raise ValueError(f"Refusing non-IP address for {hostname}")
        if not ip.is_global:
            raise ValueError(f"Refusing non-public IP address: {ip}")
        if first_ip is None:
            first_ip = str(ip)
    if first_ip is None:
        raise ValueError(f"Could not resolve host: {hostname}")
    return first_ip


def _build_host_header(parsed: urllib.parse.SplitResult) -> str:
    hostname = parsed.hostname or ""
    host = f"[{hostname}]" if ":" in hostname else hostname
    if parsed.port is not None:
        return f"{host}:{parsed.port}"
    return host


async def validate_public_url(url: str) -> str:
    """Validate an HTTP(S) URL is public and return a pinned IP address."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"Invalid HTTP(S) URL: {url}")
    return await asyncio.to_thread(_check_public_host, parsed.hostname)


async def _read_limited(
    response: httpx.Response,
    max_bytes: int,
) -> tuple[bytes, str, str]:
    chunks: list[bytes] = []
    total_bytes = 0
    async for chunk in response.aiter_bytes():
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise ValueError("Response body exceeds size limit.")
        chunks.append(chunk)
    raw_type = response.headers.get("content-type", "")
    content_type = raw_type.split(";", 1)[0].strip().lower()
    encoding = response.encoding or "utf-8"
    return b"".join(chunks), content_type, encoding


async def fetch_limited(
    http_client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int,
) -> tuple[bytes, str, str, str]:
    """Fetch a public URL with IP pinning, redirect checks, and a byte cap."""
    current_url = url
    for _ in range(_MAX_REDIRECTS):
        pinned_ip = await validate_public_url(current_url)
        parsed = urllib.parse.urlsplit(current_url)
        pinned_url = httpx.URL(current_url).copy_with(host=pinned_ip)
        async with http_client.stream(
            "GET",
            pinned_url,
            headers={"Host": _build_host_header(parsed)},
            extensions={"sni_hostname": parsed.hostname},
            follow_redirects=False,
        ) as response:
            if response.is_redirect and "location" in response.headers:
                location = response.headers["location"]
                current_url = urllib.parse.urljoin(current_url, location)
                continue
            response.raise_for_status()
            body, content_type, encoding = await _read_limited(
                response,
                max_bytes,
            )
            return body, current_url, content_type, encoding
    raise ValueError(f"Too many redirects fetching: {url}")
