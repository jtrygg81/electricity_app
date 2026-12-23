# 1. Technical assessment of the original application

Scope: the single-file Tkinter application supplied with the task (`Oppiva pörssisähkömalli – Robust
Regression + Outlier Detection`).  Findings are ordered by impact on forecast validity.

## 1.1 Critical methodological defects

| # | Finding | Where | Consequence | Fix in v2 |
|---|---------|-------|-------------|-----------|
| C1 | **Future weather comes from an observation archive.** `hae_meteostat_future()` asks Meteostat `Hourly` for *future* hours. Meteostat serves station observations (plus model fill-in for the recent past), not forecasts, so the call returns nothing or only the past part of the window. | `hae_meteostat_future` | The "3-day forecast" either fails or is produced from non-forecast data. | Open-Meteo *Forecast API* for live forecasts; Open-Meteo *Previous Runs API* (vintages `previous_day1…8`) for backtests (`sources/openmeteo.py`). |
| C2 | **Training uses observed weather, forecasting needs forecast weather.** The model is fit on Meteostat observations; in operation inputs would be forecasts with errors growing with lead time. | `train_model_for_days` | Test metrics are optimistic (no forecast error in inputs); intervals too narrow. | Vintage-aware features: each row uses the forecast issued *N* days before the valid time, N = ⌈(t − issue)/24 h⌉ (`features.py`). |
| C3 | **Model selection on the test set.** `optimize_model` loops over 5…90 training-window lengths and keeps the one with the best *test* MAE/RMSE/R². The reported "test" score is therefore a selection-biased, in-sample statistic. | `optimize_model` | Over-stated accuracy; unstable choice of window. | Separate selection period → untouched final test; rolling-origin walk-forward (`validation.py`). |
| C4 | **Single chronological 80/20 split of ≤ 90 days.** One split of a few days of test data cannot represent seasonal regimes, holidays, outages. | `train_model_for_days` | High-variance, non-representative metrics. | Multi-year walk-forward with re-fitting every 14 days; daily-block bootstrap CIs. |
| C5 | **Prediction interval is not a prediction interval.** For RLM it uses `±1.96 × model.scale` (a robust scale of training residuals, no parameter uncertainty, no horizon dependence, symmetric). For OLS `get_prediction` assumes Gaussian homoscedastic errors. | `ennusta_tulevat_tunnit` | Coverage unknown; empirically far from 95 % for spiky prices. | Rolling, normalised, Mondrian split-conformal intervals by lead (and regime), asymmetric; coverage measured (`intervals.py`). |
| C6 | **Bias-correction bug.** In `ennusta_tulevat_tunnit` the variable `std_error` is defined only in the `else` branch; for OLS (`hasattr(get_prediction)`) the later lines raise `NameError`. The bias argument is never passed (`test_bias` default 0) although `optimize_model` computes it. | `ennusta_tulevat_tunnit`, `run_all` | OLS mode crashes; bias correction ineffective. | Bias measured per lead in validation; asinh target + gradient boosting remove most systematic bias; no ad-hoc correction. |
| C7 | **Physically weak predictors.** Temperature and 10 m wind speed at one point (Vaasa) are used linearly. Wind power is a non-linear (cubic → saturating) function of hub-height wind over the wind-farm fleet; demand depends on nationwide heating; prices depend on the *residual* load relative to import capacity. | `optimize_model` feature list | Most price variance unexplained; spikes/negative prices not representable by a linear model. | Spatially weighted temperature (demand-weighted) and 100 m wind (capacity-weighted) at 9 points; learned wind power curve; residual-load and import-tightness features (`models.FeaturePrep`). |
| C8 | **No market information.** No price lags, neighbouring zones, nuclear availability, interconnector capacity, hydrology, holidays. | — | Price level not identifiable (the app's own diagnostic text acknowledges this). | Feature groups for all of these, each validated (ablation/permutation). |

## 1.2 Data-handling defects

| # | Finding | Consequence | Fix |
|---|---------|-------------|-----|
| D1 | `requests.get(..., verify=False)` and `urllib3.disable_warnings` – TLS verification disabled. | Man-in-the-middle can inject prices. | Verification always on; `https://` enforced; Android network-security-config forbids cleartext. |
| D2 | Bare `except:` returns `None` for any error (incl. programming errors, JSON changes). Missing days silently disappear from training. | Silent data loss, no diagnostics. | Typed `SourceError`, status list per source, reliability flag in output. |
| D3 | One HTTP request per day per call; prices for the same days are downloaded again for plotting and for the table (`run_all` re-fetches every displayed day twice). Up to ~90 × 86 requests per optimisation run (one full history download per candidate window). | Very slow; risk of throttling. | Range requests (Elering: up to 1 year per call), on-disk cache with TTL (immutable history cached forever), per-host rate limiting. |
| D4 | `merge_asof(..., direction="nearest", tolerance=1h)` can attach the weather of the *next* hour to a price hour (look-ahead) and silently mismatches if one series is 15-min. | Subtle leakage / misalignment. | Exact UTC-hour alignment; vintage selection explicit. |
| D5 | Time zones: `dt.date.today()`, `dt.datetime.now()` naive local time; Meteostat called with naive datetimes; `tz_localize("Europe/Helsinki")` on naive times is ambiguous/non-existent on DST days and raises or shifts. | Crashes or 1-h shifts twice a year; 23/25-h days mishandled. | All internal times UTC; naive timestamps rejected; delivery days built from local midnights (23/24/25 h); tests for both DST transitions. |
| D6 | 15-minute market (since 1 Oct 2025) not handled: hourly feature engineering (`hour` only) on 15-min rows; table code assumes hourly. | Wrong aggregation; quarter-hour structure ignored. | 15-min internal grid, hourly-model + learned quarter-hour shape (validated against flat expansion), app displays 15-min periods. |
| D7 | Outlier "detection" by IQR over the whole sample (including test period) – flags are computed with future data; correctly *not* removed, but plotted as "outliers" although genuine prices. | Misleading message to user. | No outlier removal or labelling; extreme prices are targets; regime classification instead. |
| D8 | Duplicate timestamps not handled (DST fall-back hour appears twice in local-time APIs). | Double counting. | `clean_series` de-duplicates (latest publication wins) and reports counts. |
| D9 | `FORECAST_CSV` appended with header logic based on file existence; columns depend on run. | Schema drift. | Stable CSV schema (`publish.to_csv`) with model version. |

## 1.3 Software-engineering issues

* Monolithic 600-line file mixing I/O, modelling and GUI; GUI thread blocked during optimisation (`update_idletasks` only).
* Quality thresholds hard-coded (`R² > 0.4 = "hyvä"`), contrary to good practice: R² on short windows is unstable and not a reliability measure. v2 derives confidence from validated interval widths and regimes.
* Tkinter cannot be packaged as an Android APK; the GUI is replaced by a native app and a desktop viewer that reads the same published forecast.

## 1.4 Functionality preserved

| Original feature | v2 location |
|---|---|
| Historical price visualisation | Android *Kaavio* (history 0–7 days, zoom); `desktop_app.py` |
| Forecast visualisation with interval | Android *Etusivu/Kaavio* (calibrated interval band); desktop viewer |
| Weather information | Explanation screen (temperature / wind details), feature groups in forecast.json |
| Model diagnostics ("Näytä malli") | Android *Tarkkuus* + *Selitys*; desktop "Mallin tiedot" |
| Training/test metrics | Walk-forward validation results (per lead) in forecast.json and reports |
| CSV export ("Tallenna ennuste CSV") | `python -m spotforecast export-csv`, `forecast --csv`, desktop button |
| Historical forecast comparison (daily table) | Forecast archive → `performance_recent.history` (forecast vs actual daily means) |
| Detail-day view | Desktop viewer day filter; Android tap-to-inspect any 15-min period |
| Robust/OLS option | `legacy_rlm` reference model kept for benchmarking |
