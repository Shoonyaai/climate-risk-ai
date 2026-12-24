// Asset-level flood risk, shared by the UK and India apps. Pure functions, no DOM.
// Each asset carries flood depth (cm) at return periods RPS for up to three sources: river, coast, surface water.
// Loss = damage(depth - floor height) x value, integrated over the chance of each flood in the chosen climate.
export const SOURCES = ['River', 'Coastal', 'Surface water']
export const COL = { name: 0, cls: 1, sub: 2, lon: 3, lat: 4, district: 5, value: 6, size: 7, floors: 8, ea: 9, curves: 10 }   // curves: river, coast, surface at 10, 11, 12
// Flood design standards for power plants, in years: nuclear sites for about 1 in 10,000 (ONR, AERB), dams pass about a 1-in-1,000-year
// flood (CWC, Reservoirs Act), other plants sit above the 1-in-100-year flood level (CEA siting rules). Mapped water below these is held back.
export const DESIGN = a => a[COL.cls] !== 8 ? 0 : a[COL.sub] === 'Nuclear' ? 1e4 : a[COL.sub] === 'Hydro' ? 1000 : 100
export const DESIGN_NOTE = a => a[COL.sub] === 'Nuclear' ? 'nuclear plants are sited and built for about 1-in-10,000-year floods' : a[COL.sub] === 'Hydro' ? 'dams and their powerhouses are built to pass about a 1-in-1,000-year flood' : 'power plants are sited above the 1-in-100-year flood level'
// Share of a power plant's replacement cost that a flood can damage (the rest of the value is kept, for reporting). A dam and its
// tunnels pass floods by design: the powerhouse and its turbines, generators and controls are about 30% of a hydro plant's cost
// (IRENA, Renewable Power Generation Costs). Wind turbines stand on towers: foundations, cabling and substation, about 15%.
// Solar: inverters, transformers, cabling and the lower racking, about 60%. Nuclear: the turbine hall, switchyard and
// backup systems, about 60% (the reactor building is sealed). Thermal plants and batteries are mostly ground-level equipment.
export const EXPOSED = a => a[COL.cls] !== 8 ? 1 : ({ Hydro: .3, Wind: .15, Solar: .6, Nuclear: .6, 'Wave and Tidal': .5 })[a[COL.sub]] ?? 1
const FLOOR = [.15, .1, .1, .3, .3, .3, .3, .5, .5, .15]                     // metres from ground to the first damageable floor, by class

// Depth in metres at return period T, interpolated in log T on a depth curve; none below the protection standard.
export function depthAt(curve, rps, T, protect = 0) {
  if (!curve || T < protect || T < rps[0]) return 0
  for (let j = 1; j < rps.length; j++) if (T <= rps[j]) { const f = Math.log(T / rps[j - 1]) / Math.log(rps[j] / rps[j - 1]); return (curve[j - 1] + f * (curve[j] - curve[j - 1])) / 100 }
  return curve.at(-1) / 100
}

// opt: { rps, kind, dmg(kind, h), shift[s](T) -> return period of the same depth in the scenario, add[s] metres, protect[s] years }
// Returns expected loss a year as a share of value, by source and in total, and the scenario loss share at any return period.
export function risk(a, opt) {
  const { rps, kind, dmg } = opt, floor = FLOOR[a[COL.cls]] ?? .15, by = [0, 0, 0]
  const pts = [0, 1, 2].map(s => {
    const c = a[COL.curves + s]; if (!c || !c.some(x => x > 0)) return null
    // Sample today's curve densely, then move each point to the scenario's return period for the same water.
    const out = []
    for (let j = 0; j <= 60; j++) { const T = rps[0] * (rps.at(-1) / rps[0]) ** (j / 60), h = depthAt(c, rps, T, opt.protect?.[s] ?? 0); out.push([1 / opt.shift[s](T), h > 0 ? dmg(kind, Math.max(0, h + (opt.add?.[s] ?? 0) - floor)) : 0]) }
    return out
  })
  pts.forEach((p, s) => {
    if (!p) return
    let e = p.at(-1)[0] * p.at(-1)[1]                                         // rarer than the last map: same damage as the 1,000-year flood
    for (let j = 1; j < p.length; j++) e += (p[j - 1][0] - p[j][0]) * (p[j - 1][1] + p[j][1]) / 2
    by[s] = Math.max(0, e)
  })
  const at0 = T => { let m = 0, src = -1; pts.forEach((p, s) => { if (!p) return; const q = 1 / T; let d = 0; if (q <= p.at(-1)[0]) d = p.at(-1)[1]; else for (let j = 1; j < p.length; j++) if (q <= p[j - 1][0] && q >= p[j][0]) { const f = (p[j - 1][0] - q) / (p[j - 1][0] - p[j][0]); d = p[j - 1][1] + f * (p[j][1] - p[j - 1][1]); break } if (d > m) { m = d; src = s } }); return { share: m, src } }
  let wet = 0; pts.forEach(p => { if (p) for (const [q, d] of p) if (d > 0) { wet = Math.max(wet, q); break } })   // chance a year that water passes the floor
  const x = EXPOSED(a), at = T => { const r = at0(T); return { share: r.share * x, src: r.src } }
  return { eal: Math.min(1, by[0] + by[1] + by[2]) * x, by: by.map(v => v * x), at, wet }
}

// Water depth in the scenario at return period T: today's depth for the return period that the scenario turns into T.
export function scenarioDepth(a, s, opt, T) {
  const c = a[COL.curves + s]; if (!c) return 0
  let lo = opt.rps[0] / 50, hi = 1e5                                          // shift is increasing in T: bisect for shift(T0) = T
  for (let k = 0; k < 40; k++) { const m = Math.sqrt(lo * hi); if (opt.shift[s](m) < T) lo = m; else hi = m }
  const h = depthAt(c, opt.rps, Math.sqrt(lo * hi), opt.protect?.[s] ?? 0); return h > 0 ? h + (opt.add?.[s] ?? 0) : 0
}

export const sum = a => { let s = 0; for (const x of a) s += x; return s }
