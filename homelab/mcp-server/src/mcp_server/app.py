# SPDX-License-Identifier: MIT
"""Provides the unified JSON-response MCP server entry point."""

import argparse
import asyncio
from collections.abc import AsyncGenerator, Sequence
import contextlib
import logging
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
from mcp_server import settings
from mcp_server import speech
from mcp_server import tool
from mcp_server import video
from mcp_server import web

_CLIENT_TIMEOUT: Final[float] = 1800.0


def _collect_allowed_hosts(config: settings.Settings) -> frozenset[str]:
    hosts = {"localhost", "127.0.0.1", *config.allowed_hosts}
    if public_host := urllib.parse.urlsplit(config.public_url).hostname:
        hosts.add(public_host.lower())
    return frozenset(hosts)


def _build_media_store(config: settings.Settings) -> media.MediaStore:
    return media.MediaStore(
        allowed_hosts=_collect_allowed_hosts(config),
        public_url=config.public_url.rstrip("/"),
        media_dir=config.media_dir,
    )


def _create_gateway_client(
    config: settings.Settings,
) -> openai.AsyncClient | None:
    if not (config.gateway_base_url and config.gateway_api_key):
        return None
    return openai.AsyncClient(
        base_url=config.gateway_base_url,
        api_key=config.gateway_api_key.get_secret_value(),
        timeout=_CLIENT_TIMEOUT,
    )


def _create_image_client(
    config: settings.Settings,
    gateway_client: openai.AsyncClient | None,
) -> openai.AsyncClient | None:
    if not config.image_base_url:
        return gateway_client
    api_key = config.image_api_key or config.gateway_api_key
    return openai.AsyncClient(
        base_url=config.image_base_url,
        api_key=api_key.get_secret_value() if api_key else None,
        timeout=_CLIENT_TIMEOUT,
    )


def _build_model_tools(
    config: settings.Settings,
    *,
    gateway_client: openai.AsyncClient,
    image_client: openai.AsyncClient,
    http_client: httpx.AsyncClient,
    media_store: media.MediaStore,
) -> list[tool.Tool]:
    collected: list[tool.Tool] = []
    if config.image_model:
        collected.extend(
            image.build_tools(
                image_client,
                http_client,
                media_store,
                model=config.image_model,
                default_prompts=(
                    config.image_default_positive_prompt,
                    config.image_default_negative_prompt,
                ),
            ),
        )
    if config.transcribe_model:
        collected.extend(
            audio.build_tools(
                gateway_client,
                media_store,
                http_client,
                transcribe_model=config.transcribe_model,
            ),
        )
    if config.speech_model:
        collected.extend(
            speech.build_tools(
                gateway_client,
                media_store,
                speech_model=config.speech_model,
            ),
        )
    if config.embedding_model:
        collected.extend(
            memory.build_tools(
                gateway_client,
                database_path=config.memory_database_path,
                embedding_model=config.embedding_model,
            ),
        )
    return collected


def _build_tools(
    config: settings.Settings,
    *,
    gateway_client: openai.AsyncClient | None,
    image_client: openai.AsyncClient | None,
    http_client: httpx.AsyncClient,
    media_store: media.MediaStore,
) -> list[tool.Tool]:
    tools: list[tool.Tool] = [
        *clock.build_tools(),
        *web.build_tools(
            http_client,
            search_base_url=config.web_search_base_url.rstrip("/"),
            cache_dir=config.web_cache_dir,
            openai_client=gateway_client if config.embedding_model else None,
            embedding_model=config.embedding_model,
        ),
    ]
    if config.enable_video:
        tools.extend(video.build_tools(media_store, http_client))
    if gateway_client is not None and image_client is not None:
        tools.extend(
            _build_model_tools(
                config,
                gateway_client=gateway_client,
                image_client=image_client,
                http_client=http_client,
                media_store=media_store,
            ),
        )
    if config.enable_media:
        tools.extend(media.build_tools(media_store))
    return tools


def create_mcp(config: settings.Settings) -> mcpserver.MCPServer[object]:
    """Create and configure the MCP server with all enabled tools."""
    gateway_client = _create_gateway_client(config)
    image_client = _create_image_client(config, gateway_client)
    http_client = httpx.AsyncClient(timeout=_CLIENT_TIMEOUT)
    media_store = _build_media_store(config)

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
        config,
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
    mcp = create_mcp(settings.Settings())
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
