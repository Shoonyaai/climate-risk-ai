"""Real assets for the asset view, cached in data/raw/assets:
  buildings_<UK|IN>.parquet  a stratified random sample of Overture building footprints (OpenStreetMap, Microsoft, Google; ODbL)
  places.parquet             Overture places: hospitals, schools, stations, with address country (filtered further in assets_build.py)
  sites.parquet              Overture airport outlines, quays and piers (base theme)
  global_power_plant_database.csv  WRI Global Power Plant Database v1.3 (CC BY 4.0)
  airports.csv               OurAirports (public domain)
  ne_10m_ports.*             Natural Earth ports (public domain)
Run: .venv/bin/python pipeline/assets_fetch.py
"""
import sys, time, zipfile, io, urllib.request, duckdb
from fetch import RAW
OUT = RAW / "assets"; OUT.mkdir(exist_ok=True)
REL = "2026-12-16.0"
BOX = {"UK": (-8.7, 49.8, 1.9, 60.95), "IN": (68, 6.5, 97.5, 37.2), "US": (-125.0, 24.4, -66.9, 49.4), "CA": (-139.1, 41.6, -52.5, 62.7)}
# Sampling rate by Overture use: rare uses are sampled more so each type has enough buildings.
RATE = {"UK": dict(residential=.00012, commercial=.006, industrial=.008, other=.0015, none=.00006),
        "IN": dict(residential=.0002, commercial=.004, industrial=.006, other=.001, none=.000012),
        "US": dict(residential=.00003, commercial=.0012, industrial=.002, other=.0004, none=.000015),
        "CA": dict(residential=.0012, commercial=.03, industrial=.04, other=.012, none=.0008)}     # the box takes in the northern US too, so rates are high: locate() keeps Canada only
con = duckdb.connect(); con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2'; SET threads=16; SET geometry_always_xy=true")
def buildings(reg):
    out = OUT / f"buildings_{reg}.parquet"
    if out.exists(): return
    w, s, e, n = BOX[reg]; r = RATE[reg]; t = time.time()
    con.sql(f"""COPY (SELECT id, ST_X(ST_Centroid(geometry)) lon, ST_Y(ST_Centroid(geometry)) lat, ST_Area_Spheroid(geometry) area_m2, height, num_floors floors, subtype, class, names."primary" name
      FROM read_parquet('s3://overturemaps-us-west-2/release/{REL}/theme=buildings/type=building/*', hive_partitioning=1)
      WHERE bbox.xmin > {w} AND bbox.xmax < {e} AND bbox.ymin > {s} AND bbox.ymax < {n} AND random() < CASE
        WHEN subtype = 'residential' THEN {r['residential']} WHEN subtype = 'commercial' THEN {r['commercial']} WHEN subtype = 'industrial' THEN {r['industrial']}
        WHEN subtype IS NULL THEN {r['none']} ELSE {r['other']} END) TO '{out}' (FORMAT parquet)""")
    print(reg, con.sql(f"SELECT subtype, count(*) FROM '{out}' GROUP BY 1 ORDER BY 2 DESC").fetchall(), round(time.time() - t), "s", flush=True)
W = "((bbox.xmin > -9 AND bbox.xmax < 2 AND bbox.ymin > 49.8 AND bbox.ymax < 61) OR (bbox.xmin > 67 AND bbox.xmax < 98 AND bbox.ymin > 6 AND bbox.ymax < 37.5))"
OV = f"s3://overturemaps-us-west-2/release/{REL}/theme="
WUS = "(bbox.xmin > -125 AND bbox.xmax < -66.9 AND bbox.ymin > 24.4 AND bbox.ymax < 49.4)"
WCA = "(bbox.xmin > -139.1 AND bbox.xmax < -52.5 AND bbox.ymin > 41.6 AND bbox.ymax < 62.7)"     # overlaps the US: places filter by country, sites by locate()
def places(reg=""):
    """UK and India in places.parquet; the US in places_US.parquet."""
    out = OUT / f"places{'_' + reg if reg else ''}.parquet"
    if out.exists(): return
    W = {"US": WUS, "CA": WCA}.get(reg) or globals()["W"]
    con.sql(f"""COPY (SELECT id, names."primary" AS name, basic_category AS cat, confidence, operating_status AS status, ST_X(geometry) lon, ST_Y(geometry) lat,
      addresses[1].country AS country, addresses[1].locality AS locality, CASE WHEN bbox.ymin > 49.4 THEN 'CA' WHEN bbox.xmax < -60 THEN 'US' WHEN bbox.xmax < 30 THEN 'UK' ELSE 'IN' END AS region
      FROM read_parquet('{OV}places/type=place/*', hive_partitioning=1)
      WHERE {W} AND basic_category IN ('hospital','general_hospital','specialty_hospital','elementary_school','high_school','middle_school','train_station','college_university')
    ) TO '{out}' (FORMAT parquet)""")
def sites(reg=""):
    out = OUT / f"sites{'_' + reg if reg else ''}.parquet"
    if out.exists(): return
    W = {"US": WUS, "CA": WCA}.get(reg) or globals()["W"]
    q = lambda t, cls: f"""SELECT '{t}' src, subtype, class, names."primary" name, ST_AsWKB(geometry) wkb, ST_Area_Spheroid(geometry) m2, ST_X(ST_Centroid(geometry)) lon, ST_Y(ST_Centroid(geometry)) lat
      FROM read_parquet('{OV}base/type={t}/*', hive_partitioning=1) WHERE {W} AND class IN ({cls}) AND ST_GeometryType(geometry) IN ('POLYGON','MULTIPOLYGON')"""
    a, b = q("land_use", "'airfield','aerodrome','airport'"), q("infrastructure", "'airport','international_airport','regional_airport','quay','pier'")
    con.sql(f"COPY ({a} UNION ALL {b}) TO '{out}' (FORMAT parquet)")
def files():
    get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "climate-risk-research"}), timeout=300).read()
    if not (OUT / "global_power_plant_database.csv").exists():
        zipfile.ZipFile(io.BytesIO(get("https://wri-dataportal-prod.s3.amazonaws.com/manual/global_power_plant_database_v_1_3.zip"))).extract("global_power_plant_database.csv", OUT)
    if not (OUT / "airports.csv").exists(): (OUT / "airports.csv").write_bytes(get("https://davidmegginson.github.io/ourairports-data/airports.csv"))
    if not (OUT / "ne_10m_ports.shp").exists(): zipfile.ZipFile(io.BytesIO(get("https://naciscdn.org/naturalearth/10m/cultural/ne_10m_ports.zip"))).extractall(OUT)
if __name__ == "__main__":
    regs = sys.argv[1:] or ["UK", "IN"]; files()
    for r in {"US", "CA"} & set(regs): places(r); sites(r)
    if set(regs) - {"US", "CA"}: places(); sites()
    for reg in regs: buildings(reg)
