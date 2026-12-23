"""Synthetic Finnish-market world for pipeline verification and method validation.

THIS IS NOT MARKET DATA.  It is a structural simulator with known ground truth, used to
(1) exercise the entire pipeline offline and (2) check that the validation / importance
methodology recovers known drivers.  No performance figure obtained on it may be presented
as real-world forecasting accuracy.

Mechanisms (stylised, parameters chosen to give plausible magnitudes):
* temperature with seasonal cycle + synoptic AR anomalies; demand = f(heating, calendar, holidays)
* wind capacity growth, AR capacity factor; solar with daylight & season
* nuclear units with planned annual outages (announced months ahead) and random trips
  (announced at start, uncertain restoration)
* import/export capacity with planned maintenance and random interconnector faults; extra
  SE1→FI capacity from mid-November 2025 (Aurora Line commissioning)
* Nordic hydro anomaly and gas price drive the neighbouring price level
* FI price from a merit-order mapping of import utilisation: coupling with SE1 when unconstrained,
  scarcity pricing when import capacity binds, collapse to ~0/negative when export binds
* 15-minute market from 2025-10-01 with intra-hour shape
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .calendar_fi import daily_calendar
from .timeutils import HEL
from .world import MAX_VINTAGE, World

NUC = {"OL1": 890, "OL2": 890, "OL3": 1600, "LO1": 507, "LO2": 507}


def _ar1(rng, n, rho, sigma):
    e = rng.normal(0, sigma * np.sqrt(1 - rho ** 2), n)
    x = np.empty(n)
    x[0] = rng.normal(0, sigma)
    for i in range(1, n):
        x[i] = rho * x[i - 1] + e[i]
    return x


def generate(start="2023-01-01", end="2026-12-21", seed=7) -> World:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(pd.Timestamp(start, tz=HEL).tz_convert("UTC"),
                        pd.Timestamp(end, tz=HEL).tz_convert("UTC"), freq="h", inclusive="left")
    n = len(idx)
    loc = idx.tz_convert(HEL)
    hod = loc.hour.to_numpy()
    doy = loc.day_of_year.to_numpy()
    dow = loc.day_of_week.to_numpy()
    years = (idx - idx[0]).total_seconds().to_numpy() / (365.25 * 86400)
    dates = np.asarray(loc.date)
    cal = daily_calendar(dates)
    calr = cal.loc[list(dates)].reset_index(drop=True)

    # --- weather -----------------------------------------------------------------------
    seas = -np.cos(2 * np.pi * (doy - 20) / 365.25)          # -1 mid-Jan, +1 mid-Jul
    temp_mean = 5.5 + 11.5 * seas + 2.5 * np.sin(2 * np.pi * (hod - 9) / 24) * (0.5 + 0.5 * (seas + 1) / 2)
    syn = _ar1(rng, n, 0.985, 5.0 - 1.5 * 0)                  # synoptic anomaly
    temp_w = temp_mean + syn
    temp_vaasa = temp_w - 0.8 + _ar1(rng, n, 0.95, 1.6)       # single point: partially correlated
    wlat = _ar1(rng, n, 0.975, 1.0)
    wind100_w = np.clip(7.2 + 1.2 * (-seas) + 3.0 * wlat, 0.3, None)   # m/s, windier in winter
    wind10_vaasa = np.clip(0.62 * wind100_w + _ar1(rng, n, 0.9, 1.3), 0, None)  # 10 m, local noise
    daylight = np.clip(np.sin(np.pi * (hod - (12 - (6 + 6 * (seas + 1) / 2))) / (12 + 12 * (seas + 1) / 2 * 0.8)), 0, None)
    cloud = 1 / (1 + np.exp(-_ar1(rng, n, 0.93, 1.3)))
    rad_w = 700 * daylight * (0.35 + 0.65 * (seas + 1) / 2) * (1 - 0.75 * cloud)

    # --- supply & demand ---------------------------------------------------------------
    wind_cap = 5600 + 1300 * years                           # MW
    solar_cap = 500 + 380 * years
    cf_true = np.clip(1 / (1 + np.exp(-(wind100_w - 8.2) / 1.6)) * 0.93 + _ar1(rng, n, 0.8, 0.03), 0, 0.97)
    wind_mw = cf_true * wind_cap
    solar_mw = np.clip(rad_w / 1000 * 0.85 * solar_cap, 0, None)
    hdd = np.clip(16 - temp_w, 0, None)
    daily_shape = np.array([0.90, 0.88, 0.87, 0.87, 0.89, 0.93, 0.99, 1.04, 1.06, 1.06, 1.05, 1.04,
                            1.03, 1.03, 1.03, 1.04, 1.06, 1.08, 1.08, 1.06, 1.03, 0.99, 0.95, 0.92])
    weekend = (dow >= 5)
    hol = calr["hol_any"].to_numpy().astype(bool)
    xmas = calr["hol_christmas"].to_numpy().astype(bool)
    mids = calr["hol_midsummer"].to_numpy().astype(bool)
    bridge = calr["bridge_day"].to_numpy().astype(bool)
    shutdown = calr["summer_shutdown"].to_numpy().astype(bool)
    xper = calr["xmas_period"].to_numpy().astype(bool)
    base = 8300 + 170 * hdd + 0 * years
    cal_factor = 1 - 0.06 * weekend - 0.07 * (hol & ~weekend) - 0.06 * xmas - 0.05 * mids \
        - 0.035 * bridge - 0.045 * shutdown - 0.03 * (xper & ~xmas)
    cons = base * daily_shape[hod] * cal_factor + _ar1(rng, n, 0.9, 120)
    chp = 1100 + 75 * np.clip(14 - temp_w, 0, 30)                                  # heat-led CHP
    hydro_fi = 1500 + 300 * (seas > 0.3) + _ar1(rng, n, 0.99, 150)

    # nuclear events --------------------------------------------------------------------
    events = []
    t0, t1 = idx[0], idx[-1]
    for yr in range(t0.year, t1.year + 1):
        plan = {"OL1": (pd.Timestamp(f"{yr}-04-20", tz="UTC"), 14 + 10 * (yr % 2)),
                "OL2": (pd.Timestamp(f"{yr}-05-15", tz="UTC"), 12 + 12 * ((yr + 1) % 2)),
                "OL3": (pd.Timestamp(f"{yr}-03-08", tz="UTC") + pd.Timedelta(days=int(rng.integers(0, 40))), int(rng.integers(25, 70))),
                "LO1": (pd.Timestamp(f"{yr}-08-20", tz="UTC"), 18),
                "LO2": (pd.Timestamp(f"{yr}-09-15", tz="UTC"), 25)}
        for u, (s, d) in plan.items():
            events.append(dict(kind="nuclear", unit=u, mw=NUC[u], start=s, end=s + pd.Timedelta(days=d),
                               announced_end=s + pd.Timedelta(days=d), planned=True,
                               published=s - pd.Timedelta(days=120)))
    n_trip = int(years[-1] * 7)
    for _ in range(n_trip):
        u = rng.choice(list(NUC), p=[0.15, 0.15, 0.45, 0.125, 0.125])
        s = idx[int(rng.integers(0, n - 48))]
        dur = pd.Timedelta(hours=float(rng.lognormal(np.log(60), 0.9)))
        partial = rng.random() < 0.3
        mw = NUC[u] * (0.5 if partial else 1.0)
        ann = s + dur * float(rng.lognormal(0, 0.45))
        events.append(dict(kind="nuclear", unit=u, mw=mw, start=s, end=s + dur, announced_end=ann,
                           planned=False, published=s + pd.Timedelta(minutes=30)))
    # interconnector events -------------------------------------------------------------
    for _ in range(int(years[-1] * 10)):
        s = idx[int(rng.integers(0, n - 48))]
        link = rng.choice(["SE1", "SE3", "EE"], p=[0.4, 0.35, 0.25])
        mw = {"SE1": 600, "SE3": 600, "EE": 650}[link] * float(rng.choice([0.5, 1.0]))
        planned = rng.random() < 0.6
        dur = pd.Timedelta(hours=float(rng.integers(8, 96) if planned else rng.lognormal(np.log(30), 1.2)))
        pub = s - pd.Timedelta(days=int(rng.integers(7, 60))) if planned else s + pd.Timedelta(minutes=30)
        ann = s + dur if planned else s + dur * float(rng.lognormal(0, 0.5))
        events.append(dict(kind="imp_" + link, unit=link, mw=mw, start=s, end=s + dur,
                           announced_end=ann, planned=planned, published=pub))
    # one long cable fault (a structural break the model must cope with)
    s = pd.Timestamp("2024-12-25 10:00", tz="UTC")
    events.append(dict(kind="imp_EE", unit="EE", mw=650, start=s, end=s + pd.Timedelta(days=160),
                       announced_end=s + pd.Timedelta(days=200), planned=False,
                       published=s + pd.Timedelta(hours=2)))
    ev = pd.DataFrame(events)

    def _applied(kind_prefix):
        out = np.zeros(n)
        for e in ev[ev["kind"].str.startswith(kind_prefix)].itertuples():
            m = (idx >= e.start) & (idx < e.end)
            out[m] += e.mw
        return out
    nuc_nom = float(sum(NUC.values()))
    nuclear_mw = np.clip(nuc_nom - _applied("nuclear"), 0, None)
    aurora = (idx >= pd.Timestamp("2025-11-13", tz="UTC")).astype(float)
    imp_nom = 1500 + 1200 + 1016 + 800 * aurora
    imp_cap = np.clip(imp_nom - _applied("imp_"), 300, None)
    exp_cap = 0.95 * imp_cap + 100 * aurora

    # --- Nordic & neighbour prices -------------------------------------------------------
    day_i = (idx - idx[0]).days.to_numpy()
    ndays = day_i[-1] + 1
    hydro_anom_d = _ar1(rng, ndays, 0.995, 9.0)              # reservoir anomaly, %-points
    gas_d = np.exp(np.log(38) + _ar1(rng, ndays, 0.995, 0.28)) * np.where(np.arange(ndays) < 200, 1.4, 1.0)
    hydro_anom = hydro_anom_d[day_i]
    gas = gas_d[day_i]
    nordic_wind = _ar1(rng, n, 0.97, 1.0) * 0.6 + 0.4 * wlat
    p_se1 = np.clip(32 - 1.3 * hydro_anom + 0.28 * (gas - 38) + 9 * (-seas) - 7 * nordic_wind
                    + 4 * (daily_shape[hod] - 1) * 10 + _ar1(rng, n, 0.9, 5), -5, None)
    p_se3 = p_se1 + np.clip(8 + 0.6 * (gas - 30) - 6 * nordic_wind + _ar1(rng, n, 0.9, 10), -10, None)
    p_ee_base = 0.9 * gas + 25 + 20 * (daily_shape[hod] - 1) * 10 + _ar1(rng, n, 0.9, 15)

    # --- FI price ------------------------------------------------------------------------
    net_import = cons - wind_mw - solar_mw - nuclear_mw - chp - hydro_fi
    u = net_import / imp_cap
    ue = -net_import / exp_cap
    level = 0.55 * p_se1 + 0.25 * p_se3 + 0.2 * p_ee_base
    coupled = level * np.exp(0.55 * np.clip(u, -1, 1.2)) * (0.75 + 0.25 * (u > 0))
    scarcity = 1400 * np.clip(u - 1.02, 0, None) ** 1.5 + 1.2 * np.clip(u - 0.97, 0, None) * level * 10
    export_bind = np.clip(ue - 0.97, 0, None)
    price = coupled + scarcity
    price = np.where(ue > 0.97, price * np.exp(-8 * export_bind) - 6 * np.clip(ue - 1.05, 0, None) * 10, price)
    price = price + _ar1(rng, n, 0.85, 4.0) + rng.standard_t(3, n) * 2.0
    price = np.clip(price, -60, 4000)
    p_ee = np.where(u > 0.95, np.maximum(price, p_ee_base), 0.5 * p_ee_base + 0.5 * price)

    hourly = pd.DataFrame({
        "price": price, "price_se1": p_se1, "price_se3": p_se3, "price_ee": p_ee,
        "cons": cons, "wind_mw": wind_mw, "solar_mw": solar_mw, "nuclear_mw": nuclear_mw,
        "imp_cap": imp_cap, "exp_cap": exp_cap, "wind_cap": wind_cap, "solar_cap": solar_cap,
        "temp_obs": temp_w, "wind100_obs": wind100_w,
    }, index=idx)

    # --- 15-minute prices ----------------------------------------------------------------
    idx15 = pd.date_range(idx[0], idx[-1] + pd.Timedelta(minutes=45), freq="15min")
    p15 = np.repeat(price, 4)
    qh = np.tile(np.arange(4), n) - 1.5
    ramp = np.repeat(np.gradient(price), 4)
    m15 = idx15 >= pd.Timestamp("2025-09-30T21:00", tz="UTC")
    noise15 = rng.normal(0, 1, len(idx15)) * np.maximum(2, 0.06 * np.abs(p15))
    p15 = np.where(m15, p15 + 0.35 * ramp * qh + noise15, p15)
    # keep the hourly mean consistent with the quarters in the 15-minute era
    price15 = pd.Series(p15, index=idx15)
    hourly["price"] = price15.groupby(price15.index.floor("h")).mean().reindex(idx).to_numpy()

    # --- vintage weather forecasts -------------------------------------------------------
    wx_truth = {"temp_w": temp_w, "wind100_w": wind100_w, "rad_w": rad_w,
                "temp_vaasa": temp_vaasa, "wind10_vaasa": wind10_vaasa}
    sig = {"temp_w": 0.9, "wind100_w": 0.9, "rad_w": 60, "temp_vaasa": 1.1, "wind10_vaasa": 0.8}
    wx_fc = {}
    for k, truth in wx_truth.items():
        arr = np.empty((n, MAX_VINTAGE))
        e = np.zeros(n)
        for N in range(1, MAX_VINTAGE + 1):
            e = e + _ar1(rng, n, 0.97, sig[k] * (0.8 if N == 1 else 0.55))
            v = truth + e
            if k in ("wind100_w", "wind10_vaasa", "rad_w"):
                v = np.clip(v, 0, None)
            arr[:, N - 1] = v
        wx_fc[k] = arr

    # official day-ahead forecasts (published D-1 ~12:00 local)
    official = pd.DataFrame({
        "cons_fc": cons * (1 + _ar1(rng, n, 0.95, 0.018)),
        "wind_fc": np.clip(wind_mw + _ar1(rng, n, 0.95, 0.05) * wind_cap, 0, None),
        "solar_fc": np.clip(solar_mw * (1 + _ar1(rng, n, 0.9, 0.15)), 0, None),
    }, index=idx)

    slow = pd.DataFrame({"hydro_anom": hydro_anom_d, "gas": gas_d},
                        index=pd.date_range(idx[0].floor("D"), periods=ndays, freq="D") + pd.Timedelta(days=1, hours=16))
    return World(hourly=hourly, price15=price15, wx_fc=wx_fc, official=official, events=ev, slow=slow,
                 nominal={"nuclear_mw": nuc_nom, "imp_cap": pd.Series(imp_nom, index=idx)},
                 meta={"synthetic": True, "seed": seed,
                       "official_pub_hour_local": 12, "price_15min_from": "2025-10-01"})
