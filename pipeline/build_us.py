"""Turn data/raw/us into the compact files the US flood model loads from public/data/us. Contiguous US, by county.

Everything here is real data or is drawn from the distribution of real data:
  counties and population (Census), every structure's use, value, floor height and FEMA flood zone (USACE National Structure
  Inventory 2022), FEMA flood zones at sampled points (National Flood Hazard Layer), daily rain (NASA POWER), CMIP6 changes
  (World Bank CCKP), sea level (PSMSL, IPCC AR6), storm tides (COAST-RP), river flow (GloFAS) and FEMA's National Risk Index
  for comparison. Surface water has no national map, so its counts follow England's mapped rates for the same urban share.
Draws use a fixed seed. Run: .venv/bin/python pipeline/build_us.py
"""
import glob, json, math, pathlib
import numpy as np, pandas as pd, shapefile
from PIL import Image, ImageDraw
from scipy import ndimage as ndi, stats
from scipy.special import gamma
from shapely.geometry import shape
from fetch import RAW as ROOT, tile, get
from fetch_us import BOX, CITIES, GAUGES, TIDE
import fema

RAW = ROOT / "us"; OUT = ROOT.parents[1] / "public/data/us"; OUT.mkdir(parents=True, exist_ok=True)
UKD = ROOT.parents[1] / "public/data/uk/lads.json"
ROOT_S2 = ROOT / "s2"
rng = np.random.default_rng(7)
LON0, LAT0, LON1, LAT1 = BOX; PPD = 40                       # pixels per degree, about 2.8 by 2.2 km
W, H = round((LON1 - LON0) * PPD), round((LAT1 - LAT0) * PPD)
SSPS, PERS = (126, 245, 370, 585), (2020, 2040, 2060, 2080)
COSL = math.cos(math.radians(37))
px = lambda lon, lat: ((np.asarray(lon) - LON0) / (LON1 - LON0) * W, (LAT1 - np.asarray(lat)) / (LAT1 - LAT0) * H)
R = lambda a, n=2: np.round(np.asarray(a, float), n).tolist()
def dump(name, o): s = json.dumps(o, separators=(",", ":")); (OUT / name).write_text(s); print(f"us/{name} {len(s)/1e3:.0f} KB")
def rgpng(a, name):
    a = np.clip(np.round(a), 0, 65535).astype("u2"); Image.fromarray(np.dstack([a >> 8, a & 255, a * 0]).astype("u1")).save(OUT / name, optimize=True)
def decode(p): a = np.asarray(Image.open(p).convert("RGB")).astype(float); return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768

# Likelihood bands, return periods in years, by source. Rivers and coast follow FEMA's zones: inside the 1% zone (A, V), the 0.2% zone
# or behind a levee. Surface water uses the Environment Agency's bands, because its counts are transferred from England.
BANDS = [[[10, 100], [100, 500], [500, 1000], [1000, 10000]], [[3, 30], [30, 100], [100, 1000], [1000, 10000]], [[10, 100], [100, 500], [500, 1000], [1000, 10000]]]
REGION = {"Northeast": "09 23 25 33 44 50 34 36 42", "Midwest": "17 18 26 39 55 19 20 27 29 31 38 46",
          "South": "10 11 12 13 24 37 45 51 54 01 21 28 47 05 22 40 48", "West": "04 08 16 30 32 35 49 56 06 41 53"}
REGION = {s: k for k, v in REGION.items() for s in v.split()}

# ---------- counties ----------
sf = shapefile.Reader(str(RAW / "counties2020.zip")); fl = [f[0] for f in sf.fields[1:]]
rows = [dict(zip(fl, r.record)) | {"geom": shape(r.shape.__geo_interface__).buffer(0)} for r in sf.iterShapeRecords()]
rows = [r for r in rows if r["STATEFP"] in REGION]
D = pd.DataFrame(dict(code=[r["GEOID"] for r in rows], name=[f'{r["NAMELSAD"]}, {r["STUSPS"]}' for r in rows], state=[r["STUSPS"] for r in rows],
                      nation=[REGION[r["STATEFP"]] for r in rows]))
geo = [r["geom"] for r in rows]; rp = [g.representative_point() for g in geo]; D["lon"] = [p.x for p in rp]; D["lat"] = [p.y for p in rp]
N = len(D); print(N, "counties")
pop = pd.read_csv(RAW / "pop.csv", encoding="latin-1", dtype={"STATE": str, "COUNTY": str}); pop = pop[pop.SUMLEV == 50]
D["pop"] = D.code.map(pd.Series(pop.POPESTIMATE2023.values, index=(pop.STATE + pop.COUNTY).values))
ids = Image.new("I", (W, H), 0); dr = ImageDraw.Draw(ids)
def burn(g, v):
    for poly in getattr(g, "geoms", [g]):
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
sea = (dem <= 0) & (ids == 0); lab, _ = ndi.label(sea); big = np.argsort(np.bincount(lab[sea]))[::-1][:2]; sea = np.isin(lab, big) & sea   # Atlantic-Gulf and Pacific
dsea = ndi.distance_transform_edt(~sea) * kmpx
pos = np.maximum(dem, 0); relief = pos - ndi.minimum_filter(pos, 3)
valley = np.exp(-relief / 12) * (.45 + .55 * np.exp(-driv / 6)) * np.exp(-pos / 120)
idx = np.arange(1, N + 1); sel = lambda a, fn: np.asarray(fn(a, ids, idx))
D["elev"] = sel(dem, ndi.median); D["coast"] = sel(dsea, ndi.minimum)
lowland = ((dem < 5) & (dsea < 12) & (ids > 0)).astype(float)
D["tf"] = np.clip(sel(valley, ndi.mean), .004, .5); D["tl"] = np.where(D.coast < 6, np.clip(sel(lowland, ndi.mean) * 1.6, .002, .6), 0)
D["flat"] = sel(np.exp(-relief / 25), ndi.mean)

# ---------- buildings: National Structure Inventory ----------
ag = pd.concat([pd.read_parquet(p) for p in glob.glob(str(RAW / "nsi/agg_*.parquet"))]); ag["i"] = ag.cty.map(pd.Series(range(N), index=D.code))
print("NSI structures outside the county map:", int(ag[ag.i.isna()].n.sum()))
ag = ag[ag.i.notna()]; ag["i"] = ag.i.astype(int); res = ag.cat == "RES"
cnt = lambda m: np.bincount(ag.i[m], ag.n[m], N); val = lambda m: np.bincount(ag.i[m], ag.val[m], N)
D["homes"] = cnt(res); D["nonres"] = cnt(~res); D["vres"] = val(res) / 1e6; D["vcom"] = val(~res) / 1e6      # US$ million
sq = lambda m: np.bincount(ag.i[m], ag.sqft[m], N)
COSTM2 = [float(val(m).sum() / sq(m).sum() * 10.764) for m in (res, ag.cat.isin(["COM", "PUB"]), ag.cat == "IND")]   # US$ per m2 of floor
for k in ("pop",):
    miss = D[k].isna(); D.loc[miss, k] = D.homes[miss] * (D[k].sum() / D.homes[~miss].sum())   # Connecticut's 2020 counties: homes x US persons per home
D["dens"] = D["pop"] / D["area"]; D["urban"] = np.clip((np.log10(D.dens) - 1.6) / 2.2, .03, 1)
print("homes", round(D.homes.sum() / 1e6, 1), "m, others", round(D.nonres.sum() / 1e6, 1), "m; value", round(D.vres.sum() / 1e6, 1), "+", round(D.vcom.sum() / 1e6, 1), "$tn; $/m2", [round(c) for c in COSTM2])
zA = lambda m: cnt(m & (ag.zg == "A")); zV = lambda m: cnt(m & (ag.zg == "V"))
aR, aC, vR, vC = zA(res), zA(~res), zV(res), zV(~res)
st_sfha = pd.Series(aR + aC + vR + vC).groupby(D.state).sum(); no_map = set(st_sfha[st_sfha == 0].index); print("states with no FEMA zones in the inventory:", no_map)
D["est"] = D.state.isin(no_map).astype(int).values

# FEMA's map at sampled structures: buildings in the 0.2% zone or behind a levee, for each one in a 1% zone, by region.
smp = pd.concat([pd.read_parquet(p) for p in glob.glob(str(RAW / "nsi/sample_*.parquet"))]).reset_index(drop=True)
smp["i"] = smp.cty.map(pd.Series(range(N), index=D.code)); smp = smp[smp.i.notna()].reset_index(drop=True); smp["i"] = smp.i.astype(int)
zq = fema._load(); smp["fz"] = [zq.get((round(x, 5), round(y, 5)), {}).get("z") for x, y in zip(smp.x, smp.y)]
q = smp[smp.fz.notna()]; qx = q[q.zg == "X"]; share_x = len(smp[smp.zg == "X"]) / len(smp)
agree = (q[q.zg.isin(["A", "V"])].fz.isin(["A", "V"])).mean()
X2 = {}
for reg in sorted(set(D.nation)):
    qq = qx[qx.i.map(D.nation) == reg]; sx = smp[smp.i.map(D.nation) == reg]
    p2 = qq.fz.isin(["X2", "XL"]).mean(); X2[reg] = float(p2 * (sx.zg == "X").sum() / max(1, sx.zg.isin(["A", "V"]).sum()))
print("NSI 1% zones that FEMA's current map also puts in a 1% zone:", round(agree * 100), "%; 0.2% or levee per 1% zone, by region:", {k: round(v, 2) for k, v in X2.items()})
FLOOR = float(np.clip(smp[smp.zg.isin(["A", "V"])].found_ht.mean() * .3048, .15, 1))
# Depth at the 1-in-100 flood, from FEMA's base flood elevation less the structure's ground elevation (both NAVD88), at sampled
# structures in the 1% zone. Water at a building grows as c * v^shape with v = ln(event / onset return period), onsets spread evenly in
# log return period over 10 to 100 years, so the median 1-in-100 depth is c * median(v)^shape with median(v) = ln(10) / 2.
qb = q[q.fz.isin(["A", "V"])].copy(); qb["bfe"] = [zq[(round(x, 5), round(y, 5))]["bfe"] for x, y in zip(qb.x, qb.y)]
qb = qb[qb.bfe.notna() & qb.grnd_elv_m.notna()]; qb["dep"] = qb.bfe * .3048 - qb.grnd_elv_m
DEP = {z: float(qb[qb.fz == z].dep.median()) for z in ("A", "V")}; vm = math.log(10) / 2
coastV = (vR + vC).sum() / max(1, (vR + vC).sum() + ((aR + aC) * np.where(D.coast < 6, D.tl / np.maximum(D.tf + D.tl, 1e-9), 0)).sum())
SH = [.5, .5, 1]       # river and surface: concave, so water rises fast past the onset, then slowly (FEMA's 0.2% level is typically a few tenths of a metre above the 1%)
CAL = dict(floor=round(FLOOR, 2), river=round(DEP["A"] / vm ** SH[0], 3), coast=round((DEP["A"] * (1 - coastV) + DEP["V"] * coastV) / vm ** SH[2], 3),
           surface=.45, shapes=SH)       # surface: no national depth map; set so that about a third of loss falls outside FEMA's 1% zones, as in NFIP claims 2014-2024
CAL["slrDepth"] = CAL["coast"] * SH[2]
print("mean floor height in the 1% zone", round(FLOOR, 2), "m; median 1-in-100 depth, m:", {k: round(v, 2) for k, v in DEP.items()}, "from", len(qb), "structures; constants", CAL)

# Surface water: England's mapped counts per building for the same urban share and flatness (the Environment Agency's surface water
# map is the only national one of its kind). Each band is a rate per building, times the county's own buildings.
uk = json.load(open(UKD)); eng = np.array(uk["nation"]) == "England"; ub = np.array(uk["homes"]) + np.array(uk["nonres"])
uk_ts = (.06 + .16 * np.array(uk["urban"]) + .035)
rate = [(np.array(uk["bR"][1][b]) + np.array(uk["bC"][1][b]))[eng].sum() / (uk_ts * ub)[eng].sum() for b in range(4)]
ts = (.06 + .16 * D.urban + .5 * D.flat * .1).values
allb = (D.homes + D.nonres).values; hs = D.homes.values / np.maximum(1, allb)
cf = np.where(D.coast < 6, D.tl / np.maximum(D.tf + D.tl, 1e-9), 0)        # share of a county's A-zone risk that is the sea, from terrain
bR = np.zeros((3, 4, N)); bC = np.zeros((3, 4, N)); x2 = D.nation.map(X2).values
bR[0, 0], bC[0, 0] = aR * (1 - cf), aC * (1 - cf); bR[2, 0], bC[2, 0] = vR + aR * cf, vC + aC * cf
for k in (0, 2): bR[k, 1], bC[k, 1] = bR[k, 0] * x2, bC[k, 0] * x2
for b in range(4): sw = rate[b] * ts * allb; bR[1, b], bC[1, b] = sw * hs, sw * (1 - hs)
# Counties in states the inventory has no zones for: river counts follow the terrain, scaled to the rest of the country.
est = D.est.values == 1
if est.any():
    for b in range(2):
        a = (bR[0, b] + bC[0, b])[~est].sum() / (D.tf.values * allb)[~est].sum(); e_ = a * D.tf.values * allb
        bR[0, b] = np.where(est, e_ * hs, bR[0, b]); bC[0, b] = np.where(est, e_ * (1 - hs), bC[0, b])
print("buildings by band, millions (river, surface, coast):", [np.round((bR[k] + bC[k]).sum(1) / 1e6, 2).tolist() for k in range(3)])

# ---------- rain: NASA POWER daily ----------
def gev_fit(X, prior=.1):
    x = np.sort(X, 1); n = x.shape[1]; j = np.arange(n)
    b0 = x.mean(1); b1 = (x * j / (n - 1)).mean(1); b2 = (x * j * (j - 1) / ((n - 1) * (n - 2))).mean(1)
    l1, l2, t3 = b0, 2 * b1 - b0, (6 * b2 - 6 * b1 + b0) / (2 * b1 - b0)
    c = 2 / (3 + t3) - math.log(2) / math.log(3); xi = np.clip(.4 * -(7.859 * c + 2.9554 * c * c) + .6 * prior, -.2, .3)
    xi = np.where(abs(xi) < .01, .01, xi); g = gamma(1 - xi); sc = l2 * xi / (g * (2 ** xi - 1))
    return np.stack([l1 - sc * (g - 1) / xi, sc, xi], 1)
days = pd.date_range("1981-01-01", "2024-12-31"); yr = days.year.values; Y = np.arange(1981, 2025)
boxes = sorted({tuple(map(float, pathlib.Path(f).stem.split("_")[:2])) for f in glob.glob(str(RAW / "power/*.npz"))})
pts = []
for b in boxes: xy = np.load(RAW / f"power/{b[0]}_{b[1]}_1981.npz")["xy"]; pts += [(b, j, *p) for j, p in enumerate(xy)]
P = np.array([p[2:] for p in pts]); near = np.array([int(np.argmin(((P[:, 0] - lo) * COSL) ** 2 + (P[:, 1] - la) ** 2)) for lo, la in zip(D.lon, D.lat)])
use = sorted(set(near)); rain_u = np.zeros((len(use), len(days)), "f4")
for k, u in enumerate(use):
    b, j = pts[u][0], pts[u][1]; s = []
    for y in Y: s.append(np.load(RAW / f"power/{b[0]}_{b[1]}_{y}.npz")["v"][j])
    v = np.concatenate(s).astype("f4") / 10; v[v < 0] = np.nan; rain_u[k] = np.where(np.isnan(v), np.nanmean(v), v)
rain = rain_u[[use.index(n) for n in near]]; print(len(use), "rain cells for", N, "counties")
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
glat = np.arange(24, 50.01, .25); glon = np.arange(-125.5, -66.24, .25)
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
get("https://psmsl.org/data/obtaining/rlr.annual.data/filelist.txt", "us/psmsl_list.txt")
pl = {int(l.split(";")[0]): (float(l.split(";")[2]), float(l.split(";")[1])) for l in open(RAW / "psmsl_list.txt") if l.strip()}
LL = {nm: pl[i] for nm, i in TIDE.items()}
import xarray as xr
cd = xr.open_dataset(ROOT / "real/coastrp.nc"); cx_, cy_ = cd.station_x_coordinate.values, cd.station_y_coordinate.values
clv = np.stack([cd[f"storm_tide_rp_{r:04d}"].values for r in [1, 2, 5, 10, 25, 50, 100, 250, 500, 1000]], 1)
def tide_curve(lo, la):
    dd = np.hypot((cx_ - lo) * math.cos(math.radians(la)), cy_ - la); j_ = int(np.argmin(dd)); return R(clv[j_], 2), round(float(dd[j_]) * 111, 1)
sl = {}
for nm, i in TIDE.items():
    q_ = {x["scenario"]: x for x in json.load(open(RAW / f"ar6/{i}.json")) if x["process"] == "total" and x["confidence"] == "medium"}
    if "ssp245" not in q_: print("no AR6 projection for", nm); continue
    k_ = [q_["ssp245"]["year"].index(float(y)) for y in (2030, 2050, 2070, 2090)]
    h = [l.split(";") for l in (RAW / f"psmsl/{i}.txt").read_text().splitlines()] if (RAW / f"psmsl/{i}.txt").exists() else []
    h = [(int(a[0]), int(a[1])) for a in h if len(a) > 1 and int(a[1]) > 0]; tr = round(float(np.polyfit(*zip(*h), 1)[0]), 2) if len(h) > 15 else None
    curve, km = tide_curve(*LL[nm]); sl[nm] = dict(ll=LL[nm], rpl=curve, km=km, trend=tr, years=len(h), proj=[[[q_[f"ssp{s}"][f"height_{p}"][j] for p in (17, 50, 83)] for j in k_] for s in SSPS])
gn = list(sl); gdist = np.array([[math.hypot((sl[g]["ll"][0] - x) * COSL, sl[g]["ll"][1] - y) * 111 for g in gn] for x, y in zip(D.lon, D.lat)])
gauge = gdist.argmin(1).tolist()
far = gdist.min(1) > 250                                     # Great Lakes and inland: no tidal coast, so any coastal count is river
for b in range(4): bR[0, b] += np.where(far, bR[2, b], 0); bC[0, b] += np.where(far, bC[2, b], 0); bR[2, b] = np.where(far, 0, bR[2, b]); bC[2, b] = np.where(far, 0, bC[2, b])
coastal = (bR[2] + bC[2]).sum(0) > 0; ci = np.where(coastal)[0]
xy = np.c_[D.lon[ci] * 111 * COSL, D.lat[ci] * 111]; dist = np.hypot(*(xy[:, None] - xy[None]).transpose(2, 0, 1))
ev, evec = np.linalg.eigh(np.exp(-dist / 320)); top = np.argsort(ev)[::-1][:K]; LC = np.zeros((N, K)); LC[ci] = evec[:, top] * np.sqrt(np.maximum(ev[top], 0)) * .95
gl = []
for k, (la, lo) in GAUGES.items():
    p = RAW / f"glofas/{k}.json"
    if not p.exists(): continue
    q_ = json.load(open(p))["daily"]; s_ = pd.Series(q_["river_discharge"], pd.to_datetime(q_["time"])).astype(float); am = s_.groupby(s_.index.year).max().dropna()
    gl.append(dict(n=k, ll=[lo, la], m=R(s_.groupby(s_.index.month).mean(), 0), gev=R(gev_fit(am.values[None])[0], 3), max=round(am.max()), ymax=int(am.idxmax())))

# ---------- FEMA National Risk Index, for comparison ----------
nri = pd.DataFrame(json.load(open(RAW / "nri.json"))).set_index("STCOFIPS")
D["nri"] = (D.code.map(nri.IFLD_EALB).fillna(0) + D.code.map(nri.CFLD_EALB).fillna(0)) / 1e6
D["nriv"] = D.code.map(nri.BUILDVALUE).fillna(0) / 1e6
print("NRI flood loss to buildings, matched counties: $", round(D.nri.sum() / 1e3, 1), "bn a year on $", round(D.nriv.sum() / 1e6, 1), "tn")

# ---------- counties out ----------
d = {k: D[k].tolist() for k in ("code", "name", "nation", "state")}
for k, n in dict(lon=3, lat=3, area=0, pop=0, homes=0, nonres=0, urban=3, elev=0, coast=1, vres=0, vcom=0, est=0, nri=2).items(): d[k] = R(D[k], n)
d |= dict(g1=R(g1, 3), g5=R(g5, 3), g10=R(g10, 3), cmip=cmip, warm=R(warm, 2), gauge=gauge, mr=R(mr, 0), bR=np.round(bR).astype(int).tolist(), bC=np.round(bC).astype(int).tolist(),
          L5=np.round(L5 * 1000).astype(int).tolist(), L1=np.round(L1 * 1000).astype(int).tolist(), LC=np.round(LC * 1000).astype(int).tolist(), sea=sl, rivers=gl,
          bands=BANDS, lambda_=None, x2=X2, sfha_agree=round(float(agree), 3), floor=round(FLOOR, 2), cost=R(COSTM2, 0))
d["lambda"] = [2, 3, 1.5]; del d["lambda_"]; d["cal"] = CAL; d["dep100"] = {k: round(v, 2) for k, v in DEP.items()}
dump("counties.json", d)

# ---------- sample portfolio: 2,500 real structures ----------
# Drawn at random from the National Structure Inventory, with their own use, value, floor height and build year. Each one's FEMA zone
# is read from FEMA's current map at its point; its flood onset falls at random within that zone's band. Surface water is drawn
# from its county's rates.
TYPES = ["House, one storey", "House, two or more storeys", "Manufactured home", "Apartment building", "Other residential", "Office or public", "Shop or service", "Industrial"]
def kind(o):
    if o.startswith("RES1"): return 0 if "-1S" in o else 1
    if o.startswith("RES2"): return 2
    if o.startswith("RES3"): return 3
    if o.startswith("RES"): return 4
    if o.startswith(("COM1", "COM3", "COM8")): return 6
    if o.startswith(("IND", "COM2", "AGR")): return 7
    return 5
pool_ = smp[smp.val_struct > 0]
pick = pd.concat([pool_[pool_.cat == "RES"].sample(2150, random_state=7), pool_[pool_.cat != "RES"].sample(350, random_state=8)]).reset_index(drop=True)
fz = fema.zones(list(zip(pick.x, pick.y)))
A = []; br = lambda b: round(float(math.exp(rng.uniform(math.log(b[0]), math.log(b[1])))), 1)
for r, z in zip(pick.itertuples(), fz):
    i = int(r.i); zz = (z or {}).get("z") or ("A" if r.zg == "A" else "V" if r.zg == "V" else ""); Ts = [-1, -1, -1]
    if zz in ("A", "V"): Ts[2 if zz == "V" or (coastal[i] and rng.random() < cf[i]) else 0] = br(BANDS[0][0])
    elif zz in ("X2", "XL"): Ts[2 if coastal[i] and rng.random() < cf[i] else 0] = br(BANDS[0][1])
    pr = np.array([(bR[1, b, i] + bC[1, b, i]) / max(1, allb[i]) for b in range(4)]); u = rng.random(); b = int(np.searchsorted(np.cumsum(pr), u, side="right"))
    if b < 4: Ts[1] = br(BANDS[1][b])
    A.append([i, round(r.x, 5), round(r.y, 5), kind(r.occtype), int(r.med_yr_blt or 0), round(r.val_struct / 1e3), round(float(r.found_ht or 0) * .3048, 2), *Ts, zz])
print("portfolio at risk by source:", [sum(a[7 + k] > 0 for a in A) for k in range(3)], "FEMA zones:", pd.Series([a[10] for a in A]).value_counts().to_dict())
dump("portfolio.json", dict(types=TYPES, cols=["county", "lon", "lat", "type", "built", "value_k", "floor_m", "river_T", "surface_T", "coast_T", "zone"], a=A))

# ---------- past events: real daily rain on today's buildings ----------
EV = [("flood93", "Great Flood of 1993", 1993, "1993-06-20", "1993-07-31"), ("louisiana16", "Louisiana floods", 2016, "2016-08-10", "2016-08-17"),
      ("harvey17", "Hurricane Harvey", 2017, "2017-08-24", "2017-09-03"), ("florence18", "Hurricane Florence", 2018, "2018-09-12", "2018-09-20"),
      ("midwest19", "Midwest floods", 2019, "2019-03-10", "2019-03-24"), ("helene24", "Hurricane Helene", 2024, "2024-09-23", "2024-09-30")]
def gcdf(g, x): return np.exp(-np.maximum(1 + g[:, 2:] * (x - g[:, :1]) / g[:, 1:2], 1e-9) ** (-1 / g[:, 2:]))
def ginv(g, p): p = np.clip(p, 1e-6, .999); return g[:, :1] + g[:, 1:2] * ((-np.log(p)) ** -g[:, 2:] - 1) / g[:, 2:]
reps = []
for key, title, y, a, b in EV:
    m = (days >= a) & (days <= b)
    eq = np.maximum.accumulate(np.maximum.reduce([r5[:, m], ginv(g5, gcdf(g10, r10[:, m])), ginv(g5, gcdf(g30, wet(30, m))), ginv(g5, gcdf(g60, wet(60, m)))]), 1)
    reps.append(dict(id=key, title=title, year=y, start=a, rain=np.round(rain[:, m]).astype(int).T.tolist(), eq=np.round(eq).astype(int).T.tolist(), r1=np.round(np.maximum.accumulate(rain[:, m], 1)).astype(int).T.tolist()))
    print(key, "rarest 5-day rain, years:", round(float((1 / (1 - gcdf(g5, eq[:, -1:]))).max()), 0), "in", D.name[int(np.argmax(1 / (1 - gcdf(g5, eq[:, -1:]))))])
from replay_surge import county_tide                       # storm tide the gauges recorded in the hurricanes (cached station peaks)
dcounty = json.load(open(OUT / "counties.json"))
from replay_flow import county_flow                         # river crests at USGS gauges (cached peak records)
for r in reps: r["flow"] = county_flow(dcounty, r["id"], r["start"], str((pd.Timestamp(r["start"]) + pd.Timedelta(days=len(r["eq"]) - 1)).date()), len(r["eq"]))
for r in reps: r["tide"] = county_tide(dcounty, r["id"], r["start"], str((pd.Timestamp(r["start"]) + pd.Timedelta(days=len(r["eq"]) - 1)).date()))
dump("replays.json", reps)

# ---------- city twins ----------
from city_bld import city_buildings
# River stage at the 1-in-100 year flow above normal level (m), and standards of the main defences as return periods (river, sea).
CITY_DEF = {"New York": (1.0, [100, 10]), "Miami": (.6, [25, 10]), "New Orleans": (1.5, [500, 100]), "Houston": (4.0, [25, 0]), "Sacramento": (3.5, [100, 0])}
def occurrence(p): a = np.asarray(Image.open(p).convert("RGBA")).astype(float); return np.repeat(np.where(a[..., 3] > 0, np.clip(1 - a[..., 0] / 255, .01, 1), 0)[..., None], 3, 2)
cities = []
for nm, (lon_, lat_, kind_, gname) in CITIES.items():
    def mosaic(src, z, n, read):
        hx, hy = tile(lon_, lat_, z); h_ = 2 ** (z - 11); xa, ya = int(hx - h_), int(hy - h_); A_ = np.zeros((n * 256, n * 256, 3))
        for p in glob.glob(str(RAW / f"city/{nm}/{src}_*")):
            x, y = map(int, pathlib.Path(p).stem.split("_")[1:]); i, j = y - ya, x - xa
            if 0 <= i < n and 0 <= j < n: A_[i * 256:(i + 1) * 256, j * 256:(j + 1) * 256] = read(p)
        a, b = int((hy - h_ - ya) * 256), int((hx - h_ - xa) * 256); s_ = int(2 * h_ * 256); return A_[a:a + s_, b:b + s_]
    e = mosaic("dem", 11, 3, lambda p: np.repeat(decode(p)[..., None], 3, 2))[..., 0]
    img = Image.open(ROOT_S2 / f"{nm}.png").convert("RGB"); img.save(OUT / f"city_{nm.replace(' ', '_')}.jpg", quality=80)
    fine = ndi.maximum_filter(mosaic("gsf", 13, 9, occurrence)[..., 0], 5)
    occ = np.maximum(mosaic("gsw", 11, 3, occurrence)[..., 0], np.asarray(Image.fromarray(fine.astype("f4")).resize((512, 512), Image.NEAREST)))
    cut = .5 if kind_ == "coast" else .01
    water = ndi.binary_closing(occ >= cut) | (occ >= cut) | ((e <= -1) & (occ > 0)); e = np.maximum(e, -2)
    es = ndi.gaussian_filter(np.where(water, np.maximum(e, 0), e), 1.6)
    low = ndi.gaussian_filter(ndi.percentile_filter(es, 8, size=31), 8); rel_ = np.maximum(es - low, 0)
    lb, _ = ndi.label(ndi.binary_closing(water, iterations=4) | water); sz = np.bincount(lb.ravel()); sz[0] = 0; main_ = (sz[lb] > (400 if kind_ == "coast" else 150)) & (lb > 0); dw = ndi.distance_transform_edt(~main_)
    if kind_ == "river":
        ii = ndi.distance_transform_edt(~main_, return_distances=False, return_indices=True); rel_ = np.maximum(es - ndi.median_filter(es, 3)[tuple(ii)], 0)
    fn = nm.replace(" ", "_"); rgpng(np.maximum(es + 5, 0) * 20, f"dem_{fn}.png")
    Image.fromarray(np.dstack([np.clip(rel_ * 10, 0, 255), np.clip(dw, 0, 255), np.where(water, 255, np.clip(occ * 250, 0, 250))]).astype("u1")).save(OUT / f"hyd_{fn}.png", optimize=True)
    B = city_buildings(nm, lon_, lat_, COSTM2, 1e6)
    mpp = 156543.03 * math.cos(math.radians(lat_)) / 2 ** 11; x, y = px(lon_, lat_); v = ids[int(y), int(x)]; dd = int(v) - 1 if v else int(np.argmin(np.hypot(D.lon - lon_, D.lat - lat_)))
    st, sop = CITY_DEF[nm]
    cities.append(dict(n=nm, f=fn, ll=[lon_, lat_], kind=kind_, mpp=round(mpp, 1), d=dd, gauge=gname, stage100=st, sop=sop, a=B)); print(nm, "water", round(water.mean(), 2), "county", D.name[dd])
dump("cities.json", cities)
