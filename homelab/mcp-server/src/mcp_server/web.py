# SPDX-License-Identifier: MIT
"""Public web fetch and search tools for mcp-server."""

import re
from typing import Annotated, Final, Literal

import bs4
import httpx
import markdownify
import pydantic

from mcp_server import net
from mcp_server import tool

_MAX_WEB_BYTES: Final[int] = 2 * 1024 * 1024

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
_QUERY_FIELD = pydantic.Field(description="Search query string.")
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


def _convert_html_to_markdown(html: str) -> str:
    soup = bs4.BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    rendered = markdownify.markdownify(str(soup), heading_style="ATX")
    return re.sub(r"\n{3,}", "\n\n", rendered).strip()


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


def _build_fetch_tool(http_client: httpx.AsyncClient) -> tool.Tool:
    async def fetch_web(
        url: Annotated[str, _URL_FIELD],
        max_length: Annotated[int, _MAX_LENGTH_FIELD] = 8000,
        start_index: Annotated[int, _START_INDEX_FIELD] = 0,
    ) -> str:
        """Fetch a public HTTP or HTTPS web page as Markdown or plain text."""
        raw_bytes, _, content_type, encoding = await net.fetch_limited(
            http_client,
            url,
            max_bytes=_MAX_WEB_BYTES,
        )
        raw_text = raw_bytes.decode(encoding, errors="replace")
        content = (
            _convert_html_to_markdown(raw_text)
            if "html" in content_type or not content_type
            else raw_text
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
    search_base_url: str,
) -> tuple[tool.Tool, ...]:
    """Build web fetch and search tools."""
    return (
        _build_fetch_tool(http_client),
        _build_search_tool(http_client, search_base_url),
    )
