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


def test_validate_content_allows_headings_in_nested_fence() -> None:
    body = NESTED.split("\n", 1)[1].rsplit("## After", 1)[0]
    assert rag.validate_content(body) == body.strip()


def test_validate_content_rejects_heading_after_fence() -> None:
    with pytest.raises(mcp_exceptions.ToolError):
        rag.validate_content("```\ncode\n```\n## Heading\n")
