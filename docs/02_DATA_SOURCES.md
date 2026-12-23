# 2. Data-source research report

**Verification status – read first.**  The build environment had *no outbound network access*
(DNS resolution failed for every host), so no live API call could be executed from it.  Each source
was therefore verified at the level stated in the column *Verified*:

* **D** – official documentation/dataset page read during this work (December 2026)
* **S** – a real response sample from the endpoint was observed (search-engine copy of the live URL)
* **2** – confirmed only from secondary sources (client libraries, third-party documentation)
* **K** – prior knowledge, not re-checked in this session

Run `python -m spotforecast check-sources` on a networked machine (or the GitHub Actions workflow)
to confirm every endpoint is operational before relying on it.  The engine also checks Fingrid
dataset ids against their names at runtime and refuses mismatches.

## 2.1 Summary and decision

| Priority | Source | Role in v2 | Key | Verified |
|---|---|---|---|---|
| 1 | Elering dashboard API | FI (+EE, LV, LT) day-ahead prices, history & live – primary price source, also in app | none | D/2 |
| 1 | Open-Meteo Forecast + **Previous Runs** API | live weather forecasts + vintage-correct historical forecasts (from Jan 2024) | none | D |
| 1 | Fingrid Open Data | wind/solar/consumption forecasts, actual wind & consumption, wind capacity | free key | D |
| 2 | ENTSO-E Transparency | SE1/SE3/NO prices, nuclear unavailability (A77/A80), transfer capacities (A61), load/RES forecasts | free token | D/2 |
| 2 | NVE Magasinstatistikk | Norwegian reservoir filling vs 20-y median (weekly) | none | D |
| 3 | api.porssisahko.net v2 | fallback price source (48 h, VAT-incl.) – server & app | none | D/S |
| 3 | sahkonhintatanaan.fi | original app's source; last-resort fallback only (VAT treatment undocumented) | none | K |
| – | Nord Pool data portal/API | not used: automated access is a paid licence; same SDAC prices are free via ENTSO-E/Elering | paid | D |
| – | Meteostat | removed: observation archive, cannot supply forecasts | none | K |
| opt. | FMI open data (WFS) | alternative Finnish weather forecasts (HARMONIE) – not needed while Open-Meteo provides vintages | none | K |
| opt. | Svenska kraftnät Data Service / Mimer | Swedish market/ancillary data; overlaps ENTSO-E | none | D |
| opt. | Statnett driftsdata | Nordic flows/production snapshot; no vintage history useful for backtests | none | 2 |

## 2.2 Source details (13 attributes)

### Fingrid Open Data
1. **Provider:** Fingrid Oyj (Finnish TSO). 2. **Endpoint:** `https://data.fingrid.fi/api/datasets/{id}/data` (+ `/api/datasets/{id}` metadata); key in header `x-api-key`.
3. **Variables (ids used):** 165 consumption forecast published D-1 12:00 EET, 24 h, 15 min; 166 consumption forecast 72 h updated every 15 min; 245 wind generation forecast 72 h updated every 15 min (hourly before 31.5.2023); 246 wind forecast updated once a day (36 h) – *id runtime-checked*; 248 solar forecast – *runtime-checked*; 268 wind capacity used in Fingrid's forecast (updated ~weekly, retroactively); 75 wind production; 124 consumption; 188 nuclear production; 142 planned SE1→FI day-ahead capacity (**ended 29.10.2024**); 38 intraday capacity SE1→FI (after day-ahead, not useful as a predictor).
4. **Coverage:** Finland. 5. **History:** most series from 2014–2016. 6. **Horizon:** up to 72 h (166/245), 24–36 h (165/246).
7. **Resolution:** 15 min (earlier 5 min / 1 h). 8. **Updates:** 15 min / daily per dataset.
9. **Auth:** free registration, API key; limits 10 000 requests/24 h and one request per 2 s per key.
10. **Licence:** CC BY 4.0 (commercial use allowed with attribution); Datahub-sourced sets may differ.
11. **Reliability/limits:** Fingrid asks clients to handle downtime defensively. **Critical:** the 15-min-updated forecasts keep only the *latest* vintage – their history is close to a nowcast and must not be used to backtest 24–72 h forecasts.
12. **Usefulness:** high for D+1 (official wind/consumption forecasts are the best available inputs).
13. **Historical forecasts for backtesting:** only the once-a-day datasets (165, 246) are vintage-correct, and only for a forecast issued after ~12:00 EET and before the ~14:00 price publication (the *pre-auction* configuration). v2's scheduled job archives every Fingrid forecast it downloads to build a true vintage archive going forward.

### ENTSO-E Transparency Platform
1. ENTSO-E. 2. `https://web-api.tp.entsoe.eu/api?securityToken=…&documentType=…` – A44 day-ahead prices (in/out_Domain = zone EIC), A65/A01 load forecast, A69/A01 wind & solar forecast, A61 forecasted transfer capacity, A77/A80 production/generation unit unavailability (ZIP), A78 transmission unavailability, A11 physical flows.
3. Prices, load, generation, outages, capacities. 4. Pan-European incl. FI, SE1–4, NO1–5, EE, LV, LT. 5. 2015→. 6. Day-ahead for forecasts; outage messages months ahead (planned). 7. 15/60 min. 8. Per publication.
9. Free token by e-mail request (transparency@entsoe.eu, subject "Restful API access"); passed **in the URL** → must stay server-side. Documented rate limit 400 requests/min.
10. Re-use terms differ by dataset (some CC BY 4.0, some owner-agreement).
11. XML; curve type A03 omits repeated values (handled); some zones return duplicate series (handled); "No matching data" acknowledgement documents; later corrections of published values occur.
12. High (neighbour prices, nuclear and interconnector outages).
13. Outage messages carry `createdDateTime` and revisions → issue-time knowledge can be approximated (the API returns the latest revision only – documented conservative approximation in `entsoe.unavailable_mw_at_issue`).

### Nord Pool
Day-ahead prices for FI and neighbours are the SDAC results; automated API access to Nord Pool data is a **paid** subscription (Nord Pool 2026 fee schedule: e.g. Day-Ahead Nordic & Baltics region 4 100 EUR/year; redistribution licences extra).  An unauthenticated data-portal endpoint exists but its terms do not grant application use.  **Decision:** not used; identical zone prices are obtained free from ENTSO-E / Elering.

### Elering dashboard API (primary price source)
1. Elering AS (Estonian TSO). 2. `https://dashboard.elering.ee/api/nps/price?start=…Z&end=…Z` (also `/nps/price/{country}/current`). 3. Day-ahead prices for `ee`, `fi`, `lv`, `lt` in EUR/MWh (VAT 0), Unix-second timestamps; also Estonian system balance, transmission capacities, urgent market messages.
4. Baltics + Finland. 5. Multi-year. 6. Day-ahead (published after the auction). 7. 15 min since 1 Oct 2025 (hourly before). 8. Daily.
9. No key; no published rate limit; one request may span at most one year. 10. No explicit licence found – credit Elering; check before commercial republication. 11. No SLA. 12. High (prices are the target and the main lag features). 13. Prices are final – no vintage issue.

### api.porssisahko.net v2 (fallback)
`/v2/latest-prices.json` (48 h, 192 × 15 min) and `/v2/price.json?date=<UTC ISO>`; **c/kWh including the VAT valid on that day**; data since 2020-12-31; no key.  A real response (15-min, prices for 21–22 Dec 2026) was observed.  VAT is removed in v2 (24 % / 10 % / 24 % / 25.5 % history); handling of VAT on negative prices is not documented by the provider (negative values passed through unchanged and flagged).

### Finnish Meteorological Institute (FMI) open data
WFS at `opendata.fmi.fi/wfs`, stored queries for observations and HARMONIE/MEPS forecasts (~2.5 km, ≈66 h), keyless, CC BY 4.0 (K).  Historical *forecast runs* are not offered as a convenient time series; Open-Meteo's Previous Runs API gives vintage-correct histories directly, so FMI is documented as an alternative live source, not integrated.

### Open-Meteo (primary weather source)
1. Open-Meteo.com (aggregates ECMWF, DWD, MET Norway, …). 2. Forecast `https://api.open-meteo.com/v1/forecast`; **Previous Runs** `https://previous-runs-api.open-meteo.com/v1/forecast` (variables with suffix `_previous_dayN`, N = 1…7, i.e. the value predicted N × 24 h before valid time); Historical Forecast `…/historical-forecast-api` (from 2022, first hours of each run stitched – *not* a fixed lead); ERA5 archive `archive-api.open-meteo.com/v1/archive` (reanalysis ≈ observations).
3. Temperature, 10/100 m wind, radiation, precipitation, … 4. Global; multiple coordinates per request. 5. Previous Runs: most models from January 2024 (GFS temperature from 2021). 6. Up to 16 days. 7. Hourly (15-min only Central Europe/N. America). 8. Model runs every 1–6 h.
9. No key. 10. Data CC BY 4.0; free tier is **non-commercial**, ≤ 10 000 calls/day (personal use qualifies; commercial use needs a subscription). 11. No SLA on free tier. 12. High.
13. **Yes** – Previous Runs API is what makes unbiased backtests possible; ERA5/observations are used only for description, never as backtest inputs.

### Svenska kraftnät
Data Service (CKAN, `https://data.svk.se/sv/api/3/action/datastore_search?resource_id=…`, no key) – Swedish production/consumption, available transmission capacity, forecasts; SVK states it is not meant as a direct backend for end-user apps. Legacy Mimer API (`mimer.svk.se`) to be replaced. Overlaps ENTSO-E; not integrated in v1.

### Statnett
Operating data (production, consumption, exchange, frequency) – live snapshots, no vintage history for backtests (2). Norway's influence is captured through NVE reservoir statistics and SE/NO prices from ENTSO-E.

### NVE Magasinstatistikk
`https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData` and `…/HentOffentligDataMinMaxMedian` (20-year min/median/max per ISO week); weekly, ~490 reservoirs (~87 TWh), published Wednesdays; no key; NLOD licence.  Feature = Norway-wide filling minus median, lagged to publication.

### Fingrid / ENTSO-E outage information
Fingrid publishes transmission outage plans and urgent market messages (UMM); machine-readable equivalents are ENTSO-E A78 (transmission) and A77/A80 (generation) and Nord Pool's UMM platform. v2 parses A77/A80 (nuclear psrType B14) with publication times; planned interconnector maintenance (A78) is a documented next step – until then, transmission features use nominal/A61 capacities (with Aurora Line from 13 Nov 2025: Fingrid states total northern FI–SE capacity up to 1 900 MW each direction, varying with system state).

## 2.3 Interconnector facts used

| Link | Status | Notes |
|---|---|---|
| SE1–FI AC lines (incl. **Aurora Line**, 400 kV, Pyhänselkä–Messaure) | Aurora commissioned 13 Nov 2025 (Fingrid; CINEA lists 12 Nov) | +≈800 MW SE→FI, +≈900 MW FI→SE; series capacitor completed Dec 2025; capacity varies with grid state |
| Fenno-Skan 1 & 2 (SE3–FI HVDC) | in operation | ≈1 200 MW |
| EstLink 1 & 2 (EE–FI HVDC) | in operation (subject to cable faults) | ≈1 016 MW |
| Russia–FI | no trade since 2022 | excluded |
