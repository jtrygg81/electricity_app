# 4. Forecasting variables and variable importance

## 4.1 Candidate variables (research) and how v2 represents them

| Category | Variable | Source (live) | Representation in v2 (issue-time information only) | Expected mechanism | Vintage-correct history? |
|---|---|---|---|---|---|
| Demand | Official consumption forecast | Fingrid 165 (D-1), 166 (72 h) | `cons_fc` (group *demand_official*) | residual load | 165: D+1 pre-auction only |
| Demand | Temperature / heating demand | Open-Meteo, 9 demand-weighted points | `temp_w`, `hdd` (*temperature*) + learned demand model → `demand_proxy` | electric heating ≈ strongest winter load driver | yes (Previous Runs, 2024→) |
| Demand | Weekday/weekend, hour | calendar | `hour`, `dow`, `sin/cos` (*calendar*) | daily/weekly load profile | n/a |
| Demand | Public holidays (11 FI categories), bridge days, Christmas–Epiphany period | computed | one indicator per category (*holidays*) | industry/service load drops; *not assumed equal* | n/a |
| Demand | July industrial shutdown, school winter break | computed | *special_periods* (tested hypotheses) | forest-industry summer stops | n/a |
| Demand | Swedish/Norwegian holidays | computed | *neighbour_holidays* | Nordic demand & flows | n/a |
| Wind | Hub-height wind over wind fleet | Open-Meteo 100 m, capacity-weighted | `wind100_w` → learned power curve × capacity → `wind_mw_wx` (*wind*) | merit order: high wind → low/negative prices | yes |
| Wind | Official wind generation forecast (MW) | Fingrid 245/246 | `wind_fc` (*wind_official*) | better than single-point wind speed | 246: D+1 pre-auction only |
| Wind | Installed capacity | Fingrid 268 | `wind_cap` | scales the power curve over time | yes |
| Solar | Radiation, solar forecast | Open-Meteo, Fingrid 248 | `rad_w`, `solar_fc` (*solar*, *solar_official*) | spring/summer midday price dip | radiation: yes |
| Nuclear | Unavailable capacity OL1/2/3, LO1/2 | ENTSO-E A77/A80 (UMM) | `nuc_unavail` = MW announced before issue; unplanned outages last until announced end (*nuclear*) | loss of 0.5–1.6 GW baseload | approx. (latest revision only) |
| Transmission | Import/export capacity SE1 (incl. Aurora Line from 13 Nov 2025), SE3 (Fenno-Skan), EE (EstLink) | ENTSO-E A61; nominal schedule fallback | `imp_cap`, `exp_cap`, `imp_reduction` (*transmission*) | binding import capacity → decoupling & spikes; binding export → negative prices | A61: D-1 only |
| Derived | Residual load, import tightness, export pressure | computed in `FeaturePrep` from available groups | `res_load`, `tightness`, `export_pressure` | merit-order state; captures interactions (low wind × high demand × outages × capacity) | inherits |
| Prices | Last published day profile, last week, 7-day mean/std/min/max, seasonal average | Elering | *price_lags* | level persistence | yes |
| Neighbours | SE1, SE3, EE daily means/lags, FI–SE1 spread | ENTSO-E / Elering | *neighbours* | coupling; congestion history | yes |
| Hydro | Norwegian reservoir filling vs 20-y median | NVE (weekly, lagged to publication) | `hydro_anom` (*hydro*) | Nordic price level (slow) | yes |
| Fuels | TTF gas, EUA CO₂ | manual CSV (no licence-clean free API) | `gas` (*fuels*) | marginal thermal cost, Baltic coupling | depends on data |
| Weather (legacy) | single-point Vaasa temperature + 10 m wind | Open-Meteo | `temp_vaasa`, `wind10_vaasa` (*single_point_weather*) – used only by the legacy reference model and tested as an *addition* | – | yes |

Short-term vs long-term hydrology: reservoir anomalies move slowly (weekly data). Over a 1–3 day
horizon their information is mostly already in the latest published prices, so their short-term
predictive value is expected to be small even though they matter for the seasonal price level.
The ablation test quantifies this (see 4.3); the expectation is not assumed.

## 4.2 Methods
* **Ablation** – re-train the selected gradient-boosting model without one group (derived
  merit-order features are recomputed without that group's contribution) and measure ΔMAE on the
  untouched test period, 95 % CI from a bootstrap over delivery days.
* **Permutation** – permute a group's columns jointly in the test rows of each walk-forward block and
  measure ΔMAE of the fitted model (no re-training; captures reliance, not necessarily value).
* **Seasonal and lead breakdown**, **conditional ablation** (interaction evidence: e.g. value of wind
  information in high- vs low-demand hours; nuclear information when import capacity is reduced),
  **holiday categories** (MAE on those days with/without holiday features, with day counts).
* **Pre-auction official-forecast test** – with/without Fingrid's D-1 forecasts at D+1.
* SHAP was not used (package unavailable); permutation + ablation provide model-agnostic evidence.

Groups are reported as *improves* (CI entirely > 0), *n.s.* (CI includes 0), or *harms* (CI < 0 → noise).
Only *improves* groups are used for explanations in the app.

## 4.3 Results
See the generated tables in `03_VALIDATION_REPORT.md` (sections *Group ablation*, *Group permutation*,
*Ablation by season*, *Interactions*, *Holiday categories*, *Pre-auction D+1*).  The interpretation
below refers to the synthetic verification run.


### 4.3.1 Which variables improve forecasts (ablation, ΔMAE c/kWh when removed; * = 95 % CI above zero)

| Group | D+2 | D+3 | D+4 | Verdict (synthetic) |
|---|---|---|---|---|
| Wind (100 m wind → learned power curve) | 1.21* | 1.66* | 1.79* | dominant driver at every lead |
| Temperature / heating demand | 0.37* | 0.59* | 0.49* | strong |
| Nuclear unavailability (issue-time messages) | 0.22* | 0.41* | 0.71* | strong, grows with lead (planned outages are known days ahead while price lags lose information) |
| Transmission capacity | 0.10 | 0.32* | 0.43* | significant from D+3 |
| Calendar (hour, weekday, season) | 0.23* | 0.29* | 0.25* | significant |
| Nordic hydro (reservoir anomaly) | 0.01 | 0.06* | 0.08* | small, only at longer leads – consistent with slow, level-type influence |
| Price lags | 0.01 | 0.09* | 0.05 | mostly redundant once fundamentals are present |
| Neighbouring prices (SE1/SE3/EE) | 0.03* | −0.01 | 0.02 | marginal |
| Public holidays (11 categories + bridge + Christmas period) | 0.01 | 0.04 | 0.02 | not significant (see 4.3.3) |
| Special periods (July shutdown, winter break) | 0.01 | −0.02 | −0.02 | not significant |
| Neighbour holidays (SE/NO) | 0.01 | 0.02 | 0.00 | not significant |
| Solar | 0.01 | 0.03 | 0.03 | not significant (winter-heavy test set; small fleet) |
| Fuels (gas) | 0.03 | 0.03 | 0.03 | not significant – gas works through neighbour price levels already in lags |
| *Single-point Vaasa weather (original inputs), added on top* | −0.01 | −0.02 | −0.03 | adds nothing; slight noise → excluded |
| Official D-1 forecasts (pre-auction D+1 only) | 0.25* | – | – | significant where vintage-correct data exists |

Permutation importance gives the same ranking (wind ≫ calendar > temperature > nuclear > price lags
> hydro/solar/transmission > others), see §3.4.  The simulator's built-in drivers (wind, demand,
nuclear, interconnectors, hydro level) are all recovered; gas and holidays, which the simulator
also contains, are **not** detected as significant – a useful warning about statistical power.

### 4.3.2 Interactions (value of a group under specific conditions, D+2, ΔMAE c/kWh)

| Condition (issue-time) | Wind | Temperature | Nuclear | Transmission |
|---|---|---|---|---|
| low demand (lowest quartile) | 0.72 | 0.29 | 0.09 | −0.02 |
| high demand (top quartile) | 2.05 | 0.66 | 0.34 | 0.21 |
| low wind (lowest quintile) | 1.39 | 0.73 | 0.44 | 0.50 |
| nuclear outage ≥ 1 000 MW announced | 2.06 | 0.81 | 0.99 | 0.48 |
| import capacity reduced | 2.09 | 0.97 | 0.52 | 0.03 |
| tight system (top decile of import tightness) | 2.16 | 1.44 | 1.14 | 1.00 |
| strong export pressure (negative-price risk) | 2.65 | 0.19 | 0.15 | −0.13 |
| very cold (≤ −10 °C) | 1.93 | 0.65 | 0.19 | 0.02 |

Interpretation: information matters most when the system is tight. Nuclear information is worth ten
times more during outages and in tight hours than in low-demand hours; transmission information is
worth ~1 c/kWh in tight hours and nothing when the link would not be congested (exactly the
prompt's example – an outage on a non-binding link has little price effect).  Wind information is
most valuable under export pressure (negative-price risk) and high demand.

### 4.3.3 Holidays – honest negative result
Holiday categories each occur only 1–6 days in the two-year test period. MAE on those days with vs
without holiday features: Christmas 1.02 vs 1.42, May Day 3.37 vs 5.21, Easter 2.45 vs 2.82,
Ascension 0.86 vs 1.07, but bridge days 1.86 vs 1.72 and Independence Day 1.82 vs 1.71. The pooled
group effect is not significant. Recommendation for the real-data run: keep the categories (they cost
nothing in a tree model and help on the largest holidays) but judge them on ≥ 3 years and with a
pooled "major holiday" test; do not present holiday explanations in the app unless the CI excludes zero
(this rule is enforced automatically).

### 4.3.4 Seasons (D+2, ΔMAE c/kWh; full table in §3.4)

| Group | Winter | Spring | Summer | Autumn |
|---|---|---|---|---|
| Wind | 1.24 | 1.98 | 0.60 | 1.01 |
| Temperature | 0.28 | 0.78 | 0.24 | 0.15 |
| Nuclear | 0.05 | 0.67 | 0.12 | 0.01 |
| Transmission | 0.06 | 0.35 | −0.01 | 0.00 |
| Solar | 0.02 | −0.03 | 0.02 | 0.03 |
| Hydro | 0.04 | −0.02 | 0.03 | 0.01 |

Nuclear and transmission information is concentrated in spring, when the simulated annual
maintenance outages (OL1/OL2/OL3) and tight hours coincide; temperature matters most in spring, when
a cold spell can make the system tight while nuclear units are in maintenance – not in mid-winter,
when the price level is already captured by other inputs. Solar shows no significant value in any
season. These are properties of the simulator; the real-data run will produce the actual pattern.

### 4.3.5 Consequences for the operational model
* All groups stay available to the model (weights are learned, not fixed); only groups with
  significant ablation value are used for user-facing explanations, per lead.
* Single-point weather (the original inputs) is removed.
* Fingrid's official forecasts are used where vintage-correct evaluation shows value (pre-auction
  D+1) and archived for later evaluation at longer leads.
