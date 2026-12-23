"""Rolling-origin walk-forward backtesting.

For every issue day d in [start, end): the model is trained on rows whose delivery day is
≤ last published day of the retraining anchor (and within the model's window), then predicts the
rows issued on d.  Models are re-fitted every `retrain_every` days; between refits the frozen model
is applied to new issue days (exactly what happens in operation).
"""
from __future__ import annotations

import datetime as dt
import logging
import time

import numpy as np
import pandas as pd

from .features import IssueConfig

log = logging.getLogger(__name__)


def issue_day_of(X: pd.DataFrame, cfg: IssueConfig, lead: int) -> np.ndarray:
    off = dt.timedelta(days=cfg.pub_offset + lead)
    return np.array([d - off for d in X["delivery_date"]])


def walk_forward(X: pd.DataFrame, cfg: IssueConfig, lead: int, model_factory, start: dt.date,
                 end: dt.date, retrain_every: int = 14, on_block=None) -> pd.DataFrame:
    """Return DataFrame(index=delivery ts) with y, pred, issue_day, lead (+ extra from on_block)."""
    iday = issue_day_of(X, cfg, lead)
    deliv = np.asarray(X["delivery_date"])
    yall = X["y"].to_numpy()
    out = []
    anchor = start
    t0 = time.time()
    while anchor < end:
        block_end = min(anchor + dt.timedelta(days=retrain_every), end)
        model = model_factory()
        last_pub = anchor + dt.timedelta(days=cfg.pub_offset)
        w = getattr(model, "window_days", None)
        tr = (deliv <= last_pub) & ~np.isnan(yall)
        if w:
            tr &= deliv > last_pub - dt.timedelta(days=w)
        te = (iday >= anchor) & (iday < block_end)
        if tr.sum() < 24 * 14 or te.sum() == 0:
            anchor = block_end
            continue
        Xtr, Xte = X[tr], X[te]
        model.fit(Xtr, yall[tr])
        pred = model.predict(Xte)
        df = pd.DataFrame({"y": yall[te], "pred": pred, "issue_day": iday[te],
                           "delivery_date": deliv[te], "lead": lead, "hour": X["hour"].to_numpy()[te]},
                          index=X.index[te])
        if on_block is not None:
            extra = on_block(model, Xtr, Xte, df)
            if extra is not None:
                df = df.join(extra)
        out.append(df)
        anchor = block_end
    log.info("walk_forward %s lead %d: %.1fs", cfg.name, lead, time.time() - t0)
    return pd.concat(out) if out else pd.DataFrame()
