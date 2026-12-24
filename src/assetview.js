// The "Assets" view, shared by the UK and India apps: a register of real assets, each with its own value, flood depths and loss.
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
    return `<h2>Real assets ${cfg.where()}</h2><div class="seg three" style="margin-top:12px"><button type="button" data-ac="-1" aria-pressed="${st.cls < 0}">All</button>${classes.map(c => `<button type="button" data-ac="${c}" aria-pressed="${st.cls === c}">${A.classes[c]}</button>`).join('')}</div>
<p class="big">${money(tot)}</p><p>expected flood loss a year ${tot0 > 0 ? cfg.delta(tot, tot0) : ''}</p>
<dl><div><dt>Assets</dt><dd>${num(idx.length)}<small>value ${money(val)}</small></dd></div><div><dt>Loss, per ${cfg.unit} of value</dt><dd>${cfg.per(tot / Math.max(val, 1e-9))}<small>a year</small></dd></div><div><dt>In a mapped flood area</dt><dd>${num(wet.length)}<small>${pct(wet.length / Math.max(1, idx.length) * 100)} of these assets, at 1 in 1,000 years</small></dd></div><div><dt>Hazard at the point</dt><dd>${num(ea)}<small>${cfg.eaText}</small></dd></div></dl>
${here ? `<h3>In ${esc(cfg.district(st.district))}</h3>${here.length ? `<div class="scroll"><table><tr><th></th><th class="n">Value</th><th class="n">Loss a year</th></tr>${here.slice(0, 40).map(k => `<tr><td><button type="button" class="link" data-x="${k}">${esc(label(k))}</button></td><td class="n">${money(V(k))}</td><td class="n">${money(eal(k))}</td></tr>`).join('')}</table></div>` : '<p class="note">No assets of this kind in the register here.</p>'}<button type="button" class="act" data-ad="-1">All districts</button>` : ''}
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
  const colors = (S, S0) => { compute(S, S0); return rows.map((_, k) => res[k].eal > 0 ? cfg.gradeC[grade(k)] : DRY) }
  const visible = (st) => rows.map(a => st.cls < 0 || a[R.COL.cls] === st.cls)
  const riskiest = (i, st) => (byDistrict.get(i) ?? []).filter(k => st.cls < 0 || rows[k][R.COL.cls] === st.cls).sort((a, b) => eal(b) - eal(a))[0] ?? -1
  return { rows, points, summary, card, drawCurve, colors, visible, riskiest, compute, eal, eal0, res: () => res, res0: () => res0 }
}
