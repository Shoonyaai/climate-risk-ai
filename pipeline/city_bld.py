"""Sample real buildings for a city twin from the Overture footprints cached by pipeline/buildings.py."""
import math, numpy as np, pandas as pd
from fetch import RAW
from s2 import bounds, R as EARTH

USE = {"residential": 0, "commercial": 1, "civic": 1, "education": 1, "medical": 1, "religious": 1, "entertainment": 1, "service": 1, "transportation": 1,
       "industrial": 2, "agricultural": 2}
def city_buildings(name, lon, lat, cost, unit, n=3000, seed=7):
    """cost: [residential, commercial, industrial] per m2 of floor; unit: value divisor (1e6 for GBP million, 1e7 for rupees crore).
    Returns [x, y, use, floors, value, footprint m2] with x, y in the twin's 512-cell grid."""
    b = pd.read_parquet(RAW / f"bld/{name}.parquet"); b = b[b.area_m2 >= 25]
    b = b.sample(min(n, len(b)), random_state=seed).reset_index(drop=True)
    x0, y0, x1, y1 = bounds(lon, lat)
    mx = np.radians(b.lon.values) * EARTH; my = np.log(np.tan(np.pi / 4 + np.radians(b.lat.values) / 2)) * EARTH
    gx, gy = (mx - x0) / (x1 - x0) * 512, (y1 - my) / (y1 - y0) * 512
    w = np.load(RAW / f"bld/{name}_wsf3d.npz"); h, t = w["h"].astype(float), w["transform"]    # decimetres; transform: a, b, c, d, e, f
    col = ((b.lon.values - t[2]) / t[0]).astype(int).clip(0, h.shape[1] - 1); row = ((b.lat.values - t[5]) / t[4]).astype(int).clip(0, h.shape[0] - 1)
    wsf = np.where(h[row, col] > 0, h[row, col] / 10, np.nan)
    fl = b.floors.astype(float).values; fl = np.where(np.isnan(fl), b.height.astype(float).values / 3.2, fl); fl = np.where(np.isnan(fl), wsf / 3.2, fl)
    fl = np.clip(np.round(np.nan_to_num(fl, nan=1)), 1, 60).astype(int)
    use = np.array([USE.get(c if isinstance(c, str) else "", USE.get(s if isinstance(s, str) else "", 0)) for c, s in zip(b["class"], b.subtype)])
    val = b.area_m2.values * fl * np.array(cost)[use] / unit
    print(f"  {name}: {len(b)} of the city's real buildings; floors from Overture {np.isfinite(b.floors.astype(float)).mean():.0%}, "
          f"height {np.isfinite(b.height.astype(float)).mean():.0%}, WSF3D {np.isfinite(wsf).mean():.0%}; use known {(b.subtype.notna()).mean():.0%}")
    return [[round(float(a), 1), round(float(c), 1), int(u), int(f), round(float(v), 3), int(m)] for a, c, u, f, v, m in zip(gx, gy, use, fl, val, b.area_m2.values)]
