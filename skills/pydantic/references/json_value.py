# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic"]
# ///
"""Arbitrary JSON fields typed with JsonValue."""

import pydantic


class Entry(pydantic.BaseModel):
    """Key-value entry carrying an arbitrary JSON value."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    key: str
    value: pydantic.JsonValue
