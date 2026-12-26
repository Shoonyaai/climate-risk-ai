"""Copernicus GLO-30 elevation on a city map's grid (India and Canada city flood maps).

GLO-30 (TanDEM-X 2011-2015, 30 m) finds where floods went better than the SRTM-based Terrain Tiles in India
(see pipeline/dem_compare.py). Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and
Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved. Read from the AWS
open-data bucket (copernicus-dem-30m); free worldwide, commercial use included.

city_dem(folder, lon, lat) gives the 512 x 512 grid the city maps use: zoom-11 web-mercator pixels, the two tiles
either side of the city's centre. Cached as glo30.npy in the city's raw folder.
"""
import math, pathlib
import numpy as np, requests, rasterio
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling

R = 6378137.0; ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="5")

def url(la, lo):
    n = f"Copernicus_DSM_COG_10_{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00_DEM"
    return f"https://copernicus-dem-30m.s3.amazonaws.com/{n}/{n}.tif"

def city_dem(folder, lon, lat, z=11, n=512):
    f = pathlib.Path(folder) / "glo30.npy"
    if f.exists(): return np.load(f)
    T = 2 * math.pi * R / 2 ** z; hx = (lon + 180) / 360 * 2 ** z; hy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2 ** z
    mx0, my0 = (hx - 1) * T - math.pi * R, math.pi * R - (hy - 1) * T; tr = from_origin(mx0, my0, T / 256, T / 256)
    lat_of = lambda my: math.degrees(math.atan(math.sinh(my / R)))
    lo0, lo1 = math.degrees(mx0 / R), math.degrees((mx0 + 2 * T) / R); la0, la1 = lat_of(my0 - 2 * T), lat_of(my0)
    out = np.full((n, n), np.nan, "f4")
    for la in range(math.floor(la0), math.floor(la1) + 1):
        for lo in range(math.floor(lo0), math.floor(lo1) + 1):
            u = url(la, lo)
            if requests.head(u, timeout=60).status_code != 200: continue      # open sea: no tile
            part = np.full((n, n), np.nan, "f4")
            with rasterio.Env(**ENV), rasterio.open(u) as src:
                reproject(rasterio.band(src, 1), part, dst_transform=tr, dst_crs="EPSG:3857", dst_nodata=np.nan, resampling=Resampling.average)
            out = np.where(np.isnan(out), part, out)
    out = np.nan_to_num(out, nan=0.0)                                         # outside every tile is sea
    f.parent.mkdir(parents=True, exist_ok=True); np.save(f, out); return out
