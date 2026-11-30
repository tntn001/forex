from __future__ import annotations

from dataclasses import replace

import pytest

from fakes import EURUSD
from fxlab.backtest.costs import CostModel, commission_money, money_per_price_unit
from fxlab.backtest.sizing import SizingResult, position_size

USDJPY = replace(
    EURUSD, symbol="USDJPY", digits=3, point=0.001, currency_base="USD", currency_profit="JPY"
)
FLAT = (1.0,) * 24


def size(sl_distance: float, equity: float = 100.0, max_lot: float | None = 0.01) -> SizingResult:
    return position_size(
        spec=EURUSD,
        equity=equity,
        risk_fraction=0.025,
        sl_distance=sl_distance,
        price=1.1,
        commission_per_lot_side=3.5,
        max_lot=max_lot,
    )


def test_money_per_price_unit_converts_to_usd() -> None:
    assert money_per_price_unit(EURUSD, 1.1) == 100_000
    assert money_per_price_unit(USDJPY, 150.0) == pytest.approx(100_000 / 150)
    with pytest.raises(ValueError, match="no conversion"):
        money_per_price_unit(replace(EURUSD, currency_profit="GBP"), 0.85)


def test_cost_model_validation() -> None:
    with pytest.raises(ValueError, match="one value per UTC hour"):
        CostModel((1.0,) * 23)
    with pytest.raises(ValueError, match="negative"):
        CostModel(FLAT, slippage_points=-1)
    with pytest.raises(ValueError, match="commission"):
        CostModel(FLAT, commission_per_lot_side=-1)


def test_cost_model_for_symbol_takes_swaps_and_stress_scales_spread_and_slippage() -> None:
    model = CostModel.for_symbol(EURUSD, FLAT)
    assert (model.swap_long_points, model.swap_short_points) == (-7.9, 1.2)
    assert model.commission_per_lot_side == 3.5
    stressed = model.stressed(2.0)
    assert stressed.spread_points_by_hour == (2.0,) * 24
    assert stressed.slippage_points == 2 * model.slippage_points
    assert stressed.commission_per_lot_side == model.commission_per_lot_side
    with pytest.raises(ValueError, match="swap mode"):
        CostModel.for_symbol(replace(EURUSD, swap_mode=2), FLAT)


def test_size_rounds_down_to_the_lot_step() -> None:
    # 10 pip SL: 100 USD/lot + 7 USD round-trip commission; budget 2.5 USD -> 0.0233 -> 0.02
    result = size(0.0010, max_lot=None)
    assert result.lots == 0.02
    assert result.risk_money == pytest.approx(0.02 * 107)
    assert result.rejected is None


def test_size_is_capped_by_max_lot() -> None:
    assert size(0.0010).lots == 0.01


def test_size_rejects_when_min_lot_risks_too_much() -> None:
    # 25 pip SL at 0.01 lot = 2.5 + 0.08 commission > 2.5 budget (commission counts, RK-01)
    result = size(0.0025)
    assert (result.lots, result.rejected) == (0.0, "risk_too_high")
    assert result.risk_money == pytest.approx(2.58)
    assert size(0.0024).lots == 0.01


def test_size_rejects_bad_inputs() -> None:
    assert size(0.0).rejected == "invalid_sl"
    assert size(float("nan")).rejected == "invalid_sl"
    assert size(0.001, equity=0.0).rejected == "no_equity"


def test_size_for_usdjpy_uses_the_fill_price() -> None:
    result = position_size(
        spec=USDJPY,
        equity=100.0,
        risk_fraction=0.025,
        sl_distance=0.30,  # 30 pip at 150.00 = 2.0 USD at 0.01 lot
        price=150.0,
        commission_per_lot_side=3.5,
        max_lot=0.01,
    )
    assert result.lots == 0.01
    assert result.risk_money == pytest.approx(2.0 + 0.08)


def test_commission_is_rounded_up_to_the_cent_per_side() -> None:
    assert commission_money(0.01, 3.5) == 0.04
    assert commission_money(0.02, 3.5) == 0.07
    assert commission_money(0.03, 3.5) == 0.11
    assert commission_money(0.01, 0.0) == 0.0


def test_size_steps_down_when_rounded_commission_breaks_the_budget() -> None:
    # 0.03 lot: 2.286 + 2 x 0.105 = 2.496 fits, but the broker charges 2 x 0.11 -> 2.506
    result = size(0.000762, max_lot=None)
    assert result.lots == 0.02
    assert result.risk_money == pytest.approx(0.02 * 76.2 + 0.14)
