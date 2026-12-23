"""NVE Magasinstatistikk (Norwegian reservoir filling, weekly, keyless; NLOD licence).
Published normally on Wednesdays for the previous ISO week – features must lag accordingly."""
from __future__ import annotations

import pandas as pd

from .http import HttpClient, SourceError

URL = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
URL_MEDIAN = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligDataMinMaxMedian"


def reservoir_anomaly(http: HttpClient) -> pd.DataFrame:
    """Weekly Norway-wide filling (%) minus 20-year median for the same ISO week.

    Returns DataFrame indexed by the *earliest time the value could be known* (publication
    assumed Wednesday 13:00 UTC of the following week) with columns fill, median, anomaly."""
    rows = http.get(URL, ttl_s=86400)
    med = http.get(URL_MEDIAN, ttl_s=7 * 86400)
    df = pd.DataFrame(rows)
    if df.empty or "fyllingsgrad" not in df:
        raise SourceError("NVE: unexpected response")
    df = df[df["omrType"] == "NO"]
    m = pd.DataFrame(med)
    m = m[m["omrType"] == "NO"][["iso_uke", "medianFyllingsGrad"]]
    df = df.merge(m, on="iso_uke", how="left")
    week_start = pd.to_datetime(df["iso_aar"].astype(str) + df["iso_uke"].astype(str).str.zfill(2) + "1",
                                format="%G%V%u", utc=True)
    known = week_start + pd.Timedelta(days=9, hours=13)  # Wednesday of following week
    out = pd.DataFrame({"fill": df["fyllingsgrad"].to_numpy(),
                        "median": df["medianFyllingsGrad"].to_numpy()}, index=known)
    out["anomaly"] = out["fill"] - out["median"]
    return out.sort_index()
