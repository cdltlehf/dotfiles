# /// script
# requires-python = ">=3.13"
# dependencies = ['fastapi', 'pydantic']
# ///
"""Shared app-level domain exception handlers and OpenAPI responses."""

import http

import fastapi
import fastapi.responses
import pydantic


class ErrorDetail(pydantic.BaseModel):
    """Error response schema for OpenAPI documentation."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    detail: str


def register_exception_handlers(app: fastapi.FastAPI) -> None:
    """Map shared domain errors once at app level."""

    @app.exception_handler(LookupError)
    def _handle_lookup(
        _request: fastapi.Request,
        error: LookupError,
    ) -> fastapi.responses.JSONResponse:
        return fastapi.responses.JSONResponse(
            status_code=http.HTTPStatus.NOT_FOUND,
            content={"detail": str(error)},
        )


router = fastapi.APIRouter()


@router.get(
    "/v1/items/{item_id}",
    responses={http.HTTPStatus.NOT_FOUND: {"model": ErrorDetail}},
)
async def get_item(item_id: str) -> dict[str, str]:
    """Fetch an item and document its error responses."""
    return {"id": item_id}
