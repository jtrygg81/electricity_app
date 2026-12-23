"""Fingrid Open Data API (https://data.fingrid.fi/api, header x-api-key, CC BY 4.0).

Limits (Fingrid API instructions): 10 000 requests / 24 h and one request every two seconds
per key – enforced by HttpClient throttling.

IMPORTANT vintage caveat: the 15-minute-updated forecasts (166 consumption, 245 wind) keep only
the LATEST forecast per delivery period.  Their history therefore approximates a near-real-time
nowcast and must NOT be used to backtest 24–72 h forecasts.  The once-a-day datasets (165
consumption, 246 wind) are published on D-1 around 12:00 EET and are vintage-correct for D+1.
"""
from __future__ import annotations

import logging

import pandas as pd

from ..config import FINGRID_DATASETS, Settings
from .http import HttpClient, SourceError

log = logging.getLogger(__name__)
BASE = "https://data.fingrid.fi/api"

# Keywords that must appear in the dataset's English name before an id is trusted.
_EXPECTED_NAME = {
    165: "consumption forecast", 166: "consumption forecast", 245: "wind power generation forecast",
    246: "wind power generation forecast", 248: "solar", 268: "capacity", 75: "wind power",
    124: "consumption", 188: "nuclear",
}


class FingridClient:
    def __init__(self, http: HttpClient, settings: Settings | None = None):
        self.http = http
        self.s = settings or http.s
        if not self.s.fingrid_api_key:
            raise SourceError("FINGRID_API_KEY not set")
        self._hdr = {"x-api-key": self.s.fingrid_api_key}
        self._verified: dict[int, bool] = {}

    def verify_dataset(self, dataset_id: int) -> dict:
        """Check id ↔ name before use; ids are never assumed to be stable."""
        meta = self.http.get(f"{BASE}/datasets/{dataset_id}", headers=self._hdr, ttl_s=7 * 86400)
        name = (meta.get("nameEn") or meta.get("name") or "").lower()
        exp = _EXPECTED_NAME.get(dataset_id)
        ok = exp is None or exp in name
        self._verified[dataset_id] = ok
        if not ok:
            raise SourceError(f"Fingrid dataset {dataset_id} name mismatch: '{name}' (expected '{exp}')")
        return meta

    def series(self, dataset_id: int, start: pd.Timestamp, end: pd.Timestamp,
               page_size: int = 20000) -> pd.Series:
        if dataset_id not in self._verified:
            self.verify_dataset(dataset_id)
        out, page = [], 1
        today = pd.Timestamp.now(tz="UTC").floor("D")
        while True:
            params = {"startTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "endTime": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "format": "json", "pageSize": page_size, "page": page, "sortOrder": "asc"}
            ttl = None if end < today - pd.Timedelta(days=3) else 900
            js = self.http.get(f"{BASE}/datasets/{dataset_id}/data", params=params,
                               headers=self._hdr, ttl_s=ttl)
            rows = js.get("data", js if isinstance(js, list) else [])
            out.extend(rows)
            pag = js.get("pagination", {}) if isinstance(js, dict) else {}
            if not pag or pag.get("nextPage") in (None, 0) or not rows:
                break
            page = pag["nextPage"]
        if not out:
            raise SourceError(f"Fingrid {dataset_id}: no data {start}–{end}")
        ts = pd.to_datetime([r["startTime"] for r in out], utc=True)
        s = pd.Series([r["value"] for r in out], index=ts, dtype=float).sort_index()
        return s[~s.index.duplicated(keep="last")]

    def named(self, key: str, start, end) -> pd.Series:
        return self.series(FINGRID_DATASETS[key], start, end)
