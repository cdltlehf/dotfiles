# SPDX-License-Identifier: MIT
"""Provides the unified JSON-response MCP server entry point."""

import argparse
import asyncio
from collections.abc import AsyncGenerator, Sequence
import contextlib
import logging
import os
import pathlib
import sys
from typing import Final
import urllib.parse

import httpx
from mcp.server import mcpserver
import openai

from mcp_server import audio
from mcp_server import clock
from mcp_server import image
from mcp_server import media
from mcp_server import memory
from mcp_server import speech
from mcp_server import tool
from mcp_server import video
from mcp_server import web

_CLIENT_TIMEOUT: Final[float] = 1800.0


def _collect_allowed_hosts(public_url: str) -> frozenset[str]:
    hosts = {"localhost", "127.0.0.1"}
    if public_url:
        parsed_host = urllib.parse.urlsplit(public_url).hostname
        if parsed_host:
            hosts.add(parsed_host.lower())
    for host in os.environ.get("MCP_ALLOWED_HOSTS", "").split(","):
        if stripped := host.strip().lower():
            hosts.add(stripped)
    return frozenset(hosts)


def _xdg_dir(env_name: str, *fallback_parts: str) -> pathlib.Path:
    base = os.environ.get(env_name, "").strip()
    root = (
        pathlib.Path(base)
        if base
        else pathlib.Path.home().joinpath(*fallback_parts)
    )
    return root / "mcp-server"


def _build_media_store() -> media.MediaStore:
    public_url = os.environ.get("MCP_PUBLIC_URL", "").rstrip("/")
    media_dir = os.environ.get("MCP_MEDIA_DIR") or _xdg_dir(
        "XDG_DATA_HOME",
        ".local",
        "share",
    )
    return media.MediaStore(
        allowed_hosts=_collect_allowed_hosts(public_url),
        public_url=public_url,
        media_dir=pathlib.Path(media_dir),
    )


def _create_image_client(
    gateway_client: openai.AsyncClient | None,
    gateway_api_key: str,
) -> openai.AsyncClient | None:
    image_base_url = os.environ.get("MCP_IMAGE_BASE_URL", "")
    if not image_base_url:
        return gateway_client
    return openai.AsyncClient(
        base_url=image_base_url,
        api_key=os.environ.get("MCP_IMAGE_API_KEY") or gateway_api_key,
        timeout=_CLIENT_TIMEOUT,
    )


def _needs_gateway() -> bool:
    return any(
        os.environ.get(flag, "1") == "1"
        for flag in (
            "MCP_ENABLE_IMAGE",
            "MCP_ENABLE_AUDIO",
            "MCP_ENABLE_SPEECH",
            "MCP_ENABLE_MEMORY",
        )
    )


def _build_optional_tools(
    *,
    gateway_client: openai.AsyncClient | None,
    image_client: openai.AsyncClient | None,
    http_client: httpx.AsyncClient,
    media_store: media.MediaStore,
) -> list[tool.Tool]:
    if not _needs_gateway():
        return []
    if gateway_client is None or image_client is None:
        raise ValueError(
            "MCP_GATEWAY_BASE_URL and MCP_GATEWAY_API_KEY are required "
            "when gateway-backed tools are enabled.",
        )
    collected: list[tool.Tool] = []
    if os.environ.get("MCP_ENABLE_IMAGE", "1") == "1":
        collected.extend(
            image.build_tools(
                image_client,
                http_client,
                media_store,
                default_prompts=(
                    os.environ.get("MCP_IMAGE_DEFAULT_POSITIVE_PROMPT", ""),
                    os.environ.get("MCP_IMAGE_DEFAULT_NEGATIVE_PROMPT", ""),
                ),
            ),
        )
    if os.environ.get("MCP_ENABLE_AUDIO", "1") == "1":
        collected.extend(
            audio.build_tools(
                gateway_client,
                media_store,
                http_client,
                transcribe_model=(
                    os.environ.get("MCP_TRANSCRIBE_MODEL") or "default"
                ),
            ),
        )
    if os.environ.get("MCP_ENABLE_SPEECH", "1") == "1":
        speech_model = os.environ.get("MCP_SPEECH_MODEL", "").strip()
        if not speech_model:
            raise ValueError(
                "MCP_SPEECH_MODEL is required when MCP_ENABLE_SPEECH=1.",
            )
        collected.extend(
            speech.build_tools(
                gateway_client,
                media_store,
                speech_model=speech_model,
            ),
        )
    if os.environ.get("MCP_ENABLE_MEMORY", "1") == "1":
        embedding_model = os.environ.get("MCP_EMBEDDING_MODEL", "").strip()
        if not embedding_model:
            raise ValueError(
                "MCP_EMBEDDING_MODEL is required when MCP_ENABLE_MEMORY=1.",
            )
        collected.extend(
            memory.build_tools(
                gateway_client,
                database_path=pathlib.Path(
                    os.environ.get("MCP_MEMORY_DATABASE_PATH")
                    or _xdg_dir("XDG_DATA_HOME", ".local", "share")
                    / "memory"
                    / "memory.db",
                ),
                embedding_model=embedding_model,
            ),
        )
    return collected


def _build_tools(
    *,
    gateway_client: openai.AsyncClient | None,
    image_client: openai.AsyncClient | None,
    http_client: httpx.AsyncClient,
    media_store: media.MediaStore,
) -> list[tool.Tool]:
    search_base_url = (
        os.environ.get("MCP_WEB_SEARCH_BASE_URL", "").strip().rstrip("/")
    )
    web_cache_dir = pathlib.Path(
        os.environ.get("MCP_WEB_CACHE_DIR")
        or _xdg_dir("XDG_CACHE_HOME", ".cache") / "web",
    )
    embedding_model = (
        os.environ.get("MCP_EMBEDDING_MODEL", "").strip()
        if os.environ.get("MCP_ENABLE_MEMORY", "1") == "1"
        else ""
    )
    tools: list[tool.Tool] = [
        *clock.build_tools(),
        *web.build_tools(
            http_client,
            search_base_url=search_base_url,
            cache_dir=web_cache_dir,
            openai_client=gateway_client if embedding_model else None,
            embedding_model=embedding_model,
        ),
    ]
    if os.environ.get("MCP_ENABLE_VIDEO", "1") == "1":
        tools.extend(video.build_tools(media_store, http_client))
    tools.extend(
        _build_optional_tools(
            gateway_client=gateway_client,
            image_client=image_client,
            http_client=http_client,
            media_store=media_store,
        ),
    )
    if os.environ.get("MCP_ENABLE_MEDIA", "1") == "1":
        tools.extend(media.build_tools(media_store))
    return tools


def create_mcp() -> mcpserver.MCPServer[object]:
    """Create and configure the MCP server with all enabled tools."""
    gateway_api_key = os.environ.get("MCP_GATEWAY_API_KEY", "")
    gateway_base_url = os.environ.get("MCP_GATEWAY_BASE_URL", "")
    if _needs_gateway() and (not gateway_api_key or not gateway_base_url):
        raise ValueError(
            "MCP_GATEWAY_BASE_URL and MCP_GATEWAY_API_KEY are required "
            "when gateway-backed tools are enabled.",
        )
    gateway_client = (
        openai.AsyncClient(
            base_url=gateway_base_url,
            api_key=gateway_api_key,
            timeout=_CLIENT_TIMEOUT,
        )
        if gateway_base_url and gateway_api_key
        else None
    )
    image_client = _create_image_client(gateway_client, gateway_api_key)
    http_client = httpx.AsyncClient(timeout=_CLIENT_TIMEOUT)
    media_store = _build_media_store()

    @contextlib.asynccontextmanager
    async def lifespan(
        server: mcpserver.MCPServer[object],
    ) -> AsyncGenerator[None]:
        del server
        await asyncio.to_thread(media_store.ensure_dirs)
        try:
            async with media_store.jobs.running():
                yield
        finally:
            await http_client.aclose()
            if image_client is not None and image_client is not gateway_client:
                await image_client.close()
            if gateway_client is not None:
                await gateway_client.close()

    mcp: mcpserver.MCPServer[object] = mcpserver.MCPServer(
        "local-ai-tools",
        lifespan=lifespan,
    )
    mcp.custom_route("/media/{kind}/{filename}", methods=["GET"])(
        media.build_media_handler(media_store),
    )
    for tool_fn in _build_tools(
        gateway_client=gateway_client,
        image_client=image_client,
        http_client=http_client,
        media_store=media_store,
    ):
        mcp.add_tool(tool_fn)
    return mcp


def main(argv: Sequence[str] | None = None) -> int:
    """Run the MCP server over streamable HTTP or stdio."""
    parser = argparse.ArgumentParser(description="mcp-server")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument(
        "--transport",
        choices=("streamable-http", "stdio"),
        default="streamable-http",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    mcp = create_mcp()
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(
            transport="streamable-http",
            host=args.host,
            json_response=True,
            stateless_http=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
