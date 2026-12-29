# SPDX-License-Identifier: Beerware
"""Unit tests for the YouTube upload MCP tool."""

import asyncio
import json
import pathlib
from typing import Any

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver

from mcp_server import app
from mcp_server import media
from mcp_server import settings
from mcp_server import youtube

_TEST_CREDENTIAL = "test-credential"


async def _call_structured(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    result = await server.call_tool(name, arguments)
    assert isinstance(result, mcp_types.CallToolResult)
    assert result.structured_content is not None
    return result.structured_content


def test_youtube_upload_caches_access_token_in_memory(
    tmp_path: pathlib.Path,
) -> None:
    videos_dir = tmp_path / "videos"
    videos_dir.mkdir()
    video_id = "0123456789abcdef0123456789abcdef"
    (videos_dir / f"{video_id}.mp4").write_bytes(b"fake-mp4-bytes")

    calls: list[tuple[str, str]] = []
    init_payloads: list[dict[str, Any]] = []
    uploaded_bodies: list[bytes] = []
    token_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls
        url = str(request.url)
        calls.append((request.method, url))
        if url == "https://oauth2.googleapis.com/token":
            token_calls += 1
            return httpx.Response(
                200,
                json={"access_token": "ya29.test-token", "expires_in": 3600},
            )
        if url.startswith(
            "https://www.googleapis.com/upload/youtube/v3/videos",
        ):
            assert request.headers["authorization"] == "Bearer ya29.test-token"
            init_payloads.append(json.loads(request.content))
            return httpx.Response(
                200,
                headers={"Location": "https://upload.example/session/123"},
            )
        if url == "https://upload.example/session/123":
            assert request.headers["authorization"] == "Bearer ya29.test-token"
            uploaded_bodies.append(request.content)
            return httpx.Response(200, json={"id": "yt-abc123"})
        raise AssertionError(f"Unexpected request: {request.method} {url}")

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    server = mcpserver.MCPServer("test-youtube")
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    creds = youtube.YouTubeCredentials(
        client_id="cid",
        client_secret=_TEST_CREDENTIAL,
        refresh_token=_TEST_CREDENTIAL,
    )
    for fn in (
        *youtube.build_tools(store, http_client, creds),
        *media.build_tools(store),
    ):
        server.add_tool(fn)

    async def run() -> None:
        async with store.jobs.running():
            for title in ("First Video", "Second Video"):
                res = await _call_structured(
                    server,
                    "start_youtube_upload",
                    {
                        "video": video_id,
                        "title": title,
                        "options": {"contains_synthetic_media": True},
                        "wait_seconds": 5,
                    },
                )
                assert res["status"] == "completed"
                payload = json.loads(res["text"])
                assert payload == {
                    "video_id": "yt-abc123",
                    "url": "https://www.youtube.com/watch?v=yt-abc123",
                    "privacy_status": "private",
                }
        await http_client.aclose()

    asyncio.run(run())

    assert token_calls == 1
    assert len(init_payloads) == 2
    assert init_payloads[0]["snippet"]["title"] == "First Video"
    assert init_payloads[0]["status"]["privacyStatus"] == "private"
    assert init_payloads[0]["status"]["containsSyntheticMedia"] is True
    assert uploaded_bodies == [b"fake-mp4-bytes", b"fake-mp4-bytes"]


def test_youtube_tool_registered_only_when_credentials_set(
    tmp_path: pathlib.Path,
) -> None:
    disabled_config = settings.Settings(
        media_dir=tmp_path,
        web_cache_dir=tmp_path / "cache",
    )
    enabled_config = settings.Settings(
        media_dir=tmp_path,
        web_cache_dir=tmp_path / "cache",
        youtube_client_id="cid",
        youtube_client_secret=_TEST_CREDENTIAL,
        youtube_refresh_token=_TEST_CREDENTIAL,
    )

    def endpoint_paths(config: settings.Settings) -> set[str]:
        application = app.create_app(config)
        return {getattr(route, "path", "") for route in application.routes}

    assert "/mcp/youtube" not in endpoint_paths(disabled_config)
    assert "/mcp/youtube" in endpoint_paths(enabled_config)

    async def all_tool_names(config: settings.Settings) -> set[str]:
        mcp = app.create_mcp(config)
        listed = await mcp.list_tools()
        return {item.name for item in listed}

    assert "start_youtube_upload" not in asyncio.run(
        all_tool_names(disabled_config),
    )
    assert "start_youtube_upload" not in asyncio.run(
        all_tool_names(enabled_config),
    )
