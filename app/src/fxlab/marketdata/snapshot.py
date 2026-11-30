"""Content hash of a data snapshot (FR-07).

The hash covers the raw column values in a fixed byte layout, not the Parquet files, so it
does not change with the Parquet library version or compression settings.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping

import pandas as pd

from fxlab.marketdata.bars import BAR_COLUMNS, TIME, validate_bars

SNAPSHOT_FORMAT = 1

_HASH_DTYPES = {
    TIME: "<i8",  # nanoseconds since the epoch, UTC
    "open": "<f8",
    "high": "<f8",
    "low": "<f8",
    "close": "<f8",
    "tick_volume": "<i8",
    "spread": "<i4",
}


def content_hash(frames: Mapping[str, pd.DataFrame]) -> str:
    digest = hashlib.sha256(f"fxlab-snapshot-v{SNAPSHOT_FORMAT}".encode())
    for symbol in sorted(frames):
        frame = frames[symbol]
        validate_bars(frame)
        digest.update(f"|{symbol}|{len(frame)}|".encode())
        for col in BAR_COLUMNS:
            values = frame[col]
            if col == TIME:
                values = values.dt.tz_convert("UTC").dt.tz_localize(None)
                array = values.to_numpy(dtype="datetime64[ns]").view("<i8")
            else:
                array = values.to_numpy().astype(_HASH_DTYPES[col], copy=False)
            digest.update(array.tobytes())
    return digest.hexdigest()
