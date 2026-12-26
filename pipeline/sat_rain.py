"""Rain check: the daily rain each event replay uses (NASA POWER, one ~50 km reanalysis cell per district) against what
satellites measured over the whole district (NASA GPM IMERG Final, V07, daily, 0.1 degree, gauge-calibrated).

For every replayed event from 1998 on (IMERG starts in 1998), each district's mean IMERG rain is taken from the
district outline (the ids raster the app draws), for the same days the replay plays. Then:
  peak    the largest 5-day total in the window (or the whole window when it is shorter), per district
  ratio   model / satellite for that peak, median over the wettest districts (top 5%, at least 10)
  rho     Spearman rank correlation of the 5-day peak over the districts the event touched: did the model put the rain
          in the right places?
  gauges  a referee: NOAA GHCN-Daily rain gauges (public domain) in the districts the event touched, through NOAA's open
          data service. At each gauge that caught at least 25 mm in 5 days, its 5-day peak against the satellite's 10 km
          cell over it and the model's rain for its district. A gauge is a point and catches a little more than a cell's
          average, so the satellite should read slightly under the gauges; the model, a 50 km average, more so.
IMERG needs a free NASA Earthdata token: EARTH_DATA_TOKEN in the environment or in .env (never printed or saved).
Grids are cut to each country's box on NASA's server (OPeNDAP) and cached in data/raw/validation/rain/<cc>/.
Run: .venv/bin/python pipeline/sat_rain.py [in uk us ca]
"""
import concurrent.futures as cf, csv, json, os, pathlib, sys, time
import h5py, numpy as np, pandas as pd, requests
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]; PUB = ROOT / "public/data"; RAW = ROOT / "data/raw/validation/rain"; OUT = ROOT / "data/validation"
URL = "https://gpm1.gesdisc.eosdis.nasa.gov/opendap/GPM_L3/GPM_3IMERGDF.07/{y}/{m:02d}/3B-DAY.MS.MRG.3IMERG.{d}-S000000-E235959.V07B.nc4.dap.nc4"
C = {"in": ("districts.json", "ids.png", (67.5, 6.0, 98.0, 37.6)), "uk": ("uk/lads.json", "uk/ids.png", (-8.8, 49.8, 2, 61)),
     "us": ("us/counties.json", "us/ids.png", (-125.2, 24.2, -66.6, 49.6)), "ca": ("ca/divisions.json", "ca/ids.png", (-139.1, 41.6, -52.5, 62.7))}
REP = {"in": "replays.json", "uk": "uk/replays.json", "us": "us/replays.json", "ca": "ca/replays.json"}
FIRST = pd.Timestamp("1998-01-01")
# Canada's replays keep only the rain inside each storm's own box (build_ca.py EV), so only those divisions are compared
INSIDE = {"ca": {"saguenay96": (-75.5, 47, -69, 50), "alberta13": (-115.4, 49, -110, 52.5), "toronto13": (-80.5, 43.2, -78.8, 44.2), "bc21": (-125, 48.5, -119, 51.5),
                 "novascotia23": (-66.5, 43.3, -62, 46), "toronto24": (-80.5, 43.2, -78.8, 44.2)}}
GH = {"in": "IN", "uk": "UK", "us": "US", "ca": "CA"}
NOAA = "https://www.ncei.noaa.gov/access/services/data/v1"

def inventory(cc):
    f = RAW / "ghcnd-inventory.txt"
    if not f.exists(): f.write_bytes(requests.get("https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-inventory.txt", timeout=300).content)
    t = pd.read_fwf(f, colspecs=[(0, 11), (12, 20), (21, 30), (31, 35), (36, 40), (41, 45)], names=["id", "lat", "lon", "el", "y0", "y1"])
    return t[t.id.str.startswith(GH[cc]) & (t.el == "PRCP")]

def gauge_rain(cc, ev, ids, dd):
    """Daily rain (mm) at the given GHCN stations over the days, from NOAA's open service, cached. Columns: stations."""
    f = RAW / cc / f"gauges_{ev}.csv"
    if not f.exists():
        parts = []
        for k in range(0, len(ids), 40):
            for t in range(5):
                try:
                    r = requests.get(NOAA, params=dict(dataset="daily-summaries", stations=",".join(ids[k:k + 40]), startDate=f"{dd[0]:%Y-%m-%d}", endDate=f"{dd[-1]:%Y-%m-%d}",
                                                         dataTypes="PRCP", units="metric", format="csv"), timeout=180)
                    r.raise_for_status(); break
                except Exception:
                    if t == 4: raise
                    time.sleep(3 + 5 * t)
            if r.text.strip(): parts.append(pd.read_csv(pd.io.common.StringIO(r.text)))
        (pd.concat(parts) if parts else pd.DataFrame(columns=["STATION", "DATE", "PRCP"])).to_csv(f, index=False)
    t = pd.read_csv(f)
    if t.empty: return pd.DataFrame(index=dd)
    t["DATE"] = pd.to_datetime(t.DATE); return t.pivot_table(index="DATE", columns="STATION", values="PRCP").reindex(dd)

def token():
    t = os.environ.get("EARTH_DATA_TOKEN")
    if not t and (ROOT / ".env").exists():
        for line in open(ROOT / ".env"):
            k, _, v = line.partition("=")
            if k.strip() == "EARTH_DATA_TOKEN": t = v.strip().strip("'\"")
    if not t: sys.exit("EARTH_DATA_TOKEN not set (environment or .env)")
    return t

def cells(box):
    """IMERG grid indexes covering a box: lon -179.95 + 0.1 i, lat -89.95 + 0.1 j."""
    i0, i1 = int(np.floor((box[0] + 180) / .1)), int(np.ceil((box[2] + 180) / .1)) - 1
    j0, j1 = int(np.floor((box[1] + 90) / .1)), int(np.ceil((box[3] + 90) / .1)) - 1
    return i0, i1, j0, j1

def day(cc, d, s, tok):
    """One day of IMERG over the country's box, as a (lat, lon) array in mm, north row first. Cached as int16 tenths."""
    f = RAW / cc / f"{d:%Y%m%d}.npy"
    if f.exists(): a = np.load(f).astype("f4") / 10; a[a < 0] = np.nan; return a
    i0, i1, j0, j1 = cells(C[cc][2])
    ce = f"/precipitation[0:1:0][{i0}:1:{i1}][{j0}:1:{j1}]"
    for t in range(6):
        try:
            r = s.get(URL.format(y=d.year, m=d.month, d=f"{d:%Y%m%d}"), params={"dap4.ce": ce}, headers={"Authorization": f"Bearer {tok}"}, timeout=120)
            r.raise_for_status()
            tmp = f.with_suffix(".nc4"); tmp.write_bytes(r.content)
            with h5py.File(tmp) as h: a = h["precipitation"][0].T[::-1].astype("f4")     # (lon, lat) -> (lat, lon), north first
            tmp.unlink(); a[~(a >= 0)] = np.nan
            np.save(f, np.where(np.isnan(a), -1, np.round(np.minimum(a, 3000) * 10)).astype("i2")); return a
        except Exception as e:
            if t == 5: raise
            time.sleep(2 + 3 * t)

def weights(cc):
    """Matrix (districts x IMERG cells) averaging the cells over each district's outline, from the ids raster."""
    d = json.load(open(PUB / C[cc][0])); box = C[cc][2]; N = len(d["name"])
    a = np.asarray(Image.open(PUB / C[cc][1]).convert("RGB")).astype(int); ids = a[..., 0] * 256 + a[..., 1]; H, W = ids.shape
    i0, i1, j0, j1 = cells(box); nx, ny = i1 - i0 + 1, j1 - j0 + 1
    y, x = np.nonzero((ids > 0) & (ids <= N))
    lon = box[0] + (x + .5) / W * (box[2] - box[0]); lat = box[3] - (y + .5) / H * (box[3] - box[1])
    ci = np.clip(np.floor((lon + 180) / .1).astype(int) - i0, 0, nx - 1); cj = np.clip(j1 - np.floor((lat + 90) / .1).astype(int), 0, ny - 1)
    import scipy.sparse as sp
    M = sp.csr_matrix((np.ones(len(x)), (ids[y, x] - 1, cj * nx + ci)), shape=(N, nx * ny))
    n = np.asarray(M.sum(1)).ravel(); M = sp.diags(1 / np.maximum(n, 1)) @ M
    return d, M, n

def gauges(cc, ev, dd, d, M, npx, touched, pS, pP, G, inv):
    """Gauges in the touched districts with a full record over the window: model and satellite against each gauge."""
    box = C[cc][2]; y0 = dd[0].year
    st = inv[(inv.y0 <= y0) & (inv.y1 >= dd[-1].year) & inv.lon.between(box[0], box[2]) & inv.lat.between(box[1], box[3])].drop_duplicates("id")
    a = np.asarray(Image.open(PUB / C[cc][1]).convert("RGB")).astype(int); ids = a[..., 0] * 256 + a[..., 1]; H, W = ids.shape
    x = ((st.lon.values - box[0]) / (box[2] - box[0]) * W).astype(int).clip(0, W - 1); y = ((box[3] - st.lat.values) / (box[3] - box[1]) * H).astype(int).clip(0, H - 1)
    reg = ids[y, x] - 1; ok = (reg >= 0) & (reg < len(npx))
    st = st[ok].assign(reg=reg[ok]); st = st[touched[st.reg.values]]
    st = st.assign(w=pS[st.reg.values]).sort_values("w", ascending=False).head(160)        # the wettest districts first
    if st.empty: return dict(gauges=0)
    R = gauge_rain(cc, ev, list(st.id), dd)
    i0, i1, j0, j1 = cells(box); out = []
    for _, s in st.iterrows():
        if s.id not in R or R[s.id].notna().mean() < .9: continue
        gv = peak5(R[[s.id]].fillna(0).values)[0]
        if gv < 25: continue
        ci, cj = int(np.floor((s.lon + 180) / .1)) - i0, j1 - int(np.floor((s.lat + 90) / .1))
        sv = peak5(np.array([[g[cj, ci]] for g in G]))[0]
        if not np.isfinite(sv): continue
        out.append((gv, sv, pP[s.reg]))
    if not out: return dict(gauges=0)
    o = np.array(out)
    return dict(gauges=len(o), gauge_peak5=round(float(np.median(o[:, 0])), 1), sat_vs_gauge=round(float(np.median(o[:, 1] / o[:, 0])), 3), model_vs_gauge=round(float(np.median(o[:, 2] / o[:, 0])), 3))

def peak5(R):
    """Largest 5-day total per district (rows: days), or the whole window if it is shorter."""
    k = min(5, len(R)); c = np.cumsum(np.vstack([np.zeros((1, R.shape[1])), R]), 0); return (c[k:] - c[:-k]).max(0)

def spearman(a, b):
    ra, rb = pd.Series(a).rank().values, pd.Series(b).rank().values; return float(np.corrcoef(ra, rb)[0, 1])

def run(cc, tok, s):
    from rain_compare import power, DAYS
    d, M, npx = weights(cc); inv = inventory(cc); names = d["name"]; reps = json.load(open(PUB / REP[cc])); rows, top = [], []; PW = power(cc, d)   # not the replays' rain, which rain_replays.py swaps for IMERG
    for r in reps:
        dd = pd.date_range(r["start"], periods=len(r["rain"])); i0 = DAYS.get_loc(dd[0])
        P = np.round(PW[:, i0:i0 + len(dd)]).T                                                  # the reanalysis rain (days x districts), as the build scripts use it
        base = dict(country=cc, event=r["id"], title=r["title"], start=r["start"], days=len(dd))
        if dd[0] < FIRST: rows.append(base | dict(status="before satellite rain records (1998)")); continue
        (RAW / cc).mkdir(parents=True, exist_ok=True)
        with cf.ThreadPoolExecutor(6) as ex: G = list(ex.map(lambda x: day(cc, x, s, tok), dd))
        S = np.stack([M @ np.nan_to_num(g.ravel()) for g in G])                                      # days x districts
        ok = npx > 0; bx = INSIDE.get(cc, {}).get(r["id"])
        if bx: ok &= (np.array(d["lon"]) >= bx[0]) & (np.array(d["lon"]) <= bx[2]) & (np.array(d["lat"]) >= bx[1]) & (np.array(d["lat"]) <= bx[3])
        pP, pS = peak5(P), peak5(S)
        k = min(int(ok.sum()), max(10, int(round(.05 * ok.sum()))) if not bx else max(3, int(round(.5 * ok.sum())))); wet = np.argsort(-np.where(ok, pS, -1))[:k]
        ratio = float(np.median(pP[wet] / np.maximum(pS[wet], 1)))
        touched = ok & (np.maximum(pP, pS) >= .2 * pS[wet[0]])
        rho = spearman(pP[touched], pS[touched])
        g = gauges(cc, r["id"], dd, d, M, npx, touched, pS, pP, G, inv)
        j = int(wet[0]); jm = int(np.argmax(np.where(ok, pP, -1)))
        rows.append(base | dict(status="scored", focus=k, touched=int(touched.sum()), model_peak5=round(float(np.median(pP[wet])), 1), sat_peak5=round(float(np.median(pS[wet])), 1),
                                ratio=round(ratio, 3), **g, mean_ratio=round(float(pP[wet].mean() / max(pS[wet].mean(), 1)), 3), rho=round(rho, 3),
                                sat_max=round(float(pS[j]), 1), sat_max_place=names[j], model_at_sat_max=round(float(pP[j]), 1), model_max=round(float(pP[jm]), 1), model_max_place=names[jm]))
        for q in wet[:5]: top.append(dict(country=cc, event=r["id"], place=names[q], model_peak5=round(float(pP[q]), 1), sat_peak5=round(float(pS[q]), 1)))
        print(cc, r["id"], f"wettest {k}: model {np.median(pP[wet]):.0f} mm vs satellite {np.median(pS[wet]):.0f} mm (ratio {ratio:.2f}), rank rho {rho:.2f};",
              f"wettest place {names[j]} {pS[j]:.0f} mm (model {pP[j]:.0f});",
              f"{g['gauges']} gauges: satellite/gauge {g.get('sat_vs_gauge', float('nan')):.2f}, model/gauge {g.get('model_vs_gauge', float('nan')):.2f}", flush=True)
    return rows, top

def save(name, rows, cols=None):
    cols = cols or list(dict.fromkeys(k for r in rows for k in r))
    with open(OUT / name, "w", newline="") as f: w = csv.DictWriter(f, cols); w.writeheader(); w.writerows(rows)

if __name__ == "__main__":
    want = sys.argv[1:] or list(C); tok = token(); s = requests.Session(); rows, top = [], []
    old = OUT / "sat_rain.csv"
    if old.exists() and set(want) != set(C):                         # keep the other countries' rows
        rows = [r for r in csv.DictReader(open(old)) if r["country"] not in want]
        top = [r for r in csv.DictReader(open(OUT / "sat_rain_places.csv")) if r["country"] not in want]
    for cc in want: a, b = run(cc, tok, s); rows += a; top += b
    save("sat_rain.csv", rows); save("sat_rain_places.csv", top)
