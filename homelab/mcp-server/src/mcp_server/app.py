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
import openai

from mcp_server import audio
from mcp_server import image
from mcp_server import media
from mcp_server import memory
from mcp_server import state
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


@contextlib.asynccontextmanager
async def lifespan(
    server: state.AppServer,
) -> AsyncGenerator[state.AppState]:
    """Manage app-scoped HTTP/OpenAI clients and background tasks."""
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
    dirs: dict[state.MediaKind, pathlib.Path] = {
        "images": pathlib.Path(os.environ.get("IMAGE_DIR", "/data/images")),
        "audio": pathlib.Path(os.environ.get("AUDIO_DIR", "/data/audio")),
        "videos": pathlib.Path(os.environ.get("VIDEO_DIR", "/data/videos")),
    }
    for directory in dirs.values():
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)

    app_state = state.AppState(
        http_client=http_client,
        openai_client=openai_client,
        web=state.WebConfig(
            searxng_base_url=os.environ
            .get("SEARXNG_BASE_URL", "http://searxng:8080")
            .strip()
            .rstrip("/"),
        ),
        media=state.MediaStore(
            allowed_hosts=_allowed_hosts(public_url),
            public_url=public_url,
            dirs=dirs,
        ),
        image=state.ImageConfig(
            client=image_client,
            default_positive_prompt=os.environ.get(
                "IMAGE_DEFAULT_POSITIVE_PROMPT",
                "",
            ).strip(),
            default_negative_prompt=os.environ.get(
                "IMAGE_DEFAULT_NEGATIVE_PROMPT",
                "",
            ).strip(),
        ),
        audio=state.AudioConfig(
            speech_model=os.environ.get("SPEECH_MODEL", "default").strip(),
            transcribe_model=(
                os.environ.get("TRANSCRIBE_MODEL", "default").strip()
                or "default"
            ),
        ),
        memory=state.MemoryStore(
            database_path=pathlib.Path(
                os.environ.get(
                    "MEMORY_DATABASE_PATH",
                    "/data/memory/memory.db",
                ),
            ),
            embedding_model=(
                os.environ.get("EMBEDDING_MODEL", "default").strip()
                or "default"
            ),
        ),
    )
    server.state = app_state
    try:
        yield app_state
    finally:
        pending_tasks = tuple(app_state.media.running_tasks)
        for task in pending_tasks:
            task.cancel()
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)
        await http_client.aclose()
        await image_client.close()
        await openai_client.close()


def create_mcp() -> state.AppServer:
    """Create and configure the MCP server with all enabled tools."""
    mcp = state.AppServer("local-ai-tools", lifespan=lifespan)
    media.register_routes(mcp)
    web.register(mcp)
    image.register(
        mcp,
        enable_generate=_env_enabled("MCP_ENABLE_IMAGE", default=True),
        enable_edit=_env_enabled("MCP_ENABLE_IMAGE", default=True),
    )
    audio.register(
        mcp,
        enable_transcribe=_env_enabled("MCP_ENABLE_AUDIO", default=True),
        enable_speech=_env_enabled("MCP_ENABLE_SPEECH", default=True),
    )
    video.register(mcp)
    memory.register(
        mcp,
        enable_memory=_env_enabled("MCP_ENABLE_MEMORY", default=True),
    )
    media.register(mcp)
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
