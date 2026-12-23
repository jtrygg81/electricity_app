"""Finnish day-ahead prices.

Primary (keyless): Elering dashboard API – republishes SDAC day-ahead prices for FI/EE/LV/LT in
EUR/MWh (VAT 0) with Unix-second timestamps.  Requests are limited to one year.
Secondary (token): ENTSO-E A44 (see entsoe.py) – also used for SE/NO zones.
Fallback (keyless): api.porssisahko.net v2 – c/kWh INCLUDING the VAT valid on the delivery day;
VAT is removed here, see `_remove_vat`.
Legacy fallback: sahkonhintatanaan.fi (used by the original application) – hourly c/kWh,
kept only as a last resort; the original code disabled TLS verification, which is removed.
"""
from __future__ import annotations

import datetime as dt
import logging

import numpy as np
import pandas as pd

from .http import HttpClient, SourceError

log = logging.getLogger(__name__)

ELERING_URL = "https://dashboard.elering.ee/api/nps/price"
PORSSISAHKO_LATEST = "https://api.porssisahko.net/v2/latest-prices.json"
SAHKONHINTATANAAN = "https://www.sahkonhintatanaan.fi/api/v1/prices/{y}/{m:02d}-{d:02d}.json"

# Finnish VAT on electricity: 24 % → 10 % (1.12.2022–30.4.2023) → 24 % → 25.5 % (from 1.9.2024)
_VAT_STEPS = [(pd.Timestamp("2000-01-01", tz="UTC"), 0.24),
              (pd.Timestamp("2022-11-30T22:00", tz="UTC"), 0.10),
              (pd.Timestamp("2023-04-30T21:00", tz="UTC"), 0.24),
              (pd.Timestamp("2024-08-31T21:00", tz="UTC"), 0.255)]


def vat_rate_at(ts_utc: pd.DatetimeIndex) -> np.ndarray:
    rates = np.full(len(ts_utc), _VAT_STEPS[0][1])
    for start, r in _VAT_STEPS:
        rates[ts_utc >= start] = r
    return rates


def _remove_vat(c_per_kwh_incl: pd.Series) -> pd.Series:
    """c/kWh incl. VAT → EUR/MWh VAT 0.  VAT is not applied to negative prices by retail
    convention; porssisahko.net documents VAT inclusion but not negative-price handling, so
    negative values are passed through unchanged and flagged in the data report."""
    rate = vat_rate_at(c_per_kwh_incl.index)
    v = c_per_kwh_incl.to_numpy(dtype=float)
    out = np.where(v > 0, v / (1 + rate), v) * 10.0
    return pd.Series(out, index=c_per_kwh_incl.index)


def elering_prices(http: HttpClient, start: pd.Timestamp, end: pd.Timestamp,
                   zones=("fi",)) -> pd.DataFrame:
    """Return DataFrame[ts_utc] with one EUR/MWh column per zone (fi, ee, lv, lt)."""
    frames = []
    cur = start
    today = pd.Timestamp.now(tz="UTC").floor("D")
    while cur < end:
        nxt = min(cur + pd.Timedelta(days=360), end)
        params = {"start": cur.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                  "end": (nxt - pd.Timedelta(milliseconds=1)).strftime("%Y-%m-%dT%H:%M:%S.999Z")}
        ttl = None if nxt < today - pd.Timedelta(days=2) else 900
        js = http.get(ELERING_URL, params=params, ttl_s=ttl)
        if not js.get("success", False):
            raise SourceError(f"Elering returned success=false: {str(js)[:200]}")
        data = js.get("data", {})
        cols = {}
        for z in zones:
            rows = data.get(z, [])
            if rows:
                ts = pd.to_datetime([r["timestamp"] for r in rows], unit="s", utc=True)
                cols[z] = pd.Series([r["price"] for r in rows], index=ts, dtype=float)
        if cols:
            frames.append(pd.DataFrame(cols))
        cur = nxt
    if not frames:
        raise SourceError("Elering: no price data in range")
    df = pd.concat(frames).sort_index()
    return df[~df.index.duplicated(keep="last")]


def porssisahko_latest(http: HttpClient) -> pd.Series:
    js = http.get(PORSSISAHKO_LATEST, ttl_s=600)
    rows = js.get("prices", [])
    if not rows:
        raise SourceError("porssisahko.net: empty price list")
    ts = pd.to_datetime([r["startDate"] for r in rows], utc=True)
    s = pd.Series([float(r["price"]) for r in rows], index=ts).sort_index()
    return _remove_vat(s)


def sahkonhintatanaan_day(http: HttpClient, day: dt.date) -> pd.Series:
    """Legacy source of the original app (hourly).  Its VAT treatment is NOT documented; the values
    are assumed VAT-inclusive (as displayed on the site).  Used only as a last resort."""
    url = SAHKONHINTATANAAN.format(y=day.year, m=day.month, d=day.day)
    js = http.get(url, ttl_s=None if day < dt.date.today() - dt.timedelta(days=2) else 900)
    ts = pd.to_datetime([r["time_start"] for r in js], utc=True)
    eur_kwh = pd.Series([float(r["EUR_per_kWh"]) for r in js], index=ts)
    return _remove_vat(eur_kwh * 100.0)


def get_fi_prices(http: HttpClient, start: pd.Timestamp, end: pd.Timestamp,
                  entsoe=None) -> tuple[pd.Series, list[dict]]:
    """Fetch FI day-ahead prices with fallbacks.  Returns (EUR/MWh series, status list)."""
    status = []
    try:
        df = elering_prices(http, start, end, zones=("fi",))
        status.append({"source": "elering", "ok": True})
        return df["fi"], status
    except Exception as e:  # noqa: BLE001 – any failure moves to the next source
        status.append({"source": "elering", "ok": False, "error": str(e)[:200]})
    if entsoe is not None:
        try:
            s = entsoe.day_ahead_prices("FI", start, end)
            status.append({"source": "entsoe", "ok": True})
            return s, status
        except Exception as e:  # noqa: BLE001
            status.append({"source": "entsoe", "ok": False, "error": str(e)[:200]})
    try:
        s = porssisahko_latest(http)
        s = s[(s.index >= start) & (s.index < end)]
        status.append({"source": "porssisahko", "ok": True, "note": "latest 48 h only"})
        return s, status
    except Exception as e:  # noqa: BLE001
        status.append({"source": "porssisahko", "ok": False, "error": str(e)[:200]})
    raise SourceError(f"All price sources failed: {status}")
