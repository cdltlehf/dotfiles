# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'pydantic']
# ///
"""Named OpenAPI examples per call pattern."""

from typing import Annotated, Final

import fastapi
import fastapi.openapi.models
import pydantic

_EXAMPLES: Final[dict[str, fastapi.openapi.models.Example]] = {
    "default": fastapi.openapi.models.Example(
        summary="Default item",
        value={"name": "widget"},
    ),
    "tagged": fastapi.openapi.models.Example(
        summary="Tagged item",
        value={"name": "widget", "tags": ["v1"]},
    ),
}

router = fastapi.APIRouter()


class CreateItemRequest(pydantic.BaseModel):
    """Transport payload for creating an item."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    name: str
    tags: tuple[str, ...] = ()


@router.post("/v1/items")
async def create_item(
    request: Annotated[
        CreateItemRequest,
        fastapi.Body(openapi_examples=_EXAMPLES),
    ],
) -> dict[str, str]:
    """Create an item with documented OpenAPI examples."""
    return {"name": request.name}
