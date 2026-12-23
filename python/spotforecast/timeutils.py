"""Time handling: UTC internally, Europe/Helsinki for calendars; DST-safe delivery days."""
from __future__ import annotations

import datetime as dt
import logging
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .config import HELSINKI

log = logging.getLogger(__name__)
HEL = ZoneInfo(HELSINKI)
UTC = dt.timezone.utc


def to_utc(ts) -> pd.DatetimeIndex | pd.Timestamp:
    """Convert timestamps to tz-aware UTC. Naive input is REJECTED (ambiguous around DST)."""
    if isinstance(ts, (pd.Series, pd.Index, list, np.ndarray)):
        idx = pd.DatetimeIndex(pd.to_datetime(ts))
        if idx.tz is None:
            raise ValueError("Naive timestamps are ambiguous; supply tz-aware or UTC timestamps")
        return idx.tz_convert("UTC")
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        raise ValueError("Naive timestamp is ambiguous; supply tz-aware or UTC timestamp")
    return t.tz_convert("UTC")


def delivery_day_bounds(day: dt.date) -> tuple[pd.Timestamp, pd.Timestamp]:
    """UTC start/end of a Finnish local calendar day (23, 24 or 25 hours long)."""
    start = pd.Timestamp(dt.datetime.combine(day, dt.time(0), tzinfo=HEL)).tz_convert("UTC")
    end = pd.Timestamp(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tzinfo=HEL)).tz_convert("UTC")
    return start, end


def day_grid(day: dt.date, freq: str = "15min") -> pd.DatetimeIndex:
    s, e = delivery_day_bounds(day)
    return pd.date_range(s, e, freq=freq, inclusive="left")


def local_dates(idx_utc: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray(idx_utc.tz_convert(HEL).date)


def clean_series(s: pd.Series, name: str = "value", freq: str = "15min") -> tuple[pd.Series, dict]:
    """Sort, de-duplicate and regularise a UTC-indexed series onto a fixed grid.

    * duplicates: the LAST occurrence is kept (latest publication wins) and counted
    * hourly values are expanded to the 15-minute grid as a step function (an hourly
      price applies to all four quarters of that hour) – never interpolated
    * gaps remain NaN and are reported
    """
    report = {"name": name, "n_in": int(len(s))}
    if len(s) == 0:
        report.update(n_dup=0, n_missing=0, n_out=0)
        return s.astype(float), report
    idx = to_utc(s.index)
    s = pd.Series(s.to_numpy(dtype=float), index=idx).sort_index()
    dup = s.index.duplicated(keep="last")
    report["n_dup"] = int(dup.sum())
    if dup.any():
        log.warning("%s: %d duplicate timestamps removed (kept latest)", name, dup.sum())
    s = s[~dup]
    step = pd.Timedelta(freq)
    if len(s) > 1:
        d = s.index.to_series().diff().dropna()
        native = d.mode().iloc[0]
    else:
        native = step
    full = pd.date_range(s.index[0].floor(step), (s.index[-1] + native - step).floor(step), freq=freq)
    if native > step:  # coarser native resolution → step expansion within each native period
        out = s.reindex(full, method="ffill", limit=int(native / step) - 1)
        report["expanded_from"] = str(native)
    else:
        out = s.reindex(full)
    report["n_missing"] = int(out.isna().sum())
    report["n_out"] = int(len(out))
    return out, report


def hourly_mean(s15: pd.Series) -> pd.Series:
    """Hourly mean of a 15-min series (UTC hours = local hours for Finland, offsets are whole hours)."""
    g = s15.groupby(s15.index.floor("h"))
    return g.mean().where(g.count() == 4)
