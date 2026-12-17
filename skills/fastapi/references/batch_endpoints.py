# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'pydantic']
# ///
"""Batch endpoints returning one result or error per item in order."""

import asyncio
import enum
import http
from typing import Annotated, Literal

import fastapi
import pydantic


class BatchStatus(enum.StrEnum):
    """Per-item batch outcome status."""

    OK = enum.auto()
    ERROR = enum.auto()


class CreateItemRequest(pydantic.BaseModel):
    """Single item in a batch request."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    name: str


class ItemResult(pydantic.BaseModel):
    """Per-item success result."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    status: Literal[BatchStatus.OK] = BatchStatus.OK
    id: str


class Error(pydantic.BaseModel):
    """Per-item error payload."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    code: int
    message: str


class Failure(pydantic.BaseModel):
    """Batch failure wrapper."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    status: Literal[BatchStatus.ERROR] = BatchStatus.ERROR
    error: Error


type BatchItemOutcome = Annotated[
    ItemResult | Failure,
    pydantic.Field(discriminator="status"),
]


class BatchCreateItemsRequest(pydantic.BaseModel):
    """Batch request payload."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    requests: list[CreateItemRequest]


async def _create_item(request: CreateItemRequest) -> ItemResult:
    await asyncio.sleep(0)
    return ItemResult(id=request.name)


router = fastapi.APIRouter()


@router.post("/v1/items:batchCreate")
async def batch_create_items(
    batch: BatchCreateItemsRequest,
) -> list[BatchItemOutcome]:
    """Catch expected domain errors per item and raise unexpected ones."""
    outcomes = await asyncio.gather(
        *map(_create_item, batch.requests),
        return_exceptions=True,
    )
    results: list[BatchItemOutcome] = []
    unexpected: list[Exception] = []
    for outcome in outcomes:
        match outcome:
            case ItemResult():
                results.append(outcome)
            case LookupError():
                error = Error(
                    code=http.HTTPStatus.NOT_FOUND,
                    message=str(outcome),
                )
                results.append(Failure(error=error))
            case Exception():
                unexpected.append(outcome)
            case BaseException():
                raise outcome
    if unexpected:
        raise ExceptionGroup("Unexpected batch item failures", unexpected)
    return results
