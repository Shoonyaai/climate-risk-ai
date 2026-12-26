import { validationShell, fillValidation } from '../validation.js'
import { Stage, assess } from '../stage.js'
import { cellDepth } from '../model.js'
import * as M from '../uk/model.js'
import * as K from '../risk.js'
import { esc, sum, pct, signed } from '../format.js'
import { PERIL, TODAY, SCEN, bars, pairs, line, legend, showTip, hideTip } from '../charts.js'
import { methodHtml } from './method.js'
import { assetView } from '../assetview.js'
import { DESIGN, DESIGN_NOTE } from '../assets.js'

const SUB = ['River', 'Surface water and unmapped', 'Coastal'], ZONE = { A: '1% zone (A)', V: '1% coastal high hazard (V)', X2: '0.2% zone', XL: 'Behind a levee', D: 'Undetermined (D)' }
const HAS_ASSETS = true, AV_OK = () => HAS_ASSETS
// Expected yearly loss to homes only, for comparison with First Street's figure for single-family homes
const resLoss = s => { let t = 0; for (let k = 0; k < 3; k++) for (let i = 0; i < s.econ[k].length; i++) t += s.econ[k][i] * d.vres[i] / Math.max(1e-9, d.vres[i] + d.vcom[i]); return t }
const $ = id => document.getElementById(id), base = new URL('./', document.baseURI).href
const GB = (x, n = 0) => Number(x).toLocaleString('en-US', { maximumFractionDigits: n, minimumFractionDigits: n })
// Money in US$ million
export const gbp = x => !(x > 1e-7) ? '$0' : x >= 1000 ? `$${GB(x / 1000, x >= 1e4 ? 1 : 2)}bn` : x >= 1 ? `$${GB(x, x < 10 ? 1 : 0)}m` : `$${GB(x * 1000, x * 1000 < 10 ? 1 : 0)}k`
const shortG = x => x >= 1000 ? `${GB(x / 1000, 1)}bn` : `${GB(x)}m`
const num = GB
const RAMP = ['#3a2c6b', '#5b2d86', '#8a2f8c', '#bb3c83', '#e65a72', '#fb8b62', '#ffc98a'], GRADE_C = [RAMP[0], RAMP[2], RAMP[3], RAMP[4], RAMP[6]]
const LAD_CUTS = [.001, .003, .007, .015], ASSET_CUTS = [.001, .01, .05, .2]   // expected yearly loss, % of value
// US settings: deductibles nearer the NFIP's, a third of at-risk homes with flood cover, fewer simulated years (3,108 counties)
const US = { excess: 1250, takeup: 30 }, DEF = { ...M.DEFAULTS, ...US }, TODAY0 = { ...DEF, year: 2025 }, YEARS = 1500
const GEO = { lon0: -125.2, lon1: -66.6, lat0: 24.2, lat1: 49.6, kx: .8, cx: -95.9, cz: 37.6, s: .82, ex: 1.2e-4, prefix: 'us/', images: ['bluemarble'], cam: [[0, 36, 17], [0, 0, 1.2]], depth: cellDepth, damage: M.damage, demOffset: 5, maxCol: 3.2, colW: .09 }
const state = { p: { ...DEF }, metric: 'ratio', image: '', layers: { columns: true, rivers: true, assets: false }, sel: -1, asset: -1, city: 'New York', rp: 100, source: 'both', defended: true, record: false, event: 'summer07', sev: 0, stressClimate: false, filter: 'all', acls: -1, adist: -1, aid: -1 }
let d, data, port, cities, events, AV, stage, base0, sim, sim0, fin, fin0, S, S0, view = 'map', twin, grid = null, measures = null, values = []

// ---------- worker ----------
const worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' }); worker.postMessage({ base })
let seq = 0; const waiting = new Map()
worker.onmessage = ({ data: m }) => { const w = waiting.get(m.id); waiting.delete(m.id); m.error ? w[1](new Error(m.error)) : w[0](m.sim) }
const run = (p, opt = { years: YEARS }) => new Promise((ok, no) => { waiting.set(++seq, [ok, no]); worker.postMessage({ id: seq, p, opt }) })
const adapted = p => p.defences || p.suds || p.resist || p.resil
let running = false, queued = false
async function simulate() {
  if (running) { queued = true; return }
  running = true; document.body.classList.add('busy')
  try { do { queued = false; const p = { ...state.p }; sim = await run(p); sim0 = adapted(p) ? await run({ ...p, defences: 0, suds: 0, resist: 0, resil: 0 }) : null } while (queued) } finally { running = false; document.body.classList.remove('busy') }
  fin = M.finance(sim, state.p, base0); S = M.setup(data, state.p); render(); if (view === 'dashboard') background()
}
let timer; const change = () => { save(); grid = measures = null; clearTimeout(timer); timer = setTimeout(simulate, 160); if (view === 'cities') render() }
const save = () => { try { localStorage.setItem('us-flood-risk', JSON.stringify(state)) } catch {} }

// ---------- map metrics ----------
const tot = (s, i) => s.econ[0][i] + s.econ[1][i] + s.econ[2][i], cl = (s, i) => s.gross[0][i] + s.gross[1][i] + s.gross[2][i]
const ratio = (s, i) => tot(s, i) / s.value[i] * 100
let risk100 = null
const METRICS = {
  ratio: ['Expected yearly loss, per $1m of buildings', i => ratio(sim, i) * 1e4, x => `$${num(x)}`],
  aal: ['Expected yearly loss, $m', i => tot(sim, i), x => num(x, x < 10 ? 1 : 0)],
  rating: ['Risk rating, A (very low) to E (very high)', i => K.grade(ratio(sim, i), LAD_CUTS), x => K.GRADES[x] ?? ''],
  change: ['Change in yearly loss from today, %', i => (tot(sim, i) / Math.max(1e-6, tot(base0, i)) - 1) * 100, x => num(x)],
  river: ['River flooding, expected yearly loss, $m', i => sim.econ[0][i], x => num(x, 1)],
  surface: ['Surface water and unmapped flooding, expected yearly loss, $m', i => sim.econ[1][i], x => num(x, 1)],
  coast: ['Coastal flooding, expected yearly loss, $m', i => sim.econ[2][i], x => num(x, 1)],
  risk: ['Buildings with a 1% or higher chance of flooding a year', i => risk100[3][i], x => num(x)],
  nri: ['FEMA National Risk Index, flood loss a year, $m', i => d.nri[i], x => num(x, x < 10 ? 1 : 0)],
  p100: ['1-in-100-year loss, $m', i => sim.p100[i], x => num(x)],
  rain: ['1-in-100-year 5-day rain, mm', i => M.level(d.g5[i], 100) * (1 + sim.climate.rx5[i] / 100), x => num(x)],
  slr: ['Sea level rise from today, cm', i => sim.climate.slr[i] * 100, x => num(x)],
}
function classes(v) { const s = [...v].filter(x => x > 0).sort((a, b) => a - b); if (s.length < 7) return [1, 2, 3, 4, 5, 6]; const r2 = x => { if (!x) return 0; const m = 10 ** (Math.floor(Math.log10(Math.abs(x))) - 1); return Math.round(x / m) * m }; return [1, 2, 3, 4, 5, 6].map(k => r2(K.quantile(s, k / 7))) }
const key = (title, b, f, note = '') => `<div class="key"><b>${esc(title)}</b><div>${RAMP.map(c => `<i style="background:${c}"></i>`).join('')}</div><div>${RAMP.map((_, i) => `<span>${i ? f(b[i - 1]) : ''}</span>`).join('')}</div>${note ? `<small>${note}</small>` : ''}</div>`
const gradeKey = (cuts, title, note = '') => `<div class="key"><b>${title}</b><div>${GRADE_C.map(c => `<i style="background:${c}"></i>`).join('')}</div><div>${K.GRADES.map((g, k) => `<span>${g} ${k ? `≥${cuts[k - 1]}%` : `<${cuts[0]}%`}</span>`).join('')}</div>${note ? `<small>${note}</small>` : ''}</div>`
const badge = g => `<b style="background:${GRADE_C[g]};color:${g > 3 ? '#04121f' : '#fff'}">${K.GRADES[g]}</b>`
function paintMap() {
  risk100 = M.atRisk(data, S, 100)
  const [title, fn, f] = METRICS[state.metric]; values = d.name.map((_, i) => fn(i))
  const pf = view === 'portfolio'
  if (pf) stage.paint(values.map(() => '#1a2740')); else if (state.metric === 'rating') stage.paint(values.map(g => GRADE_C[g])); else { const b = classes(values); stage.paint(values.map(x => RAMP[b.filter(t => x >= t).length])); paintMap.b = b }
  stage.imagery(pf ? '' : state.image); stage.track(null); stage.columns(state.layers.columns && !pf ? d.name.map((_, i) => tot(sim, i)) : null, Math.max(...d.name.map((_, i) => tot(base0, i))) * 1.4)
  stage.rivers.visible = state.layers.rivers; stage.select(state.sel)
  const show = state.layers.assets || view === 'portfolio'; stage.sensors(port.a, show ? port.a.map((a, k) => GRADE_C[assetGrade(k)]) : null, pf ? 7 : 5)
  const note = [state.layers.columns && 'Column height: expected yearly loss in dollars', show && 'Dots: sample buildings, coloured by rating'].filter(Boolean).join('. ')
  $('foot').innerHTML = view === 'portfolio' ? gradeKey(ASSET_CUTS, 'Building rating: expected yearly loss as a share of value', 'Each dot is one building in the sample portfolio') : state.image ? `<div class="key"><b>NASA Blue Marble, true colour</b>${note ? `<small>${note}</small>` : ''}</div>` : state.metric === 'rating' ? gradeKey(LAD_CUTS, 'District rating: expected yearly loss as a share of building value', note) : key(title, paintMap.b, f, note)
}
const assetGrade = k => K.grade(sim.aal[k] / (port.a[k][5] / 1000) * 100, ASSET_CUTS)

// ---------- left panel ----------
const range = (k, label, min, max, step, f) => `<label class="range"><span>${label}<b data-v="${k}">${f(state.p[k])}</b></span><input id="p-${k}" type="range" min="${min}" max="${max}" step="${step}" value="${state.p[k]}" data-p="${k}"></label>`
const F = { year: x => x, defences: x => `+${pct(x)}`, suds: x => `+${pct(x)}`, resist: x => pct(x), resil: x => pct(x), growth: x => `${pct(x, 1)} a year`, takeup: x => pct(x), excess: x => `$${num(x)}`, xlAttach: x => `1 in ${x} years`, xlExhaust: x => `1 in ${x} years`, expense: x => pct(x), capital: x => pct(x) }
const PRE = { today: ['Today', { ...TODAY0 }], mid: ['2050, middle path', { ssp: 1, year: 2050 }], high: ['2080, very high', { ssp: 3, year: 2080 }], adapt: ['2050, adapted', { ssp: 1, year: 2050, defences: 50, suds: 50, resist: 40, resil: 30 }] }
const scenario = (presets = true) => `${presets ? `<h2>Scenario</h2><div class="seg two">${Object.entries(PRE).map(([k, [n]]) => `<button type="button" data-pre="${k}">${n}</button>`).join('')}</div>` : ''}
<h3>Emissions pathway</h3><div class="seg two">${M.SSPS.map(([n, t], i) => `<button type="button" data-set="ssp" data-val="${i}" aria-pressed="${state.p.ssp === i}">${n}<small>${t}</small></button>`).join('')}</div>${range('year', 'Year', 2025, 2090, 5, F.year)}
<h3>Climate model range</h3><div class="seg three">${['Low', 'Median', 'High'].map((n, i) => `<button type="button" data-set="spread" data-val="${i}" aria-pressed="${state.p.spread === i}">${n}</button>`).join('')}</div>`
const levers = () => `<details open><summary>Adaptation</summary>${range('defences', 'Stronger river and sea defences', 0, 100, 5, F.defences)}${range('suds', 'More drainage capacity', 0, 100, 5, F.suds)}${range('resist', 'At-risk homes with flood barriers', 0, 100, 5, F.resist)}${range('resil', 'At-risk homes refitted to recover', 0, 100, 5, F.resil)}<p class="note">Defences: +100% means three times the return period levees and seawalls hold back today. Flood barriers keep out water up to 0.6 m. Refits cut damage by 40%.</p></details>`
const terms = () => `<details><summary>Insurance terms</summary>${range('takeup', 'Homes with flood cover', 5, 100, 1, F.takeup)}${range('excess', 'Deductible per home claim', 0, 10000, 250, F.excess)}${range('xlAttach', 'Reinsurance starts at', 2, 50, 1, F.xlAttach)}${range('xlExhaust', 'Reinsurance runs out at', 60, 500, 10, F.xlExhaust)}${range('expense', 'Expenses, share of premium', 5, 45, 1, F.expense)}${range('capital', 'Cost of capital', 2, 20, 1, F.capital)}<p class="note">Reinsurance pays per flood event between two return periods of today's biggest event in a year. Commercial deductibles are ten times the home deductible.</p></details>
<details><summary>Exposure</summary>${range('growth', 'Real growth in rebuild cost', 0, 5, .5, F.growth)}</details>`
function left() {
  const keep = $('left').scrollTop, L = $('left')
  if (view === 'cities') L.innerHTML = `<h2>City</h2><div class="seg two">${cities.map(c => `<button type="button" data-city="${c.n}" aria-pressed="${c.n === state.city}">${c.n}</button>`).join('')}</div>
<h3>Flood size</h3><div class="seg many">${[2, 5, 10, 25, 50, 100, 200, 1000].map(r => `<button type="button" data-rp="${r}" aria-pressed="${r === state.rp}" aria-label="1 in ${r} years">${r}</button>`).join('')}</div><p class="note">Return period in years. 100 means a 1% chance each year.</p>
<h3>Water from</h3><div class="seg three">${[['rain', 'River, rain'], ['sea', 'Sea'], ['both', 'Both']].map(([k, n]) => `<button type="button" data-src="${k}" aria-pressed="${k === state.source}" ${k !== 'rain' && city().kind === 'river' ? 'disabled' : ''}>${n}</button>`).join('')}</div>
<h3>Defences</h3><div class="seg two">${[[true, 'In place'], [false, 'Ignored']].map(([v, n]) => `<button type="button" data-def="${v}" aria-pressed="${state.defended === v}">${n}</button>`).join('')}</div><p class="note">Ignored shows the flood zone without levees or seawalls.</p>` + scenario(false) + levers()
  else if (view === 'stress') L.innerHTML = `<h2>Stress tests</h2><p class="note">Real rain patterns from past storms on today's buildings. As recorded, rivers also carry the crests USGS gauges recorded, and the hurricanes the storm tide NOAA's gauges recorded; the other severities scale the rain alone so the worst-hit county sees the chosen rarity.</p><div class="seg" style="margin-top:14px">${events.map(e => `<button type="button" data-event="${e.id}" aria-pressed="${e.id === state.event}">${e.title}<small>${e.year ?? 'Synthetic'}</small></button>`).join('')}</div>
<h3>Severity at the worst-hit county</h3><div class="seg three">${[[0, 'As recorded'], [50, '1 in 50'], [100, '1 in 100'], [200, '1 in 200'], [500, '1 in 500']].filter(([v]) => v || !ev0().box).map(([v, n]) => `<button type="button" data-sev="${v}" aria-pressed="${state.sev === v}">${n}</button>`).join('')}</div>
<h3>Climate</h3><div class="seg two"><button type="button" data-sc="0" aria-pressed="${!state.stressClimate}">Today</button><button type="button" data-sc="1" aria-pressed="${state.stressClimate}">Scenario<small>${state.p.year}, ${M.SSPS[state.p.ssp][0]}</small></button></div>` + levers()
  else L.innerHTML = scenario() + levers() + terms()
  L.scrollTop = keep
}
const city = () => cities.find(c => c.n === state.city) ?? cities[0], ev0 = () => events.find(e => e.id === state.event) ?? events[0]
$('left').addEventListener('input', e => { const k = e.target.dataset.p; if (!k) return; state.p[k] = +e.target.value; $('left').querySelector(`[data-v="${k}"]`).textContent = F[k](state.p[k]); change() })
// The lookalike estimate form in the Assets view
document.addEventListener('submit', async e => { if (e.target.id !== 'estf') return; e.preventDefault(); if (AV && await AV.submitEstimate(e.target)) { state.aid = -2; renderAssets(); $('right').scrollTop = 0 } })
document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return; const t = b.dataset
  if (b.id === 'rungrid') return runGrid(); if (b.id === 'runmeasures') return runMeasures()
  if (t.set) { state.p[t.set] = +t.val; left(); change() } else if (t.pre) { Object.assign(state.p, t.pre === 'today' ? TODAY0 : { ...DEF, ...PRE[t.pre][1] }); left(); change() }
  else if (t.city) { state.city = t.city; state.source = city().kind === 'river' ? 'rain' : 'both'; openCity() } else if (t.rp) { state.rp = +t.rp; left(); render() } else if (t.src) { state.source = t.src; left(); render() } else if (t.def) { state.defended = t.def === 'true'; left(); render() }
  else if (t.event) { state.event = t.event; if (ev0().box && !state.sev) state.sev = 200; left(); render() } else if (t.sev) { state.sev = +t.sev; left(); render() } else if (t.sc) { state.stressClimate = t.sc === '1'; left(); render() }
  else if (t.d) { if (view === 'dashboard') { state.sel = +t.d; location.hash = 'map'; setTimeout(() => pickDistrict(+t.d, true), 50) } else pickDistrict(+t.d, true) } else if (t.a) pickAsset(+t.a, true); else if (t.f) { state.filter = t.f; render() } else if (t.ac) { state.acls = +t.ac; state.aid = -1; render() } else if (t.x) pickReal(+t.x, true); else if (t.ad) { state.adist = +t.ad; stage.select(-1); render() } else if (t.cam) t.cam === 'home' ? stage.home() : stage.zoom(t.cam === 'in' ? .75 : 1.33)
  save()
})

// ---------- shared pieces ----------
const delta = (a, b) => { const x = (a / b - 1) * 100; return `<small class="${x > .5 ? 'up' : x < -.5 ? 'down' : ''}">${Math.abs(x) < .5 ? 'same as today' : `${signed(x)} from today`}</small>` }
const where = () => state.p.year === 2025 ? 'today' : `in ${state.p.year}, ${M.SSPS[state.p.ssp][0]}`
const NATIONS = ['Northeast', 'Midwest', 'South', 'West']
const byNation = (fn) => NATIONS.map(n => d.name.reduce((s, _, i) => s + (d.nation[i] === n ? fn(i) : 0), 0))
const avoided = () => sim0 ? sum(sim0.yE) / sim0.years - fin.econ : 0

// ---------- map view ----------
function rightMap() {
  if (state.sel >= 0) return district(state.sel)
  const top = d.name.map((_, i) => i).sort((a, b) => values[b] - values[a]).slice(0, 10), f = METRICS[state.metric][2], r0 = M.atRisk(data, S0, 100), r1 = risk100
  $('right').innerHTML = `<h2>Expected yearly flood loss ${where()}</h2><p class="big">${gbp(fin.econ)}</p><p>to US buildings ${delta(fin.econ, fin0.econ)}</p>
<dl><div><dt>Insured claims a year</dt><dd>${gbp(fin.aal)}${delta(fin.aal, fin0.aal)}</dd></div><div><dt>1-in-200-year claims</dt><dd>${gbp(fin.aep(200))}${delta(fin.aep(200), fin0.aep(200))}</dd></div><div><dt>Technical premium</dt><dd>${gbp(fin.premium)}${delta(fin.premium, fin0.premium)}</dd></div><div><dt>Buildings at 1% risk or more</dt><dd>${num(sum(r1[3]) / 1e6, 2)} million<small>${num(sum(r0[3]) / 1e6, 2)} million today</small></dd></div></dl>
<h3>Loss by source, $m a year</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}${pairs(SUB.map((n, k) => [n, sum(base0.econ[k]), sum(sim.econ[k])]), x => num(x))}
<h3>By region, $m a year</h3><table><tr><th></th><th class="n">Loss</th><th class="n">Claims</th><th class="n">Per $1m of buildings</th></tr>${NATIONS.map((n, k) => { const l = byNation(i => tot(sim, i))[k], c = byNation(i => cl(sim, i))[k], v = byNation(i => sim.value[i])[k]; return `<tr><td>${n}</td><td class="n">${num(l)}</td><td class="n">${num(c)}</td><td class="n">$${num(l / v * 1e6)}</td></tr>` }).join('')}</table>
<p class="note" style="margin-top:14px">For return periods, ratings, scenario comparisons and adaptation economics, open the <a href="#dashboard">dashboard</a>.</p>
<h3>Highest counties: ${esc(METRICS[state.metric][0].split(',')[0].toLowerCase())}</h3>${bars(top.map(i => [d.name[i], values[i], SCEN, `data-d="${i}"`]), f)}<p class="note">${esc(METRICS[state.metric][0])}. Select a county here or on the map for detail.</p>
<p class="note">${num(sum(M.atRisk(data, S, 500)[3]) / 1e6, 1)} million buildings with at least a 0.2% chance of water reaching them a year. Which buildings, and how often, comes from FEMA's flood zones in the National Structure Inventory and at sampled points.</p>`
}
function pickDistrict(i, fly) { state.sel = i; state.asset = -1; stage.select(i); if (i >= 0 && fly) stage.fly(d.lon[i], d.lat[i], 6); if (view === 'map') { rightMap(); $('right').scrollTop = 0 } save() }
function district(i) {
  const c = sim.climate, rows = [['1-in-100-year 5-day rain', x => M.level(d.g5[i], 100) * (1 + x.rx5[i] / 100), 'mm'], ['1-in-100-year 1-day rain', x => M.level(d.g1[i], 100) * (1 + x.rx1[i] / 100), 'mm']]
  if (data.coastal.includes(i)) rows.push(['Sea level rise from today', x => x.slr[i] * 100, 'cm'])
  const g = K.grade(ratio(sim, i), LAD_CUTS), rk = rp => M.atRisk(data, S, rp).map(a => a[i]), r30 = rk(30), r100 = rk(100), r500 = rk(500), assets = data.byLad[i]
  $('right').innerHTML = `<button type="button" class="act" data-d="-1">All US</button><h2 style="margin-top:14px">${esc(d.name[i])}</h2><p class="soft">${d.nation[i]}. ${num(d.homes[i])} homes and ${num(d.nonres[i])} other buildings</p><p class="big">${gbp(tot(sim, i))}</p><p>expected loss a year ${where()} ${delta(tot(sim, i), Math.max(1e-9, tot(base0, i)))}</p>
<p class="grade">${badge(g)}${K.GRADE_NOTE[g]} risk: ${pct(ratio(sim, i), 3)} of building value lost in an average year</p>
<dl><div><dt>Insured claims a year</dt><dd>${gbp(cl(sim, i))}</dd></div><div><dt>1-in-100-year loss</dt><dd>${gbp(sim.p100[i])}</dd></div><div><dt>Rebuild value</dt><dd>${gbp(sim.value[i])}<small>National Structure Inventory</small></dd></div><div><dt>In FEMA's 1% zone</dt><dd>${num(d.bR[0][0][i] + d.bC[0][0][i] + d.bR[2][0][i] + d.bC[2][0][i])}<small>buildings${d.est[i] ? ', estimated' : ''}</small></dd></div><div><dt>FEMA National Risk Index</dt><dd>${gbp(d.nri[i])}<small>flood loss to buildings a year</small></dd></div></dl>
<h3>Loss by source, $m a year</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}${pairs(SUB.map((n, k) => [n, base0.econ[k][i], sim.econ[k][i]]), x => num(x, x < 10 ? 2 : 0))}
<h3>Buildings where water reaches the ground</h3><table><tr><th>At least once in</th><th class="n">River</th><th class="n">Surface water</th><th class="n">Coast</th></tr>${[[30, r30], [100, r100], [500, r500]].map(([n, r]) => `<tr><td>${n} years</td>${[0, 1, 2].map(k => `<td class="n">${num(r[k])}</td>`).join('')}</tr>`).join('')}</table><p class="note">Scenario climate, with defences raised by the adaptation setting. 1 in 100 years is FEMA's high-risk zone, where federally backed mortgages need flood insurance.</p>
<h3>Buildings by FEMA flood zone</h3><table><tr><th></th><th class="n">River</th><th class="n">Coast</th></tr>${['1% zone (A, V)', '0.2% zone or behind a levee'].map((n, b) => `<tr><td>${n}</td>${[0, 2].map(k => `<td class="n">${num(d.bR[k][b][i] + d.bC[k][b][i])}</td>`).join('')}</tr>`).join('')}</table><p class="note">${d.est[i] ? 'Estimated: the structure inventory has no FEMA zones here, so these follow the terrain, scaled to the rest of the country.' : 'From the National Structure Inventory; the 0.2% and levee zones are scaled from FEMA\'s map at sampled structures in the region. Rivers and sea are split by terrain; V zones are coast.'}</p>
<h3>Surface water and unmapped flooding</h3><table><tr><th>Water reaches the ground</th><th class="n">Buildings</th></tr>${['More often than 1 in 30 years', '1 in 30 to 100', '1 in 100 to 1,000'].map((n, b) => `<tr><td>${n}</td><td class="n">${num(d.bR[1][b][i] + d.bC[1][b][i])}</td></tr>`).join('')}</table><p class="note">No national map exists. These follow England's mapped surface water rates for the same urban share and flatness.</p>
<h3>Hazard</h3><table><tr><th></th><th class="n">Today</th><th class="n">Scenario</th></tr>${rows.map(([n, f, u]) => `<tr><td>${n}</td><td class="n">${num(f(base0.climate))} ${u}</td><td class="n">${num(f(c))} ${u}</td></tr>`).join('')}</table>
<h3>Monthly rain, mm</h3><div id="mon"></div>
${assets.length ? `<h3>Sample buildings here</h3>${bars(assets.slice().sort((a, b) => sim.aal[b] - sim.aal[a]).slice(0, 8).map(k => [`${port.types[port.a[k][3]]} ${k + 1}`, sim.aal[k] * 1e6, GRADE_C[assetGrade(k)], `data-a="${k}"`]), x => `$${num(x)} a year`)}` : ''}`
  const MN = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '); line($('mon'), { height: 150, xt: [0, 2, 4, 6, 8, 10], xf: x => MN[x], yf: x => num(x), label: 'Average monthly rainfall, 1981 to 2024', series: [{ name: 'Average, 1981–2024', color: TODAY, pts: d.mr[i].map((v, m) => [m, v]) }] })
}

// ---------- dashboard ----------
const RP = [2, 3, 5, 7, 10, 15, 20, 30, 50, 75, 100, 150, 200, 250, 500]
function dashboard() {
  const ep = K.epTable(sim.yG, sim.yO, [10, 25, 50, 100, 200, 250, 500]), ep0 = K.epTable(base0.yG, base0.yO, [10, 25, 50, 100, 200, 250, 500]), sg = K.sorted(sim.yG)
  const p100 = K.exceed(sg, fin0.aep(100)), p200 = K.exceed(sg, fin0.aep(200)), r0 = M.atRisk(data, S0, 100), r1 = risk100, r1000 = M.atRisk(data, S, 1000), r30 = M.atRisk(data, S, 30)
  const ladG = K.tally(d.name.map((_, i) => ratio(sim, i)), LAD_CUTS), ladG0 = K.tally(d.name.map((_, i) => ratio(base0, i)), LAD_CUTS), aG = K.tally([...sim.aal].map((x, k) => x / (port.a[k][5] / 1000) * 100), ASSET_CUTS)
  const top = d.name.map((_, i) => i).sort((a, b) => ratio(sim, b) - ratio(sim, a)).slice(0, 10), av = avoided(), adapt = sim0 && K.adaptation(av, 0)
  $('dash').innerHTML = `<h2>US flood risk to buildings ${where()}</h2><p class="soft">${M.SSPS[state.p.ssp][0]}, ${['low', 'median', 'high'][state.p.spread]} climate model estimate, ${num(sim.years)} simulated years. Money in today's dollars. Contiguous US.</p>
<dl class="tiles">${[['Expected yearly loss', gbp(fin.econ), delta(fin.econ, fin0.econ)], ['Insured claims a year', gbp(fin.aal), delta(fin.aal, fin0.aal)], ['1-in-200 year total (AEP)', gbp(fin.aep(200)), delta(fin.aep(200), fin0.aep(200))], ['1-in-200 biggest event (OEP)', gbp(fin.oep(200)), delta(fin.oep(200), fin0.oep(200))], ['Technical premium', gbp(fin.premium), delta(fin.premium, fin0.premium)], ['Buildings at 1% risk or more', `${num(sum(r1[3]) / 1e6, 2)}m`, delta(sum(r1[3]), sum(r0[3]))]].map(([a, b, c]) => `<div class="tile"><dt>${a}</dt><dd>${b}${c}</dd></div>`).join('')}</dl>
<div class="cards">
<section class="card"><h3>Exceedance probability curves</h3>${legend([['Year total, today', TODAY], ['Year total, scenario', SCEN], ['Biggest event, scenario', '#56d8ff']])}<div id="epc"></div><p class="note">Insured claims, $m, against return period. The year total (AEP) adds every flood in a year; the biggest event (OEP) is the worst single flood. The area under the AEP curve is the expected yearly claim. The band is the per-event reinsurance layer.</p></section>
<section class="card"><h3>Return periods, insured claims</h3><div class="scroll"><table><tr><th>1 in … years</th><th class="n">Chance a year</th><th class="n">Biggest event</th><th class="n">Year total</th><th class="n">Average beyond</th><th class="n">Year total today</th></tr>${ep.map((r, k) => `<tr><td>${r.rp}</td><td class="n">${pct(r.p, r.p < 1 ? 1 : 0)}</td><td class="n">${shortG(r.oep)}</td><td class="n">${shortG(r.aep)}</td><td class="n">${shortG(r.tvar)}</td><td class="n">${shortG(ep0[k].aep)}</td></tr>`).join('')}</table></div><p class="note">Average beyond (TVaR) is the mean of all years worse than that return period: what capital models and regulators call the tail.</p></section>
<section class="card"><h3>Chance of a bad year, over time</h3><table><tr><th>Within</th><th class="n">Today's 1-in-100, today's climate</th><th class="n">Today's 1-in-100, scenario</th><th class="n">Today's 1-in-200, scenario</th></tr>${[10, 25, 30, 50].map(n => `<tr><td>${n} years</td><td class="n">${pct(K.multiYear(.01, n) * 100)}</td><td class="n">${pct(K.multiYear(p100, n) * 100)}</td><td class="n">${pct(K.multiYear(p200, n) * 100)}</td></tr>`).join('')}</table><p class="note">Chance of at least one year with claims above ${gbp(fin0.aep(100))} (today's 1-in-100) or ${gbp(fin0.aep(200))} (1-in-200): 1 − (1 − p)ⁿ. In this scenario the 1-in-100 level is passed ${pct(p100 * 100, 1)} of years. A home with a 1% chance a year has a ${pct(K.multiYear(.01, 30) * 100)} chance of flooding over a 30-year mortgage.</p></section>
<section class="card"><h3>Loss by source, $m a year</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}${pairs(SUB.map((n, k) => [n, sum(base0.econ[k]), sum(sim.econ[k])]), x => num(x))}<h3>Buildings where water reaches the ground</h3><table><tr><th>At least once in</th>${SUB.map(n => `<th class="n">${n}</th>`).join('')}<th class="n">Any</th></tr>${[[30, r30], [100, r1], [1000, r1000]].map(([n, r]) => `<tr><td>${n} years</td>${r.map(a => `<td class="n">${num(sum(a) / 1e6, 2)}m</td>`).join('')}</tr>`).join('')}</table></section>
<section class="card"><h3>Every pathway and year</h3><div id="grid">${gridHtml()}</div></section>
<section class="card"><h3>What adaptation is worth</h3><div id="measures">${measuresHtml()}</div>${adapt ? `<p class="note">Your current settings avoid ${gbp(av)} a year, ${pct(av / (fin.econ + av) * 100)} of the loss without them, worth ${gbp(adapt.pv)} over 30 years.</p>` : ''}</section>
<section class="card"><h3>Ratings</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}${pairs(K.GRADES.map((g, k) => [`${g}, ${K.GRADE_NOTE[k].toLowerCase()}`, ladG0[k], ladG[k]]), x => `${num(x)}`)}<p class="note">Counties by expected yearly loss as a share of building value: A under ${LAD_CUTS[0]}%, E ${LAD_CUTS[3]}% or more.</p><h3>Sample portfolio</h3>${bars(K.GRADES.map((g, k) => [`${g}, ${K.GRADE_NOTE[k].toLowerCase()}`, aG[k], GRADE_C[k]]), x => `${num(x)} buildings`)}<p class="note">2,500 buildings: A under ${ASSET_CUTS[0]}% of value a year, E ${ASSET_CUTS[3]}% or more. See <a href="#portfolio">Portfolio</a>.</p></section>
<section class="card"><h3>Highest risk counties</h3>${bars(top.map(i => [d.name[i], ratio(sim, i) * 1e4, GRADE_C[K.grade(ratio(sim, i), LAD_CUTS)], `data-d="${i}"`]), x => `$${num(x)}`)}<p class="note">Expected yearly loss per $1m of buildings. Bar colour is the county's rating. Select one to open it on the map.</p></section>
<section class="card"><h3>Who pays, $m a year</h3><table><tr><th></th><th class="n">Today</th><th class="n">Scenario</th></tr>${[['Insurers, after reinsurance', fin0.net, fin.net], ['Reinsurers', fin0.ceded, fin.ceded], ['Owners: deductibles and no cover', fin0.econ - fin0.aal, fin.econ - fin.aal]].map(([n, a, b]) => `<tr><td>${n}</td><td class="n">${num(a)}</td><td class="n">${num(b)}</td></tr>`).join('')}<tr><td>Chance a year has an event that uses up the layer</td><td class="n">${pct(fin0.burnout * 100, 1)}</td><td class="n">${pct(fin.burnout * 100, 1)}</td></tr></table><p class="note">Reinsurance layer: ${gbp(fin.attach)} to ${gbp(fin.exhaust)} per event, fixed in dollars at today's climate.</p></section>
<section class="card"><h3>How it compares</h3><table><tr><th>Check</th><th class="n">Model, today</th><th class="n">Other estimate</th></tr><tr><td>Expected yearly flood loss to buildings</td><td class="n">${gbp(fin0.econ)}</td><td class="n">${gbp(sum(d.nri))}</td></tr><tr><td>The same, homes only</td><td class="n">${gbp(resLoss(base0))}</td><td class="n">$20bn</td></tr></table><p class="note">FEMA's National Risk Index (inland and coastal flooding, buildings) and First Street (single-family homes, 2021). Both are models too; this one is lower. See the <a href="#method">method page</a>.</p><p class="note"></section>
</div>`
  line($('epc'), { log: true, height: 220, xt: [2, 5, 10, 25, 50, 100, 250, 500], xf: (x, l) => l ? `1 in ${x} years` : x, yf: (x, l) => l ? gbp(x) : shortG(x).replace('m', ''), label: 'Insured claims against return period: year total today and in the scenario, and biggest event in the scenario', band: [fin.attach, fin.exhaust, 'Reinsured layer'], series: [{ name: 'Year total, today', color: TODAY, pts: RP.map(r => [r, fin0.aep(r)]) }, { name: 'Year total, scenario', color: SCEN, pts: RP.map(r => [r, fin.aep(r)]) }, { name: 'Biggest event, scenario', color: '#56d8ff', dash: true, pts: RP.map(r => [r, fin.oep(r)]) }] })
}
function gridHtml() {
  const Y = [2030, 2050, 2080]
  if (!grid || grid === 'busy') return `<p class="note">Simulating 12 futures</p>`
  const v = grid.v, lo = Math.min(...v.flat()), hi = Math.max(...v.flat())
  return `<div class="scroll"><table class="heat"><tr><th>Expected yearly loss</th>${Y.map(y => `<th class="n">${y}</th>`).join('')}</tr>${M.SSPS.map(([n], s) => `<tr><td>${n}</td>${Y.map((_, k) => { const x = v[s][k], t = (x - lo) / Math.max(1e-9, hi - lo); return `<td class="n" style="background:${RAMP[Math.round(t * 3)]}">${gbp(x)}<small>${signed((x / grid.today - 1) * 100)}</small></td>` }).join('')}</tr>`).join('')}</table></div><p class="note">Change against today's ${gbp(grid.today)}. 1,000 simulated years each, so small differences are noise. Your adaptation and growth settings apply to every cell.</p>`
}
function measuresHtml() {
  if (!measures || measures === 'busy') return `<p class="note">Comparing four measures</p>`
  return `<div class="scroll"><table><tr><th>Measure, on its own</th><th class="n">Loss avoided a year</th><th class="n">Break-even spend</th><th class="n">Cost</th><th class="n">Benefit per $1</th></tr>${measures.map(m => `<tr><td>${m.n}</td><td class="n">${gbp(m.r.avoided)}</td><td class="n">${gbp(m.r.breakEven)}</td><td class="n">${m.r.cost ? gbp(m.r.cost) : 'Not costed'}</td><td class="n">${isFinite(m.r.bcr) ? `$${num(m.r.bcr, 2)}` : '–'}</td></tr>`).join('')}</table></div><p class="note">Each measure is added alone to the scenario. Break-even spend is 30 years of avoided loss at a 3.5% discount rate: spending less pays for itself. Flood barriers are costed at $10,000 a home and refits at $20,000, for homes with a 1% chance a year or more (assumed costs). Benefit per $1 above 1 means the measure pays.</p>`
}
async function background() {
  if (!grid) { grid = 'busy'; const p = { ...state.p }, out = []; for (let s = 0; s < 4; s++) { const r = []; for (const y of [2030, 2050, 2080]) { const x = await run({ ...p, ssp: s, year: y }, { years: 400 }); r.push(sum(x.yE) / x.years) } out.push(r) } if (grid !== 'busy') return; grid = { v: out, today: fin0.econ }; if ($('grid')) $('grid').innerHTML = gridHtml() }
  if (!measures) {
    measures = 'busy'; const p = { ...state.p, defences: 0, suds: 0, resist: 0, resil: 0 }, none = await run(p, { years: 800 }), l0 = sum(none.yE) / none.years, homes = sum(M.atRisk(data, M.setup(data, p), 100)[3].map((x, i) => x * d.homes[i] / (d.homes[i] + d.nonres[i])))
    const M4 = [['Defences, 2.5× the return period', { defences: 50 }, 0], ['Drains, 2× the capacity', { suds: 50 }, 0], ['Flood barriers, half of at-risk homes', { resist: 50 }, homes * .5 * 10000 / 1e6], ['Refits, half of at-risk homes', { resil: 50 }, homes * .5 * 20000 / 1e6]], out = []
    for (const [n, q, cost] of M4) { const x = await run({ ...p, ...q }, { years: 800 }); if (measures !== 'busy') return; out.push({ n, r: K.adaptation(l0 - sum(x.yE) / x.years, cost) }) }
    measures = out; if ($('measures')) $('measures').innerHTML = measuresHtml()
  }
}

// ---------- portfolio ----------
const TYPES = () => port.types, value = k => port.a[k][5] / 1000
function rightPortfolio() {
  if (state.asset >= 0) return assetCard(state.asset)
  const A = port.a, idx = A.map((_, k) => k).filter(k => state.filter === 'all' || (state.filter === 'homes' ? A[k][3] < 5 : A[k][3] >= 5)), V = sum(idx.map(value)), aal = sum(idx.map(k => sim.aal[k])), aal0 = sum(idx.map(k => base0.aal[k]))
  const g = K.tally(idx.map(k => sim.aal[k] / value(k) * 100), ASSET_CUTS), top = idx.slice().sort((a, b) => sim.aal[b] / value(b) - sim.aal[a] / value(a)).slice(0, 12), sa = K.sorted(sim.yA), so = K.sorted(sim.yAO)
  const sfha = idx.filter(k => ['A', 'V'].includes(A[k][10])).length
  $('right').innerHTML = `<h2>Sample portfolio ${where()}</h2><div class="seg three" style="margin-top:12px">${[['all', 'All'], ['homes', 'Homes'], ['com', 'Commercial']].map(([k, n]) => `<button type="button" data-f="${k}" aria-pressed="${state.filter === k}">${n}</button>`).join('')}</div>
<p class="big">${gbp(aal)}</p><p>expected flood loss a year ${delta(aal, aal0)}</p>
<dl><div><dt>Buildings</dt><dd>${num(idx.length)}<small>rebuild value ${gbp(V)}</small></dd></div><div><dt>Loss, per $1m of value</dt><dd>$${num(aal / V * 1e6)}<small>a year</small></dd></div><div><dt>1-in-200 year total</dt><dd>${gbp(K.varAt(sa, 200))}<small>whole portfolio</small></dd></div><div><dt>1-in-200 biggest event</dt><dd>${gbp(K.varAt(so, 200))}</dd></div></dl>
<h3>Buildings by rating</h3>${bars(K.GRADES.map((x, k) => [`${x}, ${K.GRADE_NOTE[k].toLowerCase()}`, g[k], GRADE_C[k]]), x => num(x))}<p class="note">Expected yearly loss as a share of value: A under ${ASSET_CUTS[0]}%, B to ${ASSET_CUTS[1]}%, C to ${ASSET_CUTS[2]}%, D to ${ASSET_CUTS[3]}%, E above.</p>
<h3>By building type</h3><div class="scroll"><table><tr><th></th><th class="n">Number</th><th class="n">Loss a year</th><th class="n">In a flood zone</th></tr>${TYPES().map((n, t) => { const ks = idx.filter(k => A[k][3] === t); return ks.length ? `<tr><td>${n}</td><td class="n">${num(ks.length)}</td><td class="n">${gbp(sum(ks.map(k => sim.aal[k])))}</td><td class="n">${pct(ks.filter(k => A[k][7] > 0 || A[k][8] > 0 || A[k][9] > 0).length / ks.length * 100)}</td></tr>` : '' }).join('')}</table></div>
<p class="note">${num(sfha)} are in FEMA's 1% zone, where a federally backed mortgage requires flood insurance.</p>
<h3>Highest rated buildings</h3>${bars(top.map(k => [`${TYPES()[A[k][3]]} ${k + 1}, ${d.name[A[k][0]]}`, sim.aal[k] / value(k) * 100, GRADE_C[assetGrade(k)], `data-a="${k}"`]), x => pct(x, x < .1 ? 3 : 2))}<p class="note">Expected yearly loss as a share of value. Select one, or a dot on the map, for its report. The 2,500 buildings are real structures drawn at random from the National Structure Inventory, with their own use, value, floor height and FEMA zone.</p>`
}
function assetAAL(a, k, p, Sx) { let s = 0; const P = [.5, .8, .9, .95, .98, .99, .995, .998, .999, .9995, .9999]; for (let j = 1; j < P.length; j++) s += (M.assetAt(Sx, a, 1 / (1 - P[j - 1]), p, k).loss + M.assetAt(Sx, a, 1 / (1 - P[j]), p, k).loss) / 2 * (P[j] - P[j - 1]); return s }
function pickAsset(k, fly) { state.asset = k; if (k >= 0 && fly) stage.fly(port.a[k][1], port.a[k][2], 4); if (view !== 'portfolio') location.hash = 'portfolio'; else { rightPortfolio(); $('right').scrollTop = 0 } save() }
function assetCard(k) {
  const a = port.a[k], v = value(k), g = assetGrade(k), at = (rp, Sx = S, p = state.p) => M.assetAt(Sx, a, rp, p, k), home = a[3] < 5, pw = sim.pWet[k], pw0 = base0.pWet[k]
  const zones = SUB.filter((_, j) => a[7 + j] > 0), r100 = at(100), r200 = at(200), r1000 = at(1000), up = [1 + 3 * state.p.defences / 100, 1 + 2 * state.p.suds / 100, 1 + 3 * state.p.defences / 100]
  const fit = home && zones.length && [['Flood barriers', { resist: 100 }, 10000], ['Recovery refit', { resil: 100 }, 20000]].map(([n, q, c]) => { const base = assetAAL(a, k, { ...state.p, resist: 0, resil: 0 }, S), w = assetAAL(a, k, { ...state.p, resist: 0, resil: 0, ...q }, S); return [n, K.adaptation(Math.max(0, base - w), c / 1e6)] })
  $('right').innerHTML = `<button type="button" class="act" data-a="-1">Whole portfolio</button><h2 style="margin-top:14px">${TYPES()[a[3]]} ${k + 1}</h2><p class="soft">${esc(d.name[a[0]])}. ${a[4] ? `Built about ${a[4]}` : 'Build year not known'}, replacement value ${gbp(v)}</p>
<p class="grade">${badge(g)}${K.GRADE_NOTE[g]} flood risk ${where()}</p><p class="big">${gbp(sim.aal[k])}</p><p>expected loss a year ${base0.aal[k] > 0 ? delta(sim.aal[k], base0.aal[k]) : ''}</p>
<dl><div><dt>Chance of water over the floor</dt><dd>${pct(pw * 100, pw < .01 ? 2 : 1)}<small>a year; ${pct(pw0 * 100, pw0 < .01 ? 2 : 1)} today</small></dd></div><div><dt>Over a 30-year mortgage</dt><dd>${pct(K.multiYearPath(pw0, pw, 30) * 100, 1)}<small>chance of at least one flood</small></dd></div><div><dt>1-in-100-year flood</dt><dd>${r100.depth > 0 ? `${num(r100.depth, 2)} m` : 'Dry'}<small>${r100.depth > 0 ? `${gbp(r100.loss)} damage, ${SUB[r100.k].toLowerCase()}` : 'inside the building'}</small></dd></div><div><dt>1-in-200-year flood</dt><dd>${r200.depth > 0 ? `${num(r200.depth, 2)} m` : 'Dry'}<small>${r200.depth > 0 ? `${gbp(r200.loss)} damage` : 'inside the building'}</small></dd></div></dl>
<h3>Site</h3><table><tr><td>Floor height above ground</td><td class="n">${num(a[6], 2)} m</td></tr><tr><td>FEMA zone at the point</td><td class="n">${ZONE[a[10]] ?? 'Minimal or not mapped'}</td></tr>${SUB.map((n, j) => a[7 + j] > 0 ? `<tr><td>Water reaches it, ${n.toLowerCase()}</td><td class="n">About 1 in ${num(a[7 + j] * up[j])} years</td></tr>` : '').join('')}<tr><td>1-in-1000-year flood</td><td class="n">${r1000.depth > 0 ? `${num(r1000.depth, 2)} m` : 'Dry'}</td></tr></table>
<h3>Loss by source, $ a year</h3>${pairs(SUB.map((n, j) => [n, base0.aSub[j][k] * 1e6, sim.aSub[j][k] * 1e6]), x => `$${num(x)}`)}
${fit ? `<h3>Adaptation for this building</h3><div class="scroll"><table><tr><th></th><th class="n">Saves a year</th><th class="n">30-year value</th><th class="n">Cost</th><th class="n">Benefit per $1</th></tr>${fit.map(([n, r]) => `<tr><td>${n}</td><td class="n">$${num(r.avoided * 1e6)}</td><td class="n">$${num(r.pv * 1e6)}</td><td class="n">$${num(r.cost * 1e6)}</td><td class="n">$${num(r.bcr, 2)}</td></tr>`).join('')}</table></div><p class="note">From depths at return periods in the scenario, discounted at 3.5% over 30 years. Costs are typical assumed figures.</p>` : ''}
<p class="note">A real structure from the National Structure Inventory, with its own use, replacement value and floor height (${num(a[6], 2)} m). Its FEMA zone is read from FEMA's current map at the point; the return period at which water first reaches it falls at random within that zone's band, and surface water is drawn from its county's rates. Build year is the median for its census block.</p>`
}


// ---------- real assets ----------
const SRC_EA = ['Rivers and sea', 'Coast', 'Surface water'], SRC_AQ = ['River', 'Coast', 'Surface water']
function makeAV(A) {
  if (!A) return null
  const SRC = ['River', 'Coast', 'Surface water']
  return assetView({
    cc: 'us', valueLabel: '$ million', example: '1 Canal St, New Orleans', fly: (lon, lat) => stage.fly(lon, lat, 3),
    A, money: gbp, num, pct, where, delta, badge, gradeC: GRADE_C, gradeNote: K.GRADE_NOTE, grade: x => K.grade(x, ASSET_CUTS), unit: '$1m', per: x => `$${num(x * 1e6)}`,
    district: i => `${d.name[i]}`, srcName: (a, s) => SRC[s],
    eaText: "FEMA's flood zone and flood level at the asset; outside FEMA's zones, WRI Aqueduct beyond 1 in 500 years",
    // FEMA's zones already allow for accredited levees, and minimal-risk curves start at 1 in 500, so nothing more is held back
    optFor: (a, Sx) => { const i = a[5], up = Sx.up, rp = (k, T) => M.returnPeriod(Sx.g[k][i], M.level(Sx.g0[k][i], T))
      return { rps: A.rps, kind: A.kind[a[1]], dmg: M.damage, shift: [T => up[0] * rp(0, T), T => up[2] * T, T => up[1] * rp(1, T)], add: [0, Sx.c.slr[i], 0], protect: DESIGN(a) ? [DESIGN(a), DESIGN(a), 0] : [0, 0, 0] } },
    sizeText: a => a[1] === 8 ? `${num(a[7])} MW` : a[7] ? `${num(a[7])} m² footprint, ${a[8]} floor${a[8] > 1 ? 's' : ''}` : '',
    valueNote: a => a[1] === 8 ? 'capacity × replacement cost per kW; a flood reaches only part of it (a dam passes floods)' : a[7] ? 'floor area × the structure inventory\'s cost per m²' : 'built volume on site × the structure inventory\'s cost per m²',
    hazardNote: a => (DESIGN(a) ? `${DESIGN_NOTE(a)[0].toUpperCase() + DESIGN_NOTE(a).slice(1)}, so only rarer water counts. ` : '') + (a[9] === 1 ? "FEMA's flood zone at this point sets the curve. In a 1% zone, the 1-in-100 depth is FEMA's base flood elevation less the ground height from USGS lidar where both exist, otherwise FEMA's AO depth, Aqueduct's depth or the national median; water first arrives at about 1 in 32 years. In the 0.2% zone or behind a levee it first arrives at about 1 in 224 years. FEMA's zones allow for accredited levees. Climate change moves the return periods with the county's projected rain, and sea level rise adds to coastal water. Surface water is not mapped at the asset."
      : "FEMA puts this point outside its flood zones (or has no digital map here). Water can still come in floods rarer than 1 in 500 years, taken from WRI Aqueduct's 1 km river and coastal maps. Surface water is not mapped at the asset."),
    registerNote: "Real assets, each at its own location: building footprints sampled from Overture Maps (OpenStreetMap, Microsoft, Google) and valued at floor area × the National Structure Inventory's cost per m² for the use; hospitals, schools and stations from Overture places; airports from OurAirports, valued from the built volume inside the Overture airport outline (WSF 3D); ports from Natural Earth; power plants of 5 MW and more from the WRI Global Power Plant Database, valued at capacity × replacement cost per kW; a flood reaches only part of it (a dam passes floods). Buildings are a random sample, the others close to complete.",
  })
}
const assetAt = e => { if (!AV || !e) return -1; const vis = AV.visible({ cls: state.acls }); return stage.nearPoint(e, k => vis[k]) }
function renderAssets() {
  if (!AV) return
  stage.paint(d.name.map(() => '#1a2740')); stage.imagery(''); stage.columns(null, 1); stage.track(null); stage.rivers.visible = state.layers.rivers; stage.select(state.adist)
  const vis = AV.visible({ cls: state.acls }), col = AV.colors(S, S0); stage.sensors(AV.points, col.map((c, k) => vis[k] ? c : '#1a2740'), 6)
  if (state.aid === -2 && AV.hasEstimate()) $('right').innerHTML = AV.estimateCard(S, S0)
  else if (state.aid >= 0) { $('right').innerHTML = AV.card(state.aid, S, S0); AV.drawCurve($('acurve'), state.aid, S, S0) } else $('right').innerHTML = AV.summary({ cls: state.acls, district: state.adist }, S, S0)
  $('foot').innerHTML = gradeKey(ASSET_CUTS, 'Asset rating: expected yearly flood loss as a share of value', 'Each dot is one real asset; dim dots stay dry up to 1 in 1,000 years. Click a dot for one asset, or an area to list them')
}
function pickReal(k, fly) { state.aid = k; if (k >= 0 && fly) stage.fly(AV.rows[k][3], AV.rows[k][4], 3); renderAssets(); $('right').scrollTop = 0 }

// ---------- cities ----------
async function openCity() { left(); $('right').innerHTML = `<h2>${state.city}</h2><p class="note">Loading terrain and satellite image</p>`; $('foot').innerHTML = ''; const t = await stage.loadCity(city()); if (!t) return; twin = t; if (view === 'cities') { stage.home(); render() } }
function renderCity() {
  if (!twin || twin.c.n !== state.city) return
  const c = twin.c, p = state.p, at = (q, r, def = state.defended) => M.cityHazard(data, c, q, r, state.source, def), h = at(p, state.rp), h0 = at(TODAY0, state.rp), r = stage.flood(h, 0), r0 = assess(twin, h0, 0); stage.record(state.record)
  const rps = [2, 5, 10, 25, 50, 100, 200, 1000], cur = (q, def) => rps.map(x => [x, assess(twin, at(q, x, def), 0).loss])
  let seen = 0, land = 0; for (const x of twin.occ) if (x !== 255) { land++; if (x > 3) seen++ }
  $('right').innerHTML = `<h2>${c.n}: 1-in-${state.rp}-year flood ${where()}</h2><p class="big">${pct(r.loss / r.value * 100, 1)}</p><p>of the sampled buildings' value lost <small>${pct(r0.loss / r0.value * 100, 1)} with today's climate</small></p>
${h.held ? `<p class="note">Defences hold this flood. Turn defences to Ignored to see the flood zone behind them.</p>` : ''}
<dl><div><dt>Buildings flooded</dt><dd>${num(r.hit)}<small>of ${num(c.a.length)} real buildings sampled, ${num(r0.hit)} today</small></dd></div><div><dt>Land under water</dt><dd>${pct(r.wet * 100, 1)}</dd></div><div><dt>Sample loss</dt><dd>${gbp(r.loss)}<small>${gbp(r0.loss)} today</small></dd></div><div><dt>Defences</dt><dd>${state.defended ? `1 in ${num(h.sop[0] * (1 + 3 * p.defences / 100))}` : 'Ignored'}<small>${state.defended ? `river${h.sop[1] ? `; sea 1 in ${num(h.sop[1] * (1 + 3 * p.defences / 100))}` : ''}` : 'undefended flood zone'}</small></dd></div></dl>
<h3>Water levels</h3><table>${state.source !== 'sea' ? `<tr><td>Rain in 5 days</td><td class="n">${num(h.rain)} mm</td></tr><tr><td>River rise above normal level</td><td class="n">${num(h.stage, 1)} m</td></tr>` : ''}${c.gauge && state.source !== 'rain' ? `<tr><td>Sea level with tide and surge, above datum</td><td class="n">${num(h.sea || M.cityHazard(data, c, p, state.rp, 'sea', false).sea, 1)} m</td></tr><tr><td>Of which sea level rise from today</td><td class="n">${num(h.slr * 100)} cm</td></tr><tr><td>Defence crest</td><td class="n">${num(h.crest, 1)} m</td></tr>` : ''}</table>
<h3>Flooded buildings by depth</h3>${bars([['Under 0.5 m', r.depths[0]], ['0.5 to 1 m', r.depths[1]], ['1 to 2 m', r.depths[2]], ['Over 2 m', r.depths[3]]].map(x => [...x, PERIL[0]]), x => num(x))}
<h3>Loss by flood size</h3>${legend([['Defended, today', TODAY], ['Defended, scenario', SCEN], ['Undefended, scenario', '#56d8ff']])}<div id="cc"></div><p class="note">${pct(seen / land * 100, 1)} of this land was seen under water at least once by Landsat between 1984 and 2021. Turn on "Past water" to compare.</p><p class="note">Terrain, water record and satellite image are real. Buildings are real footprints from Overture Maps, valued with the structure inventory's cost per m². Terrain height is exaggerated 4 times.</p>`
  line($('cc'), { log: true, xt: [2, 10, 50, 200, 1000], xf: (x, l) => l ? `1 in ${x} years` : x, yf: (x, l) => l ? gbp(x) : num(x), label: 'Sample loss by return period', mark: [state.rp, r.loss, SCEN], series: [{ name: 'Defended, today', color: TODAY, pts: cur(TODAY0, true) }, { name: 'Defended, scenario', color: SCEN, pts: cur(p, true) }, { name: 'Undefended, scenario', color: '#56d8ff', dash: true, pts: cur(p, false) }] })
  $('foot').innerHTML = `<div class="key"><b>Flood depth and building damage</b>${legend([['Shallow', '#9ed9ff'], ['1 m', '#338cf2'], ['3 m or more', '#0d339e']])}${legend([['No damage', '#e9f3fb'], ['Under 15%', '#ffc2d2'], ['15 to 35%', '#ff5c8a'], ['Over 35%', '#c0164f']])}${state.record ? '<small>Pink ground: land seen under water by satellite, brighter means more often</small>' : ''}</div>`
}

// ---------- stress tests ----------
const REPORT = { louisiana16: [2400, 'flood insurance (NFIP) payments, FEMA'] }
// Surge tests: the sea along a stretch of coast set to a chosen rarity at every gauge there
const SURGES = [{ id: 'gulf', title: 'Gulf hurricane surge', note: 'The Gulf coast from Texas to the Florida panhandle', box: [-97.6, 25.8, -84.5, 30.8] }, { id: 'northeast', title: 'Northeast surge', note: 'New Jersey to Rhode Island, the path of Sandy in 2012', box: [-75.2, 38.8, -71.0, 41.7] }]
function renderStress() {
  const ev = ev0(), p = state.stressClimate ? state.p : { ...state.p, year: 2025 }, r = M.stress(data, p, ev, state.sev), r0 = state.stressClimate ? M.stress(data, { ...state.p, year: 2025 }, ev, state.sev) : null
  values = [...r.loss]; const pos = values.filter(x => x > .01), b = classes(pos.length > 7 ? pos : [1, 2, 3, 4, 5, 6, 7, 8])
  stage.paint(values.map((x, i) => x > .01 ? RAMP[b.filter(t => x >= t).length] : r.rp[i] > 10 ? '#2f8fd0' : r.rp[i] > 2 ? '#244a72' : '#1a2740')); stage.columns(values, Math.max(...values, 1e-6) * 1.15); stage.imagery(''); stage.rivers.visible = true; stage.select(-1); stage.sensors(port.a, null)
  const xl = Math.min(fin0.exhaust - fin0.attach, Math.max(0, r.gross - fin0.attach)), rep = state.sev === 0 && REPORT[ev.id], top = [...r.loss.keys()].sort((a, b) => r.loss[b] - r.loss[a]).slice(0, 8).filter(i => r.loss[i] > .01)
  $('right').innerHTML = `<h2>${esc(ev.title)}${ev.year ? `, ${ev.year}` : ''}: ${state.sev ? `scaled to 1 in ${state.sev}` : 'as recorded'}</h2><p class="big">${gbp(r.econ)}</p><p>loss to buildings, ${state.stressClimate ? where() : "today's climate"}${r0 ? ` ${delta(r.econ, Math.max(1e-9, r0.econ))}` : ''}</p>
${r.gross < .01 ? `<p class="note">Defences hold at this severity${adapted(state.p) ? ', with your adaptation settings' : ''}.</p>` : ''}<dl><div><dt>Insured claims</dt><dd>${gbp(r.gross)}</dd></div><div><dt>Homes flooded</dt><dd>${num(r.homes)}<small>and ${num(r.firms)} other buildings</small></dd></div><div><dt>Paid by reinsurers</dt><dd>${xl > 0 ? gbp(xl) : 'None'}<small>layer starts at ${gbp(fin0.attach)} an event</small></dd></div><div><dt>Rarest local rain or sea</dt><dd>1 in ${num(Math.min(1e4, r.worst))}<small>years, worst county</small></dd></div></dl>
${ev.note ? `<p class="note">${ev.note}. Sea level at every gauge on this coast is set to the chosen rarity, on top of sea level rise in the scenario.</p>` : ''}
${rep ? `<h3>Against the record, $m</h3>${bars([['Model, today', r.gross, SCEN], [`Reported, ${ev.year}`, rep[0], TODAY]], x => num(x))}<p class="note">Reported: ${rep[1]}, in ${ev.year} dollars. As recorded, NASA's rainfall cells (about 50 km) smooth out local downpours, so the model reads low. NFIP payments cover only insured homes and firms. Use the scaled severities to test the footprint.</p>` : state.sev === 0 && !ev.box ? `<p class="note">As recorded, the 50 km satellite rainfall misses most local downpours, so this is a low estimate. Scaled severities keep the storm's shape but set its peak.</p>` : ''}
<h3>Claims by source, $m</h3>${bars([['River', r.bySub[0], PERIL[0]], ['Surface water', r.bySub[1], PERIL[1]], ['Coastal', r.bySub[2], PERIL[2]]], x => num(x, 1))}
${top.length ? `<h3>Hardest-hit counties, $m</h3>${bars(top.map(i => [d.name[i], r.loss[i], SCEN, `data-d="${i}"`]), x => num(x, 1))}` : ''}`
  $('foot').innerHTML = `<div class="key"><b>Modelled loss and rarity of the rain</b>${legend([['Loss', RAMP[4]], ['Rain over 1 in 10 years', '#2f8fd0'], ['1 in 2 to 10', '#244a72']])}<small>Column height: loss</small></div>`
}

// ---------- routing ----------
function bar() {
  $('mapbar').innerHTML = view === 'map' ? `<select id="metric" aria-label="Map shows">${Object.entries(METRICS).map(([k, m]) => `<option value="${k}" ${!state.image && k === state.metric ? 'selected' : ''}>${esc(m[0])}</option>`).join('')}<optgroup label="Satellite"><option value="img:bluemarble" ${state.image ? 'selected' : ''}>True colour</option></optgroup></select>${[['columns', 'Loss columns'], ['rivers', 'Rivers'], ['assets', 'Portfolio']].map(([k, n]) => `<label class="chip"><input type="checkbox" id="l-${k}" ${state.layers[k] ? 'checked' : ''}>${n}</label>`).join('')}`
    : view === 'cities' ? `<label class="chip"><input type="checkbox" id="l-record" ${state.record ? 'checked' : ''}>Past water</label>` : ''
}
$('mapbar').addEventListener('change', e => { const t = e.target; if (t.id === 'metric') { if (t.value.startsWith('img:')) state.image = t.value.slice(4); else { state.image = ''; state.metric = t.value } } else if (t.id === 'l-record') state.record = t.checked; else state.layers[t.id.slice(2)] = t.checked; save(); render() })
function render() {
  if (!sim) return
  if (view === 'map') { paintMap(); rightMap() } else if (view === 'portfolio') { paintMap(); rightPortfolio() } else if (view === 'assets') renderAssets(); else if (view === 'dashboard') { risk100 = M.atRisk(data, S, 100); dashboard() } else if (view === 'cities') renderCity(); else if (view === 'stress') renderStress()
}
function route() {
  const h = location.hash.slice(1) || 'map'; view = ['map', 'dashboard', 'portfolio', 'assets', 'cities', 'stress', 'method'].includes(h) && (h !== 'assets' || AV) ? h : 'map'; hideTip()
  document.querySelectorAll('nav a').forEach(a => a.getAttribute('href') === '#' + view ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'))
  $('app').hidden = view === 'method'; $('doc').hidden = view !== 'method'; $('app').classList.toggle('wide', view === 'dashboard'); $('dash').hidden = view !== 'dashboard'
  if (view === 'method') { $('doc').innerHTML = methodHtml({ d, data, M, base0, fin0, S0, events, REPORT, gbp, num, resLoss, TODAY0 }) + validationShell('us'); fillValidation(document.getElementById('validation')); return }
  left(); bar(); $('right').scrollTop = 0; $('foot').innerHTML = ''
  if (view === 'dashboard') { render(); background(); return }
  stage.show(view === 'cities' ? 'city' : 'india')
  if (view === 'cities') openCity(); else { if (view !== 'stress') stage.home(); else { const ev = ev0(); if (ev?.box) stage.fly((ev.box[0] + ev.box[2]) / 2, (ev.box[1] + ev.box[3]) / 2, 16); else stage.home() } render() }
}

async function start(saved) {
  if (saved?.p) { const { p, layers, ...rest } = saved; Object.assign(state, rest); Object.assign(state.p, p); Object.assign(state.layers, layers) }
  try {
    const names = ['counties', 'portfolio', 'cities', 'replays', 'rivers', ...(HAS_ASSETS ? ['assets'] : [])]; let done = 0; const say = t => { $('load').textContent = t }
    const all = await Promise.all(names.map(n => fetch(new URL(`data/us/${n}.json${typeof __BUILD__ === 'undefined' ? '' : '?v=' + __BUILD__}`, base)).then(r => { if (!r.ok) throw new Error(`${n}.json: ${r.status}`); return r.json() }).then(j => { say(`Loading data, ${++done} of ${names.length} files`); return j })))
    let rivers, reps, assets; [d, port, cities, reps, rivers, assets] = all; data = M.prepare(d, port); events = [...reps, ...SURGES]; if (!events.some(e => e.id === state.event)) state.event = events[0].id; if (!METRICS[state.metric]) state.metric = 'ratio'
    if (!AV_OK()) document.querySelector('nav a[href="#assets"]')?.remove()
    say('Building the terrain'); stage = new Stage($('gl'), $('labels'), base, GEO); await stage.loadIndia({ ...d, name: d.name }, rivers, null)
    for (const c of cities) stage.cityLabel(c, () => { state.city = c.n; state.source = c.kind === 'river' ? 'rain' : 'both'; location.hash = 'cities' })
    say(`Simulating ${num(YEARS)} years of floods in 3,108 counties`); base0 = await run(TODAY0); S0 = M.setup(data, TODAY0); fin0 = M.finance(base0, TODAY0, base0)
    AV = makeAV(assets); sim = await run({ ...state.p }); sim0 = adapted(state.p) ? await run({ ...state.p, defences: 0, suds: 0, resist: 0, resil: 0 }) : null; fin = M.finance(sim, state.p, base0); S = M.setup(data, state.p)
    stage.onpick = (i, e) => { if (view === 'assets') { const k = assetAt(e); if (k >= 0) { state.aid = k; renderAssets(); $('right').scrollTop = 0; return } state.adist = i; state.aid = -1; stage.select(i); renderAssets(); $('right').scrollTop = 0; return } if (view === 'map') pickDistrict(i === state.sel ? -1 : i); else if (view === 'portfolio' && i >= 0) { const near = data.byLad[i]; if (near.length) pickAsset(near.sort((a, b) => sim.aal[b] - sim.aal[a])[0]) } }
    stage.onhover = (i, e) => { if (view === 'assets' && AV) { const k = assetAt(e); $('gl').style.cursor = k >= 0 ? 'pointer' : ''; if (k >= 0) return showTip(AV.tip(k, S, S0), e.clientX, e.clientY) } if (i < 0 || view === 'cities') return hideTip(); showTip(`<b>${esc(d.name[i])}</b><span>${view === 'map' ? `${esc(METRICS[state.metric][0])}: ${METRICS[state.metric][2](values[i])}` : view === 'stress' ? `Modelled loss: ${gbp(values[i])}` : view === 'assets' ? (n => n ? `${n} asset${n === 1 ? '' : 's'} here. Click a dot for one, or the area to list them` : 'No assets of this kind here')(AV?.count(i, state.acls) ?? 0) : `${data.byLad[i].length} sample buildings. Click for the riskiest`}</span>`, e.clientX, e.clientY) }
    $('load').hidden = true; addEventListener('hashchange', route); route()
  } catch (e) { console.error(e); $('load').textContent = `The map could not start: ${e.message}. Reload to try again.` }
}
let saved; try { saved = JSON.parse(localStorage.getItem('us-flood-risk')) } catch {}
window.claude?.hot?.snapshot?.(() => state)
window.claude?.hot?.ready ? window.claude.hot.ready(x => start(x?.p ? x : saved)) : start(saved)
