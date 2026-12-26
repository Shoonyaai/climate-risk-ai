"""Daily IMERG Final rain, averaged over every district's outline, 1998-2024: the satellite rain history used to check and
correct the model's rain (NASA POWER). Only the district means are kept (int16 tenths of a mm, days x districts, one
file a year in data/raw/validation/rain/hist/); the grids are cut to each country on NASA's server and thrown away.
Resumes where it stopped. Needs EARTH_DATA_TOKEN (environment or .env).
Run: .venv/bin/python pipeline/sat_rain_hist.py [uk in us ca] [--years 1998-2024] [--threads 8]
"""
import concurrent.futures as cf, os, sys, threading, time
import h5py, io, numpy as np, pandas as pd, requests
from sat_rain import C, RAW, URL, cells, token, weights

H = RAW / "hist"

def fetch(cc, d, tok, loc):
    if not hasattr(loc, "s"): loc.s = requests.Session()
    i0, i1, j0, j1 = cells(C[cc][2])
    for t in range(14):
        try:
            r = loc.s.get(URL.format(y=d.year, m=d.month, d=f"{d:%Y%m%d}"), params={"dap4.ce": f"/precipitation[0:1:0][{i0}:1:{i1}][{j0}:1:{j1}]"},
                          headers={"Authorization": f"Bearer {tok}"}, timeout=180)
            r.raise_for_status()
            with h5py.File(io.BytesIO(r.content)) as h: a = h["precipitation"][0].T[::-1].astype("f4")
            a[~(a >= 0)] = np.nan; return a
        except Exception as e:
            if t == 13: raise RuntimeError(f"{cc} {d:%Y-%m-%d}: {e}")
            time.sleep(min(300, 3 * 2 ** t))

def year(cc, y, M, tok, threads):
    f = H / f"{cc}_{y}.npy"
    if f.exists(): return
    dd = pd.date_range(f"{y}-01-01", f"{y}-12-31"); loc = threading.local(); out = np.zeros((len(dd), M.shape[0]), "i2"); t0 = time.time()
    def one(k):
        g = fetch(cc, dd[k], tok, loc); v = M @ np.nan_to_num(g.ravel()); out[k] = np.round(np.minimum(v, 3000) * 10)
    with cf.ThreadPoolExecutor(threads) as ex: list(ex.map(one, range(len(dd))))
    np.save(f, out); print(cc, y, f"{len(dd)} days in {time.time() - t0:.0f} s", flush=True)

if __name__ == "__main__":
    a = sys.argv[1:]; want = [x for x in a if x in C] or list(C)
    y0, y1 = map(int, (a[a.index("--years") + 1] if "--years" in a else "1998-2024").split("-"))
    threads = int(a[a.index("--threads") + 1]) if "--threads" in a else 8
    H.mkdir(parents=True, exist_ok=True); tok = token()
    for cc in want:
        d, M, n = weights(cc)
        for y in range(y0, y1 + 1): year(cc, y, M, tok, threads)
