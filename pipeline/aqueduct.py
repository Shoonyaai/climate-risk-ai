"""WRI Aqueduct Floods v2 (CC BY 4.0): flood depth in metres for return periods 2 to 1,000 years at 30 arc-seconds (~1 km),
river (GLOFRIS, WATCH 1980 baseline) and coast (no subsidence, baseline). Caches the UK, India, US and Canada windows of each map in
data/raw/assets/aqueduct_<UK|IN|US|CA>.npz. Run: .venv/bin/python pipeline/aqueduct.py
"""
import numpy as np, rasterio
from rasterio.windows import from_bounds
from fetch import RAW
BASE = "/vsicurl/https://aqueduct.wridata.org/AqueductFloods20/"
RPS = [2, 5, 10, 25, 50, 100, 250, 500, 1000]
RIVER = [f"inunriver_historical_000000000WATCH_1980_rp{r:05d}.tif" for r in RPS]
COAST = [f"inuncoast_historical_nosub_hist_rp{r:04d}_0.tif" for r in RPS]
BOX = {"UK": (-8.7, 49.8, 1.9, 60.95), "IN": (68, 6.5, 97.5, 37.2), "US": (-125.0, 24.4, -66.9, 49.4), "CA": (-139.1, 41.6, -52.5, 62.7)}
def grab(reg):
    out = RAW / f"assets/aqueduct_{reg}.npz"
    if out.exists(): return np.load(out)
    arr = {}
    for k, files in (("river", RIVER), ("coast", COAST)):
        st = []
        for f in files:
            with rasterio.open(BASE + f) as s:
                w = from_bounds(*BOX[reg], s.transform).round_offsets().round_lengths(); a = s.read(1, window=w).astype("f4"); t = s.window_transform(w)
            a[a < 0] = 0; st.append(np.round(a * 100).clip(0, 65535).astype("u2") if reg in ("US", "CA") else a); print(reg, f, a.shape, flush=True)   # US, Canada: whole cm, to fit in memory
        arr[k] = np.stack(st)
    np.savez_compressed(out, river=arr["river"], coast=arr["coast"], transform=np.array(t)[:6], rps=np.array(RPS)); return np.load(out)
def sample(reg, lon, lat):
    """Depth curves at points: (river, coast), each [n, 9] metres for RPS."""
    z = grab(reg); t = z["transform"]; col = ((np.asarray(lon) - t[2]) / t[0]).astype(int); row = ((np.asarray(lat) - t[5]) / t[4]).astype(int)
    ok = (row >= 0) & (row < z["river"].shape[1]) & (col >= 0) & (col < z["river"].shape[2]); row, col = row.clip(0, z["river"].shape[1] - 1), col.clip(0, z["river"].shape[2] - 1)
    sc = .01 if z["river"].dtype == np.uint16 else 1
    r = np.where(ok[:, None], z["river"][:, row, col].T * sc, 0); c = np.where(ok[:, None], z["coast"][:, row, col].T * sc, 0)
    return np.maximum.accumulate(r, 1), np.maximum.accumulate(c, 1)      # depth never falls as floods get rarer
if __name__ == "__main__":
    for reg in BOX: grab(reg)
