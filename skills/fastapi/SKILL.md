---
name: fastapi
description: Conventions for FastAPI services. Use when writing or reviewing FastAPI routes, request and response bodies, OpenAPI schemas, or app setup.
---

# FastAPI

Project instructions take precedence over these conventions. (For model and
settings conventions, see `pydantic` and `pydantic-settings`.)

*   Request and response bodies MUST NOT subclass domain models.
*   Routes SHOULD convert between transport and domain models at the boundary.
*   Routes SHOULD follow [Google AIP](https://google.aip.dev/), except domain
    rejections MAY return a tagged union (`oneOf` with `discriminator`) with
    `200 OK` when callers branch on structured outcomes.
*   Shared clients SHOULD load once with
    `fastapi.Depends(..., scope="lifespan")` (FastAPI `>=0.166`; on earlier
    versions, manage the client in the app's `lifespan` context manager).
*   Apps SHOULD use a `create_app()` factory (plus module-level
    `app = create_app()`); tests SHOULD override dependencies on a fresh
    `create_app()` instance before entering `TestClient`.
*   Tests SHOULD check `/openapi.json` for `oneOf` and `discriminator` changes.

## References

*   [Request and tagged response](references/request_response.py): boundary
    conversion
*   [Lifespan dependencies](references/lifespan_dependencies.py):
    `scope="lifespan"` factory
*   [Tests](references/tests.py): standalone `dependency_overrides`, `/health`,
    and `/openapi.json` checks
