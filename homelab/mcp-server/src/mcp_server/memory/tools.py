# SPDX-License-Identifier: MIT
"""Long-term memory tools backed by Markdown files and a SQLite cache."""

import array
import asyncio
from collections.abc import Generator
import contextlib
import dataclasses
import hashlib
import importlib.resources
import json
import math
import operator
import pathlib
import re
import sqlite3
from typing import Annotated, Final

from mcp.server.mcpserver import exceptions as mcp_exceptions
import openai
import pydantic

from mcp_server import tool

_INDEX_FILENAME: Final[str] = "index.db"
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
    """Memory directory, index DB path, embedding model, and lock."""

    memory_dir: pathlib.Path
    embedding_model: str = "default"
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    schema_initialized: bool = False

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
    file_path: pathlib.Path
    headings: tuple[str, ...]
    level: int
    content: str
    content_hash: str
    start_line: int
    body_end_line: int
    subtree_end_line: int

    @property
    def headings_json(self) -> str:
        return json.dumps(list(self.headings), ensure_ascii=False)

    @property
    def embedding_text(self) -> str:
        path = " > ".join(self.headings)
        return f"{path}\n\n{self.content}" if self.content else path


class MemoryItem(pydantic.BaseModel):
    """Represents a stored long-term memory section."""

    headings: list[str]
    content: str
    subheadings: list[str] = pydantic.Field(default_factory=list)


class MemoryForgetResult(pydantic.BaseModel):
    """Represents the result of deleting a long-term memory section."""

    headings: list[str]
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


def _validate_headings(headings: list[str]) -> list[str]:
    if not 1 <= len(headings) <= _MAX_HEADING_LEVEL:
        raise mcp_exceptions.ToolError(
            f"headings must have between 1 and {_MAX_HEADING_LEVEL} items.",
        )
    return [_validate_heading(h, "headings") for h in headings]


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
            raw_headers.append((index, level, title))
    return raw_headers


def _parse_sections(
    file_path: pathlib.Path,
    text: str,
) -> list[_ParsedSection]:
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
                file_path=file_path,
                headings=headings,
                level=level,
                content=content,
                content_hash=_hash_section(headings, content),
                start_line=start_line,
                body_end_line=body_end,
                subtree_end_line=subtree_end,
            ),
        )
    return sections


def _scan_all_sections(store: MemoryStore) -> list[_ParsedSection]:
    if not store.memory_dir.exists():
        return []
    sections: list[_ParsedSection] = []
    for md_path in sorted(store.memory_dir.rglob("*.md")):
        if md_path.is_file():
            text = md_path.read_text(encoding="utf-8")
            sections.extend(_parse_sections(md_path, text))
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


def _topic_slug(topic: str) -> str:
    cleaned = re.sub(r"[^\w\s-]", "", topic).strip().lower()
    slug = re.sub(r"[-\s]+", "-", cleaned).strip("-")
    if slug:
        return slug
    digest = hashlib.sha256(topic.encode("utf-8")).hexdigest()[:8]
    return f"memory-{digest}"


def _resolve_topic_file(
    store: MemoryStore,
    topic: str,
    sections: list[_ParsedSection],
) -> pathlib.Path:
    for section in sections:
        if section.level == 1 and section.headings == (topic,):
            return section.file_path
    base = _topic_slug(topic)
    candidate = store.memory_dir / f"{base}.md"
    suffix = 2
    while candidate.exists():
        candidate = store.memory_dir / f"{base}-{suffix}.md"
        suffix += 1
    return candidate


def _write_markdown(file_path: pathlib.Path, text: str) -> None:
    normalized = text.strip()
    if not normalized:
        file_path.unlink(missing_ok=True)
        return
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(f"{normalized}\n", encoding="utf-8")


def _insert_into_file(
    existing_text: str,
    file_path: pathlib.Path,
    headings: list[str],
    content: str,
) -> str:
    if not existing_text.strip():
        if len(headings) > 1:
            raise mcp_exceptions.ToolError(
                f"Parent heading {headings[0]!r} not found.",
            )
        return f"# {headings[0]}\n\n{content}\n"

    lines = existing_text.splitlines()
    sections = _parse_sections(file_path, existing_text)
    target_key = tuple(headings)
    if existing := next(
        (s for s in sections if s.headings == target_key),
        None,
    ):
        insert_at = existing.body_end_line
        while (
            insert_at > existing.start_line + 1
            and not lines[insert_at - 1].strip()
        ):
            insert_at -= 1
        block_lines = ["", *content.splitlines()]
        new_lines = [*lines[:insert_at], *block_lines, *lines[insert_at:]]
        return "\n".join(new_lines) + "\n"

    if len(headings) == 1:
        raise mcp_exceptions.ToolError(
            f"Heading {headings[0]!r} not found in {file_path.name}.",
        )

    parent_path = tuple(headings[:-1])
    target = next((s for s in sections if s.headings == parent_path), None)
    if target is None:
        raise mcp_exceptions.ToolError(
            f"Parent heading {' > '.join(parent_path)!r} not found.",
        )
    level = len(headings)
    block_lines = [
        "",
        f"{'#' * level} {headings[-1]}",
        "",
        *content.splitlines(),
    ]
    insert_at = target.subtree_end_line
    while insert_at > 0 and not lines[insert_at - 1].strip():
        insert_at -= 1
    new_lines = [*lines[:insert_at], *block_lines, *lines[insert_at:]]
    return "\n".join(new_lines) + "\n"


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
        rows = connection.execute(
            "SELECT headings_json, content_hash FROM chunks WHERE model = ?",
            (model,),
        ).fetchall()
        for row in rows:
            key = (str(row["headings_json"]), str(row["content_hash"]))
            if key not in active_keys:
                connection.execute(
                    """
                    DELETE FROM chunks
                    WHERE headings_json = ? AND content_hash = ? AND model = ?
                    """,
                    (*key, model),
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
                )
                VALUES (?, ?, ?, ?, ?)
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
    sections = await asyncio.to_thread(_scan_all_sections, store)
    model = store.embedding_model or "default"
    cached = await asyncio.to_thread(_fetch_cached_keys, store, model)
    new_embeddings: dict[tuple[str, str], tuple[float, ...]] = {}
    for section in sections:
        key = (section.headings_json, section.content_hash)
        if key in cached or key in new_embeddings:
            continue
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


def _format_markdown_entry(
    headings: list[str],
    content: str,
    subheadings: list[str],
) -> str:
    blocks = [f"{'#' * len(headings)} {' > '.join(headings)}"]
    if content:
        blocks.append(content)
    if subheadings:
        toc = "\n".join(
            f"{index}. {sub}" for index, sub in enumerate(subheadings, 1)
        )
        blocks.append(toc)
    return "\n\n".join(blocks)


def _score_chunks(
    store: MemoryStore,
    model: str,
    query_vec: tuple[float, ...],
    sections: list[_ParsedSection],
    limit: int,
) -> str:
    query_dim = len(query_vec)
    children_by_parent = _subheadings_map(sections)
    with store.connect() as connection:
        rows = connection.execute(
            """
            SELECT headings_json, content, embedding
            FROM chunks
            WHERE model = ?
            """,
            (model,),
        ).fetchall()

    scored: list[tuple[float, str]] = []
    for row in rows:
        raw_blob = row["embedding"]
        if len(raw_blob) != query_dim * 4:
            continue
        vec = memoryview(raw_blob).cast("f")
        similarity = math.sumprod(query_vec, vec)
        if similarity <= 0.0:
            continue
        headings: list[str] = json.loads(str(row["headings_json"]))
        entry = _format_markdown_entry(
            headings=headings,
            content=str(row["content"]),
            subheadings=children_by_parent.get(tuple(headings), []),
        )
        scored.append((similarity, entry))
    if not scored:
        return "No matching memories found."
    scored.sort(key=operator.itemgetter(0), reverse=True)
    return "\n\n---\n\n".join(entry for _, entry in scored[:limit])


_HEADINGS_FIELD = pydantic.Field(
    min_length=1,
    max_length=_MAX_HEADING_LEVEL,
    description=(
        "Heading path from top-level H1 topic to target section (1-6 items)."
    ),
)
_OPTIONAL_HEADINGS_FIELD = pydantic.Field(
    min_length=1,
    max_length=_MAX_HEADING_LEVEL,
    description=(
        "Optional exact heading path to read directly without searching."
    ),
)
_CONTENT_FIELD = pydantic.Field(
    min_length=1,
    description="Durable fact, preference, or decision to save (no headings).",
)
_QUERY_FIELD = pydantic.Field(
    min_length=1,
    description=(
        "Natural language query to search stored memories. "
        "Omit both query and headings to list top-level topics."
    ),
)
_LIMIT_FIELD = pydantic.Field(
    ge=1,
    description="Maximum number of memories to return.",
)


async def _read_heading_path(
    store: MemoryStore,
    headings: list[str],
) -> str:
    cleaned_headings = _validate_headings(headings)
    target_key = tuple(cleaned_headings)
    async with store.lock:
        sections = await asyncio.to_thread(_scan_all_sections, store)
    matched = next((s for s in sections if s.headings == target_key), None)
    if matched is None:
        return "Memory section not found."
    children_by_parent = _subheadings_map(sections)
    return _format_markdown_entry(
        headings=cleaned_headings,
        content=matched.content,
        subheadings=children_by_parent.get(target_key, []),
    )


async def _list_topics(store: MemoryStore) -> str:
    async with store.lock:
        sections = await asyncio.to_thread(_scan_all_sections, store)
    topics = list(
        dict.fromkeys(s.headings[0] for s in sections if s.level == 1),
    )
    if not topics:
        return "No memories found."
    return "\n".join(
        f"{index}. {topic}" for index, topic in enumerate(topics, 1)
    )


async def _forget_headings(
    store: MemoryStore,
    openai_client: openai.AsyncClient,
    headings: list[str],
) -> MemoryForgetResult:
    cleaned_headings = _validate_headings(headings)
    target_key = tuple(cleaned_headings)
    async with store.lock:
        sections = await asyncio.to_thread(_scan_all_sections, store)
        matches = [s for s in sections if s.headings == target_key]
        if not matches:
            return MemoryForgetResult(
                headings=cleaned_headings,
                deleted=False,
            )
        by_file: dict[pathlib.Path, list[_ParsedSection]] = {}
        for section in matches:
            by_file.setdefault(section.file_path, []).append(section)
        for file_path, file_matches in by_file.items():
            text = await asyncio.to_thread(
                file_path.read_text,
                encoding="utf-8",
            )
            for section in sorted(
                file_matches,
                key=lambda item: item.start_line,
                reverse=True,
            ):
                text = _remove_section_lines(text, section)
            await asyncio.to_thread(_write_markdown, file_path, text)
        await _sync_index(store, openai_client)
    return MemoryForgetResult(headings=cleaned_headings, deleted=True)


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
        headings: Annotated[list[str], _HEADINGS_FIELD],
        content: Annotated[str, _CONTENT_FIELD],
    ) -> MemoryItem:
        """Save durable user facts, preferences, or decisions."""
        cleaned_headings = _validate_headings(headings)
        cleaned_content = _validate_content(content)
        async with store.lock:
            existing_sections = await asyncio.to_thread(
                _scan_all_sections,
                store,
            )
            file_path = _resolve_topic_file(
                store,
                cleaned_headings[0],
                existing_sections,
            )
            existing_text = (
                await asyncio.to_thread(file_path.read_text, encoding="utf-8")
                if file_path.is_file()
                else ""
            )
            updated = _insert_into_file(
                existing_text,
                file_path,
                cleaned_headings,
                cleaned_content,
            )
            await asyncio.to_thread(_write_markdown, file_path, updated)
            sections = await _sync_index(store, openai_client)
        target_key = tuple(cleaned_headings)
        matched = next((s for s in sections if s.headings == target_key), None)
        children_by_parent = _subheadings_map(sections)
        return MemoryItem(
            headings=cleaned_headings,
            content=matched.content if matched is not None else cleaned_content,
            subheadings=children_by_parent.get(target_key, []),
        )

    async def recall(
        query: Annotated[str | None, _QUERY_FIELD] = None,
        headings: Annotated[list[str] | None, _OPTIONAL_HEADINGS_FIELD] = None,
        limit: Annotated[int, _LIMIT_FIELD] = 5,
    ) -> str:
        """Search memories, read a heading path, or list top-level topics."""
        if query is not None and headings is not None:
            raise mcp_exceptions.ToolError(
                "Pass either 'query' or 'headings', not both.",
            )
        if headings is not None:
            return await _read_heading_path(store, headings)
        if query is None:
            return await _list_topics(store)

        cleaned_query = _require_non_empty(query, "query")
        model = store.embedding_model or "default"
        async with store.lock:
            sections = await _sync_index(store, openai_client)
            query_vec = await _embed_text(openai_client, model, cleaned_query)
            return await asyncio.to_thread(
                _score_chunks,
                store,
                model,
                query_vec,
                sections,
                limit,
            )

    async def forget(
        headings: Annotated[list[str], _HEADINGS_FIELD],
    ) -> MemoryForgetResult:
        """Delete an outdated or unwanted memory section by heading path."""
        return await _forget_headings(store, openai_client, headings)

    return (remember, recall, forget)
