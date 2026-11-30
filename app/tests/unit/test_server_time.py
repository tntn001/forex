from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest

from fakes import utc
from fxlab.domain.server_time import (
    server_series_to_utc,
    server_to_utc,
    server_utc_offset,
    utc_series_to_server,
    utc_to_server,
)


@pytest.mark.parametrize(
    ("instant", "offset_hours"),
    [
        (utc(2026, 11, 30, 14), 2),  # measured on the demo server
        (utc(2026, 7, 1, 12), 3),
        # US DST 2026 starts Sunday 8 March 07:00 UTC and ends Sunday 1 November 06:00 UTC.
        (utc(2026, 3, 8, 6, 59), 2),
        (utc(2026, 3, 8, 7, 0), 3),
        (utc(2026, 11, 1, 5, 59), 3),
        (utc(2026, 11, 1, 6, 0), 2),
        # Europe changes on other dates (29 March, 25 October); the server must not follow it.
        (utc(2026, 3, 20, 12), 3),
        (utc(2026, 10, 28, 12), 3),
    ],
)
def test_offset_follows_us_dst(instant: datetime, offset_hours: int) -> None:
    assert server_utc_offset(instant) == timedelta(hours=offset_hours)
    assert utc_to_server(instant) == instant.replace(tzinfo=None) + timedelta(hours=offset_hours)


def test_week_opens_at_server_midnight_monday() -> None:
    # Winter: Monday 00:00 server = Sunday 22:00 UTC; summer: Sunday 21:00 UTC.
    assert server_to_utc(datetime(2026, 11, 30)) == utc(2026, 11, 29, 22)
    assert server_to_utc(datetime(2026, 7, 6)) == utc(2026, 7, 5, 21)


def test_round_trip_through_a_year_of_trading_hours() -> None:
    # Only the trading week round-trips: on Sunday morning, when New York falls back, two UTC
    # hours share one server time. The market is closed then, so no bar or tick has it.
    hours = pd.Series(pd.date_range("2026-01-01", "2027-01-01", freq="h", tz="UTC"))
    hours = hours[utc_series_to_server(hours).dt.day_of_week < 5].reset_index(drop=True)
    server = utc_series_to_server(hours)
    assert (server_series_to_utc(server) == hours).all()
    for i in range(0, len(hours), 997):
        instant = hours.iloc[i].to_pydatetime()
        assert server_to_utc(utc_to_server(instant)) == instant


def test_rejects_wrong_kind_of_datetime() -> None:
    with pytest.raises(ValueError, match="naive"):
        utc_to_server(datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="naive server time"):
        server_to_utc(utc(2026, 1, 1))
