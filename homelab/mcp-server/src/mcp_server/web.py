# SPDX-License-Identifier: Beerware
"""Public web fetch, search, and cached page RAG tools for mcp-server."""

import asyncio
import hashlib
import io
import pathlib
import re
from typing import Annotated, Final, Literal

import httpx
import markitdown
from mcp.server.mcpserver import exceptions as mcp_exceptions
import openai
import pydantic

from mcp_server import net
from mcp_server import rag
from mcp_server import tool

_MAX_WEB_BYTES: Final[int] = 10 * 1024 * 1024
_MAX_CACHED_PAGES: Final[int] = 64

_URL_FIELD = pydantic.Field(description="Public HTTP or HTTPS URL.")
_MAX_LENGTH_FIELD = pydantic.Field(
    ge=1,
    le=32000,
    description="Max chars to return.",
)
_START_INDEX_FIELD = pydantic.Field(
    ge=0,
    description="Character offset to read from.",
)
_WEB_QUERY_FIELD = pydantic.Field(
    min_length=1,
    description=(
        "Optional semantic query to search sections inside the fetched page."
    ),
)
_QUERY_FIELD = pydantic.Field(
    min_length=1,
    description="Search query string.",
)
_MAX_RESULTS_FIELD = pydantic.Field(
    ge=1,
    le=20,
    description="Max results to return.",
)
_LANGUAGE_FIELD = pydantic.Field(
    description="Language code (e.g. 'all', 'ko').",
)
_TIME_RANGE_FIELD = pydantic.Field(description="Optional recency filter.")
_CATEGORIES_FIELD = pydantic.Field(description="Optional search categories.")

type TimeRange = Literal["day", "week", "month", "year"]


class SearchResultItem(pydantic.BaseModel):
    """Represents a single web search result."""

    title: str
    url: str
    snippet: str
    engine: str | None = None


def _convert_to_markdown(
    raw_bytes: bytes,
    *,
    url: str,
    content_type: str,
    encoding: str,
) -> str:
    converter = markitdown.MarkItDown()
    stream_info = markitdown.StreamInfo(
        mimetype=content_type or None,
        charset=encoding or None,
        url=url,
    )
    try:
        result = converter.convert_stream(
            io.BytesIO(raw_bytes),
            stream_info=stream_info,
        )
        text = result.text_content
    except (
        markitdown.UnsupportedFormatException,
        markitdown.FileConversionException,
    ):
        text = raw_bytes.decode(encoding, errors="replace")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _slice_content(content: str, start_index: int, max_length: int) -> str:
    total = len(content)
    if start_index >= total:
        return ""
    end = min(start_index + max_length, total)
    snippet = content[start_index:end]
    if end < total:
        snippet += (
            f"\n\n[Truncated; total {total} chars. "
            f"Call with start_index={end} to read more.]"
        )
    return snippet


def _write_cache_file(
    cache_dir: pathlib.Path,
    url: str,
    markdown: str,
) -> pathlib.Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    file_path = cache_dir / f"{key}.md"
    body = (
        markdown
        if rag.parse_sections(file_path, markdown)
        else f"# {url}\n\n{markdown}"
    )
    file_path.write_text(f"{body.strip()}\n", encoding="utf-8")
    cached_files = sorted(
        cache_dir.glob("*.md"),
        key=lambda item: item.stat().st_mtime,
    )
    for stale in cached_files[: max(0, len(cached_files) - _MAX_CACHED_PAGES)]:
        stale.unlink(missing_ok=True)
    return file_path


def _build_fetch_tool(
    http_client: httpx.AsyncClient,
    *,
    cache_dir: pathlib.Path | None = None,
    openai_client: openai.AsyncClient | None = None,
    embedding_model: str = "",
) -> tool.Tool:
    index = (
        rag.MarkdownIndex(root_dir=cache_dir, embedding_model=embedding_model)
        if cache_dir is not None
        else None
    )

    async def fetch_web(
        url: Annotated[str, _URL_FIELD],
        max_length: Annotated[int, _MAX_LENGTH_FIELD] = 8000,
        start_index: Annotated[int, _START_INDEX_FIELD] = 0,
        query: Annotated[str | None, _WEB_QUERY_FIELD] = None,
    ) -> str:
        """Fetch a public HTTP/HTTPS page or document as Markdown."""
        raw_bytes, final_url, content_type, encoding = await net.fetch_limited(
            http_client,
            url,
            max_bytes=_MAX_WEB_BYTES,
        )
        content = await asyncio.to_thread(
            _convert_to_markdown,
            raw_bytes,
            url=final_url,
            content_type=content_type,
            encoding=encoding,
        )
        if query is not None:
            if index is None or openai_client is None or not embedding_model:
                raise mcp_exceptions.ToolError(
                    "Semantic query requires MCP_EMBEDDING_MODEL and cache_dir.",
                )
            async with index.lock:
                cache_file = await asyncio.to_thread(
                    _write_cache_file,
                    index.root_dir,
                    final_url,
                    content,
                )
            return await index.search(
                openai_client,
                query,
                file_path=cache_file,
                empty_message="No matching sections found.",
            )
        if index is not None:
            async with index.lock:
                await asyncio.to_thread(
                    _write_cache_file,
                    index.root_dir,
                    final_url,
                    content,
                )
        return _slice_content(content, start_index, max_length)

    return fetch_web


def _build_search_tool(
    http_client: httpx.AsyncClient,
    search_base_url: str,
) -> tool.Tool:
    async def search_web(
        query: Annotated[str, _QUERY_FIELD],
        max_results: Annotated[int, _MAX_RESULTS_FIELD] = 5,
        language: Annotated[str, _LANGUAGE_FIELD] = "all",
        time_range: Annotated[TimeRange | None, _TIME_RANGE_FIELD] = None,
        categories: Annotated[str | None, _CATEGORIES_FIELD] = None,
    ) -> list[SearchResultItem]:
        """Search the web for titles, URLs, and snippets."""
        raw_params = (
            ("q", query),
            ("format", "json"),
            ("language", language),
            ("time_range", time_range),
            ("categories", categories),
        )
        params = httpx.QueryParams(
            [(key, value) for key, value in raw_params if value is not None],
        )
        response = await http_client.get(
            f"{search_base_url}/search",
            params=params,
        )
        response.raise_for_status()
        raw_results = response.json().get("results", [])
        return [
            SearchResultItem(
                title=str(item.get("title", "")),
                url=str(item.get("url", "")),
                snippet=str(item.get("content", "")),
                engine=item.get("engine"),
            )
            for item in raw_results[:max_results]
        ]

    return search_web


def build_tools(
    http_client: httpx.AsyncClient,
    *,
    search_base_url: str = "",
    cache_dir: pathlib.Path | None = None,
    openai_client: openai.AsyncClient | None = None,
    embedding_model: str = "",
) -> tuple[tool.Tool, ...]:
    """Build web fetch and optional search tools."""
    tools: list[tool.Tool] = [
        _build_fetch_tool(
            http_client,
            cache_dir=cache_dir,
            openai_client=openai_client,
            embedding_model=embedding_model,
        ),
    ]
    if search_base_url:
        tools.append(_build_search_tool(http_client, search_base_url))
    return tuple(tools)
