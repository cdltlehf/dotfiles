# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic"]
# ///
"""Cross-field invariants with model_validator."""

from typing import Self

import pydantic


class Range(pydantic.BaseModel):
    """Half-open integer range whose end exceeds its start."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    start: int
    end: int

    @pydantic.model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.end <= self.start:
            raise ValueError("end must exceed start")
        return self
