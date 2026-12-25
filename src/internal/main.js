// Internal raw-data review: browse the private bucket, preview files and run read-only DuckDB queries through
// /api/internal (internal/server on Cloud Run). Sign-in is a Firebase email link sent to the work inbox (shoonyaai.com mail
// is not Google Workspace), or Google for anyone whose work address is a Google account; the server accepts only
// verified @shoonyaai.com addresses. In `npm run dev` the page skips sign-in and talks to a local INTERNAL_DEV server.
import { initializeApp } from 'firebase/app'
import { getAuth, GoogleAuthProvider, isSignInWithEmailLink, onAuthStateChanged, sendSignInLinkToEmail, signInWithEmailLink, signInWithPopup, signOut } from 'firebase/auth'

const DEV = import.meta.env.DEV
const API = 'api/internal'
const fb = initializeApp({ apiKey: 'AIzaSyDbK1ln1G0boXIrTozf4TQ1CuMbvN3_C1I', authDomain: 'lift-ai-platform.firebaseapp.com', projectId: 'lift-ai-platform', appId: '1:755130914734:web:819cad431dc4835fbc1a3f' })
const auth = getAuth(fb)
const $ = id => document.getElementById(id)
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
const size = b => b == null ? '' : b < 1024 ? b + ' B' : b < 1 << 20 ? (b / 1024).toFixed(0) + ' KB' : b < 1 << 30 ? (b / 2 ** 20).toFixed(1) + ' MB' : (b / 2 ** 30).toFixed(2) + ' GB'
const TABULAR = /\.(parquet|csv|tsv|jsonl|ndjson)$/i
const READER = { parquet: 'read_parquet', csv: 'read_csv_auto', tsv: 'read_csv_auto', jsonl: 'read_json_auto', ndjson: 'read_json_auto' }

async function token() { return DEV ? '' : await auth.currentUser?.getIdToken() }
async function api(path, opt = {}) {
  const t = await token(), r = await fetch(API + path, { ...opt, headers: { ...(opt.headers || {}), ...(t ? { Authorization: 'Bearer ' + t } : {}) } })
  if (r.status === 401 && !DEV) { gate('Your sign-in has expired: sign in again.'); throw new Error('Sign in again') }
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).error || m } catch {} ; throw new Error(m) }
  return r
}
const json = async (p, o) => (await api(p, o)).json()

// ---------- sign-in ----------
function gate(msg, ok) { $('app').hidden = true; $('gate').hidden = false; if (msg !== undefined) say(msg, ok) }
async function enter() {
  say('Signed in. Opening the data…', true)
  try {
    const me = await json('/me')
    $('who').innerHTML = `${esc(me.email)} · <code>${esc(me.bucket)}</code>` + (DEV ? '' : ' <button id="out">Sign out</button>')
    $('out')?.addEventListener('click', () => signOut(auth))
    $('gate').hidden = true; $('app').hidden = false
    open(location.hash.startsWith('#') ? decodeURIComponent(location.hash.slice(1)) : '')
  } catch (e) {
    console.error('internal: /me failed', e)
    gate(`Signed in as ${auth.currentUser?.email ?? 'unknown'}, but the data server said: ${e.message}`)
    $('linkform').hidden = true; showSignOut()
  }
}
function showSignOut() { if (!$('gateout')) $('gatemsg').insertAdjacentHTML('afterend', '<button id="gateout">Sign out and start again</button>'); $('gateout').onclick = async () => { await signOut(auth); location.replace(location.pathname) } }
const DOMAIN = '@shoonyaai.com', EKEY = 'climatewiz-internal-email'
const say = (m, ok) => { $('gatemsg').textContent = m; $('gatemsg').className = ok ? 'ok' : '' }
const linked = () => !DEV && isSignInWithEmailLink(auth, location.href)
$('linkform').addEventListener('submit', async e => {
  e.preventDefault(); const email = $('email').value.trim().toLowerCase()
  if (!email.endsWith(DOMAIN)) return say(`Use your ${DOMAIN} address.`)
  if (linked()) return finishLink(email)               // came from the emailed link in a browser that did not send it
  const b = e.submitter; b.disabled = true; say('Sending…', true)
  try {
    await sendSignInLinkToEmail(auth, email, { url: location.origin + location.pathname, handleCodeInApp: true })
    localStorage.setItem(EKEY, email); say(`Sign-in link sent to ${email}. Open it from your inbox; it may take a minute, and check spam. This tab signs in by itself once you do.`, true)
  } catch (err) { console.error('internal: send link failed', err); say(err.code === 'auth/operation-not-allowed' ? 'Email-link sign-in is not turned on in Firebase Auth.' : err.message) }
  b.disabled = false
})
// Back from the emailed link: finish signing in, then drop the one-time code from the address bar. If this browser did not
// send the link (another browser or profile opened it), ask for the address and keep the code until it is given.
async function finishLink(given) {
  if (!linked()) return
  const email = given || localStorage.getItem(EKEY)
  if (!email) {
    $('email').value = ''; $('linkform').querySelector('button').textContent = 'Finish signing in'
    say('Confirm the address this link was sent to, to finish signing in.', true); $('email').focus(); return
  }
  say('Signing you in…', true)
  try { await signInWithEmailLink(auth, email, location.href); localStorage.removeItem(EKEY); history.replaceState(null, '', location.pathname) }
  catch (err) {
    console.error('internal: email-link sign-in failed', err)
    history.replaceState(null, '', location.pathname); $('linkform').querySelector('button').textContent = 'Email me a sign-in link'
    say(err.code === 'auth/invalid-action-code' ? 'That link has expired or was already used: send a new one.' : err.code === 'auth/invalid-email' ? 'That is not the address the link was sent to: send a new link.' : `Could not sign in (${err.code || err.message}): send a new link.`)
  }
}
$('signin').addEventListener('click', async () => {
  const p = new GoogleAuthProvider(); p.setCustomParameters({ prompt: 'select_account' })
  try { await signInWithPopup(auth, p) } catch (e) { $('gatemsg').textContent = e.code === 'auth/unauthorized-domain' ? 'This site is not yet allowed to sign in with Google: add it to Firebase Auth\'s authorized domains.' : e.message }
})
if (DEV) enter(); else { finishLink(); onAuthStateChanged(auth, u => { if (u) enter(); else gate() }) }

// ---------- browsing ----------
let dir = '', entries = []
async function open(path) {
  if (!path || path.endsWith('/')) return browse(path)
  await browse(path.slice(0, path.lastIndexOf('/') + 1)); preview(path)
}
async function browse(prefix) {
  dir = prefix; $('filter').value = ''
  const parts = prefix.split('/').filter(Boolean)
  $('crumbs').innerHTML = `<button data-p="">raw</button>` + parts.map((p, i) => `<span>/</span><button data-p="${esc(parts.slice(0, i + 1).join('/') + '/')}">${esc(p)}</button>`).join('')
  $('list').innerHTML = '<li class="soft">Loading…</li>'
  try {
    const r = await json('/ls?prefix=' + encodeURIComponent(prefix))
    entries = [...r.dirs.map(d => ({ name: d, dir: true })), ...r.files.sort((a, b) => a.name.localeCompare(b.name))]
    list()
  } catch (e) { $('list').innerHTML = `<li class="err">${esc(e.message)}</li>` }
  if (!location.hash.slice(1).startsWith(prefix) || location.hash.slice(1).endsWith('/') || !location.hash) history.replaceState(null, '', '#' + encodeURIComponent(prefix))
}
function list() {
  const f = $('filter').value.toLowerCase(), cur = decodeURIComponent(location.hash.slice(1))
  const rows = entries.filter(e => e.name.toLowerCase().includes(f))
  $('list').innerHTML = rows.length ? rows.map(e => `<li><button class="${e.dir ? 'dir' : ''}" data-e="${esc(dir + e.name)}"${dir + e.name === cur ? ' aria-current="true"' : ''}><span>${e.dir ? '▸ ' : ''}${esc(e.name)}</span><small>${e.dir ? '' : size(e.size)}</small></button></li>`).join('') : '<li class="soft">Nothing here</li>'
}
$('crumbs').addEventListener('click', e => { const b = e.target.closest('button'); if (b) browse(b.dataset.p) })
$('list').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; const p = b.dataset.e; p.endsWith('/') ? browse(p) : preview(p) })
$('filter').addEventListener('input', list)

// ---------- preview ----------
let blobUrl
async function preview(path) {
  history.replaceState(null, '', '#' + encodeURIComponent(path)); list()
  const el = $('preview'); el.innerHTML = `<p class="soft">Opening ${esc(path)}…</p>`
  if (blobUrl) URL.revokeObjectURL(blobUrl), blobUrl = null
  try {
    const d = await json('/preview?path=' + encodeURIComponent(path))
    const head = `<div class="phead"><h2>${esc(path)}</h2><span class="soft">${size(d.size)}${d.rows_total != null ? ` · ${d.rows_total.toLocaleString()} rows` : ''} · updated ${esc(d.updated.slice(0, 10))}</span>${d.kind === 'table' ? '<button id="toq">Query this file</button>' : ''}<button id="dl">Download</button></div><p class="soft"><code>${esc(d.gs)}</code></p>`
    let body = ''
    if (d.kind === 'table') body = `<div class="schema">${d.schema.map(([n, t]) => `<span>${esc(n)} <i>${esc(t.toLowerCase())}</i></span>`).join('')}</div><p class="soft">First ${d.rows.length} rows</p><div class="result">${table(d)}</div>`
    else if (d.kind === 'text') body = `<pre>${esc(d.text)}</pre>${d.truncated ? '<p class="soft">Showing the first 400 KB.</p>' : ''}`
    else if (d.kind === 'media') body = d.size > 100 * 2 ** 20 ? '<p class="soft">Too large to show here.</p>' : '<div class="media soft">Loading…</div>'
    else body = '<p class="soft">No preview for this kind of file: download it, or read it with a query (for example <code>read_text</code> or <code>read_blob</code>).</p>'
    el.innerHTML = head + body
    $('dl').onclick = () => download(path)
    if ($('toq')) $('toq').onclick = () => { const x = path.split('.').pop().toLowerCase(); $('sql').value = `SELECT *\nFROM ${READER[x]}(raw('${path}'))\nLIMIT 100`; $('sql').focus(); runQuery() }
    if (d.kind === 'media' && d.size <= 100 * 2 ** 20) {
      blobUrl = URL.createObjectURL(await (await api('/file?path=' + encodeURIComponent(path))).blob())
      el.querySelector('.media').outerHTML = /\.pdf$/i.test(path) ? `<iframe src="${blobUrl}" title="${esc(path)}"></iframe>` : `<div class="media"><img src="${blobUrl}" alt="${esc(path)}"></div>`
    }
  } catch (e) { el.innerHTML = `<h2>${esc(path)}</h2><p class="err">${esc(e.message)}</p>` }
}
async function download(path) {
  try {
    const u = URL.createObjectURL(await (await api('/file?path=' + encodeURIComponent(path))).blob())
    Object.assign(document.createElement('a'), { href: u, download: path.split('/').pop() }).click(); setTimeout(() => URL.revokeObjectURL(u), 5000)
  } catch (e) { alertIn($('preview'), e.message) }
}
const alertIn = (el, m) => el.insertAdjacentHTML('beforeend', `<p class="err">${esc(m)}</p>`)

function table(d) {
  const num = d.columns.map((_, j) => d.rows.length > 0 && d.rows.every(r => r[j] == null || typeof r[j] === 'number'))
  const fmt = v => typeof v === 'number' ? (Number.isInteger(v) ? String(v) : String(+v.toPrecision(10))) : String(v)
  return `<table><thead><tr>${d.columns.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${d.rows.map(r => `<tr>${r.map((v, j) => v == null ? '<td class="null">null</td>' : `<td class="${num[j] ? 'n' : ''}" title="${esc(String(v).slice(0, 2000))}">${esc(fmt(v))}</td>`).join('')}</tr>`).join('')}</tbody></table>`
}

// ---------- query ----------
let last = null
const HKEY = 'climatewiz-internal-history'
const hist = () => { try { return JSON.parse(localStorage.getItem(HKEY)) || [] } catch { return [] } }
function fillHistory() { $('history').innerHTML = '<option value="">Recent queries</option>' + hist().map((q, i) => `<option value="${i}">${esc(q.replace(/\s+/g, ' ').slice(0, 90))}</option>`).join('') }
$('history').addEventListener('change', e => { const q = hist()[e.target.value]; if (q != null) $('sql').value = q; e.target.value = '' })
fillHistory()

async function runQuery() {
  const sql = $('sql').value.trim(); if (!sql) return
  $('run').disabled = true; $('csv').hidden = true; $('qmsg').className = 'soft'; $('qmsg').textContent = 'Running…'
  try {
    const d = await json('/query', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ sql, limit: +$('limit').value }) })
    last = d; $('result').innerHTML = table(d); $('csv').hidden = false
    $('qmsg').textContent = `${d.rows.length.toLocaleString()} row${d.rows.length === 1 ? '' : 's'}${d.truncated ? ' (more not shown: raise Rows or add a LIMIT)' : ''} · ${d.seconds} s`
    localStorage.setItem(HKEY, JSON.stringify([sql, ...hist().filter(q => q !== sql)].slice(0, 20))); fillHistory()
  } catch (e) { $('qmsg').className = 'err'; $('qmsg').textContent = e.message }
  $('run').disabled = false
}
$('run').addEventListener('click', runQuery)
$('sql').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); runQuery() } })
$('csv').addEventListener('click', () => {
  if (!last) return
  const q = v => v == null ? '' : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v)
  const u = URL.createObjectURL(new Blob([[last.columns, ...last.rows].map(r => r.map(q).join(',')).join('\n')], { type: 'text/csv' }))
  Object.assign(document.createElement('a'), { href: u, download: 'query.csv' }).click(); setTimeout(() => URL.revokeObjectURL(u), 5000)
})
window.addEventListener('hashchange', () => { if (!$('app').hidden) open(decodeURIComponent(location.hash.slice(1))) })
