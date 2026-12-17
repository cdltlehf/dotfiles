---
name: fastapi
description: Conventions for FastAPI services. Use when writing or reviewing FastAPI routes, request and response bodies, OpenAPI docs, app setup, or service logs.
---

# FastAPI

Project instructions take precedence over these conventions. Models follow
the `pydantic` skill.

## Rules

### API boundary

*   Request and response bodies MUST NOT subclass domain models.
*   Routes SHOULD convert between transport and domain models at the boundary.
*   Responses SHOULD omit internal fields and log them instead.
*   Required fields SHOULD omit defaults (except `Literal` union
    discriminators).
*   Breaking schema changes MUST include `BREAKING CHANGE:` in the commit.

### Routes and runtime

*   Routes SHOULD follow `AIP-133` (`POST /v1/<resources>`), `AIP-233`
    (`POST /v1/<resources>:batchCreate`), and `AIP-136`
    (`POST /v1/<resources>[/<id>]:<verb>`).
*   Request bodies SHOULD define named OpenAPI examples per call pattern.
*   Routes SHOULD map shared domain errors to `http.HTTPStatus` codes via
    `app.exception_handler` and declare `responses=`.
*   Batch endpoints SHOULD return one result or error per item in order.
*   Configuration SHOULD load once through a `pydantic_settings.BaseSettings`
    model passed into `create_app`.
*   Shared clients and data SHOULD load once in `lifespan` (or be injected
    into `create_app` for testing), and routes SHOULD read them via
    `fastapi.Depends`.
*   Tests SHOULD verify schema changes against `/openapi.json` for `oneOf` and
    `discriminator`.
*   Services SHOULD log one line per event to stdout via `LOG_LEVEL`, and log
    payloads at `DEBUG` without personal data.

## References

*   [Request and tagged response](references/request_response.py): route
    conversion and discriminated union responses.
*   [OpenAPI examples](references/openapi_examples.py): named examples per call
    pattern.
*   [Exception handlers](references/exception_handlers.py): app-level mapping of
    shared domain errors.
*   [Batch endpoints](references/batch_endpoints.py): per-item error handling in
    order.
*   [Settings](references/settings.py): `BaseSettings` loaded once at startup.
*   [App factory and lifespan](references/app_factory.py): client injection and
    `lifespan` setup.
*   [Tests](references/tests.py): `ASGITransport`, `MockTransport`, and
    `/openapi.json` checks.
*   [Access logs](references/access_logs.py): middleware logging with quiet
    routes at `DEBUG`.
