"""Real weather stations in India for the map's station layer: NOAA GHCN-Daily stations still reporting rain or
temperature since 2023 (public domain). Downloads each station's daily record and keeps a small summary in
data/raw/real/ghcn/summary.json. Run: .venv/bin/python pipeline/stations.py
"""
import json, numpy as np, pandas as pd
from fetch import RAW, pool
G = RAW / "real/ghcn"; G.mkdir(parents=True, exist_ok=True)

def active():
    inv = pd.read_fwf(G / "inv.txt", colspecs=[(0, 11), (12, 20), (21, 30), (31, 35), (36, 40), (41, 45)], names=["id", "lat", "lon", "el", "y0", "y1"])
    inv = inv[inv.id.str.startswith("IN") & inv.el.isin(["PRCP", "TMAX"]) & (inv.y1 >= 2023)]
    return sorted(set(inv.id))

def summary(sid):
    t = pd.read_csv(G / f"{sid}.csv", usecols=lambda c: c in ("DATE", "LATITUDE", "LONGITUDE", "NAME", "PRCP", "TMAX"), low_memory=False)
    t["DATE"] = pd.to_datetime(t.DATE); out = dict(id=sid, name=str(t.NAME.iloc[0]).replace(", IN", "").title(), lat=float(t.LATITUDE.iloc[0]), lon=float(t.LONGITUDE.iloc[0]))
    for v, scale in (("PRCP", .1), ("TMAX", .1)):
        if v not in t: continue
        s = pd.to_numeric(t[v], errors="coerce").dropna() * scale; s.index = t.DATE[s.index]
        if len(s) < 365 * 5: continue
        yrs = s.groupby(s.index.year); full = yrs.count() >= 300; am = yrs.max()[full]
        if len(am) < 5: continue
        last = s.index.max(); ly = s[s.index.year == last.year]
        out[v.lower()] = dict(first=int(s.index.min().year), last=str(last.date()), years=int(full.sum()), record=round(float(s.max()), 1), record_date=str(s.idxmax().date()),
                              p90=round(float(np.percentile(am, 90)), 1), latest_max=round(float(ly.max()), 1), latest_max_date=str(ly.idxmax().date()), latest_year=int(last.year),
                              monthly=[round(float(s[s.index.month == m].groupby(s.index[s.index.month == m].year).sum().mean() if v == "PRCP" else s[s.index.month == m].mean()), 1) for m in range(1, 13)])
    return out

if __name__ == "__main__":
    ids = active(); print(len(ids), "active stations")
    pool([(f"https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/{i}.csv", f"real/ghcn/{i}.csv") for i in ids], 6)
    S = []
    for i in ids:
        try:
            s = summary(i)
            if "prcp" in s or "tmax" in s: S.append(s)
        except FileNotFoundError: pass
    (G / "summary.json").write_text(json.dumps(S)); print(len(S), "stations summarised")
