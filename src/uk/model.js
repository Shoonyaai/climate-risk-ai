// UK flood catastrophe model: event-based, three sources of flooding, buildings only. Pure functions; runs in a worker and in node.
// Money is in £ million unless a name says otherwise. Depths in metres.
import { rng, cdf, probit, gevQ, level, returnPeriod, atYear } from '../model.js'
export { level, returnPeriod }

export const SUB = ['River', 'Surface water', 'Coastal']
export const SSPS = [['SSP1-2.6', 'Low emissions'], ['SSP2-4.5', 'Middle of the road'], ['SSP3-7.0', 'High emissions'], ['SSP5-8.5', 'Very high emissions']]
// Depth of water at a building, in metres, for each e-fold that an event's return period exceeds the building's flood onset.
// Fitted once against insured flood losses, see the method page.
export const CAL = { river: .04, surface: .015, coast: .04, shape: 2.5, floor: .15 }    // floor: typical height of the ground floor above ground, m
export const LAMBDA = [1, 1.5, 1]                               // flood-producing events a year across the UK, by source
// Environment Agency likelihood bands, as return periods in years: High (more often than 1 in 30), Medium, Low, Very low (rarer than 1 in 1,000).
export const BANDS = ['High', 'Medium', 'Low', 'Very low'], BAND_RP = [[3, 30], [30, 100], [100, 1000], [1000, 10000]]
const DMAX = [3, 1.2, 3], KEEP_OUT = .6
export const CORR = [.85, .85, .95]                                          // shrinks the historical rain correlation: one storm floods a region, not the country

export const DEFAULTS = {
  ssp: 1, year: 2050, spread: 1,
  defences: 0,          // % raise in the standard of river and coastal defences (every onset return period x 1 + 3 * share)
  suds: 0,              // % extra drainage capacity from sustainable drainage (surface water onsets x 1 + 2 * share)
  resist: 0,            // % of at-risk homes fitted with flood doors, barriers and non-return valves
  resil: 0,             // % of at-risk homes refitted to recover fast (tiled floors, raised sockets)
  growth: 0,            // real growth in rebuild values, % a year
  takeup: 86,           // % of homes with buildings insurance
  excess: 350,          // £ per home claim; ten times this for commercial
  xlAttach: 10, xlExhaust: 200,   // per-event reinsurance, as return periods of today's biggest event
  expense: 30, capital: 8,
}
export const TODAY = { ...DEFAULTS, year: 2025 }

// Depth-damage: JRC curves for Europe (Huizinga et al. 2017), with a floor for drying and clean-up at shallow depth as in the UK Multi-Coloured Manual.
const DX = [0, .05, .3, .6, 1, 1.5, 2, 3, 4, 5, 6]
const DD = [[0, .08, .18, .28, .40, .50, .60, .75, .85, .95, 1], [0, .06, .12, .2, .30, .45, .55, .75, .90, 1, 1], [0, .05, .1, .17, .27, .40, .52, .70, .85, 1, 1]]
export function damage(kind, h) { if (h <= 0) return 0; for (let k = 1; k < DX.length; k++) if (h <= DX[k]) return DD[kind][k - 1] + (DD[kind][k] - DD[kind][k - 1]) * (h - DX[k - 1]) / (DX[k] - DX[k - 1]); return 1 }
// v: ln(event RP / onset RP). A country may set a shape per source (CAL.shapes) in place of the shared one.
export const depthOf = (k, v) => v <= 0 ? 0 : Math.min(DMAX[k], [CAL.river, CAL.surface, CAL.coast][k] * v ** (CAL.shapes ? CAL.shapes[k] : CAL.shape))
// Within a band, onsets are spread evenly in log return period. G(u) = integral over v from 0 to u of damage(depth(v) - floor):
// the mean damage of a band is [G(L - ln a) - G(L - ln c)] / ln(c / a) for an event of return period e^L.
// Cached by a small number; prepare() clears the cache when a country's data file sets its own constants.
let TABS = [], UMAX = 12, NU = 600
function tab(src, kind, keep, what) {
  const id = ((src * 3 + kind) * 2 + (keep ? 1 : 0)) * 2 + (what ? 1 : 0); if (TABS[id]) return TABS[id]
  const a = new Float64Array(NU + 1), du = UMAX / NU
  for (let j = 1; j <= NU; j++) { const z = depthOf(src, (j - .5) * du) - CAL.floor, ok = z > 0 && !(keep && z < KEEP_OUT); a[j] = a[j - 1] + (ok ? (what ? 1 : damage(kind, z)) : 0) * du }
  const f = u => { if (u <= 0) return 0; const x = Math.min(NU, u / du), j = Math.floor(x); return j >= NU ? a[NU] + (u - UMAX) * (a[NU] - a[NU - 1]) / du : a[j] + (x - j) * (a[j + 1] - a[j]) }
  TABS[id] = f; return f
}
// Asset types: 0-4 homes, 5-7 commercial. A flat floods only if it is on the ground floor, about a third of flats.
export const kindOf = t => t < 5 ? 0 : t === 7 ? 2 : 1
export const shareOf = t => t === 3 ? 1 / 3 : 1

// Storm tide curves from COAST-RP: levels at return periods 1 to 1,000 years, interpolated in log return period.
const TRP = [1, 2, 5, 10, 25, 50, 100, 250, 500, 1000].map(Math.log)
export function tideAt(c, rp) {
  const x = Math.log(Math.max(1, rp)); let j = 1; while (j < TRP.length - 1 && x > TRP[j]) j++
  return c[j - 1] + (c[j] - c[j - 1]) * (x - TRP[j - 1]) / (TRP[j] - TRP[j - 1])
}
export function tideRP(c, h) {
  let j = 1; while (j < c.length - 1 && h > c[j]) j++
  const t = (h - c[j - 1]) / Math.max(1e-6, c[j] - c[j - 1]); return Math.min(1e5, Math.max(1, Math.exp(TRP[j - 1] + t * (TRP[j] - TRP[j - 1]))))
}
const count = (d, k, i) => { let n = 0; for (let b = 0; b < 4; b++) n += d.bR[k][b][i] + d.bC[k][b][i]; return n }
// A country's data file may set its own likelihood bands per source (d.bands), events a year (d.lambda) and depth constants (d.cal).
export function prepare(d, port) {
  if (d.cal) { Object.assign(CAL, d.cal); TABS = [] }
  const N = d.name.length, gauges = Object.values(d.sea), byLad = Array.from({ length: N }, () => []), bands = d.bands ?? [BAND_RP, BAND_RP, BAND_RP], lambda = d.lambda ?? LAMBDA
  port?.a.forEach((a, k) => byLad[a[0]].push(k))
  const coastal = d.name.map((_, i) => count(d, 2, i) > 0 ? i : -1).filter(i => i >= 0)
  return { d, port, N, gauges, byLad, coastal, bands, lambda }
}
// Change since today (2025), so the TODAY run has no climate shift.
export function climate(data, p) {
  const { d, N, gauges } = data, s = p.ssp, q = p.spread, at = (c, i, y) => atYear([0, 1, 2, 3].map(k => c[s][k][i]), y)
  const out = { rx5: new Float64Array(N), rx1: new Float64Array(N), slr: new Float64Array(N) }
  for (let i = 0; i < N; i++) {
    out.rx5[i] = at(d.cmip.rx5[q], i, p.year) - at(d.cmip.rx5[q], i, 2025); out.rx1[i] = at(d.cmip.rx1[q], i, p.year) - at(d.cmip.rx1[q], i, 2025)
    const g = gauges[d.gauge[i]].proj[s].map(x => x[q]); out.slr[i] = atYear(g, p.year) - atYear(g, 2025)
  }
  out.warm = atYear(d.warm[s], p.year) - atYear(d.warm[s], 2025)
  return out
}
const ups = p => [1 + 3 * p.defences / 100, 1 + 2 * p.suds / 100, 1 + 3 * p.defences / 100]

// Everything that depends on the settings but not on the simulated year.
export function setup(data, p) {
  const { d, N, gauges } = data, c = climate(data, p), grow = (1 + p.growth / 100) ** Math.max(0, p.year - 2025), up = ups(p)
  const S = { c, grow, N, up, lnUp: up.map(Math.log), g: [[], []], g0: [[], []], tide: [], yT: [[], [], []], vr: [], vc: [], pr: [], pc: [] }
  for (let i = 0; i < N; i++) {
    S.vr.push(d.vres[i] * grow); S.vc.push(d.vcom[i] * grow); S.pr.push(d.vres[i] * grow / Math.max(1, d.homes[i])); S.pc.push(d.vcom[i] * grow / Math.max(1, d.nonres[i]))
    const sc = [1 + c.rx5[i] / 100, 1 + c.rx1[i] / 100], base = [d.g5[i], d.g1[i]]
    for (let k = 0; k < 2; k++) {
      const g0 = base[k], g = [g0[0] * sc[k], g0[1] * sc[k], g0[2]]; S.g[k].push(g); S.g0[k].push(g0)
      const tmin = data.bands[k][0][0] * up[k]; S.yT[k].push(count(d, k, i) > 0 ? eventCut(1 - 1 / returnPeriod(g, level(g0, tmin)), data.lambda[k]) : Infinity)
    }
    const tc = gauges[d.gauge[i]].rpl; S.tide.push(tc)
    const t2 = data.bands[2][0][0] * up[2], e2 = CAL.slrDepth ? Math.max(1.0001, t2 / Math.exp(c.slr[i] / CAL.slrDepth)) : tideRP(tc, tideAt(tc, t2) - c.slr[i])
    S.yT[2].push(count(d, 2, i) > 0 ? eventCut(1 - 1 / e2, data.lambda[2]) : Infinity)
  }
  return S
}
// Events arrive as a Poisson process, so an event exceeds x with chance (1 - F_annual(x)) ... matched by F_event = 1 + ln(F_annual) / lambda.
const eventCut = (Fa, lam) => { const u = 1 + Math.log(Math.max(1e-12, Fa)) / lam; return u <= 0 ? -Infinity : u >= 1 ? Infinity : probit(u) }
const annualP = (u, lam) => Math.exp(-lam * (1 - u))

// Severity of an event in district i from source k: ln of its return period at today's climate and defences, less the defence and drainage
// upgrades, given its annual-equivalent probability pa under the scenario. Buildings whose onset is below this flood.
export function severity(S, i, k, pa) {
  let rp
  // Sea level rise: by default it raises the storm tide, read back as a rarer return period. A country can instead set CAL.slrDepth, the
  // metres of water per e-fold of return period at a typical building, so rise adds about its own height to the water.
  if (k === 2) rp = CAL.slrDepth ? Math.exp(S.c.slr[i] / CAL.slrDepth) / (1 - pa) : tideRP(S.tide[i], tideAt(S.tide[i], 1 / (1 - pa)) + S.c.slr[i])
  else rp = returnPeriod(S.g0[k][i], gevQ(S.g[k][i], pa))
  return Math.log(rp) - S.lnUp[k]
}
// Loss to one district's buildings from source k in an event of severity L.
export function districtLoss(data, S, p, i, k, L) {
  const { d } = data, r = p.resist / 100, rf = 1 - .4 * p.resil / 100, BR = data.bands[k]
  let res = 0, com = 0, wetR = 0, wetRk = 0, wetC = 0
  for (let b = 0; b < 4; b++) {
    const nR = d.bR[k][b][i], nC = d.bC[k][b][i]; if (!(nR + nC)) continue
    const la = Math.log(BR[b][0]), lc = Math.log(BR[b][1]), w = lc - la; if (L <= la) break
    const u2 = L - la, u1 = Math.max(0, L - lc), D = f => (f(u2) - f(u1)) / w
    res += nR * ((1 - r) * D(tab(k, 0, false, 0)) + r * D(tab(k, 0, true, 0))) * rf; com += nC * D(tab(k, 1, false, 0))
    wetR += nR * D(tab(k, 0, false, 1)); wetRk += nR * D(tab(k, 0, true, 1)); wetC += nC * D(tab(k, 1, false, 1))
  }
  if (!(res + com)) return null
  const lr = S.pr[i] * res, lc = S.pc[i] * com, nr = (1 - r) * wetR + r * wetRk, nc = wetC
  const cr = Math.max(0, lr * p.takeup / 100 - nr * p.takeup / 100 * p.excess / 1e6), cc = Math.max(0, lc * .93 - nc * .93 * p.excess * 10 / 1e6)
  return { loss: lr + lc, claims: cr + cc, homes: nr, firms: nc }
}

// One asset in one event. a: [lad, lon, lat, type, built, value_k, floor_m, river_T, surface_T, coast_T]; T: flood onset in years, -1 if not at risk.
export function assetDepth(a, k, L) { const T = a[7 + k]; return T > 0 ? depthOf(k, L - Math.log(T)) - a[6] : 0 }
export function assetLoss(a, k, L, p, key) {
  const z = assetDepth(a, k, L); if (z <= 0) return 0
  const t = a[3], home = t < 5, fit = (key * 2654435761 >>> 0) / 4294967296, fit2 = (key * 40503 + 7 >>> 0) % 1000 / 1000
  if (home && fit < p.resist / 100 && z < KEEP_OUT) return 0
  return a[5] / 1000 * damage(kindOf(t), z) * shareOf(t) * (home && fit2 < p.resil / 100 ? .6 : 1)
}

export function simulate(data, p, opt = {}) {
  const years = opt.years ?? 5000, { d, N, port, byLad, coastal } = data, S = setup(data, p), rand = rng(11), K = d.L5[0].length
  const gauss = () => { const u = rand(); return probit(u < 1e-12 ? 1e-12 : u) }
  const Ls = [d.L5, d.L1, d.LC].map((L, k) => Float64Array.from(L.flat(), x => x / 1000 * CORR[k]))
  const resid = Ls.map(a => Float64Array.from({ length: N }, (_, i) => { let s = 0; for (let j = 0; j < K; j++) s += a[i * K + j] ** 2; return Math.sqrt(Math.max(.05, 1 - s)) }))
  const all = Array.from({ length: N }, (_, i) => i), members = [all, all, coastal]
  const econ = [0, 1, 2].map(() => new Float64Array(N)), gross = [0, 1, 2].map(() => new Float64Array(N)), homes = [0, 1, 2].map(() => new Float64Array(N)), dist = new Float32Array(N * years)
  const yE = new Float64Array(years), yG = new Float64Array(years), top = [0, 1, 2].map(() => new Float64Array(years)), ySub = [0, 1, 2].map(() => new Float64Array(years))
  const nA = port ? port.a.length : 0, aal = new Float64Array(nA), aSub = [0, 1, 2].map(() => new Float64Array(nA)), wetYears = new Float64Array(nA), lastWet = new Int32Array(nA).fill(-1)
  const yA = new Float64Array(years), yAO = new Float64Array(years), z = new Float64Array(K)
  for (let Yr = 0; Yr < years; Yr++) {
    for (let k = 0; k < 3; k++) {
      let n = 0; for (let t = Math.exp(-data.lambda[k]), q = rand(); q > t; n++) q *= rand()
      for (; n > 0; n--) {
        for (let j = 0; j < K; j++) z[j] = gauss()
        let evG = 0, evA = 0; const L = Ls[k], R = resid[k], yT = S.yT[k]
        for (const i of members[k]) {
          let y = 0; for (let j = 0, o = i * K; j < K; j++) y += L[o + j] * z[j]
          y += R[i] * gauss(); if (y <= yT[i]) continue
          const pa = Math.min(.99999, annualP(cdf(y), data.lambda[k])), sev = severity(S, i, k, pa), r = districtLoss(data, S, p, i, k, sev)
          if (r) { econ[k][i] += r.loss; gross[k][i] += r.claims; homes[k][i] += r.homes; dist[i * years + Yr] += r.loss; yE[Yr] += r.loss; yG[Yr] += r.claims; ySub[k][Yr] += r.claims; evG += r.claims }
          for (const a of byLad[i]) { const x = assetLoss(port.a[a], k, sev, p, a); if (x > 0) { aal[a] += x; aSub[k][a] += x; evA += x; if (lastWet[a] !== Yr) { lastWet[a] = Yr; wetYears[a]++ } } }
        }
        yA[Yr] += evA; if (evA > yAO[Yr]) yAO[Yr] = evA
        const t = top.map(a => a[Yr]); if (evG > t[0]) { top[2][Yr] = t[1]; top[1][Yr] = t[0]; top[0][Yr] = evG } else if (evG > t[1]) { top[2][Yr] = t[1]; top[1][Yr] = evG } else if (evG > t[2]) top[2][Yr] = evG
      }
    }
  }
  const inv = 1 / years, p100 = new Float64Array(N)
  for (let i = 0; i < N; i++) { const s = dist.subarray(i * years, (i + 1) * years).sort(); p100[i] = s[Math.floor(.99 * (years - 1))] }
  for (const a of [...econ, ...gross, ...homes, aal, ...aSub, wetYears]) for (let i = 0; i < a.length; i++) a[i] *= inv
  return { years, econ, gross, homes, p100, yE, yG, yO: top[0], top, ySub, aal, aSub, pWet: wetYears, yA, yAO, climate: S.c,
    value: S.vr.map((v, i) => v + S.vc[i]), insured: S.vr.map((v, i) => v * p.takeup / 100 + S.vc[i] * .93) }
}

// ---------- insurance ----------
const sortedArr = a => Float64Array.from(a).sort(), q = (s, rp) => { const i = (1 - 1 / rp) * (s.length - 1), j = Math.floor(i); return s[j] + (i - j) * ((s[j + 1] ?? s[j]) - s[j]) }
export const mean = a => { let s = 0; for (const x of a) s += x; return s / a.length }
export function finance(sim, p, base) {
  const o0 = sortedArr(base.yO), attach = q(o0, p.xlAttach), exhaust = Math.max(attach, q(o0, p.xlExhaust)), w = exhaust - attach
  const ceded = sim.yG.map((_, y) => sim.top.reduce((s, t) => s + Math.min(w, Math.max(0, t[y] - attach)), 0)), net = sim.yG.map((x, y) => x - ceded[y])
  const sg = sortedArr(sim.yG), aal = mean(sim.yG), load = p.capital / 100 * Math.max(0, q(sg, 200) - aal), premium = (aal + load) / (1 - p.expense / 100)
  let hit = 0; for (const x of sim.yO) if (x > exhaust) hit++
  return { attach, exhaust, aal, econ: mean(sim.yE), ceded: mean(ceded), net: mean(net), premium, load, aep: rp => q(sg, rp), oep: rp => q(sortedArr(sim.yO), rp), burnout: hit / sim.yO.length }
}

// ---------- deterministic views: a given return period everywhere ----------
// Buildings where water reaches the ground at least once in rp years, by source, with the scenario's climate and defences.
export function atRisk(data, S, rp) {
  const { d, N } = data, pa = 1 - 1 / rp, out = [0, 1, 2, 3].map(() => new Float64Array(N))
  for (let i = 0; i < N; i++) for (let k = 0; k < 3; k++) {
    const L = severity(S, i, k, pa); let n = 0
    for (let b = 0; b < 4; b++) { const la = Math.log(data.bands[k][b][0]), lc = Math.log(data.bands[k][b][1]); n += (d.bR[k][b][i] + d.bC[k][b][i]) * Math.min(1, Math.max(0, (L - la) / (lc - la))) }
    out[k][i] = n; out[3][i] += n                       // the three sources count different buildings, so they add
  }
  return out
}
// Depth and loss to one asset at a return period: the worst of the three sources.
export function assetAt(S, a, rp, p, key) {
  let best = { depth: 0, loss: 0, k: -1 }
  for (let k = 0; k < 3; k++) { if (a[7 + k] < 0) continue; const L = severity(S, a[0], k, 1 - 1 / rp), depth = assetDepth(a, k, L) + a[6], loss = assetLoss(a, k, L, p, key); if (depth > best.depth) best = { depth, loss, k } }
  return best
}

// ---------- stress tests ----------
// A real storm's rain pattern on today's buildings. sev = 0 replays the rain as recorded. Otherwise the pattern is shifted
// (in normal-score space) until the worst-hit district sees a 1-in-sev-year rain, as regulators scale historical footprints.
// The surge test raises the sea along a stretch of coast to a 1-in-sev-year level at every gauge there.
export const SURGE_TEST = { id: 'surge', title: 'North Sea surge', note: 'East coast from the Thames to the Tweed, the path of the 1953 surge', box: [-1.9, 51.25, 2, 55.8] }
export function stress(data, p, ev, sev = 0, day = Infinity) {
  const { d, N } = data, S = setup(data, { ...p, growth: 0 }), loss = new Float64Array(N), claims = new Float64Array(N), rp = new Float64Array(N)
  const out = { loss, claims, rp, homes: 0, firms: 0, bySub: [0, 0, 0], econ: 0, gross: 0, worst: 0 }
  const add = (i, k, pa) => { const r = districtLoss(data, S, p, i, k, severity(S, i, k, pa)); if (!r) return; loss[i] += r.loss; claims[i] += r.claims; out.homes += r.homes; out.firms += r.firms; out.bySub[k] += r.claims }
  const P = x => probit(Math.min(.9999, Math.max(1e-4, x)))
  if (ev.box) {                                       // a surge test: the sea along a stretch of coast
    const [x0, y0, x1, y1] = ev.box, pa = 1 - 1 / Math.max(2, sev || 100)
    for (const i of data.coastal) if (d.lon[i] >= x0 && d.lon[i] <= x1 && d.lat[i] >= y0 && d.lat[i] <= y1) { rp[i] = sev || 100; add(i, 2, pa) }
  } else {
    const last = Math.min(ev.eq.length - 1, Math.floor(day)); if (last < 0) return out
    const zf = (k, i, row) => { const g = k ? d.g1[i] : d.g5[i], x = k ? ev.r1[row][i] : ev.eq[row][i]; return P(1 - 1 / returnPeriod(g, Math.max(.1, x))) }
    const z = [0, 1].map(k => Float64Array.from({ length: N }, (_, i) => zf(k, i, last)))
    let top = -9; for (let i = 0; i < N; i++) top = Math.max(top, zf(0, i, ev.eq.length - 1))
    const shift = sev ? probit(1 - 1 / sev) - top : 0
    const flow = new Float64Array(N); if (!sev) for (const [i, t, r] of ev.flow || []) if (t <= last) flow[i] = 1 - 1 / r   // as recorded: river crests at USGS gauges (US), from the day they crested
    for (let i = 0; i < N; i++) for (let k = 0; k < 2; k++) { const pa = k ? cdf(z[k][i] + shift) : Math.max(cdf(z[k][i] + shift), flow[i]); if (!k) rp[i] = 1 / (1 - pa); add(i, k, pa) }
    if (!sev) for (const [i, t, r] of ev.tide || []) if (t <= last) add(i, 2, 1 - 1 / r)   // as recorded: the storm tide the gauges recorded (US hurricanes), from the day it peaked
  }
  for (let i = 0; i < N; i++) { out.econ += loss[i]; out.gross += claims[i]; out.worst = Math.max(out.worst, rp[i]) }
  return out
}

// ---------- city twins ----------
// River stage at the 1-in-100 year flow above normal level, metres, and published standards of the cities' main defences (river, sea), years.
const STAGE100 = { London: .8, Hull: 1.1, York: 3.0, Carlisle: 2.8, Cardiff: 1.6 }, SOP = { London: [100, 1000], Hull: [75, 200], York: [100, 0], Carlisle: [200, 0], Cardiff: [100, 200] }
export function cityHazard(data, c, p, rp, source, defended) {
  const { d } = data, i = c.d, cl = climate(data, p), g0 = d.g5[i], sc = 1 + cl.rx5[i] / 100, g = [g0[0] * sc, g0[1] * sc, g0[2]], up = 1 + 3 * p.defences / 100
  const x = level(g, rp), x2 = level(g0, 2), x100 = level(g0, 100), stage = Math.max(0, (c.stage100 ?? STAGE100[c.n]) * (x - x2) / (x100 - x2)), sop = c.sop ?? SOP[c.n]
  const riverOk = defended && x < level(g0, sop[0] * up), gi = c.gauge ? Object.keys(d.sea).indexOf(c.gauge) : -1
  const gauge = gi >= 0 ? Object.values(d.sea)[gi] : null, slr = gauge ? atYear(gauge.proj[p.ssp].map(a => a[p.spread]), p.year) - atYear(gauge.proj[p.ssp].map(a => a[p.spread]), 2025) : 0
  const sea = gauge ? tideAt(gauge.rpl, rp) + slr : 0, crest = gauge ? tideAt(gauge.rpl, sop[1] * up) + .3 : 0
  const seaOk = defended && sea < crest
  return { rain: x, stage: source === 'sea' || riverOk ? 0 : stage, sea: source === 'rain' || !gauge || seaOk ? 0 : sea, slr, held: (riverOk && source !== 'sea') || (seaOk && source !== 'rain' && gauge), crest, sop }
}
