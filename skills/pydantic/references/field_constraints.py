# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic"]
# ///
"""Reusable field constraint Annotated type aliases."""

from typing import Annotated

import pydantic

type NonEmptyStr = Annotated[
    str,
    pydantic.StringConstraints(strip_whitespace=True, min_length=1),
]
