# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi']
# ///
"""Access-log middleware with per-route log levels."""

from collections.abc import Awaitable, Callable
import logging
from typing import Final

import fastapi

_QUIET: Final = frozenset({"/healthz"})
_access = logging.getLogger("app.access")


def register_access_log(app: fastapi.FastAPI) -> None:
    """Log requests at INFO and quiet routes at DEBUG."""

    @app.middleware("http")
    async def log_access(
        request: fastapi.Request,
        call_next: Callable[[fastapi.Request], Awaitable[fastapi.Response]],
    ) -> fastapi.Response:
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        finally:
            level = (
                logging.DEBUG if request.url.path in _QUIET else logging.INFO
            )
            _access.log(
                level,
                '"%s %s" %d',
                request.method,
                request.url.path,
                status_code,
            )
        return response
