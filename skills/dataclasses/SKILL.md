---
name: dataclasses
description: Conventions for Python dataclasses. Use when defining or reviewing dataclasses.
---

# Dataclasses

Project instructions take precedence over these conventions.

*   Data-only dataclasses SHOULD set `frozen=True`.
*   Dataclasses SHOULD set `slots=True` unless dynamic attributes or `__dict__`
    are required.
*   Dataclasses SHOULD set `kw_only=True`; when positional construction suffices,
    prefer a `tuple`.
*   Use `dataclasses` for trusted internal data structures and Pydantic for
    external boundary validation.
