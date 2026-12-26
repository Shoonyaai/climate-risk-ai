"""River flow from upstream for the US flood replays, from USGS stream gauges.

The replays judge each county's river flooding by its own rain, so floods made by rain far upstream go missing: in 1993
St. Louis flooded on local rain of about 1 in 4 years (see the county checks from pipeline/loss_records.py). Steps:
  1. sites: USGS stream gauges with annual peak records in the flood's states, draining 500 sq mi or more (big rivers,
     where upstream rain matters; smaller streams follow local rain, which the replay already has).
  2. peaks: each gauge's annual peak flows (USGS peak-flow file; dam-break peaks left out). A GEV fitted by L-moments to
     at least 20 years gives its flood-frequency curve. The flood's crest is that water year's annual peak if it fell
     between the replay's first day and 20 days after its last (45 for basins over 50,000 sq mi, such as the Missouri:
     big rivers crest weeks later; a longer window catches the next storm). Cached in data/raw/us/flow/.
  3. county_flow: each county takes the rarest crest among gauges inside it, and on main-stem rivers (10,000 sq mi or
     more, which form county borders and flood both banks) among gauges within 40 km of its centre, as [[county, day, return period]] (day of
     the crest, capped at the replay's last day). The replay's river flooding uses the rarer of local rain and river crest.
USGS water data are public domain. build_us.py calls county_flow; `--patch` writes it into public/data/us/replays.json.
Run: .venv/bin/python pipeline/replay_flow.py [--patch]
"""
import io, json, math, pathlib, sys, time
import numpy as np, pandas as pd, requests

ROOT = pathlib.Path(__file__).resolve().parents[1]; RAW = ROOT / "data/raw/us/flow"
SITE = "https://waterservices.usgs.gov/nwis/site/"; PEAK = "https://nwis.waterdata.usgs.gov/nwis/peak"
STATES = {"flood93": ["IA", "IL", "KS", "MN", "MO", "NE", "ND", "SD", "WI"], "louisiana16": ["LA", "MS"], "harvey17": ["TX", "LA"],
          "florence18": ["NC", "SC", "VA"], "midwest19": ["NE", "IA", "MO", "KS", "SD"], "helene24": ["NC", "SC", "GA", "TN", "VA", "FL"]}
MIN_SQMI, MIN_YEARS, LAG, LAG_BIG, BIG = 500, 20, 20, 45, 50000
MAIN, REACH = 10000, 40       # main-stem rivers (sq mi) flood both banks and the counties along them: their crests reach counties within 40 km
FIPS = {"AL": "01", "FL": "12", "GA": "13", "IA": "19", "IL": "17", "KS": "20", "LA": "22", "MN": "27", "MO": "29", "MS": "28", "NC": "37", "ND": "38",
        "NE": "31", "SC": "45", "SD": "46", "TN": "47", "TX": "48", "VA": "51", "WI": "55"}

def rdb(text):
    lines = [l for l in text.splitlines() if l and not l.startswith("#")]
    if len(lines) < 2: return pd.DataFrame()
    return pd.read_csv(io.StringIO("\n".join([lines[0]] + lines[2:])), sep="\t", dtype=str)

def get(url, params):
    for t in range(6):
        try:
            r = requests.get(url, params=params, timeout=120)
            if r.status_code == 404: return ""
            r.raise_for_status(); return r.text
        except Exception:
            if t == 5: raise
            time.sleep(10 * (t + 1))

def sites(st):
    f = RAW / f"sites_{st}.csv"
    if f.exists(): return pd.read_csv(f, dtype=str)
    t = rdb(get(SITE, dict(format="rdb", stateCd=st, siteType="ST", hasDataTypeCd="pk", siteOutput="expanded", siteStatus="all")))
    t = t[["site_no", "station_nm", "dec_lat_va", "dec_long_va", "state_cd", "county_cd", "drain_area_va"]]
    RAW.mkdir(parents=True, exist_ok=True); t.to_csv(f, index=False); return t

def peaks(st):
    """Every annual peak in a state, one request (per-gauge requests take hours)."""
    f = RAW / f"peaks_{st}.csv"
    if f.exists(): return pd.read_csv(f, dtype=str)
    t = rdb(get(PEAK, dict(state_cd=st.lower(), format="rdb", date_format="YYYY-MM-DD", list_of_search_criteria="state_cd")))
    t = t[["site_no", "peak_dt", "peak_va", "peak_cd"]]; f.parent.mkdir(parents=True, exist_ok=True); t.to_csv(f, index=False); return t

def gev(x):
    """GEV by L-moments (Hosking 1990): location, scale, shape k (k > 0: bounded upper tail), k clipped to +-0.4."""
    x = np.sort(np.asarray(x, float)); n = len(x); j = np.arange(n)
    b0 = x.mean(); b1 = (j * x).sum() / (n * (n - 1)); b2 = (j * (j - 1) * x).sum() / (n * (n - 1) * (n - 2))
    l1, l2, l3 = b0, 2 * b1 - b0, 6 * b2 - 6 * b1 + b0; t3 = l3 / l2
    c = 2 / (3 + t3) - math.log(2) / math.log(3); k = float(np.clip(7.859 * c + 2.9554 * c * c, -.4, .4))
    a = l2 * k / ((1 - 2 ** -k) * math.gamma(1 + k)); u = l1 - a * (1 - math.gamma(1 + k)) / k
    return u, a, k

def rp_of(g, q):
    u, a, k = g; y = 1 - k * (q - u) / a
    if y <= 0: return 1e5 if k > 0 else 1.0
    F = math.exp(-y ** (1 / k)); return float(min(1e5, max(1.0, 1 / max(1e-12, 1 - F))))

def crests(ev, start, end):
    """Every gauge in the flood's states whose crest fell in the window: site, county FIPS, date, return period."""
    f = RAW / f"crests_{ev}.csv"
    if f.exists(): return pd.read_csv(f, dtype={"fips": str, "site_no": str})
    S = pd.concat([sites(s) for s in STATES[ev]]); S["da"] = pd.to_numeric(S.drain_area_va, errors="coerce")
    S = S[(S.da >= MIN_SQMI) & S.county_cd.notna()].drop_duplicates("site_no")
    a = pd.Timestamp(start); out = []
    A = pd.concat([peaks(s) for s in STATES[ev]]).drop_duplicates(); P = dict(tuple(A.groupby("site_no")))
    for r in S.itertuples():
        if r.site_no not in P: continue
        p = P[r.site_no].copy(); p["q"] = pd.to_numeric(p.peak_va, errors="coerce"); p["t"] = pd.to_datetime(p.peak_dt, format="%Y-%m-%d", errors="coerce")   # estimated dates (day 00) drop out
        p = p[p.q.notna() & p.t.notna() & ~p.peak_cd.fillna("").str.contains("3")]       # code 3: dam failure
        if len(p) < MIN_YEARS: continue
        b = pd.Timestamp(end) + pd.Timedelta(days=LAG_BIG if r.da >= BIG else LAG)    # the Missouri crests weeks later; most rivers within days
        hit = p[(p.t >= a) & (p.t <= b)]
        if not len(hit): continue
        h = hit.loc[hit.q.idxmax()]; rp = rp_of(gev(p.q.values), h.q)
        out.append(dict(site_no=r.site_no, name=r.station_nm, lon=float(r.dec_long_va), lat=float(r.dec_lat_va), fips=f"{int(r.state_cd):02d}{int(r.county_cd):03d}", sqmi=r.da, date=str(h.t.date()), q=h.q, years=len(p), rp=round(rp, 1)))
    t = pd.DataFrame(out); t.to_csv(f, index=False); return t

def county_flow(d, ev, start, end, days):
    if ev not in STATES: return []
    C = crests(ev, start, end)
    if not len(C): return []
    idx = {c: i for i, c in enumerate(d["code"])}; out = {}; lon, lat = np.array(d["lon"]), np.array(d["lat"])
    for r in C.itertuples():
        if r.rp < 2: continue
        day = min(days - 1, max(0, (pd.Timestamp(r.date) - pd.Timestamp(start)).days))
        near = set(np.flatnonzero(np.hypot((lon - r.lon) * math.cos(math.radians(r.lat)), lat - r.lat) * 111 <= REACH)) if r.sqmi >= MAIN else set()
        for i in near | ({idx[r.fips]} if r.fips in idx else set()):
            if i not in out or r.rp > out[i][2]: out[i] = [int(i), day, r.rp]
    return sorted(out.values())

if __name__ == "__main__":
    d = json.load(open(ROOT / "public/data/us/counties.json")); f = ROOT / "public/data/us/replays.json"; reps = json.load(open(f))
    for r in reps:
        n = len(r["eq"]); end = str((pd.Timestamp(r["start"]) + pd.Timedelta(days=n - 1)).date())
        r["flow"] = county_flow(d, r["id"], r["start"], end, n)
        top = sorted(r["flow"], key=lambda x: -x[2])[:6]
        print(r["id"], len(r["flow"]), "counties with a river crest of 1-in-2 or rarer; rarest:", [(d["name"][i], rp) for i, _, rp in top], flush=True)
    if "--patch" in sys.argv:
        s = json.dumps(reps, separators=(",", ":")); f.write_text(s); print("patched", f.name, f"{len(s) / 1e3:.0f} KB")
