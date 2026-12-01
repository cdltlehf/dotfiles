# SPDX-License-Identifier: MIT
"""Shared type for MCP tool functions."""

from collections.abc import Callable

type Tool = Callable[..., object]
