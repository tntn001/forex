"""Position size from % risk (FR-33, RK-01, RK-05). Must stay identical to the EA's RiskGuard.

risk at SL = lots * (SL distance * value per price unit) + round-trip commission.
Lots are rounded DOWN to the lot step; below the minimum lot the signal is dropped, never
rounded up.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from fxlab.backtest.costs import money_per_price_unit
from fxlab.domain.symbols import SymbolSpec

# Guards the floor against 0.02999999 style float artefacts.
_EPSILON = 1e-9


@dataclass(frozen=True, slots=True)
class SizingResult:
    lots: float  # 0.0 when rejected
    risk_money: float  # loss at SL including round-trip commission, at ``lots``
    rejected: str | None = None  # reason when lots == 0


def position_size(  # noqa: PLR0913 - every input is a separate, explicit rule parameter
    *,
    spec: SymbolSpec,
    equity: float,
    risk_fraction: float,
    sl_distance: float,
    price: float,
    commission_per_lot_side: float,
    max_lot: float | None,
) -> SizingResult:
    if sl_distance <= 0 or not math.isfinite(sl_distance):
        return SizingResult(0.0, 0.0, "invalid_sl")
    if equity <= 0:
        return SizingResult(0.0, 0.0, "no_equity")
    loss_per_lot = sl_distance * money_per_price_unit(spec, price) + 2 * commission_per_lot_side
    budget = equity * risk_fraction
    steps = math.floor(budget / loss_per_lot / spec.volume_step + _EPSILON)
    lots = round(steps * spec.volume_step, 8)
    cap = min(spec.volume_max, max_lot) if max_lot is not None else spec.volume_max
    lots = min(lots, cap)
    if lots < spec.volume_min - _EPSILON:
        return SizingResult(0.0, round(spec.volume_min * loss_per_lot, 8), "risk_too_high")
    return SizingResult(lots, lots * loss_per_lot)
