"""IC Markets MT5 server time <-> UTC (NFR-11).

The server clock runs at New York time + 7 hours: UTC+2 in the northern winter and UTC+3
while US daylight saving time is in effect, so the trading week always starts at server
Monday 00:00 and ends at Friday 24:00. The offset must follow the US DST rules, never a
fixed number of hours (section 3.3 of the requirements).

MT5 reports bar and tick times as the server wall clock encoded as if it were UTC, and it
reads request datetimes the same way.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NEW_YORK = ZoneInfo("America/New_York")
SERVER_MINUS_NEW_YORK = timedelta(hours=7)


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None:
        raise ValueError(f"expected a timezone-aware datetime, got naive {value!r}")


def utc_to_server(value: datetime) -> datetime:
    """UTC instant -> naive server wall-clock time."""
    _require_utc(value)
    return value.astimezone(NEW_YORK).replace(tzinfo=None) + SERVER_MINUS_NEW_YORK


def server_to_utc(value: datetime) -> datetime:
    """Naive server wall-clock time -> UTC instant.

    The server clock is continuous across New York's DST changes except on Sunday morning,
    when the market is closed: there, ambiguous times resolve to DST and skipped times move
    forward, the same choice the vectorised version makes.
    """
    if value.tzinfo is not None:
        raise ValueError(f"expected a naive server time, got {value!r}")
    stamp = pd.Timestamp(value - SERVER_MINUS_NEW_YORK).tz_localize(
        NEW_YORK, ambiguous=True, nonexistent="shift_forward"
    )
    return stamp.tz_convert(UTC).to_pydatetime()


def server_utc_offset(value: datetime) -> timedelta:
    """Server offset from UTC at a UTC instant: +2h or +3h."""
    _require_utc(value)
    offset = value.astimezone(NEW_YORK).utcoffset()
    assert offset is not None  # noqa: S101 - zoneinfo always yields an offset for aware values
    return offset + SERVER_MINUS_NEW_YORK


def server_series_to_utc(server: pd.Series) -> pd.Series:
    """Vectorised :func:`server_to_utc` for a naive datetime64 series."""
    local = server - SERVER_MINUS_NEW_YORK
    return local.dt.tz_localize(
        NEW_YORK, ambiguous=np.ones(len(local), dtype=bool), nonexistent="shift_forward"
    ).dt.tz_convert(UTC)


def utc_series_to_server(utc: pd.Series) -> pd.Series:
    """Vectorised :func:`utc_to_server` for a UTC datetime64 series."""
    server: pd.Series = utc.dt.tz_convert(NEW_YORK).dt.tz_localize(None) + SERVER_MINUS_NEW_YORK
    return server
