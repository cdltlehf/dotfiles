# SPDX-License-Identifier: MIT
"""Long-term memory tools backed by SQLite FTS5 and vector similarity."""

import array
import asyncio
from collections.abc import Generator
import contextlib
import datetime as dt
import json
import math
import operator
import pathlib
import re
import sqlite3
from typing import Annotated, Final
import uuid

import pydantic

from mcp_server import models

_MAX_CONTENT_CHARS: Final[int] = 6000
_MIN_VECTOR_SCORE: Final[float] = 0.20
_RRF_K: Final[int] = 60
_SCOPE_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[a-zA-Z0-9:_-]{1,64}$")
_TOKEN_PATTERN: Final[re.Pattern[str]] = re.compile(r"[^\w]+", re.UNICODE)
_SECRET_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]+ PRIVATE KEY-----"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{20,}\b", re.IGNORECASE),
)

_SCHEMA_SQL: Final[str] = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    content TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    embedding BLOB NOT NULL,
    embedding_dim INTEGER NOT NULL,
    embedding_model TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope);
CREATE INDEX IF NOT EXISTS idx_memories_expires_at ON memories(expires_at);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    memory_id UNINDEXED,
    scope UNINDEXED,
    content,
    tags,
    tokenize='unicode61'
);
"""


def _now_utc() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _validate_scope(scope: str) -> str:
    cleaned = scope.strip()
    if not _SCOPE_PATTERN.fullmatch(cleaned):
        raise ValueError(
            "scope must be 1-64 characters matching [a-zA-Z0-9:_-].",
        )
    return cleaned


def _validate_content(content: str) -> str:
    cleaned = content.strip()
    if not cleaned:
        raise ValueError("content must not be empty.")
    if len(cleaned) > _MAX_CONTENT_CHARS:
        raise ValueError(
            f"content must be at most {_MAX_CONTENT_CHARS} characters.",
        )
    for pattern in _SECRET_PATTERNS:
        if pattern.search(cleaned):
            raise ValueError(
                "Refusing to store potential secret or credential.",
            )
    return cleaned


def _normalize_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in tags:
        cleaned = raw.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            normalized.append(cleaned)
    return normalized


def _normalize_vector(values: list[float]) -> tuple[float, ...]:
    if not values:
        raise ValueError("Embedding response returned an empty vector.")
    norm = math.sqrt(math.sumprod(values, values))
    if norm <= 0.0:
        raise ValueError("Embedding response returned a zero-norm vector.")
    return tuple(value / norm for value in values)


def _pack_vector(vector: tuple[float, ...]) -> bytes:
    return array.array("f", vector).tobytes()


def _build_fts_query(query: str) -> str | None:
    terms = [
        term for term in _TOKEN_PATTERN.split(query.strip()) if len(term) >= 1
    ]
    if not terms:
        return None
    escaped = [f'"{term.replace('"', '""')}"' for term in terms[:12]]
    return " OR ".join(escaped)


@contextlib.contextmanager
def _open_database(
    database_path: pathlib.Path,
) -> Generator[sqlite3.Connection]:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(_SCHEMA_SQL)
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _purge_expired(connection: sqlite3.Connection, now_iso: str) -> None:
    expired_ids = [
        (str(row["id"]),)
        for row in connection.execute(
            "SELECT id FROM memories "
            "WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (now_iso,),
        )
    ]
    if not expired_ids:
        return
    connection.executemany("DELETE FROM memories WHERE id = ?", expired_ids)
    connection.executemany(
        "DELETE FROM memories_fts WHERE memory_id = ?",
        expired_ids,
    )


def _upsert_memory_sync(
    database_path: pathlib.Path,
    item: models.MemoryItem,
    embedding: tuple[float, ...],
    embedding_model: str,
) -> models.MemoryItem:
    blob = _pack_vector(embedding)
    tags_json = json.dumps(item.tags, ensure_ascii=False)
    tags_text = " ".join(item.tags)
    with _open_database(database_path) as connection:
        _purge_expired(connection, item.created_at)
        existing = connection.execute(
            "SELECT id FROM memories WHERE scope = ? AND content = ?",
            (item.scope, item.content),
        ).fetchone()
        memory_id = str(existing["id"]) if existing else item.memory_id
        if existing:
            connection.execute(
                "UPDATE memories SET tags_json = ?, embedding = ?, "
                "embedding_dim = ?, embedding_model = ?, created_at = ?, "
                "expires_at = ? WHERE id = ?",
                (
                    tags_json,
                    blob,
                    len(embedding),
                    embedding_model,
                    item.created_at,
                    item.expires_at,
                    memory_id,
                ),
            )
            connection.execute(
                "DELETE FROM memories_fts WHERE memory_id = ?",
                (memory_id,),
            )
        else:
            connection.execute(
                "INSERT INTO memories (id, scope, content, tags_json, "
                "embedding, embedding_dim, embedding_model, created_at, "
                "expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    memory_id,
                    item.scope,
                    item.content,
                    tags_json,
                    blob,
                    len(embedding),
                    embedding_model,
                    item.created_at,
                    item.expires_at,
                ),
            )
        connection.execute(
            "INSERT INTO memories_fts (memory_id, scope, content, tags) "
            "VALUES (?, ?, ?, ?)",
            (memory_id, item.scope, item.content, tags_text),
        )
    return item.model_copy(update={"memory_id": memory_id})


def _fetch_fts_ranks(
    connection: sqlite3.Connection,
    fts_query: str | None,
    scope: str | None,
    limit: int,
) -> dict[str, int]:
    if fts_query is None:
        return {}
    sql = "SELECT memory_id FROM memories_fts WHERE memories_fts MATCH ?"
    params: list[object] = [fts_query]
    if scope is not None:
        sql += " AND scope = ?"
        params.append(scope)
    sql += " ORDER BY bm25(memories_fts) LIMIT ?"
    params.append(max(limit * 4, 20))
    return {
        str(row["memory_id"]): rank
        for rank, row in enumerate(connection.execute(sql, params), start=1)
    }


def _rank_vectors(
    rows: list[sqlite3.Row],
    query_vec: tuple[float, ...],
) -> dict[str, int]:
    query_dim = len(query_vec)
    scored: list[tuple[str, float]] = []
    for row in rows:
        if int(row["embedding_dim"]) != query_dim:
            continue
        vec = memoryview(row["embedding"]).cast("f")
        similarity = math.sumprod(query_vec, vec)
        if similarity >= _MIN_VECTOR_SCORE:
            scored.append((str(row["id"]), similarity))
    scored.sort(key=operator.itemgetter(1), reverse=True)
    return {
        memory_id: rank for rank, (memory_id, _) in enumerate(scored, start=1)
    }


def _recall_sync(
    database_path: pathlib.Path,
    query_text: str,
    query_vec: tuple[float, ...],
    scope: str | None,
    limit: int,
) -> list[models.MemoryItem]:
    if not database_path.exists():
        return []
    now_iso = _now_utc().isoformat()
    with _open_database(database_path) as connection:
        _purge_expired(connection, now_iso)
        if scope is None:
            rows = connection.execute(
                "SELECT id, scope, content, tags_json, embedding, "
                "embedding_dim, created_at, expires_at FROM memories "
                "WHERE expires_at IS NULL OR expires_at > ?",
                (now_iso,),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT id, scope, content, tags_json, embedding, "
                "embedding_dim, created_at, expires_at FROM memories "
                "WHERE (expires_at IS NULL OR expires_at > ?) AND scope = ?",
                (now_iso, scope),
            ).fetchall()
        fts_ranks = _fetch_fts_ranks(
            connection,
            _build_fts_query(query_text),
            scope,
            limit,
        )

    rows_by_id = {str(row["id"]): row for row in rows}
    vec_ranks = _rank_vectors(rows, query_vec)
    candidate_ids = set(vec_ranks) | (set(fts_ranks) & set(rows_by_id))
    ranked: list[tuple[float, models.MemoryItem]] = []
    for memory_id in candidate_ids:
        score = (
            1.0 / (_RRF_K + vec_ranks[memory_id])
            if memory_id in vec_ranks
            else 0.0
        ) + (
            1.0 / (_RRF_K + fts_ranks[memory_id])
            if memory_id in fts_ranks
            else 0.0
        )
        row = rows_by_id[memory_id]
        ranked.append((
            score,
            models.MemoryItem(
                memory_id=memory_id,
                content=str(row["content"]),
                scope=str(row["scope"]),
                tags=json.loads(str(row["tags_json"])),
                created_at=str(row["created_at"]),
                expires_at=(
                    str(row["expires_at"])
                    if row["expires_at"] is not None
                    else None
                ),
                score=round(score, 6),
            ),
        ))
    ranked.sort(
        key=lambda entry: (entry[0], entry[1].created_at),
        reverse=True,
    )
    return [item for _, item in ranked[:limit]]


def _forget_sync(database_path: pathlib.Path, memory_id: str) -> bool:
    if not database_path.exists():
        return False
    with _open_database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM memories WHERE id = ?",
            (memory_id,),
        )
        connection.execute(
            "DELETE FROM memories_fts WHERE memory_id = ?",
            (memory_id,),
        )
        return cursor.rowcount > 0


async def _embed_text(state: models.AppState, text: str) -> tuple[float, ...]:
    model = state.embedding_model or "default"
    response = await state.openai_client.embeddings.create(
        model=model,
        input=text,
    )
    return _normalize_vector(response.data[0].embedding)


def register(mcp: models.AppServer, *, enable_memory: bool = True) -> None:
    """Register long-term memory tools on the MCP server."""
    if not enable_memory:
        return

    @mcp.tool()
    async def remember(
        content: Annotated[
            str,
            pydantic.Field(
                min_length=1,
                max_length=_MAX_CONTENT_CHARS,
                description="Fact, preference, or decision to remember.",
            ),
        ],
        scope: Annotated[
            str,
            pydantic.Field(
                default="global",
                description=(
                    "Memory namespace (e.g. 'global', 'agent:kairos', "
                    "'private')."
                ),
            ),
        ] = "global",
        tags: Annotated[
            list[str] | None,
            pydantic.Field(
                default=None,
                description="Optional short tags for keyword filtering.",
            ),
        ] = None,
        ttl_days: Annotated[
            int | None,
            pydantic.Field(
                default=None,
                gt=0,
                le=3650,
                description="Optional retention period in days.",
            ),
        ] = None,
    ) -> models.MemoryItem:
        """Store a long-term memory entry with vector and keyword indexing."""
        cleaned_content = _validate_content(content)
        cleaned_scope = _validate_scope(scope)
        cleaned_tags = _normalize_tags(tags)
        now = _now_utc()
        expires_at = (
            (now + dt.timedelta(days=ttl_days)).isoformat()
            if ttl_days is not None
            else None
        )
        embedding = await _embed_text(mcp.state, cleaned_content)
        item = models.MemoryItem(
            memory_id=uuid.uuid4().hex,
            content=cleaned_content,
            scope=cleaned_scope,
            tags=cleaned_tags,
            created_at=now.isoformat(),
            expires_at=expires_at,
        )
        async with mcp.state.memory_lock:
            return await asyncio.to_thread(
                _upsert_memory_sync,
                mcp.state.memory_database_path,
                item,
                embedding,
                mcp.state.embedding_model or "default",
            )

    @mcp.tool()
    async def recall(
        query: Annotated[
            str,
            pydantic.Field(
                min_length=1,
                max_length=_MAX_CONTENT_CHARS,
                description="Natural language query or keywords to search.",
            ),
        ],
        scope: Annotated[
            str | None,
            pydantic.Field(
                default=None,
                description="Optional namespace filter; omit for all scopes.",
            ),
        ] = None,
        limit: Annotated[
            int,
            pydantic.Field(
                default=5,
                ge=1,
                le=20,
                description="Maximum number of memories to return.",
            ),
        ] = 5,
    ) -> models.MemoryRecallResult:
        """Search long-term memories by semantic similarity and keywords."""
        cleaned_query = query.strip()
        if not cleaned_query:
            raise ValueError("query must not be empty.")
        cleaned_scope = _validate_scope(scope) if scope is not None else None
        query_vec = await _embed_text(mcp.state, cleaned_query)
        async with mcp.state.memory_lock:
            memories = await asyncio.to_thread(
                _recall_sync,
                mcp.state.memory_database_path,
                cleaned_query,
                query_vec,
                cleaned_scope,
                limit,
            )
        return models.MemoryRecallResult(memories=memories)

    @mcp.tool()
    async def forget(
        memory_id: Annotated[
            str,
            pydantic.Field(
                min_length=1,
                description="ID of the memory entry to delete.",
            ),
        ],
    ) -> models.MemoryForgetResult:
        """Delete a stored long-term memory entry by its ID."""
        cleaned_id = memory_id.strip()
        if not cleaned_id:
            raise ValueError("memory_id must not be empty.")
        async with mcp.state.memory_lock:
            deleted = await asyncio.to_thread(
                _forget_sync,
                mcp.state.memory_database_path,
                cleaned_id,
            )
        return models.MemoryForgetResult(memory_id=cleaned_id, deleted=deleted)
