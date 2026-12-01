# SPDX-License-Identifier: MIT
"""Tests for long-term memory MCP tools."""

import asyncio
import datetime as dt
import pathlib
import sqlite3
import types

from mcp.server import mcpserver
import pytest

from mcp_server import app
from mcp_server import memory


class _FakeEmbeddings:
    def __init__(self, mapping: dict[str, list[float]]) -> None:
        self._mapping = mapping

    async def create(
        self,
        *,
        model: str,
        **kwargs: object,
    ) -> types.SimpleNamespace:
        del model
        text = str(kwargs["input"])
        vector = self._mapping.get(text)
        if vector is None:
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
    *,
    embeddings: dict[str, list[float]] | None = None,
) -> tuple[mcpserver.MCPServer[object], pathlib.Path]:
    fake_openai = types.SimpleNamespace(
        embeddings=_FakeEmbeddings(embeddings or {}),
    )
    server = mcpserver.MCPServer("test-memory")
    database_path = tmp_path / "memory.db"
    for tool in memory.build_tools(
        fake_openai,
        database_path=database_path,
        embedding_model="embeddinggemma-2-UD-Q4_K_XL",
    ):
        server.add_tool(tool)
    return server, database_path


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
                "content": "User prefers iced espresso in the morning.",
                "scope": "global",
                "tags": ["coffee", "preference"],
            },
        )
        assert saved["scope"] == "global"
        assert saved["tags"] == ["coffee", "preference"]
        saved_id = str(saved["memory_id"])

        await _call_tool(
            server,
            "remember",
            {
                "content": "Homelab runs on Podman with libkrun.",
                "scope": "global",
                "tags": ["infra"],
            },
        )

        recalled = await _call_tool(
            server,
            "recall",
            {"query": "espresso preference", "limit": 5},
        )
        memories = recalled["memories"]
        assert isinstance(memories, list)
        assert len(memories) >= 1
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
        after_memories = after_forget["memories"]
        assert isinstance(after_memories, list)
        assert all(item["memory_id"] != saved_id for item in after_memories)

    asyncio.run(scenario())


def test_scope_isolation_and_deduplication(tmp_path: pathlib.Path) -> None:
    server, _ = _make_server(tmp_path)

    async def scenario() -> None:
        first = await _call_tool(
            server,
            "remember",
            {
                "content": "Secret project codename is Moonshot.",
                "scope": "private",
            },
        )
        second = await _call_tool(
            server,
            "remember",
            {
                "content": "Secret project codename is Moonshot.",
                "scope": "private",
                "tags": ["codename"],
            },
        )
        assert first["memory_id"] == second["memory_id"]
        assert second["tags"] == ["codename"]

        public_search = await _call_tool(
            server,
            "recall",
            {"query": "Moonshot", "scope": "global"},
        )
        assert public_search["memories"] == []

        private_search = await _call_tool(
            server,
            "recall",
            {"query": "Moonshot", "scope": "private"},
        )
        private_memories = private_search["memories"]
        assert isinstance(private_memories, list)
        assert len(private_memories) == 1

    asyncio.run(scenario())


def test_expired_memories_are_excluded(tmp_path: pathlib.Path) -> None:
    server, database_path = _make_server(tmp_path)

    async def scenario() -> None:
        saved = await _call_tool(
            server,
            "remember",
            {
                "content": "Temporary coffee note.",
                "ttl_days": 1,
            },
        )
        assert saved["expires_at"] is not None

        past = (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)).isoformat()
        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "UPDATE memories SET expires_at = ? WHERE id = ?",
                (past, str(saved["memory_id"])),
            )

        recalled = await _call_tool(
            server,
            "recall",
            {"query": "coffee"},
        )
        assert recalled["memories"] == []

    asyncio.run(scenario())


def test_disabled_memory_registers_no_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_GATEWAY_BASE_URL", "http://llm.invalid/v1")
    monkeypatch.setenv("MCP_GATEWAY_API_KEY", "test")
    monkeypatch.setenv("MCP_ENABLE_MEMORY", "0")
    server = app.create_mcp()

    async def scenario() -> None:
        tools = await server.list_tools()
        names = {tool.name for tool in tools}
        assert {"remember", "recall", "forget"}.isdisjoint(names)

    asyncio.run(scenario())
