"""Operational forecast: train on all information up to now, forecast unpublished delivery days,
calibrate intervals from recent out-of-sample errors, and publish forecast.json for the app."""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from . import MODEL_VERSION
from .backtest import walk_forward
from .explain import explain, remove_unstable_nuclear
from .features import IssueConfig, available_groups, build_features
from .models import make_model
from .quarter import expand, learn_shape
from .regimes import classify, fit_thresholds
from .timeutils import HEL

log = logging.getLogger(__name__)
SCHEMA_VERSION = 1


def last_published_day(price15: pd.Series) -> dt.date:
    s = price15.dropna()
    loc = s.index.tz_convert(HEL)
    cnt = s.groupby(np.asarray(loc.date)).count()
    full = cnt[cnt >= 23 * 4 - 1]   # 92 quarters on 23-h day … 100 on 25-h day (hourly data expanded)
    return max(full.index)


def _validated_groups(results_dir: Path | None, lead: int) -> list[str] | None:
    if results_dir is None or not (results_dir / "ablation.csv").exists():
        return None
    ab = pd.read_csv(results_dir / "ablation.csv")
    ab = ab[(ab["lead"] == lead) & (ab["ci_lo"] > 0)]
    return [g for g in ab["group"] if not g.endswith("_added")]


def make_forecast(world, now: pd.Timestamp, status: list[dict], model_name: str = "hgb", hp: dict | None = None,
                  max_lead: int = 3, alpha: float = 0.10, results_dir: Path | None = None,
                  calib_days: int = 120, use_shape: bool = True) -> dict:
    hp = hp or {}
    now_loc = now.tz_convert(HEL)
    today = now_loc.date()
    P = last_published_day(world.price15)
    pub_offset = (P - today).days
    cfg = IssueConfig("live", now_loc.hour, now_loc.minute, pub_offset, tuple(range(1, max_lead + 1)))
    reliability_notes = [f"{d['source']}: {d.get('error', '')}" for d in status if not d.get("ok", True)]
    critical = any(d.get("critical") for d in status if not d.get("ok", True))
    if pub_offset < 0:
        reliability_notes.append(f"Latest complete published price day is {P}; today's prices missing")
    summary = {}
    if results_dir is not None and (results_dir / "summary.json").exists():
        summary = json.loads((results_dir / "summary.json").read_text())

    points, expl, groups_used = [], [], {}
    shape = learn_shape(world.price15, P) if use_shape else None
    for L in cfg.leads:
        X = build_features(world, cfg, L)
        deliv = np.asarray(X["delivery_date"])
        groups = available_groups(X[deliv <= P])
        groups_used[L] = groups
        y = X["y"].to_numpy()
        tr = (deliv <= P) & (deliv > P - dt.timedelta(days=365)) & ~np.isnan(y)
        te = deliv == P + dt.timedelta(days=L)
        if tr.sum() < 24 * 60:
            raise RuntimeError(f"Not enough training data for lead {L}: {tr.sum()} hours")
        model = make_model(model_name, groups, **hp).fit(X[tr], y[tr])
        Xte = X[te]
        pred = model.predict(Xte)
        # regime
        th = fit_thresholds(model.prep.transform(X[tr]))
        regime = classify(model.prep.transform(Xte), Xte, th)
        # recent out-of-sample residuals for conformal calibration (no look-ahead: all ≤ P)
        cal = walk_forward(X, cfg, L, lambda: make_model(model_name, groups, **hp),
                           P - dt.timedelta(days=calib_days + cfg.pub_offset + L), P - dt.timedelta(days=cfg.pub_offset + L - 1),
                           retrain_every=30)
        cal = cal[np.array([d <= P for d in cal["delivery_date"]])]
        Xc = X.loc[cal.index]
        scale_c = (Xc["std_7"].fillna(Xc["std_7"].median()) + 5).to_numpy()
        r = (cal["y"].to_numpy() - cal["pred"].to_numpy()) / scale_c
        cal_reg = classify(model.prep.transform(Xc), Xc, th)
        scale = (Xte["std_7"].fillna(X["std_7"].median()) + 5).to_numpy()
        lo = np.empty(len(pred))
        hi = np.empty(len(pred))
        for rg in np.unique(regime):
            m = regime == rg
            by_regime = summary.get("interval_method", "global_normalised") == "regime_normalised"
            rr = r[cal_reg == rg] if (by_regime and (cal_reg == rg).sum() >= 100) else r
            ql, qh = np.quantile(rr, [alpha / 2, 1 - alpha / 2])
            correction = float(summary.get("interval_corrections", {}).get(str(L), 0.0))
            lo[m] = np.minimum(pred[m] + ql * scale[m] - correction, pred[m])
            hi[m] = np.maximum(pred[m] + qh * scale[m] + correction, pred[m])
        width = hi - lo
        thr = summary.get("confidence_thresholds", {}).get(str(L))
        if thr is None:
            thr = [float(np.quantile(width, 1 / 3)), float(np.quantile(width, 2 / 3))]
        conf = np.where(width <= thr[0], "high", np.where(width <= thr[1], "medium", "low"))
        conf = np.where(regime == "exceptional", "low", conf)
        if critical:
            conf = np.full(len(conf), "low")
        hp_s = pd.Series(pred, index=Xte.index)
        p15 = expand(hp_s, shape)
        lo15 = pd.Series(lo, index=Xte.index).reindex(p15.index, method="ffill")
        hi15 = pd.Series(hi, index=Xte.index).reindex(p15.index, method="ffill")
        idxmap = pd.Series(np.arange(len(Xte)), index=Xte.index).reindex(p15.index, method="ffill").to_numpy()
        for t, v, l_, h_, k in zip(p15.index, p15.to_numpy(), lo15.to_numpy(), hi15.to_numpy(), idxmap):
            points.append({"start": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "end": (t + pd.Timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "p50": round(float(v), 2), "lo": round(float(min(l_, v)), 2), "hi": round(float(max(h_, v)), 2),
                           "lead_day": int(L), "regime": str(regime[int(k)]), "confidence": str(conf[int(k)])})
        vgroups = _validated_groups(results_dir, L)
        if vgroups:
            factors = explain(model, X[tr], Xte, [g for g in vgroups if g in groups])
            expl.append({"lead_day": int(L), "date": str(P + dt.timedelta(days=L)), "validated": True, "factors": factors})
        else:
            expl.append({"lead_day": int(L), "date": str(P + dt.timedelta(days=L)), "validated": False, "factors": []})

    # published prices (actuals) – last 7 days + all published future periods
    a = world.price15.dropna()
    a = a[a.index >= (now - pd.Timedelta(days=7)).floor("D")]
    actuals = [{"start": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": (t + pd.Timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "price": round(float(v), 2)} for t, v in a.items()]
    validation = {
        "performance": summary.get("performance"),
        "interval_method": summary.get("interval_method", "global_normalised"),
        "final_model": summary.get("final_model", model_name),
        "synthetic": summary.get("synthetic", bool(world.meta.get("synthetic", False))),
    }
    if "interval_calibration" in summary:
        validation["interval_calibration"] = summary["interval_calibration"]
    expl = remove_unstable_nuclear(expl)
    return {
        "schema_version": SCHEMA_VERSION,
        "model_version": MODEL_VERSION,
        "model": model_name,
        "issued_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "last_published_day": str(P),
        "unit": "EUR/MWh, VAT 0 %, day-ahead spot FI",
        "interval_level": 1 - alpha,
        "synthetic": bool(world.meta.get("synthetic", False)),
        "reliability": "reduced" if (critical or reliability_notes) else "normal",
        "reliability_notes": reliability_notes,
        "data_status": status,
        "feature_groups": {str(k): v for k, v in groups_used.items()},
        "actuals": actuals,
        "points": points,
        "explanations": expl,
        "validation": validation,
    }


def recent_performance(archive_dir: Path, price15: pd.Series, days: int = 30) -> dict:
    """Compare archived forecasts with prices published afterwards (true out-of-sample record)."""
    rows = []
    for f in sorted(archive_dir.glob("forecast_*.json"))[-days * 8:]:
        js = json.loads(f.read_text())
        for p in js.get("points", []):
            t = pd.Timestamp(p["start"])
            if t in price15.index and not np.isnan(price15[t]):
                rows.append({"issued": js["issued_at_utc"], "lead": p["lead_day"], "t": t, "p50": p["p50"],
                             "lo": p["lo"], "hi": p["hi"], "y": float(price15[t])})
    if not rows:
        return {"n": 0, "by_lead": [], "history": []}
    df = pd.DataFrame(rows).sort_values("issued").drop_duplicates(["lead", "t"], keep="last")
    df["date"] = [t.tz_convert(HEL).date() for t in df.t]
    df = df[df.groupby(["lead", "date"])["y"].transform("count") >= 92]
    by, recent = [], []
    for L, g in df.groupby("lead"):
        recent_dates = sorted(g["date"].unique())[-days:]
        g = g[g["date"].isin(recent_dates)]
        recent.append(g)
        e = g.p50 - g.y
        by.append({"lead_day": int(L), "n": int(len(g)), "mae": float(e.abs().mean()), "rmse": float(np.sqrt((e ** 2).mean())),
                   "bias": float(e.mean()), "coverage": float(((g.y >= g.lo) & (g.y <= g.hi)).mean()),
                   "full_days": int(g["date"].nunique())})
    df = pd.concat(recent, ignore_index=False) if recent else df.iloc[:0]
    df["date"] = df["date"].astype(str)
    hist = df[df.lead == df.lead.min()].groupby("date").agg(forecast_mean=("p50", "mean"), actual_mean=("y", "mean")).reset_index()
    return {"n": int(len(df)), "by_lead": by, "history": hist.round(2).to_dict("records")}


def reliability_status(coverage: float | None, level: float, full_days: int, holiday: bool) -> str:
    if coverage is None or full_days < 14:
        return "ei vielä arvioitavissa"
    if coverage < level - 0.15:
        return "heikko"
    if holiday or coverage < level - 0.05:
        return "alentunut"
    return "normaali"


def load_validation_results(results_dir: Path | None) -> dict | None:
    if results_dir is None:
        return None
    validation_path = results_dir / "validation.json"
    if not validation_path.is_file() or validation_path.stat().st_size == 0:
        log.warning("Validation results missing at %s; forecasting without validation or interval corrections",
                    validation_path)
        return None

    validation = json.loads(validation_path.read_text())
    if (not isinstance(validation, dict) or not isinstance(validation.get("forecasts"), list)
            or not validation["forecasts"] or not isinstance(validation.get("interval_corrections"), dict)):
        raise ValueError(f"Invalid validation results structure in {validation_path}")
    summary_path = results_dir / "summary.json"
    summary = json.loads(summary_path.read_text())
    if not isinstance(summary, dict) or summary.get("interval_corrections") != validation["interval_corrections"]:
        raise ValueError(f"Validation summary does not match {validation_path}")
    return summary


def write_json(obj: dict, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str))
    tmp.replace(path)


def to_csv(fc: dict, path: Path, append: bool = True):
    """CSV export (preserves the original app's 'Tallenna ennuste CSV' function, now per 15 min)."""
    df = pd.DataFrame(fc["points"])
    df.insert(0, "build_timestamp", fc["issued_at_utc"])
    t = pd.to_datetime(df["start"], utc=True).dt.tz_convert(HEL)
    df.insert(1, "local_start", t.dt.strftime("%Y-%m-%d %H:%M"))
    for c in ("p50", "lo", "hi"):
        df[f"{c}_c_per_kwh_vat0"] = df[c] / 10.0
    df["model_version"] = fc["model_version"]
    header = not (append and path.exists())
    df.to_csv(path, mode="a" if append else "w", header=header, index=False)
