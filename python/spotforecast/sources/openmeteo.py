"""Open-Meteo weather (no key; CC BY 4.0 data; free tier non-commercial ≤10 000 calls/day).

* Forecast API (api.open-meteo.com/v1/forecast) – live forecasts, up to 16 days.
* Previous Runs API (previous-runs-api.open-meteo.com/v1/forecast) – variables with suffix
  `_previous_dayN` give the value forecast N×24 h before valid time.  Archive mostly from
  January 2024 → VINTAGE-CORRECT backtests for D+1..D+7 from 2024 onwards.
* Historical Weather API (archive-api.open-meteo.com/v1/archive) – ERA5 reanalysis
  (observations-like).  Used ONLY for descriptive analysis, never as a forecast input in
  backtests (this was the original application's key leakage problem).

Multiple coordinates are requested in one call (comma-separated) to minimise API calls.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import WEATHER_POINTS
from .http import HttpClient, SourceError

FORECAST = "https://api.open-meteo.com/v1/forecast"
PREVIOUS = "https://previous-runs-api.open-meteo.com/v1/forecast"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
VARS = ("temperature_2m", "wind_speed_100m", "wind_speed_10m", "shortwave_radiation")


def _parse_multi(js, var_names) -> dict[str, pd.DataFrame]:
    """Open-Meteo returns a list (one element per location) for multi-coordinate calls."""
    items = js if isinstance(js, list) else [js]
    if len(items) != len(WEATHER_POINTS):
        raise SourceError(f"Open-Meteo returned {len(items)} locations, expected {len(WEATHER_POINTS)}")
    out = {}
    for v in var_names:
        cols = {}
        for (name, *_), it in zip(WEATHER_POINTS, items):
            h = it.get("hourly", {})
            if v not in h:
                raise SourceError(f"Open-Meteo: variable {v} missing")
            ts = pd.to_datetime(h["time"], utc=True)
            cols[name] = pd.Series(h[v], index=ts, dtype=float)
        out[v] = pd.DataFrame(cols)
    return out


def _coords():
    lat = ",".join(str(p[1]) for p in WEATHER_POINTS)
    lon = ",".join(str(p[2]) for p in WEATHER_POINTS)
    return lat, lon


def weighted(df: pd.DataFrame, kind: str) -> pd.Series:
    w = np.array([p[3] if kind == "temp" else p[4] for p in WEATHER_POINTS], dtype=float)
    w = w / w.sum()
    vals = df[[p[0] for p in WEATHER_POINTS]].to_numpy()
    mask = ~np.isnan(vals)
    num = np.nansum(vals * w, axis=1)
    den = (mask * w).sum(axis=1)
    out = np.where(den > 0.7, num / np.where(den == 0, 1, den), np.nan)  # need ≥70 % of weight
    return pd.Series(out, index=df.index)


def live_forecast(http: HttpClient, days: int = 7) -> dict[str, pd.DataFrame]:
    lat, lon = _coords()
    js = http.get(FORECAST, params={"latitude": lat, "longitude": lon, "hourly": ",".join(VARS),
                                    "timezone": "UTC", "forecast_days": days, "wind_speed_unit": "ms"},
                  ttl_s=1800)
    return _parse_multi(js, VARS)


def previous_runs(http: HttpClient, start: pd.Timestamp, end: pd.Timestamp,
                  leads=(1, 2, 3)) -> dict[str, pd.DataFrame]:
    """Return {f"{var}@{lead}": DataFrame[locations]} with vintage-correct forecasts."""
    lat, lon = _coords()
    names = [f"{v}_previous_day{l}" for v in VARS for l in leads]
    today = pd.Timestamp.now(tz="UTC").floor("D")
    js = http.get(PREVIOUS, params={"latitude": lat, "longitude": lon, "hourly": ",".join(names),
                                    "timezone": "UTC", "wind_speed_unit": "ms",
                                    "start_date": start.strftime("%Y-%m-%d"),
                                    "end_date": end.strftime("%Y-%m-%d")},
                  ttl_s=None if end < today - pd.Timedelta(days=8) else 3600)
    raw = _parse_multi(js, names)
    return {f"{v}@{l}": raw[f"{v}_previous_day{l}"] for v in VARS for l in leads}
