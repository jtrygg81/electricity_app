# 5. Architecture and developer documentation

## 5.1 Architecture decision

| Criterion | A: native Kotlin app + backend | B: Python on Android (Kivy/BeeWare/Chaquopy) | **C-lite: native app + scheduled serverless Python job (chosen)** |
|---|---|---|---|
| Reliability | high | medium – scikit-learn/pandas wheels on Android are fragile | high – engine runs in a standard Linux runner |
| Installation | APK | large APK (≥100 MB), native-library issues | small APK (≈5–8 MB expected) |
| Offline | cached data | full offline model possible but data still needs network | cached prices + last forecast survive offline |
| Battery | low | high (training on phone) | lowest – phone only downloads two small JSON files per hour |
| Background updates | WorkManager | WorkManager + Python runtime | WorkManager |
| API keys | must stay off device | keys would be on device ✗ | keys stay in GitHub Secrets ✓ |
| Maintenance | two code bases | one, but packaging burden | two small code bases, Python unchanged from desktop/CI |
| Recurring cost | server cost | none | **€0** (GitHub Actions + Pages free tier for a public repo; private repos include 2 000 CI minutes/month – one forecast run ≈2–4 min) |

**Decision:** native Kotlin/Jetpack Compose app; the Python engine runs on a schedule in GitHub
Actions and publishes `forecast.json` (static file, GitHub Pages).  No server to administer, no
secrets on the phone, the validated Python logic is preserved unchanged.  The app works without
the forecast feed (published prices only) and keeps the last good data when offline.

Security implications: the feed is public and contains only market data; it is fetched over HTTPS;
the app does not trust it for anything but display (schema-version check, unknown fields ignored).
If privacy of the feed matters, host it in a private repository and serve via a token-protected
URL – not required for personal use.

```
 ┌──────────── GitHub Actions (cron) ─────────────┐        ┌──────── Android app ────────┐
 │ Elering / Fingrid* / ENTSO-E* / Open-Meteo / NVE│        │ Elering (prices, keyless)   │
 │   → assemble World → features (vintage-aware)   │ HTTPS  │ porssisahko.net (fallback)  │
 │   → model fit → conformal intervals → explain   │ ─────▶ │ forecast.json (Pages)       │
 │   → forecast.json + archive + CSV (gh-pages)    │        │ merge: published > forecast │
 │ weekly: walk-forward validation → validation/   │        │ cache, WorkManager, UI (fi) │
 └─────────────────────────────────────────────────┘        └─────────────────────────────┘
   * key/token in GitHub Secrets
```

## 5.2 Python engine (`python/spotforecast`)

| Module | Responsibility |
|---|---|
| `config.py` | settings, weather points & weights, dataset ids, EIC codes; secrets only from env vars |
| `timeutils.py` | UTC/Helsinki conversion, DST-safe delivery days, cleaning (dedupe, step-expansion, gap reporting) |
| `calendar_fi.py` | computed FI/SE/NO holidays, bridge days, Christmas period, July shutdown, winter break |
| `sources/http.py` | HTTPS-only client, retries/back-off, per-host throttling, disk cache, secret redaction |
| `sources/prices.py` | Elering → ENTSO-E → porssisahko.net → (legacy) fallback chain, VAT removal |
| `sources/fingrid.py` | Fingrid client, dataset-name verification, paging |
| `sources/openmeteo.py` | live forecast, previous-runs vintages, spatial weighting |
| `sources/entsoe.py` | XML parsing (A03 curves, PT15M/PT60M), A44/A65/A69/A61, A77/A80 ZIP outage parsing, issue-time outage knowledge |
| `sources/nve.py`, `sources/manual.py` | reservoir anomaly; optional manual gas/CO₂ CSV |
| `world.py` | `World` data container shared by live and synthetic data |
| `assemble.py` | builds a `World` from live sources with per-source status |
| `synthetic.py` | structural simulator for offline verification (never presented as market data) |
| `features.py` | vintage-aware feature matrix per issue configuration and lead; feature groups |
| `models.py` | baselines, legacy RLM, ridge, random forest, HistGradientBoosting (LightGBM-style), ensembles, physically-informed `FeaturePrep` |
| `backtest.py` | rolling-origin walk-forward |
| `intervals.py` | rolling normalised Mondrian conformal intervals; confidence labels |
| `regimes.py` | normal / elevated / exceptional classification from issue-time data |
| `quarter.py` | 15-minute shape learning and expansion |
| `validation.py` | full protocol: selection → final test → intervals → 15-min → importance (permutation, ablation, seasonal, interactions, holidays) → pre-auction official-forecast value → extended horizon |
| `explain.py` | per-forecast sensitivities, validated groups only |
| `publish.py` | operational forecast → `forecast.json`, archive-based realised performance, CSV |
| `ev.py` | charging-plan interface (`PriceSeries` → `ChargingPlan`) |
| `__main__.py` | CLI |
| `desktop_app.py` | Tkinter viewer replacing the original GUI |
| `sarimax_model.py` | optional SARIMAX benchmark (statsmodels) |

### Issue configurations
* `pre_auction` – issued 12:30 Helsinki, prices known through D, forecasts D+1…D+3; D+1 can use Fingrid's D-1 official forecasts.
* `post_publication` – issued 15:00, prices known through D+1, forecasts D+2…D+4 (the main use case: everything the app shows beyond published prices).
* `live` – built at run time from the actual clock and the last complete published day.

*Lead L* always means "delivery day = last published day + L".

### forecast.json (schema_version 1)
```
{ schema_version, model_version, model, issued_at_utc, last_published_day, unit, interval_level,
  synthetic, reliability: "normal"|"reduced", reliability_notes[], data_status[], feature_groups{lead:[...]},
  actuals[{start,end,price}], points[{start,end,p50,lo,hi,lead_day,regime,confidence}],
  explanations[{lead_day,date,validated,factors[{key,label_fi,effect_eur_mwh,detail_fi}]}],
  validation{performance[{lead_day,mae,rmse,bias,r2,coverage,n}], interval_method, final_model, periods, synthetic},
  performance_recent{n, by_lead[...], history[{date,forecast_mean,actual_mean}]} }
```
All prices EUR/MWh, VAT 0, 15-min periods, UTC ISO-8601.

### Adding a feature
1. Add the column in `features.build_features` using only issue-time information.
2. Add it to a group in `FEATURE_GROUPS` (or a new group).
3. Run `python -m spotforecast validate --data live` – the ablation table tells whether it helps; it
   will only appear in app explanations when its CI is above zero.

## 5.3 Android app (`android/`)

Kotlin 2.0, Jetpack Compose (Material 3), minSdk 26, targetSdk 35.

| Package | Content |
|---|---|
| `data` | `Api` (OkHttp, retries, HTTPS only), DTOs (`ForecastDoc`), `Repository` (fetch → cache → merge → `StateFlow`), `SettingsRepo` (DataStore), `FileCache`, `DiagLog` |
| `domain` | `Merge` (published prices replace forecasts; hourly→15 min), `Periods` (daily averages with 23/24/25-h days, cheapest/most expensive contiguous windows), `ConsumerPrice` (spot vs consumer estimate), `ChargingPlanner` interface + greedy implementation |
| `work` | `UpdateWorker` – hourly WorkManager job with network constraint and retry |
| `ui` | screens *Etusivu, Kaavio, Selitys, Tarkkuus, Asetukset*; `PriceChart` (Canvas, pinch-zoom, pan, tap) |

Colours are semantic and fixed: published = blue solid, forecast = orange dashed + shaded interval.

## 5.4 Testing
* Python: `cd python && python -m unittest discover -s tests -v` (21 tests: DST, de-duplication,
  gap handling, negative prices, VAT, holiday calendar, ENTSO-E parsing incl. A03 and outage ZIPs,
  source fallback and failure, HTTPS enforcement, conformal coverage, charging planner, no-leakage
  of future prices/outages/official forecasts, DST 25-hour forecast day, reduced reliability on
  source failure, extremes kept).
* Android: `gradle testDebugUnitTest` (domain tests: merge priority, hourly expansion, DST day
  lengths, VAT/consumer price, gap-aware windows, charging planner, JSON parsing).
