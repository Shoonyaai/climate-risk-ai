"""Met Office HadUK-Grid daily rain (5 km, v1.3.2) averaged over each UK local authority district, for the official
rain-climate check (idf_official.py).

HadUK-Grid is interpolated from the UK rain gauge network, 1891 on, under the Open Government Licence. It is served by
CEDA to registered users: put a CEDA access token in CEDA_TOKEN (environment or .env, which git ignores; website tokens
last 3 days). Each monthly file is fetched, reduced to district means (tenths of a mm, int16, days x districts) in
data/raw/validation/idf/uk/<year>.npy, and deleted. Each district takes the 5 km cells nearest its pixels in the
district raster, weighted by pixel count, so even the City of London gets a cell.

Run: .venv/bin/python pipeline/haduk_rain.py [--years 1981-2024]
"""
import io, json, os, pathlib, sys, time
import numpy as np, requests
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]; PUB = ROOT / "public/data"; OUT = ROOT / "data/raw/validation/idf/uk"
URL = ("https://dap.ceda.ac.uk/badc/ukmo-hadobs/data/insitu/MOHC/HadOBS/HadUK-Grid/v1.3.2.ceda/5km/rainfall/day/v20260512/"
       "rainfall_hadukgrid_uk_5km_day_{y}{m:02d}01-{y}{m:02d}{e:02d}.nc")
BOX = (-8.8, 49.8, 2, 61)

def token():
    t = os.environ.get("CEDA_TOKEN")
    if not t and (ROOT / ".env").exists():
        for line in open(ROOT / ".env"):
            k, _, v = line.partition("=")
            if k.strip() == "CEDA_TOKEN": t = v.strip().strip("'\"")
    if not t: sys.exit("CEDA_TOKEN not set (environment or .env)")
    return t

def get(y, m, tok):
    import calendar
    u = URL.format(y=y, m=m, e=calendar.monthrange(y, m)[1])
    for t in range(8):
        try:
            r = requests.get(u, headers={"Authorization": f"Bearer {tok}"}, timeout=300)
            if r.status_code in (401, 403): sys.exit(f"CEDA refused the token ({r.status_code}): make a new one")
            r.raise_for_status()
            if r.content[:4] != b"\x89HDF": raise RuntimeError("not a NetCDF file")
            return r.content
        except SystemExit: raise
        except Exception as e: err = e; time.sleep(min(120, 5 * 2 ** t))
    raise RuntimeError(f"{y}-{m:02d}: {err}")

def weights(lat, lon, valid):
    """District x cell weights: each raster pixel goes to its nearest valid 5 km cell."""
    from scipy.spatial import cKDTree
    from scipy.sparse import csr_matrix
    d = json.load(open(PUB / "uk/lads.json")); a = np.asarray(Image.open(PUB / "uk/ids.png").convert("RGB")).astype(int); ids = a[..., 0] * 256 + a[..., 1]
    N = len(d["name"]); H, W = ids.shape; yy, xx = np.nonzero((ids > 0) & (ids <= N))
    plon = BOX[0] + (xx + .5) / W * (BOX[2] - BOX[0]); plat = BOX[3] - (yy + .5) / H * (BOX[3] - BOX[1])
    k = np.flatnonzero(valid.ravel()); c = np.cos(np.radians(55))
    tree = cKDTree(np.c_[lon.ravel()[k] * c, lat.ravel()[k]]); _, j = tree.query(np.c_[plon * c, plat])
    M = csr_matrix((np.ones(len(xx)), (ids[yy, xx] - 1, k[j])), shape=(N, valid.size))
    return M.multiply(1 / np.maximum(M.sum(1), 1)).tocsr()

def run(years):
    import h5py
    OUT.mkdir(parents=True, exist_ok=True); tok = token(); M = None
    for y in years:
        o = OUT / f"{y}.npy"
        if o.exists(): continue
        t0 = time.time(); parts = []
        for m in range(1, 13):
            with h5py.File(io.BytesIO(get(y, m, tok)), "r") as f:
                r = f["rainfall"][:]; ok = r < 1e10
                if M is None: M = weights(f["latitude"][:], f["longitude"][:], ok.all(0))
                parts.append(M @ np.where(ok, r, 0).reshape(len(r), -1).T)
        s = np.concatenate(parts, 1).T; np.save(o, np.round(s * 10).clip(0, 32000).astype(np.int16))
        print(y, s.shape[0], "days in", round(time.time() - t0), "s", flush=True)

if __name__ == "__main__":
    a, b = 1981, 2024
    if "--years" in sys.argv: a, b = map(int, sys.argv[sys.argv.index("--years") + 1].split("-"))
    run(range(a, b + 1))
