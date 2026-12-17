# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic"]
# ///
"""Base model with frozen config and attribute docstrings."""

import pydantic


class FrozenModel(pydantic.BaseModel):
    """Base model for immutable, documented schemas."""

    model_config = pydantic.ConfigDict(
        frozen=True,
        extra="forbid",
        use_attribute_docstrings=True,
    )


class User(FrozenModel):
    """Example user model using attribute docstrings."""

    name: str
    """Display name shown in UI."""
