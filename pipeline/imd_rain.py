"""India's official gridded rain (IMD, 0.25 degree, daily) averaged over each district, for an internal check of the
model's 1-in-100-year 5-day rain.

IMD's terms bar reproducing the data for commercial purposes without permission, so only the summary comparison is
published (credited to IMD); the grids and district series stay in data/raw/validation/idf/in/ and are never shipped.

Source: IMD Pune, "High resolution (0.25 x 0.25 degree) long period daily gridded rainfall" (Pai et al. 2014, Mausam 65),
one file a year at imdpune.gov.in/cmpg/Griddata/Rainfall/ind<year>_rfp25.grd: 365/366 records of 135 x 129 float32,
south to north from 6.5N, west to east from 66.5E, -999 missing. The server drops connections every few minutes, so
each file is fetched with resumed ranges, one at a time, then reduced to district means (tenths of a mm, int16) in
data/raw/validation/idf/in/<year>.npy and deleted.

Run: .venv/bin/python pipeline/imd_rain.py [--years 1981-2024]
"""
import json, pathlib, subprocess, sys, time
import numpy as np
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]; PUB = ROOT / "public/data"; OUT = ROOT / "data/raw/validation/idf/in"
URL = "https://imdpune.gov.in/cmpg/Griddata/Rainfall/ind{y}_rfp25.grd"; NX, NY = 135, 129
BOX = (67.5, 6.0, 98.0, 37.6)

def weights():
    """Sparse district x IMD-cell weights from the district raster: share of each district's pixels in each cell."""
    d = json.load(open(PUB / "districts.json")); a = np.asarray(Image.open(PUB / "ids.png").convert("RGB")).astype(int); ids = a[..., 0] * 256 + a[..., 1]
    N = len(d["name"]); H, W = ids.shape; yy, xx = np.nonzero((ids > 0) & (ids <= N))
    lon = BOX[0] + (xx + .5) / W * (BOX[2] - BOX[0]); lat = BOX[3] - (yy + .5) / H * (BOX[3] - BOX[1])
    i = np.clip(np.round((lon - 66.5) / .25).astype(int), 0, NX - 1); j = np.clip(np.round((lat - 6.5) / .25).astype(int), 0, NY - 1)
    from scipy.sparse import csr_matrix
    M = csr_matrix((np.ones(len(xx)), (ids[yy, xx] - 1, j * NX + i)), shape=(N, NX * NY)); return d, M

def fetch(y, f):
    size = None
    for t in range(60):
        r = subprocess.run(["curl", "-s", "-f", "--max-time", "600", "-C", "-", "-o", str(f), URL.format(y=y)])
        if size is None:
            h = subprocess.run(["curl", "-s", "-I", "--max-time", "60", URL.format(y=y)], capture_output=True, text=True).stdout
            size = next((int(l.split()[1]) for l in h.splitlines() if l.lower().startswith("content-length")), None)
        if size and f.exists() and f.stat().st_size >= size: return True
        time.sleep(min(60, 5 * (t + 1)))
    return False

def run(years):
    OUT.mkdir(parents=True, exist_ok=True); d, M = weights(); n = np.asarray(M.sum(1)).ravel()
    for y in years:
        o = OUT / f"{y}.npy"
        if o.exists(): continue
        f = OUT / f"ind{y}.grd"; t0 = time.time()
        if not fetch(y, f): print(y, "gave up", flush=True); continue
        a = np.fromfile(f, "<f4"); days = a.size // (NX * NY); a = a[:days * NX * NY].reshape(days, NX * NY)
        ok = a > -900; v = np.where(ok, a, 0)
        s = (M @ v.T) / np.maximum(M @ ok.T.astype(float), 1e-9)   # mean over the district's cells that have data
        s[n == 0] = np.nan
        np.save(o, np.round(np.nan_to_num(s.T, nan=-1) * 10).clip(-1, 32000).astype(np.int16)); f.unlink()
        print(y, days, "days in", round(time.time() - t0), "s", flush=True)

if __name__ == "__main__":
    a, b = 1981, 2024
    if "--years" in sys.argv: a, b = map(int, sys.argv[sys.argv.index("--years") + 1].split("-"))
    run(range(a, b + 1))
