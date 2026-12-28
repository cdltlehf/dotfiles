---
name: dataclasses
description: Conventions for Python dataclasses. Use when defining or reviewing @dataclass types, including frozen, slots, kw_only, or replace.
---

# Dataclasses

Project instructions take precedence over these conventions.

*   Dataclasses SHOULD set `frozen=True`; a mutable dataclass MUST state its
    need in its docstring.
*   Dataclasses SHOULD set `kw_only=True`.
*   Records consumed as tuples (unpacked or indexed by callers) SHOULD be
    `typing.NamedTuple` instead of a dataclass.
*   Dataclasses SHOULD set `slots=True`, except when
    `functools.cached_property` or dynamic attributes require `__dict__`.
*   Frozen dataclass fields SHOULD use immutable containers (`tuple[T, ...]`,
    `frozenset[T]`, `Mapping[K, V]`).
*   Values for one entity SHOULD live in one element type, not index-aligned
    parallel sequences; attach a trailing value, such as the gap after an item,
    to the item.
*   Columnar data for array libraries MAY use one array per field; enforce
    equal lengths in `__post_init__`.
*   Modified copies of frozen instances SHOULD use `dataclasses.replace`.
*   Fields holding credentials, tokens, or password hashes MUST set
    `repr=False`.
*   Dataclasses SHOULD hold trusted internal data and simple derived values;
    external boundary data SHOULD be validated with Pydantic (see the
    `pydantic` skill).

## References

*   [Dataclass conventions](references/dataclass.py): decorator options,
    immutable fields, secret field, and `replace`
