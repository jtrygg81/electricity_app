"""Desktop viewer (Tkinter) – successor of the original application's GUI.

Preserves the original features on top of the new engine: historical price chart, forecast with
calibrated intervals, weather panel, model diagnostics window, training/test (now walk-forward)
metrics, CSV export, day-detail view and historical forecast-vs-actual comparison.
Reads a published forecast.json (local file or URL) – the heavy work runs in the engine/CLI.

    python -m spotforecast.desktop_app path/or/url/to/forecast.json
"""
from __future__ import annotations

import json
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import matplotlib
import pandas as pd

matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from .publish import to_csv  # noqa: E402
from .timeutils import HEL  # noqa: E402


def load(src: str) -> dict:
    if src.startswith("https://"):
        import requests
        r = requests.get(src, timeout=30)  # TLS verification stays ON
        r.raise_for_status()
        return r.json()
    return json.loads(Path(src).read_text())


class App:
    def __init__(self, master, src):
        self.master, self.src = master, src
        master.title("Pörssisähköennuste – työpöytänäkymä")
        bar = tk.Frame(master)
        bar.pack(fill=tk.X, pady=4)
        tk.Button(bar, text="Päivitä", command=self.refresh, bg="lightgreen").pack(side=tk.LEFT, padx=4)
        tk.Button(bar, text="Mallin tiedot", command=self.show_model).pack(side=tk.LEFT, padx=4)
        tk.Button(bar, text="Tallenna ennuste CSV", command=self.save_csv).pack(side=tk.LEFT, padx=4)
        tk.Label(bar, text="Päivä (YYYY-MM-DD):").pack(side=tk.LEFT, padx=4)
        self.day = tk.StringVar()
        tk.Entry(bar, width=12, textvariable=self.day).pack(side=tk.LEFT)
        self.status = tk.Label(master, text="", fg="blue")
        self.status.pack()
        self.fig = Figure(figsize=(11, 5), dpi=100)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.fig, master=master)
        NavigationToolbar2Tk(self.canvas, master)  # zoom / pan (original lacked this)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.text = tk.Text(master, height=14)
        self.text.pack(fill=tk.BOTH)
        self.fc = None
        self.refresh()

    def refresh(self):
        try:
            self.fc = load(self.src)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Virhe", f"Ennusteen lataus epäonnistui: {e}")
            return
        fc = self.fc
        act = pd.DataFrame(fc["actuals"])
        pts = pd.DataFrame(fc["points"])
        for df in (act, pts):
            if len(df):
                df["t"] = pd.to_datetime(df["start"], utc=True).dt.tz_convert(HEL)
        d = self.day.get().strip()
        if d:
            act = act[act.t.dt.strftime("%Y-%m-%d") == d] if len(act) else act
            pts = pts[pts.t.dt.strftime("%Y-%m-%d") == d] if len(pts) else pts
        self.ax.clear()
        if len(act):
            self.ax.step(act.t, act.price / 10, where="post", color="tab:blue", label="Julkaistu hinta")
        if len(pts):
            self.ax.step(pts.t, pts.p50 / 10, where="post", color="tab:orange", label="Ennuste")
            self.ax.fill_between(pts.t, pts.lo / 10, pts.hi / 10, step="post", color="tab:orange", alpha=0.25,
                                 label=f"{int(fc['interval_level'] * 100)} % ennusteväli")
        self.ax.set_ylabel("c/kWh (ALV 0 %)")
        self.ax.grid(alpha=0.3)
        self.ax.legend(fontsize=8)
        title = f"Malli {fc['model_version']} – annettu {fc['issued_at_utc']} – luotettavuus: {fc['reliability']}"
        if fc.get("synthetic"):
            title += " – SYNTEETTINEN DATA"
        self.ax.set_title(title, fontsize=9)
        self.fig.autofmt_xdate()
        self.canvas.draw()
        self.text.delete("1.0", tk.END)
        self.text.insert(tk.END, "Päivä        | Ennuste c/kWh | Toteutunut c/kWh | Tyyppi\n")
        if len(pts):
            for day, g in pts.groupby(pts.t.dt.date):
                self.text.insert(tk.END, f"{day} | {g.p50.mean() / 10:13.2f} | {'-':>16} | ENNUSTE\n")
        if len(act):
            for day, g in act.groupby(act.t.dt.date):
                self.text.insert(tk.END, f"{day} | {'-':>13} | {g.price.mean() / 10:16.2f} | julkaistu\n")
        perf = fc.get("performance_recent") or {}
        for r in perf.get("by_lead", []):
            self.text.insert(tk.END, f"Toteutunut tarkkuus D+{r['lead_day']}: MAE {r['mae'] / 10:.2f} c/kWh, "
                                     f"harha {r['bias'] / 10:+.2f}, kattavuus {r['coverage'] * 100:.0f} % (n={r['n']})\n")
        self.status.config(text="; ".join(fc.get("reliability_notes", [])) or "Kaikki tietolähteet käytössä")

    def show_model(self):
        if not self.fc:
            return
        win = tk.Toplevel(self.master)
        win.title("Malli ja validointi")
        t = tk.Text(win, width=110, height=40)
        t.pack(fill=tk.BOTH, expand=True)
        t.insert("1.0", json.dumps({k: self.fc.get(k) for k in ("model", "model_version", "validation",
                                                                 "feature_groups", "data_status", "explanations")},
                                   indent=2, ensure_ascii=False))

    def save_csv(self):
        if not self.fc:
            return
        p = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="ennusteet.csv")
        if p:
            to_csv(self.fc, Path(p))
            messagebox.showinfo("Tallennettu", p)


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "site/forecast.json"
    root = tk.Tk()
    App(root, src)
    root.mainloop()


if __name__ == "__main__":
    main()
