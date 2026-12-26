// Validation layer: runs the four flood models and checks them against government figures (data/validation/,
// built by pipeline/validate_fetch.py and validate_build.py, plus the hand-checked figures.csv).
// Writes data/validation/report.json and public/data/validation.json (for the method pages), and prints a table.
//   node scripts/validate.mjs [in uk us ca] [--years 2000]
import fs from 'node:fs'
import * as U from '../src/uk/model.js'
import * as I from '../src/model.js'

const ROOT = new URL('../', import.meta.url), V = new URL('data/validation/', ROOT)
import { pathToFileURL } from 'node:url'
const CLI = import.meta.url === pathToFileURL(process.argv[1] || '').href
const args = CLI ? process.argv.slice(2) : [], ONLY = args.filter(a => /^(in|uk|us|ca)$/.test(a))
let YEARS = +(args[args.indexOf('--years') + 1] || 3000)
const json = p => JSON.parse(fs.readFileSync(new URL(p, ROOT)))
const sum = a => a.reduce((s, x) => s + x, 0)

// ---------- small helpers ----------
export function csv(name) {
  const text = fs.readFileSync(new URL(name, V), 'utf8').replace(/\r/g, ''), rows = []
  let row = [], f = '', q = false
  for (let i = 0; i < text.length; i++) {
    const c = text[i]
    if (q) { if (c === '"' && text[i + 1] === '"') { f += '"'; i++ } else if (c === '"') q = false; else f += c }
    else if (c === '"') q = true; else if (c === ',') { row.push(f); f = '' } else if (c === '\n') { row.push(f); rows.push(row); row = []; f = '' } else f += c
  }
  if (f || row.length) { row.push(f); rows.push(row) }
  const [h, ...body] = rows
  return body.filter(r => r.length > 1).map(r => Object.fromEntries(h.map((k, j) => [k, r[j] !== '' && !isNaN(+r[j]) ? +r[j] : r[j]])))
}
const ranks = a => { const o = a.map((x, i) => [x, i]).sort((p, q) => p[0] - q[0]), r = new Array(a.length); let k = 0; while (k < o.length) { let j = k; while (j + 1 < o.length && o[j + 1][0] === o[k][0]) j++; for (let m = k; m <= j; m++) r[o[m][1]] = (k + j) / 2; k = j + 1 } return r }
const pearson = (a, b) => { const n = a.length, ma = sum(a) / n, mb = sum(b) / n; let s = 0, sa = 0, sb = 0; for (let i = 0; i < n; i++) { s += (a[i] - ma) * (b[i] - mb); sa += (a[i] - ma) ** 2; sb += (b[i] - mb) ** 2 } return s / Math.sqrt(sa * sb) }
export const spearman = (a, b) => pearson(ranks(a), ranks(b))
// the asset register's cost per kW of capacity, read from the pipeline that builds it
const capexOf = reg => { const t = fs.readFileSync(new URL('pipeline/assets_build.py', ROOT), 'utf8'), m = t.match(new RegExp(`"${reg}": dict\\(([^)]*)\\)`)); return Object.fromEntries([...m[1].matchAll(/(\w+)=(\d+)/g)].map(x => [x[1], +x[2]])) }
const fig = Object.fromEntries(csv('figures.csv').map(r => [r.id, r]))
const CPI = csv('cpi.csv'), cpiOf = cc => { const m = new Map(CPI.filter(r => r.country === cc).map(r => [r.year, r.to2024])); return y => m.get(+y) }   // World Bank CPI, factor to 2024 prices

// verdicts: a ratio within a factor of 2 agrees, within 3 is rough; a rank correlation of .6 is good, .4 fair
export const verdictRatio = (r, tight = 2, loose = 3) => r === 0 ? 'too low' : !(r > 0) ? 'no data' : (r <= tight && r >= 1 / tight) ? 'agrees' : (r <= loose && r >= 1 / loose) ? 'rough' : r > 1 ? 'too high' : 'too low'
export const verdictRank = r => r >= .6 ? 'good' : r >= .4 ? 'fair' : 'poor'
const checks = []
function check(c) {
  if (c.model != null && c.official != null && c.kind !== 'rank') c.ratio = c.model / c.official
  if (c.kind === 'range') c.verdict = c.model >= c.low && c.model <= c.high ? 'agrees' : c.model < c.low ? (c.model > c.low / 2 ? 'rough' : 'too low') : (c.model < c.high * 2 ? 'rough' : 'too high')
  else if (c.kind === 'rank') c.verdict = verdictRank(c.rho)
  else c.verdict = verdictRatio(c.ratio, c.tight, c.loose)
  checks.push(c); return c
}

// ---------- UK-style models: UK, US, Canada ----------
function ukStyle(cc, file, extra = {}) {
  const read = n => json(`public/data/${cc === 'uk' ? 'uk' : cc}/${n}.json`)
  const d = read(file), data = U.prepare(d, null), P = { ...U.TODAY, ...extra }, sim = U.simulate(data, P, { years: YEARS })
  const econ = d.name.map((_, i) => sim.econ[0][i] + sim.econ[1][i] + sim.econ[2][i])
  const resShare = i => d.vres[i] / Math.max(1e-9, d.vres[i] + d.vcom[i])
  // properties flooding at least as often as 1 in rp, from source k (the likelihood bands, log-interpolated within a band)
  const countAt = (k, i, rp, res = true, com = true) => {
    let n = 0; const L = Math.log(rp)
    for (let b = 0; b < 4; b++) { const [lo, hi] = data.bands[k][b], f = Math.min(1, Math.max(0, (L - Math.log(lo)) / (Math.log(hi) - Math.log(lo)))); n += f * ((res ? d.bR[k][b][i] : 0) + (com ? d.bC[k][b][i] : 0)) }
    return n
  }
  return { d, data, P, sim, econ, resShare, countAt, replays: read('replays') }
}

function uk() {
  const { d, data, P, econ, countAt, replays } = ukStyle('uk', 'lads'), k = cpiOf('uk'), E = d.code.map(c => c.startsWith('E'))
  // England by district: properties at >1% a year from rivers and the sea (NAO flood risk tool, EA data 2020)
  const nao = new Map(csv('uk_england_lad.csv').map(r => [r.code, r])), m = [], o = []
  d.code.forEach((c, i) => { const r = nao.get(c); if (r && r.p1 > 0) { m.push(countAt(0, i, 100) + countAt(2, i, 100)); o.push(r.p1) } })
  check({ country: 'uk', level: 'district', id: 'uk_eng_p1_total', metric: 'Properties in England at 1% or more a year from rivers and the sea', model: sum(m), official: sum(o), unit: 'properties', n: m.length, source: 'NAO flood risk tool (Environment Agency data, 2020)', note: `${m.length} of ${nao.size} districts matched by code` })
  check({ country: 'uk', level: 'district', id: 'uk_eng_p1_rank', kind: 'rank', metric: 'Ranking of English districts by properties at 1% or more from rivers and the sea', rho: spearman(m, o), n: m.length, source: 'NAO flood risk tool (Environment Agency data, 2020)' })
  // England, all likelihoods, by source (NaFRA2, 2024)
  const allIn = (k, nat) => sum(d.name.map((_, i) => nat[i] ? countAt(k, i, 1e4) : 0))
  check({ country: 'uk', level: 'national', id: 'uk_eng_rs_all', metric: 'Properties in England at any risk from rivers and the sea', model: allIn(0, E) + allIn(2, E), official: fig.uk_nafra_rs.value, unit: 'properties', source: 'Environment Agency NaFRA2 (2024)' })
  check({ country: 'uk', level: 'national', id: 'uk_eng_sw_all', metric: 'Properties in England at any risk from surface water', model: allIn(1, E), official: fig.uk_nafra_sw.value, unit: 'properties', source: 'Environment Agency NaFRA2 (2024)' })
  // Scotland by council: homes at medium likelihood (1 in 200) from rivers, the sea and surface water (SEPA NFRA 2025, summed over PVAs; banded counts at mid-points)
  const norm = s => String(s).toLowerCase().replace(/&/g, 'and').replace(/city of |council|na h-eileanan siar|comhairle nan eilean siar/g, m => m.includes('eilean') ? 'eilean siar' : '').replace(/[^a-z]/g, '')
  const sepa = new Map(csv('uk_scotland_la.csv').map(r => [norm(r.la), r])), sr = [], so = [], sw = [], swo = []
  d.name.forEach((n, i) => { if (d.nation[i] !== 'Scotland') return; const r = sepa.get(norm(n)) ?? sepa.get(norm(n.replace(/^City of /, ''))); if (!r) return
    sr.push(countAt(0, i, 200, true, false) + countAt(2, i, 200, true, false)); so.push(r.homes_f_medrisk + r.homes_c_medrisk); sw.push(countAt(1, i, 200, true, false)); swo.push(r.homes_sw_medrisk) })
  check({ country: 'uk', level: 'district', id: 'uk_sco_rs_total', metric: 'Homes in Scotland at 1 in 200 from rivers and the sea', model: sum(sr), official: sum(so), unit: 'homes', n: sr.length, calibrated: true, source: 'SEPA National Flood Risk Assessment 2025 (Potentially Vulnerable Areas only)', note: 'used to set Scotland\'s river and coast counts, so not an independent check. SEPA counts only homes inside its 452 PVAs (about 90% of the risk) and gives banded counts, taken at their mid-points' })
  check({ country: 'uk', level: 'district', id: 'uk_sco_rs_rank', kind: 'rank', metric: 'Ranking of Scottish councils by homes at 1 in 200 from rivers and the sea', rho: spearman(sr, so), n: sr.length, calibrated: true, source: 'SEPA NFRA 2025' })
  check({ country: 'uk', level: 'district', id: 'uk_sco_sw_total', metric: 'Homes in Scotland at 1 in 200 from surface water', model: sum(sw), official: sum(swo), unit: 'homes', n: sw.length, source: 'SEPA NFRA 2025 (PVAs only)' })
  check({ country: 'uk', level: 'district', id: 'uk_sco_sw_rank', kind: 'rank', metric: 'Ranking of Scottish councils by homes at 1 in 200 from surface water', rho: spearman(sw, swo), n: sw.length, source: 'SEPA NFRA 2025' })
  const W = d.nation.map(n => n === 'Wales')
  check({ country: 'uk', level: 'national', id: 'uk_wales_all', kind: 'range', metric: 'Properties in Wales at any flood risk', model: allIn(0, W) + allIn(1, W) + allIn(2, W), official: fig.uk_nrw_wales.value, low: fig.uk_nrw_wales.value, high: fig.uk_nrw_wales.high, unit: 'properties', source: 'Natural Resources Wales', note: 'model adds the three sources, so a property at risk from two counts twice' })
  // replays against Environment Agency cost studies (property only, at 2024 prices; the model loss is repair cost to today's buildings in England)
  for (const [id, f, scope] of [['summer07', 'uk_ea_2007', 'E'], ['winter14', 'uk_ea_2014', 'EW'], ['desmond15', 'uk_ea_2016', 'E'], ['ciara20', 'uk_ea_2020_total', 'E']]) {
    const ev = replays.find(e => e.id === id), r = U.stress(data, P, ev, 0), F = fig[f], c = k(F.price_year)
    const model = sum(d.code.map((cd, i) => (scope === 'E' ? cd.startsWith('E') : /^[EW]/.test(cd)) ? r.loss[i] : 0))
    check({ country: 'uk', level: 'event', id: `uk_ev_${id}`, kind: F.low ? 'range' : 'ratio', metric: `${ev.title} (${ev.year}): loss to buildings`, model, official: F.value * c, low: F.low * c || undefined, high: F.high * c || undefined, unit: 'GBP m', source: `${F.publisher}: ${F.title}, p.${F.page || '-'}`, note: F.scope })
  }
}

function us() {
  const { d, data, P, sim, econ, replays } = ukStyle('us', 'counties', { excess: 1250, takeup: 30 })
  const nat = sum(econ), ncei = csv('us_ncei_events.csv'), yrs = 45
  const fl = sum(ncei.filter(e => e.Disaster === 'Flooding').map(e => e.cost_musd_cpi)) / yrs, tc = sum(ncei.filter(e => e.Disaster === 'Tropical Cyclone').map(e => e.cost_musd_cpi)) / yrs
  check({ country: 'us', level: 'national', id: 'us_eal_ncei', kind: 'range', metric: 'Expected yearly flood loss, US', model: nat, low: fl, high: fl + tc, official: fl + tc / 2, unit: 'USD m', source: 'NOAA NCEI billion-dollar disasters 1980-2024 (CPI-adjusted)', note: `low: flood disasters only (${fl.toFixed(0)}); high: plus all tropical cyclone cost, wind included (${(fl + tc).toFixed(0)}); only events over $1bn are listed` })
  const ny = csv('us_nfip_years.csv').filter(r => r.year >= 1995 && r.year <= 2024), nfipD = sum(ny.map(r => r.damage24)) / 30
  check({ country: 'us', level: 'national', id: 'us_nfip_share', kind: 'range', metric: 'NFIP-insured flood damage as a share of modelled loss', model: nfipD / 1e6 / nat, low: .15, high: .45, unit: 'share', source: 'FEMA OpenFEMA NFIP claims 1995-2024 (building and contents damage, 2024 prices)', note: `NFIP damage ${(nfipD / 1e9).toFixed(1)}bn a year; NFIP covers about 4.7m policies, roughly a third of homes in the 1% floodplain and few outside it` })
  // counties: rank against NFIP damage (insured damage is a biased but direct record of where floods hurt)
  const nf = new Map(csv('us_nfip_county.csv').map(r => [String(r.fips).padStart(5, '0'), r])), a = [], b = []
  d.code.forEach((c, i) => { const r = nf.get(c); if (r && r.damage24 > 0 && econ[i] > 0) { a.push(econ[i]); b.push(r.damage24) } })
  check({ country: 'us', level: 'county', id: 'us_county_nfip_rank', kind: 'rank', metric: 'Ranking of counties by flood loss against NFIP claims damage', rho: spearman(a, b), n: a.length, source: 'FEMA OpenFEMA NFIP claims 1995-2024' })
  // states: rank against NOAA flood + tropical cyclone cost
  const st = csv('us_ncei_state.csv'), byS = {}; d.state.forEach((s, i) => { byS[s] = (byS[s] || 0) + econ[i] })
  const sa = [], sb = []; for (const r of st) if (byS[r.state] > 0 && r.flood_musd_yr + r.tc_musd_yr > 0) { sa.push(byS[r.state]); sb.push(r.flood_musd_yr + r.tc_musd_yr) }
  check({ country: 'us', level: 'state', id: 'us_state_ncei_rank', kind: 'rank', metric: 'Ranking of states by flood loss against NOAA flood and hurricane cost', rho: spearman(sa, sb), n: sa.length, source: 'NOAA NCEI billion-dollar disasters by state 1980-2024' })
  const sNF = {}; for (const r of nf.values()) sNF[r.state] = (sNF[r.state] || 0) + r.damage24
  const xa = [], xb = []; for (const s in byS) if (sNF[s] > 0) { xa.push(byS[s]); xb.push(sNF[s]) }
  check({ country: 'us', level: 'state', id: 'us_state_nfip_rank', kind: 'rank', metric: 'Ranking of states by flood loss against NFIP claims damage', rho: spearman(xa, xb), n: xa.length, source: 'FEMA OpenFEMA NFIP claims 1995-2024' })
  // asset values: the register's cost per kW of capacity against EIA's 2023 study (Table 1-2)
  const capex = capexOf('US')
  for (const [t, id] of [['Coal', 'us_eia_coal'], ['Gas', 'us_eia_gas'], ['Nuclear', 'us_eia_nuclear'], ['Hydro', 'us_eia_hydro'], ['Wind', 'us_eia_wind'], ['Solar', 'us_eia_solar'], ['Geothermal', 'us_eia_geothermal'], ['Storage', 'us_eia_storage']]) {
    const F = fig[id]; check({ country: 'us', level: 'asset', id: `us_capex_${t.toLowerCase()}`, metric: `Value of ${t.toLowerCase()} plants per kW of capacity`, model: capex[t], official: F.value, unit: 'USD per kW', tight: 1.5, loose: 2.5, source: `${F.publisher}: ${F.title}, p.${F.page}`, note: F.scope })
  }
  // replays: NFIP damage for the event (lower bound: insured only) and NOAA cost (upper bound: all damage, wind included for hurricanes)
  const nfe = csv('us_nfip_events.csv')
  const EV = { flood93: ['Midwest Flooding', /Midwest Flooding \(Summer 1993\)/], louisiana16: ['Mid-summer severe storms', /Louisiana Flooding \(August 2016\)/, 'LA'], harvey17: ['Hurricane Harvey', /Hurricane Harvey/],
    florence18: ['Hurricane Florence', /Hurricane Florence/], midwest19: ['March 2019 Midwest Flooding', /Missouri River and North Central Flooding/], helene24: ['Hurricane Helene', /Hurricane Helene/] }
  for (const ev of replays) {
    const [nfName, re, st1] = EV[ev.id] || []; if (!nfName) continue
    const r = U.stress(data, P, ev, 0), lo = sum(nfe.filter(x => x.event === nfName && (!st1 || x.state === st1) && Math.abs(x.year - ev.year) <= 1).map(x => x.damage24)) / 1e6
    const hi = sum(ncei.filter(x => re.test(x.Name)).map(x => x.cost_musd_cpi))
    check({ country: 'us', level: 'event', id: `us_ev_${ev.id}`, kind: 'range', metric: `${ev.title} (${ev.year}): loss to buildings`, model: r.econ, low: lo, high: hi || lo * 5, official: Math.sqrt(lo * (hi || lo * 5)), unit: 'USD m', source: 'FEMA NFIP claims (low) and NOAA NCEI cost (high), 2024 prices', note: 'NFIP damage is insured buildings only; NOAA cost counts everything, wind for hurricanes too' })
  }
  // replays, county by county (pipeline/loss_records.py): where the model puts each flood's loss (with the river crests USGS
  // gauges recorded, pipeline/replay_flow.py, and in hurricanes the storm tide, pipeline/replay_surge.py), ranked against FEMA's
  // inspected damage to homes (every home that applied, insured or not, but wind counts too) and NFIP claims damage
  // (flood only, insured homes only), over the counties with any record
  if (fs.existsSync(new URL('us_event_county.csv', V))) {
    const WHY = { flood93_nfip: 'with the river crests USGS gauges recorded, the replay now puts loss round St. Louis, where most claims were, but heavy local rain gives suburbs of Kansas City and Des Moines far more than their claims (Clay County, MO: $1.6 bn against $5 m)',
      florence18_fema: 'most damage came from storm surge up the Neuse River and round Pamlico Sound (Craven, Pamlico, Carteret); no NOAA gauge there recorded the storm, so the replay takes Beaufort\'s lower peak and misses it',
      florence18_nfip: 'most claims came from storm surge up the Neuse River and round Pamlico Sound (Craven, Pamlico, Carteret); no NOAA gauge there recorded the storm, so the replay takes Beaufort\'s lower peak and misses it',
      helene24_fema: "FEMA's figures include wind damage inland across Georgia and the Carolinas, which a flood model leaves out" }
    const ec = csv('us_event_county.csv'), idx = new Map(d.code.map((c, i) => [c, i])), pc = x => `${Math.round(x * 100)}%`
    for (const ev of replays) {
      const t = ec.filter(x => x.event === ev.id); if (!t.length) continue
      const r = U.stress(data, P, ev, 0), tot = sum(r.loss)
      if (tot < 50) continue                // too little loss to rank
      const fp = x => String(x.fips).padStart(5, '0'), rec = new Set(t.filter(x => x.fvl > 0 || x.nfip_claims > 0).map(fp))
      const inRec = sum(d.code.map((c, i) => rec.has(c) ? r.loss[i] : 0)) / tot
      const pair = k => { const a = [], b = []; for (const x of t) { const i = idx.get(fp(x)); if (i !== undefined && x[k] > 0) { a.push(r.loss[i]); b.push(x[k]) } } return [a, b] }
      for (const [k, what, src, note] of [['fvl', "FEMA's inspected damage to homes", 'FEMA OpenFEMA Housing Assistance (owners), individual assistance declarations', 'every home that applied, insured or not; wind damage counts too'],
                                          ['nfip_damage', 'NFIP flood claims damage', 'FEMA OpenFEMA NFIP claims, dates of loss during the flood', `flood only, insured homes only; ${pc(inRec)} of the modelled loss falls in counties with any record`]]) {
        const [a, b] = pair(k); if (a.length < 8) continue
        check({ country: 'us', level: 'event', id: `us_evc_${ev.id}_${k === 'fvl' ? 'fema' : 'nfip'}`, kind: 'rank', metric: `${ev.title} (${ev.year}): counties ranked by loss against ${what}`, rho: spearman(a, b), n: a.length, source: src, note: (w => w ? `${note}. ${w[0].toUpperCase()}${w.slice(1)}` : note)(WHY[`${ev.id}_${k === 'fvl' ? 'fema' : 'nfip'}`]) })
      }
    }
  }
}

function ca() {
  const { d, data, P, econ, resShare, replays } = ukStyle('ca', 'divisions', { excess: 2500, takeup: 30 }), k = cpiOf('ca')
  const res = d.name.map((_, i) => econ[i] * resShare(i)), tf = csv('ca_taskforce_province.csv')
  const byP = {}; d.state.forEach((s, i) => { byP[s] = (byP[s] || 0) + res[i] })
  check({ country: 'ca', level: 'national', id: 'ca_res_aal', metric: 'Expected yearly flood loss to homes, Canada', model: sum(res), official: fig.ca_tf_aal.value, unit: 'CAD m', source: 'Task Force on Flood Insurance and Relocation (2022), p.42', note: 'Task Force: mean of six commercial model estimates, structure and contents, 2020 data' })
  const pa = tf.map(r => byP[r.prov] || 0), pb = tf.map(r => r.aal_m)
  check({ country: 'ca', level: 'province', id: 'ca_prov_rank', kind: 'rank', metric: 'Ranking of provinces by loss to homes against the Task Force', rho: spearman(pa, pb), n: pa.length, source: 'Task Force (2022), Table 1' })
  for (const r of tf) check({ country: 'ca', level: 'province', id: `ca_prov_${r.prov}`, metric: `Expected yearly flood loss to homes, ${r.prov}`, model: byP[r.prov] || 0, official: r.aal_m, unit: 'CAD m', source: 'Task Force (2022), Table 1, p.42' })
  // flood extents: share of a city's buildings in the official 1-in-100 floodplain, against Aqueduct's ~1 km map that the
  // divisions otherwise use (the model now takes the official share: calibrated)
  for (const c of d.cityfp || []) check({ country: 'ca', level: 'city', id: `ca_fp_${c.city}`, metric: `${c.city}: share of buildings in the 1-in-100 river floodplain, Aqueduct against the official map`, model: c.aqueduct * 100, official: c.official * 100, unit: '%', calibrated: true, source: c.source, note: 'the model now uses the official share in this division' })
  const capex = capexOf('CA'), sc = fig.ca_site_c
  check({ country: 'ca', level: 'asset', id: 'ca_capex_hydro', metric: 'Value of hydro plants per kW of capacity', model: capex.Hydro * 1.37, official: sc.value, unit: 'CAD per kW', source: `${sc.publisher}: ${sc.title}`, note: 'the register values plants at a global overnight cost; recent Canadian dams cost several times more per kW, but most of that is dam and civil works that floods rarely damage' })
  // replays against the Canadian Disaster Database (2024 dollars)
  const cdd = csv('ca_cdd_floods.csv'), EV = { saguenay96: 580, alberta13: 1056, toronto13: 1052, bc21: 1555 }
  for (const ev of replays) {
    const id = EV[ev.id]; if (!id) continue
    const row = cdd.find(r => r.EVENT_ID === id), r = U.stress(data, P, ev, 0), tot = row.total_cost24 / 1e6, ins = row.insurance_payments24 / 1e6
    check({ country: 'ca', level: 'event', id: `ca_ev_${ev.id}`, kind: tot > 0 ? 'ratio' : 'range', metric: `${ev.title} (${ev.year}): loss to buildings`, model: r.econ, official: tot > 0 ? tot : ins, low: tot > 0 ? undefined : ins, high: tot > 0 ? undefined : ins * 6, unit: 'CAD m', source: `Canadian Disaster Database, event ${id}`, note: tot > 0 ? 'total cost (all public, private and insured costs)' : 'only the insured cost is recorded: total damage is a few times larger' })
  }
}

// ---------- India ----------
const IN_MERGE = { Uttarakhand: 'Uttar Pradesh', Jharkhand: 'Bihar', Chhattisgarh: 'Madhya Pradesh', Telangana: 'Andhra Pradesh', Ladakh: 'Jammu and Kashmir', 'Dadra and Nagar Haveli and Daman and Diu': 'Daman and Diu', 'Dadra and Nagar Haveli': 'Daman and Diu' }
function india() {
  const data = I.prepare(json('public/data/districts.json'), json('public/data/ocean.json'), json('public/data/stochastic.json')), d = data.d
  const sim = I.simulate(data, I.TODAY, { years: YEARS }), flood = d.name.map((_, i) => sim.econ[0][i] + sim.econ[2][i]), unit = s => IN_MERGE[s] || s
  const byS = {}; d.state.forEach((s, i) => { byS[unit(s)] = (byS[unit(s)] || 0) + flood[i] })
  // CWC: 1985-2016 average at 2024 prices; states carved out in 2000 and 2014 are merged back into their parents
  const cwc = csv('in_cwc_state_year.csv').filter(r => r.year >= 1985 && r.year <= 2016 && r.total_cr24 >= 0), byC = {}
  for (const r of cwc) byC[unit(r.state)] = (byC[unit(r.state)] || 0) + r.total_cr24 / 32
  const keys = Object.keys(byC).filter(s => byS[s] > 0 && byC[s] > 0), a = keys.map(s => byS[s]), b = keys.map(s => byC[s])
  check({ country: 'in', level: 'national', id: 'in_cwc_total', kind: 'range', metric: 'Expected yearly flood and surge loss, India', model: sum(flood), official: sum(Object.values(byC)), low: sum(Object.values(byC)), high: sum(Object.values(byC)) * 6, unit: 'INR crore', source: 'Central Water Commission state-wise flood damage 1985-2016, at 2024 prices', note: 'CWC records damage to crops, houses and public utilities reported by states; it is known to undercount private property, so the model should sit above it' })
  check({ country: 'in', level: 'state', id: 'in_cwc_rank', kind: 'rank', metric: 'Ranking of states by flood loss against CWC damage records', rho: spearman(a, b), n: keys.length, source: 'Central Water Commission 1985-2016' })
  const top = keys.map((s, j) => [s, a[j] / sum(a), b[j] / sum(b)]).sort((x, y) => y[2] - x[2]).slice(0, 8)
  for (const [s, m, o] of top) check({ country: 'in', level: 'state', id: `in_share_${s.replace(/\W/g, '')}`, metric: `${s}: share of India's flood loss`, model: m * 100, official: o * 100, unit: '%', source: 'Central Water Commission 1985-2016' })
  // events
  const reps = json('public/data/replays.json'), k = cpiOf('in')
  const cwcAt = (s, y) => cwc.find(r => r.state === s && r.year === y)?.total_cr24
  const EV = { kerala18: [fig.in_kerala18.value * k(2018), 'Kerala PDNA 2018: damage and losses, p.14'], chennai15: [cwcAt('Tamil Nadu', 2015), 'CWC: Tamil Nadu damage in 2015'],
    mumbai05: [cwcAt('Maharashtra', 2005), 'CWC: Maharashtra damage in 2005'] }   // cyclone replays are left out: CWC flood damage leaves out wind
  for (const [id, [off, src]] of Object.entries(EV)) {
    const ev = reps.find(e => e.id === id); if (!ev || !(off > 0)) continue
    check({ country: 'in', level: 'event', id: `in_ev_${id}`, metric: `${ev.title || id} (${ev.year || ''}): economic loss`, model: I.replay(data, I.TODAY, ev).econ, official: off, unit: 'INR crore', loose: 4, source: src + ', at 2024 prices', note: 'model: today\'s exposure, all lines; CWC is what the state reported' })
  }
}

const RUN = { uk, us, ca, in: india }
// Run the checks for some countries; returns every check made. Used by the command line below and by tests/validation.test.js.
// ---------- satellite: did past floods reach where the model's flood maps say? (pipeline/sat_floods.py) ----------
export const verdictSkill = a => a >= .75 ? 'good' : a >= .65 ? 'fair' : 'poor'
function satellite(cc) {
  if (!fs.existsSync(new URL('sat_extent.csv', V))) return
  const pc = x => `${Math.round(x * 100)}%`
  const rs = csv('sat_extent.csv').filter(r => r.country === cc), done = new Set()
  for (const r of [...rs.filter(r => r.status === 'scored'), ...rs.filter(r => r.status !== 'scored')]) {
    if (r.status !== 'scored') { if (done.has(r.event)) continue; done.add(r.event) }
    const base = { country: cc, level: 'satellite', id: `sat_${r.event}_${(r.map || 'none').toLowerCase()}`, metric: r.status === 'scored' ? `${r.place}, ${r.date}: ${r.map} flood zones against water seen by Sentinel-1` : `${r.place}${r.date ? `, ${r.date}` : ''}`, source: 'Copernicus Sentinel-1 radar (Microsoft Planetary Computer); Overture buildings', event: r.event }
    if (r.status !== 'scored') { check({ ...base, kind: 'skill', unscored: true, verdict: 'no data', note: r.status === 'too little water seen' ? `not scored: too little open water seen (${(+r.water_share * 100).toFixed(2)}% of land), because it had drained or lay in streets or under trees, which radar misses` : `not scored: ${r.status}`, source: 'Sentinel-1' }); continue }
    const c = { ...base, kind: 'skill', auc: +r.auc, hit100: +r.hit100, hit1000: +r.hit1000, zone100: +r.zone100, lift: +r.lift, water: +r.water_share, near: +r.near_water, bldHit: +r.bld_hit1000,
      note: `${pc(+r.hit100)} of the water seen fell in the map's 1-in-100 zone, which covers ${pc(+r.zone100)} of the land; ${(+r.near_water).toLocaleString('en')} buildings within 160 m of the water, ${pc(+r.bld_hit1000)} of them inside the 1-in-1,000 zone` }
    c.verdict = verdictSkill(c.auc); checks.push(c)
  }
}

// Rain the replays use (NASA POWER, one ~50 km cell per district) against NOAA rain gauges and GPM IMERG satellite rain
// (pipeline/sat_rain.py). Scored against the gauges: within a third agrees, within a factor of 2 is rough. Events before
// 1998, or with fewer than 5 gauges that caught 25 mm, are listed with the satellite figures but not scored.
function rain(cc) {
  if (!fs.existsSync(new URL('sat_rain.csv', V))) return
  for (const r of csv('sat_rain.csv').filter(r => r.country === cc)) {
    const base = { country: cc, level: 'rain', id: `rain_${r.event}`, kind: 'rain', event: r.event, metric: `${r.title}, ${r.start.slice(0, 4)}: wettest 5 days`, source: 'NOAA GHCN-Daily rain gauges; NASA GPM IMERG Final V07 (satellite, gauge-calibrated)' }
    if (r.status !== 'scored') { check({ ...base, unscored: true, verdict: 'no data', note: `not scored: ${r.status}`, source: 'NASA POWER against GPM IMERG' }); continue }
    const sat = `in the wettest ${r.focus} districts the model has ${Math.round(r.model_peak5)} mm and the satellite ${Math.round(r.sat_peak5)} mm (×${(+r.ratio).toFixed(2)}); it puts the rain in the same places with a rank correlation of ${(+r.rho).toFixed(2)}; the satellite's wettest district, ${r.sat_max_place}, had ${Math.round(r.sat_max)} mm, the model ${Math.round(r.model_at_sat_max)} mm`
    const c = { ...base, model_peak5: +r.model_peak5, sat_peak5: +r.sat_peak5, satRatio: +r.ratio, rho: +r.rho, gauges: +r.gauges || 0 }
    if (!(c.gauges >= 5)) { check({ ...c, unscored: true, verdict: 'no data', note: `not scored: ${c.gauges ? `only ${c.gauges}` : 'no'} gauge${c.gauges === 1 ? '' : 's'} with a full record that caught 25 mm; ${sat}` }); continue }
    Object.assign(c, { gauge: +r.gauge_peak5, ratio: +r.model_vs_gauge, satGauge: +r.sat_vs_gauge, note: `at ${c.gauges} gauges that caught at least 25 mm (median ${Math.round(r.gauge_peak5)} mm), the satellite read ×${(+r.sat_vs_gauge).toFixed(2)}; ${sat}` })
    c.verdict = verdictRatio(c.ratio, 4 / 3, 2); checks.push(c)
  }
}

// The model's rain record (NASA POWER, 1998-2024 part) against 27 years of GPM IMERG satellite rain over each district
// (pipeline/rain_compare.py): median over districts of the average year and of the 1-in-100 1- and 5-day rain, and
// whether the wettest districts are the same. IMERG reads somewhat high against gauges in Britain, so this is a second view.
function climateRain(cc) {
  if (!fs.existsSync(new URL('rain_hist.csv', V))) return
  const t = csv('rain_hist.csv').filter(r => r.country === cc); if (!t.length) return
  const med = a => { const s = [...a].sort((x, y) => x - y); return s[s.length >> 1] }
  const area = { in: 'districts', uk: 'districts', us: 'counties', ca: 'census divisions' }[cc], n = t.length
  const src = `NASA GPM IMERG Final V07, 1998-2024, averaged over each of the ${area}; the model: NASA POWER, same years`
  for (const [k, what, unit] of [['mean', 'Average yearly rain', 'mm a year'], ['r5_100', '1-in-100-year 5-day rain', 'mm'], ['r1_100', '1-in-100-year 1-day rain', 'mm']]) {
    const ratio = med(t.map(r => r[`${k}_power`] / r[`${k}_sat`]))
    check({ country: cc, level: 'climate', id: `clim_${cc}_${k}`, metric: `${what}, median of ${n.toLocaleString('en')} ${area}`, model: med(t.map(r => r[`${k}_power`])), official: med(t.map(r => r[`${k}_sat`])), unit, source: src,
      tight: 4 / 3, loose: 2, note: `one by one the model has ×${ratio.toFixed(2)} of the satellite's figure (median)` })
  }
  check({ country: cc, level: 'climate', id: `clim_${cc}_rank`, kind: 'rank', metric: `Wettest ${area}: 1-in-100-year 5-day rain, ranked`, rho: spearman(t.map(r => r.r5_100_power), t.map(r => r.r5_100_sat)), n, source: src })
}

// The model's 1-in-100-year rain (its GEV fits g1 and g5) against official design rainfall (pipeline/idf_official.py):
// NOAA Atlas 14 averaged over each US county, ECCC 1-30 day IDF stations in each Canadian division. The official figures
// are point rain in any 24 hours or 5 days; they are scaled to fixed days over a ~50 km cell first, so 1 means agreement.
const IDF_SRC = {
  us: 'NOAA Atlas 14 (NWS Hydrometeorological Design Studies Center), annual maximum series, averaged over each county; Washington and Oregon have no Atlas 14 volume',
  ca: 'Environment and Climate Change Canada, 1- to 30-day rainfall frequency (2025 release, stations with 15 years or more), Open Government Licence - Canada',
  uk: 'Met Office HadUK-Grid v1.3.2, 5 km daily rainfall from the UK gauge network, through CEDA (Open Government Licence), averaged over each district and fitted as the model is',
  in: 'India Meteorological Department, 0.25° daily gridded rainfall (Pai et al. 2014), averaged over each district and fitted as the model is; internal check, only this summary is published',
}
const IDF_ADJ = { in: 'both are fixed days over an area, so no adjustment', uk: 'both are fixed days over an area, so no adjustment' }
function officialRain(cc) {
  if (!fs.existsSync(new URL('idf_official.csv', V))) return
  const t = csv('idf_official.csv').filter(r => r.country === cc); if (!t.length) return
  const med = a => { const s = [...a].sort((x, y) => x - y); return s[s.length >> 1] }
  const area = { in: 'districts', uk: 'districts', us: 'counties', ca: 'census divisions' }[cc], n = t.length
  const adj = 'official point figures scaled to fixed days (÷1.13 for a day, ÷1.02 for 5) and to a ~50 km cell (×0.88, ×0.95)'
  for (const [k, what] of [['r5_100', '1-in-100-year 5-day rain'], ['r1_100', '1-in-100-year 1-day rain']]) {
    if (!t.some(r => r[`model_${k}`] !== '' && Number.isFinite(+r[`model_${k}`]))) continue
    const ratio = med(t.map(r => r[`model_${k}`] / r[`official_${k}`]))
    check({ country: cc, level: 'idf', id: `idf_${cc}_${k}`, metric: `${what}, median of ${n.toLocaleString('en')} ${area}`, model: med(t.map(r => +r[`model_${k}`])), official: med(t.map(r => +r[`official_${k}`])), unit: 'mm', source: IDF_SRC[cc],
      tight: 4 / 3, loose: 2, note: `one by one the model has ×${ratio.toFixed(2)} of the official figure (median); ${IDF_ADJ[cc] ?? adj}` })
  }
  check({ country: cc, level: 'idf', id: `idf_${cc}_rank`, kind: 'rank', metric: `Wettest ${area}: 1-in-100-year 5-day rain, ranked against the official figures`, rho: spearman(t.map(r => +r.model_r5_100), t.map(r => +r.official_r5_100)), n, source: IDF_SRC[cc] })
}

// Elevation behind the city flood maps (pipeline/dem_compare.py): in each of the 12 largest floods Copernicus GFM saw,
// how well height above the lowest ground within ~1 km tells flooded ground from dry land, with Copernicus GLO-30 (now
// used for the city maps) and the Terrain Tiles it replaced.
const DEM_OLD = { in: 'SRTM', ca: 'CDEM' }
function elevation(cc) {
  if (!fs.existsSync(new URL('dem_compare.csv', V))) return
  const t = csv('dem_compare.csv').filter(r => r.country === cc && r.auc_rel1_glo !== '' && r.auc_rel1_tt !== ''); if (!t.length) return
  const mean = k => t.reduce((s, r) => s + +r[k], 0) / t.length, better = t.filter(r => +r.auc_rel1_glo > +r.auc_rel1_tt).length
  const c = { country: cc, level: 'dem', kind: 'dem', id: `dem_${cc}`, metric: `Elevation for the city flood maps: flooded ground against dry land in the ${t.length} largest floods seen from space, 2021-2024`,
    source: 'Copernicus GLO-30 (AWS Open Data); Terrain Tiles; Copernicus Global Flood Monitoring', auc: mean('auc_rel1_glo'), old: mean('auc_rel1_tt'), n: t.length, better,
    note: `height above the lowest ground within ~1 km; GLO-30 did better in ${better} of ${t.length} floods than the Terrain Tiles (${DEM_OLD[cc]}) it replaced${cc === 'ca' ? '; most of these floods are in the north, while the city maps are in the south, where the old Canadian data was already ~20 m' : ''}` }
  c.verdict = verdictSkill(c.auc); checks.push(c)
}

// Flood maps against every flood Copernicus Global Flood Monitoring saw, 2021-2024 (pipeline/gfm_floods.py): points over
// the flooded ground (wet spells only) and over all land; AUC judged as in the Sentinel-1 check.
const GFM_NOTE = {
  ca: 'Weak test: two thirds of the water seen is in the James Bay lowlands of northern Quebec in June 2021, mostly wetland and thawing ground rather than river floods, and spring snowmelt floods are left out because radar reads wet snow as water',
  uk: 'Some spring water on bare arable fields in the Fens and Norfolk (April to June) still gets through the wet-spell filter',
  us: "Points outside FEMA's hazard zones count as never flooding; the public layer cannot tell minimal-risk land from land FEMA has not mapped",
}
function gfm(cc) {
  if (!fs.existsSync(new URL('gfm_floods.csv', V))) return
  const pc = x => `${Math.round(x * 100)}%`
  for (const r of csv('gfm_floods.csv').filter(r => r.country === cc)) {
    const c = { country: cc, level: 'gfm', kind: 'gfm', id: `gfm_${cc}_${r.map.toLowerCase().replace(/[^a-z]+/g, '_').replace(/_$/, '')}`, metric: `${r.map}: flood zones against ${Number(r.episodes).toLocaleString('en')} flood episodes, 2021-2024`,
      source: 'Copernicus Global Flood Monitoring (Sentinel-1), through EODC; generated using Copernicus Emergency Management Service information (2021-2024)',
      auc: +r.auc, hit100: +r.hit100, hit1000: +r.hit1000, zone100: +r.zone100, lift: +r.lift, episodes: +r.episodes, km2: +r.flooded_km2, n: +r.n_pos,
      note: `${pc(+r.hit100)} of the flooded ground (${(+r.n_pos).toLocaleString('en')} points) fell in the map's 1-in-100 zone, which covers ${pc(+r.zone100)} of the land (${(+r.n_neg).toLocaleString('en')} points); ${pc(+r.hit1000)} in the 1-in-1,000 zone${GFM_NOTE[cc] ? `. ${GFM_NOTE[cc]}` : ''}` }
    c.verdict = verdictSkill(c.auc); checks.push(c)
  }
}

export function runChecks(countries = ['in', 'uk', 'us', 'ca'], years = YEARS, log = () => {}) {
  YEARS = years; checks.length = 0
  for (const cc of countries) { const t = Date.now(); RUN[cc](); satellite(cc); gfm(cc); rain(cc); climateRain(cc); officialRain(cc); elevation(cc); log(`${cc} done in ${((Date.now() - t) / 1e3).toFixed(0)} s`) }
  return checks.slice()
}

if (CLI) {
  runChecks(ONLY.length ? ONLY : undefined, YEARS, console.error)
  const fmt = x => x == null || Number.isNaN(x) ? '' : Math.abs(x) >= 100 ? Math.round(x).toLocaleString('en') : (+x).toPrecision(3)
  for (const c of checks) console.log([c.country, c.level.padEnd(8), (c.calibrated ? 'calib.' : c.verdict).padEnd(8), c.kind === 'rank' ? `rho ${c.rho.toFixed(2)} n=${c.n}` : c.kind === 'dem' ? `AUC ${c.auc.toFixed(3)} with GLO-30, ${c.old.toFixed(3)} before, better in ${c.better} of ${c.n}` : c.kind === 'gfm' ? `AUC ${c.auc.toFixed(2)}, ${Math.round(c.hit100 * 100)}% of flooded ground in the 1-in-100 zone (${Math.round(c.zone100 * 100)}% of land)` : c.kind === 'rain' ? (c.unscored ? `satellite x${c.satRatio?.toFixed(2) ?? '-'}; ${c.note.slice(0, 60)}` : `x${c.ratio.toFixed(2)} of ${c.gauges} gauges, satellite x${c.satGauge.toFixed(2)} of gauges, x${c.satRatio.toFixed(2)} model/satellite, rho ${c.rho.toFixed(2)}`) : c.kind === 'skill' ? (c.unscored ? c.note : `AUC ${c.auc.toFixed(2)}, ${Math.round(c.hit100 * 100)}% of seen water in the 1-in-100 zone`) : `model ${fmt(c.model)} vs ${c.kind === 'range' ? `${fmt(c.low)}-${fmt(c.high)}` : fmt(c.official)} ${c.unit}${c.ratio ? ` (x${c.ratio.toFixed(2)})` : ''}`, c.metric].join(' | '))
  const tally = checks.filter(c => !c.calibrated && !c.unscored).reduce((t, c) => (t[c.verdict] = (t[c.verdict] || 0) + 1, t), {})
  console.log(tally)
  const out = { generated: new Date().toISOString().slice(0, 10), years: YEARS, checks, tally }
  if (!ONLY.length) { fs.writeFileSync(new URL('report.json', V), JSON.stringify(out, null, 1)); fs.writeFileSync(new URL('public/data/validation.json', ROOT), JSON.stringify(out)) }
}
