"""Finnish (and Swedish/Norwegian) public holidays and special periods, computed – no network.

Holiday effects are NOT assumed equal: each category is a separate feature so that the
validation can show which categories carry predictive value (see importance.py).
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache

import numpy as np
import pandas as pd

from .timeutils import HEL

D = dt.date


def easter_sunday(year: int) -> dt.date:
    """Anonymous Gregorian algorithm (Meeus/Jones/Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return dt.date(year, month, day)


def _weekday_between(year, month, first_day, last_day, weekday):
    for dd in range(first_day, last_day + 1):
        x = dt.date(year, month, dd)
        if x.weekday() == weekday:
            return x
    raise ValueError


@lru_cache(maxsize=None)
def finnish_holidays(year: int) -> dict[dt.date, str]:
    """date -> category.  Categories group holidays with plausibly similar load effects."""
    e = easter_sunday(year)
    td = dt.timedelta
    midsummer_eve = _weekday_between(year, 6, 19, 25, 4)          # Friday 19–25 June
    all_saints = _weekday_between(year, 10, 31, 31, 5) if D(year, 10, 31).weekday() == 5 else \
        _weekday_between(year, 11, 1, 6, 5)                         # Saturday 31 Oct – 6 Nov
    h = {
        D(year, 1, 1): "new_year",
        D(year, 1, 6): "epiphany",
        e - td(days=2): "easter",          # Good Friday
        e: "easter",
        e + td(days=1): "easter",          # Easter Monday
        D(year, 5, 1): "may_day",
        e + td(days=39): "ascension",
        e + td(days=49): "whitsun",
        midsummer_eve: "midsummer",        # de facto holiday
        midsummer_eve + td(days=1): "midsummer",
        all_saints: "all_saints",
        D(year, 12, 6): "independence",
        D(year, 12, 24): "christmas",      # de facto holiday
        D(year, 12, 25): "christmas",
        D(year, 12, 26): "christmas",
        D(year, 12, 31): "new_year_eve",   # not a public holiday; special day
    }
    return h


@lru_cache(maxsize=None)
def swedish_holidays(year: int) -> set[dt.date]:
    e = easter_sunday(year)
    td = dt.timedelta
    mids = _weekday_between(year, 6, 19, 25, 4)
    return {D(year, 1, 1), D(year, 1, 6), e - td(2), e, e + td(1), D(year, 5, 1), e + td(39),
            D(year, 6, 6), mids, mids + td(1), D(year, 12, 24), D(year, 12, 25), D(year, 12, 26),
            D(year, 12, 31)}


@lru_cache(maxsize=None)
def norwegian_holidays(year: int) -> set[dt.date]:
    e = easter_sunday(year)
    td = dt.timedelta
    return {D(year, 1, 1), e - td(3), e - td(2), e, e + td(1), D(year, 5, 1), D(year, 5, 17),
            e + td(39), e + td(49), e + td(50), D(year, 12, 24), D(year, 12, 25), D(year, 12, 26)}


HOLIDAY_CATEGORIES = ["christmas", "new_year", "new_year_eve", "easter", "midsummer", "epiphany",
                      "may_day", "ascension", "whitsun", "all_saints", "independence"]


def _is_free(d: dt.date) -> bool:
    return d.weekday() >= 5 or d in finnish_holidays(d.year)


def is_bridge_day(d: dt.date) -> bool:
    """Working day sandwiched between free days (e.g. Friday after Ascension Thursday)."""
    if _is_free(d):
        return False
    return _is_free(d - dt.timedelta(days=1)) and _is_free(d + dt.timedelta(days=1))


def daily_calendar(dates) -> pd.DataFrame:
    """One row per local date with holiday/special-period indicators."""
    dates = sorted(set(dates))
    rows = []
    for d in dates:
        fh = finnish_holidays(d.year)
        cat = fh.get(d)
        r = {f"hol_{c}": int(cat == c) for c in HOLIDAY_CATEGORIES}
        r["hol_any"] = int(cat is not None and cat != "new_year_eve")
        r["bridge_day"] = int(is_bridge_day(d))
        # Christmas–Epiphany low-activity period (excluding the holidays themselves)
        r["xmas_period"] = int((d.month == 12 and d.day >= 22) or (d.month == 1 and d.day <= 6))
        # Industrial summer shutdown is concentrated in July (hypothesis – tested, not assumed)
        r["summer_shutdown"] = int(d.month == 7)
        # Approximate school winter-break weeks 8–10 (regionally staggered) – tested, not assumed
        r["winter_break"] = int(d.isocalendar()[1] in (8, 9, 10))
        r["se_holiday"] = int(d in swedish_holidays(d.year))
        r["no_holiday"] = int(d in norwegian_holidays(d.year))
        rows.append((d, r))
    return pd.DataFrame([r for _, r in rows], index=pd.Index([d for d, _ in rows], name="date"))


def time_features(idx_utc: pd.DatetimeIndex) -> pd.DataFrame:
    loc = idx_utc.tz_convert(HEL)
    hour = loc.hour.to_numpy()
    minute = loc.minute.to_numpy()
    hod = hour + minute / 60.0
    dow = loc.day_of_week.to_numpy()
    doy = loc.day_of_year.to_numpy()
    f = pd.DataFrame(index=idx_utc)
    f["hour"] = hour
    f["qh"] = minute // 15
    f["dow"] = dow
    f["is_weekend"] = (dow >= 5).astype(int)
    f["sin_hod"] = np.sin(2 * np.pi * hod / 24)
    f["cos_hod"] = np.cos(2 * np.pi * hod / 24)
    f["sin_doy"] = np.sin(2 * np.pi * doy / 365.25)
    f["cos_doy"] = np.cos(2 * np.pi * doy / 365.25)
    cal = daily_calendar(loc.date)
    f = f.join(pd.DataFrame(cal.loc[list(loc.date)].to_numpy(), index=idx_utc, columns=cal.columns))
    return f
