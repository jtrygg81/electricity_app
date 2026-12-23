"""Forecast evaluation metrics (EUR/MWh unless stated)."""
from __future__ import annotations

import numpy as np
import pandas as pd

SPIKE_EUR_MWH = 150.0   # 15 c/kWh VAT 0
LOW_EUR_MWH = 10.0      # 1 c/kWh VAT 0


def _prf(true, pred):
    tp = np.sum(true & pred)
    p = tp / max(np.sum(pred), 1)
    r = tp / max(np.sum(true), 1)
    f = 2 * p * r / max(p + r, 1e-12)
    return p, r, f, int(np.sum(true))


def point_metrics(y, p) -> dict:
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    m = ~(np.isnan(y) | np.isnan(p))
    y, p = y[m], p[m]
    e = p - y
    sst = np.sum((y - y.mean()) ** 2)
    sp = _prf(y > SPIKE_EUR_MWH, p > SPIKE_EUR_MWH)
    lo = _prf(y < LOW_EUR_MWH, p < LOW_EUR_MWH)
    return {"n": int(len(y)), "mae": float(np.mean(np.abs(e))), "rmse": float(np.sqrt(np.mean(e ** 2))),
            "bias": float(np.mean(e)), "medae": float(np.median(np.abs(e))),
            "r2": float(1 - np.sum(e ** 2) / sst) if sst > 0 else np.nan,
            "spike_precision": sp[0], "spike_recall": sp[1], "spike_f1": sp[2], "n_spike": sp[3],
            "low_precision": lo[0], "low_recall": lo[1], "low_f1": lo[2], "n_low": lo[3]}


def interval_metrics(y, lo, hi, alpha) -> dict:
    y, lo, hi = (np.asarray(a, float) for a in (y, lo, hi))
    m = ~(np.isnan(y) | np.isnan(lo) | np.isnan(hi))
    y, lo, hi = y[m], lo[m], hi[m]
    cover = (y >= lo) & (y <= hi)
    width = hi - lo
    # Winkler / interval score (lower is better)
    score = width + (2 / alpha) * (lo - y) * (y < lo) + (2 / alpha) * (y - hi) * (y > hi)
    return {"coverage": float(cover.mean()), "nominal": 1 - alpha, "mean_width": float(width.mean()),
            "median_width": float(np.median(width)), "interval_score": float(score.mean())}


def cheapest_hours_overlap(df: pd.DataFrame, k: int = 3, pred_col="pred") -> float:
    """Share of each day's k truly cheapest hours that the forecast also ranks in its k cheapest."""
    vals = []
    for _, g in df.groupby("delivery_date"):
        if len(g) < 20:
            continue
        t = set(g.nsmallest(k, "y").index)
        f = set(g.nsmallest(k, pred_col).index)
        vals.append(len(t & f) / k)
    return float(np.mean(vals)) if vals else np.nan


def daily_block_bootstrap_diff(df: pd.DataFrame, a: str, b: str, n_boot: int = 500, seed: int = 0) -> dict:
    """MAE(a) - MAE(b) with 95 % CI from a bootstrap over delivery DAYS (preserves intraday
    dependence).  Negative = a better."""
    rng = np.random.default_rng(seed)
    d = df.assign(ea=(df[a] - df["y"]).abs(), eb=(df[b] - df["y"]).abs()).groupby("delivery_date")[["ea", "eb"]].agg(["sum", "count"])
    sa, sb, n = d[("ea", "sum")].to_numpy(), d[("eb", "sum")].to_numpy(), d[("ea", "count")].to_numpy()
    point = sa.sum() / n.sum() - sb.sum() / n.sum()
    k = len(sa)
    boots = np.empty(n_boot)
    for i in range(n_boot):
        j = rng.integers(0, k, k)
        boots[i] = sa[j].sum() / n[j].sum() - sb[j].sum() / n[j].sum()
    lo, hi = np.quantile(boots, [0.025, 0.975])
    return {"diff": float(point), "ci_lo": float(lo), "ci_hi": float(hi), "n_days": int(k)}


def season_of(dates) -> np.ndarray:
    m = np.array([d.month for d in dates])
    return np.select([np.isin(m, [12, 1, 2]), np.isin(m, [3, 4, 5]), np.isin(m, [6, 7, 8])],
                     ["winter", "spring", "summer"], "autumn")
