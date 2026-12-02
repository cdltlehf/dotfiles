# SPDX-License-Identifier: MIT
"""In-memory and SQLite-backed conversation history stores."""

import collections
from collections.abc import Generator, Mapping, Sequence
import contextlib
import json
import pathlib
import sqlite3
import threading
import time
from typing import Protocol

type MessageRecord = dict[str, object]

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS histories (
    agent_name TEXT NOT NULL,
    context_id TEXT NOT NULL,
    messages_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (agent_name, context_id)
);
CREATE INDEX IF NOT EXISTS idx_histories_agent_updated
    ON histories (agent_name, updated_at);
"""


class HistoryStore(Protocol):
    """Stores per-agent conversation histories keyed by ``context_id``."""

    def load(self, agent_name: str, context_id: str) -> list[MessageRecord]:
        """Return the saved messages for ``context_id``, or an empty list."""
        ...

    def save(
        self,
        agent_name: str,
        context_id: str,
        messages: Sequence[Mapping[str, object]],
    ) -> None:
        """Persist ``messages`` and evict the agent's oldest contexts."""
        ...


class InMemoryHistoryStore:
    """In-memory history store that keeps each agent's recent contexts."""

    def __init__(self, max_contexts: int) -> None:
        """Initialize a store that keeps ``max_contexts`` per agent."""
        self._max_contexts = max_contexts
        self._histories: collections.OrderedDict[
            tuple[str, str],
            list[MessageRecord],
        ] = collections.OrderedDict()

    def load(self, agent_name: str, context_id: str) -> list[MessageRecord]:
        """Return a copy of the stored messages for ``context_id``."""
        return list(self._histories.get((agent_name, context_id), ()))

    def save(
        self,
        agent_name: str,
        context_id: str,
        messages: Sequence[Mapping[str, object]],
    ) -> None:
        """Store ``messages`` and evict the agent's oldest contexts."""
        key = (agent_name, context_id)
        self._histories[key] = [dict(message) for message in messages]
        self._histories.move_to_end(key)
        agent_keys = [k for k in self._histories if k[0] == agent_name]
        for stale_key in agent_keys[: -self._max_contexts]:
            del self._histories[stale_key]


class SqliteHistoryStore:
    """SQLite-backed conversation history store."""

    def __init__(self, database_path: pathlib.Path, max_contexts: int) -> None:
        """Initialize the SQLite store at ``database_path``."""
        self._database_path = database_path
        self._max_contexts = max_contexts
        self._schema_initialized = False
        self._lock = threading.Lock()

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        if not self._schema_initialized:
            connection.execute("PRAGMA journal_mode=WAL;")
            connection.executescript(_SCHEMA_SQL)
            self._schema_initialized = True

    @contextlib.contextmanager
    def _connect(self) -> Generator[sqlite3.Connection]:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._database_path)
        try:
            self._ensure_schema(connection)
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def load(self, agent_name: str, context_id: str) -> list[MessageRecord]:
        """Load the stored messages for ``context_id`` from SQLite."""
        with self._lock:
            if not self._database_path.exists():
                return []
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT messages_json FROM histories "
                    "WHERE agent_name = ? AND context_id = ?",
                    (agent_name, context_id),
                ).fetchone()
        if row is None:
            return []
        loaded = json.loads(str(row[0]))
        return loaded if isinstance(loaded, list) else []

    def save(
        self,
        agent_name: str,
        context_id: str,
        messages: Sequence[Mapping[str, object]],
    ) -> None:
        """Upsert ``messages`` and prune oldest contexts beyond the cap."""
        payload = json.dumps(list(messages), ensure_ascii=False)
        now = time.time()
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO histories "
                "(agent_name, context_id, messages_json, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(agent_name, context_id) DO UPDATE SET "
                "messages_json = excluded.messages_json, "
                "updated_at = excluded.updated_at",
                (agent_name, context_id, payload, now),
            )
            rows = connection.execute(
                "SELECT context_id FROM histories "
                "WHERE agent_name = ? ORDER BY updated_at ASC",
                (agent_name,),
            ).fetchall()
            excess = len(rows) - self._max_contexts
            if excess > 0:
                stale_keys = [
                    (agent_name, str(row[0])) for row in rows[:excess]
                ]
                connection.executemany(
                    "DELETE FROM histories "
                    "WHERE agent_name = ? AND context_id = ?",
                    stale_keys,
                )
