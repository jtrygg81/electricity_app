"""End-to-end tests on a short synthetic world: no-leakage guarantees, DST handling in the
published forecast, outliers kept, missing data → reduced reliability."""
import datetime as dt
import json
import tempfile
import unittest
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from spotforecast.features import POST_PUBLICATION, PRE_AUCTION, build_features
from spotforecast.models import ALL_GROUPS, make_model
from spotforecast.publish import (load_validation_results, make_forecast,
                                  recent_performance, reliability_status)
from spotforecast.synthetic import generate

warnings.filterwarnings("ignore")
W = generate("2025-01-01", "2025-11-05", seed=3)


def _operational(world, now_local):
    import copy
    w = copy.deepcopy(world)
    now = pd.Timestamp(now_local, tz="Europe/Helsinki").tz_convert("UTC")
    loc = now.tz_convert("Europe/Helsinki")
    pub_end = pd.Timestamp((loc + pd.Timedelta(days=2 if loc.hour >= 14 else 1)).date(),
                           tz="Europe/Helsinki").tz_convert("UTC")
    w.price15 = w.price15[w.price15.index < pub_end]
    w.hourly.loc[w.hourly.index >= pub_end, "price"] = np.nan
    return w, now


class TestNoLeakage(unittest.TestCase):
    def test_future_prices_do_not_change_features(self):
        X1 = build_features(W, POST_PUBLICATION, 2)
        import copy
        w2 = copy.deepcopy(W)
        cut = pd.Timestamp("2025-06-10", tz="UTC")
        w2.hourly.loc[w2.hourly.index >= cut, ["price", "price_se1", "price_se3", "price_ee"]] *= 5
        X2 = build_features(w2, POST_PUBLICATION, 2)
        # rows issued before the cut (delivery ≤ cut + 3 days - pub/lead offsets) must be identical
        rows = X1.index[(X1.issue_time + pd.Timedelta(days=1)) < cut]
        cols = [c for c in X1.columns if c not in ("y", "issue_time", "delivery_date")]
        pd.testing.assert_frame_equal(X1.loc[rows, cols], X2.loc[rows, cols])

    def test_official_forecast_only_when_published(self):
        Xa = build_features(W, PRE_AUCTION, 1)
        Xb = build_features(W, POST_PUBLICATION, 1)
        self.assertGreater(Xa["cons_fc"].notna().mean(), 0.95)   # published 12:00 < issue 12:30
        self.assertEqual(Xb["cons_fc"].notna().sum(), 0)          # D+2 forecast not yet published

    def test_unplanned_outage_unknown_before_publication(self):
        import copy
        ev = W.events[(W.events.kind == "nuclear") & (~W.events.planned)].iloc[0]
        w2 = copy.deepcopy(W)
        w2.events = W.events.drop(index=ev.name)
        X1 = build_features(W, POST_PUBLICATION, 1)
        X2 = build_features(w2, POST_PUBLICATION, 1)
        early = X1.issue_time < ev.published
        late = (X1.issue_time >= ev.published) & (X1.index >= ev.start) & (X1.index < ev.announced_end) & (ev.end > X1.issue_time)
        # before publication the outage must be invisible; after publication it must be visible
        np.testing.assert_array_equal(X1.loc[early, "nuc_unavail"], X2.loc[early, "nuc_unavail"])
        if late.any():
            self.assertTrue((X1.loc[late, "nuc_unavail"] - X2.loc[late, "nuc_unavail"] == ev.mw).all())


class TestModelsAndForecast(unittest.TestCase):
    def test_models_fit_predict(self):
        X = build_features(W, POST_PUBLICATION, 1).dropna(subset=["y"])
        tr, te = X.iloc[:4000], X.iloc[4000:4100]
        for n in ("legacy_rlm", "weather_simple", "ridge", "hgb", "naive_prev_day"):
            p = make_model(n, ALL_GROUPS).fit(tr, tr.y.to_numpy()).predict(te)
            self.assertEqual(len(p), len(te))
            self.assertTrue(np.isfinite(p).all(), n)

    def test_forecast_dst_and_schema(self):
        # issued Friday 24 Oct 2025 15:30 after publication of Sat 25 Oct → forecasts 26–28 Oct;
        # 26 Oct 2025 is the 25-hour DST day → 100 quarter-hours
        w, now = _operational(W, "2025-10-24 15:30")
        fc = make_forecast(w, now, [{"source": "synthetic", "ok": True}], calib_days=60)
        self.assertEqual(fc["last_published_day"], "2025-10-25")
        self.assertEqual(fc["validation"]["final_model"], "hgb")
        self.assertEqual(fc["validation"]["interval_method"], "global_normalised")
        d1 = [p for p in fc["points"] if p["lead_day"] == 1]
        self.assertEqual(len(d1), 100)
        for p in fc["points"]:
            self.assertLessEqual(p["lo"], p["p50"])
            self.assertLessEqual(p["p50"], p["hi"])
        starts = [p["start"] for p in fc["points"]]
        self.assertEqual(len(starts), len(set(starts)))
        self.assertEqual(fc["reliability"], "normal")

    def test_missing_source_reduces_reliability(self):
        w, now = _operational(W, "2025-09-10 11:00")
        fc = make_forecast(w, now, [{"source": "open_meteo", "ok": False, "critical": True, "error": "down"}],
                           calib_days=60)
        self.assertEqual(fc["reliability"], "reduced")
        self.assertTrue(all(p["confidence"] == "low" for p in fc["points"]))
        self.assertEqual(fc["last_published_day"], "2025-09-10")   # before 14:00 → D+1 is forecast

    def test_extreme_prices_not_removed(self):
        X = build_features(W, POST_PUBLICATION, 1)
        self.assertEqual(X["y"].max(), W.hourly["price"].max())
        self.assertEqual(X["y"].min(), W.hourly["price"].min())

    def test_horizon_reliability_uses_coverage_and_sample_days(self):
        self.assertEqual(reliability_status(0.48, 0.9, 30, False), "heikko")
        self.assertEqual(reliability_status(0.88, 0.9, 30, True), "alentunut")
        self.assertEqual(reliability_status(0.9, 0.9, 13, False), "ei vielä arvioitavissa")
        self.assertEqual(reliability_status(0.56, 0.9, 6, False), "ei vielä arvioitavissa")

    def test_recent_performance_ignores_incomplete_local_days(self):
        with tempfile.TemporaryDirectory() as tmp:
            points, prices = [], []
            for day, count in ((dt.date(2025, 3, 1), 96), (dt.date(2025, 3, 2), 90)):
                idx = pd.date_range(pd.Timestamp(day, tz="Europe/Helsinki"), periods=count,
                                    freq="15min").tz_convert("UTC")
                for ts in idx:
                    points.append({"start": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "lead_day": 1,
                                   "p50": 10.0, "lo": 0.0, "hi": 20.0})
                    prices.append((ts, 10.0))
            Path(tmp, "forecast_20250303T0000.json").write_text(json.dumps({
                "issued_at_utc": "2025-03-03T00:00:00Z", "points": points}))
            price15 = pd.Series([v for _, v in prices], index=pd.DatetimeIndex([t for t, _ in prices]))
            perf = recent_performance(Path(tmp), price15)
            self.assertEqual(perf["by_lead"][0]["n"], 96)
            self.assertEqual(perf["by_lead"][0]["full_days"], 1)

    def test_missing_validation_results_are_optional_but_malformed_results_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(load_validation_results(Path(tmp)))
            Path(tmp, "validation.json").write_text(
                json.dumps({"forecasts": [{"x": 1}], "interval_corrections": {"1": 0}}))
            with self.assertRaises(FileNotFoundError):
                load_validation_results(Path(tmp))
            Path(tmp, "summary.json").write_text(json.dumps({"interval_corrections": {"1": 0}}))
            self.assertEqual(load_validation_results(Path(tmp))["interval_corrections"]["1"], 0)


if __name__ == "__main__":
    unittest.main()
