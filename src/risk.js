// Portfolio risk metrics shared by the India and UK models. Pure functions on simulated yearly losses.
//   AEP: annual exceedance probability of the yearly total (aggregate) loss.
//   OEP: annual exceedance probability of the largest single event in a year (occurrence).
//   Return period = 1 / exceedance probability. AAL = mean yearly loss = area under the AEP curve.
//   VaR at a return period is the loss with that exceedance probability; TVaR is the mean loss beyond it.
export const sorted = a => Float64Array.from(a).sort()
export function quantile(s, p) { const i = p * (s.length - 1), j = Math.floor(i); return s[j] + (i - j) * ((s[j + 1] ?? s[j]) - s[j]) }
export const varAt = (s, rp) => quantile(s, 1 - 1 / rp)
export function tvarAt(s, rp) { const k = Math.max(1, Math.floor(s.length / rp)); let t = 0; for (let i = s.length - k; i < s.length; i++) t += s[i]; return t / k }
export function exceed(s, x) { let lo = 0, hi = s.length; while (lo < hi) { const m = (lo + hi) >> 1; s[m] > x ? hi = m : lo = m + 1 } return (s.length - lo) / s.length }
export const RPS = [5, 10, 25, 50, 100, 200, 250, 500]
// rows: { rp, p, aep, oep, tvar } with p the annual probability in %
export function epTable(yAgg, yOcc, rps = RPS) { const a = sorted(yAgg), o = yOcc && sorted(yOcc); return rps.map(rp => ({ rp, p: 100 / rp, aep: varAt(a, rp), oep: o ? varAt(o, rp) : NaN, tvar: tvarAt(a, rp) })) }

// Chance of at least one exceedance in n years, for an annual chance p: 1 - (1 - p)^n.
export const multiYear = (p, n) => 1 - (1 - p) ** n
// Same, when the annual chance moves linearly from p0 today to p1 at the end of the period.
export function multiYearPath(p0, p1, n) { let q = 1; for (let t = 0; t < n; t++) q *= 1 - (p0 + (p1 - p0) * t / Math.max(1, n - 1)); return 1 - q }

// A to E ratings on expected yearly loss as a share of value (in %), as asset-level risk platforms report them.
export const GRADES = ['A', 'B', 'C', 'D', 'E']
export const GRADE_NOTE = ['Very low', 'Low', 'Medium', 'High', 'Very high']
export const grade = (x, cuts) => cuts.filter(c => x >= c).length
export const tally = (xs, cuts) => { const n = [0, 0, 0, 0, 0]; for (const x of xs) n[grade(x, cuts)]++; return n }

// Adaptation economics. avoided: expected yearly loss avoided; years and rate (%) for the present value.
export const annuity = (years, rate) => rate ? (1 - (1 + rate / 100) ** -years) / (rate / 100) : years
export function adaptation(avoided, cost, years = 30, rate = 3.5) {
  const pv = avoided * annuity(years, rate)
  return { avoided, pv, breakEven: pv, cost, bcr: cost > 0 ? pv / cost : NaN, payback: avoided > 0 && cost > 0 ? paybackYears(avoided, cost, rate) : NaN }
}
function paybackYears(a, c, rate) { let s = 0; for (let t = 1; t <= 200; t++) { s += a / (1 + rate / 100) ** t; if (s >= c) return t } return Infinity }
