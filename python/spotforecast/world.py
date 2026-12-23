"""`World` – the single data container consumed by feature building, backtesting and forecasting.

Both the live data assembler (assemble.py) and the synthetic generator (synthetic.py) produce a
World, so every downstream step is identical for real and synthetic data.

Conventions
-----------
* `hourly`: UTC hourly index.  Observed quantities only (prices, actual production...).  These are
  used exclusively as LAGGED features (known at issue time).
* `wx_fc[var]`: ndarray (n_hours, MAX_VINTAGE).  Column N-1 holds the weather forecast for the
  valid hour issued N×24 h earlier (Open-Meteo "previous_dayN" semantics).
* `official`: day-ahead official forecasts published on D-1 at `official_pub_hour_local`
  (Fingrid 165/246/248 or ENTSO-E A65/A69) – NaN where unavailable.
* `events`: outage/maintenance messages with publication times (nuclear, interconnectors).
* `slow`: low-frequency series indexed by the time they become KNOWN (reservoir, fuels).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

MAX_VINTAGE = 8
WX_VARS = ("temp_w", "wind100_w", "rad_w", "temp_vaasa", "wind10_vaasa")


@dataclass
class World:
    hourly: pd.DataFrame
    price15: pd.Series
    wx_fc: dict[str, np.ndarray]
    official: pd.DataFrame
    events: pd.DataFrame
    slow: pd.DataFrame
    nominal: dict = field(default_factory=dict)  # nominal capacities (nuclear_mw, imp_cap, exp_cap)
    meta: dict = field(default_factory=dict)

    @property
    def index(self) -> pd.DatetimeIndex:
        return self.hourly.index

    def validate(self) -> list[str]:
        problems = []
        idx = self.hourly.index
        if idx.tz is None or str(idx.tz) != "UTC":
            problems.append("hourly index must be UTC")
        if not idx.is_monotonic_increasing or idx.has_duplicates:
            problems.append("hourly index must be sorted and unique")
        for k, a in self.wx_fc.items():
            if a.shape[0] != len(idx):
                problems.append(f"wx_fc[{k}] length mismatch")
        for c in ("price",):
            if c not in self.hourly:
                problems.append(f"missing column {c}")
        return problems
