// Catastrophe model: hazard -> damage -> insurance terms. Pure functions, no DOM; runs in a worker and in node.
// Money is in rupees crore (1 crore = 10 million). Depth in metres, wind as 3-second gust in m/s.

export const PERILS = ['Flood', 'Cyclone wind', 'Storm surge', 'Drought', 'Heat']
export const LINES = ['Homes', 'Commercial', 'Industrial', 'Crops']
export const SSPS = [['SSP1-2.6', 'Low emissions'], ['SSP2-4.5', 'Middle of the road'], ['SSP3-7.0', 'High emissions'], ['SSP5-8.5', 'Very high emissions']]
const RES = 0, CROP = 3, FLOOD = 0, WIND = 1, SURGE = 2, DROUGHT = 3, HEAT = 4

// Scale factors fitted once against published totals (see tests/model.test.js and the method page).
// cropClaims: insured crops are concentrated in risky seasons and villages, so they claim more than the district average.
export const CAL = { flood: 2, wind: 1.9, surge: 1.7, drought: 1.1, heat: .9, cropClaims: 5 }

export const DEFAULTS = {
  ssp: 1, year: 2050, spread: 1,          // spread: 0 = 10th percentile, 1 = median, 2 = 90th percentile of the CMIP6 ensemble
  cycloneFreq: 0,                         // % change in storm count
  protection: 0,                          // extra flood protection, 0 to 100 %
  building: 0,                            // share of weak housing upgraded, 0 to 100 %
  growth: 0,                              // real growth in exposed value, % a year
  cover: 1,                               // multiple of today's insurance take-up
  deductible: 2,                          // % of sum insured
  attach: 5, exhaust: 100,                // stop-loss treaty, as return periods of today's claims
  expense: 25, capital: 8,                // % of premium, % cost of capital
}
export const TODAY = { ...DEFAULTS, year: 2025, spread: 1 }

// ---------- maths ----------
export function rng(seed) { // mulberry32
  let a = seed >>> 0
  return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296 }
}
export function cdf(x) { // standard normal, Zelen and Severo
  const t = 1 / (1 + 0.2316419 * Math.abs(x)), d = 0.3989422804 * Math.exp(-x * x / 2)
  const p = d * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))))
  return x > 0 ? 1 - p : p
}
export function probit(p) { // Acklam
  const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239], b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572]
  const c = [-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783], d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416]
  if (p < 0.02425 || p > 0.97575) { const s = p < 0.5 ? 1 : -1, q = Math.sqrt(-2 * Math.log(p < 0.5 ? p : 1 - p)); return s * (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1) }
  const q = p - 0.5, r = q * q
  return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
}
export const gevQ = ([m, s, k], p) => m + s * ((-Math.log(p)) ** -k - 1) / k
export const level = (g, rp) => gevQ(g, 1 - 1 / rp)
export function returnPeriod([m, s, k], x) { const t = 1 + k * (x - m) / s; return t <= 0 ? (k > 0 ? 1 : 1e4) : Math.min(1e4, 1 / (1 - Math.exp(-(t ** (-1 / k))))) }
export function quantile(sorted, p) { const i = p * (sorted.length - 1), j = Math.floor(i); return sorted[j] + (i - j) * ((sorted[j + 1] ?? sorted[j]) - sorted[j]) }

// ---------- climate ----------
const MID = [2030, 2050, 2070, 2090]
export function atYear(v, year) { // v: four period values relative to 1995-2014 (centred on 2005)
  if (year <= 2030) return v[0] * Math.max(0, year - 2005) / 25
  const i = Math.min(2, Math.floor((year - 2030) / 20)), f = Math.min(1, (year - MID[i]) / 20)
  return v[i] + f * (v[i + 1] - v[i])
}
export function climate(data, p) {
  const { d, o } = data, N = d.name.length, s = p.ssp, at = (c, i) => atYear([0, 1, 2, 3].map(k => c[s][k][i]), p.year)
  const q = p.spread, gauges = Object.values(o.sea), out = { rain: new Float64Array(N), tmax: new Float64Array(N), hd40: new Float64Array(N), pr: new Float64Array(N), slr: new Float64Array(N) }
  for (let i = 0; i < N; i++) {
    out.rain[i] = at(d.cmip.rx5[q], i); out.tmax[i] = at(d.cmip.tmax[q], i); out.hd40[i] = at(d.cmip.hd40, i); out.pr[i] = at(d.cmip.pr, i)
    if (d.low[i] > 0) { const g = data.gauge[i]; out.slr[i] = atYear(gauges[g].proj[s].map(x => x[q]), p.year) }
  }
  out.sst = atYear(o.sst[s], p.year)
  return out
}
export function prepare(d, o, st) { // nearest tide gauge per coastal district
  const g = Object.values(o.sea), gauge = d.lon.map((x, i) => { let b = 0, m = 1e9; g.forEach((a, k) => { const r = Math.hypot(a.ll[0] - x, a.ll[1] - d.lat[i]); if (r < m) { m = r; b = k } }); return b })
  return { d, o, st, gauge }
}

// ---------- vulnerability ----------
// Depth-damage for Asia from Huizinga et al. (2017), JRC. Columns: homes, commercial, industrial.
const DD = [[0, .33, .49, .62, .72, .87, .93, .98, 1], [0, .38, .54, .66, .76, .88, .94, .98, 1], [0, .28, .48, .63, .72, .86, .91, .96, 1]], DX = [0, .5, 1, 1.5, 2, 3, 4, 5, 6]
export function depthDamage(line, h) {
  if (h <= 0) return 0
  if (line === CROP) return Math.min(1, h * 0.75)
  for (let k = 1; k < 9; k++) if (h <= DX[k]) return DD[line][k - 1] + (DD[line][k] - DD[line][k - 1]) * (h - DX[k - 1]) / (DX[k] - DX[k - 1])
  return 1
}
const V0 = 25
export function windDamage(v, half) { const x = Math.max(0, v - V0) / (half - V0), c = x * x * x; return c / (1 + c) } // Emanuel (2011)
export const halfSpeed = (line, weak) => line === RES ? 118 - 46 * weak : line === 1 ? 118 : line === 2 ? 112 : 78

// Everything that depends on the settings but not on the simulated year.
export function setup(data, p) {
  const { d } = data, N = d.name.length, c = climate(data, p), grow = (1 + p.growth / 100) ** Math.max(0, p.year - 2025)
  const val = [d.res, d.com, d.ind, d.crop].map(a => a.map(x => x * grow)), cap = [.95, .95, .95, .85]
  const ins = [d.iRes, d.iCom, d.iInd, d.iCrop].map((a, l) => a.map(x => Math.min(cap[l], x * p.cover)))
  const weak = d.kut.map(k => k * (1 - p.building / 100)), g = [], T = [], yT = [], x100 = [], t10 = [], yT10 = []
  for (let i = 0; i < N; i++) {
    const r = 1 + c.rain[i] / 100; g.push([d.gF[i][0] * r, d.gF[i][1] * r, d.gF[i][2]])
    const prot = (2.5 + 2 * d.urban[i]) * (1 + p.protection / 100 * 4)
    T.push(level(d.gF[i], prot)); x100.push(level(d.gF[i], 100)); t10.push(level(d.gF[i], 10))
    yT.push(probit(1 - 1 / Math.max(1.0001, returnPeriod(g[i], T[i])))); yT10.push(probit(1 - 1 / Math.max(1.0001, returnPeriod(g[i], t10[i]))))
  }
  return { N, c, grow, val, ins, weak, g, T, yT, x100, t10, yT10, ded: p.deductible / 100, cropDed: .05 }
}

// Flood in one district for a 5-day rainfall of x mm: [share of assets flooded, depth]
export function flood(data, S, i, x) {
  const e = (x - S.T[i]) / (S.x100[i] - level(data.d.gF[i], 3))
  if (e <= 0) return [0, 0]
  return [data.d.fs[i] * Math.min(.9, .11 * CAL.flood * e ** 1.3), Math.min(4, .25 + .75 * e)]
}
export function surge(data, S, i, v, tide) { // tide: -1..1
  const { d } = data; if (!(d.low[i] > 0) || v < 18) return [0, 0]
  const h = d.shelf[i] * 2.2 * (v / 50) ** 2 + .35 * tide + S.c.slr[i] - .9
  return h <= 0 ? [0, 0] : [Math.min(.9, d.low[i] * .36 * CAL.surge * Math.min(1, h / 2.5)), Math.min(5, h * .7)]
}

// Adds one damage pattern to the running totals. share: fraction of assets hit, dmg: mean damage ratio of those hit.
function claimRatio(share, dmg, ded, spreadOut) { return spreadOut ? (dmg > 0 ? share * dmg * Math.exp(-ded / dmg) : 0) : share * Math.max(0, dmg - ded) }

export function simulate(data, p, opt = {}) {
  const years = opt.years ?? 4000, { d, st } = data, S = setup(data, p), { N } = S, rand = rng(7), K = d.L[0][0].length
  const gauss = () => { let u = rand(); return probit(u < 1e-9 ? 1e-9 : u) }
  const L = d.L.map(a => Float64Array.from(a.flat(), x => x / 1000)), resid = L.map(a => Float64Array.from({ length: N }, (_, i) => { let s = 0; for (let k = 0; k < K; k++) s += a[i * K + k] ** 2; return Math.sqrt(Math.max(.02, 1 - s)) }))
  const econ = Array.from({ length: 5 }, () => new Float64Array(N)), gross = Array.from({ length: 5 }, () => new Float64Array(N))
  const lp = LINES.map(() => [new Float64Array(5), new Float64Array(5)]), dist = new Float32Array(N * years)
  const yE = new Float64Array(years), yG = new Float64Array(years), yO = new Float64Array(years), yP = Array.from({ length: 5 }, () => new Float64Array(years)), para = new Float64Array(N)
  const basis = { hit: new Float64Array(N), false: new Float64Array(N), miss: new Float64Array(N) }, dv = d.name.map((_, i) => S.val.reduce((s, v) => s + v[i], 0))
  const intens = 1 + .025 * S.c.sst, rate = st.rate * (1 + p.cycloneFreq / 100), z = new Float64Array(K), Y = [0, 1, 2].map(() => new Float64Array(N))
  const half = LINES.map((_, l) => S.weak.map(w => halfSpeed(l, w)))
  const yHeat = d.gH.map((g, i) => { const t = Math.max(36, level(g, 4)); return [t, probit(Math.min(.99999, 1 - 1 / Math.max(1.0001, returnPeriod([g[0] + S.c.tmax[i], g[1], g[2]], t))))] })
  const dryShift = d.name.map((_, i) => .22 * S.c.tmax[i] - .35 * S.c.pr[i] / 100 / Math.max(.12, d.jcv[i]))
  let Yr = 0
  const add = (i, l, k, share, dmg, ded, spreadOut) => {
    const e = S.val[l][i] * share * dmg; if (!(e > 0)) return
    const c = S.val[l][i] * S.ins[l][i] * Math.min(.9, claimRatio(share, dmg, ded, spreadOut) * (l === CROP ? CAL.cropClaims : 1))
    econ[k][i] += e; gross[k][i] += c; lp[l][0][k] += e; lp[l][1][k] += c; dist[i * years + Yr] += e; yE[Yr] += e; yG[Yr] += c; yP[k][Yr] += c
  }
  for (Yr = 0; Yr < years; Yr++) {
    for (let k = 0; k < K; k++) z[k] = gauss()
    for (let h = 0; h < 3; h++) for (let i = 0, a = L[h], o = 0; i < N; i++) { let s = 0; for (let k = 0; k < K; k++) s += a[o++] * z[k]; Y[h][i] = s + resid[h][i] * gauss() }
    for (let i = 0; i < N; i++) {
      if (Y[0][i] > Math.min(S.yT[i], S.yT10[i])) {
        const x = gevQ(S.g[i], Math.min(.99995, cdf(Y[0][i]))), e0 = yE[Yr]
        if (Y[0][i] > S.yT[i]) {
          const [f, h] = flood(data, S, i, x)
          for (let l = 0; l < 3; l++) add(i, l, FLOOD, f, depthDamage(l, l === RES ? h * (.8 + .6 * S.weak[i]) : h * .8), S.ded)
          add(i, CROP, FLOOD, f, Math.min(.8, .35 + h * .25), S.cropDed)
        }
        // Basis risk of the rainfall-trigger cover: a payout with no real flood loss, or a flood loss over 0.1% of assets with no payout
        const pay = Math.min(1, Math.max(0, (x - S.t10[i]) / (S.x100[i] - S.t10[i]))), lost = yE[Yr] - e0 > dv[i] * 1e-3; para[i] += pay
        if (pay > 0) lost ? basis.hit[i]++ : basis.false[i]++; else if (lost) basis.miss[i]++
      }
      const dry = Y[2][i] + dryShift[i] - .95
      if (dry > 0) { const m = Math.min(.75, dry * .2) * CAL.drought * (1 - .8 * d.irr[i]); add(i, CROP, DROUGHT, 1, m, S.cropDed, true) }
      if (Y[1][i] > yHeat[i][1]) { const g = d.gH[i], x = gevQ([g[0] + S.c.tmax[i], g[1], g[2]], Math.min(.9999, cdf(Y[1][i]))); add(i, CROP, HEAT, 1, Math.min(.35, Math.max(0, x - yHeat[i][0]) * .022 * CAL.heat), S.cropDed, true) }
    }
    let n = 0, occ = yG[Yr]; for (let t = Math.exp(-rate), q = rand(); q > t; n++) q *= rand() // occurrence: the monsoon season counts as one event, each storm as another
    for (; n > 0; n--) {
      const before = yG[Yr]
      const [js, ws] = st.ev[Math.floor(rand() * st.ev.length)], tide = rand() * 2 - 1
      for (let k = 0; k < js.length; k++) {
        const i = js[k], v = ws[k] / 10 * intens; if (v <= V0) continue
        for (let l = 0; l < 4; l++) add(i, l, WIND, 1, CAL.wind * windDamage(v, half[l][i]), l === CROP ? S.cropDed : S.ded, true)
        const [f, h] = surge(data, S, i, v, tide)
        if (f > 0) for (let l = 0; l < 4; l++) add(i, l, SURGE, f, l === CROP ? .9 : depthDamage(l, h), S.ded)
      }
      occ = Math.max(occ, yG[Yr] - before)
    }
    yO[Yr] = occ
  }
  const inv = 1 / years, p100 = new Float64Array(N)
  for (let i = 0; i < N; i++) p100[i] = quantile(dist.subarray(i * years, (i + 1) * years).sort(), .99)
  for (const a of [...econ, ...gross, ...lp.flat(), para]) for (let i = 0; i < a.length; i++) a[i] *= inv
  for (const a of Object.values(basis)) for (let i = 0; i < N; i++) a[i] *= inv
  return { years, econ, gross, lp, p100, para, basis, yE, yG, yO, yP, distValue: d.name.map((_, i) => S.val.reduce((s, v) => s + v[i], 0)), distInsured: d.name.map((_, i) => S.val.reduce((s, v, l) => s + v[i] * S.ins[l][i], 0)), value: S.val.map(a => a.reduce((s, x) => s + x, 0)), climate: S.c, insured: S.val.map((a, l) => a.reduce((s, x, i) => s + x * S.ins[l][i], 0)) }
}

// ---------- insurance ----------
export const mean = a => a.reduce((s, x) => s + x, 0) / a.length
export function curve(a) { const s = Float64Array.from(a).sort(); return rp => quantile(s, 1 - 1 / rp) }
export function finance(sim, p, base) { // base: today's claims, which fix the treaty in rupees
  const q0 = curve(base.yG), attach = q0(p.attach), exhaust = Math.max(attach, q0(p.exhaust)), ceded = sim.yG.map(x => Math.min(exhaust - attach, Math.max(0, x - attach))), net = sim.yG.map((x, i) => x - ceded[i])
  const q = curve(sim.yG), qe = curve(sim.yE), aal = mean(sim.yG), n = curve(net), s = Float64Array.from(sim.yG).sort(), tail = mean(s.slice(Math.floor(s.length * .99)))
  const load = p.capital / 100 * Math.max(0, q(200) - aal), premium = (aal + load) / (1 - p.expense / 100)
  let over = 0; for (const x of sim.yG) if (x > exhaust) over++
  return { oep: curve(sim.yO), attach, exhaust, aal, econ: mean(sim.yE), ceded: mean(ceded), net: mean(net), pml: q, pmlNet: n, pmlEcon: qe, tail, load, premium, burnout: over / sim.yG.length, gap: 1 - aal / mean(sim.yE) }
}

// Average sum insured per policy, rupees crore: homes 18 lakh, commercial 1.8 crore, industrial 25 crore, farmer 62 thousand.
export const POLICY = [.18, 1.8, 25, .0062]

// ---------- replay of a real event on today's exposure ----------
export function replay(data, p, ev, day = Infinity) {
  const S = setup(data, { ...p, year: 2025, growth: 0, ssp: 1 }), { d } = data, N = S.N, loss = new Float64Array(N), claims = new Float64Array(N), count = [0, 0, 0, 0], byLine = [0, 0, 0, 0], byPeril = [0, 0, 0], r5 = new Float64Array(N), gust = new Float64Array(N)
  const last = Math.min(ev.rain.length - 1, Math.floor(day)), region = ev.region && new Set(ev.region)
  if (last >= 0) r5.set(ev.eq[last]) // rarest of the 5- and 10-day totals so far, as an equivalent 5-day rainfall
  ev.wi?.forEach((i, k) => { if (arrival(ev, d, i) <= day) gust[i] = ev.wv[k] })
  const add = (i, l, k, f, m, ded, sp) => { const e = S.val[l][i] * f * m; if (!(e > 0)) return; const c = S.val[l][i] * S.ins[l][i] * Math.min(.9, claimRatio(f, m, ded, sp) * (l === CROP ? CAL.cropClaims : 1)); loss[i] += e; claims[i] += c; byLine[l] += c; byPeril[k] += c; if (c > 0) count[l] += S.val[l][i] * S.ins[l][i] / POLICY[l] * (sp ? Math.exp(-ded / m) : f) }
  for (let i = 0; i < N; i++) {
    if (region ? region.has(d.state[i]) : gust[i] > 15) {
      const [f, h] = flood(data, S, i, r5[i])
      for (let l = 0; l < 3; l++) add(i, l, FLOOD, f, depthDamage(l, l === RES ? h * (.8 + .6 * S.weak[i]) : h * .8), S.ded)
      add(i, CROP, FLOOD, f, Math.min(.8, .35 + h * .25), S.cropDed)
    }
    if (gust[i] > V0) {
      for (let l = 0; l < 4; l++) add(i, l, WIND, 1, CAL.wind * windDamage(gust[i], halfSpeed(l, S.weak[i])), l === CROP ? S.cropDed : S.ded, true)
      const [f, h] = surge(data, S, i, gust[i], 0); if (f > 0) for (let l = 0; l < 4; l++) add(i, l, SURGE, f, l === CROP ? .9 : depthDamage(l, h), S.ded)
    }
  }
  const sum = a => a.reduce((s, x) => s + x, 0)
  return { loss, claims, r5, gust, count, byLine, byPeril, econ: sum(loss), gross: sum(claims) }
}
const cache = new WeakMap()
export function arrival(ev, d, i) { // day the storm centre passes closest
  if (!cache.has(ev)) cache.set(ev, {})
  const c = cache.get(ev); if (c[i] != null) return c[i]
  let b = 0, m = 1e9; for (const [x, y, , t] of ev.track) { const r = Math.hypot(x - d.lon[i], y - d.lat[i]); if (r < m) { m = r; b = t } }
  return c[i] = b
}
// Assumed lags (lognormal): claims reported with a median of 12 days, paid with a median of 80 days.
export const claimsTiming = t => [cdf(Math.log(Math.max(t, .01) / 12) / .9), cdf(Math.log(Math.max(t, .01) / 80) / .7)]

// ---------- city flood ----------
export function cityHazard(data, c, p, rp, source) {
  const g = data.d.gF[c.d], cl = climate(data, p), r = 1 + cl.rain[c.d] / 100, x = level(g, rp) * r, x2 = level(g, 2), x100 = level(g, 100)
  const stage = Math.max(0, 1.9 * (x - x2) / (x100 - x2) * (1 - .5 * p.protection / 100)), k = c.gauge ? Object.keys(data.o.sea).indexOf(c.gauge) : -1
  const slr = k < 0 ? 0 : atYear(Object.values(data.o.sea)[k].proj[p.ssp].map(a => a[p.spread]), p.year), sh = data.d.shelf[c.d] || 1.2
  const sea = k < 0 ? 0 : 1.1 + sh * .62 * Math.log(rp) * (1 + .05 * cl.sst) + slr - .6 * p.protection / 100
  return { rain: x, stage: source === 'sea' ? 0 : stage, sea: source === 'rain' || k < 0 ? 0 : sea, slr }
}
export const cellDepth = (h, elev, hand, dist) => Math.max(0, h.stage * Math.exp(-dist / 190) - hand, h.sea > 0 ? h.sea - elev - dist * .022 : 0)
