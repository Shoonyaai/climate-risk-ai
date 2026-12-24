import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import * as M from '../src/uk/model.js'
const has = fs.existsSync(new URL('../public/data/ca/divisions.json', import.meta.url))
const read = n => JSON.parse(fs.readFileSync(new URL(`../public/data/ca/${n}.json`, import.meta.url)))
const sum = a => a.reduce((s, x) => s + x, 0), between = (x, a, b, m) => assert.ok(x >= a && x <= b, `${m}: ${x.toFixed(2)} not in ${a}..${b}`)
let d, data, events, today, eal
const P = { ...M.DEFAULTS, excess: 2500, takeup: 30 }, TODAY = { ...P, year: 2025 }
if (has) { d = read('divisions'); events = read('replays'); data = M.prepare(d, read('portfolio')); today = M.simulate(data, TODAY, { years: 1500 }); eal = M.mean(today.yE) }

test('every division has a name, a region and finite inputs', { skip: !has }, () => {
  const n = d.name.length; assert.ok(n > 270 && n < 300, `${n} divisions`)
  for (const k of ['nation', 'state', 'homes', 'vres']) assert.equal(d[k].length, n)
  for (const a of [...today.econ, today.yE, today.aal]) assert.ok(a.every(Number.isFinite))
  between(sum(d.homes) / 1e6, 8, 10, 'homes, millions')
})
test('loss to homes is the order of the federal Task Force estimate', { skip: !has }, () => {
  const res = sum(today.econ.map(e => sum(e.map((x, i) => x * d.vres[i] / Math.max(1e-9, d.vres[i] + d.vcom[i])))))
  between(res / 1e3, .5, 6, 'expected yearly loss to homes, $bn (Task Force: 2.9)')
})
test('loss rises with warming and falls with defences', { skip: !has }, () => {
  const hot = M.mean(M.simulate(data, { ...P, year: 2080, ssp: 3 }, { years: 800 }).yE)
  assert.ok(hot > eal * 1.1, `2080 SSP5-8.5 ${hot.toFixed(0)} vs today ${eal.toFixed(0)}`)
  assert.ok(M.mean(M.simulate(data, { ...TODAY, defences: 100 }, { years: 800 }).yE) < eal, 'stronger defences cut loss')
})
test('replayed storms hit where they happened', { skip: !has }, () => {
  for (const [id, st] of [['alberta13', 'AB'], ['bc21', 'BC'], ['saguenay96', 'QC']]) {
    const e = events.find(x => x.id === id), r = M.stress(data, TODAY, e, 0), top = d.name.map((_, i) => i).sort((a, b) => r.loss[b] - r.loss[a])[0]
    assert.ok(r.gross > 0, `${id} loss`); assert.equal(d.state[top], st, `${id} worst division ${d.name[top]}`)
  }
})
test('asset register: Aqueduct curves that never fall as floods get rarer', { skip: !fs.existsSync(new URL('../public/data/ca/assets.json', import.meta.url)) }, () => {
  const A = read('assets'); assert.ok(A.a.length > 3000, `${A.a.length} assets`)
  for (const a of A.a) {
    assert.ok(a[6] > 0 && a[5] >= 0 && a[5] < d.name.length && a[3] < -52 && a[4] > 41)
    for (const c of a.slice(10, 13)) if (c) { assert.equal(c.length, A.rps.length); for (let k = 1; k < c.length; k++) assert.ok(c[k] >= c[k - 1], `${a[0]} curve falls`) }
  }
})
