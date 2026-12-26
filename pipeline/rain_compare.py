"""The model's district rain (NASA POWER, built exactly as build*.py build it) against the IMERG satellite history
(sat_rain_hist.py), 1998-2024, district by district: mean annual rain and the 1-in-10 and 1-in-100 1- and 5-day totals
from the same L-moment GEV fit the model uses. Writes data/validation/rain_hist.csv (one row a district) and prints a
summary per country.
Run: .venv/bin/python pipeline/rain_compare.py [uk in us ca]
"""
import glob, json, math, pathlib, sys
import numpy as np, pandas as pd
from scipy.special import gamma
from shapely.geometry import shape

ROOT = pathlib.Path(__file__).resolve().parents[1]; RAW = ROOT / "data/raw"; PUB = ROOT / "public/data"; H = RAW / "validation/rain/hist"
FILE = {"in": "districts.json", "uk": "uk/lads.json", "us": "us/counties.json", "ca": "ca/divisions.json"}
DAYS = pd.date_range("1981-01-01", "2024-12-31")

def gev_fit(X, prior=.1):
    x = np.sort(X, 1); n = x.shape[1]; j = np.arange(n)
    b0 = x.mean(1); b1 = (x * j / (n - 1)).mean(1); b2 = (x * j * (j - 1) / ((n - 1) * (n - 2))).mean(1)
    l1, l2, t3 = b0, 2 * b1 - b0, (6 * b2 - 6 * b1 + b0) / (2 * b1 - b0)
    c = 2 / (3 + t3) - math.log(2) / math.log(3); xi = np.clip(.4 * -(7.859 * c + 2.9554 * c * c) + .6 * prior, -.2, .3)
    xi = np.where(abs(xi) < .01, .01, xi); g = gamma(1 - xi); sc = l2 * xi / (g * (2 ** xi - 1))
    return np.stack([l1 - sc * (g - 1) / xi, sc, xi], 1)
def level(g, T): p = 1 - 1 / T; return g[:, 0] + g[:, 1] * ((-np.log(p)) ** -g[:, 2] - 1) / g[:, 2]

def power(cc, d):
    """Districts x days (1981-2024) of POWER rain, mm, as the country's build script assembles it."""
    if cc == "in":                                   # one point request per district, at its centroid (build.py)
        pts = {}
        for f in glob.glob(str(RAW / "power/*.json")):
            p = json.load(open(f)); lo, la = p["geometry"]["coordinates"][:2]; v = np.array(list(p["properties"]["parameter"]["PRECTOTCORR"].values()), "f4")
            v[v < -90] = np.nan; pts[(round(lo, 3), round(la, 3))] = np.where(np.isnan(v), np.nanmean(v), v) if (~np.isnan(v)).any() else None
        keys = np.array(list(pts)); out = []
        for lo, la in zip(d["lon"], d["lat"]):
            k = tuple(keys[np.argmin(np.hypot(keys[:, 0] - lo, keys[:, 1] - la))]); s = pts[k]
            out.append(s)
        ok = [s is not None for s in out]
        for i in [i for i, o in enumerate(ok) if not o]:   # small islands without rain: nearest district that has it
            j = min((j for j in range(len(out)) if ok[j]), key=lambda j: math.hypot(d["lon"][j] - d["lon"][i], d["lat"][j] - d["lat"][i])); out[i] = out[j]
        return np.stack(out)
    if cc == "uk":                                   # one series per 0.5 degree cell holding a district's representative point (fetch_uk.py)
        cell = {}
        for f in json.load(open(RAW / "uk/lad.geojson"))["features"]:
            p = shape(f["geometry"]).buffer(0).representative_point(); cell[f["properties"]["LAD23CD"]] = (round(p.y * 2) / 2, round(p.x * 2) / 2)
        series = {}
        for la, lo in set(cell.values()):
            v = np.array(list(json.load(open(RAW / f"uk/power/{la}_{lo}.json"))["properties"]["parameter"]["PRECTOTCORR"].values()), "f4")
            v[v < -90] = np.nan; series[(la, lo)] = np.where(np.isnan(v), np.nanmean(v), v)
        return np.stack([series[cell[c]] for c in d["code"]])
    cosl = math.cos(math.radians(37 if cc == "us" else 50)); R = RAW / cc / "power"   # nearest grid cell to the centroid (build_us.py, build_ca.py)
    boxes = sorted({tuple(map(float, pathlib.Path(f).stem.split("_")[:2])) for f in glob.glob(str(R / "*_1981.npz"))}); pts = []
    for b in boxes: xy = np.load(R / f"{b[0]}_{b[1]}_1981.npz")["xy"]; pts += [(b, j, *p) for j, p in enumerate(xy)]
    P = np.array([p[2:] for p in pts]); near = np.array([int(np.argmin(((P[:, 0] - lo) * cosl) ** 2 + (P[:, 1] - la) ** 2)) for lo, la in zip(d["lon"], d["lat"])])
    use = sorted(set(near)); ru = np.zeros((len(use), len(DAYS)), "f4"); cache = {}
    for k, u in enumerate(use):
        b, j = pts[u][0], pts[u][1]; s = []
        for y in range(1981, 2025):
            key = (b, y)
            if key not in cache: cache = {key: np.load(R / f"{b[0]}_{b[1]}_{y}.npz")["v"]} if len(cache) > 400 else cache | {key: np.load(R / f"{b[0]}_{b[1]}_{y}.npz")["v"]}
            s.append(cache[key][j])
        v = np.concatenate(s).astype("f4") / 10; v[v < 0] = np.nan; ru[k] = np.where(np.isnan(v), np.nanmean(v), v)
    return ru[[use.index(n) for n in near]]

def imerg(cc, years):
    return np.concatenate([np.load(H / f"{cc}_{y}.npy").astype("f4").T / 10 for y in years], 1)

def roll(a, n): c = np.cumsum(np.pad(a, ((0, 0), (n, 0))), 1, dtype="f8"); return c[:, n:] - c[:, :-n]
def annual_max(a, days, n):
    r = roll(a, n) if n > 1 else a; yr = days.year.values; Y = np.unique(yr)
    return np.stack([r[:, yr == y].max(1) for y in Y], 1)

def compare(cc):
    d = json.load(open(PUB / FILE[cc])); years = [y for y in range(1998, 2025) if (H / f"{cc}_{y}.npy").exists()]
    if len(years) < 20: print(cc, "only", len(years), "years of IMERG so far"); return []
    P = power(cc, d); dd = pd.date_range(f"{years[0]}-01-01", f"{years[-1]}-12-31"); m = DAYS.isin(dd); S = imerg(cc, years); Pm = P[:, m]
    assert S.shape == Pm.shape, (S.shape, Pm.shape)
    rows = []; out = dict(name=d["name"], lon=d["lon"], lat=d["lat"])
    out["mean_power"] = Pm.mean(1) * 365.25; out["mean_sat"] = S.mean(1) * 365.25
    for n in (1, 5):
        gp, gs = gev_fit(annual_max(Pm, dd, n)), gev_fit(annual_max(S, dd, n))
        for T in (10, 100): out[f"r{n}_{T}_power"] = level(gp, T); out[f"r{n}_{T}_sat"] = level(gs, T)
    t = pd.DataFrame(out).assign(country=cc)
    q = lambda c: np.percentile(t[f"{c}_sat"] / t[f"{c}_power"], [25, 50, 75])
    print(cc, f"{len(years)} years, {len(t)} districts; satellite / model, quartiles:",
          *(f"{c} {' / '.join(f'{v:.2f}' for v in q(c))}" for c in ("mean", "r1_100", "r5_10", "r5_100")), flush=True)
    return [t]

if __name__ == "__main__":
    want = [x for x in sys.argv[1:] if x in FILE] or list(FILE); parts = []
    f = ROOT / "data/validation/rain_hist.csv"
    if f.exists() and set(want) != set(FILE): old = pd.read_csv(f); parts.append(old[~old.country.isin(want)])
    for cc in want: parts += compare(cc)
    if parts: pd.concat(parts).round(1).to_csv(f, index=False)
