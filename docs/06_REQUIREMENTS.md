# 6. Requirements and dependencies

## Python engine
| Package | Minimum | Tested in build environment | Purpose |
|---|---|---|---|
| Python | 3.11 | 3.12.16 | |
| numpy | 2.0 | 2.5.4 | arrays |
| pandas | 2.2 | 3.1.0 | time series |
| scikit-learn | 1.5 | 1.9.1 | Ridge, Huber, RandomForest, HistGradientBoosting, isotonic |
| scipy | 1.13 | 1.18.1 | (via scikit-learn) |
| requests | 2.31 | installed | HTTP |
| matplotlib | 3.8 | installed | figures, desktop viewer |
| statsmodels (optional) | 0.14 | **not installed – SARIMAX not executed** | SARIMAX benchmark |
| tkinter (optional) | – | **not available – desktop viewer not executed** | desktop viewer |

Install: `pip install -r python/requirements.txt` (or `pip install -e python`).

Accounts (optional, free): Fingrid Open Data API key (`FINGRID_API_KEY`), ENTSO-E security token
(`ENTSOE_TOKEN`).  Without them the engine runs on Elering + Open-Meteo + NVE and drops the affected
feature groups (reported as reduced information in `data_status`).

## Android
| Component | Version |
|---|---|
| JDK | 17 |
| Gradle | 8.11.1 |
| Android Gradle Plugin | 8.7.3 |
| Kotlin | 2.0.21 (+ Compose compiler plugin, serialization plugin) |
| compileSdk / targetSdk / minSdk | 35 / 35 / 26 (Android 8.0+) |
| Compose BOM | 2024.12.01 |
| AndroidX | core-ktx 1.15.0, activity-compose 1.9.3, lifecycle 2.8.7, work 2.10.0, datastore 1.1.1, navigation-compose 2.8.5 |
| Other | OkHttp 4.12.0, kotlinx-serialization-json 1.7.3, coroutines 1.9.0 |

Permissions: INTERNET, ACCESS_NETWORK_STATE.  Cleartext traffic disabled.

## Hosting
GitHub repository with Actions and Pages enabled (free tier).  Alternative: any machine with cron
running `python -m spotforecast forecast --out /var/www/forecast.json` behind HTTPS.
