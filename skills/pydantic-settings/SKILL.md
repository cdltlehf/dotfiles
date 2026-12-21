---
name: pydantic-settings
description: Conventions for pydantic-settings. Use when loading configuration or secrets from environment variables in Python.
---

# pydantic-settings

Project instructions take precedence over these conventions. Models follow
the `pydantic` skill.

## Rules

*   Configuration SHOULD load once at the entry point through a
    `pydantic_settings.BaseSettings` model and be passed to its consumers.
*   Secret fields SHOULD use `pydantic.SecretStr`.

## References

*   [Settings](references/settings.py): `BaseSettings` loaded once at the
    entry point, with a `SecretStr` field.
