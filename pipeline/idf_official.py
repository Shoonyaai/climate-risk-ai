"""The model's 1-in-100-year rain against official design rainfall.

The model turns rain into a return period with GEV fits to each district's NASA POWER rain (g1: wettest day of the year,
g5: wettest 5 days). National weather services publish the same quantity from dense gauge networks; this sets the two
side by side.

US: NOAA Atlas 14 (public domain), 30-arc-second grids of the 1-in-100-year rain from the annual maximum series, one set
per volume (sa ohio-river orb, midwest mw, southeast se, northeast ne, Texas tx, California sw, interior northwest inw;
the semiarid southwest sa publishes the partial-duration series only, which differs by under 1% at 100 years). Washington
and Oregon have no Atlas 14 volume and are left out. Downloaded from hdsc.nws.noaa.gov/pub/hdsc/data/ into
data/raw/validation/idf/us/ and averaged over each county.

Atlas 14 gives rain in any 24 hours or n days at a point. The model's figures are fixed calendar days over a ~50 km cell,
so like for like the model should read lower: a fixed day catches about 1/1.13 of the wettest 24 hours (the standard
Hershfield factor), 5 fixed days about 1/1.02 of the wettest 120 hours, and a 2,500 km2 area about 0.85-0.9 of the point
rain in a day and 0.95 over 5 days (areal reduction). Both corrections are applied here, so a ratio of 1 means agreement.
The 5-day figure is interpolated between Atlas 14's 4- and 7-day grids, log-linear in duration.

Writes data/validation/idf_official.csv. Run: .venv/bin/python pipeline/idf_official.py [us]
"""
import io, json, pathlib, sys, zipfile
import numpy as np, pandas as pd
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]; PUB = ROOT / "public/data"; RAW = ROOT / "data/raw/validation/idf"
OUT = ROOT / "data/validation/idf_official.csv"
FIXED1, FIXED5 = 1.13, 1.02           # wettest 24 h / wettest fixed day; wettest 120 h / wettest 5 fixed days
ARF1, ARF5 = .88, .95                 # areal reduction for a ~2,500 km2 cell, 1 day and 5 days
US_REGIONS = ["sa", "orb", "mw", "se", "ne", "tx", "sw", "inw"]
URL = "https://hdsc.nws.noaa.gov/pub/hdsc/data/{r}/{f}"

def level(g, T): g = np.asarray(g, float); p = 1 - 1 / T; return g[:, 0] + g[:, 1] * ((-np.log(p)) ** -g[:, 2] - 1) / g[:, 2]

def raster(cc):
    d = json.load(open(PUB / {"us": "us/counties.json", "ca": "ca/divisions.json"}[cc])); a = np.asarray(Image.open(PUB / f"{cc}/ids.png").convert("RGB")).astype(int)
    return d, a[..., 0] * 256 + a[..., 1], {"us": (-125.2, 24.2, -66.6, 49.6), "ca": (-139.1, 41.6, -52.5, 62.7)}[cc]

def fetch(r, dur):
    f = f"{r}100yr{dur}a{'' if r == 'sa' else '_ams'}.zip"; p = RAW / "us" / f
    if not p.exists():
        import requests; p.parent.mkdir(parents=True, exist_ok=True); b = requests.get(URL.format(r=r, f=f), timeout=300); b.raise_for_status(); p.write_bytes(b.content)
    return p

def read_asc(p, step=3):
    """Every step-th cell of an Arc ASCII grid in 1000ths of an inch, as (lon, lat, mm) of the valid cells."""
    with zipfile.ZipFile(p) as z:
        raw = z.read(next(n for n in z.namelist() if not n.endswith((".xml", ".prj", ".html", ".txt")))).decode()   # .asc, or .ver4 in sa
    head = {k.lower(): v for k, v in (l.split() for l in raw.splitlines()[:6])}; nc, nr = int(head["ncols"]), int(head["nrows"])
    x0, y0, cs, nd = float(head["xllcorner"]), float(head["yllcorner"]), float(head["cellsize"]), float(head["nodata_value"])
    body = raw.split("\n", 6)[6]; v = np.array(body.split(), dtype=np.float32).reshape(nr, nc)[::step, ::step]
    yy, xx = np.nonzero(v != nd); lon = x0 + (xx * step + .5) * cs; lat = y0 + (nr - yy * step - .5) * cs
    return lon, lat, v[yy, xx] / 1000 * 25.4

def county_means(cc, dur):
    d, ids, box = raster(cc); N = len(d["name"]); H, W = ids.shape; s = np.zeros(N); n = np.zeros(N)
    for r in US_REGIONS:
        lon, lat, mm = read_asc(fetch(r, dur))
        x = ((lon - box[0]) / (box[2] - box[0]) * W).astype(int); y = ((box[3] - lat) / (box[3] - box[1]) * H).astype(int)
        ok = (x >= 0) & (x < W) & (y >= 0) & (y < H); k = np.zeros(len(lon), int); k[ok] = ids[y[ok], x[ok]]; ok &= (k > 0) & (k <= N)
        np.add.at(s, k[ok] - 1, mm[ok]); np.add.at(n, k[ok] - 1, 1)
    return np.where(n > 0, s / np.maximum(n, 1), np.nan), n

def us():
    d, ids, _ = raster("us"); N = len(d["name"])
    a24, n24 = county_means("us", "24h"); a4, _ = county_means("us", "04d"); a7, _ = county_means("us", "07d")
    a5 = a4 * (a7 / a4) ** (np.log(5 / 4) / np.log(7 / 4))
    m1, m5 = level(d["g1"], 100), level(d["g5"], 100)
    t = pd.DataFrame(dict(country="us", name=d["name"], state=d["state"], lon=d["lon"], lat=d["lat"], cells=n24,
                          model_r1_100=m1.round(1), official_r1_100=(a24 / FIXED1 * ARF1).round(1), point_24h_100=a24.round(1),
                          model_r5_100=m5.round(1), official_r5_100=(a5 / FIXED5 * ARF5).round(1), point_120h_100=a5.round(1),
                          source="NOAA Atlas 14"))
    return t[t.cells >= 5]

CA_URL = ("https://collaboration.cmc.ec.gc.ca/cmc/climate/Engineer_Climate/IDF/1-30_Day_IDF-1_30_jours_IDF/"
          "All_Provinces_RASM2024_2025-02-20_release_20260205/IDF_1d-30d/summary/{r}_min15y_RAIN_summary.xlsx")

def ca():
    """ECCC 1- to 30-day rainfall frequency (RAIN, stations with 15 years or more), averaged over the stations in each division."""
    import openpyxl, requests
    d, ids, box = raster("ca"); N = len(d["name"]); H, W = ids.shape; rows = []
    for r in ["ATL", "ON", "PNR", "PYR", "QC"]:
        p = RAW / "ca" / f"{r}_RAIN.xlsx"
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True); b = requests.get(CA_URL.format(r=r), timeout=300); b.raise_for_status(); p.write_bytes(b.content)
        wb = openpyxl.load_workbook(p, read_only=True); sh = {s.split("_RAIN_")[-1]: wb[s] for s in wb.sheetnames}
        st = pd.DataFrame(list(sh["Stations"].iter_rows(values_only=True))[1:]).iloc[:, [1, 2, 3, 4]]; st.columns = ["id", "station", "lat", "lon"]
        rp = list(sh["ADJ_RPV"].iter_rows(values_only=True)); rp = pd.DataFrame(rp[1:], columns=rp[0])
        rp["Duration"] = pd.to_numeric(rp.Duration, errors="coerce"); norm = lambda s: s.map(lambda v: str(v).strip().removesuffix(".0")); rp["Climate_ID"] = norm(rp.Climate_ID); st["id"] = norm(st.id)
        rp["100_Year_Return_Period"] = pd.to_numeric(rp["100_Year_Return_Period"], errors="coerce")
        rp = rp[rp.Duration.isin([1, 5])].pivot_table(index="Climate_ID", columns="Duration", values="100_Year_Return_Period")
        st = st.merge(rp, left_on="id", right_index=True); st["lon"] = -pd.to_numeric(st.lon).abs(); st["lat"] = pd.to_numeric(st.lat); rows.append(st)
    st = pd.concat(rows).dropna(); x = ((st.lon - box[0]) / (box[2] - box[0]) * W).astype(int); y = ((box[3] - st.lat) / (box[3] - box[1]) * H).astype(int)
    ok = (x >= 0) & (x < W) & (y >= 0) & (y < H); k = np.zeros(len(st), int); k[ok.values] = ids[y[ok], x[ok]]; st["k"] = k - 1
    st = st[(st.k >= 0) & (st.k < N)]; g = st.groupby("k").agg(p1=(1, "mean"), p5=(5, "mean"), cells=("id", "size")); i = g.index.values
    m1, m5 = level(np.asarray(d["g1"])[i], 100), level(np.asarray(d["g5"])[i], 100)
    print("ca", len(st), "stations in", len(g), "divisions")
    return pd.DataFrame(dict(country="ca", name=np.asarray(d["name"])[i], state=np.asarray(d["state"])[i] if "state" in d else "", lon=np.asarray(d["lon"])[i], lat=np.asarray(d["lat"])[i],
                             cells=g.cells.values, model_r1_100=m1.round(1), official_r1_100=(g.p1 / FIXED1 * ARF1).round(1).values, point_24h_100=g.p1.round(1).values,
                             model_r5_100=m5.round(1), official_r5_100=(g.p5 / FIXED5 * ARF5).round(1).values, point_120h_100=g.p5.round(1).values,
                             source="ECCC 1-30 day IDF (stations)"))

GRIDDED = {   # country: (districts file, model 1-day fit, model 5-day fit, shape clip, source)
    "in": ("districts.json", None, "gF", (-.25, .3), "IMD 0.25 deg gridded"),
    "uk": ("uk/lads.json", "g1", "g5", (-.2, .3), "Met Office HadUK-Grid 5 km"),
}

def gridded(cc):
    """Official gridded daily rain over each district (imd_rain.py, haduk_rain.py), fitted exactly as the build scripts
    fit the model's rain: L-moment GEV of each calendar year's wettest day and wettest 5 days. Both are fixed days over
    an area, so no adjustment is applied. India is an internal check: IMD's terms bar commercial reproduction, so only
    this summary is published."""
    import glob
    sys.path.insert(0, str(ROOT / "pipeline")); from rain_compare import gev_fit
    dfile, k1, k5, clip, src = GRIDDED[cc]; d = json.load(open(PUB / dfile)); fs = sorted(glob.glob(str(RAW / cc / "*.npy")))
    yrs = [pathlib.Path(f).stem for f in fs]; Y = [np.load(f).astype("f4") / 10 for f in fs]; R = np.concatenate(Y)   # days x districts
    def annual(n):
        r = np.lib.stride_tricks.sliding_window_view(R, n, axis=0).sum(-1); ends = np.cumsum([len(y) for y in Y]); starts = np.r_[0, ends[:-1]]
        return np.stack([r[a:b - n + 1].max(0) for a, b in zip(starts, ends)], 1)          # districts x years
    ok = ((R < 0).sum(0) == 0) & (R.sum(0) > 100 * len(fs)); i = np.where(ok)[0]           # no gaps, inside the grid
    fit = lambda x: (lambda g: (g.__setitem__((slice(None), 2), np.clip(g[:, 2], *clip)), g)[1])(gev_fit(x[ok]))
    o5 = level(fit(annual(5)), 100); m5 = level(np.asarray(d[k5])[i], 100)
    o1, m1 = (level(fit(annual(1)), 100), level(np.asarray(d[k1])[i], 100)) if k1 else (np.full(len(i), np.nan),) * 2
    print(cc, len(i), "districts,", f"{yrs[0]}-{yrs[-1]} ({len(fs)} years)")
    col = lambda k: np.asarray(d[k])[i] if k in d else ""
    return pd.DataFrame(dict(country=cc, name=col("name"), state=col("state") if "state" in d else col("nation"), lon=col("lon"), lat=col("lat"),
                             cells=len(fs), model_r1_100=m1.round(1), official_r1_100=o1.round(1), point_24h_100=np.nan,
                             model_r5_100=m5.round(1), official_r5_100=o5.round(1), point_120h_100=np.nan, source=f"{src}, {yrs[0]}-{yrs[-1]}"))

def summary(t):
    for cc, g in t.groupby("country"):
        if g.model_r1_100.isna().all(): g = g.assign(model_r1_100=1., official_r1_100=1.)
        q = lambda c: " / ".join(f"{x:.2f}" for x in (g[f"model_{c}"] / g[f"official_{c}"]).quantile([.25, .5, .75]))
        rho = lambda c: g[f"model_{c}"].rank().corr(g[f"official_{c}"].rank())
        print(cc, len(g), "areas; model / official (after fixed-day and areal adjustment), quartiles:", "1-day", q("r1_100"), " 5-day", q("r5_100"),
              f" rank rho 1-day {rho('r1_100'):.2f}, 5-day {rho('r5_100'):.2f}")

if __name__ == "__main__":
    want = [a for a in sys.argv[1:] if not a.startswith("-")] or ["us"]
    parts = [({"us": us, "ca": ca}[cc]() if cc in ("us", "ca") else gridded(cc)) for cc in want]; new = pd.concat(parts)
    old = pd.read_csv(OUT) if OUT.exists() else pd.DataFrame(columns=["country"])
    t = pd.concat([old[~old.country.isin(want)], new]); t.to_csv(OUT, index=False); summary(t)
