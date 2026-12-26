"""Turn data/raw/ca into the compact files the Canada flood model loads from public/data/ca. The ten provinces, by census division.

Everything here is real data or is drawn from the distribution of real data:
  census divisions (Statistics Canada 2021, as OpenDRR serves them); every settlement area's buildings by use, with replacement cost,
  floor area and people (NRCan's national building exposure model, OpenDRR); river and coastal flood extents and depths (WRI Aqueduct
  Floods); daily rain (NASA POWER); CMIP6 changes (World Bank CCKP); sea level (PSMSL, IPCC AR6); storm tides (COAST-RP); river flow (GloFAS).
Canada has no national flood map. The share of buildings in each likelihood band is read from Aqueduct across each settlement area, then
scaled by how Aqueduct compares with FEMA's maps at real US structures (the same test, where both exist); depths are scaled the same way.
Surface water follows England's mapped rates for the same urban share, as in the US model.
Draws use a fixed seed. Run: .venv/bin/python pipeline/build_ca.py
"""
import glob, json, math, pathlib, re
import duckdb, numpy as np, pandas as pd
from PIL import Image, ImageDraw
from scipy import ndimage as ndi, stats
from scipy.special import gamma
import shapely
from fetch import RAW as ROOT, tile, get
from fetch_ca import BOX, CITIES, GAUGES, TIDE
import aqueduct

RAW = ROOT / "ca"; OUT = ROOT.parents[1] / "public/data/ca"; OUT.mkdir(parents=True, exist_ok=True)
UKD = ROOT.parents[1] / "public/data/uk/lads.json"; USD = ROOT.parents[1] / "public/data/us/counties.json"
ROOT_S2 = ROOT / "s2"
rng = np.random.default_rng(7)
LON0, LAT0, LON1, LAT1 = BOX; PPD = 40
W, H = round((LON1 - LON0) * PPD), round((LAT1 - LAT0) * PPD)
SSPS, PERS = (126, 245, 370, 585), (2020, 2040, 2060, 2080)
COSL = math.cos(math.radians(50))
px = lambda lon, lat: ((np.asarray(lon) - LON0) / (LON1 - LON0) * W, (LAT1 - np.asarray(lat)) / (LAT1 - LAT0) * H)
R = lambda a, n=2: np.round(np.asarray(a, float), n).tolist()
def dump(name, o): s = json.dumps(o, separators=(",", ":")); (OUT / name).write_text(s); print(f"ca/{name} {len(s)/1e3:.0f} KB")
def rgpng(a, name):
    a = np.clip(np.round(a), 0, 65535).astype("u2"); Image.fromarray(np.dstack([a >> 8, a & 255, a * 0]).astype("u1")).save(OUT / name, optimize=True)
def decode(p): a = np.asarray(Image.open(p).convert("RGB")).astype(float); return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768

BANDS = [[[10, 100], [100, 500], [500, 1000], [1000, 10000]], [[3, 30], [30, 100], [100, 1000], [1000, 10000]], [[10, 100], [100, 500], [500, 1000], [1000, 10000]]]
PROV = {"10": ("NL", "Atlantic"), "11": ("PE", "Atlantic"), "12": ("NS", "Atlantic"), "13": ("NB", "Atlantic"), "24": ("QC", "Quebec"), "35": ("ON", "Ontario"),
        "46": ("MB", "Prairies"), "47": ("SK", "Prairies"), "48": ("AB", "Prairies"), "59": ("BC", "British Columbia")}
con = duckdb.connect(); con.sql("INSTALL spatial; LOAD spatial")
BLD = RAW / "opendrr_bldg.parquet"
# Value: NRCan's structural plus non-structural replacement cost (frame, finishes, services), the whole building as in the US inventory; not contents.
# Floor: water reaching the ground enters a basement, so the threshold is the UK model's 0.15 m, not the US inventory's raised floors.

# ---------- census divisions ----------
g = con.sql(f"SELECT CDUID, CDNAME, PRUID, ST_AsWKB(ST_SimplifyPreserveTopology(geom, .004)) wkb FROM st_read('{RAW / 'geom/Geometry_CDUID.gpkg'}') ORDER BY CDUID").df()
g = g[g.PRUID.isin(list(PROV))].reset_index(drop=True)
# Numbered divisions take the name of their largest community, e.g. "Division No. 6 (Calgary), AB"
big = con.sql(f"SELECT cduid::VARCHAR cd, arg_max(csdname, n) town FROM (SELECT cduid, csdname, sum(number) n FROM '{BLD}' GROUP BY ALL) GROUP BY 1").df().set_index("cd").town
def nm(r):
    n = re.sub(r"\s+", " ", r.CDNAME)
    if n.startswith("Division No."): n += f" ({big.get(r.CDUID, '')})"
    return f"{n}, {PROV[r.PRUID][0]}"
D = pd.DataFrame(dict(code=g.CDUID, name=[nm(r) for r in g.itertuples()], state=[PROV[p][0] for p in g.PRUID], nation=[PROV[p][1] for p in g.PRUID]))
geo = [shapely.make_valid(shapely.from_wkb(bytes(b))) for b in g.wkb]; rp = [x.representative_point() for x in geo]; D["lon"] = [p.x for p in rp]; D["lat"] = [p.y for p in rp]
N = len(D); print(N, "census divisions")
ids = Image.new("I", (W, H), 0); dr = ImageDraw.Draw(ids)
def burn(gm, v):
    for poly in getattr(gm, "geoms", [gm]):
        if poly.geom_type != "Polygon": continue
        for ring, val in [(poly.exterior, v)] + [(i, 0) for i in poly.interiors]:
            x, y = px(*np.array(ring.coords).T[:2]); dr.polygon(list(zip(x, y)), fill=val)
for i in sorted(range(N), key=lambda i: -geo[i].area): burn(geo[i], i + 1)
ids = np.array(ids)
for i in range(N):
    if not (ids == i + 1).any(): x, y = px(D.lon[i], D.lat[i]); ids[int(y), int(x)] = i + 1
rgpng(ids, "ids.png")
km2 = np.cos(np.radians(LAT1 - (np.arange(H) + .5) / PPD)) * (111.32 / PPD) ** 2
D["area"] = [max(1., float(((ids == i + 1) * km2[:, None]).sum())) for i in range(N)]

# ---------- terrain ----------
Z = 7; fx, fy = tile(LON0, LAT1, Z); x0, y0 = int(fx), int(fy)
tiles = {tuple(map(int, pathlib.Path(f).stem.split("_"))): f for f in glob.glob(str(RAW / f"dem{Z}/*.png"))}
nx = max(k[0] for k in tiles) - x0 + 1; ny = max(k[1] for k in tiles) - y0 + 1; mos = np.zeros((ny * 256, nx * 256))
for (x, y), f in tiles.items(): mos[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = decode(f)
lon = LON0 + (np.arange(W) + .5) / PPD; lat = LAT1 - (np.arange(H) + .5) / PPD
tx = (lon + 180) / 360 * 2 ** Z; ty = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * 2 ** Z
dem = ndi.map_coordinates(mos, np.meshgrid((ty - y0) * 256 - .5, (tx - x0) * 256 - .5, indexing="ij"), order=1, mode="nearest")
small = np.asarray(Image.fromarray(ndi.gaussian_filter(dem, 1)[::2, ::2].astype("f4"))); rgpng(np.maximum(small, 0), "dem.png")
gy, gx = np.gradient(np.maximum(dem, 0), 111320 / PPD); s_ = 9
hs = (1 + .7 * s_ * gx + .7 * s_ * gy) / np.sqrt(1 + (s_ * gx) ** 2 + (s_ * gy) ** 2) / 1.4
Image.fromarray(np.clip(hs * 255, 0, 255).astype("u1")).save(OUT / "shade.jpg", quality=80)
Image.open(RAW / "bluemarble.jpg").resize((W, H)).save(OUT / "bluemarble.jpg", quality=82)

# ---------- rivers, coast ----------
riv = Image.new("L", (W, H), 0); rd = ImageDraw.Draw(riv); lines = []
for src in (RAW / "rivers_na.geojson", ROOT / "rivers.geojson"):
    for f in json.load(open(src))["features"]:
        if not f["geometry"] or (f["properties"].get("scalerank") or 0) > 9: continue
        gs = f["geometry"]["coordinates"]; gs = gs if f["geometry"]["type"] == "MultiLineString" else [gs]
        for L in gs:
            a = np.array([c[:2] for c in L])
            if not ((a[:, 0] > LON0) & (a[:, 0] < LON1) & (a[:, 1] > LAT0) & (a[:, 1] < LAT1)).any(): continue
            x, y = px(a[:, 0], a[:, 1]); rd.line(list(zip(x, y)), fill=1, width=1)
            inside = [c for c, xx, yy in zip(a, x, y) if 0 <= xx < W and 0 <= yy < H and ids[int(yy), int(xx)]]
            if len(inside) > 3: lines.append({"n": f["properties"].get("name") or "", "p": R(np.array(inside)[::2], 3)})
dump("rivers.json", lines)
kmpx = 111.32 / PPD * COSL
driv = ndi.distance_transform_edt(np.array(riv) == 0) * kmpx
# The sea: low ground outside the provinces that reaches the edge of the box (the Pacific, the Atlantic, Hudson Bay), not the Great Lakes' beds
sea = (dem <= 0) & (ids == 0); lab, _ = ndi.label(sea)
edge = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])) - {0}; sea = np.isin(lab, list(edge))
dsea = ndi.distance_transform_edt(~sea) * kmpx
pos = np.maximum(dem, 0); relief = pos - ndi.minimum_filter(pos, 3)
idx = np.arange(1, N + 1); sel = lambda a, fn: np.asarray(fn(a, ids, idx))
D["elev"] = sel(dem, ndi.median); D["coast"] = sel(dsea, ndi.minimum)
D["flat"] = sel(np.exp(-relief / 25), ndi.mean)

# ---------- buildings: NRCan exposure model ----------
B = con.sql(f"""SELECT cduid::VARCHAR cd, sauid, any_value(SauidLon) lon, any_value(SauidLat) lat, any_value(Sauid_km2) km2,
    sum(number) FILTER (OccType = 'RES') res, sum(number) FILTER (OccType <> 'RES') oth, sum(structural + nonstructural) FILTER (OccType = 'RES') vres,
    sum(structural + nonstructural) FILTER (OccType <> 'RES') vcom, sum(night) pop FROM '{BLD}' GROUP BY ALL""").df().fillna(0)
code_i = pd.Series(range(N), index=D.code); B["i"] = B.cd.map(code_i); print("buildings outside the provinces:", int(B[B.i.isna()][["res", "oth"]].sum().sum()))
B = B[B.i.notna()].reset_index(drop=True); B["i"] = B.i.astype(int)
agg = lambda c: np.bincount(B.i, B[c], N)
D["homes"], D["nonres"], D["vres"], D["vcom"], D["pop"] = agg("res"), agg("oth"), agg("vres") / 1e6, agg("vcom") / 1e6, agg("pop")      # C$ million
cost = con.sql(f"""SELECT sum(structural + nonstructural) FILTER (OccType = 'RES') / sum(Bldg_ft2 * number / 10.764) FILTER (OccType = 'RES'),
    sum(structural + nonstructural) FILTER (OccType NOT IN ('RES', 'IND')) / sum(Bldg_ft2 * number / 10.764) FILTER (OccType NOT IN ('RES', 'IND')),
    sum(structural + nonstructural) FILTER (OccType = 'IND') / sum(Bldg_ft2 * number / 10.764) FILTER (OccType = 'IND') FROM '{BLD}'""").fetchall()[0]
COSTM2 = [float(c) for c in cost]
D["dens"] = D["pop"] / D["area"]; D["urban"] = np.clip((np.log10(np.maximum(D.dens, .1)) - 1.6) / 2.2, .03, 1)
print("homes", round(D.homes.sum() / 1e6, 2), "m, others", round(D.nonres.sum() / 1e6, 2), "m; value C$", round(D.vres.sum() / 1e6, 2), "+", round(D.vcom.sum() / 1e6, 2), "tn; C$/m2", [round(c) for c in COSTM2])

# ---------- flood extents: Aqueduct across each settlement area, calibrated on FEMA's maps ----------
RPS = aqueduct.RPS; J = {T: RPS.index(T) for T in (2, 100, 500, 1000)}
def extents(reg, lon_, lat_, km2_=None):
    """Share of dry land (not in the channel: not wet at 1 in 2) that Aqueduct floods at 1 in 100, 500 and 1,000, and the median depth there.
    Read at the point, or over a window as wide as the settlement area (up to 5 x 5 km); a point in the channel reads its 3 x 3 cells.
    The channel is where the river map is wet at 1 in 2, for both maps: land the sea reaches every other year is at risk, not sea."""
    z = aqueduct.grab(reg); t = z["transform"]; out = {}; RV = z["river"]; h, w = RV.shape[1:]
    col = ((np.asarray(lon_) - t[2]) / t[0]).astype(int); row = ((np.asarray(lat_) - t[5]) / t[4]).astype(int)
    k = np.zeros(len(col), int) if km2_ is None else np.clip(np.round(np.sqrt(np.asarray(km2_)) / 2 / .93), 0, 2).astype(int)
    k = np.where(RV[J[2], row.clip(0, h - 1), col.clip(0, w - 1)] > 0, np.maximum(k, 1), k)
    for src in ("river", "coast"):
        A = RV if src == "river" else z[src]
        dry, f = np.zeros(len(col)), {T: np.zeros(len(col)) for T in (100, 500, 1000)}; dep = np.full(len(col), np.nan)
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                use = (np.abs(dy) <= k) & (np.abs(dx) <= k); r_, c_ = (row + dy).clip(0, h - 1), (col + dx).clip(0, w - 1)
                d_ = A[:, r_, c_]; ok = use & (RV[J[2], r_, c_] == 0); dry += ok
                for T in f: f[T] += ok & (d_[J[T]] > 0)
                dep = np.where(ok & (d_[J[100]] > 0) & np.isnan(dep), d_[J[100]] / 100, dep)
        out[src] = ({T: f[T] / np.maximum(dry, 1) for T in f}, dep)
    return out
# US: the same reading at sampled real structures, against FEMA's 1% zones (A: river, V: coast) from the structure inventory
us = json.load(open(USD))
smp = pd.concat([pd.read_parquet(p, columns=["x", "y", "zg"]) for p in glob.glob(str(ROOT / "us/nsi/sample_*.parquet"))]).reset_index(drop=True)
eu = extents("US", smp.x.values, smp.y.values)
fus = np.maximum(eu["river"][0][100], eu["coast"][0][100]); sfha = smp.zg.isin(["A", "V"]).values
RATIO = float(sfha.mean() / fus.mean())
dep_us = np.nanmedian(np.r_[eu["river"][1], eu["coast"][1]])
print(f"US structures: FEMA 1% zone {sfha.mean() * 100:.1f}%, Aqueduct 1-in-100 extent {fus.mean() * 100:.1f}%; ratio {RATIO:.2f}; both {(sfha & (fus > 0)).mean() * 100:.1f}%")
# Aqueduct's 1 km extents hardly widen past 1 in 100, so the rarer bands follow FEMA's US counts: buildings in each band per building in the first
SHAPE = {k: [float((np.array(us["bR"][k][b]) + np.array(us["bC"][k][b])).sum() / (np.array(us["bR"][k][0]) + np.array(us["bC"][k][0])).sum()) for b in range(4)] for k in (0, 2)}
print("US band shape per 1% zone building (river, coast):", {k: [round(x, 2) for x in v] for k, v in SHAPE.items()}, "; Aqueduct US 500/100:", round(float(np.maximum(eu["river"][0][500], eu["coast"][0][500]).mean() / fus.mean()), 2))
ec = extents("CA", B.lon.values, B.lat.values, B.km2.values)
dep_ca = np.nanmedian(np.r_[ec["river"][1], ec["coast"][1]]); DEPR = float(np.clip(dep_ca / dep_us, .5, 2))
print(f"Aqueduct's median 1-in-100 depth at buildings: Canada {dep_ca:.2f} m, US {dep_us:.2f} m; depth scale {DEPR:.2f}")
CAL = dict(us["cal"]) | {"floor": .15}; CAL["river"] = round(CAL["river"] * DEPR, 3); CAL["coast"] = round(CAL["coast"] * DEPR, 3); CAL["slrDepth"] = CAL["coast"] * CAL["shapes"][2]
bR = np.zeros((3, 4, N)); bC = np.zeros((3, 4, N))
for k, src in ((0, "river"), (2, "coast")):
    s0 = np.clip(ec[src][0][100] * RATIO, 0, 1)
    for b in range(4): s = s0 * SHAPE[k][b]; bR[k, b] = np.bincount(B.i, B.res * s, N); bC[k, b] = np.bincount(B.i, B.oth * s, N)
uk = json.load(open(UKD)); eng = np.array(uk["nation"]) == "England"; ub = np.array(uk["homes"]) + np.array(uk["nonres"])
uk_ts = (.06 + .16 * np.array(uk["urban"]) + .035)
rate = [(np.array(uk["bR"][1][b]) + np.array(uk["bC"][1][b]))[eng].sum() / (uk_ts * ub)[eng].sum() for b in range(4)]
ts = (.06 + .16 * D.urban + .5 * D.flat * .1).values
allb = (D.homes + D.nonres).values; hs_ = D.homes.values / np.maximum(1, allb)
for b in range(4): sw = rate[b] * ts * allb; bR[1, b], bC[1, b] = sw * hs_, sw * (1 - hs_)

# ---------- rain: NASA POWER daily ----------
def gev_fit(X, prior=.1):
    x = np.sort(X, 1); n = x.shape[1]; j = np.arange(n)
    b0 = x.mean(1); b1 = (x * j / (n - 1)).mean(1); b2 = (x * j * (j - 1) / ((n - 1) * (n - 2))).mean(1)
    l1, l2, t3 = b0, 2 * b1 - b0, (6 * b2 - 6 * b1 + b0) / (2 * b1 - b0)
    c = 2 / (3 + t3) - math.log(2) / math.log(3); xi = np.clip(.4 * -(7.859 * c + 2.9554 * c * c) + .6 * prior, -.2, .3)
    xi = np.where(abs(xi) < .01, .01, xi); g_ = gamma(1 - xi); sc = l2 * xi / (g_ * (2 ** xi - 1))
    return np.stack([l1 - sc * (g_ - 1) / xi, sc, xi], 1)
days = pd.date_range("1981-01-01", "2024-12-31"); yr = days.year.values; Y = np.arange(1981, 2025)
boxes = sorted({tuple(map(float, pathlib.Path(f).stem.split("_")[:2])) for f in glob.glob(str(RAW / "power/*_1981.npz"))})
pts = []
for b in boxes: xy = np.load(RAW / f"power/{b[0]}_{b[1]}_1981.npz")["xy"]; pts += [(b, j, *p) for j, p in enumerate(xy)]
P = np.array([p[2:] for p in pts]); near = np.array([int(np.argmin(((P[:, 0] - lo) * COSL) ** 2 + (P[:, 1] - la) ** 2)) for lo, la in zip(D.lon, D.lat)])
use = sorted(set(near)); rain_u = np.zeros((len(use), len(days)), "f4")
for k, u in enumerate(use):
    b, j = pts[u][0], pts[u][1]; s = []
    for y in Y: s.append(np.load(RAW / f"power/{b[0]}_{b[1]}_{y}.npz")["v"][j])
    v = np.concatenate(s).astype("f4") / 10; v[v < 0] = np.nan; rain_u[k] = np.where(np.isnan(v), np.nanmean(v), v)
rain = rain_u[[use.index(n) for n in near]]; print(len(use), "rain cells for", N, "divisions")
roll = lambda a, n: np.cumsum(np.pad(a, ((0, 0), (n, 0))), 1, dtype="f8")[:, n:] - np.cumsum(np.pad(a, ((0, 0), (n, 0))), 1, dtype="f8")[:, :-n]
r5, r10 = roll(rain, 5), roll(rain, 10)
by = lambda a: np.stack([a[:, yr == y].max(1) for y in Y], 1)
rx1, rx5, rx10 = by(rain), by(r5), by(r10)
g1, g5, g10 = gev_fit(rx1), gev_fit(rx5), gev_fit(rx10)
g30, g60 = gev_fit(by(roll(rain, 30))), gev_fit(by(roll(rain, 60)))   # long wet spells: big rivers and groundwater answer to a month or two of rain
def wet(n, m):   # n-day rain in a replay: the weeks before count (soaked ground) only where the event itself brought at least half of it
    tot, own = roll(rain, n)[:, m], roll(rain * m, n)[:, m]; return np.where(own >= .5 * tot, tot, own)
zs = lambda a: stats.norm.ppf((stats.rankdata(a, axis=1) - .4) / (a.shape[1] + .2))
def loadings(Z_, K):
    U_, S_, _ = np.linalg.svd(Z_ - Z_.mean(1, keepdims=True), full_matrices=False); return U_[:, :K] * S_[:K] / math.sqrt(Z_.shape[1]) * .92
K = 10; L5, L1 = loadings(zs(rx5), K), loadings(zs(rx1), K)
print("variance explained", round(float((L5 ** 2).sum(1).mean()), 2), round(float((L1 ** 2).sum(1).mean()), 2))
mr = np.stack([[rain[:, (days.month == m) & (yr == y)].sum(1) for y in Y] for m in range(1, 13)]).mean(1).T

# ---------- CMIP6 ----------
def cm(k): return np.load(RAW / f"cmip/{k}.npy")
glat = np.arange(41.5, 63.01, .25); glon = np.arange(-139.5, -52.24, .25)
assert cm("rx5day_hist").shape == (len(glat), len(glon)), cm("rx5day_hist").shape
gi = np.abs(glat[:, None] - D.lat.values).argmin(0); gj = np.abs(glon[:, None] - D.lon.values).argmin(0)
def field(k):
    a = cm(k); m = np.isnan(a)
    if m.any(): j = ndi.distance_transform_edt(m, return_distances=False, return_indices=True); a = a[tuple(j)]
    return a[gi, gj]
def delta(v, q): b = field(f"{v}_hist"); return np.stack([[field(f"{v}_{s}_{p}_{q}") / np.maximum(b, 5) * 100 for p in PERS] for s in SSPS])
cmip = {k: [R(delta(v, q), 1) for q in ("p10", "median", "p90")] for k, v in (("rx5", "rx5day"), ("rx1", "rx1day"))}
warm = [[float(np.nanmean(cm(f"tas_{s}_{p}_median"))) for p in PERS] for s in SSPS]

# ---------- sea level and storm tide ----------
pl = {int(l.split(";")[0]): (float(l.split(";")[2]), float(l.split(";")[1])) for l in open(ROOT / "us/psmsl_list.txt") if l.strip()}
LL = {nm_: pl[i] for nm_, i in TIDE.items()}
import xarray as xr
cd = xr.open_dataset(ROOT / "real/coastrp.nc"); cx_, cy_ = cd.station_x_coordinate.values, cd.station_y_coordinate.values
clv = np.stack([cd[f"storm_tide_rp_{r:04d}"].values for r in [1, 2, 5, 10, 25, 50, 100, 250, 500, 1000]], 1)
def tide_curve(lo, la):
    dd = np.hypot((cx_ - lo) * math.cos(math.radians(la)), cy_ - la); j_ = int(np.argmin(dd)); return R(clv[j_], 2), round(float(dd[j_]) * 111, 1)
sl = {}
for nm_, i in TIDE.items():
    p_ = RAW / f"ar6/{i}.json"
    if not p_.exists(): print("no AR6 file for", nm_); continue
    q_ = {x["scenario"]: x for x in json.load(open(p_)) if x["process"] == "total" and x["confidence"] == "medium"}
    if "ssp245" not in q_: print("no AR6 projection for", nm_); continue
    k_ = [q_["ssp245"]["year"].index(float(y)) for y in (2030, 2050, 2070, 2090)]
    h = [l.split(";") for l in (RAW / f"psmsl/{i}.txt").read_text().splitlines()] if (RAW / f"psmsl/{i}.txt").exists() else []
    h = [(int(a[0]), int(a[1])) for a in h if len(a) > 1 and int(a[1]) > 0]; tr = round(float(np.polyfit(*zip(*h), 1)[0]), 2) if len(h) > 15 else None
    curve, km = tide_curve(*LL[nm_]); sl[nm_] = dict(ll=LL[nm_], rpl=curve, km=km, trend=tr, years=len(h), proj=[[[q_[f"ssp{s}"][f"height_{p}"][j] for p in (17, 50, 83)] for j in k_] for s in SSPS])
gn = list(sl); gdist = np.array([[math.hypot((sl[g_]["ll"][0] - x) * COSL, sl[g_]["ll"][1] - y) * 111 for g_ in gn] for x, y in zip(D.lon, D.lat)])
gauge = gdist.argmin(1).tolist()
far = gdist.min(1) > 250                                     # inland and the Great Lakes: no tidal coast, so any coastal count is river
for b in range(4): bR[0, b] += np.where(far, bR[2, b], 0); bC[0, b] += np.where(far, bC[2, b], 0); bR[2, b] = np.where(far, 0, bR[2, b]); bC[2, b] = np.where(far, 0, bC[2, b])
# Where a city publishes its 1-in-100 floodplain, its share of buildings replaces Aqueduct's in that division (river bands scaled,
# their mix kept). Aqueduct's ~1 km cells put 30% of Toronto's buildings in the 1-in-100 river floodplain; TRCA's map has 0.7%.
CITY_F = ROOT.parents[1] / "data/validation/city_extent.csv"
CITYFP = []
if CITY_F.exists():
    for r in pd.read_csv(CITY_F).itertuples():
        if r.country != "ca" or r.division not in list(D.name): continue
        i = list(D.name).index(r.division); have = (bR[0, 0, i] + bC[0, 0, i]) / max(1, allb[i])
        if have > 0: m = r.share / have; bR[0, :, i] *= m; bC[0, :, i] *= m
        CITYFP.append(dict(i=i, city=r.city, aqueduct=round(float(have), 4), official=float(r.share), source=r.source))
        print(f"{r.city}: river floodplain share {have * 100:.1f}% -> {r.share * 100:.2f}% from the official map")
print("buildings by band, thousands (river, surface, coast):", [np.round((bR[k] + bC[k]).sum(1) / 1e3).tolist() for k in range(3)],
      f"; 1 in 100 or more often, river or sea: {(bR[0, 0] + bC[0, 0] + bR[2, 0] + bC[2, 0]).sum() / allb.sum() * 100:.1f}% of buildings")
coastal = (bR[2] + bC[2]).sum(0) > 0; ci = np.where(coastal)[0]
xy = np.c_[D.lon[ci] * 111 * COSL, D.lat[ci] * 111]; dist = np.hypot(*(xy[:, None] - xy[None]).transpose(2, 0, 1))
ev, evec = np.linalg.eigh(np.exp(-dist / 320)); top = np.argsort(ev)[::-1][:K]; LC = np.zeros((N, K)); LC[ci] = evec[:, top] * np.sqrt(np.maximum(ev[top], 0)) * .95
gl = []
for k, (la, lo) in GAUGES.items():
    p = RAW / f"glofas/{k}.json"
    if not p.exists(): continue
    q_ = json.load(open(p))["daily"]; s_ = pd.Series(q_["river_discharge"], pd.to_datetime(q_["time"])).astype(float); am = s_.groupby(s_.index.year).max().dropna()
    if len(am) < 10: continue
    gl.append(dict(n=k, ll=[lo, la], m=R(s_.groupby(s_.index.month).mean(), 0), gev=R(gev_fit(am.values[None])[0], 3), max=round(am.max()), ymax=int(am.idxmax())))

# ---------- divisions out ----------
d = {k: D[k].tolist() for k in ("code", "name", "nation", "state")}
for k, n in dict(lon=3, lat=3, area=0, pop=0, homes=0, nonres=0, urban=3, elev=0, coast=1, vres=0, vcom=0).items(): d[k] = R(D[k], n)
d |= dict(g1=R(g1, 3), g5=R(g5, 3), g10=R(g10, 3), cmip=cmip, warm=R(warm, 2), gauge=gauge, mr=R(mr, 0), bR=np.round(bR).astype(int).tolist(), bC=np.round(bC).astype(int).tolist(),
          L5=np.round(L5 * 1000).astype(int).tolist(), L1=np.round(L1 * 1000).astype(int).tolist(), LC=np.round(LC * 1000).astype(int).tolist(), sea=sl, rivers=gl,
          bands=BANDS, shape=SHAPE, ratio=round(RATIO, 3), deprat=round(DEPR, 3), cost=R(COSTM2, 0), sfha_us=round(float(sfha.mean()), 4), aq_us=round(float(fus.mean()), 4))
d["lambda"] = [2, 3, 1.5]; d["cal"] = CAL
d["cityfp"] = CITYFP
dump("divisions.json", d)

# ---------- sample portfolio: 2,500 real building records ----------
# Drawn from NRCan's exposure model in proportion to its building counts, each with its record's use, storeys, era and value per building,
# placed in its settlement area. Flood onsets are drawn from that settlement area's own Aqueduct shares; surface water from its division's rates.
TYPES = ["House, one storey", "House, two or more storeys", "Mobile home", "Apartment building", "Other residential", "Office or public", "Shop or service", "Industrial"]
def kind(o, fl):
    if o.startswith("RES1"): return 0 if fl <= 1 else 1
    if o.startswith("RES2"): return 2
    if o.startswith("RES3"): return 3
    if o.startswith("RES"): return 4
    if o.startswith(("COM1", "COM3", "COM8")): return 6
    if o.startswith(("IND", "COM2", "AGR")): return 7
    return 5
EPOCH = {"Pre-1973": 1960, "1974-1989": 1982, "1990-2004": 1997, "2005-2016": 2010, "Post-2016": 2019}
recs = con.sql(f"SELECT sauid, OccClass1 occ, OccType ot, NumFloors fl, BldEpoch ep, number n, structural + nonstructural v FROM '{BLD}' WHERE number > 0 AND structural > 0").df()
pick = pd.concat([recs[recs.ot == "RES"].sample(2150, weights="n", random_state=7), recs[recs.ot != "RES"].sample(350, weights="n", random_state=8)]).reset_index(drop=True)
spos = pd.Series(range(len(B)), index=B.sauid); j_ = pick.sauid.map(spos)
pick = pick[j_.notna()].reset_index(drop=True); j_ = j_.dropna().astype(int).values
A = []; br = lambda b: round(float(math.exp(rng.uniform(math.log(b[0]), math.log(b[1])))), 1)
for r, j in zip(pick.itertuples(), j_):
    i = int(B.i[j]); Ts = [-1, -1, -1]; rad = math.sqrt(B.km2[j]) / 2 / 111
    for k, src in ((0, "river"), (2, "coast")):
        pr = np.clip(ec[src][0][100][j] * RATIO * np.array(SHAPE[k]), 0, 1)
        if k == 2 and far[i]: continue
        b = int(np.searchsorted(np.cumsum(pr), rng.random(), side="right"))
        if b < 4 and (Ts[0] < 0 or k == 0): Ts[k] = br(BANDS[k][b])
    if far[i] and Ts[2] > 0: Ts[0], Ts[2] = max(Ts[0], Ts[2]), -1
    pr = np.array([(bR[1, b, i] + bC[1, b, i]) / max(1, allb[i]) for b in range(4)]); b = int(np.searchsorted(np.cumsum(pr), rng.random(), side="right"))
    if b < 4: Ts[1] = br(BANDS[1][b])
    x_ = B.lon[j] + rng.uniform(-rad, rad) / COSL; y_ = B.lat[j] + rng.uniform(-rad, rad)
    A.append([i, round(x_, 5), round(y_, 5), kind(r.occ, r.fl), EPOCH.get(r.ep, 0), round(r.v / r.n / 1e3), CAL["floor"], *Ts])
print("portfolio at risk by source:", [sum(a[7 + k] > 0 for a in A) for k in range(3)])
dump("portfolio.json", dict(types=TYPES, cols=["division", "lon", "lat", "type", "built", "value_k", "floor_m", "river_T", "surface_T", "coast_T"], a=A))

# ---------- past events: real daily rain on today's buildings ----------
# Each storm keeps only the rain in its own region (lon0, lat0, lon1, lat1), so a wet day elsewhere in the country does not count
EV = [("saguenay96", "Saguenay flood", 1996, "1996-07-17", "1996-07-22", (-75.5, 47, -69, 50)), ("alberta13", "Southern Alberta floods", 2013, "2013-06-18", "2013-06-24", (-115.4, 49, -110, 52.5)),
      ("toronto13", "Toronto storm", 2013, "2013-07-07", "2013-07-09", (-80.5, 43.2, -78.8, 44.2)), ("bc21", "British Columbia atmospheric rivers", 2021, "2021-11-12", "2021-11-17", (-125, 48.5, -119, 51.5)),
      ("novascotia23", "Nova Scotia floods", 2023, "2023-07-20", "2023-07-23", (-66.5, 43.3, -62, 46)), ("toronto24", "Toronto flash floods", 2024, "2024-07-14", "2024-07-17", (-80.5, 43.2, -78.8, 44.2))]
def gcdf(g_, x): return np.exp(-np.maximum(1 + g_[:, 2:] * (x - g_[:, :1]) / g_[:, 1:2], 1e-9) ** (-1 / g_[:, 2:]))
def ginv(g_, p): p = np.clip(p, 1e-6, .999); return g_[:, :1] + g_[:, 1:2] * ((-np.log(p)) ** -g_[:, 2:] - 1) / g_[:, 2:]
reps = []
for key, title, y, a, b, bx in EV:
    m = (days >= a) & (days <= b); inb = ((D.lon >= bx[0]) & (D.lon <= bx[2]) & (D.lat >= bx[1]) & (D.lat <= bx[3])).values[:, None]
    eq = np.maximum.accumulate(np.maximum.reduce([r5[:, m], ginv(g5, gcdf(g10, r10[:, m])), ginv(g5, gcdf(g30, wet(30, m))), ginv(g5, gcdf(g60, wet(60, m)))]), 1) * inb; rn = rain[:, m] * inb
    reps.append(dict(id=key, title=title, year=y, start=a, rain=np.round(rn).astype(int).T.tolist(), eq=np.round(eq).astype(int).T.tolist(), r1=np.round(np.maximum.accumulate(rn, 1)).astype(int).T.tolist()))
    rpy = np.where(inb[:, 0], 1 / (1 - gcdf(g5, eq[:, -1:]))[:, 0], 0)
    print(key, int(inb.sum()), "divisions; rarest 5-day rain, years:", round(float(rpy.max()), 0), "in", D.name[int(np.argmax(rpy))])
dump("replays.json", reps)

# ---------- city twins ----------
from city_bld import city_buildings
from glo30 import city_dem
# River stage at the 1-in-100 year flow above normal level (m), and standards of the main defences as return periods (river, sea):
# Winnipeg's Red River Floodway (expanded to about 1 in 700), Fraser River dikes (the 1894 flood, about 1 in 200), Calgary after 2013.
CITY_DEF = {"Toronto": (1.5, [100, 0]), "Montreal": (1.5, [100, 0]), "Vancouver": (1.5, [200, 50]), "Calgary": (3.0, [100, 0]), "Winnipeg": (6.0, [700, 0])}
def occurrence(p): a = np.asarray(Image.open(p).convert("RGBA")).astype(float); return np.repeat(np.where(a[..., 3] > 0, np.clip(1 - a[..., 0] / 255, .01, 1), 0)[..., None], 3, 2)
cities = []
for nm_, (lon_, lat_, kind_, gname) in CITIES.items():
    def mosaic(src, z, n, read):
        hx, hy = tile(lon_, lat_, z); h_ = 2 ** (z - 11); xa, ya = int(hx - h_), int(hy - h_); A_ = np.zeros((n * 256, n * 256, 3))
        for p in glob.glob(str(RAW / f"city/{nm_}/{src}_*")):
            x, y = map(int, pathlib.Path(p).stem.split("_")[1:]); i, j = y - ya, x - xa
            if 0 <= i < n and 0 <= j < n: A_[i * 256:(i + 1) * 256, j * 256:(j + 1) * 256] = read(p)
        a, b = int((hy - h_ - ya) * 256), int((hx - h_ - xa) * 256); s_ = int(2 * h_ * 256); return A_[a:a + s_, b:b + s_]
    e = city_dem(RAW / f"city/{nm_}", lon_, lat_)      # Copernicus GLO-30 (pipeline/glo30.py); Terrain Tiles (SRTM, CDEM) before
    img = Image.open(ROOT_S2 / f"{nm_}.png").convert("RGB"); img.save(OUT / f"city_{nm_.replace(' ', '_')}.jpg", quality=80)
    fine = ndi.maximum_filter(mosaic("gsf", 13, 9, occurrence)[..., 0], 5)
    occ = np.maximum(mosaic("gsw", 11, 3, occurrence)[..., 0], np.asarray(Image.fromarray(fine.astype("f4")).resize((512, 512), Image.NEAREST)))
    cut = .5 if kind_ == "coast" else .01
    water = ndi.binary_closing(occ >= cut) | (occ >= cut) | ((e <= -1) & (occ > 0)); e = np.maximum(e, -2)
    es = ndi.gaussian_filter(np.where(water, np.maximum(e, 0), e), 1.6)
    low = ndi.gaussian_filter(ndi.percentile_filter(es, 8, size=31), 8); rel_ = np.maximum(es - low, 0)
    lb, _ = ndi.label(ndi.binary_closing(water, iterations=4) | water); sz = np.bincount(lb.ravel()); sz[0] = 0; main_ = (sz[lb] > (400 if kind_ == "coast" else max(150, sz.max() * .5))) & (lb > 0); dw = ndi.distance_transform_edt(~main_)     # river cities: the main river or lake only, not upstream reservoirs and ponds that sit above the land
    if kind_ == "river":
        # Water level: the lowest terrain height over the main water within about 1 km (bridges and banks read high in the DEM, never low)
        wl = ndi.minimum_filter(np.where(main_, es, 1e9), size=21); wl = np.where(main_, wl, 1e9)
        ii = ndi.distance_transform_edt(~main_, return_distances=False, return_indices=True); rel_ = np.maximum(es - wl[tuple(ii)], 0)
    fn = nm_.replace(" ", "_"); rgpng(np.maximum(es + 5, 0) * 20, f"dem_{fn}.png")
    Image.fromarray(np.dstack([np.clip(rel_ * 10, 0, 255), np.clip(dw, 0, 255), np.where(water, 255, np.clip(occ * 250, 0, 250))]).astype("u1")).save(OUT / f"hyd_{fn}.png", optimize=True)
    Bc = city_buildings(nm_, lon_, lat_, COSTM2, 1e6)
    mpp = 156543.03 * math.cos(math.radians(lat_)) / 2 ** 11; x, y = px(lon_, lat_); v = ids[int(y), int(x)]; dd = int(v) - 1 if v else int(np.argmin(np.hypot(D.lon - lon_, D.lat - lat_)))
    st, sop = CITY_DEF[nm_]
    cities.append(dict(n=nm_, f=fn, ll=[lon_, lat_], kind=kind_, mpp=round(mpp, 1), d=dd, gauge=gname, stage100=st, sop=sop, a=Bc)); print(nm_, "water", round(water.mean(), 2), "division", D.name[dd])
dump("cities.json", cities)
