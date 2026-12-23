const IN = (x, n = 0) => Number(x).toLocaleString('en-IN', { maximumFractionDigits: n, minimumFractionDigits: n })
export const num = IN
export const inr = x => x < 1e-6 ? '₹0' : x >= 1e5 ? `₹${IN(x / 1e5, 2)} lakh crore` : x >= 100 ? `₹${IN(x)} crore` : x >= 1 ? `₹${IN(x, 1)} crore` : `₹${IN(x * 100, x * 100 < 10 ? 1 : 0)} lakh`
export const short = x => x >= 1e5 ? `${IN(x / 1e5, 1)} L cr` : x >= 1e3 ? `${IN(x / 1e3, x < 1e4 ? 1 : 0)}k cr` : `${IN(x)} cr`
export const pct = (x, n = 0) => `${IN(x, n)}%`
export const signed = x => `${x >= 0 ? '+' : '−'}${IN(Math.abs(x))}%`
export const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
export const sum = a => a.reduce((s, x) => s + x, 0)
