import datetime as dt
import io
import unittest
import warnings
import zipfile

import numpy as np
import pandas as pd

from spotforecast import calendar_fi as C
from spotforecast.intervals import conformal
from spotforecast.metrics import point_metrics
from spotforecast.validation import (_interval_correction, corrected_interval_coverage,
                                    eur_mwh_to_ct_kwh, live_periods)
from spotforecast.sources import prices
from spotforecast.sources.entsoe import parse_timeseries_xml, parse_unavailability_zip, unavailable_mw_at_issue
from spotforecast.sources.http import HttpClient, SourceError, redact
from spotforecast.timeutils import clean_series, day_grid, delivery_day_bounds, to_utc
from spotforecast.ev import PriceSeries, plan_charging
from spotforecast.explain import remove_unstable_nuclear, _detail

warnings.filterwarnings("ignore")


class TestTime(unittest.TestCase):
    def test_dst_day_lengths(self):
        for d, hours in ((dt.date(2026, 3, 29), 23), (dt.date(2026, 10, 25), 25), (dt.date(2026, 6, 1), 24)):
            s, e = delivery_day_bounds(d)
            self.assertEqual((e - s) / pd.Timedelta(hours=1), hours)
            self.assertEqual(len(day_grid(d)), hours * 4)

    def test_naive_rejected(self):
        with self.assertRaises(ValueError):
            to_utc(pd.Timestamp("2026-01-01 00:00"))

    def test_clean_series_dedup_gap_and_expansion(self):
        idx = pd.DatetimeIndex(["2026-01-01T00:00Z", "2026-01-01T01:00Z", "2026-01-01T01:00Z", "2026-01-01T03:00Z"])
        s = pd.Series([10.0, 20.0, 21.0, -5.0], index=idx)
        out, rep = clean_series(s, "p")
        self.assertEqual(rep["n_dup"], 1)
        self.assertEqual(out["2026-01-01T01:15Z"], 21.0)           # latest duplicate kept, step-expanded
        self.assertTrue(np.isnan(out["2026-01-01T02:00Z"]))         # gap stays NaN (never fabricated)
        self.assertEqual(out["2026-01-01T03:45Z"], -5.0)            # negative price preserved
        self.assertEqual(len(out), 16)


class TestCalendar(unittest.TestCase):
    def test_easter(self):
        self.assertEqual(C.easter_sunday(2024), dt.date(2024, 3, 31))
        self.assertEqual(C.easter_sunday(2025), dt.date(2025, 4, 20))
        self.assertEqual(C.easter_sunday(2026), dt.date(2026, 4, 5))

    def test_fixed_and_moving(self):
        h = C.finnish_holidays(2026)
        self.assertEqual(h[dt.date(2026, 6, 19)], "midsummer")
        self.assertEqual(h[dt.date(2026, 10, 31)], "all_saints")
        self.assertEqual(h[dt.date(2026, 5, 14)], "ascension")
        self.assertEqual(h[dt.date(2026, 12, 6)], "independence")
        self.assertTrue(C.is_bridge_day(dt.date(2026, 5, 15)))     # Friday after Ascension
        self.assertFalse(C.is_bridge_day(dt.date(2026, 5, 13)))


class FakeHttp(HttpClient):
    def __init__(self, routes):
        super().__init__()
        self.routes = routes

    def get(self, url, params=None, headers=None, ttl_s=3600, expect="json"):
        for k, v in self.routes.items():
            if k in url:
                if isinstance(v, Exception):
                    raise v
                return v
        raise SourceError("no route")


class TestPrices(unittest.TestCase):
    def test_vat_removal(self):
        idx = pd.DatetimeIndex(["2026-01-01T00:00Z", "2026-01-01T00:15Z"])
        s = prices._remove_vat(pd.Series([12.55, -0.5], index=idx))
        self.assertAlmostEqual(s.iloc[0], 100.0, places=6)          # 12.55 c/kWh incl 25.5 % → 100 €/MWh
        self.assertAlmostEqual(s.iloc[1], -5.0, places=6)           # negative passed through
        old = prices.vat_rate_at(pd.DatetimeIndex(["2023-01-15T00:00Z", "2024-01-01T00:00Z"]))
        self.assertEqual(list(old), [0.10, 0.24])

    def test_elering_parse_and_fallback(self):
        ts = int(pd.Timestamp("2026-01-01T00:00Z").timestamp())
        js = {"success": True, "data": {"fi": [{"timestamp": ts + 900 * i, "price": float(i)} for i in range(8)]}}
        s, st = prices.get_fi_prices(FakeHttp({"elering": js}), pd.Timestamp("2026-01-01", tz="UTC"),
                                     pd.Timestamp("2026-01-01T02:00Z"))
        self.assertEqual(len(s), 8)
        self.assertTrue(st[0]["ok"])
        por = {"prices": [{"price": 12.55, "startDate": "2026-01-01T00:00:00.000Z", "endDate": "x"}]}
        s, st = prices.get_fi_prices(FakeHttp({"elering": SourceError("down"), "porssisahko": por}),
                                     pd.Timestamp("2026-01-01", tz="UTC"), pd.Timestamp("2026-01-02", tz="UTC"))
        self.assertFalse(st[0]["ok"])
        self.assertAlmostEqual(s.iloc[0], 100.0, places=6)
        with self.assertRaises(SourceError):
            prices.get_fi_prices(FakeHttp({"elering": SourceError("x"), "porssisahko": SourceError("y")}),
                                 pd.Timestamp("2026-01-01", tz="UTC"), pd.Timestamp("2026-01-02", tz="UTC"))


A44 = """<?xml version="1.0" encoding="UTF-8"?>
<Publication_MarketDocument xmlns="urn:iec62325.351:tc57wg16:451-3:publicationdocument:7:3">
<TimeSeries><mRID>1</mRID><businessType>A62</businessType><curveType>A03</curveType>
<Period><timeInterval><start>2026-10-24T21:00Z</start><end>2026-10-25T22:00Z</end></timeInterval>
<resolution>PT15M</resolution>
<Point><position>1</position><price.amount>10.5</price.amount></Point>
<Point><position>5</position><price.amount>-1.25</price.amount></Point>
<Point><position>99</position><price.amount>80</price.amount></Point>
</Period></TimeSeries></Publication_MarketDocument>"""

ACK = """<Acknowledgement_MarketDocument xmlns="urn:x"><Reason><code>999</code>
<text>No matching data found for Data item</text></Reason></Acknowledgement_MarketDocument>"""

UNAV = """<Unavailability_MarketDocument xmlns="urn:u"><mRID>abc</mRID><revisionNumber>2</revisionNumber>
<createdDateTime>2026-01-10T08:00:00Z</createdDateTime><docStatus><value>A05</value></docStatus>
<TimeSeries><businessType>A54</businessType>
<start_DateAndOrTime.date>2026-01-10</start_DateAndOrTime.date><start_DateAndOrTime.time>06:00:00Z</start_DateAndOrTime.time>
<end_DateAndOrTime.date>2026-01-12</end_DateAndOrTime.date><end_DateAndOrTime.time>06:00:00Z</end_DateAndOrTime.time>
<production_RegisteredResource.pSRType.psrType>B14</production_RegisteredResource.pSRType.psrType>
<production_RegisteredResource.pSRType.powerSystemResources.name>OL3</production_RegisteredResource.pSRType.powerSystemResources.name>
<production_RegisteredResource.pSRType.powerSystemResources.nominalP>1600</production_RegisteredResource.pSRType.powerSystemResources.nominalP>
<Available_Period><Point><position>1</position><quantity>0</quantity></Point></Available_Period>
</TimeSeries></Unavailability_MarketDocument>"""


class TestEntsoe(unittest.TestCase):
    def test_a03_curve_and_dst_25h(self):
        df = parse_timeseries_xml(A44)
        self.assertEqual(len(df), 100)                              # 25-hour day at 15 min
        self.assertEqual(df.value.iloc[3], 10.5)                    # forward-filled (A03)
        self.assertEqual(df.value.iloc[4], -1.25)
        self.assertEqual(df.value.iloc[97], -1.25)
        self.assertEqual(df.value.iloc[98], 80)

    def test_ack_no_data(self):
        self.assertTrue(parse_timeseries_xml(ACK).empty)

    def test_unavailability_known_at_issue(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.xml", UNAV)
        ev = parse_unavailability_zip(buf.getvalue())
        self.assertEqual(ev.iloc[0]["unit"], "OL3")
        grid = pd.date_range("2026-01-11", periods=4, freq="h", tz="UTC")
        before = unavailable_mw_at_issue(ev, grid, pd.Timestamp("2026-01-10T07:00Z"))
        after = unavailable_mw_at_issue(ev, grid, pd.Timestamp("2026-01-10T09:00Z"))
        self.assertEqual(before.sum(), 0)                           # not yet published → unknown
        self.assertEqual(after.iloc[0], 1600)


class TestEntsoeOutageQuery(unittest.TestCase):
    def test_queries_split_to_max_one_year_and_deduplicated(self):
        from spotforecast.config import Settings
        from spotforecast.sources.entsoe import EntsoeClient
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.xml", UNAV)
        blob = buf.getvalue()
        calls = []

        class Rec(HttpClient):
            def get(self, url, params=None, headers=None, ttl_s=3600, expect="json"):
                calls.append(dict(params))
                if params["documentType"] == "A77":
                    raise SourceError("HTTP 400 for x: No matching data found for Data item ...")
                return blob

        c = EntsoeClient(Rec(), Settings(entsoe_token="t"))
        ev = c.generation_unavailability("FI", pd.Timestamp("2025-11-18 15:35", tz="UTC"),
                                         pd.Timestamp("2026-12-31", tz="UTC"))
        a80 = [p for p in calls if p["documentType"] == "A80"]
        self.assertEqual(len(a80), 14)                               # Nov 2025 ... Dec 2026, monthly
        for p in a80:
            d = pd.Timestamp(p["periodEnd"]) - pd.Timestamp(p["periodStart"])
            self.assertLessEqual(d, pd.Timedelta(days=31))
        self.assertEqual(a80[0]["periodStart"], "202511180000")      # day-aligned
        self.assertEqual(a80[1]["periodStart"], "202512010000")      # month-aligned (cacheable)
        self.assertEqual(len(ev), 1)                                 # same event in every window -> once


class TestHttp(unittest.TestCase):
    def test_https_only_and_redaction(self):
        with self.assertRaises(SourceError):
            HttpClient().get("http://example.com")
        self.assertNotIn("SECRET", redact("https://x/api?securityToken=SECRET&a=1"))


class TestMetricsIntervals(unittest.TestCase):
    def test_metrics(self):
        m = point_metrics([0, 10, 200], [1, 9, 190])
        self.assertAlmostEqual(m["mae"], 4.0)
        self.assertEqual(m["n_spike"], 1)

    def test_conformal_coverage(self):
        rng = np.random.default_rng(0)
        days = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(400)]
        rows = []
        for d in days:
            for h in range(24):
                rows.append({"issue_day": d, "delivery_date": d + dt.timedelta(days=2), "lead": 1,
                             "y": rng.standard_t(4) * 10, "pred": 0.0, "scale": 1.0, "regime": "normal"})
        df = pd.DataFrame(rows)
        c = conformal(df, 0.1, normalise=False)
        t = c.dropna(subset=["lo"])
        cov = ((t.y >= t.lo) & (t.y <= t.hi)).mean()
        self.assertAlmostEqual(cov, 0.9, delta=0.02)

    def test_interval_correction_uses_nonnegative_out_of_sample_excess(self):
        rows = pd.DataFrame({"y": [0.0, 0.0, 5.0], "lo": [-1.0] * 3, "hi": [1.0] * 3})
        self.assertEqual(_interval_correction(rows, 0.9), 4.0)
        self.assertEqual(_interval_correction(rows.iloc[:0], 0.9), 0.0)

    def test_corrected_interval_coverage_and_unit_conversion(self):
        rows = pd.DataFrame({
            "y": [1.0, 2.0, 20.0],
            "pred": [1.0, 2.0, 20.0],
            "lo": [-1.0, 1.0, 18.0],
            "hi": [3.0, 3.0, 22.0],
        })
        self.assertAlmostEqual(corrected_interval_coverage(rows, 1.0), 1.0)
        self.assertAlmostEqual(eur_mwh_to_ct_kwh(1.3488988695404345), 0.13488988695404345)
        self.assertAlmostEqual(rows["lo"].iloc[0] - 1.3488988695404345, -2.3488988695404345)

    def test_live_periods_require_history_and_leave_a_test_window(self):
        from types import SimpleNamespace

        idx = pd.date_range("2025-01-01", periods=24 * 730, freq="h", tz="UTC")
        world = SimpleNamespace(hourly=pd.DataFrame({"price": 1.0}, index=idx))
        periods = live_periods(world, dt.date(2027, 1, 1))
        self.assertEqual(periods.sel_start, dt.date(2025, 7, 1))
        self.assertEqual(periods.sel_end - periods.sel_start, dt.timedelta(days=90))
        self.assertGreaterEqual((periods.test_end - periods.test_start).days, 60)
        with self.assertRaisesRegex(RuntimeError, "at least 60"):
            live_periods(world, dt.date(2025, 11, 1))

    def test_live_periods_preserve_a_sixty_day_test_for_limited_history(self):
        from types import SimpleNamespace

        idx = pd.date_range("2025-01-01", periods=24 * 455, freq="h", tz="UTC")
        world = SimpleNamespace(hourly=pd.DataFrame({"price": 1.0}, index=idx))
        today = dt.date(2025, 1, 1) + dt.timedelta(days=455)
        periods = live_periods(world, today)
        self.assertGreaterEqual((periods.test_end - periods.test_start).days, 60)

    def test_unstable_nuclear_and_seasonal_temperature_explanation(self):
        unstable = [
            {"factors": [{"key": "nuclear", "effect_eur_mwh": -0.12}]},
            {"factors": [{"key": "nuclear", "effect_eur_mwh": 0.30}]},
        ]
        remove_unstable_nuclear(unstable)
        self.assertTrue(all(not any(f["key"] == "nuclear" for f in x["factors"]) for x in unstable))

        ref = pd.DataFrame({
            "delivery_date": [dt.date(2025, 1, 15)] * 3 + [dt.date(2025, 7, 15)] * 3,
            "temp_w": [0.0, 1.0, -1.0, 20.0, 21.0, 19.0],
        })
        xd = pd.DataFrame({"delivery_date": [dt.date(2025, 1, 20)], "temp_w": [2.0]})
        detail = _detail("temperature", xd, ref)
        self.assertIn("tavanomainen samaan vuodenaikaan 0.0 °C", detail)


class TestEV(unittest.TestCase):
    def test_plan(self):
        idx = pd.date_range("2026-01-01", periods=16, freq="15min", tz="UTC")
        p = np.array([50, 40, 10, 5, 60, 70, 3, 80, 90, 100, 1, 2, 30, 30, 30, 30], float)
        ps = PriceSeries(idx, p, p - 5, p + 5, np.ones(16, bool))
        plan = plan_charging(ps, energy_kwh=11, power_kw=11, earliest=idx[0], deadline=idx[-1])
        self.assertEqual(len(plan.periods), 4)
        self.assertAlmostEqual(plan.expected_cost_eur, (1 + 2 + 3 + 5) / 1000 * 2.75)
        plan_c = plan_charging(ps, 11, 11, idx[0], idx[-1], contiguous=True)
        self.assertEqual(plan_c.periods[0], idx[10])


if __name__ == "__main__":
    unittest.main()
