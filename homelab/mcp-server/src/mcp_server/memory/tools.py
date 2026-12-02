# SPDX-License-Identifier: MIT
"""Long-term memory tools backed by Markdown and a SQLite embedding cache."""

import array
import asyncio
from collections.abc import Generator
import contextlib
import dataclasses
import hashlib
import importlib.resources
import json
import math
import pathlib
import re
import sqlite3
from typing import Annotated, Final

from mcp.server.mcpserver import exceptions as mcp_exceptions
import openai
import pydantic

from mcp_server import tool

_MEMORIES_FILENAME: Final[str] = "memories.md"
_INDEX_FILENAME: Final[str] = "index.db"
_ROOT_HEADING: Final[str] = "# Memory"
_MEMORY_ID_LEN: Final[int] = 12
_MAX_HEADING_LEVEL: Final[int] = 6
_HEADING_RE: Final[re.Pattern[str]] = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE: Final[re.Pattern[str]] = re.compile(r"^\s*(```|~~~)")

_SCHEMA_SQL: Final[str] = (
    importlib.resources
    .files("mcp_server.memory")
    .joinpath("schema.sql")
    .read_text(encoding="utf-8")
)


@dataclasses.dataclass
class MemoryStore:
    """Markdown path, index DB path, embedding model, and lock."""

    memory_dir: pathlib.Path
    embedding_model: str = "default"
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    schema_initialized: bool = False

    @property
    def memories_path(self) -> pathlib.Path:
        """Path to the Markdown memories file."""
        return self.memory_dir / _MEMORIES_FILENAME

    @property
    def index_path(self) -> pathlib.Path:
        """Path to the SQLite embedding cache."""
        return self.memory_dir / _INDEX_FILENAME

    @contextlib.contextmanager
    def connect(self) -> Generator[sqlite3.Connection]:
        """Open a transaction on index.db, creating the schema on first use."""
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.index_path)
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


@dataclasses.dataclass(frozen=True)
class _ParsedSection:
    headings: tuple[str, ...]
    level: int
    content: str
    content_hash: str
    start_line: int
    subtree_end_line: int

    @property
    def headings_json(self) -> str:
        return json.dumps(list(self.headings), ensure_ascii=False)

    @property
    def memory_id(self) -> str:
        return self.content_hash[:_MEMORY_ID_LEN]

    @property
    def embedding_text(self) -> str:
        path = " > ".join(self.headings)
        return f"{path}\n\n{self.content}" if self.content else path


class MemoryItem(pydantic.BaseModel):
    """Represents a stored or recalled long-term memory section."""

    memory_id: str
    headings: list[str]
    content: str
    subheadings: list[str] = pydantic.Field(default_factory=list)
    score: float | None = None


class MemoryRecallResult(pydantic.BaseModel):
    """Represents the result of a long-term memory search."""

    memories: list[MemoryItem]


class MemoryForgetResult(pydantic.BaseModel):
    """Represents the result of deleting a long-term memory section."""

    memory_id: str
    deleted: bool


def _require_non_empty(value: str, name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise mcp_exceptions.ToolError(f"{name} must not be empty.")
    return cleaned


def _validate_heading(value: str, name: str) -> str:
    cleaned = _require_non_empty(value, name)
    if "#" in cleaned or "\n" in cleaned or "\r" in cleaned:
        raise mcp_exceptions.ToolError(
            f"{name} must be a single line without '#' characters.",
        )
    return cleaned


def _validate_content(value: str) -> str:
    cleaned = _require_non_empty(value, "content")
    in_fence = False
    fence_char = ""
    for line in cleaned.splitlines():
        if fence := _FENCE_RE.match(line):
            marker = fence.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_char = marker
            elif marker == fence_char:
                in_fence = False
            continue
        if not in_fence and _HEADING_RE.match(line):
            raise mcp_exceptions.ToolError(
                "content must not contain Markdown headings outside code blocks.",
            )
    return cleaned


def _normalize_vector(values: list[float]) -> tuple[float, ...]:
    norm = math.sqrt(math.sumprod(values, values))
    if norm <= 0.0:
        raise ValueError("Embedding vector has zero norm.")
    return tuple(value / norm for value in values)


def _pack_vector(vector: tuple[float, ...]) -> bytes:
    return array.array("f", vector).tobytes()


def _hash_section(headings: tuple[str, ...], content: str) -> str:
    payload = "\n".join([*headings, content])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _collect_raw_headers(lines: list[str]) -> list[tuple[int, int, str]]:
    raw_headers: list[tuple[int, int, str]] = []
    in_fence = False
    fence_char = ""
    for index, line in enumerate(lines):
        if fence := _FENCE_RE.match(line):
            marker = fence.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_char = marker
            elif marker == fence_char:
                in_fence = False
            continue
        if in_fence:
            continue
        if match := _HEADING_RE.match(line):
            level = len(match.group(1))
            title = match.group(2).strip()
            if level == 1 and title == "Memory":
                continue
            raw_headers.append((index, level, title))
    return raw_headers


def _parse_sections(text: str) -> list[_ParsedSection]:
    lines = text.splitlines()
    raw_headers = _collect_raw_headers(lines)
    sections: list[_ParsedSection] = []
    stack: list[tuple[int, str]] = []
    for pos, (start_line, level, title) in enumerate(raw_headers):
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        headings = tuple(item[1] for item in stack)

        body_end = (
            raw_headers[pos + 1][0]
            if pos + 1 < len(raw_headers)
            else len(lines)
        )
        content = "\n".join(lines[start_line + 1 : body_end]).strip()
        subtree_end = next(
            (
                next_line
                for next_line, next_level, _ in raw_headers[pos + 1 :]
                if next_level <= level
            ),
            len(lines),
        )
        sections.append(
            _ParsedSection(
                headings=headings,
                level=level,
                content=content,
                content_hash=_hash_section(headings, content),
                start_line=start_line,
                subtree_end_line=subtree_end,
            ),
        )
    return sections


def _subheadings_map(
    sections: list[_ParsedSection],
) -> dict[tuple[str, ...], list[str]]:
    children: dict[tuple[str, ...], list[str]] = {}
    for section in sections:
        if len(section.headings) <= 1:
            continue
        parent = section.headings[:-1]
        bucket = children.setdefault(parent, [])
        if section.headings[-1] not in bucket:
            bucket.append(section.headings[-1])
    return children


def _read_memories_text(store: MemoryStore) -> str:
    if not store.memories_path.is_file():
        return ""
    return store.memories_path.read_text(encoding="utf-8")


def _write_memories_text(store: MemoryStore, text: str) -> None:
    store.memory_dir.mkdir(parents=True, exist_ok=True)
    normalized = text.strip()
    store.memories_path.write_text(
        f"{normalized}\n" if normalized else "",
        encoding="utf-8",
    )


def _find_parent_section(
    sections: list[_ParsedSection],
    parent: str,
) -> _ParsedSection:
    matches = [
        section
        for section in sections
        if section.headings[-1] == parent
        or " > ".join(section.headings) == parent
    ]
    if not matches:
        raise mcp_exceptions.ToolError(f"Parent heading {parent!r} not found.")
    if len(matches) > 1:
        raise mcp_exceptions.ToolError(
            f"Parent heading {parent!r} is ambiguous; pass full 'A > B' path.",
        )
    target = matches[0]
    if target.level >= _MAX_HEADING_LEVEL:
        raise mcp_exceptions.ToolError(
            "Cannot nest a heading deeper than level 6.",
        )
    return target


def _insert_section(
    existing_text: str,
    heading: str,
    content: str,
    parent: str | None,
) -> tuple[str, tuple[str, ...]]:
    base = existing_text or f"{_ROOT_HEADING}\n"
    if parent is None:
        block = f"## {heading}\n\n{content}"
        updated = f"{base.rstrip()}\n\n{block}\n"
        return updated, (heading,)

    sections = _parse_sections(base)
    target = _find_parent_section(sections, parent)
    level = target.level + 1
    lines = base.splitlines()
    block_lines = ["", f"{'#' * level} {heading}", "", *content.splitlines()]
    insert_at = target.subtree_end_line
    while insert_at > 0 and not lines[insert_at - 1].strip():
        insert_at -= 1
    new_lines = [*lines[:insert_at], *block_lines, *lines[insert_at:]]
    return "\n".join(new_lines) + "\n", (*target.headings, heading)


def _remove_section_lines(text: str, section: _ParsedSection) -> str:
    lines = text.splitlines()
    before = lines[: section.start_line]
    after = lines[section.subtree_end_line :]
    while before and not before[-1].strip():
        before.pop()
    while after and not after[0].strip():
        after.pop(0)
    merged = [*before, "", *after] if before and after else [*before, *after]
    return "\n".join(merged) + ("\n" if merged else "")


async def _embed_text(
    openai_client: openai.AsyncClient,
    model: str,
    text: str,
) -> tuple[float, ...]:
    response = await openai_client.embeddings.create(
        model=model or "default",
        input=text,
    )
    return _normalize_vector(response.data[0].embedding)


def _fetch_cached_keys(
    store: MemoryStore,
    model: str,
) -> set[tuple[str, str]]:
    with store.connect() as connection:
        rows = connection.execute(
            "SELECT headings_json, content_hash FROM chunks WHERE model = ?",
            (model,),
        ).fetchall()
    return {
        (str(row["headings_json"]), str(row["content_hash"])) for row in rows
    }


def _apply_index_diff(
    store: MemoryStore,
    model: str,
    sections: list[_ParsedSection],
    new_embeddings: dict[tuple[str, str], tuple[float, ...]],
) -> None:
    active_keys = {(s.headings_json, s.content_hash) for s in sections}
    with store.connect() as connection:
        existing_rows = connection.execute(
            "SELECT headings_json, content_hash FROM chunks WHERE model = ?",
            (model,),
        ).fetchall()
        for row in existing_rows:
            key = (str(row["headings_json"]), str(row["content_hash"]))
            if key not in active_keys:
                connection.execute(
                    """
                    DELETE FROM chunks
                    WHERE headings_json = ? AND content_hash = ? AND model = ?
                    """,
                    (key[0], key[1], model),
                )
        for section in sections:
            key = (section.headings_json, section.content_hash)
            vector = new_embeddings.get(key)
            if vector is None:
                continue
            connection.execute(
                """
                INSERT OR REPLACE INTO chunks (
                    content_hash, headings_json, content, model, embedding
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    section.content_hash,
                    section.headings_json,
                    section.content,
                    model,
                    _pack_vector(vector),
                ),
            )


async def _sync_index(
    store: MemoryStore,
    openai_client: openai.AsyncClient,
) -> list[_ParsedSection]:
    text = await asyncio.to_thread(_read_memories_text, store)
    sections = _parse_sections(text)
    model = store.embedding_model or "default"
    cached = await asyncio.to_thread(_fetch_cached_keys, store, model)
    missing = [
        section
        for section in sections
        if (section.headings_json, section.content_hash) not in cached
    ]
    new_embeddings: dict[tuple[str, str], tuple[float, ...]] = {}
    for section in missing:
        key = (section.headings_json, section.content_hash)
        if key not in new_embeddings:
            new_embeddings[key] = await _embed_text(
                openai_client,
                model,
                section.embedding_text,
            )
    await asyncio.to_thread(
        _apply_index_diff,
        store,
        model,
        sections,
        new_embeddings,
    )
    return sections


def _score_chunks(
    store: MemoryStore,
    model: str,
    query_vec: tuple[float, ...],
    sections: list[_ParsedSection],
    limit: int,
) -> list[MemoryItem]:
    query_dim = len(query_vec)
    children_by_parent = _subheadings_map(sections)
    with store.connect() as connection:
        rows = connection.execute(
            """
            SELECT content_hash, headings_json, content, embedding
            FROM chunks
            WHERE model = ?
            """,
            (model,),
        ).fetchall()

    scored: list[MemoryItem] = []
    for row in rows:
        raw_blob = row["embedding"]
        if len(raw_blob) != query_dim * 4:
            continue
        vec = memoryview(raw_blob).cast("f")
        similarity = math.sumprod(query_vec, vec)
        if similarity <= 0.0:
            continue
        headings = json.loads(str(row["headings_json"]))
        scored.append(
            MemoryItem(
                memory_id=str(row["content_hash"])[:_MEMORY_ID_LEN],
                headings=headings,
                content=str(row["content"]),
                subheadings=children_by_parent.get(tuple(headings), []),
                score=similarity,
            ),
        )
    scored.sort(key=lambda item: item.score or 0.0, reverse=True)
    return scored[:limit]


_HEADING_FIELD = pydantic.Field(
    min_length=1,
    description="Short single-line topic title (no '#').",
)
_CONTENT_FIELD = pydantic.Field(
    min_length=1,
    description="Durable fact, preference, or decision to save (no headings).",
)
_PARENT_FIELD = pydantic.Field(
    description=(
        "Optional existing parent topic (or 'A > B' path) to nest under."
    ),
)
_QUERY_FIELD = pydantic.Field(
    min_length=1,
    description="Natural language query to search stored memories.",
)
_LIMIT_FIELD = pydantic.Field(
    ge=1,
    description="Maximum number of memories to return.",
)
_MEMORY_ID_FIELD = pydantic.Field(
    min_length=1,
    description="ID prefix of the memory section to delete.",
)


def build_tools(
    openai_client: openai.AsyncClient,
    *,
    database_path: pathlib.Path,
    embedding_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build long-term memory tools."""
    store = MemoryStore(
        memory_dir=database_path.parent,
        embedding_model=embedding_model,
    )

    async def remember(
        heading: Annotated[str, _HEADING_FIELD],
        content: Annotated[str, _CONTENT_FIELD],
        parent: Annotated[str | None, _PARENT_FIELD] = None,
    ) -> MemoryItem:
        """Save durable user facts, preferences, or decisions."""
        cleaned_heading = _validate_heading(heading, "heading")
        cleaned_content = _validate_content(content)
        cleaned_parent = (
            _validate_heading(parent, "parent") if parent is not None else None
        )
        async with store.lock:
            existing = await asyncio.to_thread(_read_memories_text, store)
            updated, target_headings = _insert_section(
                existing,
                cleaned_heading,
                cleaned_content,
                cleaned_parent,
            )
            await asyncio.to_thread(_write_memories_text, store, updated)
            sections = await _sync_index(store, openai_client)
        children_by_parent = _subheadings_map(sections)
        content_hash = _hash_section(target_headings, cleaned_content)
        return MemoryItem(
            memory_id=content_hash[:_MEMORY_ID_LEN],
            headings=list(target_headings),
            content=cleaned_content,
            subheadings=children_by_parent.get(target_headings, []),
        )

    async def recall(
        query: Annotated[str, _QUERY_FIELD],
        limit: Annotated[int, _LIMIT_FIELD] = 5,
    ) -> MemoryRecallResult:
        """Search saved user preferences, facts, and past decisions."""
        cleaned_query = _require_non_empty(query, "query")
        model = store.embedding_model or "default"
        async with store.lock:
            sections = await _sync_index(store, openai_client)
            query_vec = await _embed_text(openai_client, model, cleaned_query)
            memories = await asyncio.to_thread(
                _score_chunks,
                store,
                model,
                query_vec,
                sections,
                limit,
            )
        return MemoryRecallResult(memories=memories)

    async def forget(
        memory_id: Annotated[str, _MEMORY_ID_FIELD],
    ) -> MemoryForgetResult:
        """Delete an outdated or unwanted memory section by ID."""
        cleaned_id = _require_non_empty(memory_id, "memory_id")
        async with store.lock:
            text = await asyncio.to_thread(_read_memories_text, store)
            sections = _parse_sections(text)
            matches = [
                section
                for section in sections
                if section.content_hash.startswith(cleaned_id)
            ]
            if len(matches) > 1:
                raise mcp_exceptions.ToolError(
                    f"memory_id {cleaned_id!r} matches multiple sections.",
                )
            if not matches:
                return MemoryForgetResult(memory_id=cleaned_id, deleted=False)
            updated = _remove_section_lines(text, matches[0])
            await asyncio.to_thread(_write_memories_text, store, updated)
            await _sync_index(store, openai_client)
        return MemoryForgetResult(memory_id=cleaned_id, deleted=True)

    return (remember, recall, forget)
