# 3. Model validation report and historical performance comparison

> **Read this first – what these numbers are and are not.**
> The build environment had no internet access, so the protocol could not be run on real market data.
> All numbers below come from the **synthetic market simulator** (`spotforecast/synthetic.py`) – a
> structural model of the Finnish market with known drivers (temperature-driven demand, wind fleet,
> nuclear outages, interconnector capacity incl. Aurora Line, Nordic hydro level, 15-minute market
> from 1 Oct 2025). They show that the **pipeline runs end-to-end, has no information leakage, and
> recovers known drivers**. They are **not** evidence of real-world accuracy and must not be quoted as
> such. The same code produces the real report with `python -m spotforecast validate --data live`
> (or the weekly `validate` workflow); the Android *Tarkkuus* screen labels synthetic results as such.

## 3.1 Protocol

| Element | Implementation |
|---|---|
| Issue time | `post_publication`: 15:00 Helsinki; prices known through D+1; forecasts for D+2, D+3, D+4 (= lead 1, 2, 3 after the last published day). `pre_auction` (12:30, D+1…D+3) evaluated separately for the official-forecast test |
| Inputs | Only information available at issue time: weather forecast vintage N = ⌈hours ahead / 24⌉; official D-1 forecasts only if published before issue; outages only if announced before issue (unplanned ones until their *announced* end); price lags only through the last published day; weekly reservoir data from its publication date |
| Selection period | 2024-01-01 … 2024-12-31, walk-forward, re-fit every 28 days; grid over target transform, tree size, ridge penalty, ensemble membership |
| Final test | 2025-01-01 … 2026-12-17 (≈ 717 delivery days per lead), walk-forward, re-fit every 14 days, sliding 365-day training window; run once with the selected configuration |
| Interval calibration | rolling 180-day out-of-sample residuals (warm-up from 2024-07-01), method chosen by interval score among methods within ±3 pp of nominal coverage |
| Uncertainty of comparisons | bootstrap over delivery days (500 resamples) – keeps intraday error dependence |
| Baselines | previous published day, previous week, seasonal average (same hour/day-type, ≈4 weeks), simple weather ridge (spatial temperature + 100 m wind), **original model re-implementation** (Huber robust regression on Vaasa temperature & 10 m wind, sin/cos hour, weekend; 30-day window) |
| Candidates | ridge (asinh target, hour dummies), random forest, histogram gradient boosting (LightGBM-style), ensembles; SARIMAX implemented but not run (statsmodels unavailable) |
| Metrics | MAE, RMSE, bias, median AE, R², spike (> 15 c/kWh) and low-price (< 1 c/kWh) detection F1, overlap of each day's 3 cheapest hours, interval coverage/width/interval score; per lead, season, regime |

## 3.2 Key results (synthetic verification run)

**Model selection.** On the selection period the 3-member ensemble (gradient boosting + ridge + random
forest, simple average) had the lowest MAE (1.41 c/kWh vs 1.46 gradient boosting alone); the asinh
target transform beat raw prices for both ridge (1.58 vs 2.18) and boosting (1.46 vs 1.56).

**Final test, MAE in c/kWh (VAT 0)** – full table in §3.4:

| Lead (delivery) | Previous day | Seasonal avg | Simple weather | **Original model** | Ridge | Gradient boosting | **Final ensemble** |
|---|---|---|---|---|---|---|---|
| 1 (D+2) | 3.93 | 4.34 | 3.64 | 3.27 | 2.31 | 2.16 | **2.07** |
| 2 (D+3) | 4.72 | 4.46 | 3.68 | 3.34 | 2.53 | 2.26 | **2.21** |
| 3 (D+4) | 5.10 | 4.50 | 3.69 | 3.37 | 2.66 | 2.31 | **2.30** |

* Versus the original model the ensemble reduces MAE by 1.21 / 1.13 / 1.07 c/kWh (37 % / 34 % / 32 %),
  95 % CIs [-1.42, -0.99], [-1.33, -0.94], [-1.27, -0.87] – all significant.
* Versus the best naive baseline for each lead (previous day at D+2, seasonal average at D+3/D+4): 47–50 % lower MAE; R² 0.62 / 0.57 / 0.55 vs ≈0 for persistence.
* Spike detection F1 0.73 / 0.70 / 0.71 (original model ≤ 0.04 – a linear weather model cannot produce
  spikes); low-price F1 0.77 / 0.75 / 0.73; correctly identifies on average 60 % of each day's three
  cheapest hours (original model 41 %, previous-day 25 %).
* Ensemble vs gradient boosting alone: −0.09 [−0.17, −0.01] at D+2, −0.05 [−0.12, +0.02] at D+3,
  0.00 [−0.06, +0.05] at D+4 – the extra complexity is justified only at the first lead. In line with
  the rule "keep the simpler model if it is not better", the real-data run decides this again.
* Bias is small and negative (−0.45…−0.55 c/kWh): the asinh back-transform slightly under-predicts
  the mean of right-skewed prices. A mean-bias correction was *not* added because it worsens median error;
  bias is reported to the user.

**Prediction intervals (nominal 90 %).**

| Method | Coverage D+2 / D+3 / D+4 | Mean width (c/kWh) | Interval score |
|---|---|---|---|
| global conformal, unnormalised | 91.5 / 90.2 / 89.2 % | 9.6 | 24.0–25.8 |
| **global conformal, volatility-normalised (chosen)** | 92.5 / 91.0 / 89.7 % | 9.8 | **19.4–22.2** |
| regime-wise normalised conformal | 92.3 / 90.6 / 89.3 % | 25.6 | 29.0–29.4 |
| quantile gradient boosting (D+2) | 71.1 % | 4.8 | 18.1 |

Quantile regression gives narrow but badly under-covering intervals; conformal calibration is
reliable on average. **Conditional coverage is weaker in exceptional regimes** (78–80 % for the
chosen method vs 93–96 % in normal conditions). Regime-wise calibration restores ≈92 % coverage
there, but only with intervals of ~250 c/kWh, which carry no practical information. Decision:
global normalised intervals, and every period classified *exceptional* is shown with **low
confidence** and a warning, rather than pretending to a calibrated band.

**15-minute resolution.** Learning the intra-hour quarter shape from the last 60 published days
reduced the 15-minute MAE only marginally (1.467 → 1.462 c/kWh at D+2; same at D+3/D+4). Kept because
it is consistently non-negative; the hourly level is what matters.

**Pre-auction D+1 (12:30 issue).** The official D-1 consumption/wind forecasts (Fingrid 165/246
equivalents) reduce MAE from 2.09 to 1.84 c/kWh (Δ 0.25, CI [0.16, 0.34]); weather inputs still add
0.07 [0.02, 0.12] on top of the official forecasts. Both enter the D+1 model.

**Horizon extension (gradient boosting).** MAE grows from 2.11 (D+2) to 2.60 c/kWh (D+7) while
naive forecasts reach 5.3. In the simulator, weather-forecast error grows linearly with lead; real
NWP skill decays faster beyond ~5 days, so D+5…D+7 must be validated on real data before being shown;
the app therefore limits the horizon to 3 days (settings 1–3).

**Regime-aware modelling.** Regime indicators are derived from issue-time tightness/outages and used
for calibration diagnostics and user warnings. Separate models per regime were not adopted: the
exceptional class contains too few days for a stable separate model, and the tree ensemble already
conditions on the same tightness variables (the MAE in the exceptional regime is reported in §3.4).

## 3.3 Limitations
* Synthetic results only (see box). Real Finnish prices have structural breaks (2022 crisis, OL3
  commissioning, 15-min market, Aurora Line) that the simulator only partly mimics.
* Weather vintages on Open-Meteo start in January 2024 → at most ≈ 3 years for real-data validation.
* Fingrid's 72-hour forecasts have no vintage history; their value for D+2…D+4 can be tested only after
  the forecast job has archived them for several months.
* Outage knowledge uses the latest ENTSO-E revision filtered by creation time (conservative).
* Interconnector maintenance messages (A78) are not yet integrated; capacity is nominal/A61.
* Bias of about −0.5 c/kWh and under-coverage in exceptional regimes (see above).

## 3.4 Full generated tables
_Generated from `results_synthetic` – synthetic=True; issue configuration: post_publication: issued 15:00 Helsinki, prices known through D+1, forecasts D+2…D+4._

Periods: {'sel_start': '2024-01-01', 'sel_end': '2025-01-01', 'warm_start': '2024-07-01', 'test_start': '2025-01-01', 'test_end': '2026-12-17'}

Selected on the selection period: **ens:hgb+ridge+rf** (final model used: `ensemble`); hyper-parameters {"hgb": {}, "ridge": {"alpha": 10.0}, "rf": {}}; ensemble candidates members ['hgb', 'ridge', 'rf'].

### Selection period (mean MAE over leads)
| model | hp | mae_c_kwh |
|---|---|---|
| hgb | {} | 1.46 |
| hgb | {"max_leaf_nodes": 63, "min_samples_leaf": 20} | 1.49 |
| rf | {} | 1.50 |
| hgb | {"transform": "none"} | 1.56 |
| ridge | {"alpha": 10.0} | 1.58 |
| ridge | {"alpha": 1.0} | 1.59 |
| ridge | {"alpha": 3.0, "transform": "none"} | 2.18 |

### Final test – point accuracy (c/kWh, VAT 0)
| lead | model | mae | rmse | bias | medae | r2 | spike_f1 | low_f1 | cheapest3_overlap | n |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | naive_prev_day | 3.93 | 10.46 | -0.02 | 1.98 | 0.02 | 0.40 | 0.51 | 0.25 | 17208 |
| 1 | naive_prev_week | 5.32 | 13.03 | -0.06 | 2.91 | -0.53 | 0.20 | 0.27 | 0.26 | 17208 |
| 1 | seasonal_avg | 4.34 | 9.97 | -0.00 | 2.38 | 0.11 | 0.26 | 0.32 | 0.35 | 17208 |
| 1 | weather_simple | 3.64 | 9.70 | 0.14 | 2.08 | 0.15 | 0.08 | 0.69 | 0.55 | 17208 |
| 1 | legacy_rlm | 3.27 | 9.73 | -0.96 | 1.68 | 0.15 | 0.04 | 0.59 | 0.41 | 17208 |
| 1 | ridge | 2.31 | 6.90 | -0.61 | 1.17 | 0.57 | 0.67 | 0.74 | 0.59 | 17208 |
| 1 | rf | 2.13 | 7.08 | -0.55 | 1.04 | 0.55 | 0.72 | 0.76 | 0.57 | 17208 |
| 1 | hgb | 2.16 | 6.54 | -0.19 | 1.04 | 0.62 | 0.69 | 0.77 | 0.57 | 17208 |
| 1 | ensemble | 2.07 | 6.52 | -0.45 | 1.03 | 0.62 | 0.73 | 0.77 | 0.60 | 17208 |
| 2 | naive_prev_day | 4.72 | 12.29 | -0.02 | 2.50 | -0.36 | 0.29 | 0.40 | 0.26 | 17232 |
| 2 | naive_prev_week | 5.32 | 13.02 | -0.06 | 2.91 | -0.53 | 0.20 | 0.27 | 0.26 | 17232 |
| 2 | seasonal_avg | 4.46 | 10.18 | 0.00 | 2.46 | 0.07 | 0.24 | 0.30 | 0.35 | 17232 |
| 2 | weather_simple | 3.68 | 9.73 | 0.14 | 2.12 | 0.15 | 0.09 | 0.68 | 0.54 | 17232 |
| 2 | legacy_rlm | 3.34 | 9.84 | -0.99 | 1.73 | 0.13 | 0.00 | 0.57 | 0.41 | 17232 |
| 2 | ridge | 2.53 | 7.58 | -0.80 | 1.29 | 0.48 | 0.63 | 0.71 | 0.59 | 17232 |
| 2 | rf | 2.28 | 7.32 | -0.53 | 1.13 | 0.52 | 0.68 | 0.74 | 0.56 | 17232 |
| 2 | hgb | 2.26 | 6.72 | -0.26 | 1.11 | 0.59 | 0.66 | 0.74 | 0.56 | 17232 |
| 2 | ensemble | 2.21 | 6.93 | -0.53 | 1.11 | 0.57 | 0.70 | 0.75 | 0.59 | 17232 |
| 3 | naive_prev_day | 5.10 | 13.18 | -0.03 | 2.73 | -0.57 | 0.25 | 0.32 | 0.27 | 17256 |
| 3 | naive_prev_week | 5.32 | 13.01 | -0.05 | 2.91 | -0.53 | 0.20 | 0.27 | 0.26 | 17256 |
| 3 | seasonal_avg | 4.50 | 10.26 | 0.01 | 2.47 | 0.05 | 0.23 | 0.30 | 0.35 | 17256 |
| 3 | weather_simple | 3.69 | 9.74 | 0.13 | 2.14 | 0.14 | 0.10 | 0.67 | 0.54 | 17256 |
| 3 | legacy_rlm | 3.37 | 9.89 | -1.01 | 1.73 | 0.12 | 0.00 | 0.56 | 0.41 | 17256 |
| 3 | ridge | 2.66 | 7.79 | -0.79 | 1.39 | 0.45 | 0.61 | 0.69 | 0.58 | 17256 |
| 3 | rf | 2.36 | 7.39 | -0.52 | 1.19 | 0.51 | 0.67 | 0.73 | 0.56 | 17256 |
| 3 | hgb | 2.31 | 6.71 | -0.34 | 1.19 | 0.59 | 0.67 | 0.73 | 0.55 | 17256 |
| 3 | ensemble | 2.30 | 7.07 | -0.55 | 1.18 | 0.55 | 0.70 | 0.73 | 0.58 | 17256 |

### Final model vs benchmarks: MAE difference (c/kWh) with 95 % day-block bootstrap CI (negative = final model better)
| lead | vs | diff | ci_lo | ci_hi | rel_improvement_% | n_days |
|---|---|---|---|---|---|---|
| 1 | naive_prev_day | -1.86 | -2.18 | -1.60 | 47.39 | 717 |
| 1 | naive_prev_week | -3.26 | -3.72 | -2.83 | 61.21 | 717 |
| 1 | seasonal_avg | -2.28 | -2.54 | -2.01 | 52.43 | 717 |
| 1 | weather_simple | -1.58 | -1.81 | -1.36 | 43.27 | 717 |
| 1 | legacy_rlm | -1.21 | -1.42 | -0.99 | 36.85 | 717 |
| 1 | ridge | -0.24 | -0.32 | -0.18 | 10.58 | 717 |
| 1 | rf | -0.07 | -0.14 | -0.01 | 3.11 | 717 |
| 1 | hgb | -0.09 | -0.17 | -0.01 | 4.24 | 717 |
| 2 | naive_prev_day | -2.51 | -2.93 | -2.16 | 53.12 | 718 |
| 2 | naive_prev_week | -3.11 | -3.57 | -2.66 | 58.39 | 718 |
| 2 | seasonal_avg | -2.24 | -2.51 | -1.98 | 50.32 | 718 |
| 2 | weather_simple | -1.46 | -1.68 | -1.28 | 39.78 | 718 |
| 2 | legacy_rlm | -1.13 | -1.33 | -0.94 | 33.72 | 718 |
| 2 | ridge | -0.32 | -0.40 | -0.24 | 12.58 | 718 |
| 2 | rf | -0.07 | -0.10 | -0.03 | 2.93 | 718 |
| 2 | hgb | -0.05 | -0.12 | 0.02 | 2.21 | 718 |
| 3 | naive_prev_day | -2.80 | -3.31 | -2.37 | 54.89 | 719 |
| 3 | naive_prev_week | -3.02 | -3.50 | -2.58 | 56.75 | 719 |
| 3 | seasonal_avg | -2.20 | -2.45 | -1.91 | 48.82 | 719 |
| 3 | weather_simple | -1.38 | -1.57 | -1.19 | 37.56 | 719 |
| 3 | legacy_rlm | -1.07 | -1.27 | -0.87 | 31.72 | 719 |
| 3 | ridge | -0.36 | -0.44 | -0.28 | 13.57 | 719 |
| 3 | rf | -0.06 | -0.10 | -0.01 | 2.35 | 719 |
| 3 | hgb | -0.00 | -0.06 | 0.05 | 0.16 | 719 |

### MAE by season and regime (c/kWh)
| by | level | lead | ensemble | legacy_rlm | naive_prev_day |
|---|---|---|---|---|---|
| regime | elevated | 1 | 1.98 | 3.20 | 4.15 |
| regime | elevated | 2 | 2.04 | 3.27 | 4.77 |
| regime | elevated | 3 | 2.15 | 3.42 | 4.95 |
| regime | exceptional | 1 | 9.55 | 15.31 | 15.56 |
| regime | exceptional | 2 | 10.40 | 15.48 | 19.87 |
| regime | exceptional | 3 | 10.30 | 15.04 | 21.97 |
| regime | normal | 1 | 1.11 | 1.69 | 2.23 |
| regime | normal | 2 | 1.21 | 1.73 | 2.64 |
| regime | normal | 3 | 1.29 | 1.73 | 2.86 |
| season | autumn | 1 | 1.20 | 2.01 | 2.51 |
| season | autumn | 2 | 1.37 | 2.03 | 2.98 |
| season | autumn | 3 | 1.47 | 2.04 | 3.30 |
| season | spring | 1 | 4.02 | 6.64 | 7.72 |
| season | spring | 2 | 4.24 | 6.78 | 9.45 |
| season | spring | 3 | 4.31 | 6.89 | 10.33 |
| season | summer | 1 | 1.10 | 1.70 | 2.05 |
| season | summer | 2 | 1.20 | 1.73 | 2.43 |
| season | summer | 3 | 1.31 | 1.73 | 2.65 |
| season | winter | 1 | 1.92 | 2.67 | 3.36 |
| season | winter | 2 | 2.02 | 2.74 | 3.94 |
| season | winter | 3 | 2.09 | 2.77 | 4.03 |

### Prediction intervals (nominal 90%); chosen: **global_normalised**
| method | lead | group | coverage | mean_width | interval_score |
|---|---|---|---|---|---|
| global_plain | 1 | all | 0.915 | 9.608 | 23.979 |
| global_plain | 1 | elevated | 0.880 | 10.085 | 19.788 |
| global_plain | 1 | exceptional | 0.677 | 12.993 | 151.149 |
| global_plain | 1 | normal | 0.967 | 8.870 | 9.352 |
| global_plain | 2 | all | 0.902 | 9.603 | 25.189 |
| global_plain | 2 | elevated | 0.874 | 10.091 | 19.757 |
| global_plain | 2 | exceptional | 0.652 | 13.191 | 164.603 |
| global_plain | 2 | normal | 0.953 | 8.824 | 9.532 |
| global_plain | 3 | all | 0.892 | 9.597 | 25.762 |
| global_plain | 3 | elevated | 0.860 | 10.086 | 20.816 |
| global_plain | 3 | exceptional | 0.660 | 13.121 | 163.428 |
| global_plain | 3 | normal | 0.943 | 8.817 | 9.711 |
| global_normalised | 1 | all | 0.925 | 9.845 | 19.378 |
| global_normalised | 1 | elevated | 0.900 | 10.256 | 16.606 |
| global_normalised | 1 | exceptional | 0.799 | 34.074 | 123.628 |
| global_normalised | 1 | normal | 0.956 | 6.340 | 6.993 |
| global_normalised | 2 | all | 0.910 | 9.863 | 21.214 |
| global_normalised | 2 | elevated | 0.891 | 10.263 | 17.204 |
| global_normalised | 2 | exceptional | 0.780 | 33.984 | 141.285 |
| global_normalised | 2 | normal | 0.939 | 6.354 | 7.330 |
| global_normalised | 3 | all | 0.897 | 9.875 | 22.159 |
| global_normalised | 3 | elevated | 0.875 | 10.399 | 18.315 |
| global_normalised | 3 | exceptional | 0.781 | 33.131 | 144.447 |
| global_normalised | 3 | normal | 0.926 | 6.349 | 7.571 |
| regime_normalised | 1 | all | 0.923 | 25.641 | 29.020 |
| regime_normalised | 1 | elevated | 0.907 | 12.309 | 18.124 |
| regime_normalised | 1 | exceptional | 0.930 | 262.037 | 272.841 |
| regime_normalised | 1 | normal | 0.931 | 5.612 | 6.666 |
| regime_normalised | 2 | all | 0.906 | 25.293 | 29.421 |
| regime_normalised | 2 | elevated | 0.904 | 11.758 | 18.197 |
| regime_normalised | 2 | exceptional | 0.915 | 258.289 | 272.507 |
| regime_normalised | 2 | normal | 0.906 | 5.611 | 7.156 |
| regime_normalised | 3 | all | 0.893 | 24.794 | 29.229 |
| regime_normalised | 3 | elevated | 0.894 | 11.063 | 18.319 |
| regime_normalised | 3 | exceptional | 0.931 | 250.315 | 261.477 |
| regime_normalised | 3 | normal | 0.888 | 5.571 | 7.497 |
| quantile_hgb | 1 | all | 0.711 | 4.808 | 18.104 |

### 15-minute resolution (test days from 2025-12-01)
| lead | method | mae_15min | n |
|---|---|---|---|
| 1 | flat | 1.47 | 36768 |
| 1 | shaped | 1.46 | 36768 |
| 2 | flat | 1.51 | 36864 |
| 2 | shaped | 1.51 | 36864 |
| 3 | flat | 1.58 | 36960 |
| 3 | shaped | 1.58 | 36960 |

### Group permutation importance (ΔMAE c/kWh when the group is permuted)
| group | D+1 ΔMAE | D+2 ΔMAE | D+3 ΔMAE | D+1 | D+2 | D+3 |
|---|---|---|---|---|---|---|
| wind | 2.013 | 2.033 | 1.903 | improves | improves | improves |
| calendar | 0.713 | 0.722 | 0.682 | improves | improves | improves |
| temperature | 0.347 | 0.267 | 0.229 | improves | improves | improves |
| nuclear | 0.089 | 0.133 | 0.121 | improves | improves | improves |
| price_lags | 0.065 | 0.049 | 0.031 | n.s. | n.s. | n.s. |
| hydro | 0.048 | 0.015 | -0.002 | improves | improves | n.s. |
| solar | 0.022 | 0.034 | 0.024 | n.s. | improves | improves |
| transmission | 0.013 | 0.020 | 0.007 | n.s. | improves | n.s. |
| neighbours | 0.010 | 0.012 | 0.008 | n.s. | n.s. | n.s. |
| fuels | 0.008 | -0.002 | -0.004 | improves | n.s. | n.s. |
| holidays | 0.006 | 0.024 | 0.029 | n.s. | improves | improves |
| special_periods | 0.001 | 0.001 | 0.000 | n.s. | n.s. | n.s. |
| demand_official | 0.000 | 0.000 | 0.000 | n.s. | n.s. | n.s. |
| solar_official | 0.000 | 0.000 | 0.000 | n.s. | n.s. | n.s. |
| single_point_weather | 0.000 | 0.000 | 0.000 | n.s. | n.s. | n.s. |
| wind_official | 0.000 | 0.000 | 0.000 | n.s. | n.s. | n.s. |
| neighbour_holidays | -0.000 | 0.001 | 0.000 | n.s. | n.s. | n.s. |

### Group ablation (ΔMAE c/kWh when the model is re-trained without the group)
| group | D+1 ΔMAE | D+2 ΔMAE | D+3 ΔMAE | D+1 | D+2 | D+3 |
|---|---|---|---|---|---|---|
| wind | 1.207 | 1.659 | 1.787 | improves | improves | improves |
| temperature | 0.365 | 0.590 | 0.492 | improves | improves | improves |
| calendar | 0.233 | 0.290 | 0.251 | improves | improves | improves |
| nuclear | 0.217 | 0.405 | 0.706 | improves | improves | improves |
| transmission | 0.099 | 0.323 | 0.428 | n.s. | improves | improves |
| neighbours | 0.028 | -0.007 | 0.016 | improves | n.s. | n.s. |
| fuels | 0.026 | 0.025 | 0.034 | n.s. | n.s. | n.s. |
| hydro | 0.014 | 0.060 | 0.079 | n.s. | improves | improves |
| special_periods | 0.012 | -0.024 | -0.017 | n.s. | n.s. | n.s. |
| solar | 0.009 | 0.026 | 0.031 | n.s. | n.s. | n.s. |
| holidays | 0.008 | 0.035 | 0.024 | n.s. | n.s. | n.s. |
| price_lags | 0.007 | 0.088 | 0.046 | n.s. | improves | n.s. |
| neighbour_holidays | 0.005 | 0.022 | 0.001 | n.s. | n.s. | n.s. |
| demand_official | 0.000 | 0.000 | 0.000 | n.s. | n.s. | n.s. |
| solar_official | 0.000 | 0.000 | 0.000 | n.s. | n.s. | n.s. |
| wind_official | 0.000 | 0.000 | 0.000 | n.s. | n.s. | n.s. |
| single_point_weather_added | -0.012 | -0.021 | -0.026 | n.s. | n.s. | n.s. |

### Ablation by season (first lead, ΔMAE c/kWh)
| group | autumn | spring | summer | winter |
|---|---|---|---|---|
| calendar | 0.182 | 0.490 | 0.130 | 0.116 |
| demand_official | 0.000 | 0.000 | 0.000 | 0.000 |
| fuels | 0.015 | 0.051 | 0.002 | 0.037 |
| holidays | 0.006 | -0.005 | 0.003 | 0.031 |
| hydro | 0.007 | -0.017 | 0.025 | 0.042 |
| neighbour_holidays | 0.011 | 0.002 | 0.013 | -0.006 |
| neighbours | 0.046 | 0.010 | 0.028 | 0.029 |
| nuclear | 0.010 | 0.668 | 0.120 | 0.051 |
| price_lags | 0.040 | -0.030 | 0.006 | 0.013 |
| single_point_weather_added | 0.010 | -0.041 | 0.003 | -0.021 |
| solar | 0.034 | -0.034 | 0.020 | 0.018 |
| solar_official | 0.000 | 0.000 | 0.000 | 0.000 |
| special_periods | 0.040 | -0.016 | 0.015 | 0.008 |
| temperature | 0.154 | 0.778 | 0.239 | 0.280 |
| transmission | -0.000 | 0.346 | -0.011 | 0.056 |
| wind | 1.012 | 1.978 | 0.598 | 1.241 |
| wind_official | 0.000 | 0.000 | 0.000 | 0.000 |

### Interactions: value of a group (ΔMAE c/kWh) under specific conditions (first lead)
| condition | hydro | nuclear | price_lags | temperature | transmission | wind |
|---|---|---|---|---|---|---|
| cold | 0.152 | 0.192 | 0.053 | 0.650 | 0.023 | 1.930 |
| export_pressure | -0.001 | 0.146 | -0.007 | 0.189 | -0.129 | 2.654 |
| high_demand | 0.025 | 0.340 | -0.045 | 0.658 | 0.205 | 2.045 |
| import_reduced | 0.082 | 0.524 | -0.099 | 0.966 | 0.028 | 2.085 |
| low_demand | 0.034 | 0.090 | 0.005 | 0.287 | -0.021 | 0.721 |
| low_wind | -0.060 | 0.438 | -0.021 | 0.733 | 0.503 | 1.385 |
| nuclear_outage | -0.092 | 0.992 | 0.006 | 0.812 | 0.477 | 2.056 |
| tight | -0.070 | 1.135 | -0.090 | 1.438 | 0.996 | 2.158 |

### Holiday categories: MAE on those days with vs without holiday features (mean over leads, c/kWh)
| category | days | mae_with | mae_without | delta |
|---|---|---|---|---|
| bridge_day | 5 | 1.86 | 1.72 | -0.14 |
| hol_all_saints | 2 | 1.24 | 1.35 | 0.11 |
| hol_ascension | 2 | 0.86 | 1.07 | 0.21 |
| hol_christmas | 3 | 1.02 | 1.42 | 0.40 |
| hol_easter | 6 | 2.45 | 2.82 | 0.38 |
| hol_epiphany | 2 | 1.69 | 1.76 | 0.07 |
| hol_independence | 2 | 1.82 | 1.71 | -0.11 |
| hol_may_day | 2 | 3.37 | 5.21 | 1.84 |
| hol_midsummer | 4 | 1.34 | 1.35 | 0.02 |
| hol_new_year | 1 | 0.53 | 0.97 | 0.45 |
| hol_new_year_eve | 1 | 0.91 | 0.90 | -0.01 |
| hol_whitsun | 2 | 1.01 | 1.12 | 0.11 |
| xmas_period | 20 | 1.15 | 1.16 | 0.01 |

### Pre-auction D+1: value of official D-1 forecasts (c/kWh)
| variant | mae | rmse | bias | delta_vs_with_official | ci_lo | ci_hi |
|---|---|---|---|---|---|---|
| with_official | 1.84 | 6.60 | -0.50 | 0.00 | 0.00 | 0.00 |
| without_official | 2.09 | 6.56 | -0.38 | 0.25 | 0.16 | 0.34 |
| official_only_no_weather | 1.91 | 7.04 | -0.58 | 0.07 | 0.02 | 0.12 |
| naive_prev_day | 3.93 | 10.47 | -0.02 |  |  |  |
| legacy_rlm | 3.23 | 9.74 | -0.98 |  |  |  |

### Extended horizon (MAE c/kWh)
| lead | delivery | hours_ahead_min | hours_ahead_max | hgb | naive_prev_day | seasonal_avg |
|---|---|---|---|---|---|---|
| 1 | D+2 | 32.00 | 57.00 | 2.11 | 3.93 | 4.34 |
| 2 | D+3 | 56.00 | 81.00 | 2.30 | 4.72 | 4.46 |
| 3 | D+4 | 80.00 | 105.00 | 2.33 | 5.11 | 4.49 |
| 4 | D+5 | 104.00 | 129.00 | 2.50 | 5.21 | 4.52 |
| 5 | D+6 | 128.00 | 153.00 | 2.54 | 5.27 | 4.53 |
| 6 | D+7 | 152.00 | 177.00 | 2.60 | 5.28 | 4.54 |

![MAE by lead](figures/mae_by_lead.png)

![Example](figures/forecast_example.png)

![Ablation](figures/ablation.png)

![Permutation](figures/permutation.png)
