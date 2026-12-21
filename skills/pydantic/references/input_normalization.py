# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic"]
# ///
"""Input normalization with BeforeValidator."""

from typing import Annotated

import pydantic


def _split_tags(raw: object) -> object:
    """Split comma-separated strings and pass other inputs through."""
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    return raw


class Tagged(pydantic.BaseModel):
    """Model normalizing string or list input into tags."""

    model_config = pydantic.ConfigDict(
        frozen=True,
        extra="forbid",
        use_attribute_docstrings=True,
    )

    tags: Annotated[
        tuple[str, ...],
        pydantic.BeforeValidator(
            _split_tags,
            json_schema_input_type=str | list[str],
        ),
    ] = ()
    """Normalized tag tuple parsed from comma-separated strings or lists."""
