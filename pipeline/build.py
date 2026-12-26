"""Turn data/raw into the compact files the app loads from public/data.

Anything synthetic is generated here with a fixed seed and is listed as synthetic in meta.json.
"""
import glob, io, json, math, pathlib, re
import numpy as np, pandas as pd, shapefile
from PIL import Image, ImageDraw
from scipy import ndimage as ndi, stats
from scipy.special import gamma
from shapely.geometry import shape, Point
from fetch import RAW, CITIES, GAUGES, TIDE, tile

OUT = RAW.parents[1] / "public/data"; OUT.mkdir(parents=True, exist_ok=True)
ROOT_S2 = pathlib.Path(__file__).resolve().parents[1] / "data/raw/s2"
rng = np.random.default_rng(42)
LON0, LON1, LAT0, LAT1 = 67.5, 98.0, 6.0, 37.6
W, H = 1952, 2022                                   # national raster, 64 px per degree
SSPS, PERS = (126, 245, 370, 585), (2020, 2040, 2060, 2080)
px = lambda lon, lat: ((np.asarray(lon) - LON0) / (LON1 - LON0) * W, (LAT1 - np.asarray(lat)) / (LAT1 - LAT0) * H)
def dump(name, o): 
    s = json.dumps(o, separators=(",", ":")); (OUT / name).write_text(s); print(f"{name} {len(s)/1e3:.0f} KB")
R = lambda a, n=2: np.round(np.asarray(a, float), n).tolist()
def rgpng(a, name):                                 # 16-bit raster packed in R (high) and G (low)
    a = np.clip(np.round(a), 0, 65535).astype("u2")
    Image.fromarray(np.dstack([a >> 8, a & 255, a * 0]).astype("u1")).save(OUT / name, optimize=True)

# ---------- districts ----------
sf = shapefile.Reader(str(RAW / "dist/d.shp"), encoding="latin1")
TEL = {"Adilabad", "Hyderabad", "Karimnagar", "Khammam", "Mahbubnagar", "Medak", "Nalgonda", "Nizamabad", "Rangareddy", "Warangal"}
geo, rows, nodata = [], [], []
census = pd.read_csv(RAW / "census.csv").set_index("District code")
for sr in sf.iterShapeRecords():
    g = shape(sr.shape.__geo_interface__).buffer(0); code = sr.record["censuscode"]
    if not code: nodata.append(g); continue
    st = sr.record["ST_NM"]; nm = sr.record["DISTRICT"]
    if code in range(532, 542): st = "Telangana"
    if code in (3, 4): st = "Ladakh"
    p = g.representative_point(); geo.append(g)
    rows.append(dict(code=code, name=re.sub(r"\s*\(.*\)", "", nm).title().replace(" And ", " and "), state=st.replace("&", "and").replace("NCT of ", "").replace("Arunanchal", "Arunachal"), lon=p.x, lat=p.y))
D = pd.DataFrame(rows); N = len(D); print(N, "districts;", sorted(D.state.unique()))

ids = Image.new("I", (W, H), 0); dr = ImageDraw.Draw(ids)
def burn(g, v):
    for poly in getattr(g, "geoms", [g]):
        for ring, val in [(poly.exterior, v)] + [(i, 0) for i in poly.interiors]:
            x, y = px(*np.array(ring.coords).T[:2]); dr.polygon(list(zip(x, y)), fill=val)
order = sorted(range(N), key=lambda i: -geo[i].area)  # big first so enclaves survive
for g in nodata: burn(g, 60000)
for i in order: burn(geo[i], i + 1)
ids = np.array(ids)
for i in range(N):                                   # guarantee every district owns a pixel
    if not (ids == i + 1).any():
        x, y = px(D.lon[i], D.lat[i]); ids[int(y), int(x)] = i + 1
rgpng(ids, "ids.png")
km2 = np.cos(np.radians(LAT1 - (np.arange(H) + .5) * (LAT1 - LAT0) / H)) * (111.32 / 64) ** 2
D["area"] = [float(((ids == i + 1) * km2[:, None]).sum()) for i in range(N)]

# ---------- terrain ----------
def decode(p): a = np.asarray(Image.open(p).convert("RGB")).astype(float); return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
fx, fy = tile(67, 38.5, 6); x0, y0 = int(fx), int(fy)
tiles = {tuple(map(int, pathlib.Path(f).stem.split("_"))): f for f in glob.glob(str(RAW / "dem6/*.png"))}
nx = max(k[0] for k in tiles) - x0 + 1; ny = max(k[1] for k in tiles) - y0 + 1
mos = np.zeros((ny * 256, nx * 256))
for (x, y), f in tiles.items(): mos[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = decode(f)
def dem_at(w, h):
    lon = LON0 + (np.arange(w) + .5) * (LON1 - LON0) / w; lat = LAT1 - (np.arange(h) + .5) * (LAT1 - LAT0) / h
    tx = (lon + 180) / 360 * 64; ty = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * 64
    return ndi.map_coordinates(mos, np.meshgrid((ty - y0) * 256 - .5, (tx - x0) * 256 - .5, indexing="ij"), order=1, mode="nearest")
dem = dem_at(W, H); small = ndi.gaussian_filter(dem, 1.4)[1::3, 1::3]
small = np.asarray(Image.fromarray(small.astype("f4")).resize((610, 632), Image.BILINEAR)); rgpng(np.maximum(small, 0), "dem.png")
gy, gx = np.gradient(np.maximum(dem, 0), 1740); s = 14
hs = (1 + .7 * s * gx + .7 * s * gy) / np.sqrt(1 + (s * gx) ** 2 + (s * gy) ** 2) / 1.4
Image.fromarray(np.clip(hs * 255, 0, 255).astype("u1")).save(OUT / "shade.jpg", quality=80)
for n in ("bluemarble", "ndvi", "lst"): Image.open(RAW / f"gibs/{n}.jpg").save(OUT / f"{n}.jpg", quality=82)

# ---------- rivers, coast, flood susceptibility ----------
riv = Image.new("L", (W, H), 0); rd = ImageDraw.Draw(riv); lines = []
for f in json.load(open(RAW / "rivers.geojson"))["features"]:
    if not f["geometry"]: continue
    gs = f["geometry"]["coordinates"]; gs = gs if f["geometry"]["type"] == "MultiLineString" else [gs]
    for L in gs:
        a = np.array([c[:2] for c in L])
        if not ((a[:, 0] > LON0) & (a[:, 0] < LON1) & (a[:, 1] > LAT0) & (a[:, 1] < LAT1)).any(): continue
        x, y = px(a[:, 0], a[:, 1]); rd.line(list(zip(x, y)), fill=1, width=1)
        inside = [c for c, xx, yy in zip(a, x, y) if 0 <= xx < W and 0 <= yy < H and ids[int(yy), int(xx)]]
        if len(inside) > 4: lines.append({"n": f["properties"].get("name") or "", "p": R(np.array(inside)[::2], 3)})
dump("rivers.json", lines)
driv = ndi.distance_transform_edt(np.array(riv) == 0) * 1.74
sea = dem <= 0; lab, k = ndi.label(sea); big = np.argmax(np.bincount(lab[sea])); sea = lab == big
dsea = ndi.distance_transform_edt(~sea) * 1.74
relief = np.maximum(dem, 0) - ndi.minimum_filter(np.maximum(dem, 0), 9)
susc = np.exp(-relief / 14) * (.35 + .65 * np.exp(-driv / 22))
idx = np.arange(1, N + 1); sel = lambda a, fn: fn(a, ids, idx)
D["elev"] = sel(dem, ndi.median); D["fs"] = np.clip(sel(susc, ndi.mean) ** .9, .02, .95)
D["coast"] = sel(dsea, ndi.minimum)
coastal = D.coast < 12
lowc = sel(((dem < 8) & (dsea < 25)).astype(float), ndi.mean); D["low"] = np.where(coastal, np.clip(lowc, .01, .8), 0)
SHELF = {"West Bengal": 1.9, "Odisha": 1.45, "Andhra Pradesh": 1.2, "Gujarat": 1.25, "Tamil Nadu": .95, "Puducherry": .95, "Maharashtra": .85, "Daman and Diu": 1.1, "Andaman and Nicobar Island": .6}
D["shelf"] = [SHELF.get(s, .65) if c else 0 for s, c in zip(D.state, coastal)]

# ---------- NASA POWER: extremes, seasonality, dependence ----------
def gev_fit(X, prior=.1):                            # L-moments, shape shrunk to a regional prior
    x = np.sort(X, 1); n = x.shape[1]; j = np.arange(n)
    b0 = x.mean(1); b1 = (x * j / (n - 1)).mean(1); b2 = (x * j * (j - 1) / ((n - 1) * (n - 2))).mean(1)
    l1, l2, t3 = b0, 2 * b1 - b0, (6 * b2 - 6 * b1 + b0) / (2 * b1 - b0)
    c = 2 / (3 + t3) - math.log(2) / math.log(3); xi = np.clip(.4 * -(7.859 * c + 2.9554 * c * c) + .6 * prior, -.25, .3)
    xi = np.where(abs(xi) < .01, .01, xi); g = gamma(1 - xi)
    sc = l2 * xi / (g * (2 ** xi - 1)); return np.stack([l1 - sc * (g - 1) / xi, sc, xi], 1)
days = pd.date_range("1981-01-01", "2024-12-31"); yr = days.year.values; mo = days.month.values
rain = np.zeros((N, len(days)), "f4"); tmax = rain.copy(); soil = rain.copy()
for i, c in enumerate(D.code):
    p = json.load(open(RAW / f"power/{c}.json"))["properties"]["parameter"]
    for a, k in ((rain, "PRECTOTCORR"), (tmax, "T2M_MAX"), (soil, "GWETROOT")):
        v = np.array(list(p[k].values()), "f4"); v[v < -90] = np.nan
        a[i] = np.where(np.isnan(v), np.nanmean(v), v) if (~np.isnan(v)).any() else np.nan
for a, k in ((rain, "rain"), (tmax, "tmax"), (soil, "soil")):  # small islands can lack a variable: use the nearest district
    ok = np.isfinite(a[:, 0])
    for i in np.where(~ok)[0]:
        j = np.where(ok)[0][np.hypot(D.lon[ok] - D.lon[i], D.lat[ok] - D.lat[i]).argmin()]; a[i] = a[j]; print("no", k, "for", rows[i]["name"], "- using", rows[j]["name"])
roll = lambda a, n: np.cumsum(np.pad(a, ((0, 0), (n, 0))), 1, dtype="f8")[:, n:] - np.cumsum(np.pad(a, ((0, 0), (n, 0))), 1, dtype="f8")[:, :-n]
r5, t7 = roll(rain, 5), roll(tmax, 7) / 7; t7[:, :7] = t7[:, 7:8]
Y = np.arange(1981, 2025); by = lambda a, fn, m=None: np.stack([fn(a[:, (yr == y) & (True if m is None else np.isin(mo, m))], 1) for y in Y], 1)
rx5, hx, jjas = by(r5, np.max), by(t7, np.max), by(rain, np.sum, (6, 7, 8, 9))
sm = by(soil, np.mean, (6, 7, 8, 9, 10)); hd = by(tmax > 40, np.sum)
gF, gH = gev_fit(rx5), gev_fit(hx, -.15)
zs = lambda a: stats.norm.ppf((stats.rankdata(a, axis=1) - .4) / (a.shape[1] + .2))
dry = -zs(jjas) * .6 - zs(sm) * .4                    # drought index: rain and root-zone soil moisture
Z = np.concatenate([zs(rx5), zs(hx), zs(dry)]); U, S, Vt = np.linalg.svd(Z - Z.mean(1, keepdims=True), full_matrices=False)
K = 12; L = U[:, :K] * S[:K] / math.sqrt(len(Y)) * .92
print("variance explained by", K, "factors", round(float((L ** 2).sum(1).mean()), 2))
trend = np.array([stats.theilslopes(v, Y)[0] * 10 for v in rx5]) / rx5.mean(1) * 100
clim = lambda a, k=1: np.stack([a[:, mo == m].mean(1) * k for m in range(1, 13)], 1)

# ---------- CMIP6 deltas ----------
glat, glon = np.arange(5, 38.51, .25), np.arange(66, 100.01, .25)
gi = np.abs(glat[:, None] - D.lat.values).argmin(0); gj = np.abs(glon[:, None] - D.lon.values).argmin(0)
def cm(k):
    a = np.load(RAW / f"cmip/{k}.npy"); assert a.shape == (len(glat), len(glon)), (k, a.shape); return a
def delta(v, q="median", pct=False):
    b = cm(f"{v}_hist")[gi, gj]; return np.stack([[cm(f"{v}_{s}_{p}_{q}")[gi, gj] / (np.maximum(b, 5) / 100 if pct else 1) for p in PERS] for s in SSPS])
cmip = {"rx5": [delta("rx5day", q, True) for q in ("p10", "median", "p90")], "tmax": [delta("tasmax", q) for q in ("p10", "median", "p90")],
        "hd40": delta("hd40"), "pr": delta("pr", pct=True), "tas": delta("tas")}
bx = np.ix_((glat >= 6) & (glat <= 22), (glon >= 67) & (glon <= 95))
sst = [[float(np.nanmean(cm(f"tas_{s}_{p}_median")[bx])) for p in PERS] for s in SSPS]

# ---------- exposure: GEM replacement cost by state, shared out by census 2011 ----------
t = pd.read_html(io.StringIO((RAW / "gsdp.html").read_text()))[1]
num = lambda s: float(re.sub(r"[^\d]", "", str(s)) or "nan")
pc = {re.sub(r"\[.*", "", str(a)).replace("&", "and").strip(): num(b) for a, b in zip(t.iloc[:, 1], t.iloc[:, 2])}
alias = {"Andaman and Nicobar Island": "Andaman and Nicobar Islands", "Jammu and Kashmir": "Jammu and Kashmir", "Ladakh": "Jammu and Kashmir", "Dadara and Nagar Havelli": "Gujarat", "Dadra and Nagar Haveli": "Gujarat", "Daman and Diu": "Gujarat", "Lakshadweep": "Kerala"}
c = census.loc[D.code].reset_index(drop=True); hh = c["Households"].astype(float)
miss = [s for s in D.state.unique() if alias.get(s, s) not in pc]; print("no GSDP:", miss)
gp = np.array([pc.get(alias.get(s, s), pc["India"]) for s in D.state]); gp = np.where(np.isnan(gp), pc["India"], gp)
D["pop"] = c["Population"] * 1.165                    # 2011 to about 2025, national growth factor
D["urban"] = (c["Urban_Households"] / hh).clip(0, 1); D["hh"] = D["pop"] / (c["Population"] / hh).clip(2.5, 7)
rel = .55 + 1.5 * D.urban + 2 * c["Households_with_Car_Jeep_Van"] / hh
wavg = (rel * D["pop"]).groupby(D.state).transform("sum") / D["pop"].groupby(D.state).transform("sum")
D["gdp"] = D["pop"] * gp * rel / wavg / 1e7           # rupees crore
# GEM Global Exposure Model v2023.1: replacement cost of buildings and contents by state and use, US$ 2021 -> rupees at 73.9,
# plus 20% for building cost inflation since 2021. Within a state, homes follow households weighted by census wealth markers,
# shops, offices and industry follow non-farm workers weighted the same way.
import unicodedata
from uk_real import gem
plain = lambda s_: unicodedata.normalize("NFKD", s_).encode("ascii", "ignore").decode()
G = gem()["India"]; G["st"] = G.NAME_1.map(plain); G = G.set_index(["st", "OCCUPANCY"])["TOTAL_REPL_COST_USD"] * 73.9 * 1.2 / 1e7     # rupees crore
SA = {"Andaman and Nicobar Island": "Andaman and Nicobar Islands", "Dadara and Nagar Havelli": "Dadra and Nagar Haveli and Daman and Diu", "Daman and Diu": "Dadra and Nagar Haveli and Daman and Diu"}
gs = D.state.map(lambda s_: SA.get(s_, s_)); assert set(gs) <= set(G.index.get_level_values(0)), set(gs) - set(G.index.get_level_values(0))
wR = hh * rel; wC = c["Other_Workers"].astype(float) * rel
share = lambda w: w / w.groupby(gs).transform("sum")
D["res"] = [G[g_, "RES"] for g_ in gs] * share(wR); D["com"] = [G[g_, "COM"] for g_ in gs] * share(wC); D["ind"] = [G[g_, "IND"] for g_ in gs] * share(wC)
print("GEM exposure, lakh crore: homes", round(D.res.sum() / 1e5), "commercial", round(D.com.sum() / 1e5), "industrial", round(D.ind.sum() / 1e5))
# Crop output: national value of crop output, about 27 lakh crore (MoSPI), shared by farm workers and state income
farm = (c["Cultivator_Workers"] + .6 * c["Agricultural_Workers"]); D["crop"] = farm / farm.sum() * 2.7e6 * (gp / pc["India"]) ** .35
IRR = {"Punjab": .98, "Haryana": .9, "Uttar Pradesh": .8, "Bihar": .62, "West Bengal": .6, "Uttarakhand": .5, "Tamil Nadu": .56, "Andhra Pradesh": .5, "Telangana": .55, "Madhya Pradesh": .48, "Gujarat": .47, "Rajasthan": .38, "Chhattisgarh": .32, "Odisha": .29, "Karnataka": .32, "Maharashtra": .2, "Kerala": .18, "Jharkhand": .14, "Assam": .12}
D["irr"] = [IRR.get(s, .25) for s in D.state]
CROPINS = {"Maharashtra": 1.8, "Rajasthan": 1.9, "Madhya Pradesh": 1.8, "Uttar Pradesh": .6, "Karnataka": 1.1, "Odisha": 1.5, "Chhattisgarh": 1.4, "Tamil Nadu": 1.1, "Haryana": 1.2, "Andhra Pradesh": 1.1, "Assam": .7, "Punjab": 0, "Bihar": 0, "West Bengal": .9, "Gujarat": .1, "Telangana": .1}
inc = (gp * rel / wavg) / pc["India"]
D["iRes"] = np.clip(.025 * inc ** .9, .003, .14); D["iCom"] = np.clip(.077 * inc ** .5, .02, .3); D["iInd"] = np.clip(.215 * inc ** .25, .1, .5); D["iCrop"] = [min(.1 * CROPINS.get(s, .4), .3) for s in D.state]
dil = c["Condition_of_occupied_census_houses_Dilapidated_Households"] / hh
D["kut"] = np.clip(.34 - .32 * D.urban + 1.6 * dil - .12 * (inc - 1), .02, .6); D["puc"] = np.clip(.45 + .4 * D.urban + .12 * (inc - 1) - dil, .2, 1 - D.kut)
d = {k: D[k].tolist() for k in ("name", "state")}
for k, n in dict(lon=3, lat=3, area=0, elev=0, coast=0, fs=3, low=3, shelf=2, pop=0, hh=0, urban=3, gdp=0, res=0, com=0, ind=0, crop=0, irr=2, iRes=4, iCom=4, iInd=4, iCrop=4, kut=3, puc=3).items(): d[k] = R(D[k], n)
d |= dict(gF=R(gF, 3), gH=R(gH, 3), hd40=R(hd.mean(1), 1), jjas=R(jjas.mean(1), 0), jcv=R(jjas.std(1) / jjas.mean(1), 3), trend=R(trend, 1), mr=R(clim(rain, 30.4), 0), mt=R(clim(tmax), 1), ms=R(clim(soil), 2),
          cmip={k: (R(v, 1)) for k, v in cmip.items()}, L=np.round(L.reshape(3, N, K) * 1000).astype(int).tolist())
dump("districts.json", d)

# ---------- cyclones ----------
ib = pd.read_csv(RAW / "ibtracs.csv", skiprows=[1], low_memory=False, keep_default_na=False)
f = lambda k: pd.to_numeric(ib[k], errors="coerce")
ib = pd.DataFrame(dict(sid=ib.SID, yr=f("SEASON"), name=ib.NAME, t=pd.to_datetime(ib.ISO_TIME), lat=f("LAT"), lon=f("LON"), v=f("USA_WIND").fillna(f("NEWDELHI_WIND") * 1.12).fillna(f("WMO_WIND")), rmw=f("USA_RMW")))
storms = []
for sid, g in ib[ib.yr >= 1980].groupby("sid"):
    g = g[(g.t.dt.hour % 3 == 0)].copy(); g["v"] = g.v.interpolate(limit_direction="both")
    if g.v.max() >= 34 and len(g) > 6 and g.lon.between(60, 100).any(): storms.append(g)
print(len(storms), "storms since 1980")
dump("cyclones.json", [dict(n=g.name.iloc[0].title() if g.name.iloc[0] != "UNNAMED" else "Unnamed", y=int(g.yr.iloc[0]), v=int(g.v.max()), p=R(g[["lon", "lat", "v"]].values[::2], 1)) for g in storms])
pts = []                                             # 6 sample points per district, so the coast is not averaged away
for i in range(N):
    ys, xs = np.where(ids == i + 1); k = rng.choice(len(ys), 6, replace=len(ys) < 6); pts.append(np.c_[LON0 + (xs[k] + .5) / 64, LAT1 - (ys[k] + .5) * (LAT1 - LAT0) / H])
pts = np.array(pts); ps = pts.reshape(-1, 2)
landmask = ids > 0
def footprint(lon, lat, v, rmw):                     # Holland (1980) profile with translation asymmetry, 3-s gust over land in m/s
    best = np.zeros(len(ps))
    for k in range(len(lon)):
        vm = v[k] * .5144
        if vm < 12: continue
        dx = (ps[:, 0] - lon[k]) * 111.3 * math.cos(math.radians(lat[k])); dy = (ps[:, 1] - lat[k]) * 111.3; r = np.hypot(dx, dy)
        m = r < 450
        if not m.any(): continue
        a, b = max(k - 1, 0), min(k + 1, len(lon) - 1); tx = (lon[b] - lon[a]) * 111.3 * math.cos(math.radians(lat[k])) / (3.6 * 3 * max(b - a, 1)); ty = (lat[b] - lat[a]) * 111.3 / (3.6 * 3 * max(b - a, 1))
        rm = rmw[k] if rmw[k] > 5 else 46.4 * math.exp(-.0155 * vm + .0169 * lat[k]); rm = min(max(rm, 12), 90)
        B = min(max(1 + vm / 85, 1), 1.9); q = (rm / np.maximum(r[m], 1)) ** B
        w = vm * np.sqrt(q * np.exp(1 - q)) + .5 * (tx * -dy[m] + ty * dx[m]) / np.maximum(r[m], 1) * np.minimum(1, rm / np.maximum(r[m], 1)) ** .5
        best[m] = np.maximum(best[m], w * 1.12)
    return (best.reshape(N, 6) ** 5).mean(1) ** .2
def arrs(g): return g.lon.values, g.lat.values, g.v.values.astype(float), g.rmw.fillna(0).values * 1.852
modern = [g for g in storms if 1990 <= g.yr.iloc[0] <= 2024]; ev = []
for _ in range(2500):
    lon, lat, v, rm = arrs(modern[rng.integers(len(modern))]); lon = lon + rng.normal(0, 1.3); lat = lat + rng.normal(0, .9)
    v = np.minimum(v * rng.lognormal(0, .16), 165); out = v.copy(); cur = v[0]
    for k in range(1, len(v)):                       # inland decay after landfall, Kaplan and DeMaria (1995) style
        x, y = px(lon[k], lat[k]); on = 0 <= x < W and 0 <= y < H and landmask[int(y), int(x)]
        cur = min(v[k], 26 + (cur - 26) * math.exp(-.095 * 3)) if on else max(v[k], cur * .9) if cur < v[k] else v[k]; out[k] = cur
    w = footprint(lon, lat, out, rm); j = np.where(w > 17)[0]
    ev.append([j.tolist(), np.round(w[j] * 10).astype(int).tolist()])
print("share of events touching India:", np.mean([len(e[0]) > 0 for e in ev]))
dump("stochastic.json", dict(rate=round(len(modern) / 35, 2), ev=ev))

# ---------- event replays: real daily satellite-era rain and real tracks ----------
EV = [("fani", "Cyclone Fani", "FANI", 2019, "2019-04-27", "2019-05-05"), ("amphan", "Cyclone Amphan", "AMPHAN", 2020, "2020-05-15", "2020-05-22"), ("tauktae", "Cyclone Tauktae", "TAUKTAE", 2021, "2021-05-13", "2021-05-20"),
      ("hudhud", "Cyclone Hudhud", "HUDHUD", 2014, "2014-10-07", "2014-10-15"), ("odisha99", "Odisha super cyclone", None, 1999, "1999-10-25", "1999-11-03"), ("michaung", "Cyclone Michaung", "MICHAUNG", 2023, "2023-12-01", "2023-12-07"),
      ("biparjoy", "Cyclone Biparjoy", "BIPARJOY", 2023, "2023-06-06", "2023-06-20"), ("kerala18", "Kerala floods", 0, 2018, "2018-08-05", "2018-08-22"), ("chennai15", "Chennai floods", 0, 2015, "2015-11-08", "2015-12-06"),
      ("mumbai05", "Maharashtra floods", 0, 2005, "2005-07-22", "2005-08-04"), ("north23", "Himachal and Punjab floods", 0, 2023, "2023-07-06", "2023-07-16"), ("uttarakhand13", "Uttarakhand floods", 0, 2013, "2013-06-13", "2013-06-20")]
REG = {"kerala18": ["Kerala"], "chennai15": ["Tamil Nadu", "Puducherry"], "mumbai05": ["Maharashtra"], "north23": ["Himachal Pradesh", "Punjab", "Haryana", "Chandigarh", "Delhi", "Uttarakhand"], "uttarakhand13": ["Uttarakhand", "Himachal Pradesh"]}
reps = []
r10 = roll(rain, 10); gT = gev_fit(by(r10, np.max))     # some floods (Chennai 2015) are extreme over 10 days, not 5
def gcdf(g, x): return np.exp(-np.maximum(1 + g[:, 2:] * (x - g[:, :1]) / g[:, 1:2], 1e-9) ** (-1 / g[:, 2:]))
def ginv(g, p): p = np.clip(p, 1e-6, .998); return g[:, :1] + g[:, 1:2] * ((-np.log(p)) ** -g[:, 2:] - 1) / g[:, 2:]
for key, title, nm, y, a, b in EV:
    m = (days >= a) & (days <= b); r = dict(id=key, title=title, year=y, start=a, rain=np.round(rain[:, m]).astype(int).T.tolist(), eq=np.round(np.maximum.accumulate(np.maximum(r5[:, m], ginv(gF, gcdf(gT, r10[:, m]))), 1)).clip(0).astype(int).T.tolist(), region=REG.get(key))
    if nm != 0:
        g = next(g for g in storms if (g.yr.iloc[0] == y and (g.name.iloc[0] == nm if nm else g.t.iloc[0] >= pd.Timestamp("1999-10-20") and g.v.max() > 120)))
        lon, lat, v, rm = arrs(g); w = footprint(lon, lat, v, rm); j = np.where(w > 15)[0]
        r |= dict(track=[[round(x, 2), round(yy, 2), int(vv), round((tt - pd.Timestamp(a)).total_seconds() / 86400, 3)] for x, yy, vv, tt in zip(lon, lat, v, g.t)], wi=j.tolist(), wv=R(w[j], 1))
        print(key, "max gust", round(w.max(), 1), rows[int(w.argmax())]["name"])
    reps.append(r)
dump("replays.json", reps)

# ---------- sea level and rivers ----------
sl = {}
for nm, i in TIDE.items():
    q = {x["scenario"]: x for x in json.load(open(RAW / f"ar6/{i}.json")) if x["process"] == "total" and x["confidence"] == "medium"}
    k = [q["ssp245"]["year"].index(float(y)) for y in (2030, 2050, 2070, 2090)]
    h = [l.split(";") for l in (RAW / f"psmsl/{i}.txt").read_text().splitlines()] if (RAW / f"psmsl/{i}.txt").exists() else []
    h = [(int(a[0]), int(a[1])) for a in h if len(a) > 1 and int(a[1]) > 0]; tr = round(float(np.polyfit(*zip(*h), 1)[0]), 2) if len(h) > 15 else None
    sl[nm] = dict(trend=tr, obs=h, proj=[[[q[f"ssp{s}"][f"height_{p}"][j] for p in (17, 50, 83)] for j in k] for s in SSPS])
g_ll = {"Kandla": (70.22, 23.02), "Mumbai": (72.83, 18.92), "Kochi": (76.27, 9.97), "Chennai": (80.3, 13.1), "Visakhapatnam": (83.28, 17.68), "Paradip": (86.7, 20.26), "Diamond Harbour": (88.17, 22.2)}
for k in sl: sl[k]["ll"] = g_ll[k]
gl = []
for k, (la, lo) in GAUGES.items():
    p = RAW / f"glofas/{k}.json"
    if not p.exists(): continue
    q = json.load(open(p))["daily"]; s_ = pd.Series(q["river_discharge"], pd.to_datetime(q["time"])).astype(float)
    am = s_.groupby(s_.index.year).max().dropna(); g = gev_fit(am.values[None])[0]
    gl.append(dict(n=k, ll=[lo, la], m=R(s_.groupby(s_.index.month).mean(), 0), gev=R(g, 3), max=round(am.max()), ymax=int(am.idxmax())))

# ---------- real stations: NOAA GHCN-Daily weather stations, GloFAS river points, PSMSL tide gauges ----------
def where(lon, lat):
    x, y = px(lon, lat); v = int(ids[int(y), int(x)]) if 0 <= x < W and 0 <= y < H else 0
    return v - 1 if 0 < v <= N else int(np.argmin(np.hypot(D.lon - lon, D.lat - lat)))
sens = []
for st in json.load(open(RAW / "real/ghcn/summary.json")):
    if not (LON0 < st["lon"] < LON1 and LAT0 < st["lat"] < LAT1): continue
    info = {k: {f: st[k][f] for f in ("first", "last", "years", "record", "record_date", "p90", "latest_max", "latest_max_date", "latest_year")} for k in ("prcp", "tmax") if k in st}
    sens.append(["rain" if "prcp" in st else "aws", round(st["lon"], 3), round(st["lat"], 3), where(st["lon"], st["lat"]), st["name"], info])
for g_ in gl: sens.append(["river", g_["ll"][0], g_["ll"][1], where(*g_["ll"]), g_["n"], dict(max=g_["max"], ymax=g_["ymax"], m=g_["m"])])
for nm, s_ in sl.items(): sens.append(["tide", s_["ll"][0], s_["ll"][1], where(*s_["ll"]), nm, dict(trend=s_["trend"], years=len(s_["obs"]))])
print(len(sens), "real stations:", {k: sum(x[0] == k for x in sens) for k in ("rain", "aws", "river", "tide")})
dump("ocean.json", dict(sst=R(sst), sea=sl, rivers=gl, sensors=sens))

# ---------- city twins ----------
def occurrence(p):                                   # tile colour runs red (rarely water) to blue (always water)
    a = np.asarray(Image.open(p).convert("RGBA")).astype(float); return np.repeat(np.where(a[..., 3] > 0, np.clip(1 - a[..., 0] / 255, .01, 1), 0)[..., None], 3, 2)
TY = ["Residential", "Commercial", "Industrial"]; cities = []
from city_bld import city_buildings
from glo30 import city_dem
GA = gem()["India"]; GA["st"] = GA.NAME_1.map(plain); GA = GA.set_index(["st", "OCCUPANCY"])
cpm = {st: [float(GA.loc[(st, o), "TOTAL_REPL_COST_USD"] / GA.loc[(st, o), "TOTAL_AREA_SQM"]) * 73.9 * 1.2 for o in ("RES", "COM", "IND")] for st in GA.index.get_level_values(0).unique()}   # rupees per m2
for nm, (lon, lat, kind) in CITIES.items():
    cx, cy = tile(lon, lat, 11)
    def mosaic(src, z, n, read):
        hx, hy = tile(lon, lat, z); h_ = 2 ** (z - 11); xa, ya = int(hx - h_), int(hy - h_); A = np.zeros((n * 256, n * 256, 3))
        for p in glob.glob(str(RAW / f"city/{nm}/{src}_*")):
            x, y = map(int, pathlib.Path(p).stem.split("_")[1:]); i, j = y - ya, x - xa
            if 0 <= i < n and 0 <= j < n: A[i * 256:(i + 1) * 256, j * 256:(j + 1) * 256] = read(p)
        a, b = int((hy - h_ - ya) * 256), int((hx - h_ - xa) * 256); s_ = int(2 * h_ * 256); return A[a:a + s_, b:b + s_]
    e = city_dem(RAW / f"city/{nm}", lon, lat)      # Copernicus GLO-30 (pipeline/glo30.py); Terrain Tiles (SRTM, CDEM) before
    img = Image.open(ROOT_S2 / f"{nm}.png").convert("RGB")      # Copernicus Sentinel-2, from pipeline/s2.py
    img.save(OUT / f"city_{nm}.jpg", quality=80)
    a = np.asarray(img.resize((512, 512), Image.BOX)).astype(float); r_, g_, b_ = a[..., 0], a[..., 1], a[..., 2]; lum = a.mean(2)
    occ = mosaic("gsw", 11, 3, occurrence)[..., 0]       # satellite-observed share of time under water
    water = ndi.binary_closing(occ >= .5) | (occ >= .5) | ((e <= -1) & (occ > 0)); e = np.maximum(e, -2)  # clip elevation voids
    es = ndi.gaussian_filter(np.where(water, np.maximum(e, 0), e), 1.6)      # canopy and roof noise in the surface model
    low = ndi.gaussian_filter(ndi.percentile_filter(es, 8, size=31), 8); rel_ = np.maximum(es - low, 0)
    lb, _ = ndi.label(water); sz = np.bincount(lb.ravel()); sz[0] = 0; main_ = sz[lb] > 400; dw = ndi.distance_transform_edt(~main_)
    rgpng((np.maximum(es, 0) * 20), f"dem_{nm}.png")
    Image.fromarray(np.dstack([np.clip(rel_ * 10, 0, 255), np.clip(dw, 0, 255), np.where(water, 255, np.clip(occ * 250, 0, 250))]).astype("u1")).save(OUT / f"hyd_{nm}.png", optimize=True)
    mpp = 156543.03 * math.cos(math.radians(lat)) / 2 ** 11; dd = int(np.argmin(np.hypot(D.lon - lon, D.lat - lat)))
    x, y = px(lon, lat); v = ids[int(y), int(x)]; dd = int(v) - 1 if 0 < v <= N else dd
    A = city_buildings(nm, lon, lat, cpm[SA.get(D.state[dd], D.state[dd])], 1e7)
    cities.append(dict(n=nm, ll=[lon, lat], kind=kind, mpp=round(mpp, 1), d=dd, gauge={"Kolkata": "Diamond Harbour", "Surat": "Mumbai"}.get(nm, nm) if kind == "coast" else None, a=A)); print(nm, "water", round(water.mean(), 2), "district", rows[dd]["name"])
dump("cities.json", cities)
