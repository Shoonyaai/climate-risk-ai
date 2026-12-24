"""Asset-level register for the UK, India and the contiguous US: real assets, each with a replacement value and flood depth curves.

Stage 1 (register): builds data/raw/assets/register_<UK|IN>.parquet from
  buildings      stratified sample of real Overture footprints (assets_fetch.py), valued at floor area x GEM cost per m2 for its use
  hospitals, schools, rail stations   Overture places (high confidence; hospitals by name), valued from WSF 3D building volume at the site
  airports       OurAirports, large and medium with an IATA code, valued from WSF 3D building volume within 1 km (terminals and hangars, not runways)
  ports          Natural Earth ports, valued from WSF 3D building volume within 1 km (sheds and terminals, not quays)
  power plants   WRI Global Power Plant Database v1.3 (5 MW and over, onshore), valued at capacity x IEA overnight cost for its fuel
Stage 2 (hazard): river and coastal depth curves from WRI Aqueduct; in England, the Environment Agency's own depth bands at the point
  (ea_query.py) for rivers and sea and for surface water, today and under its climate change scenario.
In the US, FEMA's flood zone and base flood elevation at each asset, with ground height from USGS 3DEP, set the curve (fema_curves).
Writes public/data/uk/assets.json, public/data/us/assets.json and public/data/assets.json.
Run: .venv/bin/python pipeline/assets_build.py [register|hazard]
"""
import json, math, sys, numpy as np, pandas as pd, rasterio, rasterio.windows, shapefile
from PIL import Image
from fetch import RAW
import aqueduct
A = RAW / "assets"; PUB = RAW.parents[1] / "public/data"
rng = np.random.default_rng(11)
CLASSES = ["Home", "Shop or office", "Industrial", "Hospital", "School", "Rail station", "Airport", "Port", "Power plant", "Other building"]
KIND = [0, 1, 2, 1, 1, 1, 1, 2, 2, 1]          # damage curve: 0 residential, 1 commercial, 2 industrial
USE = {"residential": 0, "commercial": 1, "industrial": 2, "agricultural": 2, "medical": 3, "education": 4, "transportation": 5,
       "civic": 9, "religious": 9, "service": 9, "entertainment": 9, "military": 9}
# Replacement cost of a power plant, US$ per kW of capacity (2023-24), by country:
#   US: EIA / Sargent & Lundy capital cost study for AEO2025 (Table 1-2): coal 4,103, combined cycle 868-921, AP1000 7,861,
#       wind 1,489, solar 1,502, geothermal 3,963, batteries 1,744; hydro 5,000 sits between large-dam costs and EIA's 7,073
#       for a new 100 MW reach; biomass and waste from EIA's earlier non-capture estimates.
#   CA: as the US, with hydro and nuclear from recent Canadian builds: Site C C$16bn for 1,100 MW, Keeyask C$8.7bn for 695 MW,
#       La Romaine about C$4,000 per kW; Darlington's refurbishment and SMR budgets bracket nuclear.
#   UK: DESNZ Electricity Generation Costs 2023 (onshore ~1,700, offshore ~3,500, so 2,600 for the mix), CCGT ~1,000,
#       solar ~900; nuclear from Hinkley Point C and Sizewell C budgets; energy from waste ~7,000.
#   IN: CERC and CEA benchmarks and recent awards: supercritical coal about Rs 8.5-9 crore per MW, solar Rs 4, wind Rs 6.5,
#       hydro Rs 13-15 (Subansiri Lower, Rs 26,000 crore for 2,000 MW), nuclear about Rs 20 (Kudankulam 3 and 4).
# This is the cost of the whole plant; a flood reaches only part of it (src/assets.js EXPOSED: a dam's civil works pass floods).
CAPEX = {"UK": dict(Coal=3500, Gas=1000, Oil=1300, Nuclear=10000, Hydro=4500, Wind=2600, Solar=900, Biomass=3500, Waste=7000, Storage=1100, Cogeneration=1500, **{"Wave and Tidal": 6000}),
         "IN": dict(Coal=1100, Gas=600, Oil=700, Nuclear=2400, Hydro=1700, Wind=800, Solar=500, Biomass=1100, Waste=2500, Storage=900, Cogeneration=700),
         "US": dict(Coal=4100, Gas=900, Oil=1600, Nuclear=7900, Hydro=5000, Wind=1500, Solar=1500, Biomass=4500, Waste=7500, Storage=1750, Cogeneration=1500, Geothermal=4000, Petcoke=4100),
         "CA": dict(Coal=4100, Gas=1000, Oil=1600, Nuclear=9000, Hydro=6000, Wind=1600, Solar=1500, Biomass=4500, Waste=7500, Storage=1750, Cogeneration=1500)}
FX = {"UK": .79 / 1e6, "IN": 83 / 1e7, "US": 1 / 1e6, "CA": 1.37 / 1e6}          # US$ -> GBP million, rupees crore, US$ or C$ million, 2025
CC = {"UK": ("GB", "GBR"), "IN": ("IN", "IND"), "US": ("US", "USA"), "CA": ("CA", "CAN")}       # ISO codes: places and airports, power plants
USBOX = (-125.2, 24.2, -66.6, 49.6)                                         # build_us.py BOX
CABOX = (-139.1, 41.6, -52.5, 62.7)                                         # build_ca.py BOX
WSF = "/vsicurl/https://download.geoservice.dlr.de/WSF3D/files/global/WSF3D_V02_{}.tif"

def districts(reg):
    if reg == "UK":
        d = json.load(open(PUB / "uk/lads.json")); im = PUB / "uk/ids.png"; box = (-8.8, 49.8, 2, 61)
    elif reg == "US":
        d = json.load(open(PUB / "us/counties.json")); im = PUB / "us/ids.png"; box = USBOX
    elif reg == "CA":
        d = json.load(open(PUB / "ca/divisions.json")); im = PUB / "ca/ids.png"; box = CABOX
    else:
        d = json.load(open(PUB / "districts.json")); im = PUB / "ids.png"; box = None
    a = np.asarray(Image.open(im).convert("RGB")).astype(int); ids = a[..., 0] * 256 + a[..., 1]
    return d, ids, box
def locate(reg, lon, lat):
    d, ids, box = districts(reg); H, W = ids.shape
    if box is None: box = (67.5, 6.0, 98.0, 37.6)          # build.py LON0, LAT0, LON1, LAT1
    x = ((np.asarray(lon) - box[0]) / (box[2] - box[0]) * W).astype(int); y = ((box[3] - np.asarray(lat)) / (box[3] - box[1]) * H).astype(int)
    ok = (x >= 0) & (x < W) & (y >= 0) & (y < H); v = np.zeros(len(x), int); v[ok] = ids[y[ok], x[ok]]
    v[v > len(d["name"])] = 0                      # 60000 marks the sea in the India raster
    return v - 1                                   # -1: sea or outside the country

def wsf_points(kind, lon, lat, k=0):
    """WSF 3D value at each point; k > 0 sums a (2k+1)^2 block of ~90 m cells around it. 8 parallel readers, with retries."""
    import concurrent.futures as cf, threading
    loc = threading.local()
    import time
    def one(xy):
        for t in range(6):
            try:
                if not hasattr(loc, "s"): loc.s = rasterio.open(WSF.format(kind))
                r, c = loc.s.index(*xy); a = loc.s.read(1, window=((r - k, r + k + 1), (c - k, c + k + 1)), boundless=True, fill_value=0).astype(float)
                return a[a > 0].sum()
            except rasterio.errors.RasterioError:
                if hasattr(loc, "s"): del loc.s
                time.sleep(1 + 3 * t)
        return np.nan
    with cf.ThreadPoolExecutor(8) as ex: return np.array(list(ex.map(one, zip(lon, lat))))

def register(reg):
    d, _, _ = districts(reg); cost = cost_table(reg, d)
    rows = []
    # buildings
    b = pd.read_parquet(A / f"buildings_{reg}.parquet"); b = b[(b.area_m2 >= 30) & (b.subtype.fillna("") != "outbuilding")]
    b = b[locate(reg, b.lon.values, b.lat.values) >= 0]          # inside the country first, so neighbours in the box do not use up the sample
    b["cls"] = [USE.get(s, 9) if isinstance(s, str) else 0 for s in b.subtype]          # untagged footprints are nearly all homes
    take = {0: 1500, 1: 1200, 2: 1000, 3: 300, 4: 300, 5: 100, 9: 600}
    b = pd.concat([g.sample(min(len(g), take.get(c, 300)), random_state=1) for c, g in b.groupby("cls")])
    fl = b.floors.astype(float).values; fl = np.where(np.isnan(fl), b.height.astype(float).values / 3.2, fl)
    miss = np.isnan(fl); print(reg, "buildings", len(b), "floors from WSF 3D for", int(miss.sum()), flush=True)
    if miss.any(): fl[miss] = wsf_points("BuildingHeight", b.lon.values[miss], b.lat.values[miss]) / 10 / 3.2
    fl = np.clip(np.round(np.nan_to_num(fl, nan=1)), 1, 80)
    for r, f in zip(b.itertuples(), fl):
        rows.append(dict(name=r.name if isinstance(r.name, str) else "", cls=int(r.cls), sub=r.subtype if isinstance(r.subtype, str) else "untagged", lon=r.lon, lat=r.lat,
                         size=round(r.area_m2), floors=int(f), basis="footprint", src="Overture"))
    # hospitals, schools, rail stations
    p = pd.read_parquet(A / (f"places_{reg}.parquet" if reg in ("US", "CA") else "places.parquet")); p = p[(p.country == CC[reg][0]) & (p.status.fillna("open") == "open")]
    hos = p[p.cat.isin(["hospital", "general_hospital", "specialty_hospital"]) & p.name.str.contains("hospital|infirmary|medical center", case=False, na=False) & (p.confidence >= .9)]
    sch = p[p.cat.isin(["elementary_school", "high_school", "middle_school"]) & (p.confidence >= .95)]
    stn = p[(p.cat == "train_station") & (p.confidence >= .9)]
    for c, t, n in ((3, hos, 1500), (4, sch, 1200), (5, stn, 1000)):
        t = t.assign(gx=(t.lon * 400).round(), gy=(t.lat * 600).round()).drop_duplicates(["gx", "gy"])        # one record per ~200 m site
        t = t.drop_duplicates("name").sample(min(n, len(t.drop_duplicates("name"))), random_state=2)
        for r in t.itertuples(): rows.append(dict(name=r.name, cls=c, sub=r.cat, lon=r.lon, lat=r.lat, basis="site", src="Overture places"))
    # airports, ports
    ap = pd.read_csv(A / "airports.csv"); ap = ap[(ap.iso_country == CC[reg][0]) & ap.type.isin(["large_airport", "medium_airport"]) & ap.iata_code.notna()]
    for r in ap.itertuples(): rows.append(dict(name=f"{r.name} ({r.iata_code})", cls=6, sub=r.type.replace("_", " "), lon=r.longitude_deg, lat=r.latitude_deg, basis="area", src="OurAirports"))
    for s_, rec in zip(*(lambda R: (R.shapes(), R.records()))(shapefile.Reader(str(A / "ne_10m_ports.shp")))):
        x, y = s_.points[0]; rows.append(dict(name=rec["name"], cls=7, sub="port", lon=x, lat=y, basis="area", src="Natural Earth"))
    # power plants
    g = pd.read_csv(A / "global_power_plant_database.csv", low_memory=False); g = g[(g.country == CC[reg][1]) & (g.capacity_mw >= 5)]
    for r in g.itertuples():
        rows.append(dict(name=r.name, cls=8, sub=r.primary_fuel, lon=r.longitude, lat=r.latitude, size=round(r.capacity_mw, 1), basis="capacity", src="WRI GPPD",
                         year=int(r.commissioning_year) if r.commissioning_year == r.commissioning_year else 0))
    R = pd.DataFrame(rows); R["i"] = locate(reg, R.lon, R.lat)
    R = R[(R.i >= 0)].reset_index(drop=True)              # drops offshore wind, the sea and neighbouring countries
    # site values from WSF 3D building volume: one ~90 m cell for schools and stations, 3x3 for hospitals;
    # airports: inside the airport's Overture outline (terminals, hangars, not runways); ports: 7x7 (~630 m) at the nearest quay
    for c, k in ((3, 1), (4, 0), (5, 0)):
        m = (R.cls == c).values
        if m.any(): R.loc[m, "volume"] = wsf_points("BuildingVolume", R.lon[m].values, R.lat[m].values, k); print(reg, CLASSES[c], int(m.sum()), "sites", flush=True)
    st = pd.read_parquet(A / (f"sites_{reg}.parquet" if reg in ("US", "CA") else "sites.parquet"))
    snap(R, 6, st[st["class"].isin(["airport", "international_airport", "regional_airport"]) & (st.m2 > 2e5)], 4000, outline=True)
    snap(R, 7, st[st["class"].isin(["quay", "pier"])], 3000, outline=False)
    R["value"] = [value(reg, r, cost, d) for r in R.itertuples()]
    R = R[R.value > 0].reset_index(drop=True)
    R.to_parquet(A / f"register_{reg}.parquet"); print(reg, len(R), "assets", R.groupby("cls").value.agg(["count", "sum"]).round(0).to_dict("index"), flush=True)

def snap(R, c, poly, km, outline):
    """Move each asset of class c to the nearest polygon centroid within km metres; value from WSF volume inside the outline, or a 7x7 block."""
    import shapely, rasterio.features as rf
    m = np.where(R.cls.values == c)[0]; P = poly.reset_index(drop=True); out = []
    with rasterio.open(WSF.format("BuildingVolume")) as s:
        for j in m:
            x, y = R.lon[j], R.lat[j]; dk = np.hypot((P.lon - x) * 111e3 * math.cos(math.radians(y)), (P.lat - y) * 111e3); q = int(dk.argmin()) if len(P) else -1
            g = shapely.from_wkb(bytes(P.wkb[q])) if q >= 0 and dk[q] < km else None
            if g is not None and outline:
                w = rasterio.windows.from_bounds(*g.bounds, s.transform).round_offsets().round_lengths(); w = rasterio.windows.Window(w.col_off, w.row_off, max(1, w.width) + 1, max(1, w.height) + 1)
                a = s.read(1, window=w, boundless=True, fill_value=0).astype(float); inside = ~rf.geometry_mask([g], a.shape, s.window_transform(w))
                v = a[(a > 0) & inside].sum(); R.loc[j, ["lon", "lat"]] = [g.centroid.x, g.centroid.y]; R.loc[j, "site_km2"] = g.area * 111 ** 2 * math.cos(math.radians(y))
            else:
                if g is not None: R.loc[j, ["lon", "lat"]] = [g.centroid.x, g.centroid.y]
                v = wsf_points("BuildingVolume", [R.lon[j]], [R.lat[j]], 3)[0]
            R.loc[j, "volume"] = v; out.append(g is not None)
    print(CLASSES[c], len(m), "sites,", sum(out), "matched to an Overture outline" if outline else "snapped to a quay", flush=True)

def cost_table(reg, d):
    if reg in ("US", "CA"): return {reg: d["cost"]}       # $ per m2 of floor: the National Structure Inventory (build_us.py), NRCan's exposure model (build_ca.py)
    if reg == "UK":
        import uk_real as U
        G = U.gem()["United_Kingdom"].set_index(["NAME_1", "OCCUPANCY"]); per = lambda n, o: G.loc[(n, o), "BLDG_REPL_COST_USD"] / G.loc[(n, o), "TOTAL_AREA_SQM"] * .727 * 1.2
        return {n: [per(n, o) for o in ("RES", "COM", "IND")] for n in ("England", "Wales", "Scotland", "Northern Ireland")}       # GBP per m2 of floor
    import unicodedata, uk_real as U
    plain = lambda s: unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    G = U.gem()["India"]; G["st"] = G.NAME_1.map(plain); G = G.set_index(["st", "OCCUPANCY"])
    return {st: [float(G.loc[(st, o), "TOTAL_REPL_COST_USD"] / G.loc[(st, o), "TOTAL_AREA_SQM"]) * 73.9 * 1.2 for o in ("RES", "COM", "IND")] for st in G.index.get_level_values(0).unique()}
SA = {"Andaman and Nicobar Island": "Andaman and Nicobar Islands", "Dadara and Nagar Havelli": "Dadra and Nagar Haveli and Daman and Diu", "Daman and Diu": "Dadra and Nagar Haveli and Daman and Diu"}
def value(reg, r, cost, d):
    """GBP million (UK), US$ million (US) or rupees crore (India)."""
    c = cost[reg] if reg in ("US", "CA") else cost[d["nation"][r.i]] if reg == "UK" else cost[SA.get(d["state"][r.i], d["state"][r.i])]
    unit = 1e7 if reg == "IN" else 1e6
    if r.basis == "footprint": return r.size * r.floors * c[[0, 1, 2, 1, 1, 1, 1, 2, 2, 0 if r.sub == "untagged" else 1][r.cls]] / unit
    if r.basis == "capacity": return r.size * 1000 * CAPEX[reg].get(r.sub, 1500) * FX[reg]
    return (r.volume / 3.2) * c[2 if r.cls == 7 else 1] / unit if r.volume == r.volume else 0     # floor area ~ volume / 3.2 m storey

# ---------- stage 2: hazard ----------
RPS = aqueduct.RPS
FOREIGN = {"UK": r"india|delhi|mumbai|secunderabad|hyderabad|bangalore|bengaluru|chennai|kolkata|karachi|lahore|dhaka|lagos|nigeria|ghana|kenya|paris|dublin|cork",
           "IN": r"london|nhs|pakistan|karachi|lahore|dhaka|bangladesh|nepal|kathmandu|sri lanka|colombo",
           "US": r"india|delhi|mumbai|london|nhs|karachi|lagos|manila|mexico city|toronto|ontario",
           "CA": r"india|delhi|mumbai|london|nhs|karachi|lagos|manila|mexico city|new york|california|texas|florida"}
BAND_RP = {"High": 12, "Medium": 55, "Low": 316, "Very low": 3000}       # geometric middle of each Environment Agency band, years
DEPTHS = [.01, .2, .3, .6, .9, 1.2]
def ea_curve(bands):
    """Depth (m) at each of RPS from the EA's chance of exceeding each depth. bands: band name or None per depth threshold."""
    rp = np.array([BAND_RP.get(b, np.inf) if b else np.inf for b in bands]); rp = np.maximum.accumulate(rp)   # deeper water is never more frequent
    if not np.isfinite(rp[0]): return [0] * len(RPS)
    out = []
    for T in RPS:
        if T < rp[0]: out.append(0); continue
        k = int(np.searchsorted(rp, T, side="right")) - 1
        if k < len(DEPTHS) - 1 and np.isfinite(rp[k + 1]): dd = DEPTHS[k] + (DEPTHS[k + 1] - DEPTHS[k]) * math.log(T / rp[k]) / math.log(rp[k + 1] / rp[k])
        elif k < len(DEPTHS) - 1: dd = DEPTHS[k] + (DEPTHS[k + 1] - DEPTHS[k]) * min(1, math.log(T / rp[k]) / math.log(10))   # next depth rarer than 1 in 10,000
        else: dd = min(3, DEPTHS[-1] + .35 * math.log2(T / rp[k]))
        out.append(round(dd, 2))
    return out

def hazard(reg):
    R = pd.read_parquet(A / f"register_{reg}.parquet"); d, _, _ = districts(reg)
    riv, coa = aqueduct.sample(reg, R.lon.values, R.lat.values)
    if reg == "US": fz = fema_curves(R, riv, coa, d)
    ea = {}
    if reg == "UK" and (A / "ea_UK.jsonl").exists():
        for l in open(A / "ea_UK.jsonl"): q = json.loads(l); ea[q["k"]] = q
    out, n_ea, n_in = [], 0, 0
    # Overture places sometimes carry a far-away place's name at a local point, and two names can share one site: drop both.
    bad = R.name.str.contains(FOREIGN[reg], case=False, na=False) & R.cls.between(3, 5)
    dup = R.cls.between(3, 5) & R.volume.notna() & R.duplicated(["cls", "volume"])
    print(reg, "dropped", int(bad.sum()), "mislocated and", int((dup & ~bad).sum()), "duplicate sites", flush=True)
    for k, r in enumerate(R.itertuples()):
        if bad[k] or dup[k]: continue
        cm = lambda a: [int(round(x * 100)) for x in a] if max(a) > 0 else None
        rec = [r.name[:80], int(r.cls), r.sub, round(r.lon, 5), round(r.lat, 5), int(r.i), round(float(r.value), 4 if reg == "UK" else 3), (r.size if r.basis in ("footprint", "capacity") else 0) or 0, int(getattr(r, "floors", 0) or 0) if r.basis == "footprint" else 0]
        q = ea.get(k)
        if reg == "US":
            rec += fz[k]
        elif q and d["nation"][r.i] == "England":
            # Water passing 1.2 m more often than 1 in 30 a year means the point fell in the modelled channel or flow path
            # (a quay edge, a road), not on the asset: use Aqueduct for that map instead (ea = 2), or drop surface water.
            rs_in, sw_in = (q[s] and q[s][-1] == "High" for s in ("rs", "sw")); n_ea += 1; n_in += bool(rs_in or sw_in)
            sw = None if sw_in else cm(ea_curve(q["sw"]))
            rec += [2, cm(riv[k]), cm(coa[k]), sw] if rs_in else [1, cm(ea_curve(q["rs"])), None, sw]      # EA rivers and sea come as one map
        else:
            rec += [0, cm(riv[k]), cm(coa[k]), None]
        out.append(rec)
    src = ["WRI Aqueduct Floods, ~1 km", "FEMA flood zone and base flood elevation at the point", "", "FEMA minimal risk; Aqueduct beyond 1 in 500"] if reg == "US" else \
          ["WRI Aqueduct Floods, ~1 km", "Environment Agency flood risk maps at the point", "Aqueduct for river and coast (EA point in the channel), EA for surface water"]
    meta = dict(classes=CLASSES, kind=KIND, rps=RPS, cols=["name", "cls", "sub", "lon", "lat", "district", "value", "size", "floors", "ea", "river_cm", "coast_cm", "surface_cm"], src=src, a=out)
    p = PUB / {"UK": "uk/assets.json", "US": "us/assets.json", "CA": "ca/assets.json", "IN": "assets.json"}[reg]; s = json.dumps(meta, separators=(",", ":")); p.write_text(s)
    print(reg, len(out), "assets;", n_ea, "with EA hazard,", n_in, "of them in a channel;", f"{len(s) / 1e6:.1f} MB", flush=True)

def revalue(reg):
    """Re-price power plants (capacity basis) in the register and the published file after a CAPEX change, without re-reading hazards."""
    rp = A / f"register_{reg}.parquet"
    if rp.exists():
        R = pd.read_parquet(rp); m = R.basis == "capacity"
        R.loc[m, "value"] = [r.size * 1000 * CAPEX[reg].get(r.sub, 1500) * FX[reg] for r in R[m].itertuples()]; R.to_parquet(rp)
    p = PUB / {"UK": "uk/assets.json", "US": "us/assets.json", "CA": "ca/assets.json", "IN": "assets.json"}[reg]; meta = json.loads(p.read_text()); tot = [0, 0]
    for a in meta["a"]:
        if a[1] == 8 and a[7]: tot[0] += a[6]; a[6] = round(a[7] * 1000 * CAPEX[reg].get(a[2], 1500) * FX[reg], 4 if reg == "UK" else 3); tot[1] += a[6]
    p.write_text(json.dumps(meta, separators=(",", ":"))); print(reg, "power plants re-priced:", round(tot[0]), "->", round(tot[1]))

def ground(points):
    """Ground height, m (NAVD88), from USGS 3DEP through the Elevation Point Query Service; cached in data/raw/us/epqs.jsonl."""
    import concurrent.futures as cf, threading, time
    from fetch import S
    p = RAW / "us/epqs.jsonl"; memo = {}; lock = threading.Lock()
    if p.exists():
        for l in open(p): q = json.loads(l); memo[(q["lon"], q["lat"])] = q["z"]
    def one(xy):
        k = (round(float(xy[0]), 5), round(float(xy[1]), 5))
        if k in memo: return memo[k]
        for t in range(5):
            try:
                v = S.get("https://epqs.nationalmap.gov/v1/json", params=dict(x=k[0], y=k[1], wkid=4326, units="Meters", includeDate="false"), timeout=60).json()["value"]
                z = float(v) if v not in (None, "", "-1000000") and float(v) > -1000 else None; break
            except Exception: time.sleep(3 * (t + 1))
        else: return None
        with lock:
            memo[k] = z
            with open(p, "a") as f: f.write(json.dumps(dict(lon=k[0], lat=k[1], z=z)) + "\n")
        return z
    with cf.ThreadPoolExecutor(8) as ex: return list(ex.map(one, points))

def fema_curves(R, riv, coa, d):
    """Depth curves (cm at RPS) from FEMA's zone at each asset: [flag, river_cm, coast_cm, surface_cm].
    1% zone: depth at 1 in 100 = base flood elevation less the ground (USGS 3DEP), else the AO depth, else Aqueduct's, else the national median;
      water first reaches it at about 1 in 32 years (the middle of 10 to 100 in log terms) and rises as in the county model.
    0.2% zone or behind a levee: first water at about 1 in 224 years, through Aqueduct's 1-in-500 depth or the county model's.
    Minimal risk or no digital map: Aqueduct's depths, but only for floods rarer than 1 in 500 (flag 3)."""
    import fema
    zs = fema.zones(list(zip(R.lon, R.lat))); cal = d["cal"]
    need = [k for k, z in enumerate(zs) if z and z["z"] in ("A", "V") and z["bfe"] is not None]
    gz = dict(zip(need, ground([(R.lon[k], R.lat[k]) for k in need])))
    def curve(T0, dat, Tat, sh):
        c = dat / math.log(Tat / T0) ** sh; return [min(6, c * math.log(T / T0) ** sh) if T > T0 else 0 for T in RPS]
    cm = lambda a: [int(round(x * 100)) for x in a] if a is not None and max(a) > 0 else None
    out, n = [], {"A": 0, "V": 0, "X2": 0, "XL": 0, "bfe": 0, "min": 0}
    for k, z in enumerate(zs):
        zz = (z or {}).get("z", ""); sea = zz == "V" or coa[k][5] > riv[k][5]
        if zz in ("A", "V"):
            n[zz] += 1; d100 = None
            if k in gz and gz[k] is not None: d100 = z["bfe"] * .3048 - gz[k]; d100 = d100 if d100 > .05 else None; n["bfe"] += d100 is not None
            if d100 is None and z.get("depth"): d100 = z["depth"] * .3048
            if d100 is None: d100 = (coa if sea else riv)[k][5] or d["dep100"][zz]
            cv = curve(10 ** 1.5, d100, 100, 1 if sea else .5)
        elif zz in ("X2", "XL"):
            n[zz] += 1; d500 = (coa if sea else riv)[k][7] or cal["coast" if sea else "river"] * math.log(500 / 224) ** (1 if sea else .5)
            cv = curve(224, d500, 500, 1 if sea else .5)
        else:
            n["min"] += 1; r_, c_ = [list(np.where(np.array(RPS) < 500, 0, a)) for a in (riv[k], coa[k])]
            out.append([3, cm(r_), cm(c_), None]); continue
        out.append([1, None, cm(cv), None] if sea else [1, cm(cv), None, None])
    print("FEMA zones at assets:", n, flush=True); return out

if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"; regs = sys.argv[2:] or ["UK", "IN"]
    for reg in regs:
        if step in ("register", "all"): register(reg)
        if step in ("hazard", "all"): hazard(reg)
        if step == "revalue": revalue(reg)
