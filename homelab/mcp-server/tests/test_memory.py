# SPDX-License-Identifier: Beerware
"""Tests for long-term memory MCP tools."""

import asyncio
import json
import pathlib
from typing import Any

import httpx2
from mcp import types as mcp_types
from mcp.server import mcpserver
from mcp.server.mcpserver import exceptions as mcp_exceptions
import openai
import pytest

from mcp_server import app
from mcp_server import settings
from mcp_server.memory import tools as memory_tools


class _FakeEmbeddings:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/embeddings"
        text = str(json.loads(request.content)["input"])
        self.calls.append(text)
        lowered = text.lower()
        if "coffee" in lowered or "espresso" in lowered:
            vector = [1.0, 0.0, 0.0, 0.0]
        elif "podman" in lowered or "container" in lowered:
            vector = [0.0, 1.0, 0.0, 0.0]
        else:
            vector = [0.0, 0.0, 1.0, 0.0]
        return httpx2.Response(
            200,
            json={"data": [{"embedding": vector, "index": 0}]},
        )


def _make_server(
    tmp_path: pathlib.Path,
) -> tuple[mcpserver.MCPServer[object], _FakeEmbeddings]:
    embedder = _FakeEmbeddings()
    gateway = openai.AsyncOpenAI(
        api_key="test",
        base_url="http://gateway.invalid/v1",
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(embedder.handle),
        ),
    )
    server = mcpserver.MCPServer("test-memory")
    for tool in memory_tools.build_tools(
        gateway,
        database_path=tmp_path / "memory.db",
        embedding_model="embeddinggemma-2-UD-Q4_K_XL",
    ):
        server.add_tool(tool)
    return server, embedder


async def _call_tool(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    result = await server.call_tool(name, arguments)
    assert isinstance(result, mcp_types.CallToolResult)
    assert result.structured_content is not None
    return result.structured_content


async def _call_text(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> str:
    result = await server.call_tool(name, arguments)
    assert isinstance(result, mcp_types.CallToolResult)
    first = result.content[0]
    assert isinstance(first, mcp_types.TextContent)
    return first.text


def test_remember_recall_and_forget(tmp_path: pathlib.Path) -> None:
    server, _ = _make_server(tmp_path)

    async def scenario() -> None:
        saved = await _call_tool(
            server,
            "remember",
            {
                "headings": ["Coffee Preference"],
                "content": "User prefers iced espresso in the morning.",
            },
        )
        assert saved["headings"] == ["Coffee Preference"]

        await _call_tool(
            server,
            "remember",
            {
                "headings": ["Homelab Infra"],
                "content": "Homelab runs on Podman with libkrun.",
            },
        )

        coffee_md = (tmp_path / "coffee-preference.md").read_text(
            encoding="utf-8",
        )
        assert coffee_md == (
            "# Coffee Preference\n\n"
            "User prefers iced espresso in the morning.\n"
        )
        assert (tmp_path / "homelab-infra.md").is_file()
        assert (tmp_path / "memory.db").is_file()
        assert not (tmp_path / "index.db").exists()

        recalled = await _call_text(
            server,
            "recall",
            {"query": "espresso preference", "limit": 5},
        )
        assert recalled == (
            "# Coffee Preference\n\nUser prefers iced espresso in the morning."
        )

        forgotten = await _call_tool(
            server,
            "forget",
            {"headings": ["Coffee Preference"]},
        )
        assert forgotten["deleted"] is True
        assert not (tmp_path / "coffee-preference.md").exists()

        forgotten_again = await _call_tool(
            server,
            "forget",
            {"headings": ["Coffee Preference"]},
        )
        assert forgotten_again["deleted"] is False

        after_forget = await _call_text(
            server,
            "recall",
            {"query": "espresso", "limit": 5},
        )
        assert after_forget == "No matching memories found."

    asyncio.run(scenario())


def test_nested_headings_subheadings_and_manual_file(
    tmp_path: pathlib.Path,
) -> None:
    server, embedder = _make_server(tmp_path)

    async def scenario() -> None:
        await _call_tool(
            server,
            "remember",
            {
                "headings": ["Coffee"],
                "content": "General coffee notes.",
            },
        )
        await _call_tool(
            server,
            "remember",
            {
                "headings": ["Coffee", "Espresso"],
                "content": "Iced espresso only.",
            },
        )

        recalled = await _call_text(
            server,
            "recall",
            {"query": "coffee", "limit": 5},
        )
        assert "# Coffee\n\nGeneral coffee notes.\n\n1. Espresso" in recalled
        assert "## Coffee > Espresso\n\nIced espresso only." in recalled

        # Duplicate heading appends instead of creating a second ## Espresso.
        await _call_tool(
            server,
            "remember",
            {
                "headings": ["Coffee", "Espresso"],
                "content": "Double shot preferred.",
            },
        )
        direct = await _call_text(
            server,
            "recall",
            {"headings": ["Coffee", "Espresso"]},
        )
        assert direct == (
            "## Coffee > Espresso\n\n"
            "Iced espresso only.\n\n"
            "Double shot preferred."
        )

        # Listing top-level topics works without query or embeddings.
        topics = await _call_text(server, "recall", {})
        assert topics == "1. Coffee"

        with pytest.raises(mcp_exceptions.ToolError):
            await server.call_tool(
                "recall",
                {"query": "coffee", "headings": ["Coffee"]},
            )

        calls_before_noop = len(embedder.calls)
        await _call_text(server, "recall", {"query": "coffee", "limit": 5})
        # Only the query itself is embedded; cached sections are reused.
        assert len(embedder.calls) == calls_before_noop + 1

        # Human creates a separate Markdown file directly.
        (tmp_path / "container-setup.md").write_text(
            "# Container Setup\n\nPodman compose handles services.\n",
            encoding="utf-8",
        )
        infra = await _call_text(
            server,
            "recall",
            {"query": "podman", "limit": 5},
        )
        assert infra == "# Container Setup\n\nPodman compose handles services."

    asyncio.run(scenario())


def test_validation_rejects_invalid_headings_and_content(
    tmp_path: pathlib.Path,
) -> None:
    server, _ = _make_server(tmp_path)

    async def scenario() -> None:
        for args in (
            {"headings": [], "content": "text"},
            {"headings": ["1", "2", "3", "4", "5", "6", "7"], "content": "x"},
            {"headings": ["Bad # Heading"], "content": "text"},
            {"headings": ["Line1\nLine2"], "content": "text"},
            {"headings": ["Valid"], "content": "## Subheading inside body"},
            {"headings": ["Missing", "Orphan"], "content": "text"},
        ):
            with pytest.raises(mcp_exceptions.ToolError):
                await server.call_tool("remember", args)

    asyncio.run(scenario())


def test_memory_without_embedding_model_registers_no_tools() -> None:
    server = app.create_mcp(
        settings.Settings(
            gateway_base_url="http://llm.invalid/v1",
            gateway_api_key="test",
            embedding_model="",
        ),
    )

    async def scenario() -> None:
        tools = await server.list_tools()
        names = {tool.name for tool in tools}
        assert {"remember", "recall", "forget"}.isdisjoint(names)

    asyncio.run(scenario())
