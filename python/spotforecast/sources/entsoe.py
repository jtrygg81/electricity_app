"""ENTSO-E Transparency Platform RESTful API (https://web-api.tp.entsoe.eu/api).

Token: free, requested by e-mail (transparency@entsoe.eu, subject "Restful API access"), sent as
the securityToken query parameter.  The token must stay server-side (it would leak in URLs),
which is one reason the Android app never calls ENTSO-E directly.

Implemented document types:
  A44 day-ahead prices (FI and neighbours)          A65/A01 day-ahead load forecast
  A69/A01 day-ahead wind & solar forecast            A61 forecasted transfer capacity
  A77/A80 unavailability of production/generation units (ZIP of XML documents)

Curve type A03 sends a repeated value only once; points are forward-filled to the full grid.
"""
from __future__ import annotations

import io
import logging
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
import pandas as pd

from ..config import ENTSOE_AREAS, Settings
from .http import HttpClient, SourceError

log = logging.getLogger(__name__)
BASE = "https://web-api.tp.entsoe.eu/api"
_RES = {"PT15M": "15min", "PT30M": "30min", "PT60M": "60min", "P1D": "1D"}


def _ns(root) -> dict:
    return {"n": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {"n": ""}


def _fmt(ts: pd.Timestamp) -> str:
    return ts.tz_convert("UTC").strftime("%Y%m%d%H%M")


def parse_timeseries_xml(xml: bytes | str, value_tag: str = "price.amount") -> pd.DataFrame:
    """Parse a Publication/GL MarketDocument into a long DataFrame (ts, value, ts_index, attrs).

    Handles multiple TimeSeries/Periods, resolutions PT15M/PT60M and curve type A03."""
    root = ET.fromstring(xml)
    ns = _ns(root)
    q = (lambda t: f"n:{t}") if ns["n"] else (lambda t: t)
    if root.tag.endswith("Acknowledgement_MarketDocument"):
        reason = root.findtext(f".//{q('text')}", namespaces=ns) or "unknown"
        if "No matching data" in reason:
            return pd.DataFrame(columns=["ts", "value", "series", "psr", "business"])
        raise SourceError(f"ENTSO-E acknowledgement: {reason[:200]}")
    rows = []
    for k, tsr in enumerate(root.findall(q("TimeSeries"), ns)):
        curve = tsr.findtext(q("curveType"), default="A01", namespaces=ns)
        psr = tsr.findtext(f"{q('MktPSRType')}/{q('psrType')}", default="", namespaces=ns)
        business = tsr.findtext(q("businessType"), default="", namespaces=ns)
        for per in tsr.findall(q("Period"), ns):
            start = pd.Timestamp(per.findtext(f"{q('timeInterval')}/{q('start')}", namespaces=ns))
            end = pd.Timestamp(per.findtext(f"{q('timeInterval')}/{q('end')}", namespaces=ns))
            res = per.findtext(q("resolution"), namespaces=ns)
            step = pd.Timedelta(_RES.get(res, res))
            n = int(round((end - start) / step))
            vals = np.full(n, np.nan)
            pts = []
            for p in per.findall(q("Point"), ns):
                pos = int(p.findtext(q("position"), namespaces=ns))
                v = p.findtext(q(value_tag), namespaces=ns)
                if v is None:
                    v = p.findtext(q("quantity"), namespaces=ns)
                pts.append((pos, float(v)))
            pts.sort()
            for i, (pos, v) in enumerate(pts):
                if curve == "A03":
                    nxt = pts[i + 1][0] if i + 1 < len(pts) else n + 1
                    vals[pos - 1:nxt - 1] = v
                else:
                    vals[pos - 1] = v
            ts = pd.date_range(start, periods=n, freq=step)
            for t, v in zip(ts, vals):
                rows.append((t, v, k, psr, business))
    return pd.DataFrame(rows, columns=["ts", "value", "series", "psr", "business"])


def parse_unavailability_zip(blob: bytes) -> pd.DataFrame:
    """Parse an A77/A80 ZIP into one row per outage event (latest revision wins)."""
    events = []
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for name in zf.namelist():
            root = ET.fromstring(zf.read(name))
            ns = _ns(root)
            q = (lambda t: f"n:{t}") if ns["n"] else (lambda t: t)
            created = root.findtext(q("createdDateTime"), namespaces=ns)
            mrid = root.findtext(q("mRID"), namespaces=ns)
            rev = int(root.findtext(q("revisionNumber"), default="1", namespaces=ns))
            status = root.findtext(f"{q('docStatus')}/{q('value')}", default="", namespaces=ns)
            for tsr in root.findall(q("TimeSeries"), ns):
                bt = tsr.findtext(q("businessType"), namespaces=ns)  # A53 planned, A54 unplanned
                d0 = tsr.findtext(q("start_DateAndOrTime.date"), namespaces=ns)
                t0 = tsr.findtext(q("start_DateAndOrTime.time"), default="00:00:00Z", namespaces=ns)
                d1 = tsr.findtext(q("end_DateAndOrTime.date"), namespaces=ns)
                t1 = tsr.findtext(q("end_DateAndOrTime.time"), default="00:00:00Z", namespaces=ns)
                unit = (tsr.findtext(f".//{q('production_RegisteredResource.pSRType.powerSystemResources.name')}",
                                     namespaces=ns)
                        or tsr.findtext(f".//{q('production_RegisteredResource.name')}", namespaces=ns) or "?")
                nominal = tsr.findtext(f".//{q('production_RegisteredResource.pSRType.powerSystemResources.nominalP')}",
                                       namespaces=ns)
                psr = tsr.findtext(f".//{q('production_RegisteredResource.pSRType.psrType')}", namespaces=ns)
                avail = [float(x.text) for x in tsr.iter() if x.tag.endswith("quantity")]
                events.append({
                    "mrid": mrid, "revision": rev, "status": status, "created": pd.Timestamp(created),
                    "business": bt, "unit": unit, "psr": psr,
                    "nominal_mw": float(nominal) if nominal else np.nan,
                    "available_mw": min(avail) if avail else np.nan,
                    "start": pd.Timestamp(f"{d0}T{t0}"), "end": pd.Timestamp(f"{d1}T{t1}"),
                })
    df = pd.DataFrame(events)
    if df.empty:
        return df
    df = df.sort_values("revision").groupby("mrid", as_index=False).last()
    return df[df["status"] != "A09"]  # A09 = cancelled


def unavailable_mw_at_issue(events: pd.DataFrame, grid: pd.DatetimeIndex, issue: pd.Timestamp,
                            psr_filter: tuple[str, ...] = ("B14",)) -> pd.Series:
    """Unavailable capacity per delivery period as KNOWN AT ISSUE TIME.

    Only messages created before `issue` are used (no look-ahead).  The API returns the latest
    revision; revisions created after `issue` are dropped, which can drop an outage that an
    earlier revision already announced – a conservative, documented approximation."""
    out = pd.Series(0.0, index=grid)
    if events is None or events.empty:
        return out
    ev = events[(events["created"] <= issue)]
    if psr_filter:
        ev = ev[ev["psr"].isin(psr_filter) | ev["psr"].isna()]
    for _, e in ev.iterrows():
        lost = (e["nominal_mw"] - e["available_mw"]) if np.isfinite(e["nominal_mw"]) else 0.0
        if lost <= 0:
            continue
        m = (grid >= e["start"]) & (grid < e["end"])
        out[m] += lost
    return out


class EntsoeClient:
    def __init__(self, http: HttpClient, settings: Settings | None = None):
        self.http = http
        self.s = settings or http.s
        if not self.s.entsoe_token:
            raise SourceError("ENTSOE_TOKEN not set")

    def _get(self, params: dict, expect="bytes", ttl=3600):
        p = {"securityToken": self.s.entsoe_token, **params}
        return self.http.get(BASE, params=p, ttl_s=ttl, expect=expect)

    def _chunks(self, start, end, days=360):
        cur = start
        while cur < end:
            nxt = min(cur + pd.Timedelta(days=days), end)
            yield cur, nxt
            cur = nxt

    @staticmethod
    def _months(start, end):
        """Calendar-month windows (UTC).  Small requests avoid ENTSO-E gateway time-outs and the
        fixed boundaries make completed months cacheable across runs."""
        cur = pd.Timestamp(start).floor("D")
        end = pd.Timestamp(end)
        while cur < end:
            nxt = min((cur.replace(day=1) + pd.offsets.MonthBegin(1)).floor("D"), end)
            yield cur, nxt
            cur = nxt

    @staticmethod
    def _ttl(window_end, final_s=None, recent_s=3600):
        """Months that ended over 3 days ago are final (prices) or rarely revised (outages)."""
        old = window_end < pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=3)
        return final_s if old else recent_s

    def day_ahead_prices(self, zone: str, start, end) -> pd.Series:
        eic = ENTSOE_AREAS[zone]
        parts = []
        for a, b in self._months(start, end):
            xml = self._get({"documentType": "A44", "in_Domain": eic, "out_Domain": eic,
                             "periodStart": _fmt(a), "periodEnd": _fmt(b),
                             "contract_MarketAgreement.type": "A01"}, ttl=self._ttl(b, None))
            df = parse_timeseries_xml(xml)
            if not df.empty:
                # Some zones send duplicate series; keep first series per timestamp.
                parts.append(df.sort_values("series").drop_duplicates("ts").set_index("ts")["value"])
        if not parts:
            raise SourceError(f"ENTSO-E A44 {zone}: no data")
        s = pd.concat(parts).sort_index()
        return s[~s.index.duplicated(keep="last")]

    def load_forecast(self, zone: str, start, end) -> pd.Series:
        xml = self._get({"documentType": "A65", "processType": "A01",
                         "outBiddingZone_Domain": ENTSOE_AREAS[zone],
                         "periodStart": _fmt(start), "periodEnd": _fmt(end)})
        df = parse_timeseries_xml(xml, value_tag="quantity")
        return df.drop_duplicates("ts").set_index("ts")["value"]

    def wind_solar_forecast(self, zone: str, start, end) -> pd.DataFrame:
        xml = self._get({"documentType": "A69", "processType": "A01", "in_Domain": ENTSOE_AREAS[zone],
                         "periodStart": _fmt(start), "periodEnd": _fmt(end)})
        df = parse_timeseries_xml(xml, value_tag="quantity")
        return df.pivot_table(index="ts", columns="psr", values="value", aggfunc="last")

    def transfer_capacity(self, from_zone: str, to_zone: str, start, end) -> pd.Series:
        xml = self._get({"documentType": "A61", "contract_MarketAgreement.Type": "A01",
                         "in_Domain": ENTSOE_AREAS[to_zone], "out_Domain": ENTSOE_AREAS[from_zone],
                         "periodStart": _fmt(start), "periodEnd": _fmt(end)})
        df = parse_timeseries_xml(xml, value_tag="quantity")
        return df.drop_duplicates("ts", keep="last").set_index("ts")["value"]

    def generation_unavailability(self, zone: str, start, end) -> pd.DataFrame:
        """A80 (generation units) and A77 (production units).  The API accepts at most one year per
        query and at most 200 documents per response (paged with offset); monthly windows are used."""
        start = pd.Timestamp(start).floor("D")     # stable boundaries -> cacheable requests
        frames = []
        for doc in ("A80", "A77"):
            for a, b in self._months(start, end):
                offset = 0
                while offset <= 4800:
                    try:
                        blob = self._get({"documentType": doc, "biddingZone_Domain": ENTSOE_AREAS[zone],
                                          "periodStart": _fmt(a), "periodEnd": _fmt(b),
                                          "offset": offset}, ttl=self._ttl(b, 86400))
                    except SourceError as e:
                        if "No matching data" in str(e):
                            break
                        raise
                    if not blob[:2] == b"PK":
                        parse_timeseries_xml(blob)  # raises with the acknowledgement reason
                        break
                    df = parse_unavailability_zip(blob)
                    frames.append(df)
                    if len(df) < 200:
                        break
                    offset += 200
        frames = [f for f in frames if len(f)]
        if not frames:
            return pd.DataFrame()
        df = pd.concat(frames, ignore_index=True)
        # an event spanning two query windows appears twice: keep its latest revision once
        return df.sort_values("revision").drop_duplicates("mrid", keep="last").reset_index(drop=True)
