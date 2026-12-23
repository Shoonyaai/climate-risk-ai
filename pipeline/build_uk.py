"""Turn data/raw/uk into the compact files the UK flood demo loads from public/data/uk.

Synthetic parts (building values, the sample portfolio, city buildings, surge parameters) use a fixed seed.
Run: .venv/bin/python pipeline/build_uk.py
"""
import glob, json, math, pathlib
import numpy as np, pandas as pd
from PIL import Image, ImageDraw
from scipy import ndimage as ndi, stats
from scipy.special import gamma
from shapely.geometry import shape
from fetch import RAW as ROOT, tile
from fetch_uk import BOX, CITIES, GAUGES, TIDE, points

RAW = ROOT / "uk"; OUT = ROOT.parents[1] / "public/data/uk"; OUT.mkdir(parents=True, exist_ok=True)
ROOT_S2 = pathlib.Path(__file__).resolve().parents[1] / "data/raw/s2"
rng = np.random.default_rng(7)
LON0, LAT0, LON1, LAT1 = BOX; PPD = 120                    # pixels per degree
W, H = round((LON1 - LON0) * PPD), round((LAT1 - LAT0) * PPD)
SSPS, PERS = (126, 245, 370, 585), (2020, 2040, 2060, 2080)
px = lambda lon, lat: ((np.asarray(lon) - LON0) / (LON1 - LON0) * W, (LAT1 - np.asarray(lat)) / (LAT1 - LAT0) * H)
R = lambda a, n=2: np.round(np.asarray(a, float), n).tolist()
def dump(name, o): s = json.dumps(o, separators=(",", ":")); (OUT / name).write_text(s); print(f"uk/{name} {len(s)/1e3:.0f} KB")
def rgpng(a, name):
    a = np.clip(np.round(a), 0, 65535).astype("u2"); Image.fromarray(np.dstack([a >> 8, a & 255, a * 0]).astype("u1")).save(OUT / name, optimize=True)
def decode(p): a = np.asarray(Image.open(p).convert("RGB")).astype(float); return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768

# ---------- local authority districts ----------
feats = json.load(open(RAW / "lad.geojson"))["features"]
NATION = {"E": "England", "W": "Wales", "S": "Scotland", "N": "Northern Ireland"}
geo = [shape(f["geometry"]).buffer(0) for f in feats]
D = pd.DataFrame(dict(code=[f["properties"]["LAD23CD"] for f in feats], name=[f["properties"]["LAD23NM"] for f in feats]))
D["nation"] = D.code.str[0].map(NATION); rp = [g.representative_point() for g in geo]; D["lon"] = [p.x for p in rp]; D["lat"] = [p.y for p in rp]
N = len(D); print(N, "districts")
pop = pd.read_csv(RAW / "pop.csv").set_index("GEOGRAPHY_CODE")["OBS_VALUE"]
D["pop"] = D.code.map(pop); miss = D[D["pop"].isna()]; print("no population:", list(miss.name))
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
D.loc[D["pop"].isna(), "pop"] = D["area"] * 150
D["dens"] = D["pop"] / D["area"]; D["urban"] = np.clip((np.log10(D.dens) - 1.6) / 2.2, .03, 1)

# ---------- terrain ----------
fx, fy = tile(LON0, LAT1, 8); x0, y0 = int(fx), int(fy)
tiles = {tuple(map(int, pathlib.Path(f).stem.split("_"))): f for f in glob.glob(str(RAW / "dem8/*.png"))}
nx = max(k[0] for k in tiles) - x0 + 1; ny = max(k[1] for k in tiles) - y0 + 1; mos = np.zeros((ny * 256, nx * 256))
for (x, y), f in tiles.items(): mos[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = decode(f)
lon = LON0 + (np.arange(W) + .5) / PPD; lat = LAT1 - (np.arange(H) + .5) / PPD
tx = (lon + 180) / 360 * 256; ty = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * 256
dem = ndi.map_coordinates(mos, np.meshgrid((ty - y0) * 256 - .5, (tx - x0) * 256 - .5, indexing="ij"), order=1, mode="nearest")
small = np.asarray(Image.fromarray(ndi.gaussian_filter(dem, 1)[::2, ::2].astype("f4"))); rgpng(np.maximum(small, 0), "dem.png")
gy, gx = np.gradient(np.maximum(dem, 0), 111320 / PPD); s = 9
hs = (1 + .7 * s * gx + .7 * s * gy) / np.sqrt(1 + (s * gx) ** 2 + (s * gy) ** 2) / 1.4
Image.fromarray(np.clip(hs * 255, 0, 255).astype("u1")).save(OUT / "shade.jpg", quality=80)
Image.open(RAW / "bluemarble.jpg").resize((W, H)).save(OUT / "bluemarble.jpg", quality=82)

# ---------- rivers, floodplain, coast ----------
riv = Image.new("L", (W, H), 0); rd = ImageDraw.Draw(riv); lines = []
for src in (RAW / "rivers_eu.geojson", ROOT / "rivers.geojson"):
    for f in json.load(open(src))["features"]:
        if not f["geometry"]: continue
        gs = f["geometry"]["coordinates"]; gs = gs if f["geometry"]["type"] == "MultiLineString" else [gs]
        for L in gs:
            a = np.array([c[:2] for c in L])
            if not ((a[:, 0] > LON0) & (a[:, 0] < LON1) & (a[:, 1] > LAT0) & (a[:, 1] < LAT1)).any(): continue
            x, y = px(a[:, 0], a[:, 1]); rd.line(list(zip(x, y)), fill=1, width=1)
            inside = [c for c, xx, yy in zip(a, x, y) if 0 <= xx < W and 0 <= yy < H and ids[int(yy), int(xx)]]
            if len(inside) > 3: lines.append({"n": f["properties"].get("name") or "", "p": R(np.array(inside), 3)})
dump("rivers.json", lines)
kmpx = 111.32 / PPD * .6
driv = ndi.distance_transform_edt(np.array(riv) == 0) * kmpx
sea = (dem <= 0) & (ids == 0); lab, _ = ndi.label(sea); sea = lab == np.argmax(np.bincount(lab[sea]))
dsea = ndi.distance_transform_edt(~sea) * kmpx
pos = np.maximum(dem, 0); relief = pos - ndi.minimum_filter(pos, 7)
valley = np.exp(-relief / 12) * (.45 + .55 * np.exp(-driv / 6)) * np.exp(-pos / 120)   # low, flat land; nearer a mapped river counts more (the river map holds only large rivers)
idx = np.arange(1, N + 1); sel = lambda a, fn: np.asarray(fn(a, ids, idx))
D["elev"] = sel(dem, ndi.median); D["coast"] = sel(dsea, ndi.minimum)
lowland = ((dem < 5) & (dsea < 12) & (ids > 0)).astype(float)
# Shares of buildings, before defences. Scaled so England matches the Environment Agency's 2024 national assessment:
# 2.4 million properties at risk from rivers or the sea and 4.6 million from surface water, of about 26 million.
D["fp"] = np.clip(sel(valley, ndi.mean) * (.6 + .8 * D.urban), .004, .5)
D["low"] = np.where(D.coast < 4, np.clip(sel(lowland, ndi.mean) * 1.6, .002, .6), 0)
D["sw"] = np.clip(.06 + .16 * D.urban + .5 * sel(np.exp(-relief / 25), ndi.mean) * .1, .05, .32)
eng = (D.nation == "England").values
def scale(col, target, top):
    w = D["pop"][eng] / 2.36; k = target / float((D[col][eng] * w).sum()); D[col] = np.clip(D[col] * k, 0, top); return k
# The model floods a share of each zone that grows with water depth, so zones are sized at about twice the 1-in-1000 footprint.
print("scale fp", round(scale("fp", 3.4e6, .8), 2), "low", round(scale("low", 4.5e6, .95), 2), "sw", round(scale("sw", 15e6, .75), 2))

# ---------- rain: NASA POWER daily, one 0.5 degree cell per district ----------
def gev_fit(X, prior=.1):
    x = np.sort(X, 1); n = x.shape[1]; j = np.arange(n)
    b0 = x.mean(1); b1 = (x * j / (n - 1)).mean(1); b2 = (x * j * (j - 1) / ((n - 1) * (n - 2))).mean(1)
    l1, l2, t3 = b0, 2 * b1 - b0, (6 * b2 - 6 * b1 + b0) / (2 * b1 - b0)
    c = 2 / (3 + t3) - math.log(2) / math.log(3); xi = np.clip(.4 * -(7.859 * c + 2.9554 * c * c) + .6 * prior, -.2, .3)
    xi = np.where(abs(xi) < .01, .01, xi); g = gamma(1 - xi); sc = l2 * xi / (g * (2 ** xi - 1))
    return np.stack([l1 - sc * (g - 1) / xi, sc, xi], 1)
cell = points(); days = pd.date_range("1981-01-01", "2024-12-31"); yr = days.year.values
series = {}
for la, lo in set(cell.values()):
    p = json.load(open(RAW / f"power/{la}_{lo}.json"))["properties"]["parameter"]["PRECTOTCORR"]
    v = np.array(list(p.values()), "f4"); v[v < -90] = np.nan; series[(la, lo)] = np.where(np.isnan(v), np.nanmean(v), v)
rain = np.stack([series[cell[c]] for c in D.code])
roll = lambda a, n: np.cumsum(np.pad(a, ((0, 0), (n, 0))), 1, dtype="f8")[:, n:] - np.cumsum(np.pad(a, ((0, 0), (n, 0))), 1, dtype="f8")[:, :-n]
r5, r10 = roll(rain, 5), roll(rain, 10)
Y = np.arange(1981, 2025); by = lambda a: np.stack([a[:, yr == y].max(1) for y in Y], 1)
rx1, rx5, rx10 = by(rain), by(r5), by(r10)
g1, g5, g10 = gev_fit(rx1), gev_fit(rx5), gev_fit(rx10)
zs = lambda a: stats.norm.ppf((stats.rankdata(a, axis=1) - .4) / (a.shape[1] + .2))
def loadings(Z, K):
    U, S_, _ = np.linalg.svd(Z - Z.mean(1, keepdims=True), full_matrices=False); return U[:, :K] * S_[:K] / math.sqrt(Z.shape[1]) * .92
K = 10; L5, L1 = loadings(zs(rx5), K), loadings(zs(rx1), K)
print("variance explained", round(float((L5 ** 2).sum(1).mean()), 2), round(float((L1 ** 2).sum(1).mean()), 2))
mr = np.stack([[rain[:, (days.month == m) & (yr == y)].sum(1) for y in Y] for m in range(1, 13)]).mean(1).T

# ---------- CMIP6 changes in heavy rain ----------
def cm(k): return np.load(RAW / f"cmip/{k}.npy")
glat = np.arange(49.5, 61.26, .25); glon = np.arange(-9, 2.26, .25)
assert cm("rx5day_hist").shape == (len(glat), len(glon)), cm("rx5day_hist").shape
gi = np.abs(glat[:, None] - D.lat.values).argmin(0); gj = np.abs(glon[:, None] - D.lon.values).argmin(0)
def field(k):                                                 # fill sea cells from the nearest land cell
    a = cm(k); m = np.isnan(a)
    if m.any(): j = ndi.distance_transform_edt(m, return_distances=False, return_indices=True); a = a[tuple(j)]
    return a[gi, gj]
def delta(v, q):
    b = field(f"{v}_hist"); return np.stack([[field(f"{v}_{s}_{p}_{q}") / np.maximum(b, 5) * 100 for p in PERS] for s in SSPS])
cmip = {k: [R(delta(v, q), 1) for q in ("p10", "median", "p90")] for k, v in (("rx5", "rx5day"), ("rx1", "rx1day"))}
warm = [[float(np.nanmean(cm(f"tas_{s}_{p}_median"))) for p in PERS] for s in SSPS]

# ---------- sea level and surge ----------
LL = {"Newlyn": (-5.543, 50.103), "Portsmouth": (-1.111, 50.802), "Dover": (1.323, 51.114), "Sheerness": (.743, 51.446), "Lowestoft": (1.75, 52.473),
      "Immingham": (-.187, 53.63), "North Shields": (-1.44, 55.007), "Aberdeen": (-2.077, 57.144), "Wick": (-3.086, 58.441), "Lerwick": (-1.14, 60.154),
      "Millport": (-4.906, 55.75), "Belfast": (-5.917, 54.6), "Heysham": (-2.92, 54.032), "Liverpool": (-3.0, 53.4), "Holyhead": (-4.62, 53.314),
      "Milford Haven": (-5.052, 51.707), "Hinkley Point": (-3.131, 51.211)}
# Gumbel scale of yearly maximum sea level, metres. Assumed from the published pattern: largest in the southern North Sea
# and the Bristol Channel, smallest in the west and the islands. Not fitted to gauge records.
SIG = {"Newlyn": .12, "Portsmouth": .14, "Dover": .2, "Sheerness": .26, "Lowestoft": .26, "Immingham": .23, "North Shields": .18, "Aberdeen": .16,
       "Wick": .15, "Lerwick": .13, "Millport": .17, "Belfast": .13, "Heysham": .2, "Liverpool": .2, "Holyhead": .15, "Milford Haven": .14, "Hinkley Point": .24}
sl = {}
for nm, i in TIDE.items():
    q = {x["scenario"]: x for x in json.load(open(RAW / f"ar6/{i}.json")) if x["process"] == "total" and x["confidence"] == "medium"}
    k = [q["ssp245"]["year"].index(float(y)) for y in (2030, 2050, 2070, 2090)]
    h = [l.split(";") for l in (RAW / f"psmsl/{i}.txt").read_text().splitlines()] if (RAW / f"psmsl/{i}.txt").exists() else []
    h = [(int(a[0]), int(a[1])) for a in h if len(a) > 1 and int(a[1]) > 0]; tr = round(float(np.polyfit(*zip(*h), 1)[0]), 2) if len(h) > 15 else None
    sl[nm] = dict(ll=LL[nm], sig=SIG[nm], trend=tr, years=len(h), proj=[[[q[f"ssp{s}"][f"height_{p}"][j] for p in (17, 50, 83)] for j in k] for s in SSPS])
gn = list(sl); gauge = [int(np.argmin([math.hypot(sl[g]["ll"][0] - x, sl[g]["ll"][1] - y) for g in gn])) for x, y in zip(D.lon, D.lat)]
coastal = D.low.values > 0; ci = np.where(coastal)[0]
xy = np.c_[D.lon[ci] * 111 * np.cos(np.radians(55)), D.lat[ci] * 111]; dist = np.hypot(*(xy[:, None] - xy[None]).transpose(2, 0, 1))
ev, evec = np.linalg.eigh(np.exp(-dist / 320)); top = np.argsort(ev)[::-1][:K]; LC = np.zeros((N, K)); LC[ci] = evec[:, top] * np.sqrt(ev[top]) * .95
london = D.code.str.startswith("E09").values
sopR = np.round(5 + 95 * D.urban ** .8); sopC = np.where(london, 1000, np.round(50 + 150 * D.urban))     # standard of protection, years
gl = []
for k, (la, lo) in GAUGES.items():
    p = RAW / f"glofas/{k}.json"
    if not p.exists(): continue
    q = json.load(open(p))["daily"]; s_ = pd.Series(q["river_discharge"], pd.to_datetime(q["time"])).astype(float); am = s_.groupby(s_.index.year).max().dropna()
    gl.append(dict(n=k, ll=[lo, la], m=R(s_.groupby(s_.index.month).mean(), 0), gev=R(gev_fit(am.values[None])[0], 3), max=round(am.max()), ymax=int(am.idxmax())))

# ---------- synthetic building stock ----------
REB = {"England": 205, "Wales": 180, "Scotland": 190, "Northern Ireland": 165}     # mean rebuild cost per home, £ thousand
D["homes"] = D["pop"] / 2.36
D["vres"] = D.homes * D.nation.map(REB) * np.where(london, 1.35, 1) * rng.lognormal(0, .08, N) / 1e3          # £ million
D["nonres"] = D.homes * (.045 + .05 * D.urban); D["vcom"] = D.vres * (.42 + .5 * D.urban) * rng.lognormal(0, .15, N)
d = {k: D[k].tolist() for k in ("code", "name", "nation")}
for k, n in dict(lon=3, lat=3, area=0, pop=0, homes=0, nonres=0, urban=3, elev=0, coast=1, fp=4, low=4, sw=4, vres=0, vcom=0).items(): d[k] = R(D[k], n)
d |= dict(g1=R(g1, 3), g5=R(g5, 3), g10=R(g10, 3), cmip=cmip, warm=R(warm, 2), gauge=gauge, sopR=sopR.tolist(), sopC=sopC.tolist(), mr=R(mr, 0),
          L5=np.round(L5 * 1000).astype(int).tolist(), L1=np.round(L1 * 1000).astype(int).tolist(), LC=np.round(LC * 1000).astype(int).tolist(), sea=sl, rivers=gl)
dump("lads.json", d)

# ---------- a sample portfolio of 2,500 buildings (synthetic) ----------
TYPES = ["Detached", "Semi-detached", "Terraced", "Flat block", "Office", "Shop", "Warehouse"]
VAL = [330, 230, 170, 1400, 2600, 900, 1800]                                          # mean rebuild value, £ thousand
w = (D.homes ** .85).values; lad = rng.choice(N, 2500, p=w / w.sum()); A = []
pix = {i: np.argwhere(ids == i + 1) for i in set(lad)}
for n, i in enumerate(lad):
    u = D.urban[i]; ty = int(rng.choice(7, p=np.array([.30 - .2 * u, .3 - .08 * u, .22 + .06 * u, .06 + .12 * u, .03 + .04 * u, .05 + .04 * u, .04 + .02 * u]) / 1))
    yb = int(np.clip(rng.choice([1890, 1930, 1960, 1985, 2005, 2016]) + rng.integers(-12, 13), 1850, 2025))
    zone = [rng.random() < min(.95, D.fp[i] * 2.2), rng.random() < min(.95, D.sw[i] * 1.2), rng.random() < min(.95, D.low[i] * 1.5)]
    P = pix[i]; vr = valley[P[:, 0], P[:, 1]]; q = P[rng.choice(len(P), p=(vr + 1e-3) / (vr + 1e-3).sum())] if zone[0] else P[rng.integers(len(P))]
    thr = round(float(np.clip(rng.normal(.18 if yb < 2009 else .3, .08), .02, .6)), 2)    # floor height above ground, newer homes built higher
    A.append([int(i), round(LON0 + (q[1] + rng.random()) / PPD, 4), round(LAT1 - (q[0] + rng.random()) / PPD, 4), ty, yb, round(VAL[ty] * rng.lognormal(0, .3)), thr,
              round(2 * math.sqrt(rng.random()), 2) if zone[0] else -1, round(.6 * math.sqrt(rng.random()), 2) if zone[1] else -1, round(2 * math.sqrt(rng.random()), 2) if zone[2] else -1])  # height in the zone, density 2h/H^2 as in the model
dump("portfolio.json", dict(types=TYPES, cols=["lad", "lon", "lat", "type", "built", "value_k", "floor_m", "river_m", "surface_m", "coast_m"], a=A))

# ---------- past events: real daily rain on today's buildings ----------
EV = [("summer07", "Summer floods", 2007, "2007-06-13", "2007-07-25"), ("cumbria09", "Cumbria floods", 2009, "2009-11-15", "2009-11-22"),
      ("winter14", "Winter storms", 2014, "2013-12-18", "2014-02-16"), ("desmond15", "Storms Desmond, Eva and Frank", 2015, "2015-12-03", "2016-01-03"),
      ("ciara20", "Storms Ciara and Dennis", 2020, "2020-02-07", "2020-02-20"), ("babet23", "Storm Babet", 2023, "2023-10-17", "2023-10-23")]
def gcdf(g, x): return np.exp(-np.maximum(1 + g[:, 2:] * (x - g[:, :1]) / g[:, 1:2], 1e-9) ** (-1 / g[:, 2:]))
def ginv(g, p): p = np.clip(p, 1e-6, .999); return g[:, :1] + g[:, 1:2] * ((-np.log(p)) ** -g[:, 2:] - 1) / g[:, 2:]
reps = []
for key, title, y, a, b in EV:
    m = (days >= a) & (days <= b)
    eq = np.maximum.accumulate(np.maximum(r5[:, m], ginv(g5, gcdf(g10, r10[:, m]))), 1)
    reps.append(dict(id=key, title=title, year=y, start=a, rain=np.round(rain[:, m]).astype(int).T.tolist(), eq=np.round(eq).astype(int).T.tolist(), r1=np.round(np.maximum.accumulate(rain[:, m], 1)).astype(int).T.tolist()))
    print(key, "rarest 5-day rain, years:", round(float((1 / (1 - gcdf(g5, eq[:, -1:]))).max()), 0))
dump("replays.json", reps)

# ---------- city twins ----------
def occurrence(p): a = np.asarray(Image.open(p).convert("RGBA")).astype(float); return np.repeat(np.where(a[..., 3] > 0, np.clip(1 - a[..., 0] / 255, .01, 1), 0)[..., None], 3, 2)
cities = []
for nm, (lon, lat, kind, gname) in CITIES.items():
    def mosaic(src, z, n, read):
        hx, hy = tile(lon, lat, z); h_ = 2 ** (z - 11); xa, ya = int(hx - h_), int(hy - h_); A_ = np.zeros((n * 256, n * 256, 3))
        for p in glob.glob(str(RAW / f"city/{nm}/{src}_*")):
            x, y = map(int, pathlib.Path(p).stem.split("_")[1:]); i, j = y - ya, x - xa
            if 0 <= i < n and 0 <= j < n: A_[i * 256:(i + 1) * 256, j * 256:(j + 1) * 256] = read(p)
        a, b = int((hy - h_ - ya) * 256), int((hx - h_ - xa) * 256); s_ = int(2 * h_ * 256); return A_[a:a + s_, b:b + s_]
    e = mosaic("dem", 11, 3, lambda p: np.repeat(decode(p)[..., None], 3, 2))[..., 0]
    img = Image.open(ROOT_S2 / f"{nm}.png").convert("RGB")      # Copernicus Sentinel-2, from pipeline/s2.py
    img.save(OUT / f"city_{nm}.jpg", quality=80)
    a = np.asarray(img.resize((512, 512), Image.BOX)).astype(float); lum = a.mean(2)
    fine = ndi.maximum_filter(mosaic("gsf", 13, 9, occurrence)[..., 0], 5)    # 4.5 fine pixels a cell; keep the wettest so narrow rivers survive
    occ = np.maximum(mosaic("gsw", 11, 3, occurrence)[..., 0], np.asarray(Image.fromarray(fine.astype("f4")).resize((512, 512), Image.NEAREST)))
    cut = .5 if kind == "coast" else .01                    # narrow rivers fill only part of a 30 m Landsat pixel, so any detection counts
    water = ndi.binary_closing(occ >= cut) | (occ >= cut) | ((e <= -1) & (occ > 0)); e = np.maximum(e, -2)
    es = ndi.gaussian_filter(np.where(water, np.maximum(e, 0), e), 1.6)
    low = ndi.gaussian_filter(ndi.percentile_filter(es, 8, size=31), 8); rel_ = np.maximum(es - low, 0)
    lb, _ = ndi.label(ndi.binary_closing(water, iterations=4) | water); sz = np.bincount(lb.ravel()); sz[0] = 0; main_ = (sz[lb] > (400 if kind == "coast" else 150)) & (lb > 0); dw = ndi.distance_transform_edt(~main_)
    if kind == "river":                                      # height above the nearest river cell (HAND), not above local low ground
        ii = ndi.distance_transform_edt(~main_, return_distances=False, return_indices=True); rel_ = np.maximum(es - ndi.median_filter(es, 3)[tuple(ii)], 0)
    rgpng(np.maximum(es + 5, 0) * 20, f"dem_{nm}.png")                              # stored 5 m up so land below sea level survives
    Image.fromarray(np.dstack([np.clip(rel_ * 10, 0, 255), np.clip(dw, 0, 255), np.where(water, 255, np.clip(occ * 250, 0, 250))]).astype("u1")).save(OUT / f"hyd_{nm}.png", optimize=True)
    sat = (a.max(2) - a.min(2)) / np.maximum(a.max(2), 1); built = np.clip(1 - sat * 2.4, 0, 1) * np.clip((lum - 50) / 60, 0, 1); built = ndi.gaussian_filter(built, 1.5); built[water | (es > 150)] = 0
    yy, xx = np.mgrid[:512, :512]; rc = np.hypot(yy - 256, xx - 256); p = (built ** 2.2 * np.exp(-(rc / 230) ** 2)).ravel(); kk = rng.choice(512 * 512, 2200, replace=False, p=p / p.sum())
    B = []
    for q in kk:
        y, x = divmod(int(q), 512); core = math.exp(-rc[y, x] / 110); ty = int(rng.choice(3, p=[.74 - .2 * core, .16 + .24 * core, .1 - .04 * core]))
        fl = int(np.clip(rng.lognormal([.75, 1.1, .3][ty] + (1.1 if nm == "London" else .5) * core, .5), 1, 40)); area = rng.lognormal([4.4, 6.0, 7.4][ty], .5)
        B.append([round(x + rng.random(), 1), round(y + rng.random(), 1), ty, fl, round(area * min(fl, 8) * [2000, 2600, 1300][ty] / 1e6, 3), int(np.clip(rng.choice([1900, 1935, 1965, 1990, 2012]) + rng.integers(-15, 15), 1850, 2025))])
    mpp = 156543.03 * math.cos(math.radians(lat)) / 2 ** 11; x, y = px(lon, lat); v = ids[int(y), int(x)]; dd = int(v) - 1 if v else int(np.argmin(np.hypot(D.lon - lon, D.lat - lat)))
    cities.append(dict(n=nm, ll=[lon, lat], kind=kind, mpp=round(mpp, 1), d=dd, gauge=gname, a=B)); print(nm, "water", round(water.mean(), 2), "district", D.name[dd])
dump("cities.json", cities)
