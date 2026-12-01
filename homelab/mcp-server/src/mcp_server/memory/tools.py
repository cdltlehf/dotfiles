# SPDX-License-Identifier: MIT
"""Long-term memory tools backed by SQLite FTS5 and vector similarity."""

import array
import asyncio
from collections.abc import Generator
import contextlib
import dataclasses
import datetime as dt
import importlib.resources
import json
import math
import operator
import pathlib
import re
import sqlite3
from typing import Annotated, Final
import uuid

import openai
import pydantic

from mcp_server import tool

# Standard RRF smoothing constant (Cormack et al., 2009).
_RRF_K: Final[int] = 60
_TOKEN_PATTERN: Final[re.Pattern[str]] = re.compile(r"[^\w]+", re.UNICODE)

_SCHEMA_SQL: Final[str] = (
    importlib.resources
    .files("mcp_server.memory")
    .joinpath("schema.sql")
    .read_text(encoding="utf-8")
)


@dataclasses.dataclass
class MemoryStore:
    """Database path, embedding model, and write lock for memory tools."""

    database_path: pathlib.Path
    embedding_model: str = "default"
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    schema_initialized: bool = False

    @contextlib.contextmanager
    def connect(self) -> Generator[sqlite3.Connection]:
        """Open a transaction, creating the schema on first use."""
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            if not self.schema_initialized:
                connection.executescript(_SCHEMA_SQL)
                self.schema_initialized = True
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


class MemoryItem(pydantic.BaseModel):
    """Represents a stored or recalled long-term memory entry."""

    memory_id: str
    content: str
    scope: str
    tags: list[str]
    created_at: str
    expires_at: str | None = None
    score: float | None = None


class MemoryRecallResult(pydantic.BaseModel):
    """Represents the result of a long-term memory search."""

    memories: list[MemoryItem]


class MemoryForgetResult(pydantic.BaseModel):
    """Represents the result of deleting a long-term memory entry."""

    memory_id: str
    deleted: bool


def _get_utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _require_non_empty(value: str, name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} must not be empty.")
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
    escaped = [f'"{term.replace('"', '""')}"' for term in terms]
    return " OR ".join(escaped)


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


def _write_memory_row(
    connection: sqlite3.Connection,
    item: MemoryItem,
    embedding: tuple[float, ...],
    embedding_model: str,
) -> str:
    blob = _pack_vector(embedding)
    tags_json = json.dumps(item.tags, ensure_ascii=False)
    existing = connection.execute(
        "SELECT id FROM memories WHERE scope = ? AND content = ?",
        (item.scope, item.content),
    ).fetchone()
    if existing:
        memory_id = str(existing["id"])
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
        return memory_id
    connection.execute(
        "INSERT INTO memories (id, scope, content, tags_json, "
        "embedding, embedding_dim, embedding_model, created_at, "
        "expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            item.memory_id,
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
    return item.memory_id


def _upsert_memory_sync(
    store: MemoryStore,
    item: MemoryItem,
    embedding: tuple[float, ...],
    embedding_model: str,
) -> MemoryItem:
    tags_text = " ".join(item.tags)
    with store.connect() as connection:
        _purge_expired(connection, item.created_at)
        memory_id = _write_memory_row(
            connection,
            item,
            embedding,
            embedding_model,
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
) -> dict[str, int]:
    if fts_query is None:
        return {}
    sql = "SELECT memory_id FROM memories_fts WHERE memories_fts MATCH ?"
    params: list[object] = [fts_query]
    if scope is not None:
        sql += " AND scope = ?"
        params.append(scope)
    sql += " ORDER BY bm25(memories_fts)"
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
        if similarity > 0.0:
            scored.append((str(row["id"]), similarity))
    scored.sort(key=operator.itemgetter(1), reverse=True)
    return {
        memory_id: rank for rank, (memory_id, _) in enumerate(scored, start=1)
    }


def _compute_rrf_score(
    memory_id: str,
    vec_ranks: dict[str, int],
    fts_ranks: dict[str, int],
) -> float:
    vec_part = (
        1.0 / (_RRF_K + vec_ranks[memory_id]) if memory_id in vec_ranks else 0.0
    )
    fts_part = (
        1.0 / (_RRF_K + fts_ranks[memory_id]) if memory_id in fts_ranks else 0.0
    )
    return vec_part + fts_part


def _parse_memory_row(row: sqlite3.Row, score: float) -> MemoryItem:
    raw_expires = row["expires_at"]
    return MemoryItem(
        memory_id=str(row["id"]),
        content=str(row["content"]),
        scope=str(row["scope"]),
        tags=json.loads(str(row["tags_json"])),
        created_at=str(row["created_at"]),
        expires_at=str(raw_expires) if raw_expires is not None else None,
        score=round(score, 6),
    )


@dataclasses.dataclass(frozen=True)
class _RecallQuery:
    text: str
    vector: tuple[float, ...]
    scope: str | None
    limit: int


def _rank_candidates(
    rows: list[sqlite3.Row],
    fts_ranks: dict[str, int],
    query_vec: tuple[float, ...],
    limit: int,
) -> list[MemoryItem]:
    rows_by_id = {str(row["id"]): row for row in rows}
    vec_ranks = _rank_vectors(rows, query_vec)
    candidate_ids = set(vec_ranks) | (set(fts_ranks) & set(rows_by_id))
    ranked = [
        (
            score := _compute_rrf_score(memory_id, vec_ranks, fts_ranks),
            _parse_memory_row(rows_by_id[memory_id], score),
        )
        for memory_id in candidate_ids
    ]
    ranked.sort(
        key=lambda entry: (entry[0], entry[1].created_at),
        reverse=True,
    )
    return [item for _, item in ranked[:limit]]


def _recall_sync(
    store: MemoryStore,
    query: _RecallQuery,
) -> list[MemoryItem]:
    if not store.database_path.exists():
        return []
    now_iso = _get_utc_now().isoformat()
    with store.connect() as connection:
        _purge_expired(connection, now_iso)
        rows = connection.execute(
            "SELECT id, scope, content, tags_json, embedding, "
            "embedding_dim, created_at, expires_at FROM memories "
            "WHERE (expires_at IS NULL OR expires_at > ?) "
            "AND (? IS NULL OR scope = ?)",
            (now_iso, query.scope, query.scope),
        ).fetchall()
        fts_ranks = _fetch_fts_ranks(
            connection,
            _build_fts_query(query.text),
            query.scope,
        )
    return _rank_candidates(rows, fts_ranks, query.vector, query.limit)


def _forget_sync(store: MemoryStore, memory_id: str) -> bool:
    if not store.database_path.exists():
        return False
    with store.connect() as connection:
        cursor = connection.execute(
            "DELETE FROM memories WHERE id = ?",
            (memory_id,),
        )
        connection.execute(
            "DELETE FROM memories_fts WHERE memory_id = ?",
            (memory_id,),
        )
        return cursor.rowcount > 0


async def _embed_text(
    openai_client: openai.AsyncClient,
    embedding_model: str,
    text: str,
) -> tuple[float, ...]:
    model = embedding_model or "default"
    response = await openai_client.embeddings.create(
        model=model,
        input=text,
    )
    return _normalize_vector(response.data[0].embedding)


_MEMORY_CONTENT_FIELD = pydantic.Field(
    min_length=1,
    description="Fact, preference, or decision to remember.",
)
_MEMORY_SCOPE_FIELD = pydantic.Field(
    description="Memory namespace (e.g., 'global', 'private').",
)
_MEMORY_TAGS_FIELD = pydantic.Field(
    description="Optional short tags for keyword filtering.",
)
_MEMORY_TTL_DAYS_FIELD = pydantic.Field(
    gt=0,
    description="Optional retention period in days.",
)
_MEMORY_QUERY_FIELD = pydantic.Field(
    min_length=1,
    description="Natural language query or keywords to search.",
)
_MEMORY_SCOPE_FILTER_FIELD = pydantic.Field(
    description="Optional namespace filter; omit for all.",
)
_MEMORY_LIMIT_FIELD = pydantic.Field(
    ge=1,
    description="Maximum number of memories to return.",
)
_MEMORY_ID_FIELD = pydantic.Field(
    min_length=1,
    description="ID of the memory to delete.",
)


def build_tools(
    openai_client: openai.AsyncClient,
    *,
    database_path: pathlib.Path,
    embedding_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build long-term memory tools."""
    store = MemoryStore(
        database_path=database_path,
        embedding_model=embedding_model,
    )

    async def remember(
        content: Annotated[str, _MEMORY_CONTENT_FIELD],
        scope: Annotated[str, _MEMORY_SCOPE_FIELD] = "global",
        tags: Annotated[list[str] | None, _MEMORY_TAGS_FIELD] = None,
        ttl_days: Annotated[int | None, _MEMORY_TTL_DAYS_FIELD] = None,
    ) -> MemoryItem:
        """Store a long-term memory entry with vector and keyword indexing."""
        cleaned_content = _require_non_empty(content, "content")
        cleaned_scope = _require_non_empty(scope, "scope")
        cleaned_tags = _normalize_tags(tags)
        now = _get_utc_now()
        expires_at = (
            (now + dt.timedelta(days=ttl_days)).isoformat()
            if ttl_days is not None
            else None
        )
        embedding = await _embed_text(
            openai_client,
            store.embedding_model,
            cleaned_content,
        )
        item = MemoryItem(
            memory_id=uuid.uuid4().hex,
            content=cleaned_content,
            scope=cleaned_scope,
            tags=cleaned_tags,
            created_at=now.isoformat(),
            expires_at=expires_at,
        )
        async with store.lock:
            return await asyncio.to_thread(
                _upsert_memory_sync,
                store,
                item,
                embedding,
                store.embedding_model or "default",
            )

    async def recall(
        query: Annotated[str, _MEMORY_QUERY_FIELD],
        scope: Annotated[str | None, _MEMORY_SCOPE_FILTER_FIELD] = None,
        limit: Annotated[int, _MEMORY_LIMIT_FIELD] = 5,
    ) -> MemoryRecallResult:
        """Search long-term memories by semantic similarity and keywords."""
        cleaned_query = _require_non_empty(query, "query")
        cleaned_scope = (
            _require_non_empty(scope, "scope") if scope is not None else None
        )
        query_vec = await _embed_text(
            openai_client,
            store.embedding_model,
            cleaned_query,
        )
        recall_query = _RecallQuery(
            text=cleaned_query,
            vector=query_vec,
            scope=cleaned_scope,
            limit=limit,
        )
        async with store.lock:
            memories = await asyncio.to_thread(
                _recall_sync,
                store,
                recall_query,
            )
        return MemoryRecallResult(memories=memories)

    async def forget(
        memory_id: Annotated[str, _MEMORY_ID_FIELD],
    ) -> MemoryForgetResult:
        """Delete a stored long-term memory entry by its ID."""
        cleaned_id = _require_non_empty(memory_id, "memory_id")
        async with store.lock:
            deleted = await asyncio.to_thread(
                _forget_sync,
                store,
                cleaned_id,
            )
        return MemoryForgetResult(memory_id=cleaned_id, deleted=deleted)

    return (remember, recall, forget)
