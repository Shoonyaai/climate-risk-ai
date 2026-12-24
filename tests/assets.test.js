import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import * as R from '../src/assets.js'
import * as M from '../src/uk/model.js'
const read = p => JSON.parse(fs.readFileSync(new URL(`../public/data/${p}.json`, import.meta.url)))
const RPS = [2, 5, 10, 25, 50, 100, 250, 500, 1000], dmg = (k, h) => Math.min(1, Math.max(0, h) / 3)
const flat = { rps: RPS, kind: 0, dmg, shift: [T => T, T => T, T => T] }
const asset = (river, coast = null, surface = null) => ['x', 0, '', 0, 0, 0, 1, 0, 0, 0, river, coast, surface]

test('depth is interpolated in log return period, zero below protection and below the first map', () => {
  const c = [0, 0, 10, 20, 30, 40, 50, 60, 70]
  assert.equal(R.depthAt(c, RPS, 1), 0); assert.equal(R.depthAt(c, RPS, 100), .4); assert.ok(Math.abs(R.depthAt(c, RPS, Math.sqrt(100 * 250)) - .45) < 1e-9)
  assert.equal(R.depthAt(c, RPS, 50, 100), 0); assert.equal(R.depthAt(c, RPS, 5000), .7)
})
test('asset loss: none when dry, more for deeper water, more when floods come more often, sources add', () => {
  assert.equal(R.risk(asset(null), flat).eal, 0)
  const lo = R.risk(asset([0, 0, 0, 20, 40, 60, 80, 100, 120]), flat).eal, hi = R.risk(asset([0, 0, 0, 40, 80, 120, 160, 200, 240]), flat).eal
  assert.ok(lo > 0 && hi > lo, `${lo} ${hi}`)
  const often = R.risk(asset([0, 0, 0, 20, 40, 60, 80, 100, 120]), { ...flat, shift: [T => T / 2, T => T, T => T] }).eal; assert.ok(often > lo * 1.5)
  const c = [0, 0, 0, 20, 40, 60, 80, 100, 120], two = R.risk(asset(c, c), flat); assert.ok(Math.abs(two.eal - 2 * lo) < 1e-12 && two.at(100).share > 0)
  const wet = R.risk(asset(c), flat).wet; assert.ok(wet > 1 / 25 && wet < 1 / 10, `${wet}`)
})
for (const [where, path] of [['UK', 'uk/assets'], ['India', 'assets']]) test(`${where} register: real assets, valued, located, with depth curves that never fall`, () => {
  const A = read(path)
  assert.ok(A.a.length > 4000); assert.equal(A.rps.length, 9)
  for (const a of A.a) {
    assert.ok(a[R.COL.value] > 0 && Number.isFinite(a[R.COL.value]), a[0]); assert.ok(a[R.COL.district] >= 0)
    for (const c of a.slice(R.COL.curves)) if (c) { assert.equal(c.length, 9); for (let j = 1; j < 9; j++) assert.ok(c[j] >= c[j - 1], a[0]) }
  }
  const kinds = new Set(A.a.map(a => a[R.COL.cls])); for (const k of [0, 1, 2, 3, 4, 5, 6, 8]) assert.ok(kinds.has(k), A.classes[k])
})
test('UK register: total expected loss is plausible and rises with climate change', () => {
  const A = read('uk/assets'), d = read('uk/lads'), data = M.prepare(d, read('uk/portfolio'))
  const opt = (a, S) => { const i = a[5], rp = (k, T) => M.returnPeriod(S.g[k][i], M.level(S.g0[k][i], T)); return { rps: A.rps, kind: A.kind[a[1]], dmg: M.damage, shift: [T => S.up[0] * rp(0, T), T => S.up[2] * T, T => S.up[1] * rp(1, T)], add: [0, S.c.slr[i], 0], protect: R.DESIGN(a) ? [R.DESIGN(a), R.DESIGN(a), 0] : a[9] === 1 ? [0, 0, 0] : [100, 100, 0] } }
  const total = S => A.a.reduce((s, a) => s + R.risk(a, opt(a, S)).eal * a[6], 0)
  const S0 = M.setup(data, M.TODAY), S1 = M.setup(data, { ...M.TODAY, ssp: 3, year: 2080 }), t0 = total(S0), t1 = total(S1), v = A.a.reduce((s, a) => s + a[6], 0)
  console.log(`UK register: value £${(v / 1e3).toFixed(0)}bn, loss £${t0.toFixed(1)}m a year today, £${t1.toFixed(1)}m in 2080 SSP5-8.5`)
  assert.ok(t0 / v > 1e-5 && t0 / v < 3e-3, `${t0 / v}`); assert.ok(t1 > t0)
})
