"""Satellite check of the flood maps: where did past floods actually reach, and did the model's maps put those buildings at risk?

For each replayed flood since Sentinel-1 began (2015), in a box around the worst-hit area:
  1. Water seen by Sentinel-1 radar (Microsoft Planetary Computer, radiometrically terrain-corrected, read anonymously):
     VV backscatter below -18 dB during the flood, where the same orbit saw no water (above -15 dB, median) in the weeks
     before. Radar sees open water through cloud and at night; it misses water between tall buildings and under trees,
     so in cities it undercounts.
  2. Buildings: Overture Maps footprint centres in the box (up to 300,000, sampled). A building counts as reached when
     water was seen within one pixel (~40 m) of it.
  3. The model's maps at each building: WRI Aqueduct river and coast depths (used for assets outside England and the US
     zones), and in the US the FEMA zone (A/V: 1% a year; shaded X or levee: 0.2%), which is what the US model uses.
Measures per event and map: hit rate (share of reached buildings the map puts at risk at 1 in 100 and 1 in 1,000 years),
precision (share of the map's 1-in-100 buildings that were reached), lift (chance of being reached inside the 1-in-100
zone over outside the 1-in-1,000 zone) and AUC (how well the map's first-wet return period ranks reached buildings).

Writes data/validation/sat_extent.csv and a picture per event to data/validation/sat/<event>.jpg; raw downloads are
cached in data/raw/validation/sat/. Run: .venv/bin/python pipeline/sat_floods.py [event ...]
"""
import json, math, pathlib, sys, time, urllib.parse, urllib.request
import numpy as np, rasterio, duckdb
from rasterio.vrt import WarpedVRT
from rasterio.windows import from_bounds
from rasterio.enums import Resampling
from scipy import ndimage as ndi
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/validation/sat"; OUT = ROOT / "data/validation"; PIC = OUT / "sat"
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-rtc"
AQ = "/vsicurl/https://aqueduct.wridata.org/AqueductFloods20/"
RPS = [2, 5, 10, 25, 50, 100, 250, 500, 1000]
FEMA = "https://services.arcgis.com/P3ePLMYs2RVChkJx/arcgis/rest/services/USA_Flood_Hazard_Reduced_Set_gdb/FeatureServer/0/query"
REL = "2026-12-16.0"
RES = .0004                                          # degrees, ~40 m
UA = {"User-Agent": "Mozilla/5.0 (research; climate-risk validation)"}

# event, country, replay key, box (W, S, E, N), flood window, dry reference window, place
EVENTS = [
    ("desmond15", "uk", "desmond15", (-3.10, 54.78, -2.75, 54.98), "2015-12-05/2015-12-09", "2015-10-15/2015-11-25", "Carlisle and the lower Eden, Cumbria"),
    ("dennis20", "uk", "ciara20", (-2.85, 51.95, -2.55, 52.15), "2020-02-16/2020-02-22", "2019-08-01/2019-09-30", "Hereford and the lower Wye (Storm Dennis)"),
    ("chennai15", "in", "chennai15", (80.05, 12.85, 80.32, 13.20), "2015-12-01/2015-12-09", "2015-03-01/2015-05-31", "Chennai and the Adyar basin"),
    ("kerala18", "in", "kerala18", (76.25, 9.25, 76.55, 10.25), "2018-08-15/2018-08-22", "2018-02-01/2018-04-30", "Kuttanad, Alappuzha to Aluva"),
    ("louisiana16", "us", "louisiana16", (-90.95, 30.25, -90.55, 30.55), "2016-08-14/2016-08-22", "2016-06-15/2016-07-31", "Livingston Parish and the lower Amite"),
    ("harvey17", "us", "harvey17", (-95.95, 29.30, -95.45, 29.85), "2017-08-29/2017-09-05", "2017-07-01/2017-08-20", "West Houston reservoirs and the Brazos lowlands"),
    ("florence18", "us", "florence18", (-78.10, 34.40, -77.60, 34.90), "2018-09-16/2018-09-25", "2018-07-15/2018-08-31", "Burgaw and the Northeast Cape Fear"),
    ("midwest19", "us", "midwest19", (-95.95, 40.35, -95.55, 40.95), "2019-03-14/2019-03-31", "2018-09-01/2018-10-31", "Missouri River at Hamburg, Iowa"),
    ("bc21", "ca", "bc21", (-122.32, 48.99, -122.05, 49.13), "2021-11-16/2021-11-24", "2021-09-01/2021-10-15", "Sumas Prairie, Abbotsford"),
]

def get(url, data=None, timeout=120):
    for i in range(4):
        try:
            req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None, headers={**UA, **({"content-type": "application/json"} if data else {})})
            return json.load(urllib.request.urlopen(req, timeout=timeout))
        except Exception as e:
            if i == 3: raise
            time.sleep(3 * (i + 1))

def items(box, when):
    out, body = [], {"collections": ["sentinel-1-rtc"], "bbox": list(box), "datetime": when, "limit": 100}
    d = get(STAC, body); out += d.get("features", [])
    return out

def grid(box):
    w, s, e, n = box; W, H = int(round((e - w) / RES)), int(round((n - s) / RES))
    return W, H, rasterio.transform.from_bounds(w, s, e, n, W, H)

def read(href, box, tok):
    W, H, T = grid(box)
    with rasterio.open(f"{href}?{tok}") as src, WarpedVRT(src, crs="EPSG:4326", transform=T, width=W, height=H, resampling=Resampling.average, src_nodata=0, nodata=0) as v:
        a = v.read(1).astype("f4")
    a[(a <= 0) | ~np.isfinite(a)] = np.nan
    return 10 * np.log10(a)

def passes(feats):
    """Group frames by date and relative orbit: frames of one pass are mosaicked."""
    g = {}
    for f in feats:
        p = f["properties"]; k = (p["datetime"][:10], p.get("sat:relative_orbit"), p.get("sat:orbit_state")); g.setdefault(k, []).append(f["assets"]["vv"]["href"])
    return g

def mosaic(hrefs, box, tok):
    m = None
    for h in hrefs:
        a = read(h, box, tok); m = a if m is None else np.where(np.isnan(m), a, m)
    return m

def water(ev):
    key, cc, _, box, when, ref, _ = ev; f = RAW / f"{key}_{'_'.join(f'{x:.2f}' for x in box)}_{when.replace('/', '_')}.npz"
    if f.exists(): z = np.load(f); return z["obs"], z["vv"], z["ref"], str(z["date"])
    tok = get(SAS)["token"]
    P = passes(items(box, when))
    best = None
    for k, hs in sorted(P.items()):
        a = mosaic(hs, box, tok); cov = np.isfinite(a).mean(); wet = np.nanmean(a < -18) if cov else 0
        print(f"  {key} flood pass {k}: {cov:.0%} of the box, {wet:.1%} water", flush=True)
        if cov > .4 and (best is None or wet * min(1, cov / .9) > best[0]): best = (wet * min(1, cov / .9), k, a)
    if best is None: raise RuntimeError(f"{key}: no Sentinel-1 pass covers the box in {when}")
    _, k, vv = best
    R = passes(items(box, ref)); same = [hs for kk, hs in sorted(R.items()) if kk[1] == k[1]] or list(R.values())
    refs = [mosaic(hs, box, tok) for hs in same[:6]]
    rf = np.nanmedian(np.stack(refs), 0)
    obs = (vv < -18) & (rf > -15)
    obs = ndi.binary_opening(obs, iterations=1)                                  # drop single-pixel speckle
    lab, n = ndi.label(obs); size = np.bincount(lab.ravel()); obs = (size[lab] >= 6) & obs
    np.savez_compressed(f, obs=obs, vv=vv.astype("f2"), ref=rf.astype("f2"), date=k[0])
    print(f"  {key}: flood pass {k[0]} orbit {k[1]}, {len(refs)} dry passes; new water on {obs.mean():.1%} of the box", flush=True)
    return obs, vv, rf, k[0]

def buildings(ev, n=300000):
    key, _, _, box, *_ = ev; f = RAW / f"bld_{'_'.join(f'{x:.2f}' for x in box)}.parquet"
    if not f.exists():
        # Filter on the bounding-box columns first (row groups outside the box are skipped); sample afterwards, in Python.
        w, s, e, nn = box; con = duckdb.connect(); con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2'; SET threads=16; SET geometry_always_xy=true")
        con.sql(f"""COPY (SELECT ST_X(ST_Centroid(geometry)) lon, ST_Y(ST_Centroid(geometry)) lat, ST_Area_Spheroid(geometry) area FROM read_parquet('s3://overturemaps-us-west-2/release/{REL}/theme=buildings/type=building/*', hive_partitioning=1)
          WHERE bbox.xmin > {w} AND bbox.xmax < {e} AND bbox.ymin > {s} AND bbox.ymax < {nn}) TO '{f}' (FORMAT parquet)""")
    d = duckdb.sql(f"SELECT lon, lat FROM '{f}' WHERE area >= 30").fetchnumpy()
    if len(d["lon"]) > n: k = np.random.default_rng(5).choice(len(d["lon"]), n, replace=False); d = {c: d[c][k] for c in d}
    return d

def aqueduct(box):
    """First return period at which Aqueduct puts water (river or coast) on each grid cell of the box; inf if never."""
    f = RAW / f"aq_{'_'.join(f'{x:.2f}' for x in box)}.npy"
    if f.exists(): return np.load(f)
    W, H, _ = grid(box); first = np.full((H, W), np.inf, "f4")
    for kind, files in (("river", [f"inunriver_historical_000000000WATCH_1980_rp{r:05d}.tif" for r in RPS]), ("coast", [f"inuncoast_historical_nosub_hist_rp{r:04d}_0.tif" for r in RPS])):
        for rp, name in zip(RPS, files):
            with rasterio.open(AQ + name) as s:
                a = s.read(1, window=from_bounds(*box, s.transform), out_shape=(H, W), boundless=True, fill_value=0, resampling=Resampling.nearest)
            first = np.where((a > 0) & (first == np.inf), rp, first)
    np.save(f, first); return first

def fema(box):
    """FEMA zone polygons in the box: list of (shapely geometry, first return period: 100 for A/V, 500 for 0.2% or levee)."""
    from shapely.geometry import shape
    f = RAW / f"fema_{'_'.join(f'{x:.2f}' for x in box)}.json"
    if not f.exists():
        feats, off = [], 0
        while True:
            q = dict(geometry=",".join(map(str, box)), geometryType="esriGeometryEnvelope", inSR=4326, spatialRel="esriSpatialRelIntersects", outFields="FLD_ZONE,ZONE_SUBTY",
                     where="FLD_ZONE LIKE 'A%' OR FLD_ZONE LIKE 'V%' OR ZONE_SUBTY LIKE '%0.2%' OR ZONE_SUBTY LIKE '%LEVEE%'", returnGeometry="true", outSR=4326, f="geojson", resultOffset=off, resultRecordCount=1000, geometryPrecision=5)
            d = get(FEMA + "?" + urllib.parse.urlencode(q), timeout=300); fs = d.get("features", []); feats += fs; off += len(fs)
            if not fs or (len(fs) < 1000 and not d.get("exceededTransferLimit") and not d.get("properties", {}).get("exceededTransferLimit")): break
        json.dump(feats, open(f, "w"))
    out = []
    for x in json.load(open(f)):
        if not x.get("geometry"): continue
        z, sub = (x["properties"].get("FLD_ZONE") or "").upper(), (x["properties"].get("ZONE_SUBTY") or "").upper()
        out.append((shape(x["geometry"]), 100 if z[:1] in "AV" else 500))
    return out

def fema_grid(polys, box):
    """FEMA zones burnt onto the box's grid: 100 in A/V zones, 500 in 0.2% and levee zones, inf elsewhere."""
    from rasterio.features import rasterize
    W, H, T = grid(box); out = np.full((H, W), np.inf, "f4")
    for rp in (500, 100):
        g = [p for p, r in polys if r == rp]
        if g: out[rasterize(((x, 1) for x in g), out_shape=(H, W), transform=T, fill=0, dtype="u1").astype(bool)] = rp
    return out

def auc(score, y):
    """Probability a reached building scores higher (wets at a commoner flood) than one not reached; ties count half."""
    s = np.where(np.isfinite(score), 1 / score, 0); pos, neg = s[y], s[~y]
    if not len(pos) or not len(neg): return float("nan")
    allv = np.concatenate([pos, neg]); r = ndi.rank_filter if False else None
    order = np.argsort(allv, kind="mergesort"); ranks = np.empty(len(allv)); sv = allv[order]
    # average ranks for ties
    i = 0
    while i < len(sv):
        j = i
        while j + 1 < len(sv) and sv[j + 1] == sv[i]: j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1; i = j + 1
    return float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))

def measures(first, y, rng=np.random.default_rng(3)):
    """first: first return period the map wets each cell (inf if never); y: water seen there in the flood."""
    in100, in1000 = first <= 100, first <= 1000
    p_in = y[in100].mean() if in100.any() else float("nan"); p_out = y[~in1000].mean() if (~in1000).any() else float("nan")
    k = rng.choice(len(y), min(len(y), 250000), replace=False)
    return dict(hit100=y[in100].sum() / max(1, y.sum()), hit1000=y[in1000].sum() / max(1, y.sum()), zone100=in100.mean(), precision100=p_in,
                lift=p_in / p_out if p_out > 0 else float("nan"), auc=auc(first[k], y[k]))

def picture(ev, obs, vv, first_grid, lon, lat, y):
    key, *_ = ev; box = ev[3]; H, W = obs.shape
    g = np.nan_to_num((np.clip(np.nan_to_num(vv.astype("f4"), nan=-25), -25, 0) + 25) / 25) * 70 + 8
    img = np.stack([g * .55, g * .7, g], -1)
    zone = first_grid <= 100; edge = zone & ~ndi.binary_erosion(zone, iterations=2)
    img[zone] = img[zone] * .6 + np.array([255, 79, 139]) * .4; img[edge] = [255, 79, 139]
    img[obs] = img[obs] * .25 + np.array([86, 216, 255]) * .75
    im = Image.fromarray(img.clip(0, 255).astype("u1")); s = 700 / max(W, H); im = im.resize((int(W * s), int(H * s)), Image.LANCZOS)
    PIC.mkdir(parents=True, exist_ok=True); im.save(PIC / f"{key}.jpg", quality=80, optimize=True)

MIN_WATER = .003            # below 0.3% of the land in the box, the pass saw too little water to score the maps

def run(ev):
    key, cc, replay, box, when, ref, place = ev; t = time.time(); print(key, place, flush=True)
    obs, vv, rf, date = water(ev)
    vv, rf = vv.astype("f4"), rf.astype("f4")
    land = np.isfinite(vv) & np.isfinite(rf) & (rf > -15)                     # seen both times, and not water before the flood
    y = obs[land]; share = float(y.mean())
    b = buildings(ev); lon, lat = b["lon"], b["lat"]; W, H, T = grid(box)
    col = ((lon - box[0]) / RES).astype(int).clip(0, W - 1); row = ((box[3] - lat) / RES).astype(int).clip(0, H - 1)
    near = ndi.binary_dilation(obs, iterations=4)[row, col] & land[row, col]   # building within ~160 m of seen floodwater
    grids = [("Aqueduct", aqueduct(box))]
    if cc == "us": grids.append(("FEMA", fema_grid(fema(box), box)))
    rows = []
    for name, g in grids:
        base = dict(event=key, country=cc, replay=replay, place=place, date=date, map=name, land_km2=round(land.sum() * (RES * 111.32) ** 2 * math.cos(math.radians((box[1] + box[3]) / 2)), 1),
                    water_share=share, buildings=len(lon), near_water=int(near.sum()), bld_hit1000=float((g[row, col][near] <= 1000).mean()) if near.any() else float("nan"))
        if share < MIN_WATER:
            rows.append({**base, "status": "too little water seen"}); print(f"  {name}: too little water seen ({share:.2%} of land)", flush=True); continue
        m = measures(g[land], y); rows.append({**base, "status": "scored", **m})
        print(f"  {name}: water on {share:.1%} of land; {m['hit100']:.0%} of it in the 1-in-100 zone, {m['hit1000']:.0%} in the 1-in-1,000; zone is {m['zone100']:.0%} of land; lift {m['lift']:.1f}; AUC {m['auc']:.2f}; "
              f"{near.sum():,} buildings near the water, {base['bld_hit1000']:.0%} of them in the map's 1-in-1,000 zone", flush=True)
    picture(ev, obs, vv, grids[-1][1], lon, lat, near)
    print(f"  {round(time.time() - t)} s", flush=True)
    return rows

if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    want = sys.argv[1:]; f = OUT / "sat_extent.csv"
    old = {}
    if f.exists():
        import csv
        for r in csv.DictReader(open(f)): old.setdefault(r["event"], []).append(r)
    for ev in EVENTS:
        if want and ev[0] not in want: continue
        try: old[ev[0]] = run(ev)
        except RuntimeError as e: print(f"  {e}", flush=True); old[ev[0]] = [dict(event=ev[0], country=ev[1], replay=ev[2], place=ev[6], map="", status="no radar pass during the flood")]
    import csv
    rows = [r for ev in EVENTS for r in old.get(ev[0], [])]
    if rows:
        with open(f, "w", newline="") as fh:
            keys = list(dict.fromkeys(k for r in rows for k in r)); w = csv.DictWriter(fh, fieldnames=keys); w.writeheader()
            for r in rows: w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
        print("wrote", f, len(rows), "rows")
