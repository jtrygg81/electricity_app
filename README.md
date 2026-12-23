# Pörssisähköennuste 2.0 – Finnish day-ahead price forecasting engine + Android app

This project replaces the original single-file Tkinter/robust-regression application with

* **`python/spotforecast`** – a vintage-aware forecasting engine (data integrations, feature
  engineering, model comparison, walk-forward validation, conformal prediction intervals,
  variable-importance analysis, operational publishing);
* **`android/`** – a native Kotlin/Jetpack Compose app (Finnish UI) that shows published 15-minute
  prices, replaces forecasts with official prices as soon as they are published, and displays
  forecasts with calibrated intervals, explanations and accuracy;
* **`.github/workflows`** – zero-cost automation: scheduled forecasts (GitHub Pages), weekly
  real-data validation, APK build.

> **Status at delivery.** The engine is executed and tested; its validation protocol was run end-to-end
> on a *synthetic* market simulator because the build environment had no internet access. **No real-market
> accuracy figure exists yet** – run `python -m spotforecast validate --data live` (or the `validate`
> workflow) to produce one. The Android project is complete but was not compiled here (no JDK/SDK);
> the `android` workflow builds the APK. See `docs/08_BUILD_AND_APK.md`.

## Documents
| # | Document |
|---|---|
| 1 | `docs/01_ORIGINAL_CODE_REVIEW.md` – technical assessment of the original application |
| 2 | `docs/02_DATA_SOURCES.md` – data-source research (13 attributes per source) |
| 3 | `docs/03_VALIDATION_REPORT.md` – validation protocol and results, historical comparison, intervals, 15-min |
| 4 | `docs/04_VARIABLES_AND_IMPORTANCE.md` – forecasting variables, importance analysis, interactions, holidays |
| 5 | `docs/05_ARCHITECTURE_AND_DEVELOPER_GUIDE.md` – architecture decision, modules, schema, testing |
| 6 | `docs/06_REQUIREMENTS.md` – dependencies |
| 7 | `docs/07_ASENNUS_JA_KAYTTOOHJE.md` – installation & user guide (Finnish) |
| 8 | `docs/08_BUILD_AND_APK.md` – build instructions, what is verified and what is not |
| 9 | `docs/09_IMPLEMENTATION_PLAN.md` – prioritised plan and next steps |

## Quick start
```bash
cd python
python -m pip install -r requirements.txt
python -m unittest discover -s tests            # 21 tests
python -m spotforecast check-sources            # verify APIs from your network
python -m spotforecast validate --data live --out ../site/validation
python -m spotforecast forecast --out ../site/forecast.json --results ../site/validation --archive ../site/archive
python -m spotforecast demo --out demo/forecast.json   # offline end-to-end run on synthetic data
```

Data attribution: Fingrid Open Data (CC BY 4.0), Open-Meteo (CC BY 4.0), ENTSO-E Transparency
Platform, Elering, NVE (NLOD), porssisahko.net.
