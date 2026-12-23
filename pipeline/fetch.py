"""Download every open dataset the model uses into data/raw (cached, resumable).

Nothing here needs an API key. Run: .venv/bin/python pipeline/fetch.py
"""
import concurrent.futures as cf, io, json, math, pathlib, time
import numpy as np, requests, shapefile, xarray as xr
from shapely.geometry import shape

RAW = pathlib.Path(__file__).resolve().parents[1] / "data/raw"
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (research data pipeline)"
S.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=32, max_retries=3))

def get(url, path, timeout=120, tries=3):
    p = RAW / path
    if p.exists() and p.stat().st_size: return p
    p.parent.mkdir(parents=True, exist_ok=True)
    for i in range(tries):
        try:
            r = S.get(url, timeout=timeout)
            if r.status_code == 200:
                p.write_bytes(r.content); return p
            err = f"HTTP {r.status_code}"
            if r.status_code in (404, 400): break
        except requests.RequestException as e: err = type(e).__name__
        time.sleep(3 * (i + 1))
    print("  !! failed", err, path, flush=True)

def pool(jobs, n=10):
    with cf.ThreadPoolExecutor(n) as ex: return list(ex.map(lambda j: get(*j), jobs))

def tile(lon, lat, z):
    n = 2 ** z; r = math.radians(lat)
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(r)) / math.pi) / 2 * n

CITIES = {  # name: lon, lat, kind
    "Mumbai": (72.92, 19.06, "coast"), "Chennai": (80.22, 13.05, "coast"), "Kolkata": (88.36, 22.56, "coast"),
    "Kochi": (76.30, 9.98, "coast"), "Surat": (72.82, 21.18, "coast"), "Visakhapatnam": (83.28, 17.72, "coast"),
    "Patna": (85.13, 25.61, "river"), "Guwahati": (91.74, 26.16, "river")}
GAUGES = {  # river gauge sites used for GloFAS discharge
    "Ganga at Patna": (25.63, 85.15), "Brahmaputra at Guwahati": (26.19, 91.73), "Godavari at Rajahmundry": (17.0, 81.76),
    "Krishna at Vijayawada": (16.5, 80.6), "Mahanadi at Cuttack": (20.48, 85.85), "Narmada at Bharuch": (21.7, 73.0),
    "Tapi at Surat": (21.22, 72.83), "Yamuna at Delhi": (28.67, 77.25), "Periyar at Aluva": (10.12, 76.35),
    "Kosi at Birpur": (26.52, 86.92), "Cauvery at Tiruchirappalli": (10.85, 78.7), "Sutlej at Ludhiana": (31.0, 75.85)}
TIDE = {"Kandla": 596, "Mumbai": 43, "Kochi": 438, "Chennai": 205, "Visakhapatnam": 414, "Paradip": 1161, "Diamond Harbour": 543}

def main():
    print("boundaries, census, rivers, cyclones")
    dm = "https://raw.githubusercontent.com/datameet/maps/master/Districts/Census_2011/2011_Dist."
    pool([(dm + e, f"dist/d.{e}") for e in ("shp", "shx", "dbf", "prj")])
    get("https://raw.githubusercontent.com/nishusharma1608/India-Census-2011-Analysis/master/india-districts-census-2011.csv", "census.csv")
    get("https://en.wikipedia.org/wiki/List_of_Indian_states_and_union_territories_by_GDP_per_capita", "gsdp.html")
    get("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_rivers_lake_centerlines.geojson", "rivers.geojson")
    get("https://www.ncei.noaa.gov/data/international-best-track-archive-for-climate-stewardship-ibtracs/v04r01/access/csv/ibtracs.NI.list.v04r01.csv", "ibtracs.csv")

    print("sea level: PSMSL gauges, IPCC AR6 projections")
    pool([(f"https://psmsl.org/data/obtaining/rlr.annual.data/{i}.rlrdata", f"psmsl/{i}.txt") for i in TIDE.values()], 3)
    pool([(f"https://d3qt3aobtsas2h.cloudfront.net/edge/ws/search/projection?psmsl_id={i}&data_layer=scenario", f"ar6/{i}.json") for i in TIDE.values()], 3)

    print("elevation and imagery")
    x0, y1 = tile(67, 5, 6); x1, y0 = tile(99, 38.5, 6)
    pool([(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/6/{x}/{y}.png", f"dem6/{x}_{y}.png")
          for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)])
    wms = ("https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&STYLES="
           "&CRS=EPSG:4326&BBOX=6,67.5,37.6,98&WIDTH=1952&HEIGHT=2022&FORMAT=image/jpeg&LAYERS=")
    get(wms + "BlueMarble_NextGeneration", "gibs/bluemarble.jpg")
    get(wms + "MODIS_Terra_L3_NDVI_Monthly&TIME=2024-09-01", "gibs/ndvi.jpg")
    get(wms + "MODIS_Terra_L3_Land_Surface_Temp_Monthly_Day&TIME=2024-05-01", "gibs/lst.jpg")
    jobs = []
    for c, (lon, lat, _) in CITIES.items():
        for z, span, src in ((11, 3, "dem"),):
            cx, cy = tile(lon, lat, z); half = 2 ** (z - 11)
            for x in range(int(cx - half), int(cx + half) + 1):
                for y in range(int(cy - half), int(cy + half) + 1):
                    u = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
                    jobs.append((u, f"city/{c}/{src}_{x}_{y}.{'png' if src == 'dem' else 'jpg'}"))
        cx, cy = tile(lon, lat, 11)                  # JRC Global Surface Water: how often each pixel was water, 1984-2021
        for x in range(int(cx - 1), int(cx + 1) + 1):
            for y in range(int(cy - 1), int(cy + 1) + 1):
                jobs.append((f"https://storage.googleapis.com/global-surface-water/tiles2021/occurrence/11/{x}/{y}.png", f"city/{c}/gsw_{x}_{y}.png"))
    pool(jobs)

    print("river discharge (GloFAS)")
    for k, (la, lo) in GAUGES.items():
        get(f"https://flood-api.open-meteo.com/v1/flood?latitude={la}&longitude={lo}&daily=river_discharge&start_date=1990-01-01&end_date=2024-12-31",
            f"glofas/{k}.json", tries=1)

    print("daily climate, NASA POWER 1981-2024, one series per district")
    r = shapefile.Reader(str(RAW / "dist/d.shp"), encoding="latin1")
    jobs = []
    for sr in r.iterShapeRecords():
        if not sr.record["censuscode"]: continue
        p = shape(sr.shape.__geo_interface__).buffer(0).representative_point()
        jobs.append((f"https://power.larc.nasa.gov/api/temporal/daily/point?parameters=PRECTOTCORR,T2M_MAX,GWETROOT&community=AG"
                     f"&longitude={p.x:.3f}&latitude={p.y:.3f}&start=19810101&end=20241231&format=JSON", f"power/{sr.record['censuscode']}.json"))
    pool(jobs, 6)

    print("CMIP6 ensemble (World Bank CCKP, 0.25 degree)")
    base = "https://wbg-cckp.s3.amazonaws.com/data/cmip6-x0.25"
    want = []
    for v in ("rx5day", "hd40", "tasmax", "tas", "pr"):
        for ssp in (126, 245, 370, 585):
            for per in ("2020-2039", "2040-2059", "2060-2079", "2080-2099"):
                for q in (("median", "p10", "p90") if v in ("rx5day", "tasmax") else ("median",)):
                    want.append((f"{base}/{v}/ensemble-all-ssp{ssp}/anomaly-{v}-annual-mean_cmip6-x0.25_ensemble-all-ssp{ssp}_climatology_{q}_{per}.nc",
                                 f"{v}_{ssp}_{per[:4]}_{q}"))
        want.append((f"{base}/{v}/ensemble-all-historical/climatology-{v}-annual-mean_cmip6-x0.25_ensemble-all-historical_climatology_median_1995-2014.nc", f"{v}_hist"))
    (RAW / "cmip").mkdir(exist_ok=True)
    def cm(j):
        out = RAW / f"cmip/{j[1]}.npy"
        if out.exists(): return
        for i in range(3):
            try:
                r = S.get(j[0], timeout=180)
                if r.status_code != 200: print("  !!", r.status_code, j[1], flush=True); return
                eng = "h5netcdf" if r.content[:4] == b"\x89HDF" else "scipy"  # the bucket mixes NetCDF3 and NetCDF4
                ds = xr.open_dataset(io.BytesIO(r.content), engine=eng, decode_times=False)
                v = next(k for k in ds if not k.startswith("anomalysig") and "bnds" not in k)
                np.save(out, ds[v].squeeze().sel(lat=slice(5, 38.5), lon=slice(66, 100)).values.astype("f4")); return
            except Exception as e: err = e; time.sleep(3)
        print("  !!", j[1], err, flush=True)
    with cf.ThreadPoolExecutor(8) as ex: list(ex.map(cm, want))
    print("done")

if __name__ == "__main__": main()
