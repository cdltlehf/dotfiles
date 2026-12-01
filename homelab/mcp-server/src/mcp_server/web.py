# SPDX-License-Identifier: MIT
"""Time and public web fetch tools for mcp-server."""

import asyncio
import datetime as dt
import re
from typing import Annotated, Final, Literal
import zoneinfo

import bs4
import httpx
import markdownify
from mcp.server import mcpserver
import pydantic

from mcp_server import net

_MAX_WEB_BYTES: Final[int] = 2 * 1024 * 1024

_TIMEZONE_FIELD = pydantic.Field(
    description="IANA time zone (e.g. 'Asia/Seoul').",
)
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
_CATEGORIES_FIELD = pydantic.Field(description="Optional SearXNG categories.")


class CurrentTimeResult(pydantic.BaseModel):
    """Represents the current local date, time, and weekday."""

    timezone: str
    iso_datetime: str
    weekday: str


class SearchResultItem(pydantic.BaseModel):
    """Represents a single web search result."""

    title: str
    url: str
    snippet: str
    engine: str | None = None


def _html_to_markdown(html: str) -> str:
    soup = bs4.BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    rendered = markdownify.markdownify(str(soup), heading_style="ATX")
    return re.sub(r"\n{3,}", "\n\n", rendered).strip()


def register(
    server: mcpserver.MCPServer[object],
    http_client: httpx.AsyncClient,
    *,
    searxng_base_url: str,
) -> None:
    """Register time and web fetch tools on server."""

    @server.tool()
    async def get_current_time(
        timezone: Annotated[str, _TIMEZONE_FIELD] = "UTC",
    ) -> CurrentTimeResult:
        """Return the current date, time, and weekday for an IANA time zone."""
        await asyncio.sleep(0)
        try:
            tz = zoneinfo.ZoneInfo(timezone)
        except zoneinfo.ZoneInfoNotFoundError as error:
            raise ValueError(f"Unknown time zone: {timezone}") from error
        now = dt.datetime.now(tz=tz)
        return CurrentTimeResult(
            timezone=timezone,
            iso_datetime=now.isoformat(),
            weekday=now.strftime("%A"),
        )

    @server.tool()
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
            _html_to_markdown(raw_text)
            if "html" in content_type or not content_type
            else raw_text
        )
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

    @server.tool()
    async def search_web(
        query: Annotated[str, _QUERY_FIELD],
        max_results: Annotated[int, _MAX_RESULTS_FIELD] = 5,
        language: Annotated[str, _LANGUAGE_FIELD] = "all",
        time_range: Annotated[
            Literal["day", "week", "month", "year"] | None,
            _TIME_RANGE_FIELD,
        ] = None,
        categories: Annotated[str | None, _CATEGORIES_FIELD] = None,
    ) -> list[SearchResultItem]:
        """Search the web via SearXNG for titles, URLs, and snippets."""
        params: dict[str, str] = {
            "q": query,
            "format": "json",
            "language": language,
        }
        if time_range is not None:
            params["time_range"] = time_range
        if categories is not None:
            params["categories"] = categories
        response = await http_client.get(
            f"{searxng_base_url}/search",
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
