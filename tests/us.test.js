import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import * as M from '../src/uk/model.js'
const read = n => JSON.parse(fs.readFileSync(new URL(`../public/data/us/${n}.json`, import.meta.url)))
const d = read('counties'), port = read('portfolio'), events = read('replays'), data = M.prepare(d, port)
const P = { ...M.DEFAULTS, excess: 1250, takeup: 30 }, TODAY = { ...P, year: 2025 }
const sum = a => a.reduce((s, x) => s + x, 0), between = (x, a, b, m) => assert.ok(x >= a && x <= b, `${m}: ${x.toFixed(2)} not in ${a}..${b}`)
const today = M.simulate(data, TODAY, { years: 1500 }), eal = M.mean(today.yE)
const rank = a => { const o = a.map((x, i) => [x, i]).sort((p, q) => p[0] - q[0]), r = new Array(a.length); o.forEach(([, i], k) => { r[i] = k }); return r }
const corr = (a, b) => { const n = a.length, ma = sum(a) / n, mb = sum(b) / n; let s = 0, sa = 0, sb = 0; for (let i = 0; i < n; i++) { s += (a[i] - ma) * (b[i] - mb); sa += (a[i] - ma) ** 2; sb += (b[i] - mb) ** 2 } return s / Math.sqrt(sa * sb) }

test('every county has a name, a region and finite inputs', () => {
  const n = d.name.length; assert.ok(n > 3000 && n < 3200, `${n} counties`)
  for (const k of ['nation', 'state']) assert.equal(d[k].length, n)
  for (const a of [...today.econ, today.yE, today.aal]) assert.ok(a.every(Number.isFinite))
})
test('national loss sits between the modelled floor and FEMA\'s National Risk Index, and ranks counties like it', () => {
  between(eal / 1e3, 6, 25, 'expected yearly loss, $bn')
  const ok = d.name.map((_, i) => i).filter(i => d.nri[i] > 0 && sum(today.econ.map(e => e[i])) > 0)
  const ours = ok.map(i => Math.log(sum(today.econ.map(e => e[i])))), nri = ok.map(i => Math.log(d.nri[i]))
  assert.ok(sum(ok.map(i => d.nri[i])) / 1e3 > eal / 1e3, 'NRI is the higher estimate')
  between(corr(rank(ours), rank(nri)), .6, 1, 'rank correlation with NRI')
})
test('loss rises with warming and falls with defences', () => {
  const hot = M.mean(M.simulate(data, { ...P, year: 2080, ssp: 3 }, { years: 800 }).yE)
  assert.ok(hot > eal * 1.15, `2080 SSP5-8.5 ${hot.toFixed(0)} vs today ${eal.toFixed(0)}`)
  const def = M.mean(M.simulate(data, { ...TODAY, defences: 100 }, { years: 800 }).yE); assert.ok(def < eal, 'stronger defences cut loss')
})
test('replayed storms hit where they happened', () => {
  for (const [id, st] of [['harvey17', 'TX'], ['louisiana16', 'LA'], ['helene24', 'FL']]) {   // Helene: Tampa Bay's storm tide, as the claims record
    const e = events.find(x => x.id === id), r = M.stress(data, TODAY, e, 0), top = d.name.map((_, i) => i).sort((a, b) => r.loss[b] - r.loss[a])[0]
    assert.ok(r.gross > 0, `${id} loss`); assert.equal(d.state[top], st, `${id} worst county ${d.name[top]}`)
  }
  const h = M.stress(data, TODAY, events.find(x => x.id === 'helene24'), 0), nc = d.name.map((_, i) => i).filter(i => d.state[i] === 'NC').sort((a, b) => h.loss[b] - h.loss[a])[0]
  assert.equal(d.name[nc], 'Buncombe County, NC', `Helene's worst North Carolina county ${d.name[nc]}`)   // the river floods round Asheville
})
test('asset register: FEMA or Aqueduct curves that never fall as floods get rarer', { skip: !fs.existsSync(new URL('../public/data/us/assets.json', import.meta.url)) }, () => {
  const A = read('assets'); assert.ok(A.a.length > 3000)
  for (const a of A.a) {
    assert.ok([1, 3].includes(a[9]) && a[6] > 0 && a[5] >= 0 && a[5] < d.name.length)
    for (const c of a.slice(10, 13)) if (c) { assert.equal(c.length, A.rps.length); for (let k = 1; k < c.length; k++) assert.ok(c[k] >= c[k - 1], `${a[0]} curve falls`) }
    if (a[9] === 3) for (const c of a.slice(10, 12)) if (c) assert.ok(c.slice(0, 7).every(x => x === 0), 'minimal-risk assets flood only beyond 1 in 500')
  }
})
