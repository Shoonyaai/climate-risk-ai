"""Storm surge for the US hurricane replays, from the highest water NOAA's tide gauges recorded.

The replays were rain only, so the storm tide behind most of Florence's and Helene's claims (Pamlico Sound, Tampa Bay) was
missing (see the county checks from pipeline/loss_records.py). Steps:
  1. fetch: every NOAA CO-OPS water-level station in the storm's box; its highest 6-minute water level during the replay,
     above mean sea level (verified, or preliminary where NOAA has not verified it yet), and its largest rise above the
     predicted tide. Only gauges the storm lifted 0.6 m (about 2 ft) or more count: autumn king tides read as 1-in-2 or
     rarer on South Florida's curves without any storm, and Key West's curve is so flat that 0.76 m reads as 1-in-129. Cached in data/raw/us/surge/<replay>.json.
  2. county_tide: each coastal county (one with buildings in the sea flood bands) takes the highest peak at stations
     within 40 km of its centre, or else the nearest within 80 km; its return period on the county's own storm-tide curve
     (COAST-RP, also above mean sea level), as the model reads the sea. Stored on the replay as tide = [[county, day, rp]].
build_us.py calls county_tide; `--patch` writes it into public/data/us/replays.json as build_us.py would, without a rebuild.
Run: .venv/bin/python pipeline/replay_surge.py [--patch]
"""
import json, math, pathlib, sys, time
import numpy as np, pandas as pd, requests

ROOT = pathlib.Path(__file__).resolve().parents[1]; RAW = ROOT / "data/raw/us/surge"
API = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"; MD = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations.json?type=waterlevels"
STORMS = {"harvey17": (-98.0, 25.5, -92.0, 31.0), "florence18": (-81.0, 31.5, -75.0, 37.5), "helene24": (-87.5, 24.4, -79.5, 34.0)}
# Gauges up rivers and ship channels record river floods, not the sea: leave them out so rain is not counted twice.
SKIP = {"8770777": "Manchester, Houston Ship Channel: Harvey's peak there was Buffalo Bayou's rain flood"}
SURGE = .6                      # m (about 2 ft) the storm must lift the water above the predicted tide for a gauge to count
TRP = np.log([1, 2, 5, 10, 25, 50, 100, 250, 500, 1000]); NEAR, FAR = 40, 80

def peaks(ev, start, end):
    f = RAW / f"{ev}.json"
    if f.exists(): return json.load(open(f))
    x0, y0, x1, y1 = STORMS[ev]; st = requests.get(MD, timeout=60).json()["stations"]; out = []
    for s in st:
        lo, la = float(s["lng"]), float(s["lat"])
        if not (x0 <= lo <= x1 and y0 <= la <= y1): continue
        p = dict(product="water_level", application="climatewiz", begin_date=start.replace("-", ""), end_date=end.replace("-", ""), datum="MSL",
                 station=s["id"], time_zone="gmt", units="metric", format="json")     # verified where available, else preliminary
        j = {}
        for t in range(4):
            try: j = requests.get(API, params=p, timeout=60).json(); break
            except Exception: time.sleep(5 * (t + 1))
        v = [(r["t"], float(r["v"])) for r in j.get("data", []) if r.get("v")]
        if not v: continue
        q = dict(p, product="predictions", interval="6"); pr = {}
        for t in range(4):
            try: pr = {r["t"]: float(r["v"]) for r in requests.get(API, params=q, timeout=60).json().get("predictions", [])}; break
            except Exception: time.sleep(5 * (t + 1))
        surge = max((h - pr[t] for t, h in v if t in pr), default=None)          # the storm's own rise above the predicted tide
        t, h = max(v, key=lambda r: r[1]); out.append(dict(id=s["id"], name=s["name"], lon=lo, lat=la, peak=round(h, 3), t=t, n=len(v), surge=None if surge is None else round(surge, 3)))
        print(ev, s["name"], round(h, 2), "m above MSL at", t, flush=True)
    RAW.mkdir(parents=True, exist_ok=True); json.dump(out, open(f, "w"), indent=1); return out

def tide_rp(c, h):
    c = np.asarray(c, float); j = 1
    while j < len(c) - 1 and h > c[j]: j += 1
    t = (h - c[j - 1]) / max(1e-6, c[j] - c[j - 1]); return float(min(1e5, max(1, math.exp(TRP[j - 1] + t * (TRP[j] - TRP[j - 1])))))

def county_tide(d, ev, start, end):
    """[[county index, day index, return period]] for the coastal counties a storm's recorded peaks reach."""
    if ev not in STORMS: return []
    P = peaks(ev, start, end)
    if not P: return []
    lon, lat = np.array(d["lon"]), np.array(d["lat"]); gn = list(d["sea"]); out = []
    coastal = [i for i in range(len(lon)) if sum(d["bR"][2][b][i] + d["bC"][2][b][i] for b in range(4)) > 0]
    P = [p for p in P if p["id"] not in SKIP and (p.get("surge") or 0) >= SURGE]     # a high tide on a calm day is not a storm
    slo, sla, pk = np.array([p["lon"] for p in P]), np.array([p["lat"] for p in P]), np.array([p["peak"] for p in P])
    tt = [p["t"] for p in P]
    for i in coastal:
        km = np.hypot((slo - lon[i]) * math.cos(math.radians(lat[i])), sla - lat[i]) * 111
        near = km <= NEAR
        if near.any(): k = int(np.flatnonzero(near)[np.argmax(pk[near])])
        elif km.min() <= FAR: k = int(np.argmin(km))
        else: continue
        rp = tide_rp(d["sea"][gn[d["gauge"][i]]]["rpl"], pk[k])
        if rp < 2: continue
        day = (pd.Timestamp(tt[k][:10]) - pd.Timestamp(start)).days
        out.append([i, max(0, day), round(rp, 1)])
    return out

if __name__ == "__main__":
    d = json.load(open(ROOT / "public/data/us/counties.json")); f = ROOT / "public/data/us/replays.json"; reps = json.load(open(f))
    for r in reps:
        end = str((pd.Timestamp(r["start"]) + pd.Timedelta(days=len(r["eq"]) - 1)).date())
        r["tide"] = county_tide(d, r["id"], r["start"], end)
        if r["tide"]:
            top = sorted(r["tide"], key=lambda x: -x[2])[:6]
            print(r["id"], len(r["tide"]), "coastal counties with a storm tide of 1-in-2 or rarer; rarest:", [(d["name"][i], rp) for i, _, rp in top])
    if "--patch" in sys.argv:
        s = json.dumps(reps, separators=(",", ":")); f.write_text(s); print("patched", f.name, f"{len(s) / 1e3:.0f} KB")
