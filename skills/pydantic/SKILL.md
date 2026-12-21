---
name: pydantic
description: Conventions for Pydantic v2. Use when working with Pydantic.
---

# Pydantic

Project instructions take precedence over these conventions.

## Rules

*   Data-only models SHOULD set `frozen=True`.
*   Strict boundary models SHOULD set `extra="forbid"`.
*   Field descriptions SHOULD use attribute docstrings with
    `use_attribute_docstrings=True`.
*   Reusable field constraints SHOULD use `Annotated` type aliases.
*   Mutually exclusive states SHOULD be separate classes in a tagged union.
*   Union discriminators SHOULD use `Literal[Enum.MEMBER]`.
*   Closed value sets SHOULD use `enum.StrEnum` instead of `Literal`.
*   Arbitrary JSON fields SHOULD use `pydantic.JsonValue`.
*   Validators that convert input types SHOULD use `pydantic.BeforeValidator`
    with `json_schema_input_type`.
*   JSON payloads SHOULD parse via `model_validate_json`, and non-model types
    or JSON Lines SHOULD use `pydantic.TypeAdapter`.
*   Cross-field invariants SHOULD use `pydantic.model_validator(mode="after")`.
*   Configuration SHOULD load once at the entry point through a
    `pydantic_settings.BaseSettings` model and be passed to its consumers.
*   Secret fields SHOULD use `pydantic.SecretStr`.

## References

*   [Base model](references/base_model.py): frozen base config and attribute
    docstrings.
*   [Field constraints](references/field_constraints.py): reusable `Annotated`
    type aliases.
*   [Tagged union](references/tagged_union.py): discriminated union with
    `Literal[Enum.MEMBER]`.
*   [Enums](references/enums.py): closed value sets with `StrEnum`.
*   [JSON value](references/json_value.py): arbitrary JSON fields with
    `JsonValue`.
*   [Input normalization](references/input_normalization.py): `BeforeValidator`
    with `json_schema_input_type`.
*   [JSON Lines](references/jsonl.py): non-model validation with `TypeAdapter`.
*   [Cross-field invariants](references/cross_field_invariants.py):
    `model_validator` in `after` mode.
*   [Settings](references/settings.py): `BaseSettings` loaded once at the
    entry point, with a `SecretStr` field.
