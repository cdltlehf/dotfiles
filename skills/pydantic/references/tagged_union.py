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

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    status: Literal[Status.OK] = Status.OK
    value: str


class Error(pydantic.BaseModel):
    """Error result payload."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    status: Literal[Status.ERROR] = Status.ERROR
    message: str


type Result = Annotated[
    Success | Error,
    pydantic.Field(discriminator="status"),
]
