# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Closed value sets using StrEnum."""

import enum


class Role(enum.StrEnum):
    """User access roles."""

    ADMIN = enum.auto()
    MEMBER = enum.auto()
    GUEST = enum.auto()
