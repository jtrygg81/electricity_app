"""Optional SARIMAX benchmark (requires statsmodels; NOT executed in the build environment).

Daily-mean SARIMAX(1,0,1)(1,0,1,7) with exogenous issue-time features (daily mean tightness proxy
inputs), combined with the mean intraday profile of the last 28 published days.  Hourly SARIMAX
with 24/168 seasonality is computationally impractical for rolling retraining on one CPU."""
from __future__ import annotations

import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX  # noqa: F401  (ImportError handled by caller)

from .models import Model

EXOG = ["temp_w", "wind100_w", "nuc_unavail", "imp_cap"]


class SarimaxModel(Model):
    name = "sarimax"
    window_days = 365

    def fit(self, X, y):
        df = X[["delivery_date", "hour"] + EXOG].copy()
        df["y"] = y
        daily = df.groupby("delivery_date").mean(numeric_only=True)
        self.profile = (df.assign(dev=df["y"] - df.groupby("delivery_date")["y"].transform("mean"))
                        .groupby("hour")["dev"].mean())
        ex = daily[EXOG].fillna(daily[EXOG].median())
        self.ex_med = daily[EXOG].median()
        self.res = SARIMAX(daily["y"].to_numpy(), exog=ex.to_numpy(), order=(1, 0, 1),
                           seasonal_order=(1, 0, 1, 7)).fit(disp=False)
        self.last_date = daily.index.max()
        return self

    def predict(self, X):
        daily = X.groupby("delivery_date")[EXOG].mean().fillna(self.ex_med)
        steps = max((d - self.last_date).days for d in daily.index)
        future_ex = np.repeat(daily.to_numpy()[-1:], steps, axis=0)
        fc = self.res.forecast(steps=steps, exog=future_ex)
        dmap = {d: fc[(d - self.last_date).days - 1] for d in daily.index}
        return np.array([dmap[d] for d in X["delivery_date"]]) + self.profile.reindex(X["hour"]).fillna(0).to_numpy()
