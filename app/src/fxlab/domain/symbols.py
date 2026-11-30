"""Trading terms of a symbol as reported by the broker (FR-06)."""

from __future__ import annotations

from dataclasses import dataclass, fields

# Fields that move with the market price, so a change in them is not a change of terms.
_MARKET_DRIVEN = frozenset({"tick_value"})


@dataclass(frozen=True, slots=True)
class SymbolSpec:
    symbol: str
    digits: int
    point: float
    contract_size: float
    tick_value: float  # account currency per tick per lot; varies with price for USDJPY
    tick_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level: int
    freeze_level: int
    swap_long: float
    swap_short: float
    swap_mode: int
    swap_rollover3days: int  # weekday (0 = Sunday) on which triple swap is charged
    currency_base: str
    currency_profit: str
    currency_margin: str

    @property
    def pip_size(self) -> float:
        """One pip: 10 points on 3- and 5-digit quotes, one point otherwise."""
        return self.point * 10 if self.digits in (3, 5) else self.point

    def same_terms(self, other: SymbolSpec) -> bool:
        """True when nothing but market-driven values differ."""
        return all(
            getattr(self, f.name) == getattr(other, f.name)
            for f in fields(self)
            if f.name not in _MARKET_DRIVEN
        )
