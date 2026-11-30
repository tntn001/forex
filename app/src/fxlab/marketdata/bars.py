"""H1 bar frames: one schema shared by the gateway, the store, snapshots and research."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

TIME = "time_utc"  # bar open time, UTC
H1 = timedelta(hours=1)

# Column order and dtypes are part of the snapshot hash: change them only with a new
# snapshot format version.
BAR_DTYPES: dict[str, str] = {
    TIME: "datetime64[ns, UTC]",
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "tick_volume": "int64",
    "spread": "int32",  # points, as reported on the bar by MT5
}
BAR_COLUMNS = tuple(BAR_DTYPES)


@dataclass(frozen=True, slots=True)
class MergeStats:
    added: int
    revised: int


def empty_bars() -> pd.DataFrame:
    return pd.DataFrame({col: pd.Series(dtype=dtype) for col, dtype in BAR_DTYPES.items()})


def normalize_bars(frame: pd.DataFrame) -> pd.DataFrame:
    """Select and cast the bar columns, sort by time. Duplicated times are left in place."""
    missing = set(BAR_COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f"bar frame lacks columns {sorted(missing)}")
    out = frame.loc[:, list(BAR_COLUMNS)].astype(BAR_DTYPES)
    return out.sort_values(TIME, kind="stable").reset_index(drop=True)


def validate_bars(frame: pd.DataFrame) -> None:
    """Raise ValueError unless the frame has the exact schema, sorted unique times."""
    if tuple(frame.columns) != BAR_COLUMNS:
        raise ValueError(f"bar columns {tuple(frame.columns)} != {BAR_COLUMNS}")
    for col, dtype in BAR_DTYPES.items():
        if str(frame[col].dtype) != dtype:
            raise ValueError(f"column {col} has dtype {frame[col].dtype}, expected {dtype}")
    times = frame[TIME]
    if not times.is_monotonic_increasing or times.duplicated().any():
        raise ValueError("bar times must be strictly increasing")


def merge_bars(existing: pd.DataFrame, new: pd.DataFrame) -> tuple[pd.DataFrame, MergeStats]:
    """Upsert ``new`` into ``existing`` by bar time; values in ``new`` win."""
    validate_bars(existing)
    validate_bars(new)
    old = existing.set_index(TIME)
    upd = new.set_index(TIME)
    common = old.index.intersection(upd.index)
    revised = int((old.loc[common] != upd.loc[common]).any(axis=1).sum())
    added = len(upd.index.difference(old.index))
    parts = [frame for frame in (old.drop(index=common), upd) if not frame.empty]
    merged = pd.concat(parts).sort_index().reset_index() if parts else existing
    return normalize_bars(merged), MergeStats(added=added, revised=revised)
