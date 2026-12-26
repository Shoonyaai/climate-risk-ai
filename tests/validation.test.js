// The validation layer as tests: the model must keep agreeing with the government figures it agrees with today.
// Checks against sources used to calibrate the model are skipped; known misses (past-flood replays, India's
// state shares) are reported on the method pages, not tested. Needs only data/validation, which is in git.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
const has = fs.existsSync(new URL('../data/validation/cpi.csv', import.meta.url))
const { runChecks } = await import('../scripts/validate.mjs')
const checks = has ? runChecks(['in', 'uk', 'us', 'ca'], 1500) : [], get = id => checks.find(c => c.id === id)
const within = (c, f) => assert.ok(c.ratio >= 1 / f && c.ratio <= f, `${c.metric}: model ${c.model.toFixed(1)} vs ${c.official.toFixed(1)} (x${c.ratio.toFixed(2)})`)

test('national totals agree with government estimates', { skip: !has }, () => {
  within(get('ca_res_aal'), 1.6)                                           // Task Force: residential AAL
  within(get('uk_eng_rs_all'), 1.3)                                        // EA NaFRA2: properties at risk from rivers and the sea
  within(get('uk_eng_sw_all'), 2)                                          // EA NaFRA2: surface water
  for (const id of ['us_eal_ncei', 'us_nfip_share', 'in_cwc_total']) assert.equal(get(id).verdict, 'agrees', get(id).metric)
})
test('regions rank as the government records rank them', { skip: !has }, () => {
  for (const [id, min] of [['us_county_nfip_rank', .6], ['us_state_ncei_rank', .55], ['us_state_nfip_rank', .65], ['uk_eng_p1_rank', .75], ['uk_sco_sw_rank', .7], ['ca_prov_rank', .85], ['in_cwc_rank', .45]])
    assert.ok(get(id).rho >= min, `${get(id).metric}: rho ${get(id).rho.toFixed(2)} < ${min}`)
})
test('every Canadian province is within a factor of 2.5 of the Task Force', { skip: !has }, () => {
  for (const c of checks.filter(c => /^ca_prov_[A-Z]{2}$/.test(c.id))) within(c, 2.5)
})
test('official floodplains and Scottish counts are applied where they calibrate the model', { skip: !has }, () => {
  within(get('uk_sco_rs_total'), 1.05)
  assert.ok(checks.filter(c => c.id.startsWith('ca_fp_')).length >= 2, 'city floodplain checks present')
})
test('replays: the big US floods land within NFIP and NOAA bounds', { skip: !has }, () => {
  for (const id of ['us_ev_flood93', 'us_ev_harvey17', 'us_ev_florence18']) assert.equal(get(id).verdict, 'agrees', get(id).metric)
})
test('flood maps cover where past floods reached, as Sentinel-1 saw it', { skip: !has || !fs.existsSync(new URL('../data/validation/sat_extent.csv', import.meta.url)) }, () => {
  const sat = checks.filter(c => c.level === 'satellite' && !c.unscored)
  assert.ok(sat.length >= 5, `only ${sat.length} satellite checks scored`)
  for (const c of sat.filter(c => c.id.endsWith('_aqueduct'))) assert.ok(c.auc >= .62, `${c.metric}: AUC ${c.auc.toFixed(2)}`)
  assert.ok(get('sat_bc21_aqueduct').hit100 >= .85, 'Sumas Prairie: seen water inside the 1-in-100 zone')
})
test('replay rain is close to the rain gauges in the big, long floods', { skip: !has || !fs.existsSync(new URL('../data/validation/sat_rain.csv', import.meta.url)) }, () => {
  const rain = checks.filter(c => c.level === 'rain' && !c.unscored)
  assert.ok(rain.length >= 15, `only ${rain.length} rain checks scored`)
  const r = rain.map(c => c.ratio).sort((a, b) => a - b), med = r[r.length >> 1]
  assert.ok(med >= .7 && med <= 1.1, `median model/gauge ${med.toFixed(2)}`)
  for (const id of ['rain_kerala18', 'rain_harvey17', 'rain_desmond15']) assert.ok(get(id).ratio >= .7, `${get(id).metric}: x${get(id).ratio.toFixed(2)} of the gauges`)
})
test("the model's rain climate is close to 27 years of satellite rain", { skip: !has || !fs.existsSync(new URL('../data/validation/rain_hist.csv', import.meta.url)) }, () => {
  for (const cc of ['in', 'uk', 'us', 'ca']) {
    const mean = checks.find(c => c.id === `clim_${cc}_mean`); if (!mean) continue
    assert.ok(mean.model / mean.official > .75 && mean.model / mean.official < 1.33, `${cc} average year x${(mean.model / mean.official).toFixed(2)} of the satellite`)
    assert.ok(get(`clim_${cc}_rank`).rho >= .4, `${cc} wettest districts rank rho ${get(`clim_${cc}_rank`).rho.toFixed(2)}`)
  }
})
test('flood zones catch more of the ground Copernicus saw flooded than of the land at large', { skip: !has || !fs.existsSync(new URL('../data/validation/gfm_floods.csv', import.meta.url)) }, () => {
  const g = checks.filter(c => c.level === 'gfm'); assert.ok(g.length >= 4, `only ${g.length} Copernicus checks`)
  for (const c of g) assert.ok(c.auc > .5 && c.lift > 1.5, `${c.id}: AUC ${c.auc}, lift ${c.lift}`)
  assert.ok(get('gfm_in_aqueduct').auc >= .6 && get('gfm_us_fema').auc >= .6, 'India Aqueduct and US FEMA well above chance')
})
test('US replays put loss in the right counties for the rain-driven floods', { skip: !has || !fs.existsSync(new URL('../data/validation/us_event_county.csv', import.meta.url)) }, () => {
  const g = checks.filter(c => c.id.startsWith('us_evc_')); assert.ok(g.length >= 8, `only ${g.length} county-by-county replay checks`)
  for (const id of ['us_evc_louisiana16_fema', 'us_evc_louisiana16_nfip', 'us_evc_harvey17_fema', 'us_evc_harvey17_nfip', 'us_evc_helene24_nfip', 'us_evc_midwest19_fema']) assert.ok(get(id).rho >= .45, `${id}: rho ${get(id).rho.toFixed(2)}`)
})
test('GLO-30 finds flooded ground better than the elevation it replaced', { skip: !has || !fs.existsSync(new URL('../data/validation/dem_compare.csv', import.meta.url)) }, () => {
  const g = checks.filter(c => c.level === 'dem'); assert.ok(g.length >= 2, `only ${g.length} elevation checks`)
  for (const c of g) assert.ok(c.auc > c.old && c.auc > .65 && c.better > c.n / 2, `${c.id}: ${c.auc.toFixed(3)} against ${c.old.toFixed(3)}, better in ${c.better} of ${c.n}`)
})
test('the wettest places match the official 1-in-100-year rain', { skip: !has || !fs.existsSync(new URL('../data/validation/idf_official.csv', import.meta.url)) }, () => {
  const g = checks.filter(c => c.level === 'idf'); assert.ok(g.length >= 8, `only ${g.length} official rain checks`)
  for (const c of g.filter(c => c.kind === 'rank')) assert.ok(c.rho >= .45, `${c.id}: rho ${c.rho.toFixed(2)}`)
  for (const c of g.filter(c => c.kind !== 'rank')) assert.ok(c.model / c.official > .6 && c.model / c.official < 1.2, `${c.id}: x${(c.model / c.official).toFixed(2)}`)
})
