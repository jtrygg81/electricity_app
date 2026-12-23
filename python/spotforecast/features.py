"""Vintage-aware feature construction.

For an issue configuration and a lead L, every row is one DELIVERY HOUR and contains only
information available at the issue time:

    issue day D, issue time T = D at `issue_hour:issue_minute` Europe/Helsinki
    last published price day P = D + pub_offset   (0 before the ~14:00 publication, 1 after)
    delivery day = P + L

* weather: the Open-Meteo vintage N = ceil((t - T)/24 h) (forecast issued N days before valid time)
* official D-1 forecasts: only if their publication time is ≤ T
* price lags: only days ≤ P
* outages / capacity reductions: only messages published ≤ T; unplanned outages last until
  their ANNOUNCED end (true end unknown at T)
* slow series: as-of T
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .calendar_fi import time_features
from .timeutils import HEL
from .world import MAX_VINTAGE, World


@dataclass(frozen=True)
class IssueConfig:
    name: str
    issue_hour: int
    issue_minute: int
    pub_offset: int           # last published delivery day relative to issue day
    leads: tuple[int, ...]

    def describe(self) -> str:
        return (f"{self.name}: issued {self.issue_hour:02d}:{self.issue_minute:02d} Helsinki, "
                f"prices known through D+{self.pub_offset}, forecasts D+{self.pub_offset + min(self.leads)}"
                f"…D+{self.pub_offset + max(self.leads)}")


PRE_AUCTION = IssueConfig("pre_auction", 12, 30, 0, (1, 2, 3))
POST_PUBLICATION = IssueConfig("post_publication", 15, 0, 1, (1, 2, 3))
EXTENDED = IssueConfig("post_publication_ext", 15, 0, 1, (1, 2, 3, 4, 5, 6))

FEATURE_GROUPS: dict[str, list[str]] = {
    "calendar": ["hour", "dow", "is_weekend", "sin_hod", "cos_hod", "sin_doy", "cos_doy"],
    "holidays": ["hol_christmas", "hol_new_year", "hol_new_year_eve", "hol_easter", "hol_midsummer",
                 "hol_epiphany", "hol_may_day", "hol_ascension", "hol_whitsun", "hol_all_saints",
                 "hol_independence", "hol_any", "bridge_day", "xmas_period"],
    "special_periods": ["summer_shutdown", "winter_break"],
    "neighbour_holidays": ["se_holiday", "no_holiday"],
    "temperature": ["temp_w", "hdd"],
    "single_point_weather": ["temp_vaasa", "wind10_vaasa"],
    "wind": ["wind100_w", "wind_cap"],
    "wind_official": ["wind_fc"],
    "demand_official": ["cons_fc"],
    "solar": ["rad_w", "solar_cap"],
    "solar_official": ["solar_fc"],
    "nuclear": ["nuc_unavail"],
    "transmission": ["imp_cap", "exp_cap", "imp_reduction"],
    "price_lags": ["lag_d0", "lag_w", "mean_d0", "mean_7", "std_7", "max_d0", "min_d0", "seas_avg_28"],
    "neighbours": ["se1_mean_d0", "se3_mean_d0", "ee_mean_d0", "ee_lag", "spread_se1_7"],
    "hydro": ["hydro_anom"],
    "fuels": ["gas"],
}
# Derived physical features are recomputed inside the model pipeline (models.FeaturePrep) from
# whichever base groups are present, so ablating e.g. "nuclear" also removes its contribution
# to residual load.
DERIVED = ["wind_mw_wx", "demand_proxy", "res_load", "tightness", "export_pressure"]
AUX = ["aux_wind_cf", "aux_cons", "aux_solar_mw"]   # training-only targets for physical sub-models


def _daily_profiles(s: pd.Series) -> pd.DataFrame:
    """Local-date × local-hour table (DST: 25-h day averaged, 23-h day gap forward-filled)."""
    loc = s.index.tz_convert(HEL)
    df = pd.DataFrame({"d": loc.date, "h": loc.hour, "v": s.to_numpy()})
    t = df.pivot_table(index="d", columns="h", values="v", aggfunc="mean")
    t = t.reindex(columns=range(24))
    return t.ffill(axis=1).bfill(axis=1)


def _issue_times(dates: np.ndarray, cfg: IssueConfig) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([pd.Timestamp(dt.datetime.combine(d, dt.time(cfg.issue_hour, cfg.issue_minute)),
                                          tz=HEL) for d in dates]).tz_convert("UTC")


def build_features(world: World, cfg: IssueConfig, lead: int) -> pd.DataFrame:
    h = world.hourly
    idx = h.index
    loc = idx.tz_convert(HEL)
    deliv = np.asarray(loc.date)
    off = cfg.pub_offset + lead
    issue_day = np.array([d - dt.timedelta(days=off) for d in deliv])
    pub_day = np.array([d - dt.timedelta(days=lead) for d in deliv])
    uniq = np.unique(issue_day)
    it_map = dict(zip(uniq, _issue_times(uniq, cfg)))
    issue_t = pd.DatetimeIndex([it_map[d] for d in issue_day])

    X = time_features(idx)
    X["hdd"] = np.nan  # placeholder, filled below
    X["issue_time"] = issue_t
    X["delivery_date"] = deliv
    X["lead"] = lead
    hours_ahead = (idx - issue_t).total_seconds().to_numpy() / 3600.0
    X["hours_ahead"] = hours_ahead
    N = np.ceil(hours_ahead / 24.0).astype(int)
    ok = (N >= 1) & (N <= MAX_VINTAGE)
    Nc = np.clip(N, 1, MAX_VINTAGE) - 1
    rows = np.arange(len(idx))
    for k, arr in world.wx_fc.items():
        v = arr[rows, Nc].astype(float)
        v[~ok] = np.nan
        X[k] = v
    X["hdd"] = np.clip(16.0 - X["temp_w"], 0, None) if "temp_w" in X else np.nan

    # official D-1 forecasts – only when published before issue
    pub_hour = world.meta.get("official_pub_hour_local", 12)
    pub_t = _issue_times(np.array([d - dt.timedelta(days=1) for d in np.unique(deliv)]),
                         IssueConfig("x", pub_hour, 0, 0, (1,)))
    pub_map = dict(zip(np.unique(deliv), pub_t))
    avail = np.array([pub_map[d] for d in deliv]) <= issue_t.to_numpy()
    for c in ("cons_fc", "wind_fc", "solar_fc"):
        if world.official is not None and c in world.official:
            v = world.official[c].reindex(idx).to_numpy(dtype=float)
            X[c] = np.where(avail, v, np.nan)
        else:
            X[c] = np.nan

    # capacities known in advance (installed wind/solar capacity is slowly varying & public)
    for c in ("wind_cap", "solar_cap"):
        X[c] = h[c].to_numpy() if c in h else np.nan

    # outages known at issue time
    ev = world.events
    nuc = np.zeros(len(idx))
    imp_red = np.zeros(len(idx))
    if ev is not None and len(ev):
        for e in ev.itertuples():
            known = np.asarray(e.published <= issue_t)
            if not e.planned:
                known &= ~(np.asarray(e.end <= issue_t))       # already restored before issue
            in_win = (idx >= e.start) & (idx < e.announced_end)
            m = known & np.asarray(in_win)
            if e.kind == "nuclear":
                nuc[m] += e.mw
            elif str(e.kind).startswith("imp_"):
                imp_red[m] += e.mw
    X["nuc_unavail"] = nuc
    nom = world.nominal.get("imp_cap")
    nom_v = nom.reindex(idx).to_numpy() if isinstance(nom, pd.Series) else np.full(len(idx), np.nan)
    X["imp_cap"] = np.clip(nom_v - imp_red, 300, None)
    X["exp_cap"] = X["imp_cap"] * 0.95
    X["imp_reduction"] = imp_red

    # price & neighbour lags (days ≤ last published day)
    P = _daily_profiles(h["price"])
    hrs = loc.hour.to_numpy()

    def lookup(tab, days, hours):
        tab_i = tab.reindex(pd.Index(days))
        a = tab_i.to_numpy()
        out = np.full(len(days), np.nan)
        good = ~np.isnan(a).all(axis=1) if a.size else np.zeros(len(days), bool)
        out[good] = a[np.where(good)[0], hours[good]]
        return out

    X["lag_d0"] = lookup(P, pub_day, hrs)
    wk = np.array([d - dt.timedelta(days=7) for d in deliv])
    X["lag_w"] = np.where(np.array([w <= p for w, p in zip(wk, pub_day)]), lookup(P, wk, hrs), np.nan)
    dm = P.mean(axis=1)
    # seasonal-average baseline: same hour, same day type (weekday/weekend), last 28 published days
    wkend = pd.Series([d.weekday() >= 5 for d in P.index], index=P.index)
    seas = {}
    for flag in (False, True):
        sub = P[wkend == flag].rolling(window=8 if flag else 20, min_periods=3).mean()
        seas[flag] = sub.reindex(P.index).ffill()
    is_we = np.array([d.weekday() >= 5 for d in deliv])
    X["seas_avg_28"] = np.where(is_we, lookup(seas[True], pub_day, hrs), lookup(seas[False], pub_day, hrs))
    X["mean_d0"] = dm.reindex(pub_day).to_numpy()
    X["max_d0"] = P.max(axis=1).reindex(pub_day).to_numpy()
    X["min_d0"] = P.min(axis=1).reindex(pub_day).to_numpy()
    X["mean_7"] = dm.rolling(7, min_periods=5).mean().reindex(pub_day).to_numpy()
    X["std_7"] = P.stack().groupby(level=0).std().rolling(7, min_periods=5).mean().reindex(pub_day).to_numpy()
    for col, name in (("price_se1", "se1"), ("price_se3", "se3"), ("price_ee", "ee")):
        if col in h:
            T = _daily_profiles(h[col])
            X[f"{name}_mean_d0"] = T.mean(axis=1).reindex(pub_day).to_numpy()
            if name == "ee":
                X["ee_lag"] = lookup(T, pub_day, hrs)
        else:
            X[f"{name}_mean_d0"] = np.nan
            if name == "ee":
                X["ee_lag"] = np.nan
    if "price_se1" in h:
        sp = (dm - _daily_profiles(h["price_se1"]).mean(axis=1)).rolling(7, min_periods=5).mean()
        X["spread_se1_7"] = sp.reindex(pub_day).to_numpy()
    else:
        X["spread_se1_7"] = np.nan

    # slow series as-of issue time
    if world.slow is not None and len(world.slow):
        s = world.slow.sort_index()
        pos = s.index.searchsorted(issue_t, side="right") - 1
        for c in s.columns:
            v = np.where(pos >= 0, s[c].to_numpy()[np.clip(pos, 0, None)], np.nan)
            X["hydro_anom" if c == "hydro_anom" else c] = v
    for c in ("hydro_anom", "gas"):
        if c not in X:
            X[c] = np.nan

    # auxiliary targets (training only; never passed to estimators)
    X["aux_wind_cf"] = (h["wind_mw"] / h["wind_cap"]).to_numpy() if "wind_mw" in h else np.nan
    X["aux_cons"] = h["cons"].to_numpy() if "cons" in h else np.nan
    X["aux_solar_mw"] = h["solar_mw"].to_numpy() if "solar_mw" in h else np.nan
    X["y"] = h["price"].to_numpy()
    return X


def available_groups(X: pd.DataFrame, min_coverage: float = 0.8) -> list[str]:
    """Groups whose columns are present with ≥ min_coverage non-missing values."""
    out = []
    for g, cols in FEATURE_GROUPS.items():
        cols = [c for c in cols if c in X]
        if cols and any(X[c].notna().mean() >= min_coverage for c in cols):
            out.append(g)
    return out
