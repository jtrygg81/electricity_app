"""Turn validation outputs (CSV/JSON) into markdown tables and figures – numbers come only from files."""
import json, pickle, sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

res = Path(sys.argv[1]); out_md = Path(sys.argv[2]); fig = out_md.parent / "figures"; fig.mkdir(parents=True, exist_ok=True)
S = json.loads((res / "summary.json").read_text())
C = lambda x: x / 10.0  # EUR/MWh -> c/kWh

def tbl(df, floatfmt=2):
    df = df.copy()
    for c in df.columns:
        if df[c].dtype.kind == "f":
            df[c] = df[c].map(lambda v: "" if pd.isna(v) else f"{v:.{floatfmt}f}")
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(map(str, r)) + " |" for r in df.itertuples(index=False)]
    return "\n".join(lines)

md = []
md.append(f"_Generated from `{res.name}` – synthetic={S['synthetic']}; issue configuration: {S['issue_config']}._\n")
md.append(f"Periods: {S['periods']}\n")
md.append(f"Selected on the selection period: **{S['selected_model']}** (final model used: `{S['final_model']}`); "
          f"hyper-parameters {json.dumps(S['best_hp'])}; ensemble candidates members {S['ensemble_members']}.\n")
sel = pd.read_csv(res / "selection.csv")
s2 = sel.groupby(["model", "hp"])["mae"].mean().reset_index().sort_values("mae")
s2["mae_c_kwh"] = C(s2["mae"]); md.append("### Selection period (mean MAE over leads)\n" + tbl(s2[["model", "hp", "mae_c_kwh"]]) + "\n")

t = pd.read_csv(res / "test_metrics.csv")
order = ["naive_prev_day", "naive_prev_week", "seasonal_avg", "weather_simple", "legacy_rlm", "ridge", "rf", "hgb", "ensemble"]
t["o"] = t.model.map({m: i for i, m in enumerate(order)})
t = t.sort_values(["lead", "o"])
show = t[["lead", "model", "mae", "rmse", "bias", "medae", "r2", "spike_f1", "low_f1", "cheapest3_overlap", "n"]].copy()
for c in ("mae", "rmse", "bias", "medae"):
    show[c] = C(show[c])
md.append("### Final test – point accuracy (c/kWh, VAT 0)\n" + tbl(show) + "\n")

imp = pd.read_csv(res / "improvement_ci.csv")
imp2 = imp.copy()
for c in ("diff", "ci_lo", "ci_hi"):
    imp2[c] = C(imp2[c])
imp2["rel_improvement_%"] = imp2["rel_improvement"] * 100
md.append("### Final model vs benchmarks: MAE difference (c/kWh) with 95 % day-block bootstrap CI (negative = final model better)\n"
          + tbl(imp2[["lead", "vs", "diff", "ci_lo", "ci_hi", "rel_improvement_%", "n_days"]]) + "\n")

br = pd.read_csv(res / "breakdown.csv")
b2 = br.pivot_table(index=["by", "level", "lead"], columns="model", values="mae").reset_index()
for c in b2.columns[3:]:
    b2[c] = C(b2[c])
md.append("### MAE by season and regime (c/kWh)\n" + tbl(b2) + "\n")

iv = pd.read_csv(res / "intervals.csv")
iv2 = iv.copy(); iv2["mean_width"] = C(iv2["mean_width"]); iv2["interval_score"] = C(iv2["interval_score"])
md.append(f"### Prediction intervals (nominal {1 - S['alpha']:.0%}); chosen: **{S['interval_method']}**\n"
          + tbl(iv2[["method", "lead", "group", "coverage", "mean_width", "interval_score"]], 3) + "\n")

q = pd.read_csv(res / "quarter_hour.csv")
if len(q):
    q["mae_15min"] = C(q["mae_15min"]); md.append("### 15-minute resolution (test days from 2025-12-01)\n" + tbl(q) + "\n")

for name, title in (("permutation", "Group permutation importance (ΔMAE c/kWh when the group is permuted)"),
                    ("ablation", "Group ablation (ΔMAE c/kWh when the model is re-trained without the group)")):
    p = res / f"{name}.csv"
    if p.exists():
        d = pd.read_csv(p)
        for c in ("delta_mae", "ci_lo", "ci_hi"):
            d[c] = C(d[c])
        d["significant"] = np.where(d.ci_lo > 0, "improves", np.where(d.ci_hi < 0, "harms (noise)", "n.s."))
        w = d.pivot_table(index="group", columns="lead", values="delta_mae")
        w.columns = [f"D+{c} ΔMAE" for c in w.columns]
        sig = d.pivot_table(index="group", columns="lead", values="significant", aggfunc="first")
        sig.columns = [f"D+{c}" for c in sig.columns]
        w = w.join(sig).reset_index().sort_values(w.columns[0], ascending=False)
        md.append(f"### {title}\n" + tbl(w, 3) + "\n")
        plt.figure(figsize=(7, 5))
        piv = d.pivot_table(index="group", columns="lead", values="delta_mae").sort_values(1 if 1 in d.lead.values else d.lead.min())
        piv.plot.barh(ax=plt.gca()); plt.xlabel("ΔMAE c/kWh"); plt.title(title, fontsize=9); plt.tight_layout()
        plt.savefig(fig / f"{name}.png", dpi=110); plt.close()

p = res / "ablation_season.csv"
if p.exists():
    d = pd.read_csv(p); d["delta_mae"] = C(d["delta_mae"])
    w = d[d.lead == d.lead.min()].pivot_table(index="group", columns="season", values="delta_mae").reset_index()
    md.append("### Ablation by season (first lead, ΔMAE c/kWh)\n" + tbl(w, 3) + "\n")
p = res / "interactions.csv"
if p.exists():
    d = pd.read_csv(p); d["delta_mae"] = C(d["delta_mae"]); d["base_mae"] = C(d["base_mae"])
    keep = d[d.group.isin(["wind", "temperature", "nuclear", "transmission", "hydro", "price_lags"]) & (d.lead == d.lead.min())]
    w = keep.pivot_table(index="condition", columns="group", values="delta_mae").reset_index()
    md.append("### Interactions: value of a group (ΔMAE c/kWh) under specific conditions (first lead)\n" + tbl(w, 3) + "\n")
p = res / "holidays.csv"
if p.exists():
    d = pd.read_csv(p); d["mae_with"] = C(d["mae_with"]); d["mae_without"] = C(d["mae_without"])
    d = d.groupby("category").agg(days=("days", "max"), mae_with=("mae_with", "mean"), mae_without=("mae_without", "mean")).reset_index()
    d["delta"] = d.mae_without - d.mae_with
    md.append("### Holiday categories: MAE on those days with vs without holiday features (mean over leads, c/kWh)\n" + tbl(d, 2) + "\n")
p = res / "pre_auction_official.csv"
if p.exists():
    d = pd.read_csv(p)
    for c in ("mae", "rmse", "bias", "delta_vs_with_official", "ci_lo", "ci_hi"):
        if c in d: d[c] = C(d[c])
    md.append("### Pre-auction D+1: value of official D-1 forecasts (c/kWh)\n" + tbl(d[[c for c in ["variant", "mae", "rmse", "bias", "delta_vs_with_official", "ci_lo", "ci_hi"] if c in d]]) + "\n")
p = res / "extended_horizon.csv"
if p.exists():
    d = pd.read_csv(p); d["mae"] = C(d["mae"]); d["rmse"] = C(d["rmse"])
    w = d.pivot_table(index=["lead", "delivery", "hours_ahead_min", "hours_ahead_max"], columns="model", values="mae").reset_index()
    md.append("### Extended horizon (MAE c/kWh)\n" + tbl(w) + "\n")

# figures from predictions
pk = res / "predictions.pkl"
if pk.exists():
    P = pickle.load(open(pk, "rb"))
    iv = P["intervals"]
    t0 = pd.Timestamp(S["periods"]["test_start"])
    sub = iv[(iv.lead == 1)].sort_index()
    sub = sub[sub.index >= sub.index.max() - pd.Timedelta(days=21)]
    plt.figure(figsize=(11, 4))
    plt.plot(sub.index, C(sub.y), color="#1565C0", lw=1, label="actual")
    plt.plot(sub.index, C(sub.pred), color="#EF6C00", lw=1, ls="--", label="forecast (D+1 after last published day)")
    plt.fill_between(sub.index, C(sub.lo), C(sub.hi), color="#EF6C00", alpha=0.2, label="conformal interval")
    plt.ylabel("c/kWh"); plt.legend(fontsize=8); plt.title("Last 3 weeks of the test period" + (" – SYNTHETIC DATA" if S["synthetic"] else ""))
    plt.tight_layout(); plt.savefig(fig / "forecast_example.png", dpi=110); plt.close()
    tt = pd.read_csv(res / "test_metrics.csv")
    plt.figure(figsize=(7, 4))
    for m in ["naive_prev_day", "seasonal_avg", "weather_simple", "legacy_rlm", "ridge", "rf", "hgb", "ensemble"]:
        g = tt[tt.model == m].sort_values("lead")
        plt.plot(g.lead, C(g.mae), marker="o", label=m)
    plt.xlabel("lead (days after last published day)"); plt.ylabel("MAE c/kWh"); plt.legend(fontsize=7); plt.grid(alpha=.3)
    plt.tight_layout(); plt.savefig(fig / "mae_by_lead.png", dpi=110); plt.close()
md.append("![MAE by lead](figures/mae_by_lead.png)\n\n![Example](figures/forecast_example.png)\n\n![Ablation](figures/ablation.png)\n\n![Permutation](figures/permutation.png)\n")
out_md.write_text("\n".join(md))
print("wrote", out_md)
