"""Readers for the real UK exposure and flood-risk tables in data/raw/real. Used by build_uk.py.

Sources (all open):
  ONS Postcode Directory, November 2026 (OGL): every live postcode with its centroid, district and LSOA
  VOA Council Tax stock of properties 2025, CTSOP3.1 and 4.1 (OGL): homes by type and build period in each LSOA, England and Wales
  VOA non-domestic rating stock of properties 2025 and business floorspace 2025 (OGL): business properties and floor area by district
  Environment Agency, Risk of Flooding from Rivers and Sea, postcodes in areas at risk (OGL): properties in each likelihood band
  Environment Agency, Flood risk postcode search tool data (OGL): addresses at high, medium, low risk from rivers, sea or surface water
  GEM Global Exposure Model v2023.1 (CC BY-NC-SA 4.0): replacement cost of buildings by nation and use
  COAST-RP, Dullaart et al. 2021 (CC BY 4.0): storm tide levels for return periods 1 to 1,000 years along the coast
"""
import zipfile, numpy as np, pandas as pd, xarray as xr
from fetch import RAW
R = RAW / "real"
num = lambda s: pd.to_numeric(s.astype(str).str.replace(",", "").str.strip().replace({"-": "0", "[z]": None, "[x]": None, "[c]": None}), errors="coerce")

def onspd():
    out = R / "onspd.parquet"
    if out.exists(): return pd.read_parquet(out)
    z = zipfile.ZipFile(R / "onspd.zip")
    df = pd.read_csv(z.open("Data/ONSPD_NOV_2026_UK.csv"), usecols=["pcds", "doterm", "usrtypind", "ctry26cd", "lad26cd", "lsoa21cd", "lat", "long"], dtype=str)
    df = df[df.doterm.isna()].drop(columns="doterm"); df["lat"] = df.lat.astype(float); df["lon"] = df.long.astype(float)
    df = df[df.lat < 99].drop(columns="long"); df["usrtypind"] = df.usrtypind.astype(int); df.to_parquet(out); return df

HOME_TYPES = ["house_detached", "house_semi", "house_terraced", "flat_mais", "bungalow"]
# Mean usable floor area by dwelling type, m2. English Housing Survey 2019-20, floor space in English homes.
FLOOR_M2 = {"house_detached": 147, "house_semi": 92, "house_terraced": 80, "flat_mais": 62, "bungalow": 76}
def homes_lsoa():
    t = pd.read_csv(R / "CTSOP3.1/CTSOP3_1_2025_03_31.csv", dtype=str); t = t[(t.geography == "LSOA") & (t.band == "All")]
    out = pd.DataFrame({k: num(t[f"{k}_total"]).fillna(0).values for k in HOME_TYPES}, index=t.ecode.values)
    b = pd.read_csv(R / "CTSOP4.1/CTSOP4_1_2025_03_31.csv", dtype=str); b = b[(b.geography == "LSOA") & (b.band == "All")]
    cols = [c for c in b.columns if c.startswith("bp_") and c != "bp_unkw"]
    per = pd.DataFrame({c: num(b[c]).fillna(0).values for c in cols}, index=b.ecode.values)
    return out, per
def period_years(c):                                  # "bp_1900_1918" -> (1900, 1918); "bp_pre_1900" -> (1850, 1899); "bp_2016" -> (2016, 2016)
    p = c[3:].split("_")
    return (1850, 1899) if p[0] == "pre" else (int(p[0]), int(p[-1]))

def business_lad():
    def la(path, col="2025", skip=0):
        t = pd.read_csv(path, dtype=str, skiprows=skip); t.columns = [c.strip().strip('"').lstrip("\ufeff") for c in t.columns]
        g = t.columns[0]; code = [c for c in t.columns if "code" in c and "ba" not in c][0]
        t = t[t[g].str.strip('"') == "LAUA"]; return pd.Series(num(t[col]).values, index=t[code].str.strip('"').values)
    cnt = la(R / "ndrs/ndr_stock_of_properties/table_SOP3_1.csv")
    fs = {k: la(R / f"ndr/table_FS{j}_1.csv") * 1000 for k, j in (("all", 1), ("retail", 2), ("office", 3), ("industry", 4), ("other", 5))}
    s = pd.read_csv(R / "ndrs/ndr_stock_of_properties/table_SOP2_1.csv", dtype=str)
    s = s[~s.rv_band.str.contains("Total", case=False, na=False)]
    counts = {k: num(s[f"count_{k}"]).sum() for k in ("retail", "offices", "industry", "other")}
    return cnt, pd.DataFrame(fs), counts

def gem():
    out = {}
    for f in ("United_Kingdom", "India"):
        t = pd.read_csv(R / f"gem_{f}_Adm1.csv"); out[f] = t
    return out

BANDS = ["High", "Medium", "Low", "VeryLow"]
def ea_rivers_sea():
    z = zipfile.ZipFile(R / "rofrs_pc.zip"); t = pd.read_csv(z.open("DATA/RoFRS_Postcodes_AtRisk.csv"), encoding="utf-8-sig")
    res = t[[f"RES_CNT_{b}" for b in BANDS]].values.astype(float); nrp = t[[f"NRP_CNT_{b}" for b in BANDS]].values.astype(float); unc = t[[f"UNC_CNT_{b}" for b in BANDS]].values.astype(float)
    tot = res + nrp; f = np.where(tot > 0, res / np.maximum(tot, 1), .9); res, nrp = res + unc * f, nrp + unc * (1 - f)   # unclassified split as the postcode's mix
    return t.PC.str.strip().values, t.cntpc.values.astype(float), res, nrp
def ea_all():
    t = pd.read_csv(R / "pc_all.csv", encoding="utf-8-sig"); return t.Postcode.str.strip().values, t[["HIGH_CNT", "MED_CNT", "LOW_CNT"]].values.astype(float)

def coast_rp():
    d = xr.open_dataset(R / "coastrp.nc"); rps = [1, 2, 5, 10, 25, 50, 100, 250, 500, 1000]
    lv = np.stack([d[f"storm_tide_rp_{r:04d}"].values for r in rps], 1)
    return d.station_x_coordinate.values, d.station_y_coordinate.values, lv, rps
