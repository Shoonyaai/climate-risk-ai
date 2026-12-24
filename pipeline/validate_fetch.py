"""Download the government sources the validation layer checks the four flood models against.

Raw files go to data/raw/validation/<cc>/ (kept in the private bucket, not in git); validate_build.py turns them into
the tidy tables in data/validation/. Each source is fetched once; delete a file to fetch it again.
Some sites refuse scripted downloads (the Central Water Commission answers 401): those come from the
Internet Archive's copy of the same file, recorded in the table below.
"""
import json, pathlib, subprocess, sys, urllib.request

R = pathlib.Path(__file__).resolve().parent.parent / "data/raw/validation"
WB = "https://api.worldbank.org/v2/country/{}/indicator/FP.CPI.TOTL?format=json&per_page=100"
SEPA = ("https://map.sepa.org.uk/server/rest/services/Open/NFRA_PVA_Flood_Risk_Data_Latest/MapServer/0/query?where=1%3D1"
        "&outFields=*&returnGeometry=false&f=json&resultRecordCount=2000")
NAO = "https://www.nao.org.uk/wp-content/uploads/2020/11/Flood-risk-tool-{}.csv"
ARCHIVE = "http://web.archive.org/web/{}id_/{}"

SOURCES = [  # (country, file, url, what it is)
    ("us", "nfip_claims.parquet", "https://www.fema.gov/about/reports-and-data/openfema/FimaNfipClaims.parquet",
     "FEMA OpenFEMA: every NFIP flood insurance claim since 1978, with county, damage and payment"),
    ("us", "ncei_billion_events.csv", "https://www.ncei.noaa.gov/access/billions/events-US-1980-2024.csv",
     "NOAA NCEI billion-dollar disasters 1980-2024, CPI-adjusted cost by event"),
    ("us", "ncei_state_cost.csv", "https://www.ncei.noaa.gov/access/billions/state-cost-data.csv",
     "NOAA NCEI billion-dollar disaster cost by state and type, 1980-2024, CPI-adjusted"),
    ("uk", "defra_f1a.csv", "https://assets.publishing.service.gov.uk/media/68e624f449e17d00a56ffedf/f1a.csv",
     "Defra/EA: properties in England by level of flood risk and source, 2023/24"),
    ("uk", "defra_f1b.csv", "https://assets.publishing.service.gov.uk/media/68e624f4750fcf90fa6ffee7/f1b.csv",
     "Defra/EA: properties in England at risk by source, 2018/19 to 2023/24"),
    ("uk", "nao_lad_risk.csv", NAO.format("Properties-at-Risk-by-Lower-Tier-Local-Authority"),
     "NAO flood risk tool (EA data): properties at >1%, >0.1%, >0.01% risk from rivers and sea by district, 2016-2020"),
    ("uk", "sepa_pva.json", SEPA, "SEPA NFRA 2025: homes and businesses at risk by source and likelihood in each Potentially Vulnerable Area"),
    ("uk", "sepa_nfra_2025.pdf", "https://beta.sepa.scot/media/2kliy0j5/national-flood-risk-assessment-2025.pdf",
     "SEPA National Flood Risk Assessment 2025 report"),
    ("in", "cwc_statewise_damage.pdf", ARCHIVE.format("20231015004003", "https://cwc.gov.in/sites/default/files/statewiseflooddatadamagestatistics.pdf"),
     "Central Water Commission: state-wise flood damage 1953-2016 (Table III)"),
    ("in", "cwc_flood_damage_2019.pdf", ARCHIVE.format("20240315012313", "https://cwc.gov.in/sites/default/files/final-flood-damage-file-2019.pdf"),
     "Central Water Commission: state-wise flood damage in 2019"),
    ("in", "cwc_area_affected.pdf", ARCHIVE.format("20250405113706", "http://cwc.gov.in/sites/default/files/assessment-area-affected-due-floods-india.pdf"),
     "Central Water Commission: assessment of area affected by floods in India"),
    ("ca", "cdd.xlsx", "https://open.canada.ca/data/dataset/1c3d15f9-9cfa-4010-8462-0d67e493d9b9/resource/c701e05e-4554-4c96-b7c9-0ec4a845fe91/download/cdd-extract-1.xlsx",
     "Public Safety Canada: Canadian Disaster Database extract, events since 1900 with costs and provinces"),
    ("us", "eia_capital_cost_aeo2025.pdf", ARCHIVE.format("20261219020621", "https://www.eia.gov/analysis/studies/powerplants/capitalcost/pdf/capital_cost_AEO2025.pdf"),
     "EIA / Sargent & Lundy: capital cost and performance characteristics of electricity generating technologies (AEO2025)"),
    ("ca", "bc_site_c_factsheet.html", "https://news.gov.bc.ca/factsheets/factsheet-site-c-hydroelectric-project", "Government of British Columbia: Site C hydroelectric project factsheet"),
    ("ca", "bc_site_c_2021.html", "https://news.gov.bc.ca/releases/2021PREM0014-000342", "Government of British Columbia: Site C revised cost, news release 2021PREM0014"),
    ("ca", "taskforce_2022.pdf", "https://securitepublique.gc.ca/cnt/rsrcs/pblctns/dptng-rsng-fld-rsk-2022/dptng-rsng-fld-rsk-2022-en.pdf",
     "Task Force on Flood Insurance and Relocation: Adapting to Rising Flood Risk (2022)"),
    ("uk", "ea_winter_2015_16_costs.pdf", "https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/672087/Estimating_the_economic_costs_of_the_winter_floods_2015_to_2016.pdf",
     "Environment Agency: estimating the economic costs of the winter floods 2015 to 2016"),
    ("uk", "ea_winter_2013_14_costs.pdf", "https://assets.publishing.service.gov.uk/media/603549118fa8f5480a5386be/The_costs_and_impacts_of_the_winter_2013_to_2014_floods_-_report.pdf",
     "Environment Agency: the costs and impacts of the winter 2013 to 2014 floods"),
    ("uk", "ea_summer_2007_costs.pdf", "https://assets.publishing.service.gov.uk/media/602e9870e90e07660dec0b0a/The_Costs_of_the_Summer_2007_Floods_in_England_technical_report.pdf",
     "Environment Agency: the costs of the summer 2007 floods in England (SC070039/R1)"),
    ("uk", "ea_fcerm_2019_20.html", "https://www.gov.uk/government/publications/flood-and-coastal-risk-management-national-report/flood-and-coastal-erosion-risk-management-report-1-april-2019-to-31-march-2020",
     "Environment Agency: flood and coastal erosion risk management report, April 2019 to March 2020"),
    ("uk", "ea_ltis_2019.html", "https://www.gov.uk/government/publications/flood-and-coastal-risk-management-in-england-long-term-investment/long-term-investment-scenarios-ltis-2019",
     "Environment Agency: long-term investment scenarios (LTIS) 2019"),
    ("uk", "ea_ltis_2026.pdf", "https://assets.publishing.service.gov.uk/media/6af5eb0adec5c44ec17a50cc/LTIS_2026_Report.pdf",
     "Environment Agency: long-term investment scenarios (LTIS) 2026"),
    ("uk", "nafra_2024.html", "https://www.gov.uk/government/publications/national-assessment-of-flood-and-coastal-erosion-risk-in-england-2024/national-assessment-of-flood-and-coastal-erosion-risk-in-england-2024",
     "Environment Agency: national assessment of flood and coastal erosion risk in England 2024"),
    ("in", "kerala_pdna_2018.pdf", "https://wrd.unwomen.org/sites/default/files/2023-09/PDNA_Kerala_India.pdf",
     "Government of Kerala with UN, World Bank, ADB: Post-Disaster Needs Assessment, Kerala floods 2018"),
    ("in", "nidm_kerala_2018.pdf", "https://nidm.gov.in/pdf/pubs/KeralaFlood_18.pdf", "NIDM: Kerala floods 2018"),
] + [(cc.lower(), f"cpi_{cc}.json", WB.format(cc), f"World Bank: consumer price index, {cc}") for cc in ("USA", "GBR", "IND", "CAN")]


def get(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research; climate-risk validation)"})
    with urllib.request.urlopen(req, timeout=600) as r, open(path, "wb") as f:
        while b := r.read(1 << 20): f.write(b)


# Official 1-in-100 floodplain polygons for city checks, from public ArcGIS services (paged, as GeoJSON in WGS84)
ARCGIS = [
    ("ca", "trca_floodplain.geojson", "https://services1.arcgis.com/d0ZCwU7eGKVeNiEE/ArcGIS/rest/services/Floodline_TRCA_Polygon/FeatureServer/1",
     "Toronto and Region Conservation Authority: regulatory flood plain (engineered and estimated)"),
    ("ca", "calgary_flood100.geojson", "https://gis.calgary.ca/arcgis/rest/services/pub_Water/RegulatoryFloodMap/MapServer/7",
     "City of Calgary: bylaw flood hazard area (1 in 100 years)"),
]


def arcgis(url, path, page=500):
    feats, off = [], 0
    while True:
        q = f"{url}/query?where=1%3D1&outFields=*&returnGeometry=true&outSR=4326&f=geojson&resultOffset={off}&resultRecordCount={page}"
        req = urllib.request.Request(q, headers={"User-Agent": "Mozilla/5.0 (research; climate-risk validation)"})
        d = json.load(urllib.request.urlopen(req, timeout=300)); f = d.get("features", [])
        feats += f; off += len(f)
        if len(f) < page and not d.get("exceededTransferLimit") and not d.get("properties", {}).get("exceededTransferLimit"): break
        if not f: break
    json.dump({"type": "FeatureCollection", "features": feats}, open(path, "w"))
    return len(feats)


def main(only=None):
    rows = []
    for cc, name, url, what in SOURCES:
        cc = {"usa": "us", "gbr": "uk", "ind": "in", "can": "ca"}.get(cc, cc)
        p = R / cc / name; p.parent.mkdir(parents=True, exist_ok=True)
        if only and cc not in only: continue
        if not p.exists() or p.stat().st_size < 100:
            try: get(url, p); print("got", p.relative_to(R), p.stat().st_size)
            except Exception as e: print("FAILED", name, e)
        rows.append(dict(country=cc, file=f"{cc}/{name}", url=url, source=what))
    for cc, name, url, what in ARCGIS:
        p = R / cc / name
        if only and cc not in only: continue
        if not p.exists():
            try: print("got", name, arcgis(url, p), "polygons")
            except Exception as e: print("FAILED", name, e)
        rows.append(dict(country=cc, file=f"{cc}/{name}", url=url, source=what))
    json.dump(rows, open(R / "sources.json", "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1:] or None)
