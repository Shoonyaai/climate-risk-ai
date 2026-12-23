import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import * as M from '../src/model.js'
const read = n => JSON.parse(fs.readFileSync(new URL(`../public/data/${n}.json`, import.meta.url)))
const data = M.prepare(read('districts'), read('ocean'), read('stochastic')), replays = read('replays'), cities = read('cities')
const today = M.simulate(data, M.TODAY), sum = a => a.reduce((s, x) => s + x, 0), between = (x, a, b, m) => assert.ok(x >= a && x <= b, `${m}: ${Math.round(x)} not in ${a}..${b}`)

test('normal and extreme-value functions invert', () => {
  for (const p of [.001, .02, .3, .5, .9, .999]) assert.ok(Math.abs(M.cdf(M.probit(p)) - p) < 1e-6)
  for (const rp of [2, 10, 100]) assert.ok(Math.abs(M.returnPeriod([200, 50, .1], M.level([200, 50, .1], rp)) - rp) < rp * 1e-6)
})
test('damage curves rise from 0 and stay at or below 1', () => {
  for (let l = 0; l < 4; l++) { let last = 0; for (let h = 0; h < 8; h += .1) { const x = M.depthDamage(l, h); assert.ok(x >= last && x <= 1); last = x } }
  assert.equal(M.windDamage(20, 100), 0); assert.ok(Math.abs(M.windDamage(100, 100) - .5) < 1e-9)
})
test('every result is finite, and perils, lines and years add up to the same total', () => {
  for (const a of [...today.econ, ...today.gross, today.p100, today.yE, today.yG]) assert.ok(a.every(Number.isFinite))
  const e = M.mean(today.yE); assert.ok(Math.abs(sum(today.econ.map(sum)) - e) < e * 1e-6); assert.ok(Math.abs(sum(today.lp.map(l => sum(l[0]))) - e) < e * 1e-6)
  assert.ok(M.mean(today.yG) < e)
})
test('calibration: property loss near the Swiss Re average (USD 8bn a year 2013-2022, 12bn in 2023)', () => between(sum(today.econ.slice(0, 3).map(sum)), 55000, 105000, 'property loss'))
test('calibration: crop claims near PMFBY experience (about 1.72 lakh crore over 2016-2025)', () => between(sum(today.lp[3][1]), 10000, 22000, 'crop claims'))
test('calibration: about 93% of property exposure is uninsured', () => between(100 - 100 * sum(today.insured.slice(0, 3)) / sum(today.value.slice(0, 3)), 88, 95, 'uninsured %'))
test('replays land within a factor of 2.5 of reported losses scaled to today, except the documented Kerala and Chennai misses', () => {
  for (const [id, reported] of [['fani', 24176 * 1.75], ['amphan', 100000 * 1.65]]) { const r = M.replay(data, M.TODAY, replays.find(e => e.id === id)).econ; between(r, reported / 2.5, reported * 2.5, id) }
  assert.ok(M.replay(data, M.TODAY, replays.find(e => e.id === 'kerala18')).econ < 5000, 'Kerala no longer underestimated: update the method page')
  assert.ok(M.replay(data, M.TODAY, replays.find(e => e.id === 'chennai15')).econ < 14500 * 2.4 / 2.5, 'Chennai 2015 no longer underestimated: update the method page')
})
test('replay losses only grow as days pass', () => { const e = replays[0]; let last = 0; for (let t = 0; t < e.rain.length; t++) { const x = M.replay(data, M.TODAY, e, t).econ; assert.ok(x >= last - 1e-6); last = x } })
test('scenario levers move losses the right way', () => {
  const run = o => M.simulate(data, { ...M.DEFAULTS, ...o }, { years: 1500 }), e = s => M.mean(s.yE), g = s => M.mean(s.yG), b = run({})
  assert.ok(e(run({ ssp: 3, year: 2090 })) > e(run({ ssp: 0, year: 2090 }))); assert.ok(e(run({ protection: 100 })) < e(b)); assert.ok(e(run({ building: 100 })) < e(b))
  assert.ok(g(run({ deductible: 8 })) < g(b)); assert.ok(g(run({ cover: 2 })) > g(b)); assert.ok(e(run({ growth: 3 })) > e(b)); assert.ok(e(run({ cycloneFreq: 30 })) > e(b))
})
test('treaty: ceded plus net equals gross, and recoveries never exceed the layer', () => {
  const f = M.finance(today, M.TODAY, today); assert.ok(Math.abs(f.ceded + f.net - f.aal) < 1e-6 * f.aal); assert.ok(f.ceded <= f.exhaust - f.attach); assert.ok(f.premium > f.aal); assert.ok(f.pml(200) >= f.pml(100))
})
test('city flood depth rises with return period and falls with height', () => {
  for (const c of cities) { const a = M.cityHazard(data, c, M.DEFAULTS, 10, 'both'), b = M.cityHazard(data, c, M.DEFAULTS, 200, 'both'); assert.ok(b.stage > a.stage && b.sea >= a.sea); assert.ok(M.cellDepth(b, 1, 0, 5) >= M.cellDepth(a, 1, 0, 5)); assert.equal(M.cellDepth(b, 500, 25, 5), 0) }
})
