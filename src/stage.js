// The 3D stage: one renderer, two scenes (India terrain with a district layer, and a city flood twin).
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { cellDepth as indiaDepth, depthDamage as indiaDamage } from './model.js'
const SEA = new THREE.Color('#081224')
// A region: raster bounds, world scale (units per degree of latitude), vertical exaggeration and camera homes.
export const INDIA = { lon0: 67.5, lon1: 98, lat0: 6, lat1: 37.6, kx: .93, cx: 82.75, cz: 21.8, s: 1, ex: 1.9e-4, prefix: '', images: ['bluemarble', 'ndvi', 'lst'], cam: [[0, 36, 17], [0, 0, 1.2]], depth: indiaDepth, damage: indiaDamage, maxCol: 3.6, colW: .14 }
const image = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error(`Could not load ${src}`)); i.src = src })
const pixels = img => { const c = document.createElement('canvas'); c.width = img.width; c.height = img.height; const g = c.getContext('2d', { willReadFrequently: true, colorSpace: 'srgb' }); g.drawImage(img, 0, 0); return g.getImageData(0, 0, c.width, c.height).data }
const texture = (img, data) => { const t = new THREE.Texture(img); t.colorSpace = THREE.NoColorSpace; if (data) { t.minFilter = t.magFilter = THREE.NearestFilter; t.generateMipmaps = false } else t.anisotropy = 4; t.needsUpdate = true; return t }
const VERT = `varying vec2 vUv; varying float vY; void main(){ vUv=uv; vY=position.y; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`
function grid(w, h, sx, sz, y) { // regular height grid in world units, centred on x and z from sx, sz functions
  const pos = new Float32Array(w * h * 3), uv = new Float32Array(w * h * 2), ix = new Uint32Array((w - 1) * (h - 1) * 6); let k = 0
  for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) { const n = j * w + i; pos[n * 3] = sx(i); pos[n * 3 + 1] = y(i, j); pos[n * 3 + 2] = sz(j); uv[n * 2] = (i + .5) / w; uv[n * 2 + 1] = 1 - (j + .5) / h }
  for (let j = 0; j < h - 1; j++) for (let i = 0; i < w - 1; i++) { const a = j * w + i, b = a + 1, c = a + w, d = c + 1; ix.set([a, c, b, b, c, d], k); k += 6 }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); g.setIndex(new THREE.BufferAttribute(ix, 1)); return g
}

export class Stage {
  constructor(host, labels, base, geo = INDIA) {
    this.g = geo = { ...INDIA, ...geo }; this.host = host; this.labelBox = labels; this.url = n => new URL(`data/${n}${typeof __BUILD__ === 'undefined' ? '' : '?v=' + __BUILD__}`, base).href
    this.X = lon => (lon - geo.cx) * geo.kx * geo.s; this.Z = lat => (geo.cz - lat) * geo.s
    this.r = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' }); this.r.setPixelRatio(Math.min(devicePixelRatio, 2)); this.r.setClearColor(SEA); host.append(this.r.domElement)
    this.india = this.view(38, geo.cam[0], geo.cam[1], 4, 90); this.city = this.view(38, [0, 8.5, 9.5], [0, 0, .5], 1.5, 30); this.on = this.india
    for (const v of [this.india, this.city]) { v.scene.add(new THREE.HemisphereLight(0xffffff, 0x35506b, 2)); const s = new THREE.DirectionalLight(0xffffff, 2.2); s.position.set(-8, 14, -8); v.scene.add(s) }
    this.labels = []; this.ray = new THREE.Raycaster(); this.dirty = true; this.tickers = new Set()
    new ResizeObserver(() => this.size()).observe(host); this.size()
    const el = this.r.domElement; let down
    el.addEventListener('pointermove', e => { if (!e.buttons) this.onhover?.(this.pick(e), e) }); el.addEventListener('pointerleave', () => this.onhover?.(-1))
    el.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY] }); el.addEventListener('pointerup', e => { if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 5) this.onpick?.(this.pick(e), e) })
    let last = performance.now(); const loop = t => { requestAnimationFrame(loop); const dt = Math.min(.1, (t - last) / 1000); last = t; for (const f of this.tickers) f(dt); this.on.controls.update(); if (this.dirty) { this.dirty = false; this.r.render(this.on.scene, this.on.cam); this.place() } }
    requestAnimationFrame(loop)
  }
  view(fov, at, to, near, far) {
    const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(fov, 1, .05, 200); cam.position.set(...at); const controls = new OrbitControls(cam, this.r.domElement)
    Object.assign(controls, { enableDamping: !matchMedia('(prefers-reduced-motion: reduce)').matches, dampingFactor: .12, minDistance: near, maxDistance: far, maxPolarAngle: 1.45, zoomToCursor: true }); controls.target.set(...to); controls.enabled = false
    controls.addEventListener('change', () => { this.dirty = true }); return { scene, cam, controls, home: [at, to] }
  }
  size() { const { clientWidth: w, clientHeight: h } = this.host; if (!w || !h) return; this.r.setSize(w, h); for (const v of [this.india, this.city]) { v.cam.aspect = w / h; v.cam.fov = w / h < 1 ? 38 / Math.max(.55, w / h) ** .8 : 38; v.cam.updateProjectionMatrix() } this.dirty = true }
  show(name) { this.on = this[name]; this.india.controls.enabled = name === 'india'; this.city.controls.enabled = name === 'city'; this.labels.forEach(l => { l.el.hidden = l.view !== name || l.off }); this.dirty = true }
  home() { const [a, t] = this.on.home, f = this.on === this.india ? Math.max(1, 1.02 / this.on.cam.aspect) : 1; this.on.cam.position.set(...a.map((x, i) => t[i] + (x - t[i]) * f)); this.on.controls.target.set(...t); this.dirty = true }
  zoom(f) { const c = this.on.controls, v = this.on.cam.position.clone().sub(c.target); v.setLength(Math.min(c.maxDistance, Math.max(c.minDistance, v.length() * f))); this.on.cam.position.copy(c.target).add(v); this.dirty = true }
  fly(lon, lat, dist = 9) { const t = new THREE.Vector3(this.X(lon), 0, this.Z(lat)), c = this.india; c.controls.target.copy(t); c.cam.position.set(t.x, dist * .85, t.z + dist * .6); this.dirty = true }

  // ---------- India ----------
  async loadIndia(d, rivers, storms) {
    const { lon0: LON0, lon1: LON1, lat0: LAT0, lat1: LAT1, ex: EX, prefix: P } = this.g, X = this.X, Z = this.Z
    const [ids, dem, shade, ...imgs] = await Promise.all(['ids.png', 'dem.png', 'shade.jpg', ...this.g.images.map(n => n + '.jpg')].map(n => image(this.url(P + n))))
    const ip = pixels(ids), ep = pixels(dem); this.iw = ids.width; this.ih = ids.height; this.ids = new Uint16Array(this.iw * this.ih); for (let i = 0; i < this.ids.length; i++) this.ids[i] = ip[i * 4] * 256 + ip[i * 4 + 1]
    const w = this.ew = dem.width, h = this.eh = dem.height; this.elev = new Float32Array(w * h); for (let i = 0; i < w * h; i++) this.elev[i] = ep[i * 4] * 256 + ep[i * 4 + 1]
    const LN = Math.max(1024, 2 ** Math.ceil(Math.log2(d.name.length + 2))); this.lut = new THREE.DataTexture(new Uint8Array(LN * 4), LN, 1); this.lut.needsUpdate = true   // one colour per district
    this.images = Object.fromEntries(this.g.images.map((n, k) => [n, texture(imgs[k])]))
    this.mat = new THREE.ShaderMaterial({
      uniforms: { ids: { value: texture(ids, true) }, lut: { value: this.lut }, lutN: { value: LN }, shade: { value: texture(shade) }, img: { value: this.images[this.g.images[0]] }, mixImg: { value: 0 }, sel: { value: -1 }, px: { value: new THREE.Vector2(1 / this.iw, 1 / this.ih) }, sea: { value: SEA.clone().convertLinearToSRGB() } }, vertexShader: VERT,
      fragmentShader: `uniform sampler2D ids,lut,shade,img; uniform float mixImg,sel,lutN; uniform vec2 px; uniform vec3 sea; varying vec2 vUv; varying float vY;
float id(vec2 u){ vec4 t=texture2D(ids,u); return floor(t.r*255.+.5)*256.+floor(t.g*255.+.5); }
void main(){ float i=id(vUv), s=texture2D(shade,vUv).r*1.35; vec3 c;
 if(i<.5){ c=vY>.0012? vec3(.10,.15,.24)*(.35+.8*s) : sea; float fe=smoothstep(0.,.09,vUv.x)*smoothstep(0.,.09,1.-vUv.x)*smoothstep(0.,.09,vUv.y)*smoothstep(0.,.09,1.-vUv.y); c=mix(sea,c,fe); }
 else { vec3 k=i>59999.?vec3(.27,.36,.45):texture2D(lut,vec2((i+.5)/lutN,.5)).rgb; c=k*(.42+.62*s); if(mixImg>.5) c=texture2D(img,vUv).rgb*1.15;
  vec2 w=max(px,fwidth(vUv)*.6); float a=id(vUv+vec2(w.x,0.)),b=id(vUv+vec2(0.,w.y)),e=id(vUv-vec2(w.x,0.)),f=id(vUv-vec2(0.,w.y)); bool edge=a!=i||b!=i||e!=i||f!=i;
  if(edge) c=mix(c,vec3(.02,.05,.11),.55); if(abs(i-sel)<.5) c=edge?vec3(1.):mix(c,vec3(1.),.22); }
 gl_FragColor=vec4(c,1.); }` })
    const S = this.india.scene; S.add(new THREE.Mesh(grid(w, h, i => X(LON0 + (i + .5) / w * (LON1 - LON0)), j => Z(LAT1 - (j + .5) / h * (LAT1 - LAT0)), (i, j) => this.elev[j * w + i] * EX), this.mat))
    const seg = (lines, color, opacity, lift) => { const p = []; for (const l of lines) for (let k = 1; k < l.length; k++) for (const q of [l[k - 1], l[k]]) p.push(X(q[0]), this.height(q[0], q[1]) * EX + lift, Z(q[1])); const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); const m = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color, transparent: true, opacity })); S.add(m); return m }
    this.rivers = seg(rivers.map(r => r.p), '#56d8ff', .75, .012); this.storms = seg((storms ?? []).filter(s => s.y >= 1990).map(s => s.p), '#d9f0ff', .28, .05)
    const N = d.name.length; this.d = d; this.cols = new THREE.InstancedMesh(new THREE.BoxGeometry(this.g.colW, 1, this.g.colW).translate(0, .5, 0), new THREE.MeshLambertMaterial({ color: '#e8f6ff', emissive: '#1a4a66', emissiveIntensity: .35 }), N); this.cols.frustumCulled = false; S.add(this.cols)
    this.dirty = true
  }
  height(lon, lat) { const { lon0: LON0, lon1: LON1, lat0: LAT0, lat1: LAT1 } = this.g, i = Math.round((lon - LON0) / (LON1 - LON0) * this.ew - .5), j = Math.round((LAT1 - lat) / (LAT1 - LAT0) * this.eh - .5); return i < 0 || j < 0 || i >= this.ew || j >= this.eh ? 0 : this.elev[j * this.ew + i] }
  paint(colors) { const a = this.lut.image.data; colors.forEach((c, i) => { const n = parseInt(c.slice(1), 16), k = (i + 1) * 4; a[k] = n >> 16; a[k + 1] = n >> 8 & 255; a[k + 2] = n & 255; a[k + 3] = 255 }); this.lut.needsUpdate = true; this.dirty = true }
  imagery(n) { this.mat.uniforms.mixImg.value = n ? 1 : 0; if (n) this.mat.uniforms.img.value = this.images[n]; this.dirty = true }
  select(i) { this.mat.uniforms.sel.value = i + 1; this.dirty = true }
  columns(v, max) { const { ex: EX } = this.g, X = this.X, Z = this.Z; this.cols.visible = !!v; if (v) { const m = new THREE.Matrix4(); v.forEach((x, i) => { const h = Math.max(1e-4, x / max * this.g.maxCol), s = x > max * .03 ? 1 : 0; m.makeScale(s, h, s).setPosition(X(this.d.lon[i]), this.height(this.d.lon[i], this.d.lat[i]) * EX, Z(this.d.lat[i])); this.cols.setMatrixAt(i, m) }); this.cols.instanceMatrix.needsUpdate = true } this.dirty = true }
  sensors(list, colors, size = 6) {
    const { ex: EX } = this.g, X = this.X, Z = this.Z
    if (this.pts && this.pts.userData.list !== list) { this.india.scene.remove(this.pts); this.pts.geometry.dispose(); this.pts = null }
    if (!this.pts) { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(list.flatMap(s => [X(s[1]), this.height(s[1], s[2]) * EX + .05, Z(s[2])]), 3)); g.setAttribute('color', new THREE.Float32BufferAttribute(list.length * 3, 3)); this.pts = new THREE.Points(g, new THREE.PointsMaterial({ size, sizeAttenuation: false, vertexColors: true, depthTest: false, transparent: true })); this.pts.userData.list = list; this.pts.renderOrder = 3; this.india.scene.add(this.pts) }
    this.pts.visible = !!colors; if (colors) { const a = this.pts.geometry.attributes.color, c = new THREE.Color(); colors.forEach((k, i) => { c.set(k); a.setXYZ(i, c.r, c.g, c.b) }); a.needsUpdate = true } this.dirty = true
  }
  track(points) { // storm path for a replay
    const { ex: EX } = this.g, X = this.X, Z = this.Z
    if (this.storm) { this.india.scene.remove(this.storm); this.storm = null } if (!points) { this.dirty = true; return }
    const g = new THREE.Group(), v = points.map(p => new THREE.Vector3(X(p[0]), this.height(p[0], p[1]) * EX + .12, Z(p[1])))
    if (v.length > 1) g.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v), 200, .045, 6), new THREE.MeshBasicMaterial({ color: '#ffffff' })))
    const eye = this.eye = new THREE.Group(); for (let a = 0; a < 3; a++) { const pts = []; for (let t = 0; t < 40; t++) { const r = .12 + t * .045, h = -t * .13 + a * 2.094; pts.push(new THREE.Vector3(Math.cos(h) * r, .25, -Math.sin(h) * r)) } eye.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 60, .05, 5), new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, opacity: .85 }))) }
    g.add(eye); this.india.scene.add(g); this.storm = g; this.points = points; this.dirty = true
  }
  stormAt(day, dt = 0) {
    if (!this.storm) return null
    const X = this.X, Z = this.Z, P = this.points; let k = P.findIndex(p => p[3] >= day); if (k < 0) k = P.length - 1; const a = P[Math.max(0, k - 1)], b = P[k], f = b[3] > a[3] ? Math.min(1, Math.max(0, (day - a[3]) / (b[3] - a[3]))) : 1, q = [0, 1, 2].map(i => a[i] + f * (b[i] - a[i]))
    this.eye.position.set(X(q[0]), 0, Z(q[1])); const s = .35 + q[2] / 130; this.eye.scale.set(s, 1, s); this.eye.rotation.y += dt * 1.6; this.eye.visible = day >= P[0][3] && day <= P.at(-1)[3] + .2; this.dirty = true; return q[2]
  }
  // Nearest asset dot to the pointer on screen, within max pixels; ok(k) says which dots count.
  nearPoint(e, ok = () => true, max = 10) {
    const p = this.pts; if (!e || !p?.visible || this.on !== this.india) return -1
    const r = this.r.domElement.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, a = p.geometry.attributes.position, v = this.v3 ??= new THREE.Vector3(), cam = this.india.cam
    let best = -1, bd = max * max
    for (let k = 0; k < a.count; k++) {
      if (!ok(k)) continue; v.fromBufferAttribute(a, k).applyMatrix4(p.matrixWorld).project(cam); if (v.z > 1) continue
      const dx = (v.x + 1) / 2 * r.width - x, dy = (1 - v.y) / 2 * r.height - y, d = dx * dx + dy * dy; if (d < bd) { bd = d; best = k }
    }
    return best
  }
  pick(e) { // march the pointer ray over the height field; much cheaper than testing 770 thousand triangles
    if (this.on !== this.india || !this.ids) return -1
    const { lon0: LON0, lon1: LON1, lat0: LAT0, lat1: LAT1, ex: EX, kx: KX, cx: CX, cz: CZ, s: SC } = this.g
    const r = this.r.domElement.getBoundingClientRect(); this.ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), this.india.cam); const { origin: o, direction: n } = this.ray.ray; if (n.y >= -1e-3) return -1
    const t0 = Math.max(0, (1.75 * SC - o.y) / n.y), t1 = -o.y / n.y; let lon, lat
    for (let k = 0; k <= 160; k++) { const t = t0 + (t1 - t0) * k / 160; lon = (o.x + n.x * t) / (KX * SC) + CX; lat = CZ - (o.z + n.z * t) / SC; if (this.height(lon, lat) * EX >= o.y + n.y * t) break }
    const i = Math.floor((lon - LON0) / (LON1 - LON0) * this.iw), j = Math.floor((LAT1 - lat) / (LAT1 - LAT0) * this.ih); if (i < 0 || j < 0 || i >= this.iw || j >= this.ih) return -1
    const id = this.ids[j * this.iw + i]; return id > 0 && id < 60000 ? id - 1 : -1
  }
  label(view, text, pos, click) { const el = document.createElement(click ? 'button' : 'span'); el.textContent = text; if (click) { el.type = 'button'; el.onclick = click } el.hidden = true; this.labelBox.append(el); const l = { view, el, pos: new THREE.Vector3(...pos) }; this.labels.push(l); return l }
  cityLabel(c, click) { return this.label('india', c.n, [this.X(c.ll[0]), this.height(...c.ll) * this.g.ex + .1, this.Z(c.ll[1])], click) }
  place() { const { clientWidth: w, clientHeight: h } = this.host, v = new THREE.Vector3(); for (const l of this.labels) { if (l.el.hidden) continue; v.copy(l.pos).project(this.on.cam); const ok = v.z < 1 && Math.abs(v.x) < 1 && Math.abs(v.y) < 1; l.el.style.transform = `translate(${((v.x + 1) / 2 * w).toFixed(1)}px,${((1 - v.y) / 2 * h).toFixed(1)}px)`; l.el.style.visibility = ok ? '' : 'hidden' } }

  // ---------- city twin ----------
  async loadCity(c) {
    const token = this.token = {}, [dem, hyd, img] = await Promise.all([`dem_${c.f ?? c.n}.png`, `hyd_${c.f ?? c.n}.png`, `city_${c.f ?? c.n}.jpg`].map(n => image(this.url(this.g.prefix + n)))); if (token !== this.token) return null
    const a = pixels(dem), b = pixels(hyd), n = 512, N = n * n, e = new Float32Array(N), hand = new Float32Array(N), dist = new Float32Array(N), occ = new Uint8Array(N)
    for (let i = 0; i < N; i++) { e[i] = (a[i * 4] * 256 + a[i * 4 + 1]) / 20 - (this.g.demOffset ?? 0); hand[i] = b[i * 4] / 10; dist[i] = b[i * 4 + 1]; occ[i] = b[i * 4 + 2] }
    if (this.cityGroup) { this.city.scene.remove(this.cityGroup); this.cityGroup.traverse(o => { o.geometry?.dispose(); o.material?.uniforms?.img?.value?.dispose(); o.material?.dispose() }) }
    const G = this.cityGroup = new THREE.Group(), u = 12.8 / n, zs = u / c.mpp * 4, lo = Math.min(...[...e].filter((_, i) => i % 37 === 0)), sx = i => (i - n / 2) * u, y = i => (e[i] - lo) * zs
    const depth = new THREE.DataTexture(new Float32Array(N), n, n, THREE.RedFormat, THREE.FloatType); depth.flipY = true; depth.needsUpdate = true
    const occT = texture(hyd, true), geo = grid(n, n, sx, sx, (i, j) => y(j * n + i))
    const mat = new THREE.ShaderMaterial({ uniforms: { img: { value: texture(img) }, occ: { value: occT }, rec: { value: 0 } }, vertexShader: VERT, fragmentShader: `uniform sampler2D img,occ; uniform float rec; varying vec2 vUv; void main(){ vec3 c=texture2D(img,vUv).rgb*1.35; float o=texture2D(occ,vUv).b; if(rec>.5){ c=mix(vec3(dot(c,vec3(.33))),c,.25)*.8; if(o>.01&&o<.99) c=mix(c,vec3(1.,.36,.54),.45+.55*o); } gl_FragColor=vec4(c,1.); }` })
    G.add(new THREE.Mesh(geo, mat))
    const wm = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { depth: { value: depth }, zs: { value: zs } }, vertexShader: `uniform sampler2D depth; uniform float zs; varying float d; varying vec2 vUv; void main(){ vUv=uv; d=texture2D(depth,uv).r; gl_Position=projectionMatrix*modelViewMatrix*vec4(position+vec3(0.,d*zs+.006,0.),1.); }`, fragmentShader: `varying float d; void main(){ if(d<.05) discard; vec3 c=d<1.?mix(vec3(.62,.85,1.),vec3(.2,.55,.95),d):mix(vec3(.2,.55,.95),vec3(.05,.2,.62),min(1.,(d-1.)/2.5)); gl_FragColor=vec4(c,.62+.2*min(1.,d)); }` })
    G.add(new THREE.Mesh(geo, wm))
    const B = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1).translate(0, .5, 0), new THREE.MeshLambertMaterial(), c.a.length), m = new THREE.Matrix4(); B.frustumCulled = false
    c.a.forEach((q, i) => { const k = Math.min(n - 1, q[1] | 0) * n + Math.min(n - 1, q[0] | 0), s = u * Math.min(5, Math.max(1.8, Math.sqrt(q[5]) / c.mpp * 6)); m.makeScale(s, Math.max(.02, q[3] * 3.2 * zs * 1.5), s).setPosition(sx(q[0]), y(k), sx(q[1])); B.setMatrixAt(i, m) }); G.add(B)
    this.city.scene.add(G); this.twin = { c, e, hand, dist, occ, depth, mat, B, n, depthAt: this.g.depth, damage: this.g.damage }; this.dirty = true; return this.twin
  }
  record(on) { if (this.twin) { this.twin.mat.uniforms.rec.value = on ? 1 : 0; this.dirty = true } }
  flood(h, ded) { const t = this.twin, D = t.depth.image.data; for (let i = 0; i < D.length; i++) D[i] = t.occ[i] === 255 ? 0 : t.depthAt(h, t.e[i], t.hand[i], t.dist[i]); t.depth.needsUpdate = true; const res = assess(t, h, ded), c = new THREE.Color(); res.ratio.forEach((r, i) => t.B.setColorAt(i, c.set(r <= 0 ? '#e9f3fb' : r < .15 ? '#ffc2d2' : r < .35 ? '#ff5c8a' : '#c0164f'))); t.B.instanceColor.needsUpdate = true; this.dirty = true; let wet = 0, land = 0; for (let i = 0; i < D.length; i++) if (t.occ[i] !== 255) { land++; if (D[i] > .05) wet++ } return { ...res, wet: wet / land, land } }
}
// Loss to the sample of real buildings: q = [x, y, use, floors, value, footprint m2]. Flooding damages the lowest three floors only.
export function assess(t, h, ded) {
  const out = { ratio: [], loss: 0, claims: 0, hit: 0, value: 0, depths: [0, 0, 0, 0], type: [0, 0, 0] }
  for (const q of t.c.a) { const k = Math.min(511, q[1] | 0) * 512 + Math.min(511, q[0] | 0), x = t.occ[k] === 255 ? 0 : (t.depthAt ?? indiaDepth)(h, t.e[k], t.hand[k], t.dist[k]), r = x < .05 ? 0 : Math.min(1, (t.damage ?? indiaDamage)(q[2], x) ) * Math.min(1, 3 / q[3]); out.ratio.push(r); out.value += q[4]; if (r > 0) { out.hit++; out.loss += r * q[4]; out.type[q[2]] += r * q[4]; out.claims += Math.max(0, r - ded) * q[4]; out.depths[x < .5 ? 0 : x < 1 ? 1 : x < 2 ? 2 : 3]++ } }
  return out
}
