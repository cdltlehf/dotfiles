# SPDX-License-Identifier: MIT
"""SQLite-backed conversation history store."""

from collections.abc import Generator
import contextlib
import pathlib
import sqlite3
import threading
import time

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


class HistoryStore:
    """Stores each agent's recent conversation histories in SQLite."""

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

    def load(self, agent_name: str, context_id: str) -> str | None:
        """Return the stored messages JSON for ``context_id``, if any."""
        with self._lock:
            if not self._database_path.exists():
                return None
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT messages_json FROM histories "
                    "WHERE agent_name = ? AND context_id = ?",
                    (agent_name, context_id),
                ).fetchone()
        return None if row is None else str(row[0])

    def save(
        self,
        agent_name: str,
        context_id: str,
        messages_json: str,
    ) -> None:
        """Upsert ``messages_json`` and prune oldest contexts beyond the cap."""
        now = time.time()
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO histories "
                "(agent_name, context_id, messages_json, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(agent_name, context_id) DO UPDATE SET "
                "messages_json = excluded.messages_json, "
                "updated_at = excluded.updated_at",
                (agent_name, context_id, messages_json, now),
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
