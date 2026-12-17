# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic"]
# ///
"""Non-model and JSON Lines validation with TypeAdapter."""

from collections.abc import Iterable

import pydantic

type Row = dict[str, int]

_ROW_ADAPTER = pydantic.TypeAdapter(Row)


def parse_jsonl(lines: Iterable[str]) -> list[Row]:
    """Parse non-empty JSON Lines into typed dictionaries."""
    return [_ROW_ADAPTER.validate_json(line) for line in lines if line.strip()]
