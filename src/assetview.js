// The "Assets" view, shared by the India, UK and US apps: a register of real assets, each with its own value, flood depths and loss,
// and a lookalike estimate for an asset the user describes.
import * as R from './assets.js'
import { esc } from './format.js'
import { bars, line, legend, TODAY, SCEN } from './charts.js'

const RPS = [2, 10, 50, 100, 200, 1000], DRY = '#3a5a78'                // assets with no mapped flood: dim, so the wet ones stand out
// cfg: { A, money, num, pct, where(), delta(a, b), grade(share %), badge(g), gradeC, optFor(a, S), district(i), unit, hazardNote(a), srcName(a, s), sizeText(a) }
export function assetView(cfg) {
  const { A, money, num, pct } = cfg, rows = A.a, V = k => rows[k][R.COL.value]
  let res = null, res0 = null, key = null
  const points = rows.map(a => [0, a[R.COL.lon], a[R.COL.lat]])
  const byDistrict = new Map(); rows.forEach((a, k) => { const i = a[R.COL.district]; if (!byDistrict.has(i)) byDistrict.set(i, []); byDistrict.get(i).push(k) })
  function compute(S, S0) {
    if (key === S) return; key = S
    if (!res0) res0 = rows.map(a => R.risk(a, cfg.optFor(a, S0)))
    res = S === S0 ? res0 : rows.map(a => R.risk(a, cfg.optFor(a, S)))
  }
  const eal = k => res[k].eal * V(k), eal0 = k => res0[k].eal * V(k), share = k => res[k].eal * 100
  const grade = k => cfg.grade(share(k))
  const pick = (cls) => rows.map((_, k) => k).filter(k => cls < 0 || rows[k][R.COL.cls] === cls)
  const classes = [...new Set(rows.map(a => a[R.COL.cls]))].sort((a, b) => a - b)
  const label = k => `${A.classes[rows[k][R.COL.cls]]}: ${rows[k][R.COL.name] || 'unnamed'}`

  function summary(st, S, S0) {
    compute(S, S0)
    const idx = pick(st.cls), tot = R.sum(idx.map(eal)), tot0 = R.sum(idx.map(eal0)), val = R.sum(idx.map(V)), wet = idx.filter(k => rows[k].slice(R.COL.curves).some(c => c && c.some(x => x > 0)))
    const top = idx.filter(k => eal(k) > 0).sort((a, b) => eal(b) - eal(a)).slice(0, 12)
    const ea = idx.filter(k => rows[k][R.COL.ea]).length
    const here = st.district >= 0 ? (byDistrict.get(st.district) ?? []).filter(k => st.cls < 0 || rows[k][R.COL.cls] === st.cls).sort((a, b) => eal(b) - eal(a)) : null
    return `<h2>Real assets ${cfg.where()}</h2>${here ? `<section class="here"><div class="herehead"><h3>${num(here.length)} asset${here.length === 1 ? '' : 's'} in ${esc(cfg.district(st.district))}</h3><button type="button" class="act" data-ad="-1">× Close</button></div>${here.length ? `<div class="scroll"><table><tr><th></th><th class="n">Value</th><th class="n">Loss a year</th></tr>${here.slice(0, 40).map(k => `<tr><td><button type="button" class="link" data-x="${k}">${cfg.badge(grade(k))} ${esc(label(k))}</button></td><td class="n">${money(V(k))}</td><td class="n">${money(eal(k))}</td></tr>`).join('')}</table></div>${here.length > 40 ? `<p class="note">The 40 with the highest expected loss of ${num(here.length)}.</p>` : ''}` : '<p class="note">No assets of this kind in the register here.</p>'}</section>` : ''}${estimateForm(!!here)}${est ? '<button type="button" class="act" data-x="-2" style="margin-top:8px">Back to your estimate</button>' : ''}<div class="seg three" style="margin-top:12px"><button type="button" data-ac="-1" aria-pressed="${st.cls < 0}">All</button>${classes.map(c => `<button type="button" data-ac="${c}" aria-pressed="${st.cls === c}">${A.classes[c]}</button>`).join('')}</div>
<p class="big">${money(tot)}</p><p>expected flood loss a year ${tot0 > 0 ? cfg.delta(tot, tot0) : ''}</p>
<dl><div><dt>Assets</dt><dd>${num(idx.length)}<small>value ${money(val)}</small></dd></div><div><dt>Loss, per ${cfg.unit} of value</dt><dd>${cfg.per(tot / Math.max(val, 1e-9))}<small>a year</small></dd></div><div><dt>In a mapped flood area</dt><dd>${num(wet.length)}<small>${pct(wet.length / Math.max(1, idx.length) * 100)} of these assets, at 1 in 1,000 years</small></dd></div><div><dt>Hazard at the point</dt><dd>${num(ea)}<small>${cfg.eaText}</small></dd></div></dl>

<h3>By kind of asset</h3><div class="scroll"><table><tr><th></th><th class="n">Number</th><th class="n">Value</th><th class="n">Loss a year</th></tr>${classes.map(c => { const ks = pick(c); return `<tr><td>${A.classes[c]}</td><td class="n">${num(ks.length)}</td><td class="n">${money(R.sum(ks.map(V)))}</td><td class="n">${money(R.sum(ks.map(eal)))}</td></tr>` }).join('')}</table></div>
<h3>Highest expected loss</h3>${top.length ? bars(top.map(k => [label(k), eal(k), cfg.gradeC[grade(k)], `data-x="${k}"`]), money) : '<p class="note">None of these assets floods in the mapped return periods.</p>'}
<p class="note">${cfg.registerNote}</p>`
  }

  function card(k, S, S0) {
    compute(S, S0)
    const a = rows[k], r = res[k], r0 = res0[k], o = cfg.optFor(a, S), o0 = cfg.optFor(a, S0), g = grade(k), cls = a[R.COL.cls]
    const srcs = [0, 1, 2].filter(s => a[R.COL.curves + s])
    const at = (T, rr) => rr.at(T).share * V(k)
    return `<button type="button" class="act" data-x="-1">All assets</button><h2 style="margin-top:14px">${esc(a[R.COL.name] || A.classes[cls])}</h2><p class="soft">${A.classes[cls]}${a[R.COL.sub] && a[R.COL.sub] !== 'untagged' ? `, ${esc(String(a[R.COL.sub]).replace(/_/g, ' '))}` : ''}. ${esc(cfg.district(a[R.COL.district]))}. ${cfg.sizeText(a)}</p>
<p class="grade">${cfg.badge(g)}${cfg.gradeNote[g]} flood risk ${cfg.where()}</p><p class="big">${money(eal(k))}</p><p>expected loss a year ${eal0(k) > 0 ? cfg.delta(eal(k), eal0(k)) : ''}</p>
<dl><div><dt>Value</dt><dd>${money(V(k))}<small>${cfg.valueNote(a)}</small></dd></div><div><dt>Chance water passes the floor</dt><dd>${r.wet > 0 ? pct(r.wet * 100, r.wet < .01 ? 2 : 1) : 'Under 0.1%'}<small>a year; ${r0.wet > 0 ? pct(r0.wet * 100, r0.wet < .01 ? 2 : 1) : 'under 0.1%'} today</small></dd></div><div><dt>1-in-100-year flood</dt><dd>${money(at(100, r))}<small>damage, ${money(at(100, r0))} today</small></dd></div><div><dt>1-in-1,000-year flood</dt><dd>${money(at(1000, r))}<small>damage, ${money(at(1000, r0))} today</small></dd></div></dl>
<h3>Water depth at the asset, m</h3>${srcs.length ? `<div class="scroll"><table><tr><th>1 in</th>${srcs.map(s => `<th class="n">${cfg.srcName(a, s)}</th>`).join('')}</tr>${RPS.map(T => `<tr><td>${num(T)} years</td>${srcs.map(s => { const h = R.scenarioDepth(a, s, o, T), h0 = R.scenarioDepth(a, s, o0, T); return `<td class="n">${h > 0 ? num(h, 2) : '–'}${S !== S0 && Math.abs(h - h0) > .005 ? ` <small>${h0 > 0 ? num(h0, 2) : '–'} today</small>` : ''}</td>` }).join('')}</tr>`).join('')}</table></div>` : `<p class="note">Outside every mapped flood area, up to 1 in 1,000 years.</p>`}
<h3>Loss by source, a year</h3><div class="scroll"><table><tr><th></th><th class="n">Today</th><th class="n">Scenario</th></tr>${srcs.map(s => `<tr><td>${cfg.srcName(a, s)}</td><td class="n">${money(r0.by[s] * V(k))}</td><td class="n">${money(r.by[s] * V(k))}</td></tr>`).join('') || '<tr><td>None</td><td class="n">–</td><td class="n">–</td></tr>'}</table></div>
${srcs.length ? `<h3>Damage by flood size</h3>${legend([['Today', TODAY], ['Scenario', SCEN]])}<div id="acurve"></div>` : ''}
<p class="note">${cfg.hazardNote(a)}</p>`
  }
  function drawCurve(el, k, S, S0) {
    if (!el) return; compute(S, S0); const T = [2, 5, 10, 25, 50, 100, 200, 500, 1000], v = V(k)
    line(el, { log: true, xt: [2, 10, 100, 1000], xf: (x, l) => l ? `1 in ${x} years` : x, yf: (x, l) => l ? money(x) : num(x, x < 1 ? 2 : 0), label: 'Damage by return period', series: [{ name: 'Today', color: TODAY, pts: T.map(t => [t, res0[k].at(t).share * v]) }, { name: 'Scenario', color: SCEN, pts: T.map(t => [t, res[k].at(t).share * v]) }] })
  }
  // ---------- estimate a user's asset by lookalikes ----------
  // The user gives a kind of asset, its size or value and an address. Its flood depths are unknown, so it is run, with its own kind,
  // floor height and value, through the depth curves of the register's nearest assets (more weight to nearer ones and to the same kind,
  // which tends to sit in the same kind of place: ports by water, plants by rivers). The spread across them is the uncertainty.
  let est = null
  const KM = (lon1, lat1, lon2, lat2) => Math.hypot((lon2 - lon1) * 111.32 * Math.cos((lat1 + lat2) / 2 * Math.PI / 180), (lat2 - lat1) * 110.57)
  const median = a => { const s = a.filter(Number.isFinite).sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : NaN }
  const wq = (xs, ws, q) => { const o = xs.map((x, i) => [x, ws[i]]).sort((a, b) => a[0] - b[0]), W = R.sum(ws); let c = 0; for (const [x, w] of o) { c += w; if (c >= q * W) return x } return o.at(-1)[0] }
  const fuels = [...new Set(rows.filter(a => a[R.COL.cls] === 8).map(a => a[R.COL.sub]))].sort()
  // Value from the register: the class's median value per m2 of floor (footprint x floors), per MW, or per site
  function lookValue(cls, sub, area, floors, mw) {
    const same = rows.filter(a => a[R.COL.cls] === cls)
    if (cls === 8 && mw > 0) { const fs = same.filter(a => a[R.COL.sub] === sub && a[R.COL.size] > 0); return mw * median((fs.length >= 3 ? fs : same.filter(a => a[R.COL.size] > 0)).map(a => a[R.COL.value] / a[R.COL.size])) }
    if (area > 0) { const fs = same.filter(a => a[R.COL.size] > 0 && a[R.COL.floors] > 0), rate = median(fs.map(a => a[R.COL.value] / (a[R.COL.size] * a[R.COL.floors]))); if (Number.isFinite(rate)) return area * Math.max(1, floors) * rate }
    return median(same.map(a => a[R.COL.value]))
  }
  async function locate(q) {
    const m = q.trim().match(/^(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)$/)
    if (m) return { lat: +m[1], lon: +m[2], label: `${m[1]}, ${m[2]}` }
    const u = `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&countrycodes=${cfg.cc}&q=${encodeURIComponent(q)}`
    const j = await (await fetch(u, { headers: { 'Accept-Language': 'en' } })).json()
    if (!j.length) throw new Error('No match for that address in this country. Try a fuller address, a postcode or "latitude, longitude".')
    return { lat: +j[0].lat, lon: +j[0].lon, label: j[0].display_name }
  }
  async function estimate(f) {
    const cls = +f.get('cls'), sub = cls === 8 ? f.get('fuel') : '', area = +f.get('area') || 0, floors = Math.max(1, +f.get('floors') || 1), mw = +f.get('mw') || 0
    const where_ = await locate(String(f.get('addr') || '')), given = +f.get('value') || 0
    const value = given > 0 ? given : lookValue(cls, sub, area, floors, mw)
    const near = rows.map((a, k) => [k, KM(where_.lon, where_.lat, a[R.COL.lon], a[R.COL.lat])]).sort((x, y) => x[1] - y[1]).slice(0, 40)
    if (!near.length || near[0][1] > 80) throw new Error('That place is more than 80 km from every asset in this country\'s register, so there are no lookalikes to learn from.')
    const lam = Math.max(1, near[Math.min(9, near.length - 1)][1])
    const looks = near.map(([k, km]) => ({ k, km, w: Math.exp(-km / lam) * (rows[k][R.COL.cls] === cls ? 2 : 1) }))
    est = { cls, sub, area, floors, mw, value, given: given > 0, where: where_, looks, lam, key: null }
    if (cfg.fly) cfg.fly(where_.lon, where_.lat)
  }
  function estRisk(S, S0) {
    if (est.key === S) return; est.key = S
    const mk = j => { const b = rows[j.k]; return [`lookalike ${j.k}`, est.cls, est.sub, est.where.lon, est.where.lat, b[R.COL.district], est.value, est.cls === 8 ? est.mw : est.area, est.floors, b[R.COL.ea], b[R.COL.curves], b[R.COL.curves + 1], b[R.COL.curves + 2]] }
    for (const j of est.looks) { const a = mk(j); j.r = R.risk(a, cfg.optFor(a, S)); j.r0 = R.risk(a, cfg.optFor(a, S0)); j.a = a }
  }
  function estimateCard(S, S0) {
    if (!est) return ''
    estRisk(S, S0); const L = est.looks, ws = L.map(j => j.w), W = R.sum(ws), v = est.value
    const mean = f => R.sum(L.map(j => f(j) * j.w)) / W
    const e = mean(j => j.r.eal), e0 = mean(j => j.r0.eal), lo = wq(L.map(j => j.r.eal), ws, .1), hi = wq(L.map(j => j.r.eal), ws, .9)
    const wet = mean(j => j.a.slice(R.COL.curves).some(c => c && c.some(x => x > 0)) ? 1 : 0), d100 = mean(j => j.r.at(100).share) * v, d100_0 = mean(j => j.r0.at(100).share) * v
    const g = cfg.grade(e * 100), same = L.filter(j => rows[j.k][R.COL.cls] === est.cls).length
    const top = L.slice().sort((a, b) => b.w - a.w).slice(0, 8)
    return `<button type="button" class="act" data-x="-1">All assets</button><h2 style="margin-top:14px">Your ${esc(A.classes[est.cls].toLowerCase())}</h2><p class="soft">${esc(est.where.label)}${est.sub ? `. ${esc(est.sub)}` : ''}${est.cls === 8 ? `, ${num(est.mw)} MW` : est.area ? `, ${num(est.area)} m² footprint, ${est.floors} floor${est.floors > 1 ? 's' : ''}` : ''}</p>
<p class="grade">${cfg.badge(g)}${cfg.gradeNote[g]} flood risk ${cfg.where()}</p><p class="big">${money(e * v)}</p><p>expected loss a year ${e0 > 0 ? cfg.delta(e, e0) : ''}</p>
<dl><div><dt>Likely range</dt><dd>${money(lo * v)} to ${money(hi * v)}<small>a year: 10th to 90th percentile across lookalike sites</small></dd></div><div><dt>Value</dt><dd>${money(v)}<small>${est.given ? 'as entered' : `estimated: the register's median for a ${esc(A.classes[est.cls].toLowerCase())}${est.cls === 8 ? ' per MW' : est.area ? ' per m² of floor' : ''}`}</small></dd></div><div><dt>Chance it is in a mapped flood area</dt><dd>${pct(wet * 100)}<small>share of lookalike sites, at 1 in 1,000 years</small></dd></div><div><dt>1-in-100-year flood</dt><dd>${money(d100)}<small>damage, ${money(d100_0)} today</small></dd></div></dl>
<h3>Lookalikes it was estimated from</h3><p class="note">${num(L.length)} register assets within ${num(L.at(-1).km, L.at(-1).km < 10 ? 1 : 0)} km, ${num(same)} of them the same kind. Weight falls by e every ${num(est.lam, 1)} km and doubles for the same kind.</p>
<div class="scroll"><table><tr><th></th><th class="n">Distance</th><th class="n">Weight</th><th class="n">Loss there</th></tr>${top.map(j => `<tr><td><button type="button" class="link" data-x="${j.k}">${esc(label(j.k))}</button></td><td class="n">${num(j.km, j.km < 10 ? 1 : 0)} km</td><td class="n">${pct(j.w / W * 100)}</td><td class="n">${money(j.r.eal * v)}</td></tr>`).join('')}</table></div>
<p class="note">A lookalike estimate, not a survey: flood depth can change within metres, and the register's assets are a sample. Where lookalikes disagree, the range is wide; trust the range more than the single figure. The address is looked up with OpenStreetMap's Nominatim.</p>`
  }
  function estimateForm(closed = false) {
    const c0 = est?.cls ?? 0
    return `<details class="est"${est || closed ? '' : ' open'}><summary>Estimate your own asset</summary><form id="estf" class="estf">
<label>Kind of asset<select name="cls">${A.classes.map((c, k) => `<option value="${k}"${k === c0 ? ' selected' : ''}>${esc(c)}</option>`).join('')}</select></label>
${fuels.length ? `<label>Fuel, for a power plant<select name="fuel">${fuels.map(x => `<option${x === est?.sub ? ' selected' : ''}>${esc(x)}</option>`).join('')}</select></label>` : ''}
<label>Address, postcode, or latitude, longitude<input name="addr" required placeholder="${esc(cfg.example ?? '')}" value="${esc(est?.where.label ?? '')}"></label>
<div class="row"><label>Footprint, m²<input name="area" type="number" min="0" step="any" value="${est?.area || ''}"></label><label>Floors<input name="floors" type="number" min="1" step="1" value="${est?.floors || 1}"></label><label>Power plant, MW<input name="mw" type="number" min="0" step="any" value="${est?.mw || ''}"></label></div>
<label>Value, ${esc(cfg.valueLabel)} (leave blank to estimate)<input name="value" type="number" min="0" step="any" value="${est?.given ? est.value : ''}"></label>
<button type="submit" class="act">Estimate</button><p class="note" id="estmsg"></p></form></details>`
  }
  async function submitEstimate(form) {
    const msg = form.querySelector('#estmsg'); msg.textContent = 'Looking up the address and the lookalikes'
    try { await estimate(new FormData(form)); return true } catch (e) { msg.textContent = e.message || String(e); return false }
  }
  const colors = (S, S0) => { compute(S, S0); return rows.map((_, k) => res[k].eal > 0 ? cfg.gradeC[grade(k)] : DRY) }
  const visible = (st) => rows.map(a => st.cls < 0 || a[R.COL.cls] === st.cls)
  const riskiest = (i, st) => (byDistrict.get(i) ?? []).filter(k => st.cls < 0 || rows[k][R.COL.cls] === st.cls).sort((a, b) => eal(b) - eal(a))[0] ?? -1
  // Hover text for one dot, and the number of (shown) assets in a district.
  function tip(k, S, S0) { compute(S, S0); const a = rows[k]; return `<b>${esc(a[R.COL.name] || A.classes[a[R.COL.cls]])}</b><span>${A.classes[a[R.COL.cls]]} · rating ${cfg.badge ? K_GRADE(grade(k)) : ''} · ${money(eal(k))} a year</span><span class="soft">Click for its flood risk</span>` }
  const K_GRADE = g => ['A', 'B', 'C', 'D', 'E'][g] ?? ''
  const count = (i, cls) => (byDistrict.get(i) ?? []).filter(k => cls < 0 || rows[k][R.COL.cls] === cls).length
  return { tip, count, rows, points, summary, card, drawCurve, colors, visible, riskiest, compute, eal, eal0, res: () => res, res0: () => res0, estimateForm, estimateCard, submitEstimate, hasEstimate: () => !!est }
}
