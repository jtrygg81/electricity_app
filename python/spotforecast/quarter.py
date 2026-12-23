"""15-minute resolution.

Historical prices before 2025-10-01 are hourly, so models are trained on HOURLY mean prices (a
consistent target across the whole history).  The quarter-hour shape inside each hour is
learned from the most recent `days` of 15-minute prices (only those published at issue time) as
the mean deviation of each quarter from its hourly mean, by local hour and quarter.  Validation
compares this with a flat (step) hourly forecast; the shape is used only if it helps."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from .timeutils import HEL


def learn_shape(price15: pd.Series, until_day: dt.date, days: int = 60, min_days: int = 28) -> pd.DataFrame | None:
    loc = price15.index.tz_convert(HEL)
    d = np.asarray(loc.date)
    m = (d <= until_day) & (d > until_day - dt.timedelta(days=days))
    s = price15[m]
    if s.empty:
        return None
    hour_mean = s.groupby(s.index.floor("h")).transform("mean")
    dev = s - hour_mean
    l = dev.index.tz_convert(HEL)
    nonflat = dev.groupby(np.asarray(l.date)).apply(lambda x: np.nanstd(x) > 1e-6)
    if nonflat.sum() < min_days:
        return None
    keep = np.isin(np.asarray(l.date), nonflat[nonflat].index)
    dev = dev[keep]
    l = dev.index.tz_convert(HEL)
    tab = dev.groupby([l.hour, l.minute // 15]).median().unstack()
    return tab


def expand(hourly_pred: pd.Series, shape: pd.DataFrame | None) -> pd.Series:
    idx15 = pd.date_range(hourly_pred.index[0], hourly_pred.index[-1] + pd.Timedelta(minutes=45), freq="15min")
    base = hourly_pred.reindex(idx15, method="ffill")
    if shape is None:
        return base
    l = idx15.tz_convert(HEL)
    adj = np.array([shape.at[h, q] if (h in shape.index and q in shape.columns) else 0.0
                    for h, q in zip(l.hour, l.minute // 15)])
    return base + np.nan_to_num(adj)
