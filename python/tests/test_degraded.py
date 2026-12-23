"""Forecasting must degrade gracefully (never crash, never invent data) when whole sources are
missing – e.g. the Open-Meteo history request timing out and no Fingrid key."""
import copy
import unittest
import warnings

import numpy as np
import pandas as pd

from spotforecast.publish import make_forecast
from spotforecast.synthetic import generate

warnings.filterwarnings("ignore")


class TestDegraded(unittest.TestCase):
    W = generate("2025-01-01", "2025-08-01", seed=5)

    def _run(self, wipe_aux):
        w = copy.deepcopy(self.W)
        for k in w.wx_fc:
            w.wx_fc[k][:] = np.nan
        if wipe_aux:
            w.official.loc[:, :] = np.nan
            for c in [c for c in w.hourly.columns if c.startswith("aux_")]:
                w.hourly[c] = np.nan
        now = pd.Timestamp("2025-07-20 11:00", tz="Europe/Helsinki").tz_convert("UTC")
        pub_end = pd.Timestamp("2025-07-21", tz="Europe/Helsinki").tz_convert("UTC")
        w.price15 = w.price15[w.price15.index < pub_end]
        w.hourly.loc[w.hourly.index >= pub_end, "price"] = np.nan
        status = [{"source": "open_meteo", "ok": False, "critical": True, "error": "timeout"},
                  {"source": "fingrid", "ok": False, "error": "no FINGRID_API_KEY"}]
        fc = make_forecast(w, now, status, calib_days=60)
        self.assertEqual(fc["reliability"], "reduced")
        vals = [p["p50"] for p in fc["points"] if p.get("lead_day")]
        self.assertTrue(len(vals) > 0)
        self.assertTrue(np.all(np.isfinite(vals)))

    def test_no_weather_but_fingrid_actuals(self):
        # reproduces the first live run: weather history timed out, Fingrid data present
        self._run(wipe_aux=False)

    def test_no_weather_and_no_fingrid(self):
        self._run(wipe_aux=True)


if __name__ == "__main__":
    unittest.main()
