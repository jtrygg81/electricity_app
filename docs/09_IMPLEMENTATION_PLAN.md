# 9. Prioritised implementation plan (as executed) and next steps

| Priority | Item | Status |
|---|---|---|
| P0 | Remove TLS bypass and bare excepts; UTC/DST-correct time handling; 15-min support | done, tested |
| P0 | Replace observation-archive "forecasts" with real forecasts; vintage-correct backtest inputs (Open-Meteo Previous Runs) | done (live path not executable offline) |
| P0 | Walk-forward validation with separate selection and final test; baselines; bootstrap CIs | done, run on synthetic data |
| P0 | Published prices replace forecasts; app shows both distinctly | done (engine + app logic; app unit tests written) |
| P1 | Spatial weather, learned wind power curve, residual load / import tightness | done |
| P1 | Nuclear unavailability (ENTSO-E A77/A80) with publication-time knowledge | done (parser tested with fixture) |
| P1 | Conformal intervals by lead & regime; confidence labels from validated widths | done |
| P1 | Group ablation + permutation importance, seasons, leads, interactions, holidays | done (synthetic run) |
| P1 | Android app (Finnish), cache, WorkManager, charts, explanation, performance, settings, consumer-price estimate | done (not compiled here) |
| P1 | Zero-cost hosting (GitHub Actions + Pages), APK CI | done (not executed here) |
| P2 | **Run real-data validation** and replace synthetic figures | **next – requires network** |
| P2 | Archive Fingrid 72 h forecasts (166/245) at every run → vintage history → test their value for D+2/D+3 after ~6 months | archive mechanism in place; evaluation pending data |
| P2 | Interconnector outage messages (ENTSO-E A78) and A61 vintages | planned |
| P3 | Gas/CO₂ inputs (licence-clean source needed; manual CSV supported) | optional |
| P3 | EV charging planner UI on top of `ChargingPlanner` | interface ready |
| P3 | SARIMAX benchmark run (needs statsmodels) | code ready, not executed |

Acceptance criteria that can only be confirmed with real data (measurable out-of-sample improvement
over the original model and baselines, interval calibration, variable importance) are produced
automatically by `validate --data live`. The rule "if a more complex model does not beat simpler
alternatives, keep the simpler one" is implemented in the selection step: the model with the
lowest selection-period MAE wins, and all baselines are reported in the final comparison with
bootstrap confidence intervals.
