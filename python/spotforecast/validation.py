"""Full validation protocol (model selection → untouched final test → importance analyses).

Protocol
--------
1. SELECTION period: hyper-parameters, target transform and ensemble membership are chosen by
   walk-forward MAE on this period only.
2. FINAL TEST period: chosen configurations are run once; results reported per lead, season and
   regime.  Nothing is tuned on it.
3. Interval calibration uses rolling out-of-sample residuals (warm-up starts before the test).
4. Importance: group ablation (re-training without the group) + group permutation of the fitted
   final model, with day-block bootstrap CIs; seasonal and lead breakdowns; interaction tests.

Run:  python -m spotforecast validate --data synthetic --out results/
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .backtest import walk_forward
from .calendar_fi import finnish_holidays
from .features import FEATURE_GROUPS, POST_PUBLICATION, PRE_AUCTION, EXTENDED, IssueConfig, build_features
from .intervals import conformal
from .metrics import (cheapest_hours_overlap, daily_block_bootstrap_diff, interval_metrics, point_metrics,
                      season_of)
from .models import ALL_GROUPS, make_model
from .quarter import expand, learn_shape
from .regimes import classify, fit_thresholds

log = logging.getLogger(__name__)
D = dt.date


class Periods:
    def __init__(self, sel_start, sel_end, warm_start, test_start, test_end):
        self.sel_start, self.sel_end = sel_start, sel_end
        self.warm_start, self.test_start, self.test_end = warm_start, test_start, test_end


SYNTH_PERIODS = Periods(D(2024, 1, 1), D(2025, 1, 1), D(2024, 7, 1), D(2025, 1, 1), D(2026, 12, 17))

SELECTION_GRID = {
    "hgb": [dict(), dict(transform="none"), dict(max_leaf_nodes=63, min_samples_leaf=20)],
    "ridge": [dict(alpha=1.0), dict(alpha=10.0), dict(alpha=3.0, transform="none")],
    "rf": [dict()],
}
ABL_RETRAIN = 56
BASELINES = ["naive_prev_day", "naive_prev_week", "seasonal_avg", "weather_simple", "legacy_rlm"]


def _hp_key(hp):
    return json.dumps(hp, sort_keys=True)


def _scale(X):
    return (X["std_7"].fillna(X["std_7"].median()) + 5.0).to_numpy()


def live_periods(world, today: D) -> Periods:
    """Reserve warm-up and selection windows, then keep at least 60 live test days."""
    prices = world.hourly["price"].dropna()
    if prices.empty:
        raise RuntimeError("Live validation needs historical price data; none is available.")
    local_dates = prices.index.tz_convert("Europe/Helsinki").date
    counts = pd.Series(1, index=local_dates).groupby(level=0).sum()
    complete_dates = counts[counts >= 23].index
    if len(complete_dates) == 0:
        raise RuntimeError("Live validation needs at least one complete historical price day.")
    selection_start = min(complete_dates) + dt.timedelta(days=180)
    selection_end = selection_start + dt.timedelta(days=90)
    test_end = today - dt.timedelta(days=2)
    if (test_end - selection_end).days < 60:
        raise RuntimeError(
            f"Live price history supports only {(test_end - selection_end).days} validation days; "
            "at least 60 are required after the warm-up and selection windows."
        )
    return Periods(selection_start, selection_end, selection_end - dt.timedelta(days=90),
                   selection_end, test_end)


def _interval_correction(g: pd.DataFrame, level: float) -> float:
    if g.empty:
        return 0.0
    excess = np.maximum(0.0, np.maximum(g["lo"].to_numpy() - g["y"].to_numpy(),
                                        g["y"].to_numpy() - g["hi"].to_numpy()))
    rank = min(1.0, np.ceil((len(excess) + 1) * level) / len(excess))
    return max(0.0, float(np.quantile(excess, rank, method="higher")))


def eur_mwh_to_ct_kwh(value: float) -> float:
    return float(value) / 10.0


def corrected_interval_coverage(df: pd.DataFrame, correction: float) -> float:
    lo = np.minimum(df["lo"].to_numpy() - correction, df["pred"].to_numpy())
    hi = np.maximum(df["hi"].to_numpy() + correction, df["pred"].to_numpy())
    y = df["y"].to_numpy()
    return float(((y >= lo) & (y <= hi)).mean())


def _complete_delivery_days(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return df[df.groupby(["lead", "delivery_date"])["y"].transform("count") >= 23]


def run(world, out: Path, periods: Periods = SYNTH_PERIODS, cfg: IssueConfig = POST_PUBLICATION,
        quick: bool = False, alpha: float = 0.10) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    feats = {L: build_features(world, cfg, L) for L in cfg.leads}
    summary: dict = {"issue_config": cfg.describe(), "periods": {k: str(v) for k, v in vars(periods).items()},
                     "synthetic": bool(world.meta.get("synthetic")), "alpha": alpha}

    # ---------------- 1. selection ------------------------------------------------------
    sel_rows, sel_preds = [], {}
    for name, grid in SELECTION_GRID.items():
        for hp in grid:
            for L in cfg.leads:
                r = walk_forward(feats[L], cfg, L, lambda: make_model(name, ALL_GROUPS, **hp),
                                 periods.sel_start, periods.sel_end, retrain_every=28)
                if r.empty or not {"y", "pred"}.issubset(r.columns):
                    raise RuntimeError(
                        f"No walk-forward selection predictions for {name} lead {L}; "
                        f"check historical price coverage from {periods.sel_start} to {periods.sel_end}."
                    )
                sel_preds[(name, _hp_key(hp), L)] = r
                m = point_metrics(r.y, r.pred)
                sel_rows.append({"model": name, "hp": _hp_key(hp), "lead": L, **m})
    sel = pd.DataFrame(sel_rows)
    best_hp = {}
    for name in SELECTION_GRID:
        g = sel[sel.model == name].groupby("hp")["mae"].mean()
        best_hp[name] = json.loads(g.idxmin())
    # ensemble membership chosen on selection period
    combos = [("hgb", "ridge"), ("hgb", "rf"), ("hgb", "ridge", "rf")]
    ens_rows = []
    for c in combos:
        maes = []
        for L in cfg.leads:
            ps = [sel_preds[(n, _hp_key(best_hp[n]), L)] for n in c]
            idx = ps[0].index
            avg = np.mean([p.loc[idx, "pred"].to_numpy() for p in ps], axis=0)
            maes.append(point_metrics(ps[0].y, avg)["mae"])
            ens_rows.append({"model": "ens:" + "+".join(c), "hp": "", "lead": L, "mae": maes[-1]})
    sel = pd.concat([sel, pd.DataFrame(ens_rows)], ignore_index=True)
    ens_choice = min(combos, key=lambda c: np.mean([r["mae"] for r in ens_rows if r["model"] == "ens:" + "+".join(c)]))
    cand = {n: sel[(sel.model == n) & (sel.hp == _hp_key(best_hp[n]))]["mae"].mean() for n in SELECTION_GRID}
    cand["ens:" + "+".join(ens_choice)] = np.mean([r["mae"] for r in ens_rows if r["model"] == "ens:" + "+".join(ens_choice)])
    selected = min(cand, key=cand.get)
    sel.to_csv(out / "selection.csv", index=False)
    summary.update(best_hp=best_hp, ensemble_members=list(ens_choice), selected_model=selected,
                   selection_mae=cand)
    log.info("selection done: %s (%.0fs)", selected, time.time() - t_all)

    # ---------------- 2. final test --------------------------------------------------------
    preds = {}
    group_cols = {g: [c for c in cols] for g, cols in FEATURE_GROUPS.items()}

    def hgb_block(model, Xtr, Xte, df):
        der_tr = model.prep.transform(Xtr)
        der_te = model.prep.transform(Xte)
        th = fit_thresholds(der_tr)
        extra = pd.DataFrame(index=Xte.index)
        extra["regime"] = classify(der_te, Xte, th)
        extra["tightness"] = der_te["tightness"].to_numpy()
        extra["demand_proxy"] = der_te["demand_proxy"].to_numpy()
        extra["export_pressure"] = der_te["export_pressure"].to_numpy()
        extra["scale"] = _scale(Xte)
        if not quick:
            rng = np.random.default_rng(int(df["issue_day"].iloc[0].toordinal()))
            perm = rng.permutation(len(Xte))
            for g, cols in group_cols.items():
                cols = [c for c in cols if c in Xte]
                if not cols:
                    continue
                Xp = Xte.copy()
                Xp[cols] = Xte[cols].to_numpy()[perm]
                extra[f"perm_{g}"] = model.predict(Xp)
        return extra

    for L in cfg.leads:
        for name in BASELINES:
            preds[(name, L)] = walk_forward(feats[L], cfg, L, lambda: make_model(name, ALL_GROUPS),
                                            periods.warm_start, periods.test_end, retrain_every=14)
        for name in ("ridge", "rf", "hgb"):
            hp = best_hp[name]
            preds[(name, L)] = walk_forward(feats[L], cfg, L, lambda: make_model(name, ALL_GROUPS, **hp),
                                            periods.warm_start, periods.test_end, retrain_every=14,
                                            on_block=hgb_block if name == "hgb" else None)
        base = preds[("hgb", L)]
        ens = np.mean([preds[(n, L)].reindex(base.index)["pred"].to_numpy() for n in ens_choice], axis=0)
        preds[("ensemble", L)] = base[["y", "issue_day", "delivery_date", "lead", "hour"]].assign(pred=ens)
    log.info("final test fitted (%.0fs)", time.time() - t_all)

    final_name = "ensemble" if selected.startswith("ens:") else selected
    summary["final_model"] = final_name
    def in_test(df):
        test = df[np.array([d >= periods.test_start for d in df["delivery_date"]])]
        return _complete_delivery_days(test)
    rows = []
    for (name, L), r in preds.items():
        t = in_test(r)
        m = point_metrics(t.y, t.pred)
        m["cheapest3_overlap"] = cheapest_hours_overlap(t)
        rows.append({"model": name, "lead": L, **m})
    test = pd.DataFrame(rows)
    test.to_csv(out / "test_metrics.csv", index=False)

    # significance of improvement (final model vs each benchmark, per lead)
    imp = []
    for L in cfg.leads:
        f = in_test(preds[(final_name, L)])
        for b in BASELINES + [n for n in ("ridge", "rf", "hgb", "ensemble") if n != final_name]:
            bb = in_test(preds[(b, L)]).reindex(f.index)
            dfc = pd.DataFrame({"y": f.y, "a": f.pred, "b": bb.pred, "delivery_date": f.delivery_date}).dropna()
            res = daily_block_bootstrap_diff(dfc, "a", "b")
            mae_b = float(np.mean(np.abs(dfc.b - dfc.y)))
            imp.append({"lead": L, "vs": b, **res, "rel_improvement": -res["diff"] / mae_b})
    pd.DataFrame(imp).to_csv(out / "improvement_ci.csv", index=False)

    # season & regime breakdown for final model and legacy
    br = []
    for L in cfg.leads:
        h = preds[("hgb", L)]
        for name in (final_name, "legacy_rlm", "naive_prev_day"):
            t = in_test(preds[(name, L)]).drop(columns=["regime"], errors="ignore").join(h[["regime"]], how="left")
            t["season"] = season_of(t.delivery_date)
            for col in ("season", "regime"):
                for k, g in t.groupby(col):
                    br.append({"model": name, "lead": L, "by": col, "level": k, **point_metrics(g.y, g.pred)})
    pd.DataFrame(br).to_csv(out / "breakdown.csv", index=False)

    # ---------------- 3. intervals -------------------------------------------------------------
    allp = []
    for L in cfg.leads:
        f = preds[(final_name, L)].drop(columns=["regime", "scale"], errors="ignore").join(preds[("hgb", L)][["regime", "scale"]], how="left")
        allp.append(f)
    allp = pd.concat(allp)
    iv_rows = []
    variants = {"global_plain": dict(by=("lead",), normalise=False),
                "global_normalised": dict(by=("lead",), normalise=True),
                "regime_normalised": dict(by=("lead", "regime"), normalise=True, min_n=100)}
    iv_res = {}
    for vname, kw in variants.items():
        c = conformal(allp, alpha, pub_offset=cfg.pub_offset, **kw)
        iv_res[vname] = c
        t = in_test(c)
        for L in cfg.leads:
            g = t[t.lead == L]
            iv_rows.append({"method": vname, "lead": L, "group": "all", **interval_metrics(g.y, g.lo, g.hi, alpha)})
            for rg, gg in g.groupby("regime"):
                iv_rows.append({"method": vname, "lead": L, "group": rg, **interval_metrics(gg.y, gg.lo, gg.hi, alpha)})
    if not quick:  # quantile gradient boosting comparison (lead 1)
        L = cfg.leads[0]
        q = {}
        for qq in (alpha / 2, 1 - alpha / 2):
            q[qq] = walk_forward(feats[L], cfg, L, lambda: make_model("hgb_q", ALL_GROUPS, quantile=qq),
                                 periods.test_start, periods.test_end, retrain_every=28)
        lo, hi = q[alpha / 2], q[1 - alpha / 2].reindex(q[alpha / 2].index)
        iv_rows.append({"method": "quantile_hgb", "lead": L, "group": "all",
                        **interval_metrics(lo.y, np.minimum(lo.pred, hi.pred), np.maximum(lo.pred, hi.pred), alpha)})
    ivdf = pd.DataFrame(iv_rows)
    ivdf.to_csv(out / "intervals.csv", index=False)
    holdout_start = max(periods.test_start, periods.test_end - dt.timedelta(days=30))
    calibration_rows = []
    for vname, c in iv_res.items():
        old = c[(np.asarray(c["delivery_date"]) < holdout_start) &
                c[["y", "lo", "hi"]].notna().all(axis=1)]
        old = _complete_delivery_days(old)
        for L in cfg.leads:
            g = old[old.lead == L]
            calibration_rows.append({"method": vname, "lead": L,
                                     **interval_metrics(g.y, g.lo, g.hi, alpha)})
    cand_iv = pd.DataFrame(calibration_rows).groupby("method")
    # Choose the interval method on the older validation window, keeping the latest 30 days untouched.
    stat = cand_iv.agg(cov=("coverage", "mean"), score=("interval_score", "mean"))
    ok = stat[(stat["cov"] - (1 - alpha)).abs() <= 0.03]
    chosen_iv = (ok if len(ok) else stat)["score"].idxmin()
    summary["interval_method"] = chosen_iv
    civ = in_test(iv_res[chosen_iv])
    corrections = {}
    calibration_eval = []
    full_days_by_horizon = []
    mae_by_day_type = {}
    records = []
    for L in cfg.leads:
        lead_rows = civ[(civ.lead == L) & civ[["y", "pred", "lo", "hi"]].notna().all(axis=1)]
        older = lead_rows[np.asarray(lead_rows["delivery_date"]) < holdout_start]
        holdout = lead_rows[np.asarray(lead_rows["delivery_date"]) >= holdout_start]
        calibration_dates = sorted(set(older["delivery_date"]))
        test_dates = sorted(set(holdout["delivery_date"]))
        all_dates = sorted(set(calibration_dates) | set(test_dates))
        if len(all_dates) < 60:
            raise RuntimeError(
                f"Validation has only {len(all_dates)} complete delivery days for horizon {L}; "
                "at least 60 are required."
            )
        if set(calibration_dates) & set(test_dates):
            raise RuntimeError(f"Calibration and test delivery days overlap for horizon {L}.")
        full_days_by_horizon.append({
            "horizon": int(L),
            "start_date": str(all_dates[0]),
            "end_date": str(all_dates[-1]),
            "full_days": len(all_dates),
            "calibration_start": str(calibration_dates[0]) if calibration_dates else None,
            "calibration_end": str(calibration_dates[-1]) if calibration_dates else None,
            "calibration_days": len(calibration_dates),
            "test_start": str(test_dates[0]) if test_dates else None,
            "test_end": str(test_dates[-1]) if test_dates else None,
            "test_days": len(test_dates),
        })
        correction = _interval_correction(older, 1 - alpha)
        corrections[str(L)] = correction
        if not holdout.empty:
            calibration_eval.append({
                "lead_day": int(L),
                "correction": correction,
                "n": int(len(holdout)),
                "full_days": len(test_dates),
                "start_date": str(test_dates[0]),
                "end_date": str(test_dates[-1]),
                "coverage": corrected_interval_coverage(holdout, correction),
            })
        naive = preds[("naive_prev_week", L)]["pred"].rename("naive")
        lead_rows = lead_rows.join(naive, how="left")
        for ts, row in lead_rows.iterrows():
            issue_day = row["issue_day"]
            issued = pd.Timestamp(dt.datetime.combine(
                issue_day, dt.time(cfg.issue_hour, cfg.issue_minute)), tz="Europe/Helsinki").tz_convert("UTC")
            delivery_day = row["delivery_date"]
            holidays = finnish_holidays(delivery_day.year)
            day_type = "holiday" if delivery_day in holidays else (
                "weekday" if delivery_day.weekday() < 5 else "weekend")
            key = (int(L), day_type)
            metrics = mae_by_day_type.setdefault(key, {"model": [], "naive": [], "dates": set()})
            metrics["model"].append(abs(float(row["pred"]) - float(row["y"])))
            metrics["dates"].add(delivery_day)
            if not pd.isna(row["naive"]):
                metrics["naive"].append(abs(float(row["naive"]) - float(row["y"])))
            lo, hi = float(row["lo"]), float(row["hi"])
            if row["delivery_date"] >= holdout_start:
                lo = min(lo - correction, float(row["pred"]))
                hi = max(hi + correction, float(row["pred"]))
            records.append({
                "issued_at": issued.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "ts_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "horizon": int(L),
                "y": float(row["y"]),
                "pred": float(row["pred"]),
                "lo": lo,
                "hi": hi,
                "naive": None if pd.isna(row["naive"]) else float(row["naive"]),
                "day_type": day_type,
            })
    mae_rows = [{
        "horizon": lead,
        "day_type": day_type,
        "full_days": len(metrics["dates"]),
        "n": len(metrics["model"]),
        "model_mae": float(np.mean(metrics["model"])),
        "naive_n": len(metrics["naive"]),
        "naive_mae": float(np.mean(metrics["naive"])) if metrics["naive"] else None,
    } for (lead, day_type), metrics in sorted(mae_by_day_type.items())]
    summary["interval_corrections"] = corrections
    summary["interval_calibration"] = {
        "level": 1 - alpha,
        "holdout_start": str(holdout_start),
        "holdout": calibration_eval,
    }
    (out / "validation.json").write_text(json.dumps({
        "level": 1 - alpha,
        "period_start": str(periods.test_start),
        "period_end": str(periods.test_end),
        "full_days_by_horizon": full_days_by_horizon,
        "holdout_start": str(holdout_start),
        "interval_corrections": corrections,
        "evaluation": calibration_eval,
        "mae_by_day_type": mae_rows,
        "vintage_weather": True,
        "forecasts": records,
    }, indent=2, allow_nan=False))
    w = (civ.hi - civ.lo)
    summary["confidence_thresholds"] = {int(L): [float(np.nanquantile(w[civ.lead == L], 1 / 3)),
                                                 float(np.nanquantile(w[civ.lead == L], 2 / 3))] for L in cfg.leads}
    log.info("intervals done (%.0fs)", time.time() - t_all)

    # ---------------- 4. 15-minute resolution ------------------------------------------------
    q15 = []
    p15 = world.price15
    start15 = max(periods.test_start, D(2025, 12, 1))
    for L in cfg.leads:
        f = in_test(preds[(final_name, L)])
        f = f[np.array([d >= start15 for d in f.delivery_date])]
        if f.empty:
            continue
        errs = {"flat": [], "shaped": []}
        for day, g in f.groupby("issue_day"):
            shape = learn_shape(p15, day + dt.timedelta(days=cfg.pub_offset))
            hp_ = g["pred"].sort_index()
            for kind, sh in (("flat", None), ("shaped", shape)):
                e15 = expand(hp_, sh)
                act = p15.reindex(e15.index)
                errs[kind].append((e15 - act).abs().dropna())
        for kind in errs:
            e = pd.concat(errs[kind])
            q15.append({"lead": L, "method": kind, "mae_15min": float(e.mean()), "n": int(len(e))})
    pd.DataFrame(q15).to_csv(out / "quarter_hour.csv", index=False)

    # ---------------- 5. importance ---------------------------------------------------------------
    if not quick:
        perm_rows = []
        for L in cfg.leads:
            h = in_test(preds[("hgb", L)])
            base_mae = np.mean(np.abs(h.pred - h.y))
            for g in FEATURE_GROUPS:
                c = f"perm_{g}"
                if c in h:
                    dfc = pd.DataFrame({"y": h.y, "a": h[c], "b": h.pred, "delivery_date": h.delivery_date})
                    res = daily_block_bootstrap_diff(dfc, "a", "b", n_boot=300)
                    perm_rows.append({"lead": L, "group": g, "delta_mae": res["diff"], "ci_lo": res["ci_lo"],
                                      "ci_hi": res["ci_hi"], "base_mae": base_mae})
        pd.DataFrame(perm_rows).to_csv(out / "permutation.csv", index=False)
        ablation(feats, cfg, periods, best_hp["hgb"], out, preds)
    summary["runtime_s"] = round(time.time() - t_all)

    # performance summary for the app (final model, test period)
    perf = []
    for L in cfg.leads:
        t = in_test(iv_res[chosen_iv])
        t = t[t.lead == L]
        m = point_metrics(t.y, t.pred)
        iv = interval_metrics(t.y, t.lo, t.hi, alpha)
        perf.append({"lead_day": int(L), "mae": m["mae"], "rmse": m["rmse"], "bias": m["bias"],
                     "r2": m["r2"], "coverage": iv["coverage"], "n": m["n"]})
    summary["performance"] = perf
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    with open(out / "predictions.pkl", "wb") as fh:
        pickle.dump({"preds": preds, "intervals": iv_res[chosen_iv], "summary": summary}, fh)
    return summary


def ablation(feats, cfg, periods, hp, out: Path, preds):
    """Leave-one-group-out re-training of the gradient-boosting model on the test period."""
    rows, season_rows, inter_rows, hol_rows = [], [], [], []
    groups = [g for g in FEATURE_GROUPS if g != "single_point_weather"]
    for L in cfg.leads:
        X = feats[L]
        full = walk_forward(X, cfg, L, lambda: make_model("hgb", ALL_GROUPS, **hp),
                            periods.test_start, periods.test_end, retrain_every=ABL_RETRAIN)
        ctx = preds[("hgb", L)][["demand_proxy", "tightness", "export_pressure", "regime"]]
        full = full.join(ctx, how="left")
        full["season"] = season_of(full.delivery_date)
        Xi = X.loc[full.index]
        for g in groups + ["single_point_weather_added"]:
            if g == "single_point_weather_added":
                gs = ALL_GROUPS  # includes single-point weather explicitly
                mf = lambda: _with_single_point(hp)
            else:
                gs = [x for x in ALL_GROUPS if x != g]
                mf = lambda gs=gs: make_model("hgb", gs, **hp)
            r = walk_forward(X, cfg, L, mf, periods.test_start, periods.test_end, retrain_every=ABL_RETRAIN)
            r = r.reindex(full.index)
            dfc = pd.DataFrame({"y": full.y, "a": r.pred, "b": full.pred, "delivery_date": full.delivery_date})
            res = daily_block_bootstrap_diff(dfc, "a", "b", n_boot=300)
            rows.append({"lead": L, "group": g, "delta_mae": res["diff"], "ci_lo": res["ci_lo"],
                         "ci_hi": res["ci_hi"], "full_mae": float(np.mean(np.abs(full.pred - full.y))),
                         "delta_rmse": float(np.sqrt(np.mean((r.pred - full.y) ** 2)) - np.sqrt(np.mean((full.pred - full.y) ** 2)))})
            ea, eb = (r.pred - full.y).abs(), (full.pred - full.y).abs()
            for s, idx in full.groupby("season").groups.items():
                season_rows.append({"lead": L, "group": g, "season": s, "delta_mae": float(ea[idx].mean() - eb[idx].mean())})
            # interactions: conditional value of a group under different conditions
            cond = {
                "high_demand": full.demand_proxy >= full.demand_proxy.quantile(0.75),
                "low_demand": full.demand_proxy <= full.demand_proxy.quantile(0.25),
                "tight": full.tightness >= full.tightness.quantile(0.9),
                "import_reduced": Xi["imp_reduction"] > 0,
                "nuclear_outage": Xi["nuc_unavail"] >= 1000,
                "cold": Xi["temp_w"] <= -10,
                "low_wind": Xi["wind100_w"] <= Xi["wind100_w"].quantile(0.2),
                "export_pressure": full.export_pressure >= full.export_pressure.quantile(0.9),
            }
            for cname, m in cond.items():
                m = m.to_numpy() if hasattr(m, "to_numpy") else m
                if m.sum() > 50:
                    inter_rows.append({"lead": L, "group": g, "condition": cname, "n": int(m.sum()),
                                       "delta_mae": float(ea[m].mean() - eb[m].mean()),
                                       "base_mae": float(eb[m].mean())})
            if g == "holidays":
                hol = Xi[[c for c in FEATURE_GROUPS["holidays"] if c.startswith("hol_") and c != "hol_any"] + ["bridge_day", "xmas_period"]]
                for c in hol.columns:
                    m = hol[c].to_numpy() == 1
                    if m.sum():
                        dd = full[m]
                        hol_rows.append({"lead": L, "category": c, "hours": int(m.sum()),
                                         "days": int(dd.delivery_date.nunique()),
                                         "mae_with": float(eb[m].mean()), "mae_without": float(ea[m].mean())})
        log.info("ablation lead %d done", L)
    pd.DataFrame(rows).to_csv(out / "ablation.csv", index=False)
    pd.DataFrame(season_rows).to_csv(out / "ablation_season.csv", index=False)
    pd.DataFrame(inter_rows).to_csv(out / "interactions.csv", index=False)
    pd.DataFrame(hol_rows).to_csv(out / "holidays.csv", index=False)


def _with_single_point(hp):
    from .models import SkModel
    from sklearn.ensemble import HistGradientBoostingRegressor
    m = make_model("hgb", ALL_GROUPS, **hp)
    m.groups = ALL_GROUPS  # make_model strips single-point weather; put it back
    return m


def official_forecast_value(world, out: Path, periods: Periods = SYNTH_PERIODS, hp=None):
    """Pre-auction D+1: does the official (Fingrid/ENTSO-E) D-1 forecast add value over
    weather-derived proxies?  Only this issue time can use vintage-correct official forecasts."""
    hp = hp or {}
    cfg = PRE_AUCTION
    X = build_features(world, cfg, 1)
    res = {}
    for label, groups in {"with_official": ALL_GROUPS,
                          "without_official": [g for g in ALL_GROUPS if g not in ("wind_official", "demand_official", "solar_official")],
                          "official_only_no_weather": [g for g in ALL_GROUPS if g not in ("wind", "temperature", "solar")]}.items():
        res[label] = walk_forward(X, cfg, 1, lambda groups=groups: make_model("hgb", groups, **hp),
                                  periods.test_start, periods.test_end, retrain_every=28)
    base = res["with_official"]
    rows = []
    for label, r in res.items():
        r = r.reindex(base.index)
        m = point_metrics(r.y, r.pred)
        d = daily_block_bootstrap_diff(pd.DataFrame({"y": base.y, "a": r.pred, "b": base.pred,
                                                     "delivery_date": base.delivery_date}), "a", "b", n_boot=300)
        rows.append({"variant": label, **m, "delta_vs_with_official": d["diff"], "ci_lo": d["ci_lo"], "ci_hi": d["ci_hi"]})
    for name in ("naive_prev_day", "legacy_rlm"):
        r = walk_forward(X, cfg, 1, lambda name=name: make_model(name, ALL_GROUPS), periods.test_start,
                         periods.test_end, retrain_every=14).reindex(base.index)
        rows.append({"variant": name, **point_metrics(r.y, r.pred)})
    pd.DataFrame(rows).to_csv(out / "pre_auction_official.csv", index=False)


def extended_horizon(world, out: Path, periods: Periods = SYNTH_PERIODS, hp=None):
    hp = hp or {}
    cfg = EXTENDED
    rows = []
    for L in cfg.leads:
        X = build_features(world, cfg, L)
        for name in ("hgb", "naive_prev_day", "seasonal_avg"):
            r = walk_forward(X, cfg, L, lambda name=name: make_model(name, ALL_GROUPS, **(hp if name == "hgb" else {})),
                             periods.test_start, periods.test_end, retrain_every=28)
            rows.append({"lead": L, "delivery": f"D+{cfg.pub_offset + L}", "model": name,
                         "hours_ahead_min": float(X.loc[r.index, "hours_ahead"].min()),
                         "hours_ahead_max": float(X.loc[r.index, "hours_ahead"].max()), **point_metrics(r.y, r.pred)})
    pd.DataFrame(rows).to_csv(out / "extended_horizon.csv", index=False)
