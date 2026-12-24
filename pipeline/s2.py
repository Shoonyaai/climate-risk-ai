"""City satellite images from Copernicus Sentinel-2 L2A true colour (free for any use with credit).

Reads cloud-free scenes from the open Sentinel-2 archive on AWS (Element 84 Earth Search), warps them to the
web-mercator square each city twin covers, and caches a 1536 px image in data/raw/s2/<city>.png.
Run: .venv/bin/python pipeline/s2.py
"""
import math, pathlib, sys
import numpy as np, rasterio
from PIL import Image
from pystac_client import Client
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from fetch import RAW, CITIES as INDIA, tile
from fetch_uk import CITIES as UK
from fetch_us import CITIES as US
from fetch_ca import CITIES as CA

OUT = RAW / "s2"; OUT.mkdir(exist_ok=True)
R = 6378137.0
def merc(z, tx, ty):                                 # tile coordinate to web-mercator metres
    return tx / 2 ** z * 2 * math.pi * R - math.pi * R, math.pi * R - ty / 2 ** z * 2 * math.pi * R
def bounds(lon, lat):                                # same square as the city twin: one z11 tile either side of the centre
    hx, hy = tile(lon, lat, 11); x0, y1 = merc(11, hx - 1, hy - 1); x1, y0 = merc(11, hx + 1, hy + 1); return x0, y0, x1, y1
def lonlat(x, y): return x / R * 180 / math.pi, math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)

api = Client.open("https://earth-search.aws.element84.com/v1")
def image(name, lon, lat, months, n=1536):
    out = OUT / f"{name}.png"
    if out.exists(): return
    b = bounds(lon, lat); (w, s), (e, nn) = lonlat(b[0], b[1]), lonlat(b[2], b[3])
    items = [i for i in api.search(collections=["sentinel-2-l2a"], bbox=[w, s, e, nn], datetime="2022-01-01/2025-12-31",
                                   query={"eo:cloud_cover": {"lt": 8}}, max_items=200).items() if int(i.datetime.month) in months]
    items.sort(key=lambda i: i.properties["eo:cloud_cover"])
    img = np.zeros((n, n, 3), "u1"); have = np.zeros((n, n), bool); used = []
    tr = from_bounds(*b, n, n)
    for it in items[:40]:
        with rasterio.open(it.assets["visual"].href) as src, WarpedVRT(src, crs="EPSG:3857", transform=tr, width=n, height=n, resampling=Resampling.bilinear) as v:
            a = v.read().transpose(1, 2, 0)
        valid = a.sum(2) > 0; ok = valid & ~have
        if ok.sum() < n * n * .01: continue
        both = valid & have                          # match colour to the mosaic where scenes overlap, so seams fade
        if both.sum() > 2000:
            x, y = a[both].astype(float), img[both].astype(float)
            a = np.clip((a - x.mean(0)) * (y.std(0) / np.maximum(x.std(0), 1)) + y.mean(0), 1, 255).astype("u1")
        img[ok] = a[ok]; have |= ok; used.append(f"{it.id} ({it.properties['eo:cloud_cover']:.1f}% cloud)")
        if have.mean() > .999: break
    if have.mean() < .99: print("  !!", name, "only", round(have.mean() * 100, 1), "% covered");
    lo, hi = np.percentile(img[have], [1, 99.3], axis=0); g = np.clip((img.astype(float) - lo) / (hi - lo), 0, 1) ** .9   # stretch the 8-bit true colour
    Image.fromarray((g * 255).astype("u1")).save(out); print(name, "from", "; ".join(used))

if __name__ == "__main__":
    for nm, (lon, lat, *_) in INDIA.items(): image(nm, lon, lat, {11, 12, 1, 2, 3})       # dry season, after the monsoon
    for nm, (lon, lat, *_) in UK.items(): image(nm, lon, lat, {4, 5, 6, 7, 8, 9})         # leaf-on, long days
    for nm, (lon, lat, *_) in US.items(): image(nm, lon, lat, {3, 4, 5, 9, 10, 11})       # clear skies, away from summer storms
    for nm, (lon, lat, *_) in CA.items(): image(nm, lon, lat, {6, 7, 8, 9})               # snow-free
