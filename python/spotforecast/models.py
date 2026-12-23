"""Forecasting models: baselines, the original model (reference), and candidate ML models.

All learnable models share `FeaturePrep`, which (fitted on the training window only)
* learns physical sub-models from auxiliary training targets:
    wind power curve  : weather-forecast wind speed → capacity factor (isotonic)
    demand model      : temperature + calendar → consumption (ridge)
    solar model       : radiation × capacity → solar MW (linear)
* builds derived merit-order features (residual load, import tightness, export pressure)
  from whatever base groups are enabled – so group ablation removes a variable's influence
  everywhere, not just its raw column.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import HuberRegressor, Ridge
from sklearn.preprocessing import StandardScaler

from .features import DERIVED, FEATURE_GROUPS


class TargetTransform:
    """asinh variance-stabilising transform, standard in electricity price forecasting for
    spiky, possibly negative prices (Uniejewski, Weron & Ziel 2018)."""

    def __init__(self, kind: str = "asinh"):
        self.kind = kind

    def fit(self, y):
        self.m = float(np.median(y))
        self.s = float(np.median(np.abs(y - self.m))) or 1.0
        return self

    def fwd(self, y):
        return np.arcsinh((y - self.m) / self.s) if self.kind == "asinh" else y

    def inv(self, z):
        return np.sinh(z) * self.s + self.m if self.kind == "asinh" else z


class FeaturePrep:
    def __init__(self, groups: list[str], derived: bool = True, onehot_hour: bool = False):
        self.groups = list(groups)
        self.derived = derived
        self.onehot_hour = onehot_hour

    def _base_cols(self, X):
        cols = []
        for g in self.groups:
            cols += [c for c in FEATURE_GROUPS[g] if c in X.columns]
        return cols

    def fit(self, X: pd.DataFrame):
        g = set(self.groups)
        self.has = {k: k in g for k in FEATURE_GROUPS}
        self.cols = self._base_cols(X)
        tr = X
        # wind power curve
        self.wind_curve = None
        if self.has["wind"] and tr["aux_wind_cf"].notna().sum() > 500:
            m = tr[["wind100_w", "aux_wind_cf"]].dropna()
            self.wind_curve = IsotonicRegression(out_of_bounds="clip").fit(m["wind100_w"], m["aux_wind_cf"])
        # demand model
        self.dem_cols = [c for c in ["hdd", "temp_w"] if self.has["temperature"] and c in X] + \
            [c for c in ["sin_hod", "cos_hod", "is_weekend"] if self.has["calendar"]] + \
            [c for c in ["hol_any", "bridge_day", "xmas_period"] if self.has["holidays"]] + \
            [c for c in ["summer_shutdown"] if self.has["special_periods"]]
        self.dem_model = None
        if self.dem_cols and tr["aux_cons"].notna().sum() > 500:
            m = tr[self.dem_cols + ["aux_cons"]].dropna()
            Z = self._dem_design(m)
            self.dem_model = Ridge(alpha=1.0).fit(Z, m["aux_cons"])
        # solar
        self.solar_k = None
        if self.has["solar"] and tr["aux_solar_mw"].notna().sum() > 500:
            m = tr[["rad_w", "solar_cap", "aux_solar_mw"]].dropna()
            xx = (m["rad_w"] * m["solar_cap"]).to_numpy()
            self.solar_k = float((xx * m["aux_solar_mw"]).sum() / max((xx ** 2).sum(), 1e-9))
        out = self.transform(X)
        if self.derived and "tightness" in out:
            self.tight_q = np.nanquantile(out["tightness"], [0.01, 0.5, 0.9, 0.99])
        self.out_cols = list(out.columns)
        self.imputer = SimpleImputer(strategy="median", keep_empty_features=True).fit(out)
        return self

    def _dem_design(self, m):
        Z = m[self.dem_cols].to_numpy(dtype=float)
        if "hdd" in self.dem_cols:
            Z = np.column_stack([Z, m["hdd"].to_numpy() ** 2])
        return Z

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        out = X[self.cols].copy()
        if self.onehot_hour and "hour" in out:
            for hh in range(24):
                out[f"h{hh}"] = (X["hour"] == hh).astype(float)
        if not self.derived:
            return out
        wind = np.zeros(len(X))
        if self.wind_curve is not None:
            v = X["wind100_w"].to_numpy()
            cf = np.where(np.isnan(v), np.nan, self.wind_curve.predict(np.nan_to_num(v)))
            out["wind_mw_wx"] = cf * X["wind_cap"].to_numpy()
            wind = out["wind_mw_wx"].to_numpy()
        if self.has.get("wind_official") and "wind_fc" in X:
            wf = X["wind_fc"].to_numpy()
            wind = np.where(np.isnan(wf), wind, wf)
        if self.dem_model is not None:
            dem = self.dem_model.predict(np.nan_to_num(self._dem_design(X)))
        else:
            dem = np.full(len(X), 9500.0)
        if self.has.get("demand_official") and "cons_fc" in X:
            cf_ = X["cons_fc"].to_numpy()
            dem = np.where(np.isnan(cf_), dem, cf_)
        out["demand_proxy"] = dem
        solar = np.zeros(len(X))
        if self.solar_k is not None:
            solar = np.nan_to_num(X["rad_w"].to_numpy() * X["solar_cap"].to_numpy() * self.solar_k)
        if self.has.get("solar_official") and "solar_fc" in X:
            sf = X["solar_fc"].to_numpy()
            solar = np.where(np.isnan(sf), solar, sf)
        nuc = X["nuc_unavail"].to_numpy() if self.has["nuclear"] else 0.0
        res = dem - np.nan_to_num(wind) - solar + nuc
        out["res_load"] = res
        cap = X["imp_cap"].to_numpy() if self.has["transmission"] else 4000.0
        ecap = X["exp_cap"].to_numpy() if self.has["transmission"] else 3800.0
        # 7000 MW ≈ typical domestic dispatchable supply (CHP+hydro+nuclear); a level shift only
        out["tightness"] = (res - 7000.0) / cap
        out["export_pressure"] = (7000.0 - res) / ecap
        return out

    def matrix(self, X: pd.DataFrame) -> np.ndarray:
        out = self.transform(X)[self.out_cols]
        return self.imputer.transform(out)


# --------------------------------------------------------------------------------------
class Model:
    name = "base"
    window_days: int | None = 365

    def fit(self, X: pd.DataFrame, y: np.ndarray):
        raise NotImplementedError

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        raise NotImplementedError


class ColumnBaseline(Model):
    """Non-learning baselines reading an issue-time-available column."""

    def __init__(self, name: str, col: str):
        self.name, self.col = name, col
        self.window_days = 30

    def fit(self, X, y):
        self.fallback = float(np.nanmedian(y)) if len(y) else 0.0
        return self

    def predict(self, X):
        v = X[self.col].to_numpy(dtype=float)
        return np.where(np.isnan(v), X["mean_d0"].fillna(self.fallback).to_numpy(), v)


class SkModel(Model):
    def __init__(self, name, estimator_fn, groups, transform="asinh", derived=True,
                 onehot_hour=False, scale=False, window_days=365, fit_kwargs=None):
        self.name = name
        self.estimator_fn = estimator_fn
        self.groups = groups
        self.transform = transform
        self.derived = derived
        self.onehot_hour = onehot_hour
        self.scale = scale
        self.window_days = window_days

    def fit(self, X, y):
        self.prep = FeaturePrep(self.groups, derived=self.derived, onehot_hour=self.onehot_hour).fit(X)
        Z = self.prep.matrix(X)
        if self.scale:
            self.scaler = StandardScaler().fit(Z)
            Z = self.scaler.transform(Z)
        self.tt = TargetTransform(self.transform).fit(y)
        self.est = self.estimator_fn().fit(Z, self.tt.fwd(y))
        return self

    def design(self, X):
        Z = self.prep.matrix(X)
        return self.scaler.transform(Z) if self.scale else Z

    def predict(self, X):
        return self.tt.inv(self.est.predict(self.design(X)))


class LegacyRLM(SkModel):
    """Re-implementation of the ORIGINAL application's model for reference:
    Huber robust regression on single-point (Vaasa) temperature and 10 m wind, sin/cos hour and a
    weekend flag, trained on the most recent ≤30 days, no target transform.
    (statsmodels RLM with HuberT ≈ sklearn HuberRegressor with epsilon 1.345.)
    Unlike the original, it receives FORECAST weather of the correct vintage – the original used
    an observation archive (Meteostat) for future hours, which cannot provide forecasts."""

    def __init__(self, window_days=30):
        super().__init__("legacy_rlm", lambda: HuberRegressor(epsilon=1.345, alpha=0.0, max_iter=500),
                         groups=[], transform="none", derived=False, scale=True, window_days=window_days)
        self.cols = ["temp_vaasa", "wind10_vaasa", "sin_hod", "cos_hod", "is_weekend"]

    def fit(self, X, y):
        Z = X[self.cols].to_numpy(dtype=float)
        self.imp = SimpleImputer(strategy="median").fit(Z)
        self.scaler = StandardScaler().fit(self.imp.transform(Z))
        self.est = self.estimator_fn().fit(self.scaler.transform(self.imp.transform(Z)), y)
        return self

    def predict(self, X):
        return self.est.predict(self.scaler.transform(self.imp.transform(X[self.cols].to_numpy(dtype=float))))


class SimpleWeather(LegacyRLM):
    """'Simple weather-based model' baseline: ridge on spatially weighted forecast temperature and
    100 m wind + diurnal/weekly terms, one-year window."""

    def __init__(self):
        super().__init__(window_days=365)
        self.name = "weather_simple"
        self.estimator_fn = lambda: Ridge(alpha=1.0)
        self.cols = ["temp_w", "hdd", "wind100_w", "sin_hod", "cos_hod", "is_weekend"]


class Ensemble(Model):
    def __init__(self, name, members: list[Model], weights=None):
        self.name = name
        self.members = members
        self.weights = weights
        self.window_days = max(m.window_days or 0 for m in members)

    def fit(self, X, y):
        for m in self.members:
            m.fit(X, y)
        return self

    @property
    def prep(self):
        """Feature preparation of the first learnable member (used for regimes/diagnostics)."""
        for m in self.members:
            if hasattr(m, "prep"):
                return m.prep
        raise AttributeError("prep")

    def predict(self, X):
        P = np.column_stack([m.predict(X) for m in self.members])
        w = np.ones(P.shape[1]) / P.shape[1] if self.weights is None else np.asarray(self.weights)
        return P @ w


ALL_GROUPS = list(FEATURE_GROUPS)


def make_model(name: str, groups: list[str], **hp) -> Model:
    g = [x for x in groups if x != "single_point_weather"]
    if name == "naive_prev_day":
        return ColumnBaseline(name, "lag_d0")
    if name == "naive_prev_week":
        return ColumnBaseline(name, "lag_w")
    if name == "seasonal_avg":
        return ColumnBaseline(name, "seas_avg_28")
    if name == "weather_simple":
        return SimpleWeather()
    if name == "legacy_rlm":
        return LegacyRLM()
    if name == "ridge":
        a = hp.get("alpha", 3.0)
        return SkModel("ridge", lambda: Ridge(alpha=a), g, transform=hp.get("transform", "asinh"),
                       onehot_hour=True, scale=True, window_days=hp.get("window_days", 365))
    if name == "rf":
        return SkModel("rf", lambda: RandomForestRegressor(
            n_estimators=hp.get("n_estimators", 60), max_depth=hp.get("max_depth", 16),
            min_samples_leaf=hp.get("min_samples_leaf", 5), max_samples=0.5, max_features=0.5,
            n_jobs=-1, random_state=0), g, transform=hp.get("transform", "asinh"),
            window_days=hp.get("window_days", 365))
    if name == "hgb":
        return SkModel("hgb", lambda: HistGradientBoostingRegressor(
            learning_rate=hp.get("learning_rate", 0.1), max_iter=hp.get("max_iter", 150), early_stopping=False,
            max_leaf_nodes=hp.get("max_leaf_nodes", 31), min_samples_leaf=hp.get("min_samples_leaf", 40),
            l2_regularization=hp.get("l2", 1.0), loss=hp.get("loss", "squared_error"),
            random_state=0), g, transform=hp.get("transform", "asinh"),
            window_days=hp.get("window_days", 365))
    if name == "hgb_q":   # quantile model for interval comparison
        q = hp["quantile"]
        return SkModel(f"hgb_q{q}", lambda: HistGradientBoostingRegressor(
            loss="quantile", quantile=q, learning_rate=0.07, max_iter=200, min_samples_leaf=40, early_stopping=False,
            random_state=0), g, transform="asinh", window_days=hp.get("window_days", 365))
    if name == "ensemble":
        members = hp.get("members", ["hgb", "ridge"])
        hps = hp.get("hps", {})
        return Ensemble("ensemble", [make_model(m, groups, **hps.get(m, {})) for m in members])
    if name == "sarimax":
        try:
            from .sarimax_model import SarimaxModel  # optional dependency (statsmodels)
        except ImportError as e:
            raise RuntimeError("SARIMAX requires statsmodels (pip install statsmodels)") from e
        return SarimaxModel()
    raise ValueError(name)
