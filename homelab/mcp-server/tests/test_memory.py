# SPDX-License-Identifier: MIT
"""Tests for long-term memory MCP tools."""

import asyncio
import datetime as dt
import pathlib
import sqlite3
import types

from mcp_server import memory
from mcp_server import state as server_state


class _FakeEmbeddings:
    def __init__(self, mapping: dict[str, list[float]]) -> None:
        self._mapping = mapping

    async def create(
        self,
        *,
        model: str,
        input: str,  # ruff: ignore[builtin-argument-shadowing]
    ) -> types.SimpleNamespace:
        del model
        vector = self._mapping.get(input)
        if vector is None:
            lowered = input.lower()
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
    enable_memory: bool = True,
    embeddings: dict[str, list[float]] | None = None,
) -> server_state.AppServer:
    fake_openai = types.SimpleNamespace(
        embeddings=_FakeEmbeddings(embeddings or {}),
    )
    server = server_state.AppServer("test-memory")
    server.state = types.SimpleNamespace(
        openai_client=fake_openai,
        memory=server_state.MemoryStore(
            database_path=tmp_path / "memory.db",
            embedding_model="embeddinggemma-2-UD-Q4_K_XL",
        ),
    )
    memory.register(server, enable_memory=enable_memory)
    return server


async def _call_tool(
    server: server_state.AppServer,
    name: str,
    arguments: dict[str, object],
) -> dict[str, object]:
    result = await server.call_tool(name, arguments)
    assert result.structured_content is not None
    return result.structured_content


def test_remember_recall_and_forget(tmp_path: pathlib.Path) -> None:
    server = _make_server(tmp_path)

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
    server = _make_server(tmp_path)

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
    server = _make_server(tmp_path)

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
        with sqlite3.connect(server.state.memory.database_path) as connection:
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


def test_disabled_memory_registers_no_tools(tmp_path: pathlib.Path) -> None:
    server = _make_server(tmp_path, enable_memory=False)

    async def scenario() -> None:
        tools = await server.list_tools()
        assert {tool.name for tool in tools} == set()

    asyncio.run(scenario())
