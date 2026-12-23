"""Optional manually maintained daily inputs (e.g. TTF gas, EUA CO₂ settlement prices).

There is no free, licence-clean API for exchange settlement prices; users who hold data rights can
place a CSV at <cache>/manual_daily.csv with columns: date,ttf_eur_mwh,eua_eur_t
Values are lagged by one business day (settlement known after close)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def load_manual_daily(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    df = pd.read_csv(path, parse_dates=["date"])
    df["known_at"] = (df["date"] + pd.Timedelta(days=1, hours=18)).dt.tz_localize("Europe/Helsinki").dt.tz_convert("UTC")
    return df.set_index("known_at").drop(columns=["date"]).sort_index()
