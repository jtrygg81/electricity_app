"""Central configuration.  Secrets are read from environment variables only."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

HELSINKI = "Europe/Helsinki"
BIDDING_ZONE = "FI"

# Finnish consumer-side constants (defaults, user-configurable in the app).
VAT_RATE = 0.255                 # since 2024-09-01
ELECTRICITY_TAX_C_PER_KWH = 2.325  # tax class I incl. security-of-supply fee, VAT 0, from 2026-04-01

# Weather locations used to build spatially representative features.
# weight_temp ~ share of electricity demand (population/heating), weight_wind ~ share of wind capacity.
WEATHER_POINTS = [
    # name,        lat,    lon,   w_temp, w_wind
    ("Helsinki",   60.17, 24.94, 0.32, 0.00),
    ("Tampere",    61.50, 23.76, 0.18, 0.02),
    ("Turku",      60.45, 22.27, 0.10, 0.03),
    ("Oulu",       65.01, 25.47, 0.12, 0.20),
    ("Vaasa",      63.10, 21.60, 0.08, 0.25),
    ("Kokkola",    63.84, 23.13, 0.05, 0.20),
    ("Pori",       61.48, 21.80, 0.05, 0.10),
    ("Kuopio",     62.89, 27.68, 0.07, 0.00),
    ("Rovaniemi",  66.50, 25.73, 0.03, 0.20),
]

# Fingrid open-data dataset ids.  "verified" = id/description confirmed from data.fingrid.fi
# dataset pages during the research phase; others are confirmed at runtime through the
# dataset-metadata endpoint before use (see sources/fingrid.py).
FINGRID_DATASETS = {
    "consumption_fc_daily": 165,   # verified: published D-1 12:00 EET, 24 h, 15 min
    "consumption_fc_15min": 166,   # verified: next 72 h, updated every 15 min (latest vintage only)
    "wind_fc_15min": 245,          # verified: next 72 h, updated every 15 min (latest vintage only)
    "wind_fc_daily": 246,          # runtime-checked: wind forecast updated once a day (D-1 12:00, 36 h)
    "solar_fc": 248,               # runtime-checked (secondary sources)
    "wind_capacity": 268,          # verified: capacity used in wind forecast
    "wind_production": 75,         # runtime-checked: wind production 15 min
    "consumption": 124,            # runtime-checked: consumption 15 min
    "nuclear_production": 188,     # runtime-checked (secondary sources)
}

ENTSOE_AREAS = {
    "FI": "10YFI-1--------U", "SE1": "10Y1001A1001A44P", "SE2": "10Y1001A1001A45N",
    "SE3": "10Y1001A1001A46L", "SE4": "10Y1001A1001A47J", "EE": "10Y1001A1001A39I",
    "NO4": "10YNO-4--------9", "NO1": "10YNO-1--------2", "LV": "10YLV-1001A00074",
    "LT": "10YLT-1001A0008Q",
}

# Nominal capacities used only for (a) synthetic data and (b) normalising availability features.
NUCLEAR_UNITS_MW = {"OL1": 890, "OL2": 890, "OL3": 1600, "LO1": 507, "LO2": 507}


@dataclass
class Settings:
    cache_dir: Path = field(default_factory=lambda: Path(os.environ.get("SPOT_CACHE", ".spotcache")))
    fingrid_api_key: str | None = field(default_factory=lambda: os.environ.get("FINGRID_API_KEY"))
    entsoe_token: str | None = field(default_factory=lambda: os.environ.get("ENTSOE_TOKEN"))
    http_timeout_s: float = 30.0
    http_retries: int = 4
    issue_hour_local: int = 11      # daily issue time used in backtests (before the 12:00 CET auction)
    max_lead_days: int = 3          # D+1..D+3 are forecast; D+4..D+7 only with explicit warning
    interval_level: float = 0.90    # central prediction interval
    user_agent: str = "spotforecast/2.0 (personal research; contact via repository)"

    def ensure_cache(self) -> Path:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return self.cache_dir
