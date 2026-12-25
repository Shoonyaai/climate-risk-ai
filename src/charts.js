// Small SVG and HTML charts. Text uses text colours; identity is carried by the mark beside it.
import { esc } from './format.js'
export const PERIL = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b'], TODAY = '#7f93b0', SCEN = '#ff4f8b'
const tip = document.getElementById('tip')
export function showTip(html, x, y) { tip.innerHTML = html; tip.hidden = false; const r = tip.getBoundingClientRect(); tip.style.left = Math.max(8, Math.min(innerWidth - r.width - 8, x + 14)) + 'px'; tip.style.top = Math.max(8, y + r.height + 24 > innerHeight ? y - r.height - 12 : y + 14) + 'px' }
export const hideTip = () => { tip.hidden = true }
addEventListener('pointermove', e => { const t = e.target.closest?.('[data-tip]'); if (t) showTip(esc(t.dataset.tip), e.clientX, e.clientY); else if (!e.target.closest?.('canvas,svg.line')) hideTip() })

export const legend = items => `<p class="legend">${items.map(([n, c]) => `<span><i style="background:${c}"></i>${esc(n)}</span>`).join('')}</p>`
// rows: [label, today, scenario, colour?]; paired bars on one scale
export function pairs(rows, fmt) {
  const m = Math.max(...rows.flatMap(r => [r[1], r[2]]), 1e-9)
  return `<div class="pairs">${rows.map(([n, a, b]) => `<div data-tip="${esc(`${n}: ${fmt(a)} today, ${fmt(b)} in this scenario`)}"><span>${esc(n)}</span><div><i style="width:${a / m * 100}%;background:${TODAY}"></i><i style="width:${b / m * 100}%;background:${SCEN}"></i></div><b>${fmt(b)}</b></div>`).join('')}</div>`
}
// rows: [label, value, colour, attribute]
export function bars(rows, fmt, max) {
  const m = max ?? Math.max(...rows.map(r => r[1]), 1e-9)
  return `<div class="bars">${rows.map(([n, v, c = SCEN, at = '']) => `<${at ? 'button type="button"' : 'div'} class="row" ${at} data-tip="${esc(`${n}: ${fmt(v)}`)}"><span>${esc(n)}</span><div><i style="width:${Math.max(0, v / m * 100)}%;background:${c}"></i></div><b>${fmt(v)}</b></${at ? 'button' : 'div'}>`).join('')}</div>`
}
// Line chart with crosshair. series: [{name, color, pts: [[x, y]], dash}], x may be log.
export function line(el, { series, log, xt, xf = x => x, yf, band, label, mark, height = 190 }) {
  el.classList.add('plot')
  const draw = () => {
    const W = el.clientWidth || 320, H = height, L = 50, R = 12, T = 12, B = 26, xs = series.flatMap(s => s.pts.map(p => p[0])), X = v => log ? Math.log(v) : v
    const x0 = X(Math.min(...xs)), x1 = X(Math.max(...xs)), top = Math.max(...series.flatMap(s => s.pts.map(p => p[1])), band?.[0] ?? 0, 1e-9), raw = top / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map(k => k * mag).find(k => k >= raw), ym = step * Math.ceil(top / step)
    const x = v => L + (X(v) - x0) / (x1 - x0) * (W - L - R), y = v => H - B - Math.min(v, ym) / ym * (H - T - B), ticks = []
    for (let v = 0; v <= ym + 1e-9; v += step) ticks.push(v)
    el.innerHTML = `<svg class="line" width="${W}" height="${H}" role="img" aria-label="${esc(label)}">${band ? `<rect x="${L}" width="${W - L - R}" y="${y(band[1])}" height="${Math.max(0, y(band[0]) - y(band[1]))}" fill="#8fd3ff" opacity=".13"/><text x="${W - R - 4}" y="${Math.max(T + 11, y(band[1]) + 13)}" text-anchor="end">${esc(band[2])}</text>` : ''}
${ticks.map(v => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${yf(v)}</text>`).join('')}${xt.map(v => `<text x="${x(v)}" y="${H - 8}" text-anchor="middle">${xf(v)}</text>`).join('')}
${series.map(s => `<path d="${s.pts.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('')}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round"${s.dash ? ' stroke-dasharray="6 4"' : ''}/>`).join('')}
${mark ? `<circle cx="${x(mark[0])}" cy="${y(mark[1])}" r="5" fill="${mark[2]}" stroke="#0d2c4a" stroke-width="2"/>` : ''}<line class="cross" y1="${T}" y2="${H - B}" visibility="hidden"/></svg>`
    const svg = el.firstChild, cross = svg.querySelector('.cross')
    svg.onpointermove = e => { const r = svg.getBoundingClientRect(), px = e.clientX - r.left, P = series[0].pts; let b = 0; P.forEach((p, i) => { if (Math.abs(x(p[0]) - px) < Math.abs(x(P[b][0]) - px)) b = i }); cross.setAttribute('x1', x(P[b][0])); cross.setAttribute('x2', x(P[b][0])); cross.setAttribute('visibility', 'visible'); showTip(`<b>${esc(xf(P[b][0], 1))}</b>${series.map(s => `<span><i style="background:${s.color}"></i>${esc(s.name)} ${esc(yf(s.pts[b][1], 1))}</span>`).join('')}`, e.clientX, e.clientY) }
    svg.onpointerleave = () => { cross.setAttribute('visibility', 'hidden'); hideTip() }
  }
  draw(); el._ro?.disconnect(); let w = el.clientWidth; el._ro = new ResizeObserver(() => { if (el.clientWidth !== w) { w = el.clientWidth; draw() } }); el._ro.observe(el)
}

// Filled part of every range slider (CSS reads --p), kept in step with its value.
const rangeFill = el => { const lo = +el.min || 0, hi = +el.max || 100; el.style.setProperty('--p', `${((+el.value - lo) / ((hi - lo) || 1)) * 100}%`) }
if (typeof document !== 'undefined') {
  document.addEventListener('input', e => { if (e.target.type === 'range') rangeFill(e.target) })
  new MutationObserver(() => document.querySelectorAll('input[type=range]').forEach(rangeFill)).observe(document.documentElement, { childList: true, subtree: true })
}
