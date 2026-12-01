# SPDX-License-Identifier: MIT
"""Provides the unified JSON-response MCP server entry point."""

import argparse
import asyncio
from collections.abc import AsyncGenerator, Sequence
import contextlib
import logging
import os
import pathlib
import urllib.parse

import httpx
from mcp.server import mcpserver
import openai

from mcp_server import audio
from mcp_server import image
from mcp_server import media
from mcp_server import memory
from mcp_server import video
from mcp_server import web


def _env_enabled(name: str, *, default: bool = False) -> bool:
    raw = os.environ.get(name)
    return default if raw is None else raw == "1"


def _allowed_hosts(public_url: str) -> frozenset[str]:
    hosts = {"localhost", "127.0.0.1"}
    if public_url:
        parsed_host = urllib.parse.urlsplit(public_url).hostname
        if parsed_host:
            hosts.add(parsed_host.lower())
    for host in os.environ.get("ALLOWED_HOSTS", "").split(","):
        if stripped := host.strip().lower():
            hosts.add(stripped)
    return frozenset(hosts)


def create_mcp() -> mcpserver.MCPServer[None]:
    """Create and configure the MCP server with all enabled tools."""
    openai_client = openai.AsyncClient(
        base_url=os.environ["OPENAI_BASE_URL"],
        api_key=os.environ["OPENAI_API_KEY"],
        timeout=1800.0,
    )
    image_client = openai.AsyncClient(
        base_url=os.environ.get("IMAGE_BASE_URL", "http://gateway:8000/v1"),
        api_key=os.environ.get("IMAGE_API_KEY", os.environ["OPENAI_API_KEY"]),
        timeout=1800.0,
    )
    http_client = httpx.AsyncClient(timeout=1800.0)
    public_url = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
    media_store = media.MediaStore(
        allowed_hosts=_allowed_hosts(public_url),
        public_url=public_url,
        dirs={
            "images": pathlib.Path(os.environ.get("IMAGE_DIR", "/data/images")),
            "audio": pathlib.Path(os.environ.get("AUDIO_DIR", "/data/audio")),
            "videos": pathlib.Path(os.environ.get("VIDEO_DIR", "/data/videos")),
        },
    )

    @contextlib.asynccontextmanager
    async def lifespan(
        server: mcpserver.MCPServer[None],
    ) -> AsyncGenerator[None]:
        del server
        for directory in media_store.dirs.values():
            await asyncio.to_thread(
                directory.mkdir,
                parents=True,
                exist_ok=True,
            )
        try:
            yield
        finally:
            pending_tasks = tuple(media_store.running_tasks)
            for task in pending_tasks:
                task.cancel()
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)
            await http_client.aclose()
            await image_client.close()
            await openai_client.close()

    mcp = mcpserver.MCPServer("local-ai-tools", lifespan=lifespan)
    media.register_routes(mcp, media_store)
    web.register(
        mcp,
        http_client,
        searxng_base_url=os.environ
        .get("SEARXNG_BASE_URL", "http://searxng:8080")
        .strip()
        .rstrip("/"),
    )
    if _env_enabled("MCP_ENABLE_IMAGE", default=True):
        pos_prompt = os.environ.get(
            "IMAGE_DEFAULT_POSITIVE_PROMPT",
            "",
        ).strip()
        neg_prompt = os.environ.get(
            "IMAGE_DEFAULT_NEGATIVE_PROMPT",
            "",
        ).strip()
        image.register_generation(
            mcp,
            image_client,
            http_client,
            media_store,
            default_positive_prompt=pos_prompt,
            default_negative_prompt=neg_prompt,
        )
        image.register_edit(
            mcp,
            image_client,
            http_client,
            media_store,
            default_positive_prompt=pos_prompt,
            default_negative_prompt=neg_prompt,
        )
        image.register_retrieval(mcp, media_store)
    if _env_enabled("MCP_ENABLE_AUDIO", default=True):
        audio.register_transcribe(
            mcp,
            openai_client,
            media_store,
            http_client,
            transcribe_model=(
                os.environ.get("TRANSCRIBE_MODEL", "default").strip()
                or "default"
            ),
        )
    if _env_enabled("MCP_ENABLE_SPEECH", default=True):
        audio.register_speech(
            mcp,
            openai_client,
            media_store,
            speech_model=os.environ.get("SPEECH_MODEL", "default").strip(),
        )
    video.register(mcp, media_store, http_client)
    memory.register(
        mcp,
        openai_client,
        database_path=pathlib.Path(
            os.environ.get("MEMORY_DATABASE_PATH", "/data/memory/memory.db"),
        ),
        embedding_model=(
            os.environ.get("EMBEDDING_MODEL", "default").strip() or "default"
        ),
        enable_memory=_env_enabled("MCP_ENABLE_MEMORY", default=True),
    )
    media.register(mcp, media_store)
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
