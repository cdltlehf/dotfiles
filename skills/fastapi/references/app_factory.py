# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'httpx', 'pydantic-settings']
# ///
"""App factory with lifespan loading and Depends client injection."""

from collections.abc import AsyncGenerator
import contextlib
from typing import Annotated

import fastapi
import fastapi.concurrency
import httpx
import pydantic_settings


class Settings(pydantic_settings.BaseSettings):
    """Service runtime settings."""

    title: str = "Service"


def _load_data() -> dict[str, str]:
    return {"status": "ready"}


def get_client(request: fastapi.Request) -> httpx.AsyncClient:
    """Read the shared HTTP client stored on app state."""
    return request.app.state.client


type ClientDep = Annotated[httpx.AsyncClient, fastapi.Depends(get_client)]

router = fastapi.APIRouter()


@router.get("/healthz")
async def healthz(client: ClientDep) -> dict[str, bool]:
    """Readiness check using the injected shared client."""
    return {"client_open": not client.is_closed}


def create_app(
    settings: Settings,
    client: httpx.AsyncClient | None = None,
) -> fastapi.FastAPI:
    """Inject settings and optional test clients; manage runtime in lifespan."""

    @contextlib.asynccontextmanager
    async def lifespan(app: fastapi.FastAPI) -> AsyncGenerator[None]:
        app.state.data = await fastapi.concurrency.run_in_threadpool(_load_data)
        if client is not None:
            app.state.client = client
            yield
        else:
            async with httpx.AsyncClient() as managed_client:
                app.state.client = managed_client
                yield

    app = fastapi.FastAPI(title=settings.title, lifespan=lifespan)
    app.include_router(router)
    return app
