"""Market-regime classification from issue-time information only.

normal      – none of the triggers below
elevated    – tightness above its training 90th percentile, or ≥1 000 MW nuclear unavailable,
              or ≥500 MW announced import-capacity reduction, or export pressure in top decile
exceptional – tightness above training 99th percentile, or ≥1 500 MW nuclear unavailable together
              with ≥500 MW import reduction, or export pressure above the 99th percentile
              (negative-price risk)

Thresholds are quantiles of the TRAINING window (no look-ahead).  Whether regime-aware
calibration improves interval reliability is tested in validation (Mondrian conformal by regime).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def fit_thresholds(derived: pd.DataFrame) -> dict:
    return {"tight_q90": float(np.nanquantile(derived["tightness"], 0.90)),
            "tight_q99": float(np.nanquantile(derived["tightness"], 0.99)),
            "exp_q90": float(np.nanquantile(derived["export_pressure"], 0.90)),
            "exp_q99": float(np.nanquantile(derived["export_pressure"], 0.99))}


def classify(derived: pd.DataFrame, X: pd.DataFrame, th: dict) -> np.ndarray:
    t = derived["tightness"].to_numpy()
    ep = derived["export_pressure"].to_numpy()
    nuc = X["nuc_unavail"].to_numpy() if "nuc_unavail" in X else np.zeros(len(X))
    red = X["imp_reduction"].to_numpy() if "imp_reduction" in X else np.zeros(len(X))
    exc = (t > th["tight_q99"]) | ((nuc >= 1500) & (red >= 500)) | (ep > th["exp_q99"])
    ele = (t > th["tight_q90"]) | (nuc >= 1000) | (red >= 500) | (ep > th["exp_q90"])
    return np.where(exc, "exceptional", np.where(ele, "elevated", "normal"))
