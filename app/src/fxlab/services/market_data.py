"""Market data use cases: update bars, sample spreads, create snapshots (FR-02 to FR-07)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

import pandas as pd

from fxlab.config import DataSettings
from fxlab.domain.symbols import SymbolSpec
from fxlab.marketdata.bars import H1, TIME
from fxlab.marketdata.ports import (
    BarStore,
    MarketDataGateway,
    MarketDataRepository,
    SnapshotRecord,
    SnapshotStore,
    TerminalStatus,
)
from fxlab.marketdata.quality import QualityReport, assess
from fxlab.marketdata.snapshot import content_hash
from fxlab.marketdata.spread import SpreadAccumulator, SpreadHourStats, spread_points

log = logging.getLogger(__name__)

Clock = Callable[[], datetime]


class MarketDataError(Exception):
    """A use case cannot proceed (no data, unknown symbol spec, ...)."""


@dataclass(frozen=True, slots=True)
class UpdateResult:
    symbol: str
    added: int
    revised: int
    spec_changed: bool
    first_bar: datetime | None
    last_bar: datetime | None


@dataclass(frozen=True, slots=True)
class StoredRange:
    symbol: str
    bars: int
    first_bar: datetime | None
    last_bar: datetime | None


@dataclass(frozen=True, slots=True)
class SnapshotResult:
    record: SnapshotRecord
    reports: list[QualityReport]
    created: bool  # False when identical data was already snapshotted


@dataclass(frozen=True, slots=True)
class SpreadProfile:
    symbol: str
    from_utc: datetime
    to_utc: datetime
    hours: list[SpreadHourStats]


def stored_range(bars: BarStore, symbol: str) -> StoredRange:
    """Bar count and first/last bar of the stored H1 history of ``symbol``."""
    frame = bars.read(symbol)
    if frame.empty:
        return StoredRange(symbol, 0, None, None)
    return StoredRange(
        symbol=symbol,
        bars=len(frame),
        first_bar=frame[TIME].iloc[0].to_pydatetime(),
        last_bar=frame[TIME].iloc[-1].to_pydatetime(),
    )


class MarketDataService:
    def __init__(  # noqa: PLR0913, PLR0917 - explicit dependencies, wired once in bootstrap
        self,
        gateway: MarketDataGateway,
        bars: BarStore,
        snapshots: SnapshotStore,
        repository: MarketDataRepository,
        settings: DataSettings,
        code_version: str,
        clock: Clock = lambda: datetime.now(UTC),
    ) -> None:
        self._gateway = gateway
        self._bars = bars
        self._snapshots = snapshots
        self._repo = repository
        self._settings = settings
        self._code_version = code_version
        self._clock = clock

    def close(self) -> None:
        self._gateway.close()

    def _symbols(self, symbols: Sequence[str] | None) -> tuple[str, ...]:
        return tuple(symbols) if symbols else self._settings.symbols

    # ------------------------------------------------------------------ terminal

    def terminal_status(self) -> TerminalStatus:
        return self._gateway.status(self._settings.symbols[0])

    # ------------------------------------------------------------------ bars

    def update(self, symbols: Sequence[str] | None = None) -> list[UpdateResult]:
        """Fetch closed H1 bars since the last stored one (or from history_start)."""
        return [self._update_symbol(symbol) for symbol in self._symbols(symbols)]

    def _record_spec(self, spec: SymbolSpec, now: datetime) -> bool:
        previous = self._repo.latest_symbol_spec(spec.symbol)
        if previous is not None and previous.same_terms(spec):
            return False
        self._repo.add_symbol_spec(spec, valid_from=now)
        if previous is not None:
            log.warning("symbol terms changed", extra={"symbol": spec.symbol})
        return True

    def _update_symbol(self, symbol: str) -> UpdateResult:
        now = self._clock()
        spec_changed = self._record_spec(self._gateway.symbol_spec(symbol), now)

        last = self._bars.last_time(symbol)
        if last is None:
            start = datetime.combine(self._settings.history_start, time(), tzinfo=UTC)
        else:
            start = last - timedelta(hours=self._settings.overlap_hours)
        # FR-03: only bars that closed at least close_delay ago; never the forming bar.
        closed_before = now - timedelta(seconds=self._settings.close_delay_seconds)
        fetched = self._gateway.h1_bars(symbol, start, closed_before)
        fetched = fetched[fetched[TIME] + H1 <= closed_before].reset_index(drop=True)

        stats = self._bars.upsert(symbol, fetched)
        if stats.revised:
            log.warning(
                "broker revised stored bars", extra={"symbol": symbol, "bars": stats.revised}
            )
        stored = self.stored_range(symbol)
        log.info(
            "bars updated",
            extra={"symbol": symbol, "added": stats.added, "revised": stats.revised},
        )
        return UpdateResult(
            symbol=symbol,
            added=stats.added,
            revised=stats.revised,
            spec_changed=spec_changed,
            first_bar=stored.first_bar,
            last_bar=stored.last_bar,
        )

    def stored_range(self, symbol: str) -> StoredRange:
        return stored_range(self._bars, symbol)

    def status(self, symbols: Sequence[str] | None = None) -> list[StoredRange]:
        return [self.stored_range(symbol) for symbol in self._symbols(symbols)]

    # ------------------------------------------------------------------ spreads

    def sample_spreads(
        self, symbols: Sequence[str] | None = None, days: int | None = None
    ) -> list[SpreadProfile]:
        """FR-05: hour-of-day spread distribution from the last ``days`` days of ticks."""
        days = days or self._settings.spread_sample_days
        end = self._clock().replace(minute=0, second=0, microsecond=0)
        start = end - timedelta(days=days)
        profiles = []
        for symbol in self._symbols(symbols):
            spec = self._gateway.symbol_spec(symbol)
            acc = SpreadAccumulator()
            day = start
            while day < end:  # one day per request keeps memory bounded
                ticks = self._gateway.ticks(symbol, day, min(day + timedelta(days=1), end))
                if not ticks.empty:
                    acc.add(ticks[TIME], spread_points(ticks["bid"], ticks["ask"], spec.point))
                day += timedelta(days=1)
            hours = acc.profile()
            if not hours:
                raise MarketDataError(f"no ticks for {symbol} between {start} and {end}")
            self._repo.add_spread_profile(symbol, self._clock(), start, end, hours)
            profiles.append(SpreadProfile(symbol, start, end, hours))
        return profiles

    # ------------------------------------------------------------------ snapshots

    def create_snapshot(
        self,
        symbols: Sequence[str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> SnapshotResult:
        """FR-07: freeze stored bars into an immutable, hashed snapshot with quality reports."""
        symbols = self._symbols(symbols)
        frames: dict[str, pd.DataFrame] = {}
        for symbol in symbols:
            frame = self._bars.read(symbol, start, end)
            if frame.empty:
                raise MarketDataError(f"no stored bars for {symbol} in the requested range")
            frames[symbol] = frame

        digest = content_hash(frames)
        existing = self._repo.snapshot_by_hash(digest)
        reports = []
        for symbol, frame in frames.items():
            spec = self._repo.latest_symbol_spec(symbol)
            if spec is None:
                raise MarketDataError(f"no symbol spec stored for {symbol}; run an update first")
            reports.append(assess(symbol, frame, spec.pip_size))
        if existing is not None:
            return SnapshotResult(existing, reports, created=False)

        key = digest[:16]
        location = self._snapshots.write(key, frames)
        record = SnapshotRecord(
            id=0,
            content_hash=digest,
            symbols=tuple(symbols),
            from_utc=min(f[TIME].iloc[0] for f in frames.values()).to_pydatetime(),
            to_utc=max(f[TIME].iloc[-1] for f in frames.values()).to_pydatetime(),
            bars=sum(len(f) for f in frames.values()),
            location=location,
            created_at=self._clock(),
            code_version=self._code_version,
        )
        record = self._repo.add_snapshot(record, reports)
        log.info("snapshot created", extra={"snapshot_id": record.id, "hash": digest})
        return SnapshotResult(record, reports, created=True)
