# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'httpx']
# ///
"""Route and OpenAPI schema testing with ASGITransport and MockTransport."""

from collections.abc import Callable
import http

import fastapi
import httpx


async def test_create_item(
    create_app: Callable[[httpx.AsyncClient], fastapi.FastAPI],
) -> None:
    """Exercise routes via ASGITransport and fake clients via MockTransport."""
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(http.HTTPStatus.OK, json={}),
        ),
    ) as fake_client:
        app = create_app(fake_client)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client,
        ):
            health = await client.get("/healthz")
            if health.status_code != http.HTTPStatus.OK:
                raise AssertionError(health.text)
            response = await client.post("/v1/items", json={"name": "widget"})
            if response.status_code != http.HTTPStatus.OK:
                raise AssertionError(response.text)
            # Verify oneOf and discriminator in /openapi.json.
            schema = await client.get("/openapi.json")
            if schema.status_code != http.HTTPStatus.OK:
                raise AssertionError(schema.text)
            response_schema = schema.json()["components"]["schemas"][
                "ItemResponse"
            ]
            if (
                "oneOf" not in response_schema
                or "discriminator" not in response_schema
            ):
                raise AssertionError(response_schema)
