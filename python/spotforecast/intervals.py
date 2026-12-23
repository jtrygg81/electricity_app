"""Prediction intervals.

Default: *rolling, normalised, Mondrian split-conformal* intervals.  For each issue day the
calibration set is the out-of-sample residuals of the previous `calib_days` whose outcome was
already known at issue time.  Residuals are normalised by an issue-time volatility scale
(std of hourly prices over the last 7 published days + 5 EUR/MWh) and calibrated separately per
lead (and optionally per market regime).  Lower and upper quantiles are taken separately
(asymmetric intervals – price errors are right-skewed).

Alternative compared in validation: quantile gradient boosting (models.make_model('hgb_q')).
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd


def conformal(pred: pd.DataFrame, alpha: float, calib_days: int = 180, by: tuple[str, ...] = ("lead",),
              normalise: bool = True, pub_offset: int = 1, min_n: int = 200) -> pd.DataFrame:
    """pred must contain y, pred, issue_day, delivery_date, scale (if normalise), and `by` columns."""
    df = pred.copy()
    scale = df["scale"].to_numpy() if normalise else np.ones(len(df))
    df["_r"] = (df["y"] - df["pred"]) / scale
    df["lo"] = np.nan
    df["hi"] = np.nan
    keys = list(by)
    groups = df.groupby(keys) if keys else [((), df)]
    for key, g in groups:
        g = g.sort_values("issue_day")
        days = np.array(sorted(set(g["issue_day"])))
        known_until = {d: d + dt.timedelta(days=pub_offset) for d in days}
        deliv = np.asarray(g["delivery_date"])
        r = g["_r"].to_numpy()
        for d in days:
            k = known_until[d]
            m = (deliv <= k) & (deliv > k - dt.timedelta(days=calib_days)) & ~np.isnan(r)
            if m.sum() < min_n:
                continue
            ql, qh = np.quantile(r[m], [alpha / 2, 1 - alpha / 2])
            rows = g.index[g["issue_day"].to_numpy() == d]
            s = df.loc[rows, "scale"].to_numpy() if normalise else 1.0
            df.loc[rows, "lo"] = df.loc[rows, "pred"].to_numpy() + ql * s
            df.loc[rows, "hi"] = df.loc[rows, "pred"].to_numpy() + qh * s
    return df.drop(columns="_r")


def confidence_label(width: np.ndarray, thresholds: tuple[float, float]) -> np.ndarray:
    """'high' / 'medium' / 'low' confidence from interval width; thresholds are the terciles of
    widths observed in validation (stored with the model), not arbitrary constants."""
    return np.where(width <= thresholds[0], "high", np.where(width <= thresholds[1], "medium", "low"))
