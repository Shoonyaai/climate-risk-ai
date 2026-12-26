"""Flood maps against every flood Copernicus Global Flood Monitoring (GFM) saw from 2021 to 2024.

GFM maps flood water automatically in every Sentinel-1 radar image (20 m, an ensemble of three algorithms, permanent
and seasonal water removed). Generated using Copernicus Emergency Management Service information (2021-2024); read
without an account from EODC's open catalogue (STAC collection GFM). Steps, per country:
  1. catalogue: every GFM tile from 2021 to 2024 that found a flood (anomaly_detected, more than 40 km2 flooded).
     Canada: June to October only, as wet snow and thawing ice read as water.
  2. read: each tile's flood layer at 160 m (its 1/8 overview); flooded cells kept on a 0.002 degree grid (~200 m).
     Tiles of the same place within 20 days of each other make one flood episode.
  3. wet spells only: a flooded cell counts only if its district had 10-day rain of at least 60% of its median
     yearly-wettest 10 days before the image (NASA POWER, the model's rain), which drops fields radar mistakes for water.
  4. score: points sampled at random over the flooded ground (inside the country's districts) and over all its land,
     both weighted by true area. The model's flood map at each point gives the rarest return period that wets it:
       Aqueduct (all four countries), FEMA zones (US: A/V 1-in-100, 0.2% or levee 1-in-500), the EA's maps (England:
       rivers and sea, and surface water; High 1-in-30, Medium 1-in-100, Low 1-in-1,000).
     hit100   share of the flooded ground inside the map's 1-in-100 zone (and hit1000 the 1-in-1,000)
     zone100  share of all land inside it
     lift     hit100 / zone100
     auc      chance a flooded point is rated more flood-prone than a random point (0.5 chance, 1 perfect)
Radar misses water under trees and in streets, so city flooding is under-counted; GFM can mistake wet fields for floods.
Outputs: data/validation/gfm_floods.csv (country x map) and gfm_episodes.csv (the 10 largest episodes a country).
Run: .venv/bin/python pipeline/gfm_floods.py [uk in us ca] [--step catalogue|read|score]
"""
import concurrent.futures as cf, json, math, pathlib, sys, threading, time
import numpy as np, pandas as pd, requests, rasterio
from rasterio.enums import Resampling
from rasterio.warp import transform as warp
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]; PUB = ROOT / "public/data"; RAW = ROOT / "data/raw/validation/gfm"; OUT = ROOT / "data/validation"
STAC = "https://stac.eodc.eu/api/v1/search"
C = {"uk": ("uk/lads.json", "uk/ids.png", (-8.8, 49.8, 2, 61), "UK"), "in": ("districts.json", "ids.png", (67.5, 6.0, 98.0, 37.6), "IN"),
     "us": ("us/counties.json", "us/ids.png", (-125.2, 24.2, -66.6, 49.6), "US"), "ca": ("ca/divisions.json", "ca/ids.png", (-139.1, 41.6, -52.5, 62.7), "CA")}
MIN_PX, OV, CELL, GAP, WET = 100000, 8, .002, 20, .6
NPOS, NNEG, NEA = 6000, 6000, 500                    # points; England's EA maps allow ~17 requests a minute, so fewer there
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="5")

# ---------- 1. catalogue ----------
def catalogue(cc):
    f = RAW / f"items_{cc}.jsonl"
    if f.exists(): t = pd.read_json(f, lines=True); t["t"] = pd.to_datetime(t.t); return t
    body = {"collections": ["GFM"], "bbox": list(C[cc][2]), "datetime": "2021-01-01T00:00:00Z/2024-12-31T23:59:59Z", "limit": 500,
            "filter-lang": "cql2-json", "filter": {"op": "and", "args": [{"op": ">", "args": [{"property": "flooded_pixels"}, MIN_PX]},
                                                                            {"op": "=", "args": [{"property": "anomaly_detected"}, True]}]}}
    rows, req = [], ("POST", STAC, body)
    while req:
        for t in range(6):
            try:
                r = requests.post(req[1], json=req[2], timeout=120) if req[0] == "POST" else requests.get(req[1], timeout=120); r.raise_for_status(); j = r.json(); break
            except Exception:
                if t == 5: raise
                time.sleep(10 * (t + 1))
        for it in j["features"]:
            p = it["properties"]; rows.append(dict(id=it["id"], t=p["datetime"], tile=p["Equi7Tile"], px=p["flooded_pixels"], href=it["assets"]["ensemble_flood_extent"]["href"]))
        nx = next((l for l in j.get("links", []) if l.get("rel") == "next"), None)
        req = (nx.get("method", "GET"), nx["href"], nx.get("body")) if nx else None
        print(cc, "catalogue", len(rows), flush=True)
    t = pd.DataFrame(rows).drop_duplicates("id"); t["t"] = pd.to_datetime(t.t)
    if cc == "ca": t = t[t.t.dt.month.between(5, 11)]
    RAW.mkdir(parents=True, exist_ok=True); t.to_json(f, orient="records", lines=True, date_format="iso"); return t

# ---------- 2. read ----------
def cells_of(lon, lat): return np.round((lat + 90) / CELL).astype(np.int64) * 200000 + np.round((lon + 180) / CELL).astype(np.int64)
def lonlat(c): return (c % 200000) * CELL - 180, (c // 200000) * CELL - 90

def read_one(cc, it):
    f = RAW / cc / f"{it['id']}.npy"
    if f.exists(): return
    for t in range(6):
        try:
            with rasterio.Env(**ENV), rasterio.open("/vsicurl/" + it["href"]) as s:
                h, w = s.height // OV, s.width // OV; a = s.read(1, out_shape=(h, w), resampling=Resampling.nearest)
                y, x = np.nonzero(a == 1); T = s.transform * s.transform.scale(s.width / w, s.height / h)
                xs, ys = T * (x + .5, y + .5); lon, lat = warp(s.crs, "EPSG:4326", xs, ys) if len(x) else ([], [])
            np.save(f, np.unique(cells_of(np.asarray(lon), np.asarray(lat))) if len(x) else np.zeros(0, np.int64)); return
        except Exception as e:
            if t == 5: print("  !!", it["id"], e, flush=True); return
            time.sleep(10 * (t + 1))

def read(cc, t, threads=6):
    (RAW / cc).mkdir(parents=True, exist_ok=True); todo = [r for r in t.to_dict("records") if not (RAW / cc / f"{r['id']}.npy").exists()]
    print(cc, len(t), "tiles,", len(todo), "to read", flush=True); done = [0]; t0 = time.time()
    def go(r):
        read_one(cc, r); done[0] += 1
        if done[0] % 500 == 0: print(cc, "read", done[0], "of", len(todo), f"{(time.time() - t0) / done[0]:.2f} s a tile", flush=True)
    with cf.ThreadPoolExecutor(threads) as ex: list(ex.map(go, todo))

# ---------- 3. score ----------
def districts(cc):
    d = json.load(open(PUB / C[cc][0])); a = np.asarray(Image.open(PUB / C[cc][1]).convert("RGB")).astype(int); ids = a[..., 0] * 256 + a[..., 1]
    box = C[cc][2] if cc != "in" else (67.5, 6.0, 98.0, 37.6); return d, ids, box
def locate(ids, box, N, lon, lat):
    H, W = ids.shape; x = ((lon - box[0]) / (box[2] - box[0]) * W).astype(int); y = ((box[3] - lat) / (box[3] - box[1]) * H).astype(int)
    ok = (x >= 0) & (x < W) & (y >= 0) & (y < H); v = np.zeros(len(lon), int); v[ok] = ids[y[ok], x[ok]]; v[v > N] = 0; return v - 1

def episodes(cc, t):
    """Tiles of the same place within GAP days of each other: one episode. Returns item id -> episode number."""
    t = t.sort_values(["tile", "t"]); ep, k, last = {}, -1, (None, None)
    for r in t.itertuples():
        if r.tile != last[0] or (r.t - last[1]).days > GAP: k += 1
        ep[r.id] = k; last = (r.tile, r.t)
    return ep

def area_sample(lon, lat, n, rng):
    w = np.cos(np.radians(lat)); i = rng.choice(len(lon), size=min(n, len(lon)), replace=False, p=w / w.sum()); return i

def rp_aqueduct(cc, lon, lat):
    sys.path.insert(0, str(ROOT / "pipeline")); import aqueduct
    river, coast = aqueduct.sample(C[cc][3], lon, lat); wet = np.maximum(river, coast) > 0
    rps = np.array(aqueduct.RPS, float); return np.where(wet.any(1), rps[np.argmax(wet, 1)], np.inf)

def rp_fema(lon, lat):
    sys.path.insert(0, str(ROOT / "pipeline")); import fema
    z = fema.zones(list(zip(np.round(lon, 5), np.round(lat, 5))), threads=8)
    m = {"A": 100, "V": 100, "X2": 500, "XL": 500}; return np.array([m.get((q or {}).get("z", ""), np.inf) for q in z]), np.array([(q or {}).get("z", "") == "" for q in z])

EA_RP = {"High": 30, "Medium": 100, "Low": 1000}
def rp_ea(lon, lat):
    sys.path.insert(0, str(ROOT / "pipeline")); import ea_query
    f = RAW / "ea_points.jsonl"; memo = {}
    if f.exists():
        for l in open(f): q = json.loads(l); memo[(q["lon"], q["lat"])] = q["rp"]
    out = []
    for x, y in zip(np.round(lon, 5), np.round(lat, 5)):
        k = (float(x), float(y))
        if k not in memo:
            rp = math.inf
            for svc, base in (ea_query.SRV["rs"], ea_query.SRV["sw"]):
                b = ea_query.one(svc, base, k[0], k[1]); b = (b or [None])[0]
                if b in EA_RP: rp = min(rp, EA_RP[b])
            memo[k] = rp
            with open(f, "a") as fh: fh.write(json.dumps(dict(lon=k[0], lat=k[1], rp=None if rp == math.inf else rp)) + "\n")
        out.append(math.inf if memo[k] is None else memo[k])
    return np.array(out, float)

def measures(rp_pos, rp_neg):
    s1, s0 = 1 / rp_pos, 1 / rp_neg; allv = np.concatenate([s1, s0]); r = pd.Series(allv).rank().values
    auc = (r[:len(s1)].sum() - len(s1) * (len(s1) + 1) / 2) / (len(s1) * len(s0))
    h100, h1000, z100 = (rp_pos <= 100).mean(), (rp_pos <= 1000).mean(), (rp_neg <= 100).mean()
    return dict(hit100=round(h100, 3), hit1000=round(h1000, 3), zone100=round(z100, 3), zone1000=round((rp_neg <= 1000).mean(), 3), lift=round(h100 / max(z100, 1e-3), 2), auc=round(auc, 3))

SNOW = {"ca": (6, 10)}   # months kept: radar reads wet snow and melting ice as water, so Canada's spring and late autumn drop out

def score(cc, t):
    if cc in SNOW: t = t[t.t.dt.month.between(*SNOW[cc])]
    rng = np.random.default_rng(7); d, ids, box = districts(cc); N = len(d["name"]); ep = episodes(cc, t)
    # Keep a flooded cell only where its district had a wet spell: 10-day rain up to the image at least WET x the median
    # yearly-wettest 10 days (the model's own rain record). Dry spring fields that radar mistakes for water drop out.
    from rain_compare import power, DAYS, roll
    R10 = roll(power(cc, d), 10); yrs = DAYS.year.values; thr = WET * np.median(np.stack([R10[:, yrs == y].max(1) for y in range(1981, 2025)], 1), 1)
    pairs, kept, total = [], 0, 0
    for r in t.itertuples():
        f = RAW / cc / f"{r.id}.npy"
        if not f.exists(): continue
        c = np.load(f)
        if not len(c): continue
        x, y = lonlat(c); di_ = locate(ids, box, N, x, y); k = DAYS.get_loc(pd.Timestamp(r.t.date())); ok = di_ >= 0
        ok[ok] = R10[di_[ok], k] >= thr[di_[ok]]; total += int((di_ >= 0).sum()); kept += int(ok.sum())
        if ok.any(): pairs.append(np.stack([c[ok], np.full(ok.sum(), ep[r.id])], 1))
    print(cc, f"wet-spell filter kept {kept:,} of {total:,} flooded cell-images ({kept / max(total, 1):.0%})", flush=True)
    pe = np.unique(np.concatenate(pairs), axis=0); cells, inv = np.unique(pe[:, 0], return_inverse=True)
    cell_ep = {}
    for c, e in zip(pe[:, 0], pe[:, 1]): cell_ep.setdefault(int(c), set()).add(int(e))
    lon, lat = lonlat(cells); di = locate(ids, box, N, lon, lat)
    km2 = float((CELL * 111.32) ** 2 * np.cos(np.radians(lat)).sum())
    neps = len({e for c in cells for e in cell_ep[int(c)]})
    print(cc, f"{len(cells):,} flooded cells inside the country, {km2:,.0f} km2, {neps} episodes", flush=True)
    H, W = ids.shape; yy, xx = np.nonzero((ids > 0) & (ids <= N)); land_lon = box[0] + (xx + rng.random(len(xx))) / W * (box[2] - box[0]); land_lat = box[3] - (yy + rng.random(len(yy))) / H * (box[3] - box[1])
    ip, ineg = area_sample(lon, lat, NPOS, rng), area_sample(land_lon, land_lat, NNEG, rng)
    P, Q = (lon[ip], lat[ip]), (land_lon[ineg], land_lat[ineg]); rows = []
    base = dict(country=cc, tiles=len(t), episodes=neps, flooded_km2=round(km2), n_pos=len(ip), n_neg=len(ineg))
    ap, an = rp_aqueduct(cc, *P), rp_aqueduct(cc, *Q); rows.append(base | dict(map="Aqueduct") | measures(ap, an))
    if cc == "us":
        # Points outside FEMA's hazard zones count as never flooding: the public layer holds only the hazard zones, so it cannot
        # tell minimal-risk land from land with no digital map.
        fp, fn = rp_fema(*P)[0], rp_fema(*Q)[0]
        rows.append(base | dict(map="FEMA") | measures(fp, fn))
    if cc == "uk":
        eng = np.array(d["nation"]) == "England"; pe = eng[di[ip]]; ne = eng[locate(ids, box, N, *Q)]
        jp, jn = np.where(pe)[0][:NEA], np.where(ne)[0][:NEA]
        ep_, en_ = rp_ea(P[0][jp], P[1][jp]), rp_ea(Q[0][jn], Q[1][jn])
        rows.append(base | dict(map="EA (England)", n_pos=len(jp), n_neg=len(jn)) | measures(ep_, en_))
        rows.append(base | dict(map="Aqueduct (England, same points)", n_pos=len(jp), n_neg=len(jn)) | measures(ap[jp], an[jn]))
    # the largest episodes: their area, where, and how much of them the main map covered
    main = {"us": "FEMA", "uk": "Aqueduct"}.get(cc, "Aqueduct"); rp_main = fp if cc == "us" else ap
    pe_ep = [cell_ep[int(c)] for c in cells[ip]]; size = {}
    for c, la in zip(cells, lat):
        for e in cell_ep[int(c)]: size[e] = size.get(e, 0) + (CELL * 111.32) ** 2 * math.cos(math.radians(la))
    when = {}
    for r in t.itertuples(): when.setdefault(ep[r.id], []).append(r.t)
    top = []
    for e, a in sorted(size.items(), key=lambda kv: -kv[1])[:10]:
        j = np.array([e in s for s in pe_ep]); ce = np.array([e in cell_ep[int(c)] for c in cells])
        place = pd.Series(np.array(d["name"])[di[ce]]).value_counts().index[0]
        top.append(dict(country=cc, start=min(when[e]).date().isoformat(), end=max(when[e]).date().isoformat(), place=place, km2=round(a), points=int(j.sum()), map=main,
                        hit100=round(float((rp_main[j] <= 100).mean()), 3) if j.sum() >= 20 else None))
    for r in rows: print(cc, r["map"], {k: r[k] for k in ("hit100", "hit1000", "zone100", "lift", "auc")}, flush=True)
    return rows, top

def save(name, rows, key):
    f = OUT / name; old = pd.read_csv(f) if f.exists() else pd.DataFrame(columns=["country"])
    new = pd.DataFrame(rows); pd.concat([old[~old.country.isin(new.country.unique())], new]).to_csv(f, index=False)

if __name__ == "__main__":
    a = sys.argv[1:]; want = [x for x in a if x in C] or list(C); step = a[a.index("--step") + 1] if "--step" in a else "all"
    for cc in want:
        t = catalogue(cc); print(cc, len(t), "flood tiles", flush=True)
        if step in ("read", "all"): read(cc, t)
        if step in ("score", "all"): rows, top = score(cc, t); save("gfm_floods.csv", rows, "map"); save("gfm_episodes.csv", top, "start")
