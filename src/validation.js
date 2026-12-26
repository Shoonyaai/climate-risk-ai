// The validation layer on the method page: each country's model against government figures (scripts/validate.mjs).
import { esc } from './format.js'

const LEVEL = { national: 'Country', state: 'States and provinces', province: 'States and provinces', county: 'Counties and districts', district: 'Counties and districts', city: 'Cities: flood maps', asset: 'Asset values', event: 'Past floods, replayed on today\'s buildings', satellite: 'Past floods seen from space: where the water went', gfm: 'Every flood Copernicus saw from space, 2021–2024', rain: 'Past floods: the rain the model used, against rain gauges and satellites', climate: 'Rain climate: the model\'s rain record against 27 years of satellite rain', idf: 'Rain climate: the model\'s 1-in-100-year rain against official design rainfall', dem: 'Elevation: where floods went, against the height of the ground' }
const ORDER = Object.keys(LEVEL)
const MARK = { agrees: '✓ agrees', good: '✓ good', fair: '~ fair', poor: '↓ poor', rough: '~ rough', 'too low': '↓ too low', 'too high': '↑ too high', 'no data': '–' }
const num = x => x == null || Number.isNaN(x) ? '' : Math.abs(x) >= 1000 ? Math.round(x).toLocaleString('en') : Math.abs(x) >= 10 ? x.toFixed(0) : x.toPrecision(2)

export function validationShell(cc) {
  return `<section id="validation" data-cc="${cc}"><h3>Checked against government figures</h3><p class="note">Loading the validation results…</p></section>`
}

export async function fillValidation(el) {
  if (!el) return
  const cc = el.dataset.cc
  let v
  try { v = await (await fetch('data/validation.json')).json() } catch { el.querySelector('.note').textContent = 'The validation results could not be loaded.'; return }
  const C = v.checks.filter(c => c.country === cc), ind = C.filter(c => !c.calibrated && !c.unscored)
  const ok = ind.filter(c => ['agrees', 'good'].includes(c.verdict)).length, near = ind.filter(c => ['rough', 'fair'].includes(c.verdict)).length
  const groups = ORDER.map(l => [LEVEL[l], C.filter(c => c.level === l)]).filter(([, a]) => a.length)
  const seen = new Set(), rows = []
  for (const [title, a] of groups) {
    if (seen.has(title)) { rows.push(...a.map(row)); continue }
    seen.add(title); rows.push(`<tr><th colspan="4" class="grp">${esc(title)}</th></tr>`, ...a.map(row))
  }
  el.innerHTML = `<h3>Checked against government figures</h3>
<p>The model is run as it stands and set against published government figures: national and regional loss estimates, counts of properties in official flood zones, the official 1-in-100 floodplain where a city publishes one, the cost of power plants, the recorded cost of past floods, and where past floods actually reached as Sentinel-1 radar saw it. Of ${ind.length} independent checks, <b>${ok}</b> agree (within a factor of 2, or rank regions alike with a correlation of 0.6 or more) and another <b>${near}</b> ${near === 1 ? 'is' : 'are'} within a factor of 3. Checks marked <i>calibrated</i> used the same source to set the model, so they are shown but not counted. In the satellite checks, AUC is how well the flood map singles out the ground that went under water (0.5 is chance, 1 is perfect; 0.75 or more counts as good); floods the radar could not see are listed but not scored. The Copernicus checks do the same for every flood Copernicus Global Flood Monitoring mapped in Sentinel-1 images from 2021 to 2024, counting flooding only after a wet spell in that district, since radar can mistake damp fields for water. The rain checks set the daily rain each replay uses (NASA POWER, one ~50 km cell per district) against NOAA rain gauges in the districts the flood touched, over its wettest 5 days; within a third agrees. NASA's GPM IMERG satellite rain is shown alongside: it averages each district's outline, but reads somewhat high against the gauges in Britain's winter storms. The rain climate checks set the model's whole rain record, 1998 to 2024, against IMERG's: the average year, the 1-in-100-year 1- and 5-day rain, and whether the same places come out wettest. We also tried taking each replay's rarity from IMERG's record instead of the model's. Recorded losses matched better for 5 of 14 floods (British Columbia 2021 and Storm Ciara most) and worse for 6 (IMERG reads hurricane peaks low, so Harvey, Florence and Helene looked commoner than they were), so the replays keep NASA POWER. The official rain checks set the model's 1-in-100-year rain against each country's own figures (NOAA Atlas 14, Environment Canada, the Met Office's HadUK-Grid and IMD's gridded rain), after scaling gauge statistics to fixed days over a ~50 km area. The model reads 15–30% low everywhere; since losses come from how rare rain is against the model's own record, that cancels, and what matters is that the same places come out wettest. In the US, each replay's county losses are also ranked against FEMA's inspected damage to homes and against flood insurance claims for that flood. The replays add the river crests USGS gauges recorded, so floods made by rain upstream are not missed, and in hurricanes the storm tide NOAA's gauges recorded. Against flood insurance claims, Louisiana 2016, Harvey and Helene rank well and Midwest 2019 fairly. Florence ranks poorly because no gauge recorded its surge up the Neuse River, and 1993 because heavy local rain gives some Kansas City and Des Moines suburbs far more loss than their claims. The elevation checks ask how well the ground's height above its lowest surroundings picks out the land that flooded; in India and Canada the city flood maps now use Copernicus GLO-30, which does this better than the older map it replaced.</p>
<table class="val"><tr><th>Check</th><th class="n">Model</th><th class="n">Government figure</th><th>Result</th></tr>${rows.join('')}</table>
<p class="note">Money is at 2024 prices. Ranges show a low and a high official figure where the source gives one, or where one record is a floor (insured damage) and another a ceiling (all costs, wind included). Run on ${esc(v.generated)} with ${v.years.toLocaleString('en')} simulated years; the tables and the script are in data/validation and scripts/validate.mjs.</p>`
}

function row(c) {
  if (c.kind === 'gfm') {
    const pc = x => `${Math.round(x * 100)}%`
    return `<tr><td>${esc(c.metric)}<div class="dim small">${esc(c.source)}${c.note ? ` · ${esc(c.note)}` : ''}</div></td><td class="n">${pc(c.hit100)} of it in the 1-in-100 zone <span class="dim">(AUC ${c.auc.toFixed(2)})</span></td><td class="n">${num(c.km2)} <span class="dim">km² flooded</span></td><td class="v ${c.verdict.replace(' ', '-')}">${MARK[c.verdict] || c.verdict}</td></tr>`
  }
  if (c.kind === 'dem') {
    return `<tr><td>${esc(c.metric)}<div class="dim small">${esc(c.source)}${c.note ? ` · ${esc(c.note)}` : ''}</div></td><td class="n">AUC ${c.auc.toFixed(2)} <span class="dim">with GLO-30</span></td><td class="n">AUC ${c.old.toFixed(2)} <span class="dim">with the old map</span></td><td class="v ${c.verdict.replace(' ', '-')}">${MARK[c.verdict] || c.verdict}</td></tr>`
  }
  if (c.kind === 'rain') {
    const mod = c.unscored ? (c.satRatio ? `×${c.satRatio.toFixed(2)} of the satellite` : '–') : `×${c.ratio.toFixed(2)} of the gauges`
    const off = c.unscored ? '<span class="dim">not scored</span>' : `${c.gauges} gauges, median ${num(c.gauge)} <span class="dim">mm</span>`
    return `<tr><td>${esc(c.metric)}<div class="dim small">${esc(c.source)}${c.note ? ` · ${esc(c.note)}` : ''}</div></td><td class="n">${mod}</td><td class="n">${off}</td><td class="v ${c.unscored ? 'dim' : c.verdict.replace(' ', '-')}">${c.unscored ? '–' : MARK[c.verdict] || c.verdict}</td></tr>`
  }
  if (c.kind === 'skill') {
    const pc = x => `${Math.round(x * 100)}%`
    const mod = c.unscored ? '–' : `${pc(c.hit100)} of it in the 1-in-100 zone <span class="dim">(AUC ${c.auc.toFixed(2)})</span>`
    const off = c.unscored ? '<span class="dim">not scored</span>' : `water on ${(c.water * 100).toFixed(1)}% of the land`
    return `<tr><td>${esc(c.metric)}<div class="dim small">${esc(c.source)}${c.note ? ` · ${esc(c.note)}` : ''}</div></td><td class="n">${mod}</td><td class="n">${off}</td><td class="v ${c.unscored ? 'dim' : c.verdict.replace(' ', '-')}">${c.unscored ? '–' : MARK[c.verdict] || c.verdict}</td></tr>`
  }
  const off = c.kind === 'rank' ? 'same regions' : c.kind === 'range' ? `${num(c.low)} to ${num(c.high)}` : num(c.official)
  const mod = c.kind === 'rank' ? `rank correlation ${c.rho.toFixed(2)}, ${c.n} regions` : `${num(c.model)}${c.ratio && c.kind !== 'range' ? ` <span class="dim">(×${c.ratio.toFixed(2)})</span>` : ''}`
  const unit = c.kind === 'rank' ? '' : ` <span class="dim">${esc(c.unit)}</span>`
  const tip = [c.source, c.note].filter(Boolean).join('. ')
  return `<tr title="${esc(tip)}"><td>${esc(c.metric)}<div class="dim small">${esc(c.source)}${c.note ? ` · ${esc(c.note)}` : ''}</div></td><td class="n">${mod}</td><td class="n">${off}${unit}</td><td class="v ${c.calibrated ? 'cal' : c.verdict.replace(' ', '-')}">${c.calibrated ? 'calibrated' : MARK[c.verdict] || c.verdict}</td></tr>`
}
