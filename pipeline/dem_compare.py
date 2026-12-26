"""Which elevation model better finds where floods went: the Terrain Tiles the model uses, or Copernicus GLO-30?

The model reads elevation from AWS Terrain Tiles (Mapzen): 3DEP lidar/10 m in the US and the Environment Agency's
2 m lidar in England, both bare earth, so those stay. India gets SRTM (2000, 90 m nominal quality) and Canada CDEM.
Copernicus GLO-30 (TanDEM-X 2011-2015, 30 m) is the candidate there. Licence: free worldwide incl. commercial use,
crediting "produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018
provided under COPERNICUS by the European Union and ESA; all rights reserved". Read from the AWS open-data bucket.

Test, per country: the largest flood episodes Copernicus Global Flood Monitoring saw (2021-2024, same wet-spell filter
as gfm_floods.py). Around each, a 0.4 degree window on a 1 arc-second grid; flooded 200 m cells against random dry land
in the window. Each DEM rates a point by how low it sits:
  elev   its height (lower = more flood-prone)
  rel1   height above the lowest ground within ~1 km (smoothed), as the city flood maps use
  rel3   the same within ~3 km
auc = chance a flooded point sits lower than a dry one (0.5 chance, 1 perfect).
Output: data/validation/dem_compare.csv. Run: .venv/bin/python pipeline/dem_compare.py [in ca]
"""
import io, math, pathlib, sys
import numpy as np, pandas as pd, requests, rasterio
from PIL import Image
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling
from scipy import ndimage as ndi

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from gfm_floods import catalogue, episodes, districts, locate, lonlat, RAW as GRAW, SNOW, WET

ROOT = pathlib.Path(__file__).resolve().parents[1]; RAW = ROOT / "data/raw/validation/dem"; OUT = ROOT / "data/validation"
WIN, STEP, NEP, NPT, Z = .4, 1 / 3600, 12, 3000, 12
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="5")

def flooded(cc):
    """(cell, episode, date) of every flooded cell that passes the wet-spell filter."""
    t = catalogue(cc)
    if cc in SNOW: t = t[t.t.dt.month.between(*SNOW[cc])]
    d, ids, box = districts(cc); N = len(d["name"]); ep = episodes(cc, t)
    from rain_compare import power, DAYS, roll
    R10 = roll(power(cc, d), 10); yrs = DAYS.year.values; thr = WET * np.median(np.stack([R10[:, yrs == y].max(1) for y in range(1981, 2025)], 1), 1)
    rows = []
    for r in t.itertuples():
        f = GRAW / cc / f"{r.id}.npy"
        if not f.exists(): continue
        c = np.load(f)
        if not len(c): continue
        x, y = lonlat(c); di = locate(ids, box, N, x, y); k = DAYS.get_loc(pd.Timestamp(r.t.date())); ok = di >= 0
        ok[ok] = R10[di[ok], k] >= thr[di[ok]]
        if ok.any(): rows.append(pd.DataFrame(dict(cell=c[ok], ep=ep[r.id], t=r.t)))
    return pd.concat(rows), d, ids, box

def glo30(x0, y0, n):
    """GLO-30 resampled onto the n x n 1 arc-second grid whose top-left corner is (x0, y0)."""
    dst = np.full((n, n), np.nan, "f4"); tr = from_origin(x0, y0, STEP, STEP)
    for la in range(math.floor(y0 - n * STEP), math.ceil(y0)):
        for lo in range(math.floor(x0), math.ceil(x0 + n * STEP)):
            nm = f"Copernicus_DSM_COG_10_{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00_DEM"
            url = f"https://copernicus-dem-30m.s3.amazonaws.com/{nm}/{nm}.tif"
            if requests.head(url, timeout=60).status_code != 200: continue      # sea: no tile
            part = np.full((n, n), np.nan, "f4")
            with rasterio.Env(**ENV), rasterio.open(url) as src:
                reproject(rasterio.band(src, 1), part, dst_transform=tr, dst_crs="EPSG:4326", dst_nodata=np.nan, resampling=Resampling.bilinear)
            dst = np.where(np.isnan(dst), part, dst)
    return dst

def terrarium(x0, y0, n):
    """Terrain Tiles (zoom 12, ~30 m) sampled onto the same grid."""
    lon = x0 + (np.arange(n) + .5) * STEP; lat = y0 - (np.arange(n) + .5) * STEP
    fx = (lon + 180) / 360 * 2 ** Z; fy = (1 - np.log(np.tan(np.radians(lat)) + 1 / np.cos(np.radians(lat))) / math.pi) / 2 * 2 ** Z
    xa, xb, ya, yb = int(fx.min()), int(fx.max()), int(fy.min()), int(fy.max()); M = np.zeros(((yb - ya + 1) * 256, (xb - xa + 1) * 256))
    (RAW / "terrarium").mkdir(parents=True, exist_ok=True)
    for x in range(xa, xb + 1):
        for y in range(ya, yb + 1):
            f = RAW / "terrarium" / f"{Z}_{x}_{y}.png"
            if not f.exists(): f.write_bytes(requests.get(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{Z}/{x}/{y}.png", timeout=60).content)
            a = np.asarray(Image.open(f).convert("RGB")).astype(float); M[(y - ya) * 256:(y - ya + 1) * 256, (x - xa) * 256:(x - xa + 1) * 256] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
    YY, XX = np.meshgrid((fy - ya) * 256 - .5, (fx - xa) * 256 - .5, indexing="ij")
    return ndi.map_coordinates(M, [YY, XX], order=1, mode="nearest").astype("f4")

def measures(dem):
    s = ndi.gaussian_filter(np.nan_to_num(dem, nan=np.nanmax(dem)), 1)
    out = dict(elev=s)
    for k, r in (("rel1", 33), ("rel3", 101)):
        low = ndi.gaussian_filter(ndi.minimum_filter(ndi.uniform_filter(s, 3), r), r / 3); out[k] = s - low
    return out

def auc(pos, neg):
    """Chance a flooded point scores lower (more flood-prone) than a dry one."""
    v = np.concatenate([pos, neg]); r = pd.Series(v).rank().values; rp = r[:len(pos)].sum()
    return 1 - (rp - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))

def run(cc):
    F, d, ids, box = flooded(cc); N = len(d["name"]); rng = np.random.default_rng(7); rows = []
    size = F.groupby("ep").cell.nunique().sort_values(ascending=False)
    for e in size.index[:NEP]:
        cells = np.unique(F.cell[F.ep == e].values); lon, lat = lonlat(cells)
        h, xe, ye = np.histogram2d(lon, lat, bins=[np.arange(lon.min(), lon.max() + WIN, WIN / 2), np.arange(lat.min(), lat.max() + WIN, WIN / 2)])
        i, j = np.unravel_index(h.argmax(), h.shape); cx, cy = xe[i] + WIN / 4, ye[j] + WIN / 4
        x0, y0, n = round(cx - WIN / 2, 4), round(cy + WIN / 2, 4), int(round(WIN / STEP))
        allc = set(np.unique(F.cell.values).tolist())
        inw = (lon >= x0) & (lon < x0 + WIN) & (lat <= y0) & (lat > y0 - WIN); P = np.stack([lon[inw], lat[inw]], 1)
        P = P[rng.choice(len(P), min(NPT, len(P)), replace=False)]
        Q = np.stack([x0 + rng.random(NPT * 3) * WIN, y0 - rng.random(NPT * 3) * WIN], 1)
        from gfm_floods import cells_of
        Q = Q[(locate(ids, box, N, Q[:, 0], Q[:, 1]) >= 0) & ~np.isin(cells_of(Q[:, 0], Q[:, 1]), list(allc))][:NPT]
        P = P[locate(ids, box, N, P[:, 0], P[:, 1]) >= 0]
        if len(P) < 200 or len(Q) < 200: print(cc, e, "too few points", len(P), len(Q)); continue
        place = d["name"][locate(ids, box, N, np.array([cx]), np.array([cy]))[0]]
        row = dict(country=cc, place=place, date=str(F.t[F.ep == e].min().date()), lon=round(cx, 3), lat=round(cy, 3), flooded=len(P), dry=len(Q))
        ix = lambda A: (np.clip(((y0 - A[:, 1]) / STEP).astype(int), 0, n - 1), np.clip(((A[:, 0] - x0) / STEP).astype(int), 0, n - 1))
        for name, fn in (("tt", terrarium), ("glo", glo30)):
            dem = fn(x0, y0, n)
            if np.isnan(dem).mean() > .2: row[f"{name}_missing"] = True; continue
            for k, m in measures(dem).items(): row[f"auc_{k}_{name}"] = round(auc(m[ix(P)], m[ix(Q)]), 4)
        rows.append(row); print({k: v for k, v in row.items() if k.startswith(("place", "auc"))}, flush=True)
    return pd.DataFrame(rows)

if __name__ == "__main__":
    ccs = [a for a in sys.argv[1:] if a in ("in", "ca")] or ["in", "ca"]; f = OUT / "dem_compare.csv"
    old = pd.read_csv(f) if f.exists() else pd.DataFrame(columns=["country"])
    new = pd.concat([old[~old.country.isin(ccs)]] + [run(cc) for cc in ccs]); new.to_csv(f, index=False)
    for cc, g in new.groupby("country"):
        print(cc, {k: round(g[k].mean(), 3) for k in g.columns if k.startswith("auc")})
