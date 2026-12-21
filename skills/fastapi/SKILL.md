---
name: fastapi
description: Conventions for FastAPI services. Use when writing or reviewing FastAPI routes, request and response bodies, OpenAPI docs, app setup, or service logs.
---

# FastAPI

Project instructions take precedence over these conventions. Models follow
the `pydantic` skill, and settings the `pydantic-settings` skill.

## Rules

### API boundary

*   Request and response bodies MUST NOT subclass domain models.
*   Routes SHOULD convert between transport and domain models at the boundary.
*   Responses SHOULD omit internal fields and log them instead.
*   Required fields SHOULD omit defaults (except `Literal` union
    discriminators).

### Routes and runtime

*   Routes SHOULD follow [Google AIP](https://google.aip.dev/).
*   Request bodies SHOULD define named OpenAPI examples per call pattern.
*   Routes SHOULD map shared domain errors to `http.HTTPStatus` codes via
    `app.exception_handler` and declare `responses=`.
*   Batch endpoints SHOULD return one result or error per item in order.
*   Shared clients and data SHOULD load once through lifespan dependencies
    (`fastapi.Depends(..., scope="lifespan")`).
*   A `create_app()` factory SHOULD build the app, with a module-level
    `app = create_app()` for the `fastapi` CLI. Tests SHOULD override
    dependencies on a fresh `create_app()` instance, so overrides never leak
    between tests.
*   Tests SHOULD verify schema changes against `/openapi.json` for `oneOf` and
    `discriminator`.
*   Services SHOULD log one line per event to stdout via `LOG_LEVEL`, and log
    payloads at `DEBUG` without personal data.

## References

*   [Request and tagged response](references/request_response.py): route
    conversion and discriminated union responses.
*   [OpenAPI examples](https://fastapi.tiangolo.com/tutorial/schema-extra-example/#using-the-openapi-examples-parameter):
    named examples per call pattern.
*   [Exception handlers](references/exception_handlers.py): app-level mapping of
    shared domain errors.
*   [Batch endpoints](references/batch_endpoints.py): per-item error handling in
    order.
*   [Lifespan dependencies](references/lifespan_dependencies.py): app factory
    with a shared client and data.
*   [Settings](https://fastapi.tiangolo.com/advanced/settings/): a cached
    `get_settings` dependency that tests override.
*   [Tests](references/tests.py): `TestClient`, `dependency_overrides`,
    `MockTransport`, and `/openapi.json` checks.
*   [Access logs](references/access_logs.py): middleware logging with quiet
    routes at `DEBUG`.
