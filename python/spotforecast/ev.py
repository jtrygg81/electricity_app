"""Reusable charging-optimisation interface (EV / any shiftable load).

`PriceSeries` is the contract a future charging module consumes: per-period expected price and
interval bounds, with a flag telling published prices from forecasts.  The Android app implements
the same contract in Kotlin (fi.spotforecast.app.domain.ChargingPlanner)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class PriceSeries:
    start: pd.DatetimeIndex          # UTC, 15-min periods
    p50: np.ndarray                  # EUR/MWh
    lo: np.ndarray
    hi: np.ndarray
    is_actual: np.ndarray            # True = published day-ahead price


@dataclass
class ChargingPlan:
    periods: list[pd.Timestamp]
    energy_kwh: float
    expected_cost_eur: float
    cost_lo_eur: float
    cost_hi_eur: float
    share_published: float


def plan_charging(ps: PriceSeries, energy_kwh: float, power_kw: float, earliest: pd.Timestamp,
                  deadline: pd.Timestamp, risk_aversion: float = 0.0, contiguous: bool = False) -> ChargingPlan:
    """Choose 15-min periods minimising expected cost (+ risk_aversion × upper-bound cost).

    Spot energy cost only (VAT 0); add taxes/margins in the presentation layer."""
    per_kwh = power_kw * 0.25
    need = int(np.ceil(energy_kwh / per_kwh))
    m = (ps.start >= earliest) & (ps.start < deadline)
    idx = np.where(m)[0]
    if len(idx) < need:
        raise ValueError(f"Only {len(idx)} periods before deadline; {need} needed")
    score = ps.p50[idx] + risk_aversion * (ps.hi[idx] - ps.p50[idx])
    if contiguous:
        csum = np.convolve(score, np.ones(need), "valid")
        k = int(np.argmin(csum))
        chosen = idx[k:k + need]
    else:
        chosen = np.sort(idx[np.argsort(score)[:need]])
    kwh = np.full(len(chosen), per_kwh)
    kwh[-1] = energy_kwh - per_kwh * (need - 1)
    eur = lambda arr: float(np.sum(arr[chosen] / 1000.0 * kwh))
    return ChargingPlan(periods=list(ps.start[chosen]), energy_kwh=energy_kwh, expected_cost_eur=eur(ps.p50),
                        cost_lo_eur=eur(ps.lo), cost_hi_eur=eur(ps.hi),
                        share_published=float(np.mean(ps.is_actual[chosen])))
