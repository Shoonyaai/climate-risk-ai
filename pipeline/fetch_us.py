"""Download the open datasets the US flood model uses into data/raw/us (cached, resumable). Contiguous US only.

No API keys. Run: .venv/bin/python pipeline/fetch_us.py [base|nsi|rain|all]
  base  boundaries, population, sea level, CMIP6, river flow, terrain, imagery, city tiles
  nsi   USACE National Structure Inventory 2022, one state at a time: county totals by use and FEMA flood zone, plus a
        random sample of structures. Each state's file (up to 1 GB) is deleted once it has been read.
  rain  NASA POWER daily rain 1981-2024 on its 0.5 x 0.625 degree grid, in 10-degree boxes a year at a time
"""
import concurrent.futures as cf, io, json, sys, time, zipfile
import numpy as np, xarray as xr
from fetch import RAW, S, get, pool, tile

U = "us/"
BOX = (-125.2, 24.2, -66.6, 49.6)                      # lon0, lat0, lon1, lat1: the contiguous US
CITIES = {  # name: lon, lat, kind, tide gauge used for sea level
    "New York": (-74.00, 40.71, "coast", "The Battery"), "Miami": (-80.19, 25.78, "coast", "Miami Beach"),
    "New Orleans": (-90.07, 29.95, "coast", "Grand Isle"), "Houston": (-95.37, 29.76, "river", None),
    "Sacramento": (-121.49, 38.58, "river", None)}
GAUGES = {"Mississippi at Vicksburg": (32.315, -90.906), "Mississippi at St. Louis": (38.629, -90.180), "Missouri at Hermann": (38.710, -91.439),
          "Ohio at Metropolis": (37.148, -88.741), "Columbia at The Dalles": (45.608, -121.172), "Sacramento at Verona": (38.774, -121.598),
          "Red River at Fargo": (46.861, -96.784), "Susquehanna at Harrisburg": (40.255, -76.886), "Brazos at Richmond": (29.582, -95.757),
          "Delaware at Trenton": (40.222, -74.778)}
TIDE = {"Eastport": 332, "Portland, Maine": 183, "Boston": 235, "Newport": 351, "Montauk": 519, "The Battery": 12, "Sandy Hook": 366,
        "Atlantic City": 180, "Lewes": 224, "Baltimore": 148, "Washington DC": 360, "Sewells Point": 299, "Wilmington": 396, "Springmaid Pier": 1444,
        "Charleston": 234, "Fort Pulaski": 395, "Fernandina Beach": 112, "Mayport": 316, "Miami Beach": 363, "Key West": 188, "Naples": 1107,
        "St. Petersburg": 520, "Cedar Key": 199, "Apalachicola": 1193, "Pensacola": 246, "Dauphin Island": 1156, "Grand Isle": 526,
        "Sabine Pass": 1835, "Galveston": 161, "Rockport": 538, "Port Isabel": 497, "San Diego": 158, "Los Angeles": 245, "Santa Monica": 377,
        "San Francisco": 10, "Alameda": 437, "Crescent City": 378, "South Beach": 1196, "Astoria": 265, "Neah Bay": 385, "Seattle": 127}
# 2020 boundaries: the structure inventory uses 2020 census blocks, and Connecticut replaced its counties with planning regions in 2022.
COUNTIES = "https://www2.census.gov/geo/tiger/GENZ2020/shp/cb_2020_us_county_5m.zip"
NRI = "https://services.arcgis.com/XG15cJAlne2vxtgt/arcgis/rest/services/National_Risk_Index_Counties/FeatureServer/0/query"
POP = "https://www2.census.gov/programs-surveys/popest/datasets/2020-2023/counties/totals/co-est2023-alldata.csv"
# Contiguous states and DC, by FIPS code (no Alaska 02, Hawaii 15 or territories)
STATES = ["01", "04", "05", "06", "08", "09", "10", "11", "12", "13", "16", "17", "18", "19", "20", "21", "22", "23", "24", "25", "26", "27", "28",
          "29", "30", "31", "32", "33", "34", "35", "36", "37", "38", "39", "40", "41", "42", "44", "45", "46", "47", "48", "49", "50", "51", "53", "54", "55", "56"]

def base():
    print("boundaries, population")
    get(COUNTIES, U + "counties2020.zip"); get(POP, U + "pop.csv"); nri()
    common(U, BOX, CITIES, GAUGES, TIDE, (24, 50, -125.5, -66.25))

def common(U, BOX, CITIES, GAUGES, TIDE, cbox, ppd=50):
    """Shared by the US and Canada: rivers, sea level, terrain, imagery, city tiles, river flow and CMIP6 for one box."""
    get("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_rivers_north_america.geojson", U + "rivers_na.geojson")
    print("sea level: PSMSL gauges, IPCC AR6 projections")
    pool([(f"https://psmsl.org/data/obtaining/rlr.annual.data/{i}.rlrdata", f"{U}psmsl/{i}.txt") for i in TIDE.values()], 3)
    pool([(f"https://d3qt3aobtsas2h.cloudfront.net/edge/ws/search/projection?psmsl_id={i}&data_layer=scenario", f"{U}ar6/{i}.json") for i in TIDE.values()], 3)
    print("elevation and imagery")
    x0, y1 = tile(BOX[0], BOX[1], 7); x1, y0 = tile(BOX[2], BOX[3], 7)
    pool([(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/7/{x}/{y}.png", f"{U}dem7/{x}_{y}.png")
          for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)])
    get("https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&STYLES=&CRS=EPSG:4326"
        f"&BBOX={BOX[1]},{BOX[0]},{BOX[3]},{BOX[2]}&WIDTH={round((BOX[2] - BOX[0]) * ppd)}&HEIGHT={round((BOX[3] - BOX[1]) * ppd)}&FORMAT=image/jpeg&LAYERS=BlueMarble_NextGeneration", U + "bluemarble.jpg")
    jobs = []
    for c, (lon, lat, *_) in CITIES.items():
        cx, cy = tile(lon, lat, 11)
        for x in range(int(cx - 1), int(cx + 1) + 1):
            for y in range(int(cy - 1), int(cy + 1) + 1):
                jobs.append((f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/11/{x}/{y}.png", f"{U}city/{c}/dem_{x}_{y}.png"))
                jobs.append((f"https://storage.googleapis.com/global-surface-water/tiles2021/occurrence/11/{x}/{y}.png", f"{U}city/{c}/gsw_{x}_{y}.png"))
        cx, cy = tile(lon, lat, 13)
        for x in range(int(cx - 4), int(cx + 4) + 1):
            for y in range(int(cy - 4), int(cy + 4) + 1):
                jobs.append((f"https://storage.googleapis.com/global-surface-water/tiles2021/occurrence/13/{x}/{y}.png", f"{U}city/{c}/gsf_{x}_{y}.png"))
    pool(jobs)
    print("river discharge (GloFAS)")
    for k, (la, lo) in GAUGES.items():
        get(f"https://flood-api.open-meteo.com/v1/flood?latitude={la}&longitude={lo}&daily=river_discharge&start_date=1990-01-01&end_date=2024-12-31",
            f"{U}glofas/{k}.json", tries=1)
    cmip(cbox, U); print("base done")

def nri():
    """FEMA National Risk Index, county table: expected yearly loss to buildings from inland and coastal flooding, and building value."""
    p = RAW / U / "nri.json"
    if p.exists(): return
    rows, off = [], 0
    while True:
        j = S.get(NRI, params=dict(where="1=1", outFields="STCOFIPS,STATEABBRV,COUNTY,BUILDVALUE,IFLD_EALB,CFLD_EALB,IFLD_EXPB,CFLD_EXPB,NRI_VER",
                                   returnGeometry="false", resultOffset=off, resultRecordCount=2000, f="json"), timeout=120).json()
        rows += [f["attributes"] for f in j["features"]]; off += len(j["features"])
        if not j.get("exceededTransferLimit") or not j["features"]: break
    p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(rows)); print("NRI", len(rows), "counties")

def cmip(box=(24, 50, -125.5, -66.25), U=U):
    """CMIP6 ensemble changes, World Bank CCKP 0.25 degree, cut to a box: lat0, lat1, lon0, lon1."""
    base_ = "https://wbg-cckp.s3.amazonaws.com/data/cmip6-x0.25"; want = []
    for v in ("rx5day", "rx1day", "tas"):
        for ssp in (126, 245, 370, 585):
            for per in ("2020-2039", "2040-2059", "2060-2079", "2080-2099"):
                for q in (("median", "p10", "p90") if v != "tas" else ("median",)):
                    want.append((f"{base_}/{v}/ensemble-all-ssp{ssp}/anomaly-{v}-annual-mean_cmip6-x0.25_ensemble-all-ssp{ssp}_climatology_{q}_{per}.nc", f"{v}_{ssp}_{per[:4]}_{q}"))
        want.append((f"{base_}/{v}/ensemble-all-historical/climatology-{v}-annual-mean_cmip6-x0.25_ensemble-all-historical_climatology_median_1995-2014.nc", f"{v}_hist"))
    (RAW / U / "cmip").mkdir(parents=True, exist_ok=True)
    def one(j):
        out = RAW / U / f"cmip/{j[1]}.npy"
        if out.exists(): return
        err = None
        for i in range(3):
            try:
                r = S.get(j[0], timeout=300)
                if r.status_code != 200: print("  !!", r.status_code, j[1], flush=True); return
                ds = xr.open_dataset(io.BytesIO(r.content), engine="h5netcdf" if r.content[:4] == b"\x89HDF" else "scipy", decode_times=False)
                v = next(k for k in ds if not k.startswith("anomalysig") and "bnds" not in k); a = ds[v].squeeze()
                if float(a.lon.max()) > 180: a = a.assign_coords(lon=((a.lon + 180) % 360) - 180).sortby("lon")
                a = a.sortby("lat"); np.save(out, a.sel(lat=slice(box[0], box[1]), lon=slice(box[2], box[3])).values.astype("f4")); return
            except Exception as e: err = e; time.sleep(3)
        print("  !!", j[1], err, flush=True)
    with cf.ThreadPoolExecutor(6) as ex: list(ex.map(one, want))
    a = np.load(RAW / U / "cmip/rx5day_hist.npy"); print("CMIP6 grid", a.shape)

def nsi():
    """County totals from the National Structure Inventory 2022 (USACE, public domain), state by state."""
    import duckdb
    out = RAW / U / "nsi"; out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(); con.sql("INSTALL spatial; LOAD spatial")
    for st in STATES:
        agg, smp = out / f"agg_{st}.parquet", out / f"sample_{st}.parquet"
        if agg.exists() and smp.exists(): continue
        z = out / f"{st}.zip"; t0 = time.time()
        for i in range(3):
            r = S.get(f"https://nsi.sec.usace.army.mil/downloads/nsi_2022/nsi_2022_{st}.gpkg.zip", timeout=900, stream=True)
            if r.status_code == 200:
                with open(z, "wb") as f:
                    for b in r.iter_content(1 << 22): f.write(b)
                break
            time.sleep(10)
        with zipfile.ZipFile(z) as zf: name = next(n for n in zf.namelist() if n.endswith(".gpkg")); zf.extract(name, out)
        z.unlink(); g = out / name
        # Zone group: A (river or coast, 1% a year: A, AE, AH, AO, A99, AR), V (coastal high hazard: V, VE), D (undetermined), X or not mapped.
        con.sql(f"""CREATE OR REPLACE TABLE t AS SELECT substr(cbfips, 1, 5) AS cty, st_damcat AS cat, occtype, firmzone,
            CASE WHEN firmzone LIKE 'V%' THEN 'V' WHEN firmzone LIKE 'A%' THEN 'A' WHEN firmzone = 'D' THEN 'D' ELSE 'X' END AS zg,
            val_struct, sqft, num_story, found_ht, med_yr_blt, x, y, grnd_elv_m FROM st_read('{g}')""")
        con.sql(f"""COPY (SELECT cty, cat, zg, count(*) AS n, sum(val_struct) AS val, sum(sqft) AS sqft FROM t GROUP BY ALL) TO '{agg}' (FORMAT parquet)""")
        con.sql(f"""COPY (SELECT * FROM t USING SAMPLE 0.06 PERCENT (bernoulli, 7)) TO '{smp}' (FORMAT parquet)""")
        n, nz = con.sql("SELECT count(*), count(firmzone) FROM t").fetchall()[0]
        g.unlink(); print(f"{st}: {n:,} structures, {nz:,} in a mapped FEMA zone, {time.time() - t0:.0f}s", flush=True)

def rain(threads=4, U=U, BOX=BOX):
    """NASA POWER daily rain (PRECTOTCORR), 1981-2024, in 9.5-degree boxes, one year a request. Saved as int16 tenths of a mm."""
    out = RAW / U / "power"; out.mkdir(parents=True, exist_ok=True)
    lons = np.arange(BOX[0], BOX[2], 9.5); lats = np.arange(BOX[1], BOX[3], 9.5); jobs = []      # the API takes at most 10 degrees a side
    for lo in lons:
        for la in lats:
            lo_ = min(lo, BOX[2] - 3); la_ = min(la, BOX[3] - 3)       # the last column or row is narrow, and the API refuses boxes under about 2 degrees
            for y in range(1981, 2025): jobs.append((round(float(la_), 1), round(float(lo_), 1), y))
    def one(j):
        la, lo, y = j; p = out / f"{la}_{lo}_{y}.npz"
        if p.exists(): return
        u = (f"https://power.larc.nasa.gov/api/temporal/daily/regional?parameters=PRECTOTCORR&community=AG&latitude-min={la}&latitude-max={min(round(la + 9.5, 1), BOX[3])}"
             f"&longitude-min={lo}&longitude-max={min(round(lo + 9.5, 1), BOX[2])}&start={y}0101&end={y}1231&format=JSON")
        for i in range(4):
            try:
                r = S.get(u, timeout=600)
                if r.status_code == 200:
                    f = r.json()["features"]; xy = np.array([q["geometry"]["coordinates"][:2] for q in f], "f4")
                    v = np.array([list(q["properties"]["parameter"]["PRECTOTCORR"].values()) for q in f], "f4")
                    np.savez_compressed(p, xy=xy, v=np.clip(np.round(np.where(v < -90, -1, v) * 10), -10, 32000).astype("i2")); return
                err = r.status_code
                if r.status_code == 422: break
            except Exception as e: err = type(e).__name__
            time.sleep(20 * (i + 1))
        print("  !! rain", j, err, flush=True)
    print(len(jobs), "rain requests", flush=True)
    with cf.ThreadPoolExecutor(threads) as ex:
        for k, _ in enumerate(ex.map(one, jobs)):
            if k % 50 == 0: print("rain", k, "of", len(jobs), flush=True)
    print("rain done", flush=True)

if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("base", "all"): base()
    if step in ("nsi", "all"): nsi()
    if step in ("rain", "all"): rain()
