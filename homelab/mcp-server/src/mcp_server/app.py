# SPDX-License-Identifier: Beerware
"""Provides the unified JSON-response MCP server entry point."""

import argparse
import asyncio
from collections.abc import AsyncGenerator, Sequence
import contextlib
import dataclasses
import logging
import sys
from typing import Final
import urllib.parse

import httpx
from mcp.server import mcpserver
import openai
from starlette import applications
from starlette import routing
import uvicorn

from mcp_server import audio
from mcp_server import clock
from mcp_server import media
from mcp_server import settings
from mcp_server import speech
from mcp_server import subtitles
from mcp_server import tool
from mcp_server import video
from mcp_server import web
from mcp_server import youtube
from mcp_server.image import background as image_background
from mcp_server.image import composite as image_composite
from mcp_server.image import tools as image_tools
from mcp_server.memory import tools as memory_tools

_CLIENT_TIMEOUT: Final[float] = 1800.0
_DEFAULT_PORT: Final[int] = 8000


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _ToolGroups:
    research: tuple[tool.Tool, ...]
    audio: tuple[tool.Tool, ...]
    image: tuple[tool.Tool, ...]
    video: tuple[tool.Tool, ...]
    youtube: tuple[tool.Tool, ...]
    youtube_analytics: tuple[tool.Tool, ...]
    memory: tuple[tool.Tool, ...]
    shared_media: tuple[tool.Tool, ...]

    def all_tools(self) -> list[tool.Tool]:
        seen: set[int] = set()
        merged: list[tool.Tool] = []
        for group in (
            self.research,
            self.audio,
            self.image,
            self.video,
            self.memory,
            self.shared_media,
        ):
            for fn in group:
                key = id(fn)
                if key not in seen:
                    seen.add(key)
                    merged.append(fn)
        return merged

    def endpoints(self) -> list[tuple[str, str, list[tool.Tool]]]:
        routes: list[tuple[str, str, list[tool.Tool]]] = [
            ("/mcp", "local-ai-tools", self.all_tools()),
            (
                "/mcp/research",
                "local-ai-research",
                [*self.research],
            ),
            (
                "/mcp/media",
                "local-ai-media",
                [*self.shared_media],
            ),
            (
                "/mcp/audio",
                "local-ai-audio",
                [*self.audio, *self.shared_media],
            ),
            (
                "/mcp/image",
                "local-ai-image",
                [*self.image, *self.shared_media],
            ),
            (
                "/mcp/video",
                "local-ai-video",
                [*self.video, *self.shared_media],
            ),
        ]
        if self.youtube:
            routes.append((
                "/mcp/youtube/write",
                "local-ai-youtube-write",
                [*self.youtube, *self.shared_media],
            ))
        if self.youtube_analytics:
            routes.append((
                "/mcp/youtube/read",
                "local-ai-youtube-read",
                [*self.youtube_analytics],
            ))
        return routes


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


def _build_tool_groups(
    config: settings.Settings,
    *,
    gateway_client: openai.AsyncClient | None,
    http_client: httpx.AsyncClient,
    media_store: media.MediaStore,
) -> _ToolGroups:
    research_tools = (
        *clock.build_tools(),
        *web.build_tools(
            http_client,
            search_base_url=config.web_search_base_url.rstrip("/"),
            cache_dir=config.web_cache_dir,
            openai_client=gateway_client if config.embedding_model else None,
            embedding_model=config.embedding_model,
        ),
    )
    concat_tools = audio.build_concat_tools(
        media_store,
        http_client,
        background_music_dir=config.background_music_dir,
    )
    audio_tools: list[tool.Tool] = [*concat_tools]
    image_list: list[tool.Tool] = []
    memory_list: list[tool.Tool] = []
    if gateway_client is not None:
        if config.image_model:
            image_list.extend(
                image_tools.build_tools(
                    gateway_client,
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
            audio_tools.extend(
                audio.build_tools(
                    gateway_client,
                    media_store,
                    http_client,
                    transcribe_model=config.transcribe_model,
                ),
            )
        if config.speech_model:
            audio_tools.extend(
                speech.build_tools(
                    gateway_client,
                    media_store,
                    speech_model=config.speech_model,
                    voices_dir=config.voices_dir,
                ),
            )
        if config.embedding_model:
            memory_list.extend(
                memory_tools.build_tools(
                    gateway_client,
                    database_path=config.memory_database_path,
                    embedding_model=config.embedding_model,
                ),
            )
    image_list.extend(image_composite.build_tools(media_store, http_client))
    if config.background_remove_model_path is not None:
        image_list.extend(
            image_background.build_tools(
                media_store,
                http_client,
                model_path=config.background_remove_model_path,
            ),
        )
    video_tools = (
        *video.build_tools(media_store, http_client),
        *subtitles.build_tools(
            media_store,
            http_client,
            default_font=config.subtitle_default_font,
            fonts_dir=config.fonts_dir,
        ),
        *concat_tools,
    )
    youtube_tools: tuple[tool.Tool, ...] = ()
    youtube_analytics_tools: tuple[tool.Tool, ...] = ()
    if (
        config.youtube_enabled
        and config.youtube_client_secret is not None
        and config.youtube_refresh_token is not None
    ):
        youtube_creds = youtube.YouTubeCredentials(
            client_id=config.youtube_client_id,
            client_secret=config.youtube_client_secret.get_secret_value(),
            refresh_token=config.youtube_refresh_token.get_secret_value(),
        )
        token_cache = youtube.TokenCache()
        youtube_tools = youtube.build_tools(
            media_store,
            http_client,
            youtube_creds,
            cache=token_cache,
        )
        youtube_analytics_tools = youtube.build_analytics_tools(
            http_client,
            youtube_creds,
            cache=token_cache,
        )
    return _ToolGroups(
        research=research_tools,
        audio=tuple(audio_tools),
        image=tuple(image_list),
        video=video_tools,
        youtube=youtube_tools,
        youtube_analytics=youtube_analytics_tools,
        memory=tuple(memory_list),
        shared_media=(
            *media.build_tools(media_store),
            *video.build_probe_tools(media_store, http_client),
        ),
    )


def create_app(
    config: settings.Settings,
    *,
    host: str = "127.0.0.1",
) -> applications.Starlette:
    """Create the ASGI app serving full and role-scoped MCP endpoints."""
    gateway_client = _create_gateway_client(config)
    http_client = httpx.AsyncClient(timeout=_CLIENT_TIMEOUT)
    media_store = _build_media_store(config)
    groups = _build_tool_groups(
        config,
        gateway_client=gateway_client,
        http_client=http_client,
        media_store=media_store,
    )
    servers: list[mcpserver.MCPServer[object]] = []
    routes: list[routing.BaseRoute] = [
        routing.Route(
            "/media/{kind}/{filename}",
            media.build_media_handler(media_store),
            methods=["GET"],
        ),
    ]
    for path, server_name, tools in groups.endpoints():
        mcp: mcpserver.MCPServer[object] = mcpserver.MCPServer(server_name)
        for tool_fn in tools:
            mcp.add_tool(tool_fn)
        sub_app = mcp.streamable_http_app(
            streamable_http_path=path,
            json_response=True,
            stateless_http=True,
            host=host,
        )
        routes.extend(sub_app.routes)
        servers.append(mcp)

    @contextlib.asynccontextmanager
    async def lifespan(
        app: applications.Starlette,
    ) -> AsyncGenerator[None]:
        del app
        await asyncio.to_thread(media_store.ensure_dirs)
        try:
            async with contextlib.AsyncExitStack() as stack:
                await stack.enter_async_context(media_store.jobs.running())
                for mcp in servers:
                    await stack.enter_async_context(mcp.session_manager.run())
                yield
        finally:
            await http_client.aclose()
            if gateway_client is not None:
                await gateway_client.close()

    return applications.Starlette(routes=routes, lifespan=lifespan)


def create_mcp(config: settings.Settings) -> mcpserver.MCPServer[object]:
    """Create a standalone MCP server with all enabled tools."""
    gateway_client = _create_gateway_client(config)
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
            if gateway_client is not None:
                await gateway_client.close()

    mcp: mcpserver.MCPServer[object] = mcpserver.MCPServer(
        "local-ai-tools",
        lifespan=lifespan,
    )
    mcp.custom_route("/media/{kind}/{filename}", methods=["GET"])(
        media.build_media_handler(media_store),
    )
    groups = _build_tool_groups(
        config,
        gateway_client=gateway_client,
        http_client=http_client,
        media_store=media_store,
    )
    for tool_fn in groups.all_tools():
        mcp.add_tool(tool_fn)
    return mcp


def main(argv: Sequence[str] | None = None) -> int:
    """Run the MCP server over streamable HTTP."""
    parser = argparse.ArgumentParser(description="mcp-server")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=_DEFAULT_PORT)
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    app = create_app(settings.Settings(), host=args.host)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
