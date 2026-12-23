"""Assemble a `World` from live public sources, recording the status of every source.

Required: FI day-ahead prices (Elering → ENTSO-E → porssisahko.net) and Open-Meteo weather.
Optional (feature groups are dropped – never fabricated – when unavailable):
  Fingrid (needs FINGRID_API_KEY): actual wind/consumption for physical sub-models, D-1 official
      forecasts, installed wind capacity
  ENTSO-E (needs ENTSOE_TOKEN): SE1/SE3 prices, nuclear unavailability messages (A77/A80),
      forecast transfer capacities (A61)
  Elering: EE prices          NVE: Norwegian reservoir anomaly          manual CSV: gas/CO₂
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .config import Settings
from .sources import openmeteo, prices
from .sources.entsoe import EntsoeClient
from .sources.fingrid import FingridClient
from .sources.http import HttpClient, SourceError
from .sources.manual import load_manual_daily
from .sources.nve import reservoir_anomaly
from .timeutils import clean_series
from .world import MAX_VINTAGE, World

log = logging.getLogger(__name__)

# Nominal day-ahead import capacities to Finland (MW).  Used only when ENTSO-E A61 is unavailable.
# Aurora Line commissioned 2025-11-13 (Fingrid) – adds up to ~800 MW SE1→FI.
NOMINAL_IMPORT = [(pd.Timestamp("2000-01-01", tz="UTC"), 1500 + 1200 + 1016),
                  (pd.Timestamp("2025-11-13", tz="UTC"), 1500 + 800 + 1200 + 1016)]
NUCLEAR_NOMINAL_MW = 4394.0


def _nominal_import(idx):
    v = np.zeros(len(idx))
    for t, mw in NOMINAL_IMPORT:
        v[idx >= t] = mw
    return pd.Series(v, index=idx)


def assemble(start: pd.Timestamp, now: pd.Timestamp, settings: Settings | None = None,
             http: HttpClient | None = None) -> tuple[World, list[dict]]:
    s = settings or Settings()
    http = http or HttpClient(s)
    status: list[dict] = []
    end = (now + pd.Timedelta(days=8)).floor("D")
    idx = pd.date_range(start.floor("h"), end, freq="h", inclusive="left")

    def ok(src, **kw):
        status.append({"source": src, "ok": True, **kw})

    def fail(src, e, critical=False):
        status.append({"source": src, "ok": False, "critical": critical, "error": str(e)[:300]})
        log.warning("%s unavailable: %s", src, e)

    entsoe = None
    if s.entsoe_token:
        try:
            entsoe = EntsoeClient(http, s)
        except SourceError as e:
            fail("entsoe", e)
    # -- prices (critical) ---------------------------------------------------------------
    p, st = prices.get_fi_prices(http, idx[0], end, entsoe)
    status += st
    p15, rep = clean_series(p, "price_fi")
    status.append({"source": "price_quality", "ok": True, **rep})
    hourly = pd.DataFrame(index=idx)
    hourly["price"] = p15.groupby(p15.index.floor("h")).mean().where(p15.groupby(p15.index.floor("h")).count() == 4).reindex(idx)
    # -- neighbours ------------------------------------------------------------------------
    try:
        ee = prices.elering_prices(http, idx[0], end, zones=("ee",))["ee"]
        hourly["price_ee"] = ee.groupby(ee.index.floor("h")).mean().reindex(idx)
        ok("elering_ee")
    except Exception as e:  # noqa: BLE001
        fail("elering_ee", e)
    for z in ("SE1", "SE3"):
        if entsoe is None:
            status.append({"source": f"entsoe_{z}", "ok": False, "error": "no ENTSOE_TOKEN"})
            continue
        try:
            sz = entsoe.day_ahead_prices(z, idx[0], end)
            hourly[f"price_{z.lower()}"] = sz.groupby(sz.index.floor("h")).mean().reindex(idx)
            ok(f"entsoe_{z}")
        except Exception as e:  # noqa: BLE001
            fail(f"entsoe_{z}", e)
    # -- weather (critical) ---------------------------------------------------------------
    wx_fc = {}
    try:
        hist = {}
        # Calendar-month chunks: small enough not to time out, and stable boundaries so that
        # completed months are served from the cache on later runs.  A failed month is skipped
        # (its hours stay missing, never filled in) and reported in the source status.
        first = max(idx[0], pd.Timestamp("2024-01-01", tz="UTC")).floor("D")
        cur, failed_months = first.replace(day=1), []
        last_day = now.floor("D")
        while cur <= last_day:
            nxt = min(cur + pd.offsets.MonthBegin(1) - pd.Timedelta(days=1), last_day)
            try:
                part = openmeteo.previous_runs(http, max(cur, first), nxt, leads=tuple(range(1, MAX_VINTAGE + 1)))
                for k, v in part.items():
                    hist.setdefault(k, []).append(v)
            except Exception as e:  # noqa: BLE001
                failed_months.append(cur.strftime("%Y-%m"))
                log.warning("open_meteo history %s unavailable: %s", cur.strftime("%Y-%m"), str(e)[:200])
            cur = nxt + pd.Timedelta(days=1)
        if failed_months:
            status.append({"source": "open_meteo_history", "ok": False, "critical": False,
                           "error": "missing months: " + ", ".join(failed_months)})
        hist = {k: (lambda d: d[~d.index.duplicated(keep="last")])(pd.concat(v).sort_index()) for k, v in hist.items()}
        live = openmeteo.live_forecast(http, days=8)
        mapping = {"temp_w": ("temperature_2m", "temp"), "wind100_w": ("wind_speed_100m", "wind"),
                   "rad_w": ("shortwave_radiation", "temp")}
        for key, (var, kind) in mapping.items():
            arr = np.full((len(idx), MAX_VINTAGE), np.nan)
            live_w = openmeteo.weighted(live[var], kind).reindex(idx)
            for N in range(1, MAX_VINTAGE + 1):
                h = openmeteo.weighted(hist[f"{var}@{N}"], kind).reindex(idx) if f"{var}@{N}" in hist else pd.Series(np.nan, index=idx)
                # future hours: the current live forecast IS the latest vintage for every N
                arr[:, N - 1] = np.where(idx >= now, live_w, h)
            wx_fc[key] = arr
        for key, var in (("temp_vaasa", "temperature_2m"), ("wind10_vaasa", "wind_speed_10m")):
            arr = np.full((len(idx), MAX_VINTAGE), np.nan)
            lv = live[var]["Vaasa"].reindex(idx)
            for N in range(1, MAX_VINTAGE + 1):
                hv = hist[f"{var}@{N}"]["Vaasa"].reindex(idx) if f"{var}@{N}" in hist else pd.Series(np.nan, index=idx)
                arr[:, N - 1] = np.where(idx >= now, lv, hv)
            wx_fc[key] = arr
        ok("open_meteo")
    except Exception as e:  # noqa: BLE001
        fail("open_meteo", e, critical=True)
        for k in ("temp_w", "wind100_w", "rad_w", "temp_vaasa", "wind10_vaasa"):
            wx_fc[k] = np.full((len(idx), MAX_VINTAGE), np.nan)
    # -- Fingrid -----------------------------------------------------------------------------
    official = pd.DataFrame(index=idx, columns=["cons_fc", "wind_fc", "solar_fc"], dtype=float)
    hourly["wind_cap"] = np.nan
    hourly["solar_cap"] = np.nan
    if s.fingrid_api_key:
        try:
            fg = FingridClient(http, s)
            def hmean(x):
                return x.groupby(x.index.floor("h")).mean().reindex(idx)
            for col, key in (("wind_mw", "wind_production"), ("cons", "consumption")):
                try:
                    hourly[col] = hmean(fg.named(key, idx[0], now))
                    ok(f"fingrid_{key}")
                except Exception as e:  # noqa: BLE001
                    fail(f"fingrid_{key}", e)
            try:
                cap = fg.named("wind_capacity", idx[0], end)
                hourly["wind_cap"] = cap.reindex(idx, method="ffill").ffill().to_numpy()
                ok("fingrid_wind_capacity")
            except Exception as e:  # noqa: BLE001
                fail("fingrid_wind_capacity", e)
            for col, key in (("cons_fc", "consumption_fc_daily"), ("wind_fc", "wind_fc_daily"), ("solar_fc", "solar_fc")):
                try:
                    official[col] = hmean(fg.named(key, idx[0], end))
                    ok(f"fingrid_{key}")
                except Exception as e:  # noqa: BLE001
                    fail(f"fingrid_{key}", e)
        except SourceError as e:
            fail("fingrid", e)
    else:
        status.append({"source": "fingrid", "ok": False, "error": "no FINGRID_API_KEY"})
    # -- outages ---------------------------------------------------------------------------
    events = pd.DataFrame(columns=["kind", "unit", "mw", "start", "end", "announced_end", "planned", "published"])
    nominal_imp = _nominal_import(idx)
    if entsoe is not None:
        try:
            ev = entsoe.generation_unavailability("FI", now - pd.Timedelta(days=400), end)
            if len(ev):
                ev = ev[ev["psr"] == "B14"]   # nuclear
                events = pd.DataFrame({
                    "kind": "nuclear", "unit": ev["unit"], "mw": (ev["nominal_mw"] - ev["available_mw"]).clip(lower=0),
                    "start": ev["start"], "end": ev["end"], "announced_end": ev["end"],
                    "planned": ev["business"] == "A53", "published": ev["created"]})
            ok("entsoe_unavailability")
        except Exception as e:  # noqa: BLE001
            fail("entsoe_unavailability", e)
        try:
            caps = sum(entsoe.transfer_capacity(z, "FI", idx[0], end).groupby(lambda t: t.floor("h")).mean().reindex(idx)
                       for z in ("SE1", "SE3", "EE"))
            nominal_imp = caps.fillna(nominal_imp)
            ok("entsoe_capacity", note="A61 is a D-1 publication; earlier vintages not reconstructed")
        except Exception as e:  # noqa: BLE001
            fail("entsoe_capacity", e)
    # -- slow --------------------------------------------------------------------------------
    slow = pd.DataFrame()
    try:
        r = reservoir_anomaly(http)
        slow = r[["anomaly"]].rename(columns={"anomaly": "hydro_anom"})
        ok("nve_reservoir")
    except Exception as e:  # noqa: BLE001
        fail("nve_reservoir", e)
    man = load_manual_daily(s.ensure_cache() / "manual_daily.csv")
    if man is not None and "ttf_eur_mwh" in man:
        slow = slow.join(man[["ttf_eur_mwh"]].rename(columns={"ttf_eur_mwh": "gas"}), how="outer").ffill()
    world = World(hourly=hourly, price15=p15, wx_fc=wx_fc, official=official, events=events, slow=slow,
                  nominal={"nuclear_mw": NUCLEAR_NOMINAL_MW, "imp_cap": nominal_imp},
                  meta={"synthetic": False, "official_pub_hour_local": 12})
    problems = world.validate()
    if problems:
        raise SourceError(f"World validation failed: {problems}")
    return world, status
