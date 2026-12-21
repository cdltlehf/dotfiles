# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi>=0.166', 'httpx2']
# ///
"""App factory with shared clients and data in lifespan dependencies."""

from collections.abc import AsyncIterator
from typing import Annotated

import fastapi
import httpx2


def load_data() -> dict[str, str]:
    """Load shared data once at startup."""
    return {"status": "ready"}


async def get_client() -> AsyncIterator[httpx2.AsyncClient]:
    """Open one HTTP client at startup and close it at shutdown."""
    client = httpx2.AsyncClient()
    try:
        yield client
    finally:
        await client.aclose()


type DataDep = Annotated[
    dict[str, str],
    fastapi.Depends(load_data, scope="lifespan"),
]
type ClientDep = Annotated[
    httpx2.AsyncClient,
    fastapi.Depends(get_client, scope="lifespan"),
]

router = fastapi.APIRouter()


@router.get("/healthz")
async def healthz(data: DataDep, client: ClientDep) -> dict[str, str | bool]:
    """Readiness check using the shared data and client."""
    return {"status": data["status"], "client_open": not client.is_closed}


def create_app() -> fastapi.FastAPI:
    """Create a fresh app, so each test can hold its own overrides."""
    app = fastapi.FastAPI()
    app.include_router(router)
    return app


app = create_app()
