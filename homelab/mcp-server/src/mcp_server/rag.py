# SPDX-License-Identifier: Beerware
"""Shared Markdown-section parser and SQLite embedding RAG index."""

import array
import asyncio
from collections.abc import Generator
import contextlib
import dataclasses
import hashlib
import json
import math
import operator
import pathlib
import sqlite3
from typing import Final

import markdown_it
from mcp.server.mcpserver import exceptions as mcp_exceptions
import openai

MAX_HEADING_LEVEL: Final[int] = 6
_INDEX_FILENAME: Final[str] = "index.db"
_MD: Final[markdown_it.MarkdownIt] = markdown_it.MarkdownIt("commonmark")

_SCHEMA_SQL: Final[str] = """
PRAGMA journal_mode = DELETE;

CREATE TABLE IF NOT EXISTS chunks (
    content_hash TEXT NOT NULL,
    headings_json TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT NOT NULL,
    dimension INTEGER NOT NULL,
    embedding BLOB NOT NULL,
    PRIMARY KEY (headings_json, content_hash, model, dimension)
);
"""


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class ParsedSection:
    """A single Markdown heading section parsed from a file."""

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
        """JSON-encoded heading path."""
        return json.dumps(list(self.headings), ensure_ascii=False)

    @property
    def embedding_text(self) -> str:
        """Text representation used for embedding generation."""
        path = " > ".join(self.headings)
        return f"{path}\n\n{self.content}" if self.content else path


def require_non_empty(value: str, name: str) -> str:
    """Strip ``value`` and raise ``ToolError`` if empty."""
    cleaned = value.strip()
    if not cleaned:
        raise mcp_exceptions.ToolError(f"{name} must not be empty.")
    return cleaned


def validate_heading(value: str, name: str) -> str:
    """Validate a single-line heading title without '#' characters."""
    cleaned = require_non_empty(value, name)
    if "#" in cleaned or "\n" in cleaned or "\r" in cleaned:
        raise mcp_exceptions.ToolError(
            f"{name} must be a single line without '#' characters.",
        )
    return cleaned


def validate_headings(headings: list[str]) -> list[str]:
    """Validate a 1-6 element heading path."""
    if not 1 <= len(headings) <= MAX_HEADING_LEVEL:
        raise mcp_exceptions.ToolError(
            f"headings must have between 1 and {MAX_HEADING_LEVEL} items.",
        )
    return [validate_heading(h, "headings") for h in headings]


def validate_content(value: str) -> str:
    """Validate that body content contains no headings outside code blocks."""
    cleaned = require_non_empty(value, "content")
    if _collect_raw_headers(cleaned):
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


def _collect_raw_headers(text: str) -> list[tuple[int, int, str]]:
    """Extract top-level ATX ``(start_line, level, title)`` tuples."""
    tokens = _MD.parse(text)
    raw_headers: list[tuple[int, int, str]] = []
    for idx, token in enumerate(tokens):
        if (
            token.type != "heading_open"
            or token.level != 0
            or not token.markup.startswith("#")
            or token.map is None
        ):
            continue
        level = int(token.tag[1])
        next_token = tokens[idx + 1] if idx + 1 < len(tokens) else None
        title = (
            next_token.content.strip()
            if next_token is not None and next_token.type == "inline"
            else ""
        )
        if not title:
            continue
        raw_headers.append((token.map[0], level, title))
    return raw_headers


def split_lines(text: str) -> list[str]:
    """Split ``text`` on CommonMark line endings (CRLF, CR, or LF)."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if normalized.endswith("\n"):
        lines.pop()
    return lines


def parse_sections(
    file_path: pathlib.Path,
    text: str,
) -> list[ParsedSection]:
    """Parse Markdown sections from ``text``."""
    lines = split_lines(text)
    raw_headers = _collect_raw_headers("\n".join(lines))
    sections: list[ParsedSection] = []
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
            ParsedSection(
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


def subheadings_map(
    sections: list[ParsedSection],
) -> dict[tuple[str, ...], list[str]]:
    """Map each parent heading path to its direct child heading titles."""
    children: dict[tuple[str, ...], list[str]] = {}
    for section in sections:
        if len(section.headings) <= 1:
            continue
        parent = section.headings[:-1]
        bucket = children.setdefault(parent, [])
        if section.headings[-1] not in bucket:
            bucket.append(section.headings[-1])
    return children


def format_markdown_entry(
    headings: list[str],
    content: str,
    subheadings: list[str],
) -> str:
    """Format a section as pure Markdown with optional numbered children."""
    blocks = [f"{'#' * len(headings)} {' > '.join(headings)}"]
    if content:
        blocks.append(content)
    if subheadings:
        toc = "\n".join(
            f"{index}. {sub}" for index, sub in enumerate(subheadings, 1)
        )
        blocks.append(toc)
    return "\n\n".join(blocks)


@dataclasses.dataclass(slots=True, kw_only=True)
class MarkdownIndex:
    """Directory of Markdown files backed by a SQLite embedding cache."""

    root_dir: pathlib.Path
    embedding_model: str = "default"
    db_path: pathlib.Path | None = None
    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    schema_initialized: bool = False

    @property
    def index_path(self) -> pathlib.Path:
        """Path to the SQLite embedding cache."""
        return (
            self.db_path
            if self.db_path is not None
            else self.root_dir / _INDEX_FILENAME
        )

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        if self.schema_initialized:
            return
        columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(chunks)",
            ).fetchall()
        }
        if columns and "dimension" not in columns:
            # chunks is a cache rebuilt from Markdown files.
            connection.execute("DROP TABLE chunks")
        connection.executescript(_SCHEMA_SQL)
        self.schema_initialized = True

    @contextlib.contextmanager
    def connect(self) -> Generator[sqlite3.Connection]:
        """Open a transaction on the index DB, creating or migrating schema."""
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.index_path)
        connection.row_factory = sqlite3.Row
        try:
            self._ensure_schema(connection)
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def scan(self) -> list[ParsedSection]:
        """Parse all Markdown files under ``root_dir``."""
        if not self.root_dir.exists():
            return []
        sections: list[ParsedSection] = []
        for md_path in sorted(self.root_dir.rglob("*.md")):
            if md_path.is_file():
                text = md_path.read_text(encoding="utf-8")
                sections.extend(parse_sections(md_path, text))
        return sections

    def _fetch_cached_keys(self, model: str) -> set[tuple[str, str]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT headings_json, content_hash FROM chunks WHERE model = ?",
                (model,),
            ).fetchall()
        return {
            (str(row["headings_json"]), str(row["content_hash"]))
            for row in rows
        }

    def _apply_index_diff(
        self,
        model: str,
        sections: list[ParsedSection],
        new_embeddings: dict[tuple[str, str], tuple[float, ...]],
    ) -> None:
        active_keys = {(s.headings_json, s.content_hash) for s in sections}
        with self.connect() as connection:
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
                        WHERE headings_json = ? AND content_hash = ?
                          AND model = ?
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
                        content_hash, headings_json, content, model,
                        dimension, embedding
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        section.content_hash,
                        section.headings_json,
                        section.content,
                        model,
                        len(vector),
                        _pack_vector(vector),
                    ),
                )

    async def embed_text(
        self,
        openai_client: openai.AsyncClient,
        text: str,
    ) -> tuple[float, ...]:
        """Embed ``text`` with ``embedding_model`` and normalize it."""
        model = self.embedding_model or "default"
        response = await openai_client.embeddings.create(
            model=model,
            input=text,
        )
        return _normalize_vector(response.data[0].embedding)

    async def sync(
        self,
        openai_client: openai.AsyncClient,
    ) -> list[ParsedSection]:
        """Sync ``root_dir`` Markdown sections into ``index.db``."""
        sections = await asyncio.to_thread(self.scan)
        model = self.embedding_model or "default"
        cached = await asyncio.to_thread(self._fetch_cached_keys, model)
        new_embeddings: dict[tuple[str, str], tuple[float, ...]] = {}
        for section in sections:
            key = (section.headings_json, section.content_hash)
            if key in cached or key in new_embeddings:
                continue
            new_embeddings[key] = await self.embed_text(
                openai_client,
                section.embedding_text,
            )
        await asyncio.to_thread(
            self._apply_index_diff,
            model,
            sections,
            new_embeddings,
        )
        return sections

    def score_sections(
        self,
        query_vec: tuple[float, ...],
        sections: list[ParsedSection],
        limit: int,
        *,
        file_path: pathlib.Path | None = None,
        empty_message: str = "No matching sections found.",
    ) -> str:
        """Rank sections by cosine similarity and format as Markdown."""
        model = self.embedding_model or "default"
        query_dim = len(query_vec)
        scoped = (
            [s for s in sections if s.file_path == file_path]
            if file_path is not None
            else sections
        )
        allowed_keys = {(s.headings_json, s.content_hash) for s in scoped}
        children_by_parent = subheadings_map(scoped)
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT content_hash, headings_json, content, embedding
                FROM chunks
                WHERE model = ? AND dimension = ?
                """,
                (model, query_dim),
            ).fetchall()

        scored: list[tuple[float, str]] = []
        for row in rows:
            key = (str(row["headings_json"]), str(row["content_hash"]))
            if key not in allowed_keys:
                continue
            raw_blob = row["embedding"]
            if len(raw_blob) != query_dim * 4:
                continue
            vec = memoryview(raw_blob).cast("f")
            similarity = math.sumprod(query_vec, vec)
            if similarity <= 0.0:
                continue
            headings: list[str] = json.loads(key[0])
            entry = format_markdown_entry(
                headings=headings,
                content=str(row["content"]),
                subheadings=children_by_parent.get(tuple(headings), []),
            )
            scored.append((similarity, entry))
        if not scored:
            return empty_message
        scored.sort(key=operator.itemgetter(0), reverse=True)
        return "\n\n---\n\n".join(entry for _, entry in scored[:limit])

    async def search(
        self,
        openai_client: openai.AsyncClient,
        query: str,
        limit: int = 5,
        *,
        file_path: pathlib.Path | None = None,
        empty_message: str = "No matching sections found.",
    ) -> str:
        """Sync the index and return the top matching Markdown sections."""
        cleaned_query = require_non_empty(query, "query")
        async with self.lock:
            sections = await self.sync(openai_client)
            query_vec = await self.embed_text(openai_client, cleaned_query)
            return await asyncio.to_thread(
                self.score_sections,
                query_vec,
                sections,
                limit,
                file_path=file_path,
                empty_message=empty_message,
            )
