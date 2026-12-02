# SPDX-License-Identifier: MIT
"""Provides the unified JSON-response MCP server entry point."""

import argparse
import asyncio
from collections.abc import AsyncGenerator, Sequence
import contextlib
import logging
import os
import pathlib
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


def _build_media_store() -> media.MediaStore:
    public_url = os.environ.get("MCP_PUBLIC_URL", "").rstrip("/")
    return media.MediaStore(
        allowed_hosts=_collect_allowed_hosts(public_url),
        public_url=public_url,
        media_dir=pathlib.Path(os.environ.get("MCP_MEDIA_DIR") or "/data"),
    )


def _create_image_client(
    gateway_client: openai.AsyncClient,
    gateway_api_key: str,
) -> openai.AsyncClient:
    image_base_url = os.environ.get("MCP_IMAGE_BASE_URL", "")
    if not image_base_url:
        return gateway_client
    return openai.AsyncClient(
        base_url=image_base_url,
        api_key=os.environ.get("MCP_IMAGE_API_KEY") or gateway_api_key,
        timeout=_CLIENT_TIMEOUT,
    )


def _build_optional_tools(
    *,
    gateway_client: openai.AsyncClient,
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    media_store: media.MediaStore,
) -> list[tool.Tool]:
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
                    or "/data/memory/memory.db",
                ),
                embedding_model=embedding_model,
            ),
        )
    return collected


def _build_tools(
    *,
    gateway_client: openai.AsyncClient,
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    media_store: media.MediaStore,
) -> list[tool.Tool]:
    search_base_url = (
        os.environ.get("MCP_WEB_SEARCH_BASE_URL") or "http://searxng:8080"
    ).rstrip("/")
    return [
        *clock.build_tools(),
        *web.build_tools(http_client, search_base_url=search_base_url),
        *video.build_tools(media_store, http_client),
        *_build_optional_tools(
            gateway_client=gateway_client,
            image_client=image_client,
            http_client=http_client,
            media_store=media_store,
        ),
        *media.build_tools(media_store),
    ]


def create_mcp() -> mcpserver.MCPServer[object]:
    """Create and configure the MCP server with all enabled tools."""
    gateway_api_key = os.environ["MCP_GATEWAY_API_KEY"]
    gateway_client = openai.AsyncClient(
        base_url=os.environ["MCP_GATEWAY_BASE_URL"],
        api_key=gateway_api_key,
        timeout=_CLIENT_TIMEOUT,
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
            if image_client is not gateway_client:
                await image_client.close()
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
    """Run the MCP server over streamable HTTP with JSON responses."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    parser = argparse.ArgumentParser(description="mcp-server")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    args = parser.parse_args(argv)
    mcp = create_mcp()
    mcp.run(
        transport="streamable-http",
        host=args.host,
        json_response=True,
        stateless_http=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
