# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'pydantic']
# ///
"""Resource-oriented routes with request conversion and tagged responses."""

import dataclasses
import enum
from typing import Annotated, Literal, Self

import fastapi
import pydantic


@dataclasses.dataclass(frozen=True)
class Item:
    """Domain item decoupled from transport schemas."""

    name: str


class ItemStatus(enum.StrEnum):
    """Item creation outcome states."""

    CREATED = enum.auto()
    REJECTED = enum.auto()


class CreateItemRequest(pydantic.BaseModel):
    """Transport payload for creating an item."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    name: str

    def to_domain(self) -> Item:
        """Convert transport fields into a domain object."""
        return Item(name=self.name)


class CreatedItem(pydantic.BaseModel):
    """Response for a created item."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    status: Literal[ItemStatus.CREATED] = ItemStatus.CREATED
    id: str

    @classmethod
    def from_domain(cls, item: Item) -> Self:
        """Convert a domain object into a transport response."""
        return cls(id=item.name)


class RejectedItem(pydantic.BaseModel):
    """Response for a rejected item."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    status: Literal[ItemStatus.REJECTED] = ItemStatus.REJECTED
    reason: str


type ItemResponse = Annotated[
    CreatedItem | RejectedItem,
    pydantic.Field(discriminator="status"),
]

router = fastapi.APIRouter()


@router.post("/v1/items")
async def create_item(request: CreateItemRequest) -> ItemResponse:
    """Create an item from a transport request."""
    item = request.to_domain()
    return CreatedItem.from_domain(item)
