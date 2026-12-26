"""FEMA flood zone at a point, from the National Flood Hazard Layer as Esri publishes it on ArcGIS Online (USA Flood Hazard
Reduced Set). FEMA's own map service refuses these requests, so this public copy is used. Results are cached by point in
data/raw/us/fema_zones.jsonl, so a run can stop and resume.

zone(lon, lat) -> dict(z=zone group, sub=subtype, bfe=static base flood elevation in feet or None, depth=AO depth in feet or None)
Zone groups: A (1% a year, river or coast), V (1% coastal high hazard), X2 (0.2% a year), XL (behind an accredited levee),
X (minimal), D (undetermined), "" (outside every mapped hazard zone: the Reduced Set holds no plain X polygons, so this is
minimal risk or no digital map, and the two cannot be told apart).
"""
import concurrent.futures as cf, json, threading, time
from fetch import RAW, S

URL = "https://services.arcgis.com/P3ePLMYs2RVChkJx/arcgis/rest/services/USA_Flood_Hazard_Reduced_Set_gdb/FeatureServer/0/query"
CACHE = RAW / "us/fema_zones.jsonl"; LOCK = threading.Lock(); _memo = None

def _load():
    global _memo
    if _memo is None:
        _memo = {}
        if CACHE.exists():
            for l in open(CACHE): q = json.loads(l); _memo[(q["lon"], q["lat"])] = q
    return _memo

def group(z, sub):
    z, sub = (z or "").upper(), (sub or "").upper()
    if z.startswith("V"): return "V"
    if z.startswith("A"): return "A"
    if z == "D": return "D"
    if z == "X" or z.startswith(("B", "C")) or "0.2" in z:
        if "LEVEE" in sub: return "XL"
        if "0.2" in sub or "0.2" in z or z == "B": return "X2"
        return "X"
    return ""

def zone(lon, lat):
    k = (round(float(lon), 5), round(float(lat), 5)); m = _load()
    if k in m: return m[k]
    p = dict(geometry=f"{k[0]},{k[1]}", geometryType="esriGeometryPoint", inSR=4326, spatialRel="esriSpatialRelIntersects",
             outFields="FLD_ZONE,ZONE_SUBTY,STATIC_BFE,DEPTH,SFHA_TF", returnGeometry="false", f="json")
    for i in range(5):
        try:
            r = S.get(URL, params=p, timeout=60); j = r.json()
            if "error" in j: raise RuntimeError(j["error"])
            break
        except Exception as e: err = e; time.sleep(5 * (i + 1))
    else: print("  !! fema", k, err, flush=True); return None
    fs = [f["attributes"] for f in j.get("features", [])]
    order = {"V": 0, "A": 1, "XL": 2, "X2": 3, "D": 4, "X": 5, "": 6}       # the worst zone where polygons overlap
    best = min(fs, key=lambda a: order[group(a["FLD_ZONE"], a["ZONE_SUBTY"])]) if fs else {}
    nz = lambda v: None if v is None or v <= -9000 else float(v)
    q = dict(lon=k[0], lat=k[1], z=group(best.get("FLD_ZONE"), best.get("ZONE_SUBTY")), sub=best.get("ZONE_SUBTY") or best.get("FLD_ZONE") or "",
             bfe=nz(best.get("STATIC_BFE")), depth=nz(best.get("DEPTH")))
    with LOCK:
        m[k] = q
        with open(CACHE, "a") as f: f.write(json.dumps(q) + "\n")
    return q

def zones(points, threads=8):
    with cf.ThreadPoolExecutor(threads) as ex: return list(ex.map(lambda p: zone(*p), points))

if __name__ == "__main__":
    t = time.time(); print(zones([(-90.07, 29.95), (-95.37, 29.76), (-74.01, 40.70), (-80.13, 25.79), (-121.49, 38.58), (-87.6, 41.88)]), round(time.time() - t, 1), "s")
