"""County-by-county loss records for the US flood replays: FEMA household assistance and NFIP claims.

For each replay, the FEMA disasters it caused (from OpenFEMA DisasterDeclarationsSummaries, individual assistance declared):
  FEMA   HousingAssistanceOwners and -Renters (OpenFEMA v2): registrations and FEMA-inspected real-property damage of
         homeowners (FEMA verified loss), totalled by county. Every home that applied, insured or not, but all hazards:
         wind counts too, so hurricane coasts read high against a flood model.
  NFIP   flood insurance claims (FimaNfipClaims, already used by validate_build.py) with a date of loss from the replay's
         first day to 20 days after, in the disasters' states: building and contents damage by county. Flood only,
         insured homes only.
Money at 2024 prices (World Bank CPI, as validate_build.py). The great flood of 1993 predates FEMA's housing records, so it has NFIP only.
OpenFEMA is public US government data; this product uses the FEMA OpenFEMA API but is not endorsed by FEMA.
Output: data/validation/us_event_county.csv. Run: .venv/bin/python pipeline/loss_records.py
"""
import json, pathlib, re, time
import sys
import duckdb, numpy as np, pandas as pd, requests
sys.path.insert(0, str(pathlib.Path(__file__).parent))

ROOT = pathlib.Path(__file__).resolve().parents[1]; R, O = ROOT / "data/raw/validation", ROOT / "data/validation"
API = "https://www.fema.gov/api/open/v2/"
EVENTS = {   # replay: FEMA disaster numbers (individual assistance declared), last day for NFIP dates of loss
    "flood93": ([], "1993-08-31"), "louisiana16": ([4277], None), "harvey17": ([4332], None), "florence18": ([4393, 4394], None),
    "midwest19": ([4420, 4421, 4440], "2019-04-30"), "helene24": ([4827, 4828, 4829, 4830, 4831, 4832, 4851], "2024-10-08")}   # before Hurricane Milton (Florida, 9 October)
FLOOD93 = ["IA", "IL", "KS", "MN", "MO", "NE", "ND", "SD", "WI"]

def get(entity, flt, select=None):
    rows, skip = [], 0
    while True:
        p = {"$filter": flt, "$top": 10000, "$skip": skip}
        if select: p["$select"] = select
        for t in range(6):
            try: r = requests.get(API + entity, params=p, timeout=120); r.raise_for_status(); j = r.json()[entity]; break
            except Exception:
                if t == 5: raise
                time.sleep(10 * (t + 1))
        rows += j; skip += len(j)
        if len(j) < 10000: return pd.DataFrame(rows)

def norm(s): return re.sub(r"\s+", " ", re.sub(r"\((county|parish|city|borough|census area|municipality)\)|\b(county|parish)\b", "", str(s).lower())).strip(" .")

from validate_build import cpi as _cpi                    # World Bank CPI to 2024 prices, as the other US checks
def cpi(): return _cpi("USA")

def fema(n):
    dec = get("DisasterDeclarationsSummaries", f"disasterNumber eq {n}", "disasterNumber,state,designatedArea,fipsStateCode,fipsCountyCode,incidentBeginDate")
    d = json.load(open(ROOT / "public/data/us/counties.json"))       # counties FEMA lists outside the declaration: match by name
    fips = {(n.rsplit(", ", 1)[1], norm(n.rsplit(", ", 1)[0])): c for n, c in zip(d["name"], d["code"])}
    fips.update({(r.state, norm(r.designatedArea)): f"{int(r.fipsStateCode):02d}{int(r.fipsCountyCode):03d}" for r in dec.itertuples() if int(r.fipsCountyCode)})
    own = get("HousingAssistanceOwners", f"disasterNumber eq {n}"); ren = get("HousingAssistanceRenters", f"disasterNumber eq {n}")
    out = []
    for kind, t in (("own", own), ("ren", ren)):
        if not len(t): continue
        t = t.assign(fips=[fips.get((s, norm(c))) for s, c in zip(t.state, t.county)])
        miss = t[t.fips.isna()].county.unique()
        if len(miss): print(n, kind, "counties without a FIPS code:", list(miss)[:8])
        g = t.dropna(subset=["fips"]).groupby(["fips", "state"]).agg(reg=("validRegistrations", "sum"), **({"fvl": ("totalDamage", "sum")} if kind == "own" else {})).reset_index()
        out.append(g.rename(columns={"reg": f"reg_{kind}"}))
    m = out[0].merge(out[1], on=["fips", "state"], how="outer") if len(out) == 2 else out[0]
    return m.fillna(0), sorted(dec.state.unique()), dec.incidentBeginDate.min()[:10]

def nfip(states, a, b):
    q = f"""select lpad(cast(countyCode as varchar), 5, '0') fips, count(*) claims, yearOfLoss y,
               sum(coalesce(buildingDamageAmount,0)+coalesce(contentsDamageAmount,0)) damage
            from '{R / "us/nfip_claims.parquet"}' where dateOfLoss between '{a}' and '{b}' and state in ({",".join(f"'{s}'" for s in states)}) and countyCode is not null
            group by 1, 3"""
    return duckdb.sql(q).df()

def main():
    reps = {e["id"]: e for e in json.load(open(ROOT / "public/data/us/replays.json"))}; k = cpi(); rows = []
    for ev, (nums, last) in EVENTS.items():
        start = reps[ev]["start"]; f = None; states = FLOOD93
        if nums:
            # a county can appear in two states' disasters (Horry, SC in Florence's NC and SC declarations): one row each
            parts = [fema(n) for n in nums]; f = pd.concat([p[0] for p in parts]).groupby("fips").agg(state=("state", "first"), **{c: (c, "sum") for c in ("reg_own", "reg_ren", "fvl")}).reset_index(); states = sorted({s for p in parts for s in p[1]})
            start = min(start, min(p[2] for p in parts)); f["fvl"] = f.fvl * k(reps[ev]["year"])
        b = last or str((pd.Timestamp(start) + pd.Timedelta(days=20)).date())
        n = nfip(states, start, b); n["damage"] = n.damage * n.y.map(k); n = n.groupby("fips").agg(nfip_claims=("claims", "sum"), nfip_damage=("damage", "sum")).reset_index()
        m = n if f is None else f.merge(n, on="fips", how="outer")
        m.insert(0, "event", ev); rows.append(m)
        print(ev, "disasters", nums, "states", states, f"NFIP {start}..{b}:", int(n.nfip_claims.sum()), "claims,", f"${n.nfip_damage.sum() / 1e9:.2f} bn",
              *( [f"| FEMA: {int(f.reg_own.sum() + f.get('reg_ren', 0).sum()):,} registrations, owners' inspected damage ${f.fvl.sum() / 1e9:.2f} bn, {len(f)} counties"] if f is not None else []), flush=True)
    t = pd.concat(rows); num = t.columns.difference(["event", "fips", "state"]); t[num] = t[num].fillna(0); t["state"] = t.state.fillna(""); t = t[[c for c in ["event", "fips", "state", "reg_own", "reg_ren", "fvl", "nfip_claims", "nfip_damage"] if c in t]]
    t.round(0).to_csv(O / "us_event_county.csv", index=False); print("wrote", len(t), "rows")

if __name__ == "__main__":
    main()
