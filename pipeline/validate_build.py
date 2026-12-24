"""Turn the raw government sources (validate_fetch.py) into the tidy tables in data/validation/ that the
validation layer (scripts/validate.mjs) compares with the four flood models.

Every money column is in the country's currency, nominal and also at 2024 prices (World Bank CPI), so the
models' present-day losses can be compared with past years. figures.csv, the hand-checked numbers from
reports with their page, is kept by hand next to these tables and is not written here.
"""
import json, pathlib, re
import duckdb, pandas as pd, pdfplumber

ROOT = pathlib.Path(__file__).resolve().parent.parent
R, O = ROOT / "data/raw/validation", ROOT / "data/validation"
BASE = 2024


def cpi(cc):
    d = json.load(open(R / {"USA": "us", "GBR": "uk", "IND": "in", "CAN": "ca"}[cc] / f"cpi_{cc}.json"))[1]
    s = {int(r["date"]): r["value"] for r in d if r["value"]}
    return lambda y: s[BASE] / s[int(y)] if int(y) in s else float("nan")


def us():
    c, f, k = duckdb.connect(), R / "us/nfip_claims.parquet", cpi("USA")
    q = f"""select countyCode fips, state, yearOfLoss as "year", coalesce(floodEvent, '') as "event", count(*) claims,
              sum(coalesce(amountPaidOnBuildingClaim,0)+coalesce(amountPaidOnContentsClaim,0)) paid,
              sum(coalesce(buildingDamageAmount,0)+coalesce(contentsDamageAmount,0)) damage
            from '{f}' where yearOfLoss between 1980 and {BASE} group by all"""
    d = c.sql(q).df(); d["paid24"] = d.paid * d.year.map(k); d["damage24"] = d.damage * d.year.map(k)
    # county: yearly average over 1995-2024 (30 years; NFIP take-up was low before), damage and payments at 2024 prices
    w = d[d.year >= 1995].groupby(["fips", "state"], as_index=False)[["claims", "paid24", "damage24"]].sum()
    for x in ("claims", "paid24", "damage24"): w[x] = w[x] / 30
    w.round(1).to_csv(O / "us_nfip_county.csv", index=False)
    e = d[d.event != ""].groupby(["event", "state"], as_index=False).agg(year=("year", "min"), claims=("claims", "sum"), paid24=("paid24", "sum"), damage24=("damage24", "sum"))
    e[e.claims >= 200].round(0).to_csv(O / "us_nfip_events.csv", index=False)
    y = d.groupby("year", as_index=False)[["claims", "paid24", "damage24"]].sum(); y.round(0).to_csv(O / "us_nfip_years.csv", index=False)
    # NOAA billion-dollar disasters: events (flooding and tropical cyclones), and state totals 1980-2024 (45 years)
    ev = pd.read_csv(R / "us/ncei_billion_events.csv", skiprows=2); ev = ev[ev.Disaster.isin(["Flooding", "Tropical Cyclone"])]
    ev.rename(columns={"CPI-Adjusted Cost": "cost_musd_cpi", "Begin Date": "begin"})[["Name", "Disaster", "begin", "cost_musd_cpi", "Deaths"]].to_csv(O / "us_ncei_events.csv", index=False)
    st = pd.read_csv(R / "us/ncei_state_cost.csv", skiprows=1)
    st["flood_musd_yr"] = st.flooding / 45; st["tc_musd_yr"] = st["tropical cyclone"] / 45
    st[["state", "flood_musd_yr", "tc_musd_yr"]].round(1).to_csv(O / "us_ncei_state.csv", index=False)
    print("US", len(w), "counties,", len(e), "event-state rows,", len(ev), "NCEI events")


def uk():
    n = pd.read_csv(R / "uk/nao_lad_risk.csv")
    n = n.rename(columns={"Name": "name", "Code": "code", "2020: Number of properties at >1% risk": "p1", "2020: Number of properties at >0.1% risk": "p01", "2020: Number of properties at >0.01% risk": "p001"})
    n[["code", "name", "p1", "p01", "p001"]].to_csv(O / "uk_england_lad.csv", index=False)
    F = [f["attributes"] for f in json.load(open(R / "uk/sepa_pva.json"))["features"]]
    mid = lambda s: 0 if not s else (lambda a: (a[0] + a[-1]) / 2)([float(x) for x in re.findall(r"\d+", str(s).replace(",", ""))]) if re.search(r"\d", str(s)) else 0
    rows = []
    for f in F:
        r = dict(pva=f["pva_c3_name"], la=f["local_authority"])
        for k in ("homes", "nonres"):
            for b in ("highrisk", "medrisk", "lowrisk"):
                r[f"{k}_{b}"] = mid(f[f"count_{k}_{b}"])
                for s in ("f", "c", "sw"): r[f"{k}_{s}_{b}"] = mid(f.get(f"count_{k}_{s}_{b}"))
        rows.append(r)
    s = pd.DataFrame(rows); s.to_csv(O / "uk_scotland_pva.csv", index=False)
    s.drop(columns="pva").groupby("la", as_index=False).sum().to_csv(O / "uk_scotland_la.csv", index=False)
    print("UK", len(n), "English districts,", len(s), "Scottish PVAs")


IN_STATES = {"CHATTISGARH": "Chhattisgarh", "ANDMAN & NICOBAR ISLANDS": "Andaman and Nicobar Islands", "TAMILNADU": "Tamil Nadu", "PUDUCHCHERRY": "Puducherry",
             "JAMMU & KASHMIR": "Jammu and Kashmir", "DADRA & NAGAR HAVELI": "Dadra and Nagar Haveli", "DAMAN & DIU": "Daman and Diu", "ODISHA": "Odisha", "UTTARAKHAND": "Uttarakhand"}


def india():
    k, rows = cpi("IND"), []
    p = pdfplumber.open(R / "in/cwc_statewise_damage.pdf")
    for pg in p.pages[2:]:
        L = (pg.extract_text() or "").splitlines()
        name = next(l for l in L[:3] if not l.upper().startswith(("TABLE", "STATEMENT")))
        name = re.sub(r"\s*TABLE.*", "", name).strip().upper(); name = IN_STATES.get(name, name.title().replace(" And ", " and "))
        for l in L:
            m = re.match(r"^\s*\d+\s+(19[5-9]\d|20[01]\d)\s+(.*)$", l)
            if not m: continue
            v = m.group(2).split()
            num = lambda x: float(x) if re.fullmatch(r"-?[\d.]+", x) else float("nan")
            if len(v) < 10: v = ["-"] * (10 - len(v)) + v[:-1] + [v[-1]] if v else v    # a blank column shifts the row: keep the total (last), drop the rest
            if len(v) != 10: continue
            if len([x for x in v if x == "-"]): v = ["-"] * 9 + [v[-1]]
            rows.append(dict(state=name, year=int(m.group(1)), area_mha=num(v[0]), pop_m=num(v[1]), crop_mha=num(v[2]), crops_cr=num(v[3]),
                             houses_n=num(v[4]), houses_cr=num(v[5]), cattle=num(v[6]), lives=num(v[7]), public_cr=num(v[8]), total_cr=num(v[9])))
    d = pd.DataFrame(rows)
    for c in ("crops_cr", "houses_cr", "public_cr", "total_cr"): d[c + "24"] = d[c] * d.year.map(k)
    d.round(3).to_csv(O / "in_cwc_state_year.csv", index=False)
    print("IN", d.state.nunique(), "states,", len(d), "state-years")


def canada():
    k = cpi("CAN"); d = pd.read_excel(R / "ca/cdd.xlsx")
    d = d[d.EVENT_SUBGROUP_NAME.astype(str).str.contains("Hydro|Flood|Storm", case=False) | d.EVENT_TYPE_DESCRIPTION.astype(str).str.contains("Flood|Storm Surge", case=False)]
    d = d[d.EVENT_TYPE_DESCRIPTION.astype(str).str.contains("Flood|Surge|Hurricane|Storm", case=False)]
    d["year"] = pd.to_datetime(d.EVENT_START_DATE).dt.year
    for c in ("TOTAL_COST", "INSURANCE_PAYMENTS", "FED_DFAA_PAYMENTS"): d[c.lower() + "24"] = d[c] * d.year.map(k)
    d = d.rename(columns={"PROVINCES_AFFECTED / PROVINCES AFFECTÉES": "provinces", "EVENT_TYPE_DESCRIPTION": "type", "EVENT_START_DATE": "start"})
    d[["EVENT_ID", "type", "start", "year", "PLACE", "provinces", "TOTAL_COST", "total_cost24", "insurance_payments24", "fed_dfaa_payments24", "DEAD", "EVACUATED"]].to_csv(O / "ca_cdd_floods.csv", index=False)
    # Task Force (2022), Table 1 p.42: residential flood AAL by province, from six model estimates (2020 data)
    t = pd.DataFrame([("AB", 245.5, 1855.0, 145118), ("BC", 689.4, 1971.0, 278617), ("MB", 105.3, 457.8, 68079), ("NB", 103.7, 344.6, 48951), ("NL", 11.9, 167.3, 8478),
                      ("NS", 68.6, 485.9, 52470), ("ON", 805.1, 5836.0, 407754), ("PE", 9.8, 74.0, 7483), ("QC", 861.3, 3766.0, 489605), ("SK", 54.4, 426.4, 30913)],
                     columns=["prov", "aal_m", "res_k", "top10pct_n"])
    t.to_csv(O / "ca_taskforce_province.csv", index=False)
    print("CA", len(d), "flood and storm events,", int(d.TOTAL_COST.notna().sum()), "with a cost")


def city_extent():
    """Share of a city's buildings inside the official 1-in-100 floodplain (Overture buildings of the city twin box)."""
    from shapely import STRtree, points
    from shapely.geometry import shape
    rows = []
    for cc, city, f, division, src in (("ca", "Calgary", "calgary_flood100", "Division No. 6 (Calgary), AB", "City of Calgary bylaw flood hazard area, 1 in 100 (floodway, flood fringe, overland flow)"),
                                       ("ca", "Toronto", "trca_floodplain", "Toronto, ON", "TRCA regulatory flood plain (Regional Storm, rarer than 1 in 100: an upper bound)")):
        if not (R / cc / f"{f}.geojson").exists() or not (ROOT / f"data/raw/bld/{city}.parquet").exists(): continue
        F = json.load(open(R / cc / f"{f}.geojson"))["features"]
        G = [shape(x["geometry"]).buffer(0) for x in F if x["geometry"] and (x["properties"].get("DESCRIPTION") or "") != "Normal River Channel"]
        b = pd.read_parquet(ROOT / f"data/raw/bld/{city}.parquet"); b = b[(b.area_m2 >= 30) & (b.subtype.fillna("") != "outbuilding")]
        idx = STRtree(G).query(points(b.lon.values, b.lat.values), predicate="within"); n = len(set(idx[0].tolist()))
        rows.append(dict(country=cc, city=city, division=division, buildings=len(b), in_floodplain=n, share=round(n / len(b), 5), source=src))
    pd.DataFrame(rows).to_csv(O / "city_extent.csv", index=False); print("city floodplains:", [(r["city"], r["share"]) for r in rows])


def cpi_table():
    rows = []
    for cc, iso in (("us", "USA"), ("uk", "GBR"), ("in", "IND"), ("ca", "CAN")):
        k = cpi(iso); rows += [dict(country=cc, year=y, to2024=round(k(y), 4)) for y in range(1980, BASE + 1)]
    pd.DataFrame(rows).to_csv(O / "cpi.csv", index=False)


if __name__ == "__main__":
    O.mkdir(parents=True, exist_ok=True); cpi_table()
    us(); uk(); india(); canada(); city_extent()
