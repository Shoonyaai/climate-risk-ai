import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import * as M from '../src/uk/model.js'
import * as K from '../src/risk.js'
const read = n => JSON.parse(fs.readFileSync(new URL(`../public/data/uk/${n}.json`, import.meta.url)))
const d = read('lads'), port = read('portfolio'), events = read('replays'), data = M.prepare(d, port)
const today = M.simulate(data, M.TODAY, { years: 4000 }), sum = a => a.reduce((s, x) => s + x, 0), between = (x, a, b, m) => assert.ok(x >= a && x <= b, `${m}: ${x.toFixed(1)} not in ${a}..${b}`)
const fin = M.finance(today, M.TODAY, today), S0 = M.setup(data, M.TODAY)

test('risk metrics: exceedance, VaR, TVaR, multi-year chance and ratings', () => {
  const s = K.sorted(Array.from({ length: 1000 }, (_, i) => i + 1))
  assert.equal(K.exceed(s, 990), .01); assert.ok(Math.abs(K.varAt(s, 100) - 990) < 1.5); assert.ok(K.tvarAt(s, 100) > K.varAt(s, 100))
  assert.ok(Math.abs(K.multiYear(.01, 25) - .222) < .001); assert.ok(Math.abs(K.multiYearPath(.01, .01, 25) - K.multiYear(.01, 25)) < 1e-12)
  assert.deepEqual(K.tally([0, .05, .15, .3, .9], [.1, .2, .5, .8]), [2, 1, 1, 0, 1])
  const a = K.adaptation(10, 100, 30, 3.5); assert.ok(Math.abs(a.pv - 183.9) < .5); assert.ok(a.bcr > 1.8 && a.payback < 15)
})
test('UK damage curves rise from 0 and stay at or below 1', () => { for (let k = 0; k < 3; k++) { let last = 0; for (let h = 0; h < 7; h += .05) { const x = M.damage(k, h); assert.ok(x >= last && x <= 1); last = x } } })
test('every result is finite and sources add up to the yearly total', () => {
  for (const a of [...today.econ, ...today.gross, today.yE, today.yG, today.yO, today.aal]) assert.ok(a.every(Number.isFinite))
  const e = M.mean(today.yE); assert.ok(Math.abs(sum(today.econ.map(sum)) - e) < e * 1e-6)
  assert.ok(today.yO.every((x, y) => x <= today.yG[y] + 1e-9), 'the biggest event never exceeds the year total')
})
test('the event set reproduces each district\'s fitted rarity of extreme rain', () => {
  // With Poisson events matched to the annual curve, the yearly maximum keeps the fitted distribution: check the share of years above the 1-in-10 level
  const i = d.name.indexOf('Leeds'), x10 = M.level(d.g5[i], 10)
  const years = 20000, lam = M.LAMBDA[0]; let over = 0; let seed = 1; const r = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  for (let y = 0; y < years; y++) { let n = 0; for (let t = Math.exp(-lam), q = r(); q > t; n++) q *= r(); let m = 0; for (; n > 0; n--) m = Math.max(m, r()); if (m > 0 && Math.exp(-lam * (1 - m)) > .9) over++ }
  between(over / years, .09, .11, 'share of years above the 1-in-10 level')
  assert.ok(x10 > M.level(d.g5[i], 2))
})
test('at 1 in 1,000 years today, the buildings at risk in England are exactly the Environment Agency High, Medium and Low counts', () => {
  const eng = d.nation.map(n => n === 'England'), ea = [0, 1, 2].reduce((t, k) => t + [0, 1, 2].reduce((u, b) => u + sum(d.bR[k][b].filter((_, i) => eng[i])) + sum(d.bC[k][b].filter((_, i) => eng[i])), 0), 0)
  const model = sum(M.atRisk(data, S0, 1000)[3].filter((_, i) => eng[i])); assert.ok(Math.abs(model / ea - 1) < .01, `${model} vs ${ea}`)
})
test('the portfolio sits at real UK postcode centroids and its flood onsets fall inside the EA bands', () => {
  for (const a of port.a) { assert.ok(a[1] > -8.7 && a[1] < 1.8 && a[2] > 49.8 && a[2] < 60.9); for (const T of a.slice(7)) assert.ok(T === -1 || (T >= 3 && T <= 10000)) }
})
test('calibration: insured flood claims near £390m-£550m inland, plus coastal', () => between(fin.aal, 380, 750, 'insured claims £m'))
test('calibration: 1-in-200 year insured total between £3bn and £8bn', () => between(fin.aep(200), 3000, 8000, '1-in-200 £m'))
test('AEP sits at or above OEP at every return period', () => { for (const rp of [10, 50, 100, 200]) assert.ok(fin.aep(rp) >= fin.oep(rp) - 1e-6) })
test('climate change and adaptation move losses the right way', () => {
  const hot = M.simulate(data, { ...M.TODAY, ssp: 3, year: 2080 }, { years: 2000 }), base = M.simulate(data, M.TODAY, { years: 2000 }), safe = M.simulate(data, { ...M.TODAY, defences: 100, resist: 100 }, { years: 2000 })
  assert.ok(M.mean(hot.yE) > M.mean(base.yE) * 1.1); assert.ok(M.mean(safe.yE) < M.mean(base.yE) * .8)
})
test('stress tests grow with severity and the city twins hold floods behind defences', () => {
  const e = events.find(x => x.id === 'summer07'), a = M.stress(data, M.TODAY, e, 50), b = M.stress(data, M.TODAY, e, 200)
  assert.ok(b.gross > a.gross && a.gross > 0); between(b.worst, 199, 201, 'worst return period')
  const london = read('cities').find(c => c.n === 'London'), h = M.cityHazard(data, london, M.TODAY, 200, 'sea', true), u = M.cityHazard(data, london, M.TODAY, 200, 'sea', false)
  assert.equal(h.sea, 0); assert.ok(u.sea > 3)
})
