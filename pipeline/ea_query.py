"""Environment Agency flood risk at each English asset, read from the EA's own maps (Open Government Licence):
the band (High, Medium, Low, Very low) in which water is over 0 m, 0.2, 0.3, 0.6, 0.9 and 1.2 m deep at the point,
for rivers and sea and for surface water. Climate change is applied by the model, not by the EA's climate change maps.
One WMS GetFeatureInfo request per map per asset; results cached line by line in data/raw/assets/ea_UK.jsonl.
Run after assets_build.py register: .venv/bin/python pipeline/ea_query.py
"""
import json, time, urllib.error, concurrent.futures as cf, urllib.request, urllib.parse, pandas as pd
from fetch import RAW
A = RAW / "assets"
SRV = {"rs": ("nafra2-risk-of-flooding-from-rivers-and-sea", "rofrs_4band"),
       "sw": ("nafra2-risk-of-flooding-from-surface-water", "rofsw"),
       "rs_cc": ("nafra2-risk-of-flooding-from-rivers-and-sea-climate-change", "rofrs_cc01_4band"),
       "sw_cc": ("nafra2-risk-of-flooding-from-surface-water-climate-change", "rofsw_cc01")}
SUF = ["", "_0_2m_depth", "_0_3m_depth", "_0_6m_depth", "_0_9m_depth", "_1_2m_depth"]
ORDER = ["High", "Medium", "Low", "Very low"]
def one(svc, base, lon, lat):
    ls = ",".join(base + s for s in SUF); d = .0005
    q = dict(SERVICE="WMS", VERSION="1.1.1", REQUEST="GetFeatureInfo", LAYERS=ls, QUERY_LAYERS=ls, SRS="EPSG:4326", BBOX=f"{lon-d},{lat-d},{lon+d},{lat+d}",
             WIDTH=101, HEIGHT=101, X=50, Y=50, INFO_FORMAT="application/json", FEATURE_COUNT=40, BUFFER=0)
    url = f"https://environment.data.gov.uk/spatialdata/{svc}/wms?" + urllib.parse.urlencode(q)
    for k in range(8):
        try:
            with urllib.request.urlopen(url, timeout=90) as r: fs = json.load(r)["features"]; break
        except urllib.error.HTTPError as e:
            time.sleep(60 if e.code == 429 else 5 + 5 * k)          # the service allows a modest request rate; back off a minute when told
        except Exception:
            time.sleep(5 + 5 * k)
    else: return None
    time.sleep(3.3)                                   # about 17 requests a minute: the service answers 429 above roughly 20
    out = [None] * len(SUF)
    for f in fs:
        lay = f["id"].rsplit(".", 1)[0]; b = f["properties"].get("risk_band")
        j = SUF.index(lay[len(base):]) if lay.startswith(base) and lay[len(base):] in SUF else -1
        if j >= 0 and b in ORDER and (out[j] is None or ORDER.index(b) < ORDER.index(out[j])): out[j] = b   # most frequent band touching the point
    return out
def run():
    R = pd.read_parquet(A / "register_UK.parquet")
    import json as J; nat = J.load(open(RAW.parents[1] / "public/data/uk/lads.json"))["nation"]
    todo = [k for k in range(len(R)) if nat[R.i[k]] == "England"]
    f = A / "ea_UK.jsonl"; done = set()
    if f.exists(): done = {json.loads(l)["k"] for l in open(f)}
    todo = [k for k in todo if k not in done]
    # Screen with the EA's own postcode tables: query rivers and sea only where the asset's nearest postcode has properties at risk from
    # rivers or the sea, and surface water only where it has properties at risk from any source. The service is rate limited.
    import uk_real as U, numpy as np
    from scipy.spatial import cKDTree
    pc = U.onspd(); pc = pc[pc.ctry26cd == "E92000001"]; a, _, res, nrp = U.ea_rivers_sea(); b, cnt = U.ea_all()
    a = a[(res + nrp).sum(1) > 0]; b = b[cnt.sum(1) > 0]
    cl = np.cos(np.radians(53)); _, j = cKDTree(np.c_[pc.lon.values * cl, pc.lat.values]).query(np.c_[R.lon.values[todo] * cl, R.lat.values[todo]])
    near = pc.pcds.values[j]; need = {k: (bool(x), bool(y)) for k, x, y in zip(todo, np.isin(near, a), np.isin(near, a) | np.isin(near, b))}
    PRI = {3: 0, 6: 0, 7: 0, 8: 0, 5: 1, 4: 1}             # hospitals, airports, ports, power plants, then stations and schools, then buildings
    todo.sort(key=lambda k: PRI.get(int(R.cls[k]), 2))
    print(len(todo), "England assets;", sum(v[0] for v in need.values()), "rivers and sea queries;", sum(v[1] for v in need.values()), "surface water queries", flush=True)
    def job(k):
        r = R.iloc[k]; res = {"k": k, "pc": [int(x) for x in need[k]]}
        for key, q in zip(("rs", "sw"), need[k]):
            v = one(*SRV[key], float(r.lon), float(r.lat)) if q else [None] * len(SUF)
            if v is None: return None
            res[key] = v
        return res
    with cf.ThreadPoolExecutor(1) as ex, open(f, "a") as fo:
        for n, res in enumerate(ex.map(job, todo)):
            if res: fo.write(json.dumps(res) + "\n"); fo.flush()
            if n % 500 == 0: print(n, flush=True)
if __name__ == "__main__": run()
