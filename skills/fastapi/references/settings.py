# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'pydantic-settings', 'uvicorn']
# ///
"""Service settings loaded once through BaseSettings."""

import logging
import sys

import fastapi
import pydantic_settings
import uvicorn


class Settings(pydantic_settings.BaseSettings):
    """Service runtime settings loaded once at startup."""

    title: str = "Service"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"


def create_app(settings: Settings) -> fastapi.FastAPI:
    """Create the FastAPI app from injected settings."""
    return fastapi.FastAPI(title=settings.title)


def main() -> None:
    """Load settings once and start the HTTP server."""
    settings = Settings()
    logging.basicConfig(level=settings.log_level, stream=sys.stdout)
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        access_log=False,
    )
