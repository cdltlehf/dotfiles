# /// script
# requires-python = ">=3.14"
# ///
"""Reference conventions for dataclasses."""

import dataclasses


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class OrderLine:
    """One product line of an order."""

    sku: str
    quantity: int
    unit_price: int

    def __post_init__(self) -> None:
        """Check a cheap invariant; derive values in properties, not fields."""
        if self.quantity < 1:
            raise ValueError(f"quantity must be positive: {self.quantity}")


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Order:
    """An order whose lines pair each SKU with its quantity and price."""

    id: str
    lines: tuple[OrderLine, ...] = ()  # Immutable default; no factory needed.
    tags: frozenset[str] = dataclasses.field(default_factory=frozenset)
    api_token: str = dataclasses.field(default="", repr=False)  # Secret.

    # Avoid: skus: tuple[str, ...] and quantities: tuple[int, ...] (parallel).
    # Prefer: one OrderLine element type, as in `lines` above.

    @property  # Not cached_property: it needs __dict__, absent with slots=True.
    def total(self) -> int:
        """Sum of all line totals."""
        return sum(line.quantity * line.unit_price for line in self.lines)


order = Order(id="o1", lines=(OrderLine(sku="a", quantity=2, unit_price=5),))
shipped = dataclasses.replace(order, tags=frozenset({"shipped"}))
