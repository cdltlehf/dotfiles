---
name: pydantic-settings
description: Conventions for pydantic-settings. Use when loading configuration or secrets from environment variables in Python.
---

# pydantic-settings

Project instructions take precedence over these conventions. Models follow
the `pydantic` skill.

## Rules

* Secret fields SHOULD use `pydantic.SecretStr`.

## References

* [Settings](references/settings.py): a `SecretStr` field.
