# climate-risk-ai

Two 3D climate risk and insurance loss models:

- **India** (`index.html`): five perils across 640 districts, 8 city flood twins, 12 event replays.
- **UK flood** (`uk.html`): river, surface water and coastal flooding to buildings across 361 local authorities, with a risk dashboard, a 2,500-building portfolio, 5 city flood twins and stress tests.

Both report AEP and OEP exceedance curves, return periods with TVaR, the chance of a bad year over many years, A to E risk ratings and adaptation economics.

    npm install
    npm run dev        # http://localhost:5173 (India), /uk.html (UK)
    npm test           # model and calibration tests
    npm run build      # static site in dist/

The built data is in `public/data` and `public/data/uk`. To rebuild it from the open sources (no API keys):

    python3 -m venv .venv && .venv/bin/pip install -r pipeline/requirements.txt
    npm run data       # India
    npm run data:uk    # UK

| Path | What it does |
|---|---|
| `pipeline/fetch.py`, `pipeline/build.py` | India: download open data to `data/raw`, fit extremes, build exposure, storms, replays and city layers |
| `pipeline/fetch_uk.py`, `pipeline/build_uk.py` | UK: the same for `data/raw/uk`, plus the sample portfolio |
| `pipeline/uk_real.py` | Readers for the UK's real exposure and flood tables in `data/raw/real` (ONS postcodes, VOA, Environment Agency, GEM, COAST-RP) |
| `pipeline/s2.py`, `pipeline/buildings.py`, `pipeline/city_bld.py` | City twins: Sentinel-2 images, Overture building footprints, WSF 3D heights |
| `pipeline/stations.py` | India: NOAA GHCN-Daily weather stations |
| `pipeline/assets_fetch.py`, `pipeline/aqueduct.py`, `pipeline/assets_build.py`, `pipeline/ea_query.py` | Real assets for both countries (`npm run data:assets`): Overture buildings and places, WRI power plants, OurAirports, Natural Earth ports, valued with GEM, IEA and WSF 3D; flood depths from WRI Aqueduct and, in England, the Environment Agency's maps read at each asset. The EA service is rate limited, so `ea_query.py` takes a few hours and resumes where it stopped |
| `src/model.js`, `src/uk/model.js` | Loss and insurance models, no DOM |
| `src/risk.js` | Shared metrics: AEP, OEP, TVaR, multi-year chance, ratings, adaptation value |
| `src/stage.js` | 3D scenes for any region |
| `src/main.js`, `src/uk/main.js` | Panels, controls and routing |

No data is synthetic. Values come from GEM replacement costs shared out by census (India) and VOA stock (UK); UK flood exposure comes from the Environment Agency's postcode counts; city buildings are real Overture footprints; India's stations are real NOAA, GloFAS and PSMSL records. Where something is drawn at random (the UK portfolio's postcodes, a building's place within its flood band, resampled cyclone tracks), it is drawn from the distribution of real data. Each app lists every source, estimate and fitted constant under "Data and method". These are screening models, not pricing tools.

The `data/raw/real` downloads are large (ONS Postcode Directory about 250 MB, VOA tables, EA postcode files). Fetch them as listed in `pipeline/uk_real.py` before running `build_uk.py`.

A copy of all of `data/raw` (about 2 GB) is kept in the private bucket `gs://lift-ai-platform-climatewiz-data/raw`. Run `npm run data:pull` to restore it before rebuilding, and `npm run data:push` after a pipeline run adds to it.
