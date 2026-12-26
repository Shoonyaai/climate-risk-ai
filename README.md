# climate-risk-ai

Four 3D climate risk and insurance loss models:

- **India** (`index.html`): five perils across 640 districts, 8 city flood twins, 12 event replays.
- **UK flood** (`uk.html`): river, surface water and coastal flooding to buildings across 361 local authorities, with a risk dashboard, a 2,500-building portfolio, 5 city flood twins and stress tests.
- **US flood** (`us.html`): the same model for 3,108 counties of the contiguous US, calibrated to FEMA's flood maps, with a 2,500-structure portfolio from the National Structure Inventory, 5 city twins, 6 storm replays and an asset register read against FEMA's zones at each asset.
- **Canada flood** (`ca.html`): the same model for the 283 census divisions of the ten provinces, on NRCan's national building exposure model, with WRI Aqueduct's flood extents calibrated against FEMA's maps, 5 city twins and 6 storm replays.

All report AEP and OEP exceedance curves, return periods with TVaR, the chance of a bad year over many years, A to E risk ratings and adaptation economics.

    npm install
    npm run dev        # http://localhost:5173 (India), /uk.html (UK), /us.html (US), /ca.html (Canada)
    npm test           # model, calibration and validation tests
    npm run validate   # check all four models against government figures (data/validation)
    npm run build      # static site in dist/

The built data is in `public/data`, `public/data/uk`, `public/data/us` and `public/data/ca`. To rebuild it from the open sources (no API keys):

    python3 -m venv .venv && .venv/bin/pip install -r pipeline/requirements.txt
    npm run data       # India
    npm run data:uk    # UK
    npm run data:us    # US
    npm run data:ca    # Canada (after data:us: it calibrates on the US files)

| Path | What it does |
|---|---|
| `pipeline/fetch.py`, `pipeline/build.py` | India: download open data to `data/raw`, fit extremes, build exposure, storms, replays and city layers |
| `pipeline/fetch_uk.py`, `pipeline/build_uk.py` | UK: the same for `data/raw/uk`, plus the sample portfolio |
| `pipeline/fetch_us.py`, `pipeline/build_us.py` | US: Census counties, USACE National Structure Inventory (per state), FEMA National Risk Index, NASA POWER rain, PSMSL and IPCC AR6 gauges, CMIP6; builds `public/data/us` |
| `pipeline/fetch_ca.py`, `pipeline/build_ca.py` | Canada: StatCan census divisions and NRCan's building exposure model (OpenDRR), Aqueduct flood extents read across each settlement area and scaled on FEMA's US maps, plus rain, sea level, CMIP6 and city layers as for the US; builds `public/data/ca` |
| `pipeline/fema.py` | FEMA flood zone and base flood elevation at a point (NFHL through Esri's hosted copy), cached in `data/raw/us/fema_zones.jsonl` |
| `pipeline/uk_real.py` | Readers for the UK's real exposure and flood tables in `data/raw/real` (ONS postcodes, VOA, Environment Agency, GEM, COAST-RP) |
| `pipeline/s2.py`, `pipeline/buildings.py`, `pipeline/city_bld.py` | City twins: Sentinel-2 images, Overture building footprints, WSF 3D heights |
| `pipeline/stations.py` | India: NOAA GHCN-Daily weather stations |
| `pipeline/assets_fetch.py`, `pipeline/aqueduct.py`, `pipeline/assets_build.py`, `pipeline/ea_query.py` | Real assets for both countries (`npm run data:assets`): Overture buildings and places, WRI power plants, OurAirports, Natural Earth ports, valued with GEM (the NSI's cost per m² in the US), IEA and WSF 3D; flood depths from WRI Aqueduct; in the US from FEMA's zone and flood elevation at each asset (`npm run data:assets:us`); in England, the Environment Agency's maps read at each asset. The EA service is rate limited, so `ea_query.py` takes a few hours and resumes where it stopped |
| `pipeline/validate_fetch.py`, `pipeline/validate_build.py` | Validation layer (`npm run data:validation`): downloads government sources to `data/raw/validation` (FEMA NFIP claims, NOAA billion-dollar disasters, EIA plant costs; Defra, NAO and SEPA flood risk counts, Environment Agency flood cost studies; Central Water Commission flood damage and the Kerala PDNA; the Canadian Disaster Database, the federal Task Force report, the Toronto (TRCA) and Calgary 1-in-100 floodplains) and writes tidy tables to `data/validation` |
| `scripts/validate.mjs` | Runs the models and checks them against `data/validation` and the hand-checked `data/validation/figures.csv` (each figure with its publisher, URL and page); writes `data/validation/report.json` and the "Checked against government figures" table on each method page |
| `src/model.js`, `src/uk/model.js` | Loss and insurance models, no DOM |
| `src/risk.js` | Shared metrics: AEP, OEP, TVaR, multi-year chance, ratings, adaptation value |
| `src/stage.js` | 3D scenes for any region |
| `src/main.js`, `src/uk/main.js`, `src/us/main.js`, `src/ca/main.js` | Panels, controls and routing |

No data is synthetic. Values come from GEM replacement costs shared out by census (India) and VOA stock (UK); UK flood exposure comes from the Environment Agency's postcode counts; city buildings are real Overture footprints; India's stations are real NOAA, GloFAS and PSMSL records. Where something is drawn at random (the UK portfolio's postcodes, a building's place within its flood band, resampled cyclone tracks), it is drawn from the distribution of real data. Each app lists every source, estimate and fitted constant under "Data and method". These are screening models, not pricing tools.

## Validation

Each model is checked against government figures at every level the sources allow: national loss estimates (NOAA, the Canadian Task Force, CWC), states and provinces, counties and districts (FEMA NFIP claims, NAO/Environment Agency and SEPA counts), city floodplains (TRCA, City of Calgary), power plant costs (EIA, Government of BC) and the recorded cost of past floods (Environment Agency studies, NFIP, NOAA, the Canadian Disaster Database, the Kerala PDNA). Checks within a factor of 2 (or a rank correlation of 0.6) agree; `tests/validation.test.js` holds the model to the ones that agree today. Where a gap had a clear cause the model was refined, and the check that drove it is marked *calibrated*: Scotland's river and coast counts now follow SEPA, Toronto's and Calgary's river floodplains follow the official maps, and replays judge a storm by its 30 and 60-day rain as well as its 5-day rain. Known misses are listed on each method page: replays of past floods still read low (coarse rain, no snowmelt, flash floods or dike breaches), and India's state shares differ from CWC records in Andhra Pradesh, Karnataka, Kerala and Himachal Pradesh.

The `data/raw/real` downloads are large (ONS Postcode Directory about 250 MB, VOA tables, EA postcode files). Fetch them as listed in `pipeline/uk_real.py` before running `build_uk.py`.

A copy of all of `data/raw` (about 3 GB with the US) is kept in the private bucket `gs://lift-ai-platform-climatewiz-data/raw`. Run `npm run data:pull` to restore it before rebuilding, and `npm run data:push` after a pipeline run adds to it.

### Satellite check: where past floods reached

`pipeline/sat_floods.py` (`npm run data:sat`) maps the water Sentinel-1 radar saw during each replayed flood since 2015
(Microsoft Planetary Computer, read without an account), against the same orbit in the dry weeks before, and asks how
much of it the model's flood maps cover (Aqueduct everywhere, FEMA zones in the US) and how well they single it out
(AUC). Results go to `data/validation/sat_extent.csv`, pictures to `data/validation/sat/`, and the checks to the method
pages under "Past floods seen from space". Radar misses water in streets and under trees, and passes can come after the
water has gone, so floods with too little open water seen are listed but not scored.

### Rain check: the rain each replay uses

`pipeline/sat_rain.py` (`npm run data:rain`) sets the daily rain the replays use (NASA POWER, one ~50 km cell per
district) against NASA GPM IMERG Final satellite rain averaged over each district's outline, and against NOAA GHCN-Daily
rain gauges in the districts the flood touched, over each event's wettest 5 days. IMERG needs a free NASA Earthdata
token in `EARTH_DATA_TOKEN` (environment or `.env`, which git ignores; tokens last 60 days). Grids are cut to each
country on NASA's server and cached in `data/raw/validation/rain/`; results go to `data/validation/sat_rain.csv` and
`sat_rain_places.csv`. The gauges are the referee: IMERG reads high against them in Britain's winter storms.

### Rain climate: 27 years of satellite rain

`pipeline/sat_rain_hist.py` downloads daily IMERG Final rain averaged over every district, 1998–2024, into
`data/raw/validation/rain/hist/<cc>_<year>.npy` (tenths of a mm, days × districts; it resumes where it stopped). Go
gently: NASA's server refused us for an hour after 24 parallel streams, and one stream of 4 threads (`--threads 4`)
takes about 7 minutes a year. `pipeline/rain_compare.py` rebuilds each district's NASA POWER series exactly as the
builds do and compares the two records (average year, 1-in-10 and 1-in-100 1- and 5-day rain from L-moment GEV fits)
into `data/validation/rain_hist.csv`; the validator shows the medians and how alike the wettest districts rank.

`pipeline/rain_replays.py` is an experiment, not applied: it rewrites each replay since 1998 to take its rarity from
IMERG's record (`--weight 1`) or a blend. Against recorded losses it helped 5 of 14 floods and hurt 6
(`data/validation/rain_replay_test.csv`): IMERG reads hurricane peaks low and disagrees with the reanalysis on where
the worst-hit districts were, so the replays keep NASA POWER. Restore the replays with git after trying it.

### Official rain: the model's 1-in-100-year rain against national figures

`pipeline/idf_official.py [us ca in uk]` sets each district's 1-in-100-year 1- and 5-day rain from the model's GEV fits
(g1, g5; gF in India) against official figures, into `data/validation/idf_official.csv`:

- US: NOAA Atlas 14 grids (public domain), averaged over each county; Washington and Oregon have no Atlas 14 volume.
- Canada: ECCC 1- to 30-day rainfall frequency, stations with 15 years or more (Open Government Licence - Canada).
- UK: Met Office HadUK-Grid 5 km daily rain (OGL), 1981-2024, fitted as the model is. `pipeline/haduk_rain.py` needs a
  CEDA access token in `CEDA_TOKEN` (`.env`; website tokens last 3 days).
- India: IMD 0.25° daily gridded rain, 1981-2024, fitted as the model is (`pipeline/imd_rain.py`; IMD's server drops
  connections, so files are resumed). IMD's terms bar commercial reproduction: internal check, only the summary is published.

Atlas 14 and ECCC give point rain in any 24 hours or n days, so they are scaled to fixed days (÷1.13, ÷1.02) and a ~50 km
cell (×0.88, ×0.95) first. The model reads 15-30% low everywhere; as losses come from return periods against the model's
own record, a uniform bias cancels, and the ranking of wet places is what matters.

### Elevation: Copernicus GLO-30 for the India and Canada city maps

The city flood maps read height above the river or the lowest nearby ground from an elevation model. They used AWS
Terrain Tiles, which are SRTM (2000, 90 m nominal quality) in India and CDEM in Canada; in the US (3DEP) and England
(Environment Agency 2 m lidar) Terrain Tiles are bare-earth surveys, better than any global model, so those stay.

`pipeline/dem_compare.py [in ca]` tests both in the 12 largest floods Copernicus GFM saw in each country (2021-2024,
the wet-spell filter of `gfm_floods.py`): a 0.4° window on a 1 arc-second grid, flooded 200 m cells against random dry
land, scored by height above the lowest ground within ~1 km (AUC). Result, `data/validation/dem_compare.csv`:

| | Terrain Tiles | GLO-30 | GLO-30 better in |
|---|---|---|---|
| India | 0.68 | 0.75 | 11 of 12 floods |
| Canada | 0.66 | 0.68 | 9 of 12 floods |

`pipeline/glo30.py` resamples GLO-30 onto each city's 512 x 512 zoom-11 grid (cached as `glo30.npy` in the city's raw
folder); `build.py` and `build_ca.py` use it. The district maps still use Terrain Tiles: at ~2 km cells the two agree.
GLO-30 is free worldwide, commercial use included, crediting: produced using Copernicus WorldDEM-30 © DLR e.V.
2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all
rights reserved. Read from the AWS open-data bucket `copernicus-dem-30m`, no account needed.

### Loss records: each US replay county by county

`pipeline/loss_records.py` gathers, for each US replay, the FEMA disasters it caused (individual assistance declared:
Louisiana 4277, Harvey 4332, Florence 4393-4394, Midwest 2019 4420-4421 and 4440, Helene 4827-4832 and 4851) and totals
by county, into `data/validation/us_event_county.csv`:

- FEMA Housing Assistance (OpenFEMA v2, owners and renters): registrations and FEMA-inspected damage to homes. Every home
  that applied, insured or not, but wind counts too. Not kept for 1993.
- NFIP claims with a date of loss during the flood (first day to 20 days on; Helene to 8 October, before Milton) in the
  disasters' states: building and contents damage. Flood only, insured homes only.

The replay's county losses are ranked against both (Spearman, counties with any record):

| Replay | FEMA inspected damage | NFIP claims | rain only (before river crests and storm tide) |
|---|---|---|---|
| Louisiana 2016 | 0.66 | 0.68 | 0.57, 0.64 |
| Harvey 2017 | 0.60 | 0.64 | 0.54, 0.55 |
| Florence 2018 | 0.24 | 0.42 | 0.14, 0.32 |
| Midwest 2019 | 0.51 | 0.48 | not ranked (almost no loss) |
| Helene 2024 | 0.30 | 0.63 | 0.07, 0.38 |
| 1993 | - | 0.23 | -0.01 |

The rain-only replays missed floods made by rain far upstream (St. Louis in 1993, the Missouri in 2019) and the storm
surge behind most of Florence's and Helene's claims, so the replays now carry the river crests USGS gauges recorded and,
in hurricanes, the storm tide NOAA's gauges recorded (below). What is left: Florence's surge up the Neuse and round
Pamlico Sound, where no NOAA gauge recorded the storm; wind damage in FEMA's Helene figures inland; and in 1993 heavy local
rain that gives suburbs of Kansas City and Des Moines far more loss than their claims (Clay County, MO: $1.6 bn against
$5 m). OpenFEMA is public US government data; not endorsed by FEMA.

### River crests in the replays

`pipeline/replay_flow.py` takes USGS stream gauges with annual peak records in each flood's states, draining 500 sq mi or
more, and each one's annual peak flows (one request per state; dam-break peaks left out; cached in `data/raw/us/flow/`).
A GEV fitted by L-moments to 20 years or more gives its flood-frequency curve. The flood's crest is that water year's
annual peak if it fell from the replay's first day to 20 days after its last (45 days for basins over 50,000 sq mi; a
longer window caught Edisto River crests from a November storm in Helene's). Each county takes the rarest crest among
gauges inside it, and on main-stem rivers (10,000 sq mi or more, which form county borders) among gauges within 40 km of
its centre: the Mississippi at St. Louis gauge sits in St. Louis City, but St. Louis and St. Charles counties flooded.
The replay's river flooding is the rarer of local 5-day rain and river crest, from the day of the crest (`flow` in
`replays.json`), only as recorded: the scaled severities stay rain-only. Loss to buildings: 1993 $5.9 bn to $10.3 bn,
Louisiana 2016 $2.6 bn to $8.3 bn (from rough to agrees), Midwest 2019 $2 m to $2.4 bn (from too low to agrees).
USGS water data are public domain.

### Storm tide in the hurricane replays

`pipeline/replay_surge.py` takes every NOAA CO-OPS water-level gauge in each storm's box, its highest 6-minute level
during the replay above mean sea level, and its largest rise above the predicted tide (cached in `data/raw/us/surge/`).
A gauge counts only if the storm lifted it 0.6 m (about 2 ft) or more: autumn king tides read as 1-in-2 or rarer on
South Florida's curves with no storm, and Key West's curve is so flat that Helene's 0.76 m read as 1-in-129 (12 claims
there). Manchester, on the Houston Ship Channel, is left out: Harvey's peak there was Buffalo Bayou's rain flood.
Each coastal county takes the highest peak within 40 km (else the nearest within 80 km), read as a return period on its
own COAST-RP storm-tide curve, and the replay adds that sea loss from the day of the peak (`tide` in `replays.json`;
`--patch` writes it without a full rebuild, `build_us.py` calls the same function). Helene's loss to buildings goes from
$3.7 bn to $12.8 bn (NFIP damage $7.2 bn, NOAA's full cost $78.7 bn), now led by the Tampa Bay counties; Harvey's from
$25.7 bn to $26.2 bn; Florence's barely moves.

### Copernicus check: every flood seen from space, 2021–2024

`pipeline/gfm_floods.py` lists every Copernicus Global Flood Monitoring Sentinel-1 image with more than 100,000 flooded
pixels over each country (EODC's open STAC, no account), reads each flood extent at 160 m into
`data/raw/validation/gfm/`, then samples flooded and random land points and asks the flood maps how often they flood
(Aqueduct everywhere, FEMA in the US, the Environment Agency in England, about 17 requests a minute). A flooded cell
counts only after a wet spell in its district (10-day rain at least 0.6 of the median yearly wettest 10 days), as radar
mistakes dry spring fields for water; Canada keeps June to October only, as wet snow and thaw read as water. Results go
to `data/validation/gfm_floods.csv` and the largest episodes to `gfm_episodes.csv`. Run
`.venv/bin/python pipeline/gfm_floods.py [uk in us ca] [--step catalogue|read|score]`. Attribution, required: "Generated
using Copernicus Emergency Management Service information (2021–2024)".

## Internal raw-data page

`/internal` (internal.html, src/internal) browses, previews and queries the raw files in
`gs://lift-ai-platform-climatewiz-data/raw` for people signed in with a verified @shoonyaai.com address: an email link sent to the work inbox (shoonyaai.com mail is not on Google Workspace), or Google for a work address that is also a Google account.
Queries are read-only DuckDB SQL; `raw('us/file.parquet')` names a file in the bucket.

- The API is internal/server (FastAPI + DuckDB) on Cloud Run as `climatewiz-internal`, reached through the Firebase
  Hosting rewrite `/api/internal/**`. It checks the Firebase ID token on every request, runs as the
  `climatewiz-internal` service account (object viewer on the one bucket only), locks DuckDB to `raw/` (no local files,
  URLs or other buckets), stops queries after 50 s, returns at most 2,000 rows and logs each query with the user's email.
- Local: `npm run internal` (no sign-in, your gcloud credentials) and `npm run dev`, then open /internal.html.
- Deploy the API: `npm run internal:deploy`.
