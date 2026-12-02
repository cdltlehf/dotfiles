# SPDX-License-Identifier: MIT
"""Tests for long-term memory MCP tools."""

import asyncio
import pathlib
import types

from mcp.server import mcpserver
from mcp.server.mcpserver import exceptions as mcp_exceptions
import pytest

from mcp_server import app
from mcp_server import memory


class _FakeEmbeddings:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def create(
        self,
        *,
        model: str,
        **kwargs: object,
    ) -> types.SimpleNamespace:
        del model
        text = str(kwargs["input"])
        self.calls.append(text)
        lowered = text.lower()
        if "coffee" in lowered or "espresso" in lowered:
            vector = [1.0, 0.0, 0.0, 0.0]
        elif "podman" in lowered or "container" in lowered:
            vector = [0.0, 1.0, 0.0, 0.0]
        else:
            vector = [0.0, 0.0, 1.0, 0.0]
        return types.SimpleNamespace(
            data=[types.SimpleNamespace(embedding=vector)],
        )


def _make_server(
    tmp_path: pathlib.Path,
) -> tuple[mcpserver.MCPServer[object], _FakeEmbeddings]:
    embedder = _FakeEmbeddings()
    fake_openai = types.SimpleNamespace(embeddings=embedder)
    server = mcpserver.MCPServer("test-memory")
    for tool in memory.build_tools(
        fake_openai,
        database_path=tmp_path / "memory.db",
        embedding_model="embeddinggemma-2-UD-Q4_K_XL",
    ):
        server.add_tool(tool)
    return server, embedder


async def _call_tool(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, object],
) -> dict[str, object]:
    result = await server.call_tool(name, arguments)
    assert result.structured_content is not None
    return result.structured_content


def test_remember_recall_and_forget(tmp_path: pathlib.Path) -> None:
    server, _ = _make_server(tmp_path)

    async def scenario() -> None:
        saved = await _call_tool(
            server,
            "remember",
            {
                "heading": "Coffee Preference",
                "content": "User prefers iced espresso in the morning.",
            },
        )
        assert saved["headings"] == ["Coffee Preference"]
        saved_id = str(saved["memory_id"])

        await _call_tool(
            server,
            "remember",
            {
                "heading": "Homelab Infra",
                "content": "Homelab runs on Podman with libkrun.",
            },
        )

        memories_md = (tmp_path / "memories.md").read_text(encoding="utf-8")
        assert memories_md.startswith("# Memory\n")
        assert (
            "## Coffee Preference\n\nUser prefers iced espresso" in memories_md
        )
        assert (tmp_path / "index.db").is_file()

        recalled = await _call_tool(
            server,
            "recall",
            {"query": "espresso preference", "limit": 5},
        )
        memories = recalled["memories"]
        assert isinstance(memories, list)
        assert len(memories) == 1
        assert memories[0]["memory_id"] == saved_id

        forgotten = await _call_tool(
            server,
            "forget",
            {"memory_id": saved_id},
        )
        assert forgotten["deleted"] is True

        forgotten_again = await _call_tool(
            server,
            "forget",
            {"memory_id": saved_id},
        )
        assert forgotten_again["deleted"] is False

        after_forget = await _call_tool(
            server,
            "recall",
            {"query": "espresso", "limit": 5},
        )
        assert after_forget["memories"] == []

    asyncio.run(scenario())


def test_nested_headings_subheadings_and_manual_edit(
    tmp_path: pathlib.Path,
) -> None:
    server, embedder = _make_server(tmp_path)

    async def scenario() -> None:
        await _call_tool(
            server,
            "remember",
            {
                "heading": "Coffee",
                "content": "General coffee notes.",
            },
        )
        await _call_tool(
            server,
            "remember",
            {
                "heading": "Espresso",
                "content": "Iced espresso only.",
                "parent": "Coffee",
            },
        )

        recalled = await _call_tool(
            server,
            "recall",
            {"query": "coffee", "limit": 5},
        )
        memories = recalled["memories"]
        assert isinstance(memories, list)
        by_headings = {tuple(m["headings"]): m for m in memories}
        assert by_headings["Coffee",]["subheadings"] == ["Espresso"]
        assert by_headings["Coffee", "Espresso"]["subheadings"] == []

        calls_before_noop = len(embedder.calls)
        await _call_tool(server, "recall", {"query": "coffee", "limit": 5})
        # Only the query itself is embedded; cached sections are reused.
        assert len(embedder.calls) == calls_before_noop + 1

        # Human edits memories.md directly to add a section.
        md_path = tmp_path / "memories.md"
        md_path.write_text(
            md_path.read_text(encoding="utf-8")
            + "\n## Container Setup\n\nPodman compose handles services.\n",
            encoding="utf-8",
        )
        infra = await _call_tool(
            server,
            "recall",
            {"query": "podman", "limit": 5},
        )
        infra_memories = infra["memories"]
        assert isinstance(infra_memories, list)
        assert infra_memories[0]["headings"] == ["Container Setup"]

    asyncio.run(scenario())


def test_validation_rejects_invalid_heading_content_and_parent(
    tmp_path: pathlib.Path,
) -> None:
    server, _ = _make_server(tmp_path)

    async def scenario() -> None:
        for args in (
            {"heading": "Bad # Heading", "content": "text"},
            {"heading": "Line1\nLine2", "content": "text"},
            {"heading": "Valid", "content": "## Subheading inside body"},
            {"heading": "Orphan", "content": "text", "parent": "Missing"},
        ):
            with pytest.raises(mcp_exceptions.ToolError):
                await server.call_tool("remember", args)

    asyncio.run(scenario())


def test_disabled_memory_registers_no_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_GATEWAY_BASE_URL", "http://llm.invalid/v1")
    monkeypatch.setenv("MCP_GATEWAY_API_KEY", "test")
    monkeypatch.setenv("MCP_ENABLE_SPEECH", "0")
    monkeypatch.setenv("MCP_ENABLE_MEMORY", "0")
    server = app.create_mcp()

    async def scenario() -> None:
        tools = await server.list_tools()
        names = {tool.name for tool in tools}
        assert {"remember", "recall", "forget"}.isdisjoint(names)

    asyncio.run(scenario())
