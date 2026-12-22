# SPDX-License-Identifier: Beerware
"""Tests for Markdown section parsing."""

import pathlib

from mcp.server.mcpserver import exceptions as mcp_exceptions
import pytest

from mcp_server import rag

# A four-backtick fence shows a lone three-backtick line, as docs about
# Markdown do; that line must not close the outer fence.
NESTED = """# Outer
````markdown
Open a block with:
```
## Inside the example
````
## After
"""


def test_parse_sections_ignores_short_fence_in_long_one() -> None:
    sections = rag.parse_sections(pathlib.Path("note.md"), NESTED)
    assert [section.headings for section in sections] == [
        ("Outer",),
        ("Outer", "After"),
    ]


def test_parse_sections_reads_four_space_indent_as_code() -> None:
    text = "# Top\n    ```\n## Real\n"
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [section.headings[-1] for section in sections] == ["Top", "Real"]


def test_parse_sections_ignores_inline_triple_backticks() -> None:
    text = "# Top\nUse ```inline code``` here.\n## Real\n"
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [section.headings[-1] for section in sections] == ["Top", "Real"]


def test_parse_sections_ignores_mismatched_fence_marker() -> None:
    text = "# Top\n~~~\n## Inside\n```\n## Still inside\n~~~\n## After\n"
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [section.headings[-1] for section in sections] == ["Top", "After"]


def test_parse_sections_ignores_closing_fence_with_trailing_text() -> None:
    text = (
        "# Top\n```\n## Inside\n``` not-closing\n## Still inside\n```\n## End\n"
    )
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [section.headings[-1] for section in sections] == ["Top", "End"]


def test_parse_sections_ignores_setext_heading() -> None:
    text = "# Top\nSome note\n---\nMore text\n"
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [section.headings[-1] for section in sections] == ["Top"]


def test_parse_sections_ignores_quoted_and_list_headings() -> None:
    text = "# Top\n> # Quoted\n- # Listed\nBody\n"
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [section.headings[-1] for section in sections] == ["Top"]


def test_parse_sections_ignores_empty_atx_heading() -> None:
    text = "#\nBody\n## Real\nText\n"
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [section.headings[-1] for section in sections] == ["Real"]


def test_parse_sections_handles_unicode_line_separator() -> None:
    text = "line1\u2028line2\n# Heading\nBody\n"
    lines = rag.split_lines(text)
    sections = rag.parse_sections(pathlib.Path("note.md"), text)
    assert [(s.headings[-1], s.content) for s in sections] == [
        ("Heading", "Body"),
    ]
    assert lines[sections[0].start_line] == "# Heading"


def test_validate_content_allows_headings_in_nested_fence() -> None:
    body = NESTED.split("\n", 1)[1].rsplit("## After", 1)[0]
    assert rag.validate_content(body) == body.strip()


def test_validate_content_allows_inline_triple_backticks() -> None:
    body = "Use ```inline code``` here."
    assert rag.validate_content(body) == body


def test_validate_content_rejects_heading_after_fence() -> None:
    with pytest.raises(mcp_exceptions.ToolError):
        rag.validate_content("```\ncode\n```\n## Heading\n")
