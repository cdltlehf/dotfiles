# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'pydantic']
# ///
"""Batch endpoints returning one result or error per item in order."""

import asyncio
import http

import fastapi
import pydantic


class CreateItemRequest(pydantic.BaseModel):
    """Single item in a batch request."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    name: str


class ItemResult(pydantic.BaseModel):
    """Per-item success result."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    id: str


class Error(pydantic.BaseModel):
    """Per-item error payload."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    code: int
    message: str


class Failure(pydantic.BaseModel):
    """Batch failure wrapper."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    error: Error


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
) -> list[ItemResult | Failure]:
    """Catch expected domain errors per item and re-raise unexpected ones."""
    outcomes = await asyncio.gather(
        *map(_create_item, batch.requests),
        return_exceptions=True,
    )
    results: list[ItemResult | Failure] = []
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
            case _:
                raise outcome
    return results
