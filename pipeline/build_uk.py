"""Turn data/raw/uk into the compact files the UK flood demo loads from public/data/uk.

Everything here comes from real data or is drawn from the distribution of real data (see pipeline/uk_real.py for sources).
Draws use a fixed seed: postcodes for the sample portfolio, a building's type and age from its LSOA's mix, and where in its
Environment Agency likelihood band a building's flood onset falls.
Run: .venv/bin/python pipeline/build_uk.py
"""
import glob, json, math, pathlib, re
import numpy as np, pandas as pd
from PIL import Image, ImageDraw
from scipy import ndimage as ndi, stats
from scipy.special import gamma
from shapely.geometry import shape
from fetch import RAW as ROOT, tile
from fetch_uk import BOX, CITIES, GAUGES, TIDE, points
import uk_real as U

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
# Terrain proxies for flood exposure. Used only to fill in Wales, Scotland and Northern Ireland, which have no open
# postcode-level flood counts: each is scaled so that, across England, it reproduces the Environment Agency's counts.
D["tf"] = np.clip(sel(valley, ndi.mean) * (.6 + .8 * D.urban), .004, .5)
D["tl"] = np.where(D.coast < 4, np.clip(sel(lowland, ndi.mean) * 1.6, .002, .6), 0)
D["ts"] = np.clip(.06 + .16 * D.urban + .5 * sel(np.exp(-relief / 25), ndi.mean) * .1, .05, .32)
eng = (D.nation == "England").values

# ---------- real building stock ----------
def mode(keys, vals):                                       # most common value per key
    t = pd.DataFrame({"k": keys, "v": vals}).groupby(["k", "v"]).size().reset_index(name="n").sort_values("n").drop_duplicates("k", keep="last")
    return pd.Series(t.v.values, index=t.k.values)
pc = U.onspd(); X, Y = px(pc.lon.values, pc.lat.values); ok = (X >= 0) & (X < W) & (Y >= 0) & (Y < H)
li = np.full(len(pc), -1); li[ok] = ids[Y[ok].astype(int), X[ok].astype(int)] - 1; pc["i"] = li
lad_of = mode(pc.lad26cd[li >= 0].values, li[li >= 0]); pc.loc[pc.i < 0, "i"] = pc.lad26cd.map(lad_of).fillna(-1).astype(int)   # centroids on a coastal pixel
pc = pc[pc.i >= 0].reset_index(drop=True); print(len(pc), "live postcodes placed")
lsoa_of = mode(pc.lsoa21cd.values, pc.i.values); pc_i = pd.Series(pc.i.values, index=pc.pcds.values); pre_i = mode(pc.pcds.str[:-1].values, pc.i.values)
pcs_per_lad = np.bincount(pc.i[pc.usrtypind == 0], minlength=N)
hl, per = U.homes_lsoa(); hl["i"] = lsoa_of.reindex(hl.index).values; hl = hl[hl.i.notna()]
byT = hl.groupby("i")[U.HOME_TYPES].sum().reindex(range(N)).fillna(0)
ew = D.nation.isin(["England", "Wales"]).values
floor_home = float((hl[U.HOME_TYPES] * pd.Series(U.FLOOR_M2)).sum(1).sum() / hl[U.HOME_TYPES].values.sum())
D["homes"] = np.where(ew, byT.sum(1), D["pop"] / np.where(D.nation == "Scotland", 2.12, 2.5))   # NRS 2023 and NISRA average household size
D["floor_res"] = np.where(ew, (byT * pd.Series(U.FLOOR_M2)).sum(1), D.homes * floor_home)
cnt, fs, ncount = U.business_lad(); m = lambda ser: ser.groupby(ser.index.map(lad_of)).sum().reindex(range(N)).fillna(0).values
fs_com, fs_ind, nres = m(fs.retail + fs.office + fs.other), m(fs.industry), m(cnt)
rate = lambda a: a[ew].sum() / D["pop"][ew].sum() * D["pop"]
D["nonres"] = np.where(ew, nres, rate(nres)); D["fs_com"] = np.where(ew, fs_com, rate(fs_com)); D["fs_ind"] = np.where(ew, fs_ind, rate(fs_ind))
# GEM replacement cost of buildings (structure, not contents) by nation, US$ 2021 -> GBP at 0.727, then +20% for UK rebuild costs since 2021 (BCIS).
GBP = .727 * 1.20; G = U.gem()["United_Kingdom"].set_index(["NAME_1", "OCCUPANCY"])["BLDG_REPL_COST_USD"] * GBP / 1e6
COST = {}; D["vres"] = 0.; D["vcom"] = 0.
for nat in NATION.values():
    k = (D.nation == nat).values
    D.loc[k, "vres"] = G[nat, "RES"] * D.floor_res[k] / D.floor_res[k].sum()
    D.loc[k, "vcom"] = G[nat, "COM"] * D.fs_com[k] / D.fs_com[k].sum() + G[nat, "IND"] * D.fs_ind[k] / D.fs_ind[k].sum()
    COST[nat] = [G[nat, "RES"] * 1e6 / D.floor_res[k].sum(), G[nat, "COM"] * 1e6 / D.fs_com[k].sum(), G[nat, "IND"] * 1e6 / D.fs_ind[k].sum()]   # GBP per m2
print("homes", round(D.homes.sum() / 1e6, 1), "m; business", round(D.nonres.sum() / 1e6, 2), "m; value", round(D.vres.sum() / 1e6, 2), "+", round(D.vcom.sum() / 1e6, 2), "GBP tn; cost/m2", {k: [round(x) for x in v] for k, v in COST.items()})

# ---------- Environment Agency flood likelihood bands ----------
# Rivers and sea: properties in each band, by postcode (High > 1 in 30 a year, Medium 1 in 30-100, Low 1 in 100-1,000, Very low < 1 in 1,000).
# Surface water: the search tool counts addresses by their worst band from any source; the part beyond rivers and sea is surface water.
code, cntpc, rr, rn = U.ea_rivers_sea(); full = pd.Series(code).map(pc_i); part = pd.Series(code).str.rstrip("*").map(pre_i)
ri = full.fillna(part).fillna(-1).astype(int).values; print("rivers and sea postcodes placed:", round((ri >= 0).mean() * 100, 1), "%")
bR = np.zeros((3, 4, N)); bC = np.zeros((3, 4, N))
for b in range(4): bR[0, b] = np.bincount(ri[ri >= 0], rr[ri >= 0, b], N); bC[0, b] = np.bincount(ri[ri >= 0], rn[ri >= 0, b], N)
acode, aband = U.ea_all(); ai = pd.Series(acode).map(pc_i).fillna(-1).astype(int).values
comb = np.stack([np.bincount(ai[ai >= 0], aband[ai >= 0, b], N) for b in range(3)])
cum = lambda a: np.cumsum(a, 0); rs = bR[0, :3] + bC[0, :3]
sw = np.diff(np.maximum.accumulate(np.maximum(cum(comb) - cum(rs), 0), 0), axis=0, prepend=0)
hs = D.homes.values / (D.homes.values + D.nonres.values); bR[1, :3] = sw * hs; bC[1, :3] = sw * (1 - hs)
cf = np.where(D.coast < 4, D.tl / np.maximum(D.tf + D.tl, 1e-9), 0)        # share of rivers-and-sea risk that is the sea, from terrain
bR[2], bC[2] = bR[0] * cf, bC[0] * cf; bR[0], bC[0] = bR[0] * (1 - cf), bC[0] * (1 - cf)
allb = (D.homes + D.nonres).values; proxy = [D.tf.values, D.ts.values, D.tl.values]
for k in range(3):                                          # outside England: terrain proxy scaled to England's counts, band by band
    for b in range(4):
        tot = bR[k, b] + bC[k, b]; a = tot[eng].sum() / max(1e-9, (proxy[k] * allb)[eng].sum()); est = a * proxy[k] * allb
        bR[k, b] = np.where(eng, bR[k, b], est * hs); bC[k, b] = np.where(eng, bC[k, b], est * (1 - hs))
print("England, thousands in High/Medium/Low/Very low:", {s_: (bR[k] + bC[k])[:, eng].sum(1).round(-3) // 1000 for k, s_ in enumerate(("river", "surface", "coast"))})
# Scotland, rivers and the sea: SEPA's National Flood Risk Assessment 2025 counts homes at 1 in 200 in each council (inside its
# Potentially Vulnerable Areas). The terrain proxy found only 0.3 of them (validation layer), so each council's river and coast
# bands are scaled to SEPA's count; surface water is left on the proxy, which already ranks councils as SEPA does.
SEPA_F = ROOT.parents[1] / "data/validation/uk_scotland_la.csv"
if SEPA_F.exists():
    sepa = pd.read_csv(SEPA_F); key = lambda s: re.sub(r"[^a-z]", "", str(s).lower().replace("&", "and").replace("city of ", "").replace("na h-eileanan siar", "eilean siar"))
    sepa = {key(r.la): r for r in sepa.itertuples()}; f200 = [1, 1, (math.log(200) - math.log(100)) / (math.log(1000) - math.log(100)), 0]
    sco = (D.nation == "Scotland").values; scaled = 0
    for k, src in ((0, "f"), (2, "c")):
        shape = (bR[k] + bC[k])[:, sco].sum(1); shape = shape / max(1e-9, (shape * f200).sum())          # Scotland's band mix, per home at 1 in 200
        for i in np.where(sco)[0]:
            r = sepa.get(key(D.name[i]))
            if r is None: continue
            want = getattr(r, f"homes_{src}_medrisk"); have = (bR[k, :, i] * f200).sum()
            if have > 0: m = want / have; bR[k, :, i] *= m; bC[k, :, i] *= m
            elif want > 0: bR[k, :, i] = want * shape; bC[k, :, i] = want * shape * (1 - hs[i]) / max(hs[i], 1e-9)
            scaled += 1
    print("Scotland: river and coast bands scaled to SEPA in", scaled // 2, "councils; homes at 1 in 200:", round(float(sum((bR[k][:, sco] * np.array(f200)[:, None]).sum() for k in (0, 2)))))
D["est"] = (~eng).astype(int)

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
g30, g60 = gev_fit(by(roll(rain, 30))), gev_fit(by(roll(rain, 60)))   # long wet spells: big rivers and groundwater answer to a month or two of rain
def wet(n, m):   # n-day rain in a replay: the weeks before count (soaked ground) only where the event itself brought at least half of it
    tot, own = roll(rain, n)[:, m], roll(rain * m, n)[:, m]; return np.where(own >= .5 * tot, tot, own)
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
# Storm tide (surge plus tide) for return periods 1 to 1,000 years at the nearest COAST-RP point to each gauge, metres above mean sea level.
cx_, cy_, clv, CRP = U.coast_rp()
def tide_curve(lo, la):
    dd = np.hypot((cx_ - lo) * math.cos(math.radians(la)), cy_ - la); j_ = int(np.argmin(dd)); return R(clv[j_], 2), round(float(dd[j_]) * 111, 1)
sl = {}
for nm, i in TIDE.items():
    q = {x["scenario"]: x for x in json.load(open(RAW / f"ar6/{i}.json")) if x["process"] == "total" and x["confidence"] == "medium"}
    k = [q["ssp245"]["year"].index(float(y)) for y in (2030, 2050, 2070, 2090)]
    h = [l.split(";") for l in (RAW / f"psmsl/{i}.txt").read_text().splitlines()] if (RAW / f"psmsl/{i}.txt").exists() else []
    h = [(int(a[0]), int(a[1])) for a in h if len(a) > 1 and int(a[1]) > 0]; tr = round(float(np.polyfit(*zip(*h), 1)[0]), 2) if len(h) > 15 else None
    curve, km = tide_curve(*LL[nm]); sl[nm] = dict(ll=LL[nm], rpl=curve, km=km, trend=tr, years=len(h), proj=[[[q[f"ssp{s}"][f"height_{p}"][j] for p in (17, 50, 83)] for j in k] for s in SSPS])
gn = list(sl); gauge = [int(np.argmin([math.hypot(sl[g]["ll"][0] - x, sl[g]["ll"][1] - y) for g in gn])) for x, y in zip(D.lon, D.lat)]
coastal = (bR[2] + bC[2]).sum(0) > 0; ci = np.where(coastal)[0]
xy = np.c_[D.lon[ci] * 111 * np.cos(np.radians(55)), D.lat[ci] * 111]; dist = np.hypot(*(xy[:, None] - xy[None]).transpose(2, 0, 1))
ev, evec = np.linalg.eigh(np.exp(-dist / 320)); top = np.argsort(ev)[::-1][:K]; LC = np.zeros((N, K)); LC[ci] = evec[:, top] * np.sqrt(ev[top]) * .95
gl = []
for k, (la, lo) in GAUGES.items():
    p = RAW / f"glofas/{k}.json"
    if not p.exists(): continue
    q = json.load(open(p))["daily"]; s_ = pd.Series(q["river_discharge"], pd.to_datetime(q["time"])).astype(float); am = s_.groupby(s_.index.year).max().dropna()
    gl.append(dict(n=k, ll=[lo, la], m=R(s_.groupby(s_.index.month).mean(), 0), gev=R(gev_fit(am.values[None])[0], 3), max=round(am.max()), ymax=int(am.idxmax())))

# ---------- districts out ----------
d = {k: D[k].tolist() for k in ("code", "name", "nation")}
for k, n in dict(lon=3, lat=3, area=0, pop=0, homes=0, nonres=0, urban=3, elev=0, coast=1, vres=0, vcom=0, est=0).items(): d[k] = R(D[k], n)
d |= dict(g1=R(g1, 3), g5=R(g5, 3), g10=R(g10, 3), cmip=cmip, warm=R(warm, 2), gauge=gauge, mr=R(mr, 0), bR=np.round(bR).astype(int).tolist(), bC=np.round(bC).astype(int).tolist(),
          L5=np.round(L5 * 1000).astype(int).tolist(), L1=np.round(L1 * 1000).astype(int).tolist(), LC=np.round(LC * 1000).astype(int).tolist(), sea=sl, rivers=gl)
dump("lads.json", d)

# ---------- sample portfolio: 2,500 real postcodes ----------
# Homes at residential postcodes, businesses at large-user postcodes, both drawn at random from the ONS Postcode Directory.
# A building's flood band is drawn from its postcode's Environment Agency counts (outside England, its district's estimated mix);
# its flood onset falls at random within the band; type and age are drawn from its LSOA's Council Tax mix.
rng = np.random.default_rng(7)
TYPES = ["Detached", "Semi-detached", "Terraced", "Flat", "Bungalow", "Office", "Shop", "Warehouse"]
BAND_RP = [(3, 30), (30, 100), (100, 1000), (1000, 10000)]
rs_pc = dict(zip(code, range(len(code)))); al_pc = dict(zip(acode, range(len(acode))))
pctot = np.where(pcs_per_lad > 0, allb / np.maximum(pcs_per_lad, 1), 15)      # addresses per residential postcode, by district
nat_mix = hl[U.HOME_TYPES].sum().values; nat_mix = nat_mix / nat_mix.sum(); nat_per = per.sum().values; nat_per = nat_per / nat_per.sum()
per_years = [U.period_years(c) for c in per.columns]
avg_m2 = {"Office": float(fs.office.sum() / ncount["offices"]), "Shop": float(fs.retail.sum() / ncount["retail"]), "Warehouse": float(fs.industry.sum() / ncount["industry"])}
def band_probs(pcode, i, home):
    out = np.zeros((3, 4))
    if eng[i]:
        r = rs_pc.get(pcode); r = r if r is not None else rs_pc.get(pcode[:-1] + "*")
        if r is not None: rp_ = (rr[r] if home else rn[r]) / max(1, cntpc[r]); out[2] = rp_ * cf[i]; out[0] = rp_ * (1 - cf[i])
        a_ = al_pc.get(pcode)
        if a_ is not None:
            rs_c = np.cumsum((rr[r] + rn[r])[:3]) if r is not None else np.zeros(3)
            out[1, :3] = np.diff(np.maximum.accumulate(np.maximum(np.cumsum(aband[a_]) - rs_c, 0)), prepend=0) / pctot[i]
    else:
        for k in range(3): out[k] = (bR[k, :, i] + bC[k, :, i]) / allb[i]
    return np.clip(out, 0, 1)
A = []
for home, rows in ((True, pc[pc.usrtypind == 0].sample(2150, random_state=7)), (False, pc[pc.usrtypind == 1].sample(350, random_state=8))):
    for r in rows.itertuples():
        i = int(r.i); nat = D.nation[i]; Ts = [-1, -1, -1]
        pr = band_probs(r.pcds, i, home)
        for k in range(3):
            u = rng.random(); c_ = np.cumsum(pr[k])
            b = int(np.searchsorted(c_, u, side="right"))
            if b < 4: lo, hi = BAND_RP[b]; Ts[k] = round(float(math.exp(rng.uniform(math.log(lo), math.log(hi)))), 1)
        if home:
            mix = hl.loc[r.lsoa21cd, U.HOME_TYPES].values if r.lsoa21cd in hl.index else nat_mix * 0
            mix = mix / mix.sum() if mix.sum() > 0 else nat_mix; ty_ = U.HOME_TYPES[rng.choice(5, p=mix)]; t = ["house_detached", "house_semi", "house_terraced", "flat_mais", "bungalow"].index(ty_)
            pm = per.loc[r.lsoa21cd].values if r.lsoa21cd in per.index else nat_per * 0; pm = pm / pm.sum() if pm.sum() > 0 else nat_per
            y0, y1 = per_years[rng.choice(len(pm), p=pm)]; built = int(rng.integers(y0, y1 + 1)); value = U.FLOOR_M2[ty_] * COST[nat][0]
            floor = .3 if built >= 2009 else .15            # threshold above ground; post-2009 guidance raises new homes in flood zones
        else:
            sh = np.array([fs.office.get(D.code[i], 0), fs.retail.get(D.code[i], 0), fs.industry.get(D.code[i], 0)], float) / np.array(list(avg_m2.values()))
            sh = sh / sh.sum() if sh.sum() > 0 else np.array([ncount["offices"], ncount["retail"], ncount["industry"]], float) / sum((ncount["offices"], ncount["retail"], ncount["industry"]))
            t = 5 + int(rng.choice(3, p=sh)); built = 0; value = avg_m2[TYPES[t]] * COST[nat][2 if t == 7 else 1]; floor = .1
        A.append([i, round(r.lon, 5), round(r.lat, 5), t, built, round(value / 1e3), floor, *Ts])
print("portfolio at risk by source:", [sum(a[7 + k] > 0 for a in A) for k in range(3)])
dump("portfolio.json", dict(types=TYPES, cols=["lad", "lon", "lat", "type", "built", "value_k", "floor_m", "river_T", "surface_T", "coast_T"], a=A))

# ---------- past events: real daily rain on today's buildings ----------
EV = [("summer07", "Summer floods", 2007, "2007-06-13", "2007-07-25"), ("cumbria09", "Cumbria floods", 2009, "2009-11-15", "2009-11-22"),
      ("winter14", "Winter storms", 2014, "2013-12-18", "2014-02-16"), ("desmond15", "Storms Desmond, Eva and Frank", 2015, "2015-12-03", "2016-01-03"),
      ("ciara20", "Storms Ciara and Dennis", 2020, "2020-02-07", "2020-02-20"), ("babet23", "Storm Babet", 2023, "2023-10-17", "2023-10-23")]
def gcdf(g, x): return np.exp(-np.maximum(1 + g[:, 2:] * (x - g[:, :1]) / g[:, 1:2], 1e-9) ** (-1 / g[:, 2:]))
def ginv(g, p): p = np.clip(p, 1e-6, .999); return g[:, :1] + g[:, 1:2] * ((-np.log(p)) ** -g[:, 2:] - 1) / g[:, 2:]
reps = []
for key, title, y, a, b in EV:
    m = (days >= a) & (days <= b)
    eq = np.maximum.accumulate(np.maximum.reduce([r5[:, m], ginv(g5, gcdf(g10, r10[:, m])), ginv(g5, gcdf(g30, wet(30, m))), ginv(g5, gcdf(g60, wet(60, m)))]), 1)
    reps.append(dict(id=key, title=title, year=y, start=a, rain=np.round(rain[:, m]).astype(int).T.tolist(), eq=np.round(eq).astype(int).T.tolist(), r1=np.round(np.maximum.accumulate(rain[:, m], 1)).astype(int).T.tolist()))
    print(key, "rarest 5-day rain, years:", round(float((1 / (1 - gcdf(g5, eq[:, -1:]))).max()), 0))
dump("replays.json", reps)

# ---------- city twins ----------
from city_bld import city_buildings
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
    B = city_buildings(nm, lon, lat, COST[D.nation[int(ids[int(px(lon, lat)[1]), int(px(lon, lat)[0])]) - 1]], 1e6)
    mpp = 156543.03 * math.cos(math.radians(lat)) / 2 ** 11; x, y = px(lon, lat); v = ids[int(y), int(x)]; dd = int(v) - 1 if v else int(np.argmin(np.hypot(D.lon - lon, D.lat - lat)))
    cities.append(dict(n=nm, ll=[lon, lat], kind=kind, mpp=round(mpp, 1), d=dd, gauge=gname, a=B)); print(nm, "water", round(water.mean(), 2), "district", D.name[dd])
dump("cities.json", cities)
