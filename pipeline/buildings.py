"""Real building footprints for each city twin, from Overture Maps (OpenStreetMap, Microsoft and Google building data, ODbL).

For every city, reads the buildings in the twin's square straight from Overture's public GeoParquet on S3 and caches
data/raw/bld/<city>.parquet with: lon, lat (centroid), area_m2, height, floors, subtype, class, source.
Run: .venv/bin/python pipeline/buildings.py   (a few minutes a city)
"""
import sys, duckdb
from fetch import RAW, CITIES as INDIA
from fetch_uk import CITIES as UK
from fetch_us import CITIES as US
from fetch_ca import CITIES as CA
from s2 import bounds, lonlat

RELEASE = "2026-12-16.0"
OUT = RAW / "bld"; OUT.mkdir(exist_ok=True)
con = duckdb.connect()
con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2'; SET threads=16; SET geometry_always_xy = true")

def fetch(name, lon, lat):
    out = OUT / f"{name}.parquet"
    if out.exists(): return
    b = bounds(lon, lat); (w, s), (e, n) = lonlat(b[0], b[1]), lonlat(b[2], b[3])
    con.sql(f"""COPY (
        SELECT ST_X(ST_Centroid(geometry)) AS lon, ST_Y(ST_Centroid(geometry)) AS lat,
               ST_Area_Spheroid(geometry) AS area_m2, height, num_floors AS floors, subtype, class,
               sources[1].dataset AS source
        FROM read_parquet('s3://overturemaps-us-west-2/release/{RELEASE}/theme=buildings/type=building/*', hive_partitioning=1)
        WHERE bbox.xmin > {w} AND bbox.xmax < {e} AND bbox.ymin > {s} AND bbox.ymax < {n}
    ) TO '{out}' (FORMAT parquet)""")
    k = con.sql(f"SELECT count(*), count(height), count(floors), count(subtype) FROM '{out}'").fetchall()[0]
    print(f"{name}: {k[0]:,} buildings, {k[1]:,} with height, {k[2]:,} with floors, {k[3]:,} with a use", flush=True)

WSF = "/vsicurl/https://download.geoservice.dlr.de/WSF3D/files/global/WSF3D_V02_BuildingHeight.tif"
def heights(name, lon, lat):                 # DLR World Settlement Footprint 3D: mean building height in each ~90 m cell (CC BY 4.0)
    import rasterio, numpy as np
    from rasterio.windows import from_bounds
    out = OUT / f"{name}_wsf3d.npz"
    if out.exists(): return
    b = bounds(lon, lat); (w, s), (e, n) = lonlat(b[0], b[1]), lonlat(b[2], b[3])
    with rasterio.open(WSF) as src:
        win = from_bounds(w, s, e, n, src.transform).round_offsets().round_lengths(); a = src.read(1, window=win); t = src.window_transform(win)
    np.savez_compressed(out, h=a, transform=np.array(t)[:6]); print(name, "WSF3D", a.shape, flush=True)

if __name__ == "__main__":
    pick = set(sys.argv[1:])
    for nm, (lon, lat, *_) in {**INDIA, **UK, **US, **CA}.items():
        if not pick or nm in pick: fetch(nm, lon, lat); heights(nm, lon, lat)
