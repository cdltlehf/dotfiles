# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi>=0.166', 'httpx2', 'pytest']
# ///
"""Route and OpenAPI schema tests with overridden lifespan dependencies."""

from collections.abc import AsyncIterator, Callable
import http

import fastapi
import fastapi.testclient
import httpx2


def test_create_item(
    create_app: Callable[[], fastapi.FastAPI],
    get_client: Callable[[], AsyncIterator[httpx2.AsyncClient]],
) -> None:
    """Override the shared client on a fresh app, then call the routes."""

    async def fake_client() -> AsyncIterator[httpx2.AsyncClient]:
        client = httpx2.AsyncClient(
            transport=httpx2.MockTransport(
                lambda _request: httpx2.Response(http.HTTPStatus.OK, json={}),
            ),
        )
        try:
            yield client
        finally:
            await client.aclose()

    app = create_app()
    # FastAPI resolves lifespan dependencies at startup, so override first.
    app.dependency_overrides[get_client] = fake_client
    with fastapi.testclient.TestClient(app) as client:
        health = client.get("/healthz")
        if health.json() != {"status": "ready", "client_open": True}:
            raise AssertionError(health.text)
        # Assumes create_app() also includes the request_response.py router.
        response = client.post("/v1/items", json={"name": "widget"})
        if response.status_code != http.HTTPStatus.OK:
            raise AssertionError(response.text)
        # Verify oneOf and discriminator in /openapi.json.
        schema = client.get("/openapi.json").json()
        response_schema = schema["components"]["schemas"]["ItemResponse"]
        if (
            "oneOf" not in response_schema
            or "discriminator" not in response_schema
        ):
            raise AssertionError(response_schema)
