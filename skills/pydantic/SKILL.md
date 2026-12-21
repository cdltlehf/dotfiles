---
name: pydantic
description: Conventions for Pydantic v2. Use when working with Pydantic.
---

# Pydantic

Project instructions take precedence over these conventions.

*   Data-only models SHOULD set `frozen=True`.
*   Strict boundary models SHOULD set `extra="forbid"`.
*   Field descriptions SHOULD use attribute docstrings
    (`use_attribute_docstrings=True`).
*   Mutually exclusive states SHOULD be separate classes in a tagged union with
    `Literal[Enum.MEMBER]` discriminators.
*   Closed value sets SHOULD use `Literal` for small one-off sets and
    `enum.StrEnum` when reused, named, or mapped.
*   Arbitrary JSON fields SHOULD use `pydantic.JsonValue`.
*   Boundary models SHOULD accept a single canonical input type instead of
    converting multiple types; when a type-changing `pydantic.BeforeValidator`
    is unavoidable, it SHOULD set `json_schema_input_type`.

## References

*   [Tagged union](references/tagged_union.py): discriminated union pattern
*   [Input normalization](references/input_normalization.py): `BeforeValidator`
    schema
*   [JsonValue](https://pydantic.dev/docs/validation/latest/api/pydantic/types/#pydantic.types.JsonValue):
    arbitrary JSON fields
