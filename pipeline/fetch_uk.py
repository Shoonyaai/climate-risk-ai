"""Download the open datasets the UK flood model uses into data/raw/uk (cached, resumable).

No API keys. Run: .venv/bin/python pipeline/fetch_uk.py
"""
import concurrent.futures as cf, io, json, time
import numpy as np, xarray as xr
from shapely.geometry import shape
from fetch import RAW, S, get, pool, tile

U = "uk/"
BOX = (-8.8, 49.8, 2.0, 61.0)                        # lon0, lat0, lon1, lat1
CITIES = {  # name: lon, lat, kind, tide gauge used for sea level
    "London": (-0.03, 51.50, "coast", "Sheerness"), "Hull": (-0.34, 53.74, "coast", "Immingham"),
    "York": (-1.08, 53.96, "river", None), "Carlisle": (-2.93, 54.895, "river", None),
    "Cardiff": (-3.17, 51.47, "coast", "Hinkley Point")}
GAUGES = {"Thames at Kingston": (51.415, -0.308), "Severn at Bewdley": (52.376, -2.318), "Trent at Colwick": (52.948, -1.083),
          "Ouse at York": (53.958, -1.087), "Eden at Carlisle": (54.903, -2.931), "Tay at Perth": (56.397, -3.425),
          "Wye at Hereford": (52.050, -2.716), "Tyne at Bywell": (54.949, -1.944), "Clyde at Daldowie": (55.833, -4.117),
          "Bann at Coleraine": (55.128, -6.66)}
TIDE = {"Newlyn": 202, "Portsmouth": 350, "Dover": 255, "Sheerness": 3, "Lowestoft": 754, "Immingham": 286, "North Shields": 95,
        "Aberdeen": 361, "Wick": 1109, "Lerwick": 830, "Millport": 755, "Belfast": 219, "Heysham": 936, "Liverpool": 15,
        "Holyhead": 5, "Milford Haven": 1700, "Hinkley Point": 1758}
LAD = ("https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/Local_Authority_Districts_December_2023_Boundaries_UK_BUC"
       "/FeatureServer/0/query?where=1%3D1&outFields=LAD23CD,LAD23NM&outSR=4326&f=geojson")

def points():                                        # one rainfall series per 0.5 degree cell that holds a district
    out = {}
    for f in json.load(open(RAW / U / "lad.geojson"))["features"]:
        p = shape(f["geometry"]).buffer(0).representative_point()
        out[f["properties"]["LAD23CD"]] = (round(p.y * 2) / 2, round(p.x * 2) / 2)
    return out

def main():
    print("boundaries, population, rivers")
    get(LAD, U + "lad.geojson")
    get("https://www.nomisweb.co.uk/api/v01/dataset/NM_2002_1.data.csv?geography=TYPE424&date=latest&gender=0&c_age=200&measures=20100"
        "&select=geography_code,obs_value", U + "pop.csv")
    get("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_rivers_europe.geojson", U + "rivers_eu.geojson")

    print("sea level: PSMSL gauges, IPCC AR6 projections")
    pool([(f"https://psmsl.org/data/obtaining/rlr.annual.data/{i}.rlrdata", f"{U}psmsl/{i}.txt") for i in TIDE.values()], 3)
    pool([(f"https://d3qt3aobtsas2h.cloudfront.net/edge/ws/search/projection?psmsl_id={i}&data_layer=scenario", f"{U}ar6/{i}.json") for i in TIDE.values()], 3)

    print("elevation and imagery")
    x0, y1 = tile(BOX[0], BOX[1], 8); x1, y0 = tile(BOX[2], BOX[3], 8)
    pool([(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/8/{x}/{y}.png", f"{U}dem8/{x}_{y}.png")
          for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)])
    get("https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0&STYLES=&CRS=EPSG:4326"
        f"&BBOX={BOX[1]},{BOX[0]},{BOX[3]},{BOX[2]}&WIDTH=1382&HEIGHT=1434&FORMAT=image/jpeg&LAYERS=BlueMarble_NextGeneration", U + "bluemarble.jpg")
    jobs = []
    for c, (lon, lat, *_) in CITIES.items():
        for z, src in ((11, "dem"),):
            cx, cy = tile(lon, lat, z); half = 2 ** (z - 11)
            for x in range(int(cx - half), int(cx + half) + 1):
                for y in range(int(cy - half), int(cy + half) + 1):
                    u = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
                    jobs.append((u, f"{U}city/{c}/{src}_{x}_{y}.{'png' if src == 'dem' else 'jpg'}"))
        cx, cy = tile(lon, lat, 11)
        for x in range(int(cx - 1), int(cx + 1) + 1):
            for y in range(int(cy - 1), int(cy + 1) + 1):
                jobs.append((f"https://storage.googleapis.com/global-surface-water/tiles2021/occurrence/11/{x}/{y}.png", f"{U}city/{c}/gsw_{x}_{y}.png"))
        cx, cy = tile(lon, lat, 13)                       # finer water tiles, so narrow rivers survive
        for x in range(int(cx - 4), int(cx + 4) + 1):
            for y in range(int(cy - 4), int(cy + 4) + 1):
                jobs.append((f"https://storage.googleapis.com/global-surface-water/tiles2021/occurrence/13/{x}/{y}.png", f"{U}city/{c}/gsf_{x}_{y}.png"))
    pool(jobs)

    print("river discharge (GloFAS)")
    for k, (la, lo) in GAUGES.items():
        get(f"https://flood-api.open-meteo.com/v1/flood?latitude={la}&longitude={lo}&daily=river_discharge&start_date=1990-01-01&end_date=2024-12-31",
            f"{U}glofas/{k}.json", tries=1)

    print("daily rain, NASA POWER 1981-2024")
    cells = sorted(set(points().values())); print(len(cells), "cells")
    pool([(f"https://power.larc.nasa.gov/api/temporal/daily/point?parameters=PRECTOTCORR&community=AG&longitude={lo}&latitude={la}"
           f"&start=19810101&end=20241231&format=JSON", f"{U}power/{la}_{lo}.json") for la, lo in cells], 6)

    print("CMIP6 ensemble (World Bank CCKP, 0.25 degree)")
    base = "https://wbg-cckp.s3.amazonaws.com/data/cmip6-x0.25"; want = []
    for v in ("rx5day", "rx1day", "tas"):
        for ssp in (126, 245, 370, 585):
            for per in ("2020-2039", "2040-2059", "2060-2079", "2080-2099"):
                for q in (("median", "p10", "p90") if v != "tas" else ("median",)):
                    want.append((f"{base}/{v}/ensemble-all-ssp{ssp}/anomaly-{v}-annual-mean_cmip6-x0.25_ensemble-all-ssp{ssp}_climatology_{q}_{per}.nc", f"{v}_{ssp}_{per[:4]}_{q}"))
        want.append((f"{base}/{v}/ensemble-all-historical/climatology-{v}-annual-mean_cmip6-x0.25_ensemble-all-historical_climatology_median_1995-2014.nc", f"{v}_hist"))
    (RAW / U / "cmip").mkdir(parents=True, exist_ok=True)
    def cm(j):
        out = RAW / U / f"cmip/{j[1]}.npy"
        if out.exists(): return
        for i in range(3):
            try:
                r = S.get(j[0], timeout=180)
                if r.status_code != 200: print("  !!", r.status_code, j[1], flush=True); return
                ds = xr.open_dataset(io.BytesIO(r.content), engine="h5netcdf" if r.content[:4] == b"\x89HDF" else "scipy", decode_times=False)
                v = next(k for k in ds if not k.startswith("anomalysig") and "bnds" not in k); a = ds[v].squeeze()
                if float(a.lon.max()) > 180: a = a.assign_coords(lon=((a.lon + 180) % 360) - 180).sortby("lon")
                np.save(out, a.sel(lat=slice(49.5, 61.25), lon=slice(-9, 2.25)).values.astype("f4")); return
            except Exception as e: err = e; time.sleep(3)
        print("  !!", j[1], err, flush=True)
    with cf.ThreadPoolExecutor(8) as ex: list(ex.map(cm, want))
    print("done")

if __name__ == "__main__": main()
