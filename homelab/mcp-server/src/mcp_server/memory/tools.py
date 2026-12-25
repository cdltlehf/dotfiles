# SPDX-License-Identifier: Beerware
"""Long-term memory tools backed by Markdown files and a SQLite cache."""

import asyncio
import hashlib
import pathlib
import re
from typing import Annotated

from mcp.server.mcpserver import exceptions as mcp_exceptions
import openai
import pydantic

from mcp_server import rag
from mcp_server import tool


class MemoryItem(pydantic.BaseModel):
    """Represents a stored long-term memory section."""

    headings: list[str]
    content: str
    subheadings: list[str] = pydantic.Field(default_factory=list)


class MemoryForgetResult(pydantic.BaseModel):
    """Represents the result of deleting a long-term memory section."""

    headings: list[str]
    deleted: bool


def _topic_slug(topic: str) -> str:
    cleaned = re.sub(r"[^\w\s-]", "", topic).strip().lower()
    slug = re.sub(r"[-\s]+", "-", cleaned).strip("-")
    if slug:
        return slug
    digest = hashlib.sha256(topic.encode("utf-8")).hexdigest()[:8]
    return f"memory-{digest}"


def _resolve_topic_file(
    index: rag.MarkdownIndex,
    topic: str,
    sections: list[rag.ParsedSection],
) -> pathlib.Path:
    for section in sections:
        if section.level == 1 and section.headings == (topic,):
            return section.file_path
    base = _topic_slug(topic)
    candidate = index.root_dir / f"{base}.md"
    suffix = 2
    while candidate.exists():
        candidate = index.root_dir / f"{base}-{suffix}.md"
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

    lines = rag.split_lines(existing_text)
    sections = rag.parse_sections(file_path, existing_text)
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
        block_lines = ["", *rag.split_lines(content)]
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
        *rag.split_lines(content),
    ]
    insert_at = target.subtree_end_line
    while insert_at > 0 and not lines[insert_at - 1].strip():
        insert_at -= 1
    new_lines = [*lines[:insert_at], *block_lines, *lines[insert_at:]]
    return "\n".join(new_lines) + "\n"


def _remove_section_lines(text: str, section: rag.ParsedSection) -> str:
    lines = rag.split_lines(text)
    before = lines[: section.start_line]
    after = lines[section.subtree_end_line :]
    while before and not before[-1].strip():
        before.pop()
    while after and not after[0].strip():
        after.pop(0)
    merged = [*before, "", *after] if before and after else [*before, *after]
    return "\n".join(merged) + ("\n" if merged else "")


async def _read_heading_path(
    index: rag.MarkdownIndex,
    headings: list[str],
) -> str:
    cleaned_headings = rag.validate_headings(headings)
    target_key = tuple(cleaned_headings)
    async with index.lock:
        sections = await asyncio.to_thread(index.scan)
    matched = next((s for s in sections if s.headings == target_key), None)
    if matched is None:
        return "Memory section not found."
    children_by_parent = rag.subheadings_map(sections)
    return rag.format_markdown_entry(
        headings=cleaned_headings,
        content=matched.content,
        subheadings=children_by_parent.get(target_key, []),
    )


async def _list_topics(index: rag.MarkdownIndex) -> str:
    async with index.lock:
        sections = await asyncio.to_thread(index.scan)
    topics = list(
        dict.fromkeys(s.headings[0] for s in sections if s.level == 1),
    )
    if not topics:
        return "No memories found."
    return "\n".join(f"{pos}. {topic}" for pos, topic in enumerate(topics, 1))


async def _remember_headings(
    index: rag.MarkdownIndex,
    openai_client: openai.AsyncClient,
    headings: list[str],
    content: str,
) -> MemoryItem:
    cleaned_headings = rag.validate_headings(headings)
    cleaned_content = rag.validate_content(content)
    async with index.lock:
        existing_sections = await asyncio.to_thread(index.scan)
        file_path = _resolve_topic_file(
            index,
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
        sections = await index.sync(openai_client)
    target_key = tuple(cleaned_headings)
    matched = next((s for s in sections if s.headings == target_key), None)
    children_by_parent = rag.subheadings_map(sections)
    return MemoryItem(
        headings=cleaned_headings,
        content=matched.content if matched is not None else cleaned_content,
        subheadings=children_by_parent.get(target_key, []),
    )


async def _forget_headings(
    index: rag.MarkdownIndex,
    openai_client: openai.AsyncClient,
    headings: list[str],
) -> MemoryForgetResult:
    cleaned_headings = rag.validate_headings(headings)
    target_key = tuple(cleaned_headings)
    async with index.lock:
        sections = await asyncio.to_thread(index.scan)
        matches = [s for s in sections if s.headings == target_key]
        if not matches:
            return MemoryForgetResult(
                headings=cleaned_headings,
                deleted=False,
            )
        by_file: dict[pathlib.Path, list[rag.ParsedSection]] = {}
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
        await index.sync(openai_client)
    return MemoryForgetResult(headings=cleaned_headings, deleted=True)


_HEADINGS_FIELD = pydantic.Field(
    min_length=1,
    max_length=rag.MAX_HEADING_LEVEL,
    description=(
        "Heading path from top-level H1 topic to target section (1-6 items)."
    ),
)
_OPTIONAL_HEADINGS_FIELD = pydantic.Field(
    min_length=1,
    max_length=rag.MAX_HEADING_LEVEL,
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
    le=20,
    description="Maximum number of memories to return.",
)


def build_tools(
    openai_client: openai.AsyncClient,
    *,
    database_path: pathlib.Path,
    embedding_model: str = "default",
) -> tuple[tool.Tool, ...]:
    """Build long-term memory tools."""
    index = rag.MarkdownIndex(
        root_dir=database_path.parent,
        embedding_model=embedding_model,
        db_path=database_path,
    )

    async def remember(
        headings: Annotated[list[str], _HEADINGS_FIELD],
        content: Annotated[str, _CONTENT_FIELD],
    ) -> MemoryItem:
        """Save durable user facts, preferences, or decisions."""
        return await _remember_headings(index, openai_client, headings, content)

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
            return await _read_heading_path(index, headings)
        if query is None:
            return await _list_topics(index)
        return await index.search(
            openai_client,
            query,
            limit,
            empty_message="No matching memories found.",
        )

    async def forget(
        headings: Annotated[list[str], _HEADINGS_FIELD],
    ) -> MemoryForgetResult:
        """Delete an outdated or unwanted memory section by heading path."""
        return await _forget_headings(index, openai_client, headings)

    return (remember, recall, forget)
