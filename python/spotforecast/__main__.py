"""Command-line interface.

  python -m spotforecast check-sources              verify every data source is reachable
  python -m spotforecast validate --data live|synthetic --out results/
  python -m spotforecast forecast --out site/forecast.json [--results results/] [--archive archive/]
  python -m spotforecast export-csv --forecast site/forecast.json --csv ennusteet.csv
  python -m spotforecast demo --out demo/forecast.json        offline end-to-end run (synthetic)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
import warnings
from pathlib import Path

import pandas as pd

from .config import Settings


def _setup(verbose):
    warnings.filterwarnings("ignore", category=UserWarning)
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def cmd_check(args):
    from .sources import openmeteo, prices
    from .sources.http import HttpClient
    s = Settings()
    http = HttpClient(s)
    now = pd.Timestamp.now(tz="UTC").floor("h")
    checks = {
        "elering_prices": lambda: len(prices.elering_prices(http, now - pd.Timedelta(days=2), now)),
        "porssisahko": lambda: len(prices.porssisahko_latest(http)),
        "open_meteo_forecast": lambda: len(openmeteo.live_forecast(http, 2)["temperature_2m"]),
        "open_meteo_previous_runs": lambda: len(openmeteo.previous_runs(http, now - pd.Timedelta(days=3), now - pd.Timedelta(days=1))),
    }
    if s.fingrid_api_key:
        from .sources.fingrid import FingridClient
        checks["fingrid_245"] = lambda: len(FingridClient(http, s).named("wind_fc_15min", now - pd.Timedelta(hours=6), now))
    if s.entsoe_token:
        from .sources.entsoe import EntsoeClient
        checks["entsoe_A44_SE1"] = lambda: len(EntsoeClient(http, s).day_ahead_prices("SE1", now - pd.Timedelta(days=2), now))
    from .sources.nve import reservoir_anomaly
    checks["nve_reservoir"] = lambda: len(reservoir_anomaly(http))
    ok = True
    for k, f in checks.items():
        try:
            print(f"OK    {k}: {f()} rows")
        except Exception as e:  # noqa: BLE001
            ok = False
            print(f"FAIL  {k}: {e}")
    if not s.fingrid_api_key:
        print("SKIP  fingrid (FINGRID_API_KEY not set)")
    if not s.entsoe_token:
        print("SKIP  entsoe (ENTSOE_TOKEN not set)")
    return 0 if ok else 1


def _live_world(history_days):
    from .assemble import assemble
    now = pd.Timestamp.now(tz="UTC")
    start = max(pd.Timestamp("2024-01-01", tz="UTC"), now - pd.Timedelta(days=history_days))
    return assemble(start, now), now


def cmd_validate(args):
    from . import validation as V
    out = Path(args.out)
    if args.data == "synthetic":
        from .synthetic import generate
        world = generate()
        periods = V.SYNTH_PERIODS
    else:
        (world, status), now = _live_world(3 * 365)
        (out).mkdir(parents=True, exist_ok=True)
        (out / "data_status.json").write_text(json.dumps(status, indent=1, default=str))
        today = now.tz_convert("Europe/Helsinki").date()
        periods = V.live_periods(world, today)
    s = V.run(world, out, periods)
    V.official_forecast_value(world, out, periods, hp=s["best_hp"]["hgb"])
    V.extended_horizon(world, out, periods, hp=s["best_hp"]["hgb"])
    print(json.dumps(s, indent=1, default=str))
    return 0


def cmd_forecast(args):
    from .publish import (load_validation_results, make_forecast, recent_performance,
                          reliability_status, to_csv, write_json)
    results = Path(args.results) if args.results else None
    sm = load_validation_results(results)
    if sm is None:
        results = None
    hp, model = {}, "hgb"
    if sm is not None:
        model = sm.get("final_model") or "hgb"
        if model == "ensemble":
            hp = {"members": sm["ensemble_members"], "hps": sm.get("best_hp", {})}
        else:
            hp = sm.get("best_hp", {}).get(model, {})
    (world, status), now = _live_world(args.history_days)
    fc = make_forecast(world, now, status, model_name=model, hp=hp, results_dir=results, max_lead=args.max_lead)
    if args.archive:
        arch = Path(args.archive)
        fc["performance_recent"] = recent_performance(arch, world.price15)
        from .calendar_fi import finnish_holidays
        recent_by_lead = {p["lead_day"]: p for p in fc["performance_recent"]["by_lead"]}
        fc["reliability_by_horizon"] = []
        for lead in range(1, args.max_lead + 1):
            perf = recent_by_lead.get(lead, {})
            coverage = perf.get("coverage")
            full_days = perf.get("full_days", 0)
            target = dt.date.fromisoformat(fc["last_published_day"]) + dt.timedelta(days=lead)
            holiday = target in finnish_holidays(target.year)
            fc["reliability_by_horizon"].append({
                "lead_day": lead,
                "coverage": coverage,
                "full_days": full_days,
                "holiday": holiday,
                "status": reliability_status(
                    coverage, fc["interval_level"], full_days, holiday),
            })
        write_json(fc, arch / f"forecast_{now.strftime('%Y%m%dT%H%M')}.json")
    write_json(fc, Path(args.out))
    if args.csv:
        to_csv(fc, Path(args.csv))
    print(f"wrote {args.out}: {len(fc['points'])} forecast periods, reliability={fc['reliability']}")
    return 0


def cmd_export(args):
    from .publish import to_csv
    fc = json.loads(Path(args.forecast).read_text())
    to_csv(fc, Path(args.csv), append=not args.overwrite)
    print(f"appended {len(fc['points'])} rows to {args.csv}")
    return 0


def cmd_demo(args):
    """Offline demonstration on SYNTHETIC data: simulates operation at a fixed past time."""
    from .publish import make_forecast, write_json
    from .synthetic import generate
    w = generate()
    now = pd.Timestamp(args.now, tz="Europe/Helsinki").tz_convert("UTC")
    pub_end = pd.Timestamp((now.tz_convert("Europe/Helsinki") + pd.Timedelta(days=2)).date(), tz="Europe/Helsinki").tz_convert("UTC") \
        if now.tz_convert("Europe/Helsinki").hour >= 14 else \
        pd.Timestamp((now.tz_convert("Europe/Helsinki") + pd.Timedelta(days=1)).date(), tz="Europe/Helsinki").tz_convert("UTC")
    w.price15 = w.price15[w.price15.index < pub_end]
    w.hourly.loc[w.hourly.index >= pub_end, "price"] = float("nan")
    results = Path(args.results) if args.results else None
    model, hp = "hgb", {}
    if results and (results / "summary.json").exists():
        sm = json.loads((results / "summary.json").read_text())
        model = sm.get("final_model") or "hgb"
        hp = {"members": sm["ensemble_members"], "hps": sm["best_hp"]} if model == "ensemble" else sm["best_hp"].get(model, {})
    fc = make_forecast(w, now, [{"source": "synthetic", "ok": True, "note": "SYNTHETIC DATA – not market prices"}],
                       model_name=model, hp=hp, results_dir=results)
    write_json(fc, Path(args.out))
    print(f"wrote {args.out} (synthetic demo)")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="spotforecast")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-sources")
    v = sub.add_parser("validate")
    v.add_argument("--data", choices=["live", "synthetic"], default="live")
    v.add_argument("--out", default="results")
    f = sub.add_parser("forecast")
    f.add_argument("--out", default="site/forecast.json")
    f.add_argument("--results", default=None)
    f.add_argument("--archive", default=None)
    f.add_argument("--csv", default=None)
    f.add_argument("--history-days", type=int, default=500)
    f.add_argument("--max-lead", type=int, default=3)
    e = sub.add_parser("export-csv")
    e.add_argument("--forecast", required=True)
    e.add_argument("--csv", default="ennusteet.csv")
    e.add_argument("--overwrite", action="store_true")
    d = sub.add_parser("demo")
    d.add_argument("--out", default="demo/forecast.json")
    d.add_argument("--now", default="2026-12-16 15:30")
    d.add_argument("--results", default=None)
    a = p.parse_args(argv)
    _setup(a.verbose)
    return {"check-sources": cmd_check, "validate": cmd_validate, "forecast": cmd_forecast,
            "export-csv": cmd_export, "demo": cmd_demo}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
