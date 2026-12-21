---
name: pydantic-settings
description: Conventions for pydantic-settings. Use when loading configuration or secrets from environment variables in Python.
---

# pydantic-settings

Project instructions take precedence over these conventions.

## Rules

*   Settings models SHOULD use `pydantic_settings.SettingsConfigDict(frozen=True)`.
    (For general Pydantic v2 model conventions, see `pydantic`.)
*   Secret fields SHOULD use `pydantic.SecretStr` to keep values out of `repr`
    and default serialization (still avoid logging `get_secret_value()`).

## References

*   [Settings](references/settings.py): a frozen settings model with a
    `SecretStr` field.
*   [pydantic-settings documentation](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)
