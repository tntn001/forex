"""Trading cost model (FR-31) and account-currency conversion.

Prices on MT5 bars are Bid. Buying pays Ask = Bid + spread; selling receives Bid. The spread
for a bar comes from the measured spread profile by UTC hour (FR-05), never from the
broker's advertised average.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from fxlab.domain.symbols import SymbolSpec

HOURS = 24
ACCOUNT_CURRENCY = "USD"
# IC Markets Raw Spread MT5, published 2026-11-30; verify against the first statement (Q16).
# Charged per side and rounded UP to the cent: 0.01 lot pays 0.04, not 0.035 (Strategy Tester,
# 2026-11-30).
DEFAULT_COMMISSION_PER_LOT_SIDE = 3.5
# Adverse slippage on every market fill (entries, stop exits), in points (2 = 0.2 pip).
DEFAULT_SLIPPAGE_POINTS = 2.0


@dataclass(frozen=True, slots=True)
class CostModel:
    spread_points_by_hour: tuple[float, ...]  # index = UTC hour of the fill
    commission_per_lot_side: float = DEFAULT_COMMISSION_PER_LOT_SIDE
    slippage_points: float = DEFAULT_SLIPPAGE_POINTS
    swap_long_points: float = 0.0  # per lot per night, in points (SYMBOL_SWAP_MODE_POINTS)
    swap_short_points: float = 0.0
    triple_swap_weekday: int = 3  # MT5 numbering, 0 = Sunday; 3 = Wednesday

    def __post_init__(self) -> None:
        if len(self.spread_points_by_hour) != HOURS:
            raise ValueError("spread_points_by_hour needs one value per UTC hour")
        if min(self.spread_points_by_hour) < 0 or self.slippage_points < 0:
            raise ValueError("spread and slippage cannot be negative")
        if self.commission_per_lot_side < 0:
            raise ValueError("commission cannot be negative")

    @classmethod
    def for_symbol(
        cls,
        spec: SymbolSpec,
        spread_points_by_hour: tuple[float, ...],
        commission_per_lot_side: float = DEFAULT_COMMISSION_PER_LOT_SIDE,
        slippage_points: float = DEFAULT_SLIPPAGE_POINTS,
    ) -> CostModel:
        swap_in_points = 1  # SYMBOL_SWAP_MODE_POINTS
        if spec.swap_mode != swap_in_points:
            raise ValueError(f"{spec.symbol}: swap mode {spec.swap_mode} is not supported")
        return cls(
            spread_points_by_hour=spread_points_by_hour,
            commission_per_lot_side=commission_per_lot_side,
            slippage_points=slippage_points,
            swap_long_points=spec.swap_long,
            swap_short_points=spec.swap_short,
            triple_swap_weekday=spec.swap_rollover3days,
        )

    def stressed(self, factor: float) -> CostModel:
        """Spread and slippage multiplied by ``factor`` (the 2x cost test of section 5.6)."""
        return replace(
            self,
            spread_points_by_hour=tuple(s * factor for s in self.spread_points_by_hour),
            slippage_points=self.slippage_points * factor,
        )


def money_per_price_unit(spec: SymbolSpec, price: float) -> float:
    """Account-currency value of a 1.0 price move on 1 lot, at ``price``.

    Only the cases the MVP pairs need: quote currency = account currency (EURUSD, GBPUSD,
    AUDUSD) or base currency = account currency (USDJPY, converted at the pair's own price).
    """
    if spec.currency_profit == ACCOUNT_CURRENCY:
        return spec.contract_size
    if spec.currency_base == ACCOUNT_CURRENCY:
        return spec.contract_size / price
    raise ValueError(f"{spec.symbol}: no conversion from {spec.currency_profit} to USD")


def commission_money(lots: float, per_lot_side: float) -> float:
    """Commission for one side of a trade, rounded up to the cent like the broker."""
    return math.ceil(round(lots * per_lot_side * 100, 6)) / 100
