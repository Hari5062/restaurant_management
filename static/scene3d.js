const THREE_SOURCES = [
  "https://cdn.jsdelivr.net/npm/three@0.169.0/build/three.module.min.js",
  "/assets/vendor/three.module.min.js",
  "https://unpkg.com/three@0.169.0/build/three.module.min.js",
  "https://esm.sh/three@0.169.0"
];
async function importThree() {
  const errors = [];
  for (const src of THREE_SOURCES) {
    try {
      return await Promise.race([import(src), new Promise((_, rej) => setTimeout(() => rej(new Error("timeout")), 8000))]);
    } catch (e) { errors.push((src.split("/")[2] || "local") + " (" + (e && e.message ? e.message.slice(0, 40) : "failed") + ")"); console.warn("[three] failed:", src, e); }
  }
  throw new Error("Three.js could not be loaded from: " + errors.join(", "));
}
let THREE;

/* Scroll-driven "exploding dish" hero for Gather & Grain.
   Scroll progress through #dish-stage: 0–.1 plated, .1–.38 pulls apart with
   nutrition callouts, .74–.92 comes back together for the booking prompt. */

const stage = document.querySelector(".dish-stage");
console.info("[scene3d] v5 running; stage found:", !!stage);
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const smooth = (a, b, x) => { x = clamp((x - a) / (b - a)); return x * x * (3 - 2 * x); };
const rand = (() => { let s = 7; return () => (s = (s * 16807) % 2147483647) / 2147483647; })();
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

if (stage) boot().catch((err) => {
  console.error("[scene3d]", err);
  stage.classList.add("no-webgl");
  const msg = stage.querySelector(".stage-fallback p");
  if (msg) msg.textContent = "The 3D plate couldn’t load (" + (err && err.message ? err.message : "unknown error") + "). The full menu is just below.";
});

async function boot() {
  const hint = stage.querySelector(".stage-hint"), hintText = hint ? hint.textContent : "";
  if (hint) hint.textContent = "Loading the 3D plate…";
  THREE = await importThree();
  if (hint) hint.textContent = hintText;
  const pin = stage.querySelector(".stage-pin");
  const host = stage.querySelector(".stage-canvas");
  const svg = stage.querySelector(".stage-lines");
  const calls = [...stage.querySelectorAll(".callout")];
  fillCallouts(calls);

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  host.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffe8cc, 0x2a1a12, 1.6), new THREE.AmbientLight(0xffffff, 0.5));
  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 60);
  const key = new THREE.SpotLight(0xffc27a, 300, 22, 0.65, 0.7);
  key.position.set(3, 6, 3.5); key.target.position.set(0, 1, 0);
  const rim = new THREE.DirectionalLight(0xff7a4a, 2.4); rim.position.set(-4, 3, -4);
  scene.add(key, key.target, rim);

  /* ---- the dish, built as five separable layers ---- */
  const dish = new THREE.Group(); scene.add(dish);
  const mat = (c, o = {}) => new THREE.MeshPhysicalMaterial({ color: c, roughness: 0.5, ...o });
  const base = [0, 0.1, 0.62, 0.8, 1.0];     // assembled heights
  const spread = [-0.9, -0.1, 0.9, 1.7, 2.5]; // exploded offsets
  const layers = base.map((y) => { const g = new THREE.Group(); g.position.y = y; dish.add(g); return g; });

  // 0 plate
  const profile = [[0, 0], [0.95, 0], [1.55, 0.14], [1.72, 0.26], [1.68, 0.3], [1.5, 0.22], [0.95, 0.1], [0, 0.1]]
    .map(([x, y]) => new THREE.Vector2(x, y));
  layers[0].add(new THREE.Mesh(new THREE.LatheGeometry(profile, 64),
    mat(0xf1e8d6, { roughness: 0.3, clearcoat: 0.8, clearcoatRoughness: 0.2, side: THREE.DoubleSide })));

  // 1 basmati rice (instanced grains)
  const N = 950, grains = new THREE.InstancedMesh(new THREE.CapsuleGeometry(0.03, 0.11, 2, 6), mat(0xfff4dc, { roughness: 0.45 }), N);
  const o = new THREE.Object3D(), c = new THREE.Color();
  for (let i = 0; i < N; i++) {
    const r = 1.05 * Math.sqrt(rand()), a = rand() * 6.283;
    o.position.set(Math.cos(a) * r, 0.5 * (1 - (r / 1.1) ** 2) + rand() * 0.08, Math.sin(a) * r);
    o.rotation.set(rand() * 3, rand() * 3, rand() * 3); o.updateMatrix();
    grains.setMatrixAt(i, o.matrix);
    grains.setColorAt(i, c.set(rand() < 0.12 ? 0xf0c25a : 0xfff4dc).multiplyScalar(0.9 + rand() * 0.1));
  }
  layers[1].add(grains);

  // 2 gravy + paneer
  layers[2].add(new THREE.Mesh(new THREE.CylinderGeometry(0.98, 0.92, 0.12, 56), mat(0xc4521c, { roughness: 0.22, clearcoat: 0.9 })));
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * 6.283 + rand() * 0.4, r = 0.2 + rand() * 0.55;
    const cube = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.26, 0.3), mat(0xf7e8c6, { roughness: 0.62 }));
    cube.position.set(Math.cos(a) * r, 0.14, Math.sin(a) * r); cube.rotation.set(rand() * 0.5, rand() * 6, rand() * 0.5);
    layers[2].add(cube);
  }

  // 3 vegetables
  const put = (mesh, r, y) => { const a = rand() * 6.283, d = r * Math.sqrt(rand()); mesh.position.set(Math.cos(a) * d, y, Math.sin(a) * d); mesh.rotation.y = rand() * 6; layers[3].add(mesh); };
  for (let i = 0; i < 16; i++) put(new THREE.Mesh(new THREE.SphereGeometry(0.07, 14, 10), mat(0x6aa84f, { roughness: 0.4 })), 0.9, 0.05 + rand() * 0.06);
  for (let i = 0; i < 6; i++) put(new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.09, 0.06, 18), mat(0xe8832a, { roughness: 0.4 })), 0.85, 0.04);
  for (let i = 0; i < 6; i++) put(new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.04, 0.07), mat(i % 2 ? 0xcf3a22 : 0xf2b631, { roughness: 0.3, clearcoat: 0.6 })), 0.8, 0.07);

  // 4 garnish: coriander, chilli, saffron
  const leaf = new THREE.Shape();
  leaf.moveTo(0, 0); leaf.bezierCurveTo(0.25, 0.1, 0.3, 0.45, 0, 0.7); leaf.bezierCurveTo(-0.3, 0.45, -0.25, 0.1, 0, 0);
  const leafGeo = new THREE.ShapeGeometry(leaf); leafGeo.scale(0.55, 0.55, 0.55);
  for (let i = 0; i < 9; i++) {
    const l = new THREE.Mesh(leafGeo, mat(0x3f9a45, { side: THREE.DoubleSide, roughness: 0.55 }));
    const a = rand() * 6.283, r = 0.15 + rand() * 0.6;
    l.position.set(Math.cos(a) * r, rand() * 0.08, Math.sin(a) * r); l.rotation.set(-1.4 + rand() * 0.5, rand() * 6, rand() * 0.6);
    layers[4].add(l);
  }
  for (let i = 0; i < 2; i++) {
    const ch = new THREE.Mesh(new THREE.CapsuleGeometry(0.045, 0.4, 4, 10), mat(0xd62b1b, { roughness: 0.25, clearcoat: 0.8 }));
    ch.position.set(i ? 0.3 : -0.35, 0.12, i ? -0.2 : 0.25); ch.rotation.set(0.2, i * 2, 1.45); layers[4].add(ch);
  }
  for (let i = 0; i < 14; i++) {
    const s = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.3, 5), mat(0xe8641a, { roughness: 0.6 }));
    s.position.set((rand() - 0.5) * 1.1, 0.1 + rand() * 0.06, (rand() - 0.5) * 1.1); s.rotation.set(1.57, 0, rand() * 6);
    layers[4].add(s);
  }

  /* ---- steam and contact shadow ---- */
  const soft = (inner, outer) => {
    const cv = document.createElement("canvas"); cv.width = cv.height = 64;
    const g = cv.getContext("2d"), gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, inner); gr.addColorStop(1, outer); g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
    return new THREE.CanvasTexture(cv);
  };
  const SN = 40, seeds = Array.from({ length: SN }, rand), sp = new Float32Array(SN * 3);
  const sgeo = new THREE.BufferGeometry(); sgeo.setAttribute("position", new THREE.BufferAttribute(sp, 3));
  const steam = new THREE.Points(sgeo, new THREE.PointsMaterial({ map: soft("rgba(255,244,230,.9)", "rgba(255,244,230,0)"), size: 1.1, transparent: true, opacity: 0.2, depthWrite: false }));
  scene.add(steam);
  const shadow = new THREE.Mesh(new THREE.CircleGeometry(2.8, 40), new THREE.MeshBasicMaterial({ map: soft("rgba(0,0,0,.6)", "rgba(0,0,0,0)"), transparent: true, depthWrite: false }));
  shadow.rotation.x = -Math.PI / 2; scene.add(shadow);

  /* ---- callout lines ---- */
  const ns = "http://www.w3.org/2000/svg";
  const lines = calls.map(() => {
    const ln = document.createElementNS(ns, "line"), dot = document.createElementNS(ns, "circle");
    dot.setAttribute("r", "3.5"); svg.append(ln, dot); return { ln, dot };
  });

  /* ---- loop ---- */
  let W = 1, H = 1, cur = 0, mx = 0, my = 0, visible = true;
  const dims = calls.map(() => [220, 60]);
  const resize = () => {
    W = pin.clientWidth; H = pin.clientHeight;
    renderer.setSize(W, H); camera.aspect = W / H; camera.updateProjectionMatrix();
    calls.forEach((el, i) => (dims[i] = [el.offsetWidth, el.offsetHeight]));
  };
  new ResizeObserver(resize).observe(pin); resize();
  addEventListener("pointermove", (ev) => { mx = ev.clientX / innerWidth - 0.5; my = ev.clientY / innerHeight - 0.5; }, { passive: true });
  new IntersectionObserver(([en]) => (visible = en.isIntersecting)).observe(stage);
  const v = new THREE.Vector3();
  const from = [21, 16, 13], to = [92, 26, 23];

  const frame = (now) => {
    requestAnimationFrame(frame);
    if (!visible) return;
    const t = now / 1000, top = parseFloat(getComputedStyle(pin).top) || 0, r = stage.getBoundingClientRect();
    const p = clamp((top - r.top) / (r.height - pin.clientHeight));
    cur += (p - cur) * (reduced ? 1 : 0.09);
    const e = smooth(0.1, 0.38, cur) * (1 - smooth(0.74, 0.92, cur));
    const phase = cur < 0.1 ? 0 : cur < 0.74 ? 1 : 2;
    if (stage.dataset.phase != phase) stage.dataset.phase = phase;

    dish.rotation.y = cur * 7 + (reduced ? 0 : t * 0.12);
    dish.rotation.x = 0.1 + e * 0.08 + my * 0.1;
    layers.forEach((g, i) => (g.position.y = base[i] + spread[i] * e + (reduced ? 0 : Math.sin(t * 1.3 + i) * 0.05 * e)));
    shadow.position.y = layers[0].position.y - 0.12; shadow.scale.setScalar(1 - e * 0.25); shadow.material.opacity = 0.75 - e * 0.3;

    const sp2 = steam.geometry.attributes.position, lift = spread[2] * e * 0.5;
    for (let i = 0; i < SN; i++) {
      const k = (t * 0.12 + seeds[i]) % 1;
      sp2.setXYZ(i, Math.sin(k * 6 + seeds[i] * 9) * 0.35 * k + (seeds[i] - 0.5) * 0.9, 1 + lift + k * 2.2, Math.cos(k * 5 + seeds[i] * 7) * 0.3 * k);
    }
    sp2.needsUpdate = true;

    const dist = 9.4 * Math.max(1, 0.78 / camera.aspect), cy = 0.75 + e * 0.8 + (camera.aspect < 0.9 ? 1.1 * (1 - smooth(0.04, 0.3, cur)) : 0);
    camera.position.set(mx * 1.1, cy + 2.2 - e * 0.5 + my * 0.4, dist);
    camera.lookAt(0, cy, 0);
    renderer.render(scene, camera);

    const mobile = W < 700, pad = mobile ? 10 : W * 0.05;
    calls.forEach((el, i) => {
      const k = +el.dataset.layer, side = +el.dataset.side, [w, h] = dims[i];
      v.set(side * 1.2, layers[k].position.y + 0.15, 0).project(camera);
      const ax = (v.x * 0.5 + 0.5) * W, ay = (-v.y * 0.5 + 0.5) * H;
      const ex = side > 0 ? W - w - pad : pad, ey = clamp(ay - h / 2, 8, H - h - 8);
      el.style.opacity = smooth(0.35, 0.8, e); el.style.transform = `translate(${ex}px,${ey}px)`;
      const L = lines[i], x2 = side > 0 ? ex : ex + w;
      L.ln.setAttribute("x1", ax); L.ln.setAttribute("y1", ay); L.ln.setAttribute("x2", x2); L.ln.setAttribute("y2", ey + h / 2);
      L.ln.style.opacity = L.dot.style.opacity = smooth(0.35, 0.8, e);
      L.dot.setAttribute("cx", ax); L.dot.setAttribute("cy", ay);
    });

    const m = smooth(0.6, 0.9, cur);
    pin.style.background = `rgb(${from.map((a, i) => Math.round(a + (to[i] - a) * m))})`;
  };
  requestAnimationFrame(frame);
  stage.classList.add("is-ready");
}

/* Fill callouts with real nutrition from the menu API; HTML defaults remain if it fails. */
async function fillCallouts(calls) {
  try {
    const res = await fetch("/api/menu");
    const items = (await res.json()).items || [];
    const dish = items.find((d) => /paneer tikka/i.test(d.name)) || items[0];
    if (!dish) return;
    const n = { ...dish, ...(dish.nutrition || {}) };
    calls.forEach((el) => {
      const f = el.dataset.field;
      if (f && n[f] != null) el.querySelector("strong").textContent = `${Math.round(n[f])} ${f === "calories" ? "kcal" : "g"}`;
    });
    const label = stage.querySelector("[data-dish-name]");
    if (label) label.textContent = dish.name;
  } catch { /* keep defaults */ }
}
