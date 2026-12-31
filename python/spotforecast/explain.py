"""Forecast explanations restricted to VALIDATED drivers.

For each delivery day the effect of a feature group is the change in the model's prediction when
the group's inputs are replaced by their typical values (training medians for the same local hour)
– a one-at-a-time sensitivity of the fitted model.  Only groups whose ablation importance was
significantly positive (95 % CI of ΔMAE above zero) for that lead are shown, so the app never
presents an unsupported driver.  Effects are model sensitivities, not causal estimates."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .features import FEATURE_GROUPS

LABELS_FI = {
    "wind": "Tuulivoimaennuste", "wind_official": "Fingridin tuulivoimaennuste",
    "temperature": "Lämpötila ja lämmitystarve", "demand_official": "Kulutusennuste",
    "nuclear": "Ydinvoiman käytettävyys", "transmission": "Siirtoyhteyksien kapasiteetti",
    "holidays": "Pyhäpäivät", "special_periods": "Loma- ja seisokkikaudet",
    "calendar": "Vuorokauden- ja viikonaika", "price_lags": "Viimeisimmät julkaistut hinnat",
    "neighbours": "Naapurialueiden hinnat", "hydro": "Pohjoismainen vesitilanne", "fuels": "Polttoaineiden hinnat",
    "solar": "Aurinkovoimaennuste", "solar_official": "Fingridin aurinkovoimaennuste",
    "neighbour_holidays": "Naapurimaiden pyhäpäivät",
}


def _detail(g: str, Xd: pd.DataFrame, ref: pd.DataFrame) -> str:
    try:
        if g == "wind":
            return f"tuulen nopeus 100 m: {Xd['wind100_w'].mean():.1f} m/s (tavanomainen {ref['wind100_w'].median():.1f} m/s)"
        if g == "temperature":
            if "delivery_date" in Xd and "delivery_date" in ref:
                month = int(np.asarray(Xd["delivery_date"])[0].month)
                season_months = {12: (11, 12, 1), 1: (11, 12, 1), 2: (11, 12, 1),
                                 3: (2, 3, 4), 4: (2, 3, 4), 5: (2, 3, 4),
                                 6: (5, 6, 7), 7: (5, 6, 7), 8: (5, 6, 7),
                                 9: (8, 9, 10), 10: (8, 9, 10), 11: (8, 9, 10)}
                months = season_months[month]
                seasonal = ref[ref["delivery_date"].apply(lambda d: d.month in months)]
            else:
                seasonal = ref
            typical = seasonal["temp_w"].median() if len(seasonal) else ref["temp_w"].median()
            return f"keskilämpötila {Xd['temp_w'].mean():.1f} °C (tavanomainen samaan vuodenaikaan {typical:.1f} °C)"
        if g == "nuclear":
            current = Xd['nuc_unavail'].median()
            typical = ref['nuc_unavail'].median() if 'nuc_unavail' in ref else 0.0
            return f"ydinvoiman vajaus {current:.0f} MW (tavanomainen {typical:.0f} MW)"
        if g == "transmission":
            return f"tuontikapasiteetti {Xd['imp_cap'].mean():.0f} MW (ilmoitettu vajaus {Xd['imp_reduction'].max():.0f} MW)"
        if g == "holidays":
            names = [c[4:] for c in FEATURE_GROUPS["holidays"] if c.startswith("hol_") and c != "hol_any" and Xd[c].max() == 1]
            return "pyhä: " + ", ".join(names) if names else "ei pyhäpäivää"
        if g == "price_lags":
            return f"viimeisimmän julkaistun päivän keskihinta {Xd['mean_d0'].mean() / 10:.2f} c/kWh"
        if g == "hydro":
            return f"Norjan altaiden täyttöaste {Xd['hydro_anom'].mean():+.1f} %-yks. mediaanista"
        if g == "wind_official":
            return f"Fingridin ennuste keskimäärin {Xd['wind_fc'].mean():.0f} MW"
        if g == "demand_official":
            return f"kulutusennuste keskimäärin {Xd['cons_fc'].mean():.0f} MW"
    except Exception:  # noqa: BLE001 – detail text is optional
        return ""
    return ""


def explain(model, Xtrain: pd.DataFrame, Xday: pd.DataFrame, groups: list[str], top: int = 5) -> list[dict]:
    base = model.predict(Xday)
    hours = Xday["hour"].to_numpy()
    out = []
    for g in groups:
        cols = [c for c in FEATURE_GROUPS.get(g, []) if c in Xday and c not in ("hour", "dow", "wind_cap", "solar_cap")]
        if not cols:
            continue
        Xr = Xday.copy()
        med = Xtrain.groupby("hour")[cols].median()
        for c in cols:
            Xr[c] = med[c].reindex(hours).to_numpy()
        eff = float(np.mean(base - model.predict(Xr)))
        out.append({"key": g, "label_fi": LABELS_FI.get(g, g), "effect_eur_mwh": round(eff, 2),
                    "detail_fi": _detail(g, Xday, Xtrain)})
    out = [o for o in out if abs(o["effect_eur_mwh"]) >= 0.5]   # suppress negligible effects
    out.sort(key=lambda d: -abs(d["effect_eur_mwh"]))
    return out[:top]


def remove_unstable_nuclear(explanations: list[dict]) -> list[dict]:
    nuclear = []
    for item in explanations:
        for factor in item.get("factors", []):
            if factor["key"] == "nuclear":
                nuclear.append(float(factor["effect_eur_mwh"]))
    if nuclear:
        unstable = len(nuclear) < 2 or (min(nuclear) * max(nuclear) < 0) or (
            max(nuclear) - min(nuclear) > 0.5)
        if unstable:
            for item in explanations:
                item["factors"] = [f for f in item.get("factors", []) if f["key"] != "nuclear"]
    return explanations
