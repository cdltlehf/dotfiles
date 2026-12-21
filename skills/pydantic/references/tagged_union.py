# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic"]
# ///
"""Discriminated union with Literal enum member tags."""

import enum
from typing import Annotated, Literal

import pydantic


class Status(enum.StrEnum):
    """Outcome status for an operation."""

    OK = enum.auto()
    ERROR = enum.auto()


class Success(pydantic.BaseModel):
    """Successful result payload."""

    model_config = pydantic.ConfigDict(
        frozen=True,
        extra="forbid",
        use_attribute_docstrings=True,
    )

    status: Literal[Status.OK] = Status.OK
    """Discriminator tag for a successful result."""
    value: str
    """Returned value payload."""


class Error(pydantic.BaseModel):
    """Error result payload."""

    model_config = pydantic.ConfigDict(
        frozen=True,
        extra="forbid",
        use_attribute_docstrings=True,
    )

    status: Literal[Status.ERROR] = Status.ERROR
    """Discriminator tag for an error result."""
    message: str
    """Human-readable error message."""


type Result = Annotated[
    Success | Error,
    pydantic.Field(discriminator="status"),
]
