// UK flood catastrophe model: event-based, three sources of flooding, buildings only. Pure functions; runs in a worker and in node.
// Money is in £ million unless a name says otherwise. Depths in metres.
import { rng, cdf, probit, gevQ, level, returnPeriod, atYear } from '../model.js'
export { level, returnPeriod }

export const SUB = ['River', 'Surface water', 'Coastal']
export const SSPS = [['SSP1-2.6', 'Low emissions'], ['SSP2-4.5', 'Middle of the road'], ['SSP3-7.0', 'High emissions'], ['SSP5-8.5', 'Very high emissions']]
export const CAL = { river: .7, surface: .55, coast: .8 }         // fitted once against insured flood losses, see the method page
export const LAMBDA = [2.5, 4, 1.5]                               // flood-producing events a year across the UK, by source
const HMAX = [2, .6, 2], FLOOR = .15, KEEP_OUT = .6, DRAIN_RP = 8, BANKFULL_RP = 5
// Share of floodplain buildings behind formal defences; the rest flood once a river leaves its banks.
export const DEFENDED = .55
const CORR = [.45, .5, .9]                                          // shrinks the historical rain correlation: one storm floods a region, not the country

export const DEFAULTS = {
  ssp: 1, year: 2050, spread: 1,
  defences: 0,          // % raise in the standard of river and coastal defences (return period x 1 + 3 * share)
  suds: 0,              // % extra drainage capacity from sustainable drainage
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
// Buildings in a flood zone of height H sit at heights h with density 2h / H^2: most are on the higher ground at its edge.
// tab(kind, H, keep)(s): mean damage over the zone's buildings when water stands s above the zone floor; keep: water under 0.6 m is kept out.
const TABS = new Map()
function tab(kind, H, keep) {
  const id = `${kind}${H}${keep}`; if (TABS.has(id)) return TABS.get(id)
  const n = 300, a = new Float64Array(n + 1), dh = H / 400
  for (let j = 1; j <= n; j++) { const s = j / n * H; let t = 0; for (let h = dh / 2; h < s; h += dh) { const z = s - h - FLOOR; if (z > 0 && !(keep && z < KEEP_OUT)) t += damage(kind, z) * 2 * h / (H * H) * dh } a[j] = t }
  const f = s => { const x = Math.min(n, Math.max(0, s / H * n)), j = Math.floor(x); return j >= n ? a[n] : a[j] + (x - j) * (a[j + 1] - a[j]) }
  TABS.set(id, f); return f
}
const wetShare = (z, H) => z <= 0 ? 0 : Math.min(1, (z / H) ** 2)
// Asset types: 0-3 homes, 4-6 commercial. A flat block floods on its ground floor only.
export const kindOf = t => t < 4 ? 0 : t === 6 ? 2 : 1
export const shareOf = t => t === 3 ? .3 : 1

const gumbel = (s, p) => -s * Math.log(-Math.log(p))
const gumbelP = (s, z) => Math.exp(-Math.exp(-z / s))
export function prepare(d, port) {
  const N = d.name.length, gauges = Object.values(d.sea), byLad = Array.from({ length: N }, () => [])
  port?.a.forEach((a, k) => byLad[a[0]].push(k))
  const coastal = d.low.map((x, i) => x > 0 ? i : -1).filter(i => i >= 0)
  return { d, port, N, gauges, byLad, coastal }
}
// Change since today (2025), so the TODAY run has no climate shift.
export function climate(data, p) {
  const { d, N, gauges } = data, s = p.ssp, q = p.spread, at = (c, i, y) => atYear([0, 1, 2, 3].map(k => c[s][k][i]), y)
  const out = { rx5: new Float64Array(N), rx1: new Float64Array(N), slr: new Float64Array(N) }
  for (let i = 0; i < N; i++) {
    out.rx5[i] = at(d.cmip.rx5[q], i, p.year) - at(d.cmip.rx5[q], i, 2025); out.rx1[i] = at(d.cmip.rx1[q], i, p.year) - at(d.cmip.rx1[q], i, 2025)
    if (d.low[i] > 0) { const g = gauges[d.gauge[i]].proj[s].map(x => x[q]); out.slr[i] = atYear(g, p.year) - atYear(g, 2025) }
  }
  out.warm = atYear(d.warm[s], p.year) - atYear(d.warm[s], 2025)
  return out
}

// Everything that depends on the settings but not on the simulated year.
export function setup(data, p) {
  const { d, N, gauges } = data, c = climate(data, p), grow = (1 + p.growth / 100) ** Math.max(0, p.year - 2025), up = 1 + 3 * p.defences / 100
  const S = { c, grow, N, g: [[], [], []], T: [[], [], []], T0: [], span: [[], [], []], yT: [[], [], []], sig: [], crest: [], vr: [], vc: [], nr: [], nc: [] }
  for (let i = 0; i < N; i++) {
    S.vr.push(d.vres[i] * grow); S.vc.push(d.vcom[i] * grow); S.nr.push(d.homes[i]); S.nc.push(d.nonres[i])
    const sc = [1 + c.rx5[i] / 100, 1 + c.rx1[i] / 100], base = [d.g5[i], d.g1[i]], rp = [d.sopR[i] * up, DRAIN_RP * (1 + 2 * p.suds / 100)]
    for (let k = 0; k < 2; k++) {
      const g0 = base[k], g = [g0[0] * sc[k], g0[1] * sc[k], g0[2]], T = level(g0, rp[k])
      const lo = k ? T : level(g0, BANKFULL_RP); if (!k) S.T0.push(lo)
      S.g[k].push(g); S.T[k].push(T); S.span[k].push(level(g0, 100) - level(g0, 2))
      S.yT[k].push(eventCut(1 - 1 / returnPeriod(g, Math.min(lo, T)), LAMBDA[k]))
    }
    const sg = gauges[d.gauge[i]].sig, crest = gumbel(sg, 1 - 1 / (d.sopC[i] * up)); S.sig.push(sg); S.crest.push(crest)
    S.g[2].push(null); S.T[2].push(crest); S.span[2].push(sg); S.yT[2].push(d.low[i] > 0 ? eventCut(gumbelP(sg, crest - c.slr[i]), LAMBDA[2]) : Infinity)
  }
  return S
}
// Events arrive as a Poisson process, so an event exceeds x with chance (1 - F_annual(x)) ... matched by F_event = 1 + ln(F_annual) / lambda.
const eventCut = (Fa, lam) => { const u = 1 + Math.log(Math.max(1e-12, Fa)) / lam; return u <= 0 ? -Infinity : u >= 1 ? Infinity : probit(u) }
const annualP = (u, lam) => Math.exp(-lam * (1 - u))

// Water level above the local reference in district i for source k, from the event's annual-equivalent probability.
// zone 1: behind defences, zone 0: undefended floodplain (rivers only).
export function stageAt(S, i, k, pa, zone = 1) {
  if (k === 2) { const h = gumbel(S.sig[i], pa) + S.c.slr[i] - S.crest[i]; return h <= 0 ? 0 : Math.min(HMAX[2], 1.6 * h ** .7 * CAL.coast) }
  const x = gevQ(S.g[k][i], pa), e = (x - (k === 0 && zone === 0 ? S.T0[i] : S.T[k][i])) / S.span[k][i]
  return e <= 0 ? 0 : Math.min(HMAX[k], (k ? .45 : 1.5) * e ** (k ? .8 : 1.0) * (k ? CAL.surface : CAL.river))
}
const SHARE = (d, i, k) => k === 0 ? d.fp[i] : k === 1 ? d.sw[i] : d.low[i]
// Loss to one district's buildings when water stands s metres above the floodplain floor.
// Buildings sit at heights spread evenly from 0 to HMAX, so the share flooded and their depths follow from s.
export function districtLoss(data, S, p, i, k, s, w = 1) {
  const f = SHARE(data.d, i, k) * w, z = s - FLOOR; if (z <= 0 || f <= 0) return null
  const H = HMAX[k], r = p.resist / 100, res = f * ((1 - r) * tab(0, H, false)(s) + r * tab(0, H, true)(s)) * (1 - .4 * p.resil / 100)
  const com = f * tab(1, H, false)(s), wet = f * wetShare(z, H), wetKept = f * wetShare(z - KEEP_OUT, H)
  const lr = S.vr[i] * res, lc = S.vc[i] * com, nr = S.nr[i] * ((1 - r) * wet + r * wetKept), nc = S.nc[i] * wet
  const cr = Math.max(0, lr * p.takeup / 100 - nr * p.takeup / 100 * p.excess / 1e6), cc = Math.max(0, lc * .93 - nc * .93 * p.excess * 10 / 1e6)
  return { loss: lr + lc, claims: cr + cc, homes: nr, firms: nc }
}

// One asset in one event. a: [lad, lon, lat, type, built, value_k, floor_m, river_m, surface_m, coast_m]
export const defended = key => (key * 2246822519 >>> 0) / 4294967296 < DEFENDED
export function assetLoss(a, k, s, p, key) {
  const h = a[7 + k]; if (h < 0) return 0
  const z = s - h - a[6]; if (z <= 0) return 0
  const t = a[3], home = t < 4, fit = (key * 2654435761 >>> 0) / 4294967296, fit2 = (key * 40503 + 7 >>> 0) % 1000 / 1000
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
      let n = 0; for (let t = Math.exp(-LAMBDA[k]), q = rand(); q > t; n++) q *= rand()
      for (; n > 0; n--) {
        for (let j = 0; j < K; j++) z[j] = gauss()
        let evG = 0, evA = 0; const L = Ls[k], R = resid[k], yT = S.yT[k]
        for (const i of members[k]) {
          let y = 0; for (let j = 0, o = i * K; j < K; j++) y += L[o + j] * z[j]
          y += R[i] * gauss(); if (y <= yT[i]) continue
          const pa = Math.min(.99999, annualP(cdf(y), LAMBDA[k])), s = stageAt(S, i, k, pa), s0 = k ? s : stageAt(S, i, 0, pa, 0)
          for (const r of k ? [districtLoss(data, S, p, i, k, s)] : [districtLoss(data, S, p, i, 0, s, DEFENDED), districtLoss(data, S, p, i, 0, s0, 1 - DEFENDED)])
            if (r) { econ[k][i] += r.loss; gross[k][i] += r.claims; homes[k][i] += r.homes; dist[i * years + Yr] += r.loss; yE[Yr] += r.loss; yG[Yr] += r.claims; ySub[k][Yr] += r.claims; evG += r.claims }
          for (const a of byLad[i]) { const x = assetLoss(port.a[a], k, k === 0 && !defended(a) ? s0 : s, p, a); if (x > 0) { aal[a] += x; aSub[k][a] += x; evA += x; if (lastWet[a] !== Yr) { lastWet[a] = Yr; wetYears[a]++ } } }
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
// Buildings where water reaches the ground at least once in rp years, by source, with today's defences and the scenario's climate.
export function atRisk(data, S, rp) {
  const { d, N } = data, pa = 1 - 1 / rp, out = [0, 1, 2, 3].map(() => new Float64Array(N))
  for (let i = 0; i < N; i++) {
    let none = 1
    for (let k = 0; k < 3; k++) { if (k === 2 && !(d.low[i] > 0)) continue; const fr = z => wetShare(z, HMAX[k]), f = SHARE(d, i, k) * (k ? fr(stageAt(S, i, k, pa)) : DEFENDED * fr(stageAt(S, i, 0, pa)) + (1 - DEFENDED) * fr(stageAt(S, i, 0, pa, 0))); out[k][i] = f * (d.homes[i] + d.nonres[i]); none *= 1 - f }
    out[3][i] = (1 - none) * (d.homes[i] + d.nonres[i])
  }
  return out
}
// Depth and loss to one asset at a return period: the worst of the three sources.
export function assetAt(S, a, rp, p, key) {
  let best = { depth: 0, loss: 0, k: -1 }
  for (let k = 0; k < 3; k++) { if (a[7 + k] < 0) continue; const s = stageAt(S, a[0], k, 1 - 1 / rp, k === 0 && !defended(key) ? 0 : 1), depth = s - a[7 + k] - a[6], loss = assetLoss(a, k, s, p, key); if (depth > best.depth) best = { depth, loss, k } }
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
  const add = (i, k, s, w = 1) => { const r = districtLoss(data, S, p, i, k, s, w); if (!r) return; loss[i] += r.loss; claims[i] += r.claims; out.homes += r.homes; out.firms += r.firms; out.bySub[k] += r.claims }
  if (ev.id === 'surge') {
    const [x0, y0, x1, y1] = ev.box, pa = 1 - 1 / Math.max(2, sev || 100)
    for (const i of data.coastal) if (d.lon[i] >= x0 && d.lon[i] <= x1 && d.lat[i] >= y0 && d.lat[i] <= y1) { rp[i] = sev || 100; add(i, 2, stageAt(S, i, 2, pa)) }
  } else {
    const last = Math.min(ev.eq.length - 1, Math.floor(day)); if (last < 0) return out
    const z = [0, 1].map(k => Float64Array.from({ length: N }, (_, i) => { const g = k ? d.g1[i] : d.g5[i], x = k ? ev.r1[last][i] : ev.eq[last][i]; return probit(Math.min(.9999, Math.max(1e-4, 1 - 1 / returnPeriod(g, Math.max(.1, x))))) }))
    const fin = [0, 1].map(k => { let m = -9; for (let i = 0; i < N; i++) m = Math.max(m, k ? ev.r1.at(-1)[i] && probit(Math.min(.9999, Math.max(1e-4, 1 - 1 / returnPeriod(d.g1[i], Math.max(.1, ev.r1.at(-1)[i]))))) : probit(Math.min(.9999, Math.max(1e-4, 1 - 1 / returnPeriod(d.g5[i], Math.max(.1, ev.eq.at(-1)[i])))))); return m })
    const shift = sev ? probit(1 - 1 / sev) - fin[0] : 0
    for (let i = 0; i < N; i++) for (let k = 0; k < 2; k++) {
      const pa = cdf(z[k][i] + shift); if (!k) rp[i] = 1 / (1 - pa)
      if (k === 0) { add(i, 0, stageAt(S, i, 0, pa), DEFENDED); add(i, 0, stageAt(S, i, 0, pa, 0), 1 - DEFENDED) } else add(i, 1, stageAt(S, i, 1, pa))
    }
  }
  for (let i = 0; i < N; i++) { out.econ += loss[i]; out.gross += claims[i]; out.worst = Math.max(out.worst, rp[i]) }
  return out
}

// ---------- city twins ----------
const MHWS = { London: 3.4, Hull: 3.4, Cardiff: 5.0 }, STAGE100 = { London: .8, Hull: 1.1, York: 3.0, Carlisle: 2.8, Cardiff: 1.6 }, SOP = { London: [100, 1000], Hull: [75, 200], York: [100, 0], Carlisle: [200, 0], Cardiff: [100, 200] }
export function cityHazard(data, c, p, rp, source, defended) {
  const { d } = data, i = c.d, cl = climate(data, p), g0 = d.g5[i], sc = 1 + cl.rx5[i] / 100, g = [g0[0] * sc, g0[1] * sc, g0[2]], up = 1 + 3 * p.defences / 100
  const x = level(g, rp), x2 = level(g0, 2), x100 = level(g0, 100), stage = Math.max(0, STAGE100[c.n] * (x - x2) / (x100 - x2)), sop = SOP[c.n]
  const riverOk = defended && x < level(g0, sop[0] * up), gi = c.gauge ? Object.keys(d.sea).indexOf(c.gauge) : -1
  const gauge = gi >= 0 ? Object.values(d.sea)[gi] : null, slr = gauge ? atYear(gauge.proj[p.ssp].map(a => a[p.spread]), p.year) - atYear(gauge.proj[p.ssp].map(a => a[p.spread]), 2025) : 0
  const sea = gauge ? MHWS[c.n] + gumbel(gauge.sig, 1 - 1 / rp) + slr : 0, crest = gauge ? MHWS[c.n] + gumbel(gauge.sig, 1 - 1 / (sop[1] * up)) + .3 : 0
  const seaOk = defended && sea < crest
  return { rain: x, stage: source === 'sea' || riverOk ? 0 : stage, sea: source === 'rain' || !gauge || seaOk ? 0 : sea, slr, held: (riverOk && source !== 'sea') || (seaOk && source !== 'rain' && gauge), crest, sop }
}
