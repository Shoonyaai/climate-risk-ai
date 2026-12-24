import { prepare, simulate } from '../uk/model.js'
let ready
onmessage = async ({ data: m }) => {
  if (m.base) { ready = Promise.all(["divisions", "portfolio"].map(n => fetch(new URL(`data/ca/${n}.json${typeof __BUILD__ === 'undefined' ? '' : '?v=' + __BUILD__}`, m.base)).then(r => r.json()))).then(a => prepare(...a)); return }
  try { postMessage({ id: m.id, sim: simulate(await ready, m.p, m.opt) }) } catch (e) { postMessage({ id: m.id, error: String(e) }) }
}
