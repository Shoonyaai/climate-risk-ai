import { validationShell, fillValidation } from './validation.js'
import { Stage, assess } from './stage.js'
import * as M from './model.js'
import { num, inr, short, pct, signed, esc, sum } from './format.js'
import { PERIL, TODAY, SCEN, bars, pairs, line, legend, showTip, hideTip } from './charts.js'
import { methodHtml } from './method.js'
import * as K from './risk.js'
import { assetView } from './assetview.js'
import { DESIGN, DESIGN_NOTE } from './assets.js'

const $ = id => document.getElementById(id), base = new URL('./', document.baseURI).href
const RAMP = ['#3a2c6b', '#5b2d86', '#8a2f8c', '#bb3c83', '#e65a72', '#fb8b62', '#ffc98a']
const state = { p: { ...M.DEFAULTS }, metric: 'ratio', image: '', layers: { columns: true, rivers: true, storms: false, sensors: false }, sel: -1, city: 'Mumbai', rp: 100, source: 'both', record: false, event: 'fani', day: 99, acls: -1, adist: -1, aid: -1 }
let data, d, o, cities, replays, AV, S, S0, stage, base0, sim, sim0, fin, fin0, view = 'india', busy = true, twin, grid = null

// ---------- simulation worker: only the newest request matters ----------
const worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' }); worker.postMessage({ base })
let seq = 0; const waiting = new Map()
worker.onmessage = ({ data: m }) => { const w = waiting.get(m.id); waiting.delete(m.id); m.error ? w[1](new Error(m.error)) : w[0](m.sim) }
const run = (p, opt) => new Promise((ok, no) => { waiting.set(++seq, [ok, no]); worker.postMessage({ id: seq, p, opt }) })
let running = false, queued = false
async function simulate() {
  if (running) { queued = true; return }
  running = busy = true; $('right').classList.add('busy')
  try { do { queued = false; const p = { ...state.p }; sim = await run(p); sim0 = p.protection || p.building ? await run({ ...p, protection: 0, building: 0 }) : null } while (queued) } finally { running = busy = false; $('right').classList.remove('busy') }
  fin = M.finance(sim, state.p, base0); S = M.setup(data, state.p); render()
}
let timer; const change = () => { save(); grid = null; clearTimeout(timer); if (view === 'india' || view === 'assets') timer = setTimeout(simulate, 160); else { stale = true; render() } }
let stale = false
const save = () => { try { localStorage.setItem('india-climate-risk', JSON.stringify(state)) } catch {} }

// ---------- map metrics ----------
const tot = (s, i) => s.econ.reduce((a, e) => a + e[i], 0), cl = (s, i) => s.gross.reduce((a, e) => a + e[i], 0)
const premium = i => cl(sim, i) * (fin.premium / fin.aal) / Math.max(1e-9, sim.distInsured[i]) * 1000
const METRICS = {
  ratio: ['Expected yearly loss, per ₹1,000 of assets', i => tot(sim, i) / sim.distValue[i] * 1000, x => num(x, x < 10 ? 1 : 0)],
  loss: ['Expected yearly loss, ₹ crore', i => tot(sim, i), x => num(x)],
  p100: ['1-in-100-year loss, ₹ crore', i => sim.p100[i], x => num(x)],
  change: ['Change in yearly loss from today, %', i => (tot(sim, i) / Math.max(.01, tot(base0, i)) - 1) * 100, x => num(x)],
  claims: ['Expected insured claims a year, ₹ crore', i => cl(sim, i), x => num(x, x < 10 ? 1 : 0)],
  premium: ['Technical premium, per ₹1,000 insured', premium, x => num(x, x < 10 ? 1 : 0)],
  gap: ['Uninsured yearly loss, ₹ crore', i => tot(sim, i) - cl(sim, i), x => num(x)],
  rain: ['1-in-100-year 5-day rain, mm', i => M.level(d.gF[i], 100) * (1 + sim.climate.rain[i] / 100), x => num(x)],
  hot: ['Days above 40°C a year', i => Math.max(0, d.hd40[i] + sim.climate.hd40[i]), x => num(x)],
  rating: ['Risk rating, A (very low) to E (very high)', i => K.grade(tot(sim, i) / sim.distValue[i] * 100, CUTS), x => K.GRADES[x] ?? ''],
  dry: ['Monsoon shortfall in a 1-in-10 dry year, % (1981–2024)', i => 128 * d.jcv[i], x => num(x)],
}
const CUTS = [.1, .2, .35, .5] // expected yearly loss, % of assets: A under 0.1%, E 0.5% or more
function classes(v) { const s = [...v].sort((a, b) => a - b), r2 = x => { if (!x) return 0; const m = 10 ** (Math.floor(Math.log10(Math.abs(x))) - 1); return Math.round(x / m) * m }; return [1, 2, 3, 4, 5, 6].map(k => r2(M.quantile(s, k / 7))) }
const colour = (v, b) => b[0] === .5 ? v.map(gradeColour) : v.map(x => RAMP[b.filter(t => x >= t).length])
const GRADE_C = [RAMP[0], RAMP[2], RAMP[3], RAMP[4], RAMP[6]], gradeColour = g => GRADE_C[g]
const gradeKey = note => `<div class="key"><b>Risk rating: expected yearly loss as a share of assets</b><div>${GRADE_C.map(c => `<i style="background:${c}"></i>`).join('')}</div><div>${K.GRADES.map((g, k) => `<span>${g} ${k ? `≥${CUTS[k - 1]}%` : `<${CUTS[0]}%`}</span>`).join('')}</div>${note ? `<small>${note}</small>` : ''}</div>`
const key = (title, b, f, note = '') => `<div class="key"><b>${esc(title)}</b><div>${RAMP.map(c => `<i style="background:${c}"></i>`).join('')}</div><div>${RAMP.map((_, i) => `<span>${i ? f(b[i - 1]) : ''}</span>`).join('')}</div>${note ? `<small>${note}</small>` : ''}</div>`
let values = []
function paintIndia() {
  const [title, fn] = METRICS[state.metric]; values = d.name.map((_, i) => fn(i)); const b = state.metric === 'rating' ? [.5, 1, 2, 3, 4, 5] : classes(values); stage.paint(colour(values, b)); stage.imagery(state.image); stage.track(null)
  const loss = d.name.map((_, i) => tot(sim, i)); stage.columns(state.layers.columns ? loss : null, Math.max(4000, Math.max(...d.name.map((_, i) => tot(base0, i))) * 1.6))
  stage.rivers.visible = state.layers.rivers; stage.storms.visible = state.layers.storms; stage.sensors(o.sensors, state.layers.sensors ? o.sensors.map(s => reading(s).alert ? '#ff5c8a' : '#ffffff') : null); stage.select(state.sel)
  const IMG = { bluemarble: 'NASA Blue Marble, true colour', ndvi: 'Vegetation index, MODIS Terra, September 2024', lst: 'Daytime land surface temperature, MODIS Terra, May 2024' }
  const note = [state.layers.columns && 'Column height: expected yearly loss in rupees, largest districts only', state.layers.sensors && 'Dots: real weather stations, river points and tide gauges. Pink: last year\'s wettest day passed the station\'s 1-in-10-year level'].filter(Boolean).join('. ')
  $('foot').innerHTML = state.image ? `<div class="key"><b>${IMG[state.image]}</b>${note ? `<small>${note}</small>` : ''}</div>` : state.metric === 'rating' ? gradeKey(note) : key(title, b, METRICS[state.metric][2], note)
}

// ---------- real stations: NOAA GHCN-Daily weather stations, GloFAS river points, PSMSL tide gauges ----------
const KIND = { rain: 'Weather station', aws: 'Weather station', river: 'River point, GloFAS', tide: 'Tide gauge' }
const MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '), day = s => { const [y, m, dd] = s.split('-'); return `${+dd} ${MON[m - 1]} ${y}` }
function reading(s) {
  const [k, , , , , x] = s
  if (k === 'rain' || k === 'aws') {
    const v = k === 'rain' ? x.prcp : x.tmax, u = k === 'rain' ? ' mm' : '°C'
    return { text: `${k === 'rain' ? 'Wettest' : 'Hottest'} day in ${v.latest_year}: ${num(v.latest_max)}${u}, ${day(v.latest_max_date)}<small>record ${num(v.record)}${u}, ${day(v.record_date)}; ${v.years} full years</small>`, alert: v.latest_max >= v.p90 }
  }
  if (k === 'river') return { text: `Typical ${MON[new Date().getMonth()]} flow ${num(x.m[new Date().getMonth()])} m³/s<small>highest ${num(x.max)} m³/s, in ${x.ymax}</small>`, alert: false }
  return { text: x.trend == null ? 'Too few years to show a trend' : `Sea level ${x.trend >= 0 ? 'rising' : 'falling'} ${num(Math.abs(x.trend), 1)} mm a year<small>${x.years} years of record</small>`, alert: false }
}

// ---------- left panel ----------
const range = (k, label, min, max, step, f) => `<label class="range"><span>${label}<b data-v="${k}">${f(state.p[k])}</b></span><input id="p-${k}" type="range" min="${min}" max="${max}" step="${step}" value="${state.p[k]}" data-p="${k}"></label>`
const F = { year: x => x, cycloneFreq: x => signed(x), protection: x => pct(x), building: x => pct(x), growth: x => `${pct(x, 1)} a year`, cover: x => `${num(x, 1)}× today`, deductible: x => pct(x, 1), attach: x => `1 in ${x} years`, exhaust: x => `1 in ${x} years`, expense: x => pct(x), capital: x => pct(x) }
const PRE = { today: ['Today', { ...M.TODAY }], mid: ['2050, middle path', { ssp: 1, year: 2050 }], high: ['2080, very high', { ssp: 3, year: 2080 }], adapt: ['2050, adapted', { ssp: 1, year: 2050, protection: 60, building: 60, cover: 2.5 }] }
const scenario = () => `<h2>Scenario</h2><div class="seg two">${Object.entries(PRE).map(([k, [n]]) => `<button type="button" data-pre="${k}">${n}</button>`).join('')}</div>
<h3>Emissions pathway</h3><div class="seg two">${M.SSPS.map(([n, t], i) => `<button type="button" data-set="ssp" data-val="${i}" aria-pressed="${state.p.ssp === i}">${n}<small>${t}</small></button>`).join('')}</div>${range('year', 'Year', 2025, 2090, 5, F.year)}
<h3>Climate model range</h3><div class="seg three">${['Low', 'Median', 'High'].map((n, i) => `<button type="button" data-set="spread" data-val="${i}" aria-pressed="${state.p.spread === i}">${n}</button>`).join('')}</div>`
const levers = () => `<details open><summary>Adaptation</summary>${range('protection', 'Extra flood protection', 0, 100, 5, F.protection)}${view === 'india' ? range('building', 'Weak housing upgraded', 0, 100, 5, F.building) : ''}</details>`
const terms = () => `<details ${view === 'india' ? 'open' : ''}><summary>Insurance terms</summary>${range('cover', 'Insurance take-up', .5, 8, .5, F.cover)}${range('deductible', 'Deductible, share of sum insured', 0, 10, .5, F.deductible)}${range('attach', 'Reinsurance starts at', 2, 25, 1, F.attach)}${range('exhaust', 'Reinsurance runs out at', 30, 250, 10, F.exhaust)}${range('expense', 'Expenses, share of premium', 5, 45, 1, F.expense)}${range('capital', 'Cost of capital', 2, 20, 1, F.capital)}</details>
<details><summary>Exposure and storms</summary>${range('growth', 'Real growth in asset value', 0, 7, .5, F.growth)}${range('cycloneFreq', 'Number of cyclones', -40, 60, 5, F.cycloneFreq)}</details>`
function left() {
  const keep = $('left').scrollTop
  if (view === 'india' || view === 'assets') $('left').innerHTML = scenario() + levers() + (view === 'india' ? terms() : '')
  else if (view === 'cities') $('left').innerHTML = `<h2>City</h2><div class="seg two">${cities.map(c => `<button type="button" data-city="${c.n}" aria-pressed="${c.n === state.city}">${c.n}</button>`).join('')}</div>
<h3>Flood size</h3><div class="seg many">${[2, 5, 10, 25, 50, 100, 200, 500].map(r => `<button type="button" data-rp="${r}" aria-pressed="${r === state.rp}" aria-label="1 in ${r} years">${r}</button>`).join('')}</div><p class="note">Return period in years. 100 means a 1% chance each year.</p>
<h3>Water from</h3><div class="seg three">${[['rain', 'Rain, river'], ['sea', 'Sea'], ['both', 'Both']].map(([k, n]) => `<button type="button" data-src="${k}" aria-pressed="${k === state.source}" ${k !== 'rain' && city().kind === 'river' ? 'disabled' : ''}>${n}</button>`).join('')}</div><div style="height:26px"></div>` + scenario().replace(/<div class="seg two">.*?<\/div>/s, '') + levers()
  else $('left').innerHTML = `<h2>Past events</h2><p class="note">Real tracks and daily rain, replayed on today's buildings and insurance.</p><div class="seg" style="margin-top:14px">${replays.map(e => `<button type="button" data-event="${e.id}" aria-pressed="${e.id === state.event}">${e.title}<small>${e.year}</small></button>`).join('')}</div>`
  $('left').scrollTop = keep
}
const city = () => cities.find(c => c.n === state.city) ?? cities[0]
$('left').addEventListener('input', e => { const k = e.target.dataset.p; if (!k) return; state.p[k] = +e.target.value; $('left').querySelector(`[data-v="${k}"]`).textContent = F[k](state.p[k]); change() })
// The lookalike estimate form in the Assets view
document.addEventListener('submit', async e => { if (e.target.id !== 'estf') return; e.preventDefault(); if (AV && await AV.submitEstimate(e.target)) { state.aid = -2; renderAssets(); $('right').scrollTop = 0 } })
document.addEventListener('click', e => {
  const b = e.target.closest('button,[data-d]'); if (!b) return; const t = b.dataset
  if (b.id === 'rungrid') return runGrid()
  if (t.set) { state.p[t.set] = +t.val; left(); change() } else if (t.pre) { Object.assign(state.p, t.pre === 'today' ? M.TODAY : { ...M.DEFAULTS, ...PRE[t.pre][1] }); left(); change() }
  else if (t.city) { state.city = t.city; if (city().kind === 'river' ) state.source = 'rain'; else if (state.source === 'rain') state.source = 'both'; openCity() } else if (t.rp) { state.rp = +t.rp; left(); render() } else if (t.src) { state.source = t.src; left(); render() }
  else if (t.event) openEvent(t.event); else if (t.ac) { state.acls = +t.ac; state.aid = -1; render() } else if (t.x) pickReal(+t.x, true); else if (t.ad) { state.adist = +t.ad; stage.select(-1); render() } else if (t.d) pickDistrict(+t.d, true); else if (t.cam) t.cam === 'home' ? stage.home() : stage.zoom(t.cam === 'in' ? .75 : 1.33) ; save()
})

// ---------- India results ----------
const delta = (a, b) => { const x = (a / b - 1) * 100; return `<small class="${x > .5 ? 'up' : x < -.5 ? 'down' : ''}">${Math.abs(x) < .5 ? 'same as today' : `${signed(x)} from today`}</small>` }
const where = () => state.p.year === 2025 ? 'today' : `in ${state.p.year}, ${M.SSPS[state.p.ssp][0]}`
const RP = [2, 3, 4, 5, 7, 10, 15, 20, 30, 40, 50, 75, 100, 150, 200, 250]
function rightIndia() {
  const R = $('right'), peril = M.PERILS.map((n, k) => [n, sum(base0.econ[k]), sum(sim.econ[k])]), prop = s => 1 - sum(s.lp.slice(0, 3).map(l => sum(l[1]))) / sum(s.lp.slice(0, 3).map(l => sum(l[0])))
  if (state.sel >= 0) return district(state.sel)
  const top = d.name.map((n, i) => i).sort((a, b) => values[b] - values[a]).slice(0, 10), fm = METRICS[state.metric][2]
  const ep = K.epTable(sim.yG, sim.yO, [5, 10, 25, 50, 100, 200, 250]), p100 = K.exceed(K.sorted(sim.yG), fin0.pml(100)), rated = K.tally(d.name.map((_, i) => tot(sim, i) / sim.distValue[i] * 100), CUTS)
  const adapt = sim0 && K.adaptation(K.sorted(sim0.yE).reduce((a, b) => a + b, 0) / sim0.years - fin.econ, 0, 30, 8)
  R.innerHTML = `<h2>Expected yearly loss ${where()}</h2><p class="big">${inr(fin.econ)}</p><p>${delta(fin.econ, fin0.econ)}</p>
<dl><div><dt>Insured claims a year</dt><dd>${inr(fin.aal)}${delta(fin.aal, fin0.aal)}</dd></div><div><dt>1-in-100-year claims</dt><dd>${inr(fin.pml(100))}${delta(fin.pml(100), fin0.pml(100))}</dd></div><div><dt>Technical premium</dt><dd>${inr(fin.premium)}${delta(fin.premium, fin0.premium)}</dd></div><div><dt>Property loss uninsured</dt><dd>${pct(prop(sim) * 100)}<small>${pct(prop(base0) * 100)} today</small></dd></div></dl>
<h3>Loss by hazard, ₹ crore a year</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}${pairs(peril, x => num(x))}
<h3>Claims by return period</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}<div id="ep"></div><p class="note">Yearly insured claims, ₹ crore. The band is the reinsurance layer, fixed in rupees at today's climate.</p>
<h3>Return periods</h3><div class="scroll"><table><tr><th>1 in … years</th><th class="n">Chance a year</th><th class="n">Biggest event</th><th class="n">Year total</th><th class="n">Average beyond</th></tr>${ep.map(r => `<tr><td>${r.rp}</td><td class="n">${pct(r.p, r.p < 1 ? 1 : 0)}</td><td class="n">${num(r.oep)}</td><td class="n">${num(r.aep)}</td><td class="n">${num(r.tvar)}</td></tr>`).join('')}</table></div><p class="note">Insured claims in the scenario, ₹ crore. Biggest event (OEP) is the largest single storm or monsoon season in a year; it sets per-event reinsurance. Year total (AEP) adds every event and sets annual covers and capital. Average beyond (TVaR) is the mean of all years worse than that return period.</p>
<h3>Chance of a 1-in-100 year, over time</h3><table><tr><th>Within</th><th class="n">Today's climate</th><th class="n">Scenario</th></tr>${[10, 25, 30, 50].map(n => `<tr><td>${n} years</td><td class="n">${pct(K.multiYear(.01, n) * 100)}</td><td class="n">${pct(K.multiYear(p100, n) * 100)}</td></tr>`).join('')}</table><p class="note">Chance of at least one year with claims above ${inr(fin0.pml(100))}, today's 1-in-100-year level: 1 − (1 − p)ⁿ. In this scenario that level is passed in ${pct(p100 * 100, 1)} of years, so it is a 1-in-${num(1 / Math.max(p100, 1e-4))}-year total.</p>
${adapt ? `<h3>What adaptation saves</h3><dl style="margin-top:8px"><div><dt>Loss avoided a year</dt><dd>${inr(adapt.avoided)}<small>${pct(adapt.avoided / sim0.yE.reduce((a, b) => a + b, 0) * sim0.years * 100)} of the loss without it</small></dd></div><div><dt>Break-even investment</dt><dd>${inr(adapt.breakEven)}<small>value of 30 years of avoided loss at 8%</small></dd></div></dl><p class="note">Compared with the same scenario without extra flood protection or housing upgrades. Spending less than the break-even amount on these measures pays for itself in avoided damage.</p>` : ''}
<h3>Districts by risk rating</h3>${bars(K.GRADES.map((g, k) => [`${g}, ${K.GRADE_NOTE[k].toLowerCase()}`, rated[k], GRADE_C[k]]), x => `${num(x)} districts`)}<p class="note">Expected yearly loss as a share of district assets: A under ${CUTS[0]}%, B to ${CUTS[1]}%, C to ${CUTS[2]}%, D to ${CUTS[3]}%, E above. Pick "Risk rating" on the map to see them.</p>
<h3>Every pathway and year</h3><div id="grid">${gridHtml()}</div>
<h3>Who pays, ₹ crore a year</h3><table><tr><th></th><th class="n">Today</th><th class="n">Scenario</th></tr>${[['Insurers, after reinsurance', fin0.net, fin.net], ['Reinsurers', fin0.ceded, fin.ceded], ['Households, firms and farms', fin0.econ - fin0.aal, fin.econ - fin.aal]].map(([n, a, b]) => `<tr><td>${n}</td><td class="n">${num(a)}</td><td class="n">${num(b)}</td></tr>`).join('')}<tr><td>Chance a year uses up the layer</td><td class="n">${pct(fin0.burnout * 100, 1)}</td><td class="n">${pct(fin.burnout * 100, 1)}</td></tr></table>
<h3>By line of business, ₹ crore a year</h3><table><tr><th></th><th class="n">Loss</th><th class="n">Claims</th><th class="n">Claims, % of sum insured</th></tr>${M.LINES.map((n, l) => `<tr><td>${n}</td><td class="n">${num(sum(sim.lp[l][0]))}</td><td class="n">${num(sum(sim.lp[l][1]))}</td><td class="n">${pct(sum(sim.lp[l][1]) / sim.insured[l] * 100, 2)}</td></tr>`).join('')}</table>
<h3>Highest districts: ${esc(METRICS[state.metric][0].split(',')[0].toLowerCase())}</h3>${bars(top.map(i => [d.name[i], values[i], SCEN, `data-d="${i}"`]), fm)}<p class="note">${esc(METRICS[state.metric][0])}. Select a district here or on the map for detail.</p>`
  const q0 = M.curve(base0.yG), yf = x => num(x)
  line($('ep'), { log: true, xt: [2, 5, 10, 25, 50, 100, 250], xf: (x, l) => l ? `1 in ${x} years` : x, yf: (x, l) => l ? inr(x) : short(x).replace(' cr', ''), label: 'Insured claims against return period, today and in the scenario', band: [fin.attach, fin.exhaust, 'Reinsured layer'], series: [{ name: 'Today', color: TODAY, pts: RP.map(r => [r, q0(r)]) }, { name: 'Scenario', color: SCEN, pts: RP.map(r => [r, fin.pml(r)]) }] })
}
// Expected yearly loss for 4 pathways x 3 years, at 1,000 simulated years each (fewer than the main run, so a little noisier)
function gridHtml() {
  const Y = [2030, 2050, 2080]
  if (!grid) return `<button type="button" class="act" id="rungrid">Compare 12 futures</button><p class="note">Runs every emissions pathway for 2030, 2050 and 2080 with your other settings. Takes a few seconds.</p>`
  if (grid === 'busy') return `<p class="note">Simulating 12 futures</p>`
  const v = grid.v, lo = Math.min(...v.flat()), hi = Math.max(...v.flat())
  return `<div class="scroll"><table class="heat"><tr><th>Expected yearly loss</th>${Y.map(y => `<th class="n">${y}</th>`).join('')}</tr>${M.SSPS.map(([n], s) => `<tr><td>${n}</td>${Y.map((_, k) => { const x = v[s][k], t = (x - lo) / Math.max(1e-9, hi - lo); return `<td class="n" style="background:${RAMP[Math.round(t * 3)]}">${short(x)}<small>${signed((x / grid.today - 1) * 100)}</small></td>` }).join('')}</tr>`).join('')}</table></div><p class="note">Change against today's ${short(grid.today)}. Your current adaptation, growth and insurance settings apply to every cell.</p>`
}
async function runGrid() {
  grid = 'busy'; if ($('grid')) $('grid').innerHTML = gridHtml(); const p = { ...state.p }, out = []
  for (let s = 0; s < 4; s++) { const r = []; for (const y of [2030, 2050, 2080]) { const x = await run({ ...p, ssp: s, year: y }, { years: 1000 }); r.push(x.yE.reduce((a, b) => a + b, 0) / x.years) } out.push(r) }
  grid = { v: out, today: fin0.econ }; if ($('grid')) $('grid').innerHTML = gridHtml()
}
function pickDistrict(i, fly) { state.sel = i; stage.select(i); if (i >= 0 && fly && view === 'india') stage.fly(d.lon[i], d.lat[i]); if (view === 'india') { rightIndia(); $('right').scrollTop = 0 } save() }
function district(i) {
  const c = sim.climate, c0 = base0.climate, r100 = M.level(d.gF[i], 100), near = o.sensors.map((s, k) => [s, k, Math.hypot(s[1] - d.lon[i], s[2] - d.lat[i])]).sort((a, b) => a[2] - b[2]).slice(0, 5), gap = Math.max(0, M.returnPeriod([d.gF[i][0] * (1 + c.rain[i] / 100), d.gF[i][1] * (1 + c.rain[i] / 100), d.gF[i][2]], r100 * (1 + c0.rain[i] / 100)))
  const rows = [['1-in-100-year 5-day rain', x => r100 * (1 + x.rain[i] / 100), 'mm'], ['Hottest week, 1 in 10 years', x => M.level(d.gH[i], 10) + x.tmax[i], '°C', 1], ['Days above 40°C', x => Math.max(0, d.hd40[i] + x.hd40[i]), ''], ['Yearly rain change since 1995–2014', x => x.pr[i], '%', 1]]; if (d.low[i] > 0) rows.push(['Sea level since 1995–2014', x => x.slr[i] * 100, 'cm'])
  const br = { hit: sim.basis.hit[i], false: sim.basis.false[i], miss: sim.basis.miss[i] }, g = K.grade(tot(sim, i) / sim.distValue[i] * 100, CUTS)
  $('right').innerHTML = `<button type="button" class="act" data-d="-1">All India</button><h2 style="margin-top:14px">${esc(d.name[i])}</h2><p class="soft">${esc(d.state[i])}. About ${num(d.pop[i] / 1e5, 1)} lakh people, ${pct(d.urban[i] * 100)} urban</p><p class="big">${inr(tot(sim, i))}</p><p>expected loss a year ${where()} ${delta(tot(sim, i), Math.max(1e-6, tot(base0, i)))}</p><p class="grade"><b style="background:${GRADE_C[g]};color:${g > 2 ? "#06182b" : "#fff"}">${K.GRADES[g]}</b>${K.GRADE_NOTE[g]} risk: ${pct(tot(sim, i) / sim.distValue[i] * 100, 2)} of assets lost in an average year</p>
<dl><div><dt>Insured claims a year</dt><dd>${inr(cl(sim, i))}</dd></div><div><dt>1-in-100-year loss</dt><dd>${inr(sim.p100[i])}</dd></div><div><dt>Technical premium</dt><dd>₹${num(premium(i), 2)}<small>per ₹1,000 insured</small></dd></div><div><dt>Assets and crops</dt><dd>${inr(sim.distValue[i])}<small>GEM costs, census</small></dd></div></dl>
<h3>Loss by hazard, ₹ crore a year</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}${pairs(M.PERILS.map((n, k) => [n, base0.econ[k][i], sim.econ[k][i]]), x => num(x, x < 10 ? 1 : 0))}
<h3>Hazard</h3><table><tr><th></th><th class="n">Today</th><th class="n">Scenario</th></tr>${rows.map(([n, f, u, k = 0]) => `<tr><td>${n}</td><td class="n">${num(f(c0), k)}${u && (u === '%' || u === '°C' ? u : ' ' + u)}</td><td class="n">${num(f(c), k)}${u && (u === '%' || u === '°C' ? u : ' ' + u)}</td></tr>`).join('')}</table>${state.p.year > 2025 ? `<p class="note">Today's 1-in-100-year rain becomes a 1-in-${num(gap)}-year rain.</p>` : ''}
<h3>Rainfall-trigger cover</h3><p class="note" style="margin-top:4px">Pays from ${num(M.level(d.gF[i], 10))} mm of rain in 5 days, in full at ${num(r100)} mm. No loss survey is needed.</p><dl style="margin-top:10px"><div><dt>Fair price today</dt><dd>${pct(base0.para[i] * 100, 2)}<small>of the payout limit</small></dd></div><div><dt>Fair price, scenario</dt><dd>${pct(sim.para[i] * 100, 2)}<small>of the payout limit</small></dd></div><div><dt>Payouts with a real flood loss</dt><dd>${br.hit + br.false > 0 ? pct(br.hit / (br.hit + br.false) * 100) : 'No payouts'}<small>scenario</small></dd></div><div><dt>Flood years with no payout</dt><dd>${pct(br.miss * 100, 1)}<small>chance a year</small></dd></div></dl><p class="note">Basis risk: the gap between what the trigger pays and what was lost. A flood loss here is over 0.1% of district assets.</p>
<h3>Monthly rain, mm</h3><div id="mon"></div><h3>Nearest stations</h3><table>${near.map(([s]) => { const r = reading(s); return `<tr><td>${KIND[s[0]]}<small>${esc(s[4])}${s[3] === i ? '' : `, ${esc(d.name[s[3]] ?? '')}`}</small></td><td class="n">${r.text}${r.alert ? '<br><b class="up">Over alert level</b>' : ''}</td></tr>` }).join('')}</table>`
  const MN = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '); line($('mon'), { height: 150, xt: [0, 2, 4, 6, 8, 10], xf: x => MN[x], yf: x => num(x), label: 'Average monthly rainfall, 1981 to 2024', series: [{ name: 'Average, 1981–2024', color: TODAY, pts: d.mr[i].map((v, m) => [m, v]) }] })
}

// ---------- city ----------
async function openCity() { left(); $('right').innerHTML = `<h2>${state.city}</h2><p class="note">Loading terrain and satellite image</p>`; $('foot').innerHTML = ''; const t = await stage.loadCity(city()); if (!t) return; twin = t; if (view === 'cities') { stage.home(); render() } }
function renderCity() {
  if (!twin || twin.c.n !== state.city) return
  const c = twin.c, p = state.p, ded = p.deductible / 100, at = (q, r) => M.cityHazard(data, c, q, r, state.source), h = at(p, state.rp), h0 = at(M.TODAY, state.rp), r = stage.flood(h, ded), r0 = assess(twin, h0, ded); stage.record(state.record)
  let seen = 0, land = 0; for (const x of twin.occ) if (x !== 255) { land++; if (x > 3) seen++ }
  const rps = [2, 5, 10, 25, 50, 100, 200, 500], cur = q => rps.map(x => [x, assess(twin, at(q, x), ded).loss])
  $('right').innerHTML = `<h2>${c.n}: 1-in-${state.rp}-year flood ${where()}</h2><p class="big">${pct(r.loss / r.value * 100, 1)}</p><p>of the sampled buildings' value lost <small>${pct(r0.loss / r0.value * 100, 1)} with today's climate</small></p>
<dl><div><dt>Buildings flooded</dt><dd>${num(r.hit)}<small>of ${num(c.a.length)} real buildings sampled, ${num(r0.hit)} today</small></dd></div><div><dt>Land under water</dt><dd>${pct(r.wet * 100, 1)}</dd></div><div><dt>Sample loss</dt><dd>${inr(r.loss)}<small>${inr(r0.loss)} today</small></dd></div><div><dt>Claims if all insured</dt><dd>${inr(r.claims)}<small>after ${pct(p.deductible, 1)} deductible</small></dd></div></dl>
<h3>Water levels</h3><table>${state.source !== 'sea' ? `<tr><td>Rain in 5 days</td><td class="n">${num(h.rain)} mm</td></tr><tr><td>Flood stage above local low ground</td><td class="n">${num(h.stage, 1)} m</td></tr>` : ''}${h.sea ? `<tr><td>Sea level at the coast, tide and surge</td><td class="n">${num(h.sea, 1)} m</td></tr><tr><td>Of which sea level rise since 1995–2014</td><td class="n">${num(h.slr * 100)} cm</td></tr>` : ''}</table>
<h3>Flooded buildings by depth</h3>${bars([['Under 0.5 m', r.depths[0]], ['0.5 to 1 m', r.depths[1]], ['1 to 2 m', r.depths[2]], ['Over 2 m', r.depths[3]]].map(x => [...x, PERIL[0]]), x => num(x))}
<h3>Loss by flood size</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}<div id="cc"></div><p class="note">${pct(seen / land * 100, 1)} of this land has been seen under water at least once by Landsat between 1984 and 2021. Turn on "Past water" to compare it with the model.</p><p class="note">Terrain, water record and satellite image are real. Buildings are synthetic, placed where the image looks built up. Terrain height is exaggerated 4 times.</p>`
  line($('cc'), { log: true, xt: [2, 10, 50, 200], xf: (x, l) => l ? `1 in ${x} years` : x, yf: (x, l) => l ? inr(x) : num(x), label: 'Sample loss by return period', mark: [state.rp, r.loss, SCEN], series: [{ name: 'Today', color: TODAY, pts: cur(M.TODAY) }, { name: 'Scenario', color: SCEN, pts: cur(p) }] })
  $('foot').innerHTML = `<div class="key"><b>Flood depth and building damage</b>${legend([['Shallow', '#9ed9ff'], ['1 m', '#338cf2'], ['3 m or more', '#0d339e']])}${legend([['No damage', '#e9f3fb'], ['Under 15%', '#ffc2d2'], ['15 to 35%', '#ff5c8a'], ['Over 35%', '#c0164f']])}${state.record ? '<small>Pink ground: land seen under water by satellite, brighter means more often</small>' : ''}</div>`
}

// ---------- events ----------
const REPORT = { fani: [24176, 'damage and loss in Odisha, state assessment'], amphan: [100000, 'loss in West Bengal, state estimate cited by Aon'], tauktae: [21000, 'damage of $2.87 billion, Down To Earth'], kerala18: [26720, 'damage and loss, 2018 needs assessment'], chennai15: [14500, 'economic loss of $2.2 billion, Swiss Re'] }
let play = null, ev, lastDay = -1
const dayCount = () => ev.rain.length, reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
function openEvent(id) { state.event = id; stop(); ev = replays.find(e => e.id === id) ?? replays[0]; state.day = dayCount(); lastDay = -1; left(); stage.track(ev.track); const r = M.replay(data, M.TODAY, ev), k = [...r.loss.keys()].sort((a, b) => r.loss[b] - r.loss[a]).slice(0, 5); stage.fly(sum(k.map(i => d.lon[i])) / 5, sum(k.map(i => d.lat[i])) / 5, 13); timeline(); render() }
function stop() { if (play) { stage.tickers.delete(play); play = null; const b = $('play'); if (b) b.textContent = 'Play' } }
function timeline() {
  $('foot').innerHTML = `<div class="time"><button type="button" id="play">Play</button><input id="day" type="range" min="0" max="${dayCount()}" step="0.05" value="${state.day}" aria-label="Day of the event"><b id="when"></b></div>`
  $('day').oninput = e => { stop(); state.day = +e.target.value; tick() }
  $('play').onclick = () => { if (play) return stop(); if (state.day >= dayCount() - .01) state.day = 0; $('play').textContent = 'Pause'; play = dt => { state.day = Math.min(dayCount(), state.day + dt * (reduced ? 3 : dayCount() > 15 ? 1.6 : .9)); $('day').value = state.day; tick(dt); if (state.day >= dayCount()) stop() }; stage.tickers.add(play) }
}
function tick(dt = 0) { const v = stage.stormAt(state.day, dt), [y, m, q] = ev.start.split('-').map(Number), t = new Date(y, m - 1, q + Math.min(dayCount() - 1, Math.floor(state.day))); $('when').textContent = t.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) + (v && state.day < dayCount() ? `, ${Math.round(v * 1.852)} km/h` : ''); const k = Math.floor(state.day * 4); if (k !== lastDay) { lastDay = k; renderEvent() } }
let evBreaks
function renderEvent() {
  const r = M.replay(data, M.TODAY, ev, state.day - .001), end = M.replay(data, M.TODAY, ev); values = [...r.loss]; const pos = [...end.loss].filter(x => x > 1); evBreaks = classes(pos.length > 7 ? pos : [1, 2, 3, 4, 5, 6, 7, 8])
  const day = Math.min(dayCount() - 1, Math.max(0, Math.floor(state.day - .001))), wet = ev.rain[day]; stage.paint(values.map((x, i) => x > 1 ? RAMP[evBreaks.filter(t => x >= t).length] : wet[i] > 60 ? '#2f8fd0' : wet[i] > 20 ? '#386f99' : wet[i] > 5 ? '#244a72' : '#1a2740')); stage.columns(values, Math.max(...end.loss) * 1.15); stage.imagery(''); stage.rivers.visible = true; stage.storms.visible = false; stage.select(-1)
  const g = o.sensors.filter(s => s[0] === 'rain'), over = g.map(s => r.r5[s[3]] >= M.level(d.gF[s[3]], 10)); let gi = 0; stage.sensors(o.sensors, o.sensors.map(s => s[0] === 'rain' ? (over[gi++] ? '#ff5c8a' : '#ffffff') : '#5f7d98'))
  const rep = REPORT[ev.id], top = [...r.loss.keys()].sort((a, b) => r.loss[b] - r.loss[a]).slice(0, 8).filter(i => r.loss[i] > 1), treaty = Math.min(fin0.exhaust - fin0.attach, Math.max(0, r.gross - fin0.attach))
  $('right').innerHTML = `<h2>${esc(ev.title)}, ${ev.year}, if it hit today</h2><p class="big">${inr(r.econ)}</p><p>modelled loss ${state.day >= dayCount() ? 'in total' : 'so far'}</p>
<dl><div><dt>Insured claims</dt><dd>${inr(r.gross)}</dd></div><div><dt>Number of claims</dt><dd>${num(sum(r.count))}</dd></div><div><dt>Paid by reinsurers</dt><dd>${treaty > 0 ? inr(treaty) : 'None'}<small>layer starts at ${inr(fin0.attach)} a year</small></dd></div><div><dt>Rain gauges over 1-in-10-year level</dt><dd>${over.filter(Boolean).length} of ${g.length}<small>real stations, district rain</small></dd></div></dl>
${rep ? `<h3>Against the record, ₹ crore</h3>${bars([['Model, today', end.econ, SCEN], [`Reported, ${ev.year}`, rep[0], TODAY]], x => num(x))}<p class="note">Reported: ${rep[1]}, in ${ev.year} rupees. The economy has grown since, so the model should be higher.${ev.id === 'kerala18' ? ' Here it is far too low: NASA\'s coarse rainfall misses the hill rain and the dam releases that drove this flood.' : ''}</p>` : `<p class="note">No reported total was found in a source we could check, so this replay is not validated.</p>`}
<h3>Claims by cause, ₹ crore</h3>${bars([['Flood', r.byPeril[0], PERIL[0]], ['Cyclone wind', r.byPeril[1], PERIL[1]], ['Storm surge', r.byPeril[2], PERIL[2]]], x => num(x))}
<h3>Claims by line</h3><table><tr><th></th><th class="n">Number</th><th class="n">₹ crore</th></tr>${M.LINES.map((n, l) => `<tr><td>${n}</td><td class="n">${num(r.count[l])}</td><td class="n">${num(r.byLine[l])}</td></tr>`).join('')}</table>
<h3>Cash needed after the event, ₹ crore</h3>${legend([['Reported', TODAY], ['Paid', SCEN]])}<div id="ct"></div><p class="note">Assumes half of claims are reported within 12 days and paid within 80.</p>${top.length ? `<h3>Hardest-hit districts</h3>${bars(top.map(i => [d.name[i], r.loss[i]]), x => num(x))}` : ''}`
  const days = [0, 5, 10, 15, 20, 30, 45, 60, 90, 120, 150, 180, 240, 300, 365], ct = k => days.map(t => [t, end.gross * M.claimsTiming(t)[k]]); line($('ct'), { height: 160, xt: [0, 90, 180, 270, 365], xf: (x, l) => l ? `Day ${x}` : x, yf: x => num(x), label: 'Claims reported and paid in the year after the event', series: [{ name: 'Reported', color: TODAY, pts: ct(0) }, { name: 'Paid', color: SCEN, pts: ct(1) }] })
}


// ---------- real assets ----------
const ACUTS = [.01, .05, .2, .5], badge = g => `<b style="background:${GRADE_C[g]};color:${g > 3 ? '#04121f' : '#fff'}">${K.GRADES[g]}</b>`
function makeAV(A) {
  return assetView({
    cc: 'in', valueLabel: '₹ crore', example: 'Marine Drive, Mumbai', fly: (lon, lat) => stage.fly(lon, lat, 3),
    A, money: inr, num, pct, where, delta, badge, gradeC: GRADE_C, gradeNote: K.GRADE_NOTE, grade: x => K.grade(x, ACUTS), unit: '₹1 crore', per: x => `₹${num(x * 1e7)}`,
    district: i => `${d.name[i]}, ${d.state[i]}`, srcName: (a, s) => ['River', 'Coast', 'Surface water'][s],
    eaText: 'none: all depths from WRI Aqueduct at about 1 km',
    optFor: (a, Sx) => { const i = a[5], rp = T => M.returnPeriod(Sx.g[i], M.level(S0.g[i], T)), prot = (2.5 + 2 * d.urban[i]) * (1 + state.p.protection / 100 * 4)
      const std = DESIGN(a) || prot
      return { rps: A.rps, kind: A.kind[a[1]], dmg: M.depthDamage, shift: [rp, T => T, rp], add: [0, Math.max(0, Sx.c.slr[i] - S0.c.slr[i]), 0], protect: [std, std, 0] } },
    sizeText: a => a[1] === 8 ? `${num(a[7])} MW` : a[7] ? `${num(a[7])} m² footprint, ${a[8]} floor${a[8] > 1 ? 's' : ''}` : '',
    valueNote: a => a[1] === 8 ? 'capacity × replacement cost per kW; a flood reaches only part of it (a dam passes floods)' : a[7] ? 'floor area × GEM cost per m²' : 'built volume on site × GEM cost per m²',
    hazardNote: a => `Depths from WRI Aqueduct Floods at about 1 km: river (GLOFRIS) and coastal maps for today's climate. They leave out defences, so water below the district's protection standard (about 1 in ${num((2.5 + 2 * d.urban[a[5]]) * (1 + state.p.protection / 100 * 4), 1)} years, as in the district model) is assumed held back${DESIGN(a) ? `; ${DESIGN_NOTE(a)}` : ''}. Climate change moves river return periods with the district's projected 5-day rain and raises coastal water by projected sea level rise. A 1 km cell is coarse: an asset on higher ground in a flooded cell will show water it may not get.`,
    registerNote: 'Real assets, each at its own location: building footprints sampled from Overture Maps (OpenStreetMap, Microsoft, Google) and valued at floor area × GEM rebuild cost for the state and use; hospitals, schools and stations from Overture places; airports from OurAirports, valued from the built volume inside the Overture airport outline (WSF 3D); ports from Natural Earth; power plants of 5 MW and more from the WRI Global Power Plant Database, valued at capacity × replacement cost per kW; a flood reaches only part of it (a dam passes floods). Buildings are a random sample, the others close to complete.',
  })
}
const assetAt = e => { if (!AV || !e) return -1; const vis = AV.visible({ cls: state.acls }); return stage.nearPoint(e, k => vis[k]) }
function renderAssets() {
  if (!AV) return
  stage.paint(d.name.map(() => '#1a2740')); stage.imagery(''); stage.columns(null, 1); stage.track(null); stage.rivers.visible = state.layers.rivers; stage.storms.visible = false; stage.select(state.adist)
  const vis = AV.visible({ cls: state.acls }), col = AV.colors(S, S0); stage.sensors(AV.points, col.map((c, k) => vis[k] ? c : '#1a2740'), 6)
  if (state.aid === -2 && AV.hasEstimate()) $('right').innerHTML = AV.estimateCard(S, S0)
  else if (state.aid >= 0) { $('right').innerHTML = AV.card(state.aid, S, S0); AV.drawCurve($('acurve'), state.aid, S, S0) } else $('right').innerHTML = AV.summary({ cls: state.acls, district: state.adist }, S, S0)
  $('foot').innerHTML = `<div class="key"><b>Asset rating: expected yearly flood loss as a share of value</b><div>${GRADE_C.map(c => `<i style="background:${c}"></i>`).join('')}</div><div>${K.GRADES.map((g, k) => `<span>${g} ${k ? `≥${ACUTS[k - 1]}%` : `<${ACUTS[0]}%`}</span>`).join('')}</div><small>Each dot is one real asset; dim dots stay dry up to 1 in 1,000 years. Click a dot for one asset, or an area to list them</small></div>`
}
function pickReal(k, fly) { state.aid = k; if (k >= 0 && fly) stage.fly(AV.rows[k][3], AV.rows[k][4], 3); renderAssets(); $('right').scrollTop = 0 }

// ---------- routing ----------
function bar() {
  $('mapbar').innerHTML = view === 'india' ? `<select id="metric" aria-label="Map shows">${Object.entries(METRICS).map(([k, m]) => `<option value="${k}" ${!state.image && k === state.metric ? 'selected' : ''}>${esc(m[0])}</option>`).join('')}<optgroup label="Satellite">${[['bluemarble', 'True colour'], ['ndvi', 'Vegetation'], ['lst', 'Land surface temperature']].map(([k, n]) => `<option value="img:${k}" ${state.image === k ? 'selected' : ''}>${n}</option>`).join('')}</optgroup></select>${[['columns', 'Loss columns'], ['rivers', 'Rivers'], ['storms', 'Cyclone tracks'], ['sensors', 'Stations']].map(([k, n]) => `<label class="chip"><input type="checkbox" id="l-${k}" ${state.layers[k] ? 'checked' : ''}>${n}</label>`).join('')}`
    : view === 'cities' ? `<label class="chip"><input type="checkbox" id="l-record" ${state.record ? 'checked' : ''}>Past water</label>` : ''
}
$('mapbar').addEventListener('change', e => { const t = e.target; if (t.id === 'metric') { if (t.value.startsWith('img:')) state.image = t.value.slice(4); else { state.image = ''; state.metric = t.value } } else if (t.id === 'l-record') state.record = t.checked; else state.layers[t.id.slice(2)] = t.checked; save(); render() })
function render() { if (!sim) return; if (view === 'india') { paintIndia(); rightIndia() } else if (view === 'assets') renderAssets(); else if (view === 'cities') renderCity(); else if (view === 'events') tick() }
function route() {
  const h = location.hash.slice(1) || 'india'; const next = ['india', 'assets', 'cities', 'events', 'method'].includes(h) ? h : 'india'; stop(); hideTip(); view = next
  document.querySelectorAll('nav a').forEach(a => a.getAttribute('href') === '#' + view ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'))
  $('app').hidden = view === 'method'; $('doc').hidden = view !== 'method'; if (view === 'method') { $('doc').innerHTML = methodHtml({ base0, fin0, replays, REPORT, data, M, o }) + validationShell('in'); fillValidation(document.getElementById('validation')); return }
  stage.show(view === 'cities' ? 'city' : 'india'); bar(); left(); $('right').scrollTop = 0; $('foot').innerHTML = ''
  if (view === 'cities') openCity(); else if (view === 'events') { lastDay = -1; openEvent(state.event) } else { stage.home(); stale ? (stale = false, simulate()) : render() }
}

async function start(saved) {
  if (saved?.p) { const { p, layers, ...rest } = saved; Object.assign(state, rest); Object.assign(state.p, p); Object.assign(state.layers, layers) }
  try {
    const names = ['districts', 'ocean', 'cities', 'replays', 'rivers', 'cyclones', 'assets']; let done = 0; const say = t => { $('load').textContent = t }
    const all = await Promise.all(names.map(n => fetch(new URL(`data/${n}.json${typeof __BUILD__ === 'undefined' ? '' : '?v=' + __BUILD__}`, base)).then(r => { if (!r.ok) throw new Error(`${n}.json: ${r.status}`); return r.json() }).then(j => { say(`Loading data, ${++done} of ${names.length} files`); return j })))
    let rivers, storms, assets; [d, o, cities, replays, rivers, storms, assets] = all; data = M.prepare(d, o, null); if (!METRICS[state.metric]) state.metric = 'ratio'
    say('Building the terrain'); stage = new Stage($('gl'), $('labels'), base); await stage.loadIndia(d, rivers, storms)
    for (const c of cities) stage.cityLabel(c, () => { state.city = c.n; state.source = c.kind === 'river' ? 'rain' : 'both'; location.hash = 'cities' })
    say('Simulating 4,000 years of weather'); base0 = await run(M.TODAY); sim = await run({ ...state.p }); fin0 = M.finance(base0, M.TODAY, base0); fin = M.finance(sim, state.p, base0); S0 = M.setup(data, M.TODAY); S = M.setup(data, state.p); AV = makeAV(assets); busy = false
    stage.onpick = (i, e) => { if (view === 'assets') { const k = assetAt(e); if (k >= 0) { state.aid = k; renderAssets(); $('right').scrollTop = 0; return } state.adist = i; state.aid = -1; stage.select(i); renderAssets(); $('right').scrollTop = 0 } else if (view === 'india') pickDistrict(i === state.sel ? -1 : i) }
    stage.onhover = (i, e) => { if (view === 'assets' && AV) { const k = assetAt(e); $('gl').style.cursor = k >= 0 ? 'pointer' : ''; if (k >= 0) return showTip(AV.tip(k, S, S0), e.clientX, e.clientY) } if (i < 0 || view === 'cities') return hideTip(); showTip(`<b>${esc(d.name[i])}, ${esc(d.state[i])}</b><span>${view === 'assets' ? (n => n ? `${n} asset${n === 1 ? '' : 's'} here. Click a dot for one, or the area to list them` : 'No assets of this kind here')(AV?.count(i, state.acls) ?? 0) : view === 'india' ? `${esc(METRICS[state.metric][0])}: ${METRICS[state.metric][2](values[i])}` : `Modelled loss: ${inr(values[i])}`}</span>`, e.clientX, e.clientY) }
    $('load').hidden = true; addEventListener('hashchange', route); route()
  } catch (e) { console.error(e); $('load').textContent = `The map could not start: ${e.message}. Reload to try again.` }
}
let saved; try { saved = JSON.parse(localStorage.getItem('india-climate-risk')) } catch {}
window.claude?.hot?.snapshot?.(() => state)
window.claude?.hot?.ready ? window.claude.hot.ready(x => start(x?.p ? x : saved)) : start(saved)
