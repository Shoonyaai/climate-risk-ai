"""Download the open datasets the Canada flood model uses into data/raw/ca (cached, resumable). The ten provinces.

No API keys. Run: .venv/bin/python pipeline/fetch_ca.py [base|exposure|rain|all]
  base      census division boundaries, sea level, CMIP6, river flow, terrain, imagery, city tiles
  exposure  NRCan's national building exposure model (OpenDRR, Open Government Licence - Canada): every settlement area's
            buildings by use, with replacement cost, floor area and people. The 880 MB file is kept as a 130 MB Parquet file.
  rain      NASA POWER daily rain 1981-2024, as for the US
"""
import subprocess, sys
from fetch import RAW, get
import fetch_us as F

U = "ca/"
BOX = (-139.1, 41.6, -52.5, 62.7)                      # lon0, lat0, lon1, lat1: the provinces (northern Quebec reaches 62.6 N)
CITIES = {  # name: lon, lat, kind, tide gauge used for sea level
    "Toronto": (-79.38, 43.65, "river", None), "Montreal": (-73.57, 45.50, "river", None),
    "Vancouver": (-123.12, 49.25, "coast", "Point Atkinson"), "Calgary": (-114.06, 51.05, "river", None),
    "Winnipeg": (-97.14, 49.89, "river", None)}
GAUGES = {"Fraser at Hope": (49.386, -121.454), "Red at Winnipeg": (49.890, -97.130), "Bow at Calgary": (51.050, -114.050),
          "Saint John at Fredericton": (45.960, -66.640), "Ottawa at Carillon": (45.570, -74.380), "Richelieu at Saint-Jean": (45.300, -73.250),
          "North Saskatchewan at Prince Albert": (53.200, -105.750), "Assiniboine at Brandon": (49.850, -99.950), "Thames at London": (42.980, -81.250),
          "Elbow at Calgary": (51.030, -114.070)}
TIDE = {"Tofino": 165, "Victoria": 166, "Prince Rupert": 167, "Point Atkinson": 193, "Patricia Bay": 1152, "Campbell River": 1323, "Bella Bella": 984,
        "New Westminster": 1245, "Halifax": 96, "Yarmouth": 1158, "Saint John": 195, "North Sydney": 1299, "Pictou": 1121, "Charlottetown": 427,
        "Shediac Bay": 1326, "Lower Escuminac": 1349, "Port aux Basques": 392, "Argentia": 1321, "St. John's": 393, "Harrington Harbour": 176,
        "Sept-Iles": 1322, "Baie-Comeau": 1218, "Rimouski": 1597, "Pointe-au-Pere": 138, "Quebec (Lauzon)": 173, "Nain": 1029, "Churchill": 447}
OPENDRR = "https://media.githubusercontent.com/media/OpenDRR/openquake-inputs/main/exposure/general-building-stock/BldgExpRef_CA_master_v3p2.csv"
CDS = "https://github.com/OpenDRR/boundaries/raw/master/Geometry_CDUID.7z"      # StatCan 2021 census divisions, WGS84, as OpenDRR serves them

def base():
    p = RAW / U / "geom/Geometry_CDUID.gpkg"
    if not p.exists():
        get(CDS, U + "geom/cd.7z"); subprocess.run(["bsdtar", "-xf", "cd.7z"], cwd=p.parent, check=True); (p.parent / "cd.7z").unlink()
    F.common(U, BOX, CITIES, GAUGES, TIDE, (41.5, 63, -139.5, -52.25))

def exposure():
    import duckdb
    out = RAW / U / "opendrr_bldg.parquet"
    if out.exists(): return
    csv = RAW / U / "opendrr_bldg.csv"; get(OPENDRR, U + "opendrr_bldg.csv")
    duckdb.sql(f"COPY (SELECT * FROM read_csv_auto('{csv}', sample_size=-1)) TO '{out}' (FORMAT parquet, COMPRESSION zstd)"); csv.unlink()

if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("base", "all"): base()
    if step in ("exposure", "all"): exposure()
    if step in ("rain", "all"): F.rain(U=U, BOX=BOX)
