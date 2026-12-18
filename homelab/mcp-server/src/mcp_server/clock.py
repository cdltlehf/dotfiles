# SPDX-License-Identifier: Beerware
"""Time zone and clock tool for mcp-server."""

import datetime as dt
from typing import Annotated
import zoneinfo

import pydantic

from mcp_server import tool

_TIMEZONE_FIELD = pydantic.Field(
    description="IANA time zone (e.g. 'Asia/Seoul').",
)


class CurrentTimeResult(pydantic.BaseModel):
    """Represents the current local date, time, and weekday."""

    timezone: str
    iso_datetime: str
    weekday: str


def get_current_time(
    timezone: Annotated[str, _TIMEZONE_FIELD] = "UTC",
) -> CurrentTimeResult:
    """Return the current date, time, and weekday for an IANA time zone."""
    try:
        tz = zoneinfo.ZoneInfo(timezone)
    except zoneinfo.ZoneInfoNotFoundError as error:
        raise ValueError(f"Unknown time zone: {timezone}") from error
    now = dt.datetime.now(tz=tz)
    return CurrentTimeResult(
        timezone=timezone,
        iso_datetime=now.isoformat(),
        weekday=now.strftime("%A"),
    )


def build_tools() -> tuple[tool.Tool, ...]:
    """Build clock tools."""
    return (get_current_time,)
