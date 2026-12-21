# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi>=0.166', 'httpx2', 'pydantic', 'pytest']
# ///
"""Route, lifespan override, and OpenAPI schema tests."""

from collections.abc import AsyncIterator
import http
import sys

import fastapi
import fastapi.testclient
import httpx2
import lifespan_dependencies
import request_response


def _build_app() -> fastapi.FastAPI:
    app = lifespan_dependencies.create_app()
    app.include_router(request_response.router)
    return app


def test_health_uses_overridden_client() -> None:
    """Override the shared client on a fresh app before entering TestClient."""
    used = False

    async def fake_client() -> AsyncIterator[httpx2.AsyncClient]:
        nonlocal used
        used = True
        client = httpx2.AsyncClient(
            transport=httpx2.MockTransport(
                lambda _request: httpx2.Response(http.HTTPStatus.OK, json={}),
            ),
        )
        try:
            yield client
        finally:
            await client.aclose()

    app = _build_app()
    # FastAPI resolves lifespan dependencies at startup, so override first.
    app.dependency_overrides[lifespan_dependencies.get_client] = fake_client
    with fastapi.testclient.TestClient(app) as client:
        if not used:
            raise AssertionError("fake_client override was not used")
        health = client.get("/health")
        if health.json() != {"status": "ready", "client_open": True}:
            raise AssertionError(health.text)


def test_create_item_and_openapi() -> None:
    """Verify the tagged union response payload and OpenAPI discriminator."""
    with fastapi.testclient.TestClient(_build_app()) as client:
        response = client.post("/v1/items", json={"name": "widget"})
        if response.status_code != http.HTTPStatus.OK:
            raise AssertionError(response.text)
        if response.json() != {"status": "created", "id": "widget"}:
            raise AssertionError(response.text)
        schema = client.get("/openapi.json").json()
        response_schema = schema["components"]["schemas"]["ItemResponse"]
        if (
            "oneOf" not in response_schema
            or response_schema.get("discriminator", {}).get("propertyName")
            != "status"
        ):
            raise AssertionError(response_schema)


if __name__ == "__main__":
    import pytest

    sys.exit(pytest.main([__file__]))
