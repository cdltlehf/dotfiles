---
name: fastapi
description: Conventions for FastAPI services. Use when writing or reviewing FastAPI routes, request and response bodies, OpenAPI schemas, or app setup.
---

# FastAPI

Project instructions take precedence over these conventions. Models follow
`pydantic`; settings follow `pydantic-settings`.

*   Request and response bodies MUST NOT subclass domain models.
*   Routes SHOULD convert between transport and domain models at the boundary.
*   Routes SHOULD follow [Google AIP](https://google.aip.dev/).
*   Shared clients SHOULD load once with
    `fastapi.Depends(..., scope="lifespan")`.
*   Apps SHOULD use a `create_app()` factory (plus module-level
    `app = create_app()`); tests SHOULD override dependencies on a fresh
    `create_app()` instance before entering `TestClient`.
*   Tests SHOULD check `/openapi.json` for `oneOf` and `discriminator` changes.

## References

*   [Request and tagged response](references/request_response.py): boundary
    conversion
*   [Lifespan dependencies](references/lifespan_dependencies.py):
    `scope="lifespan"` factory
*   [Tests](references/tests.py): `dependency_overrides` and `/openapi.json`
    checks
