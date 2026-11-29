// The 3D view of a Stage IR (step 2, Show: 3D): the collision mesh (terrain and road, what the car drives on) with
// the aerial imagery draped over it, the distant scenery, the centre line, gates, timing gates and steep stretches.
// Orbit with the mouse, or drive along the centre line. Coordinates are the IR's: x east, y up, z south (metres).
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const SKY = 0xbfd4e6;
const EYE = 1.4; // m above the road when driving
const AHEAD = 18; // m the camera looks ahead when driving

const v3 = {
  box: null,
  renderer: null,
  scene: null,
  camera: null,
  controls: null,
  key: null, // the stage shown
  root: null, // this stage's objects
  scene3d: null,
  line: null, // { pts: Vector3[], s: number[] } the centre line with distances
  drive: { on: false, playing: false, s: 0, speed: 60 }, // speed in km/h
  last: 0,
  visible: false,
  loading: 0,
};

function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
}

function init() {
  v3.box = document.getElementById("view3d");
  const canvas = el("canvas");
  v3.box.prepend(canvas);
  v3.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, logarithmicDepthBuffer: true, stencil: true });
  v3.renderer.setPixelRatio(window.devicePixelRatio);
  v3.renderer.outputColorSpace = THREE.SRGBColorSpace;
  v3.scene = new THREE.Scene();
  v3.scene.background = new THREE.Color(SKY);
  v3.scene.fog = new THREE.Fog(SKY, 3000, 9000);
  v3.camera = new THREE.PerspectiveCamera(60, 1, 0.3, 20000);
  v3.scene.add(new THREE.HemisphereLight(0xffffff, 0x556655, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(-1, 2, -0.6);
  v3.scene.add(sun);
  v3.controls = new OrbitControls(v3.camera, canvas);
  v3.controls.enableDamping = true;
  v3.controls.maxPolarAngle = Math.PI * 0.495;
  v3.controls.screenSpacePanning = false;
  canvas.addEventListener("dblclick", (e) => focusAt(e));
  new ResizeObserver(resize).observe(v3.box);
  wireHud();
  requestAnimationFrame(tick);
}

function resize() {
  const w = v3.box.clientWidth,
    h = v3.box.clientHeight;
  if (!w || !h) return;
  v3.renderer.setSize(w, h, false);
  v3.camera.aspect = w / h;
  v3.camera.updateProjectionMatrix();
}

function status(text) {
  document.getElementById("v3-status").textContent = text || "";
}

// --- loading stages: one (orbit or drive) or several together (the location) ---
async function show(keys) {
  keys = [].concat(keys);
  if (!v3.renderer) init();
  v3.visible = true;
  v3.box.hidden = false;
  resize();
  const id = keys.join("\n");
  if (v3.key === id && v3.root) return;
  v3.key = id;
  clear();
  const run = ++v3.loading;
  status("Loading the Stage IR…");
  const scs = [];
  for (const k of keys) {
    try {
      const sc = await window.pywebview.api.scene3d(k);
      if (sc && sc.error) throw new Error(sc.error);
      if (sc.exists) scs.push(sc);
    } catch (e) {
      if (keys.length === 1) {
        status(`Cannot show it: ${e.message}`);
        return;
      }
    }
    if (run !== v3.loading) return;
  }
  if (!scs.length) {
    status(keys.length > 1 ? "No stage is built yet: build one (Build all builds them all)." : "No Stage IR yet: build the stage (its last step, stage_ir, makes it).");
    return;
  }
  // every stage in the first one's frame (the IRs share a CRS; y is the absolute height)
  const o0 = scs[0].origin;
  v3.root = new THREE.Group();
  v3.scene.add(v3.root);
  const groups = scs.map((sc) => {
    const g = new THREE.Group();
    g.position.set(sc.origin.easting - o0.easting, 0, -(sc.origin.northing - o0.northing));
    v3.root.add(g);
    addLines(sc, g, scs.length === 1);
    return g;
  });
  placeCamera(scs, groups);
  document.getElementById("v3-mode-drive").disabled = scs.length !== 1;
  const loader = new GLTFLoader();
  for (let i = 0; i < scs.length; i++) {
    const sc = scs[i];
    const what = scs.length > 1 ? ` (${i + 1}/${scs.length}: ${sc.name || sc.stage_id})` : "";
    let tex = null;
    if (sc.ground) {
      status(`Loading the aerial imagery${what}…`);
      tex = await new THREE.TextureLoader().loadAsync(sc.ground.url).catch(() => null);
      if (tex) {
        tex.colorSpace = THREE.SRGBColorSpace;
        tex.anisotropy = v3.renderer.capabilities.getMaxAnisotropy();
      }
    }
    if (run !== v3.loading) return;
    status(`Loading the terrain${what}…`);
    try {
      const gl = await loader.loadAsync(sc.collision);
      if (run !== v3.loading) return;
      gl.scene.traverse((o) => {
        if (!o.isMesh) return;
        const g = o.geometry;
        g.computeVertexNormals();
        if (tex) drapeUV(g, sc.ground.bounds_xz);
        // the stencil marks where the corridor's terrain is drawn: the coarse distant terrain stays out of there
        o.material = new THREE.MeshLambertMaterial({
          map: tex,
          color: tex ? 0xffffff : 0x8a9a70,
          stencilWrite: true,
          stencilRef: 1,
          stencilZPass: THREE.ReplaceStencilOp,
        });
        o.renderOrder = 0;
      });
      groups[i].add(gl.scene);
    } catch (e) {
      status(`Terrain: ${e.message}`);
      if (scs.length === 1) return;
    }
  }
  const vista = scs[0].vista; // one distant terrain: the stages' ones overlap
  if (vista) {
    status("Loading the distant terrain…");
    try {
      const gl = await loader.loadAsync(vista);
      if (run !== v3.loading) return;
      gl.scene.traverse((o) => {
        if (!o.isMesh) return;
        o.geometry.computeVertexNormals();
        o.material = new THREE.MeshLambertMaterial({
          color: 0x7d8c66,
          stencilWrite: true,
          stencilRef: 1,
          stencilFunc: THREE.NotEqualStencilFunc,
          stencilFail: THREE.KeepStencilOp,
          stencilZFail: THREE.KeepStencilOp,
          stencilZPass: THREE.KeepStencilOp,
        });
        o.renderOrder = 1; // after the corridors, so their stencil is there
      });
      groups[0].add(gl.scene);
    } catch (_) {}
  }
  status(scs.length > 1 ? `${scs.length} stages · pick one in the list to drive it` : "");
}

function clear() {
  if (v3.root) {
    v3.scene.remove(v3.root);
    v3.root.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
      if (o.material) {
        if (o.material.map) o.material.map.dispose();
        o.material.dispose();
      }
    });
  }
  v3.root = null;
  v3.line = null;
  setDrive(false);
}

function hide() {
  v3.visible = false;
  if (v3.box) v3.box.hidden = true;
  if (v3.drive.playing) setPlaying(false);
}

// planar UVs: the aerial texture is north up over bounds (x0, z0, x1, z1)
function drapeUV(g, [x0, z0, x1, z1]) {
  const p = g.attributes.position;
  const uv = new Float32Array(p.count * 2);
  for (let i = 0; i < p.count; i++) {
    uv[2 * i] = (p.getX(i) - x0) / (x1 - x0);
    uv[2 * i + 1] = 1 - (p.getZ(i) - z0) / (z1 - z0);
  }
  g.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
}

function addLines(sc, parent, single) {
  const V = (a, lift = 0.25) => new THREE.Vector3(a[0], a[1] + lift, a[2]);
  const pts = sc.centreline.map((a) => V(a, 0.15));
  const s = [0];
  for (let i = 1; i < pts.length; i++) s.push(s[i - 1] + pts[i].distanceTo(pts[i - 1]));
  if (single) v3.line = { pts, s };
  const line = (points, color, opacity = 1) =>
    new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), new THREE.LineBasicMaterial({ color, transparent: opacity < 1, opacity }));
  const centre = line(pts, 0xffd400);
  centre.name = "centre";
  parent.add(centre);
  // gates: a line across the road every 10 m
  const gp = [];
  for (const [l, r] of sc.gates) gp.push(V(l), V(r));
  const gates = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(gp), new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.6 }));
  gates.name = "gates";
  parent.add(gates);
  // timing gates: posts and a bar
  const colors = { start: 0x2e9d47, time: 0xe08a00, finish: 0xd93025 };
  for (const t of sc.timing) {
    const mat = new THREE.MeshLambertMaterial({ color: colors[t.type] || 0x888888 });
    const l = V(t.left, 0),
      r = V(t.right, 0);
    for (const p of [l, r]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.15, 4, 8), mat);
      post.position.copy(p).add(new THREE.Vector3(0, 2, 0));
      parent.add(post);
    }
    const bar = line([l.clone().add(new THREE.Vector3(0, 4, 0)), r.clone().add(new THREE.Vector3(0, 4, 0))], colors[t.type] || 0x888888);
    parent.add(bar);
  }
  // steep gate steps (> 20 %)
  const steep = new Set(sc.steep.map((d) => Math.round(d)));
  const sp = [];
  for (let i = 1; i < sc.gates.length; i++) {
    if (steep.has(Math.round(sc.gates[i][2]))) sp.push(V(sc.gates[i - 1][0], 0.4), V(sc.gates[i][0], 0.4), V(sc.gates[i - 1][1], 0.4), V(sc.gates[i][1], 0.4));
  }
  if (sp.length) parent.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(sp), new THREE.LineBasicMaterial({ color: 0xff2fb4 })));
  if (single) document.getElementById("v3-pos").max = Math.round(s[s.length - 1]);
}

function placeCamera(scs, groups) {
  const box = new THREE.Box3();
  scs.forEach((sc, i) => {
    const off = groups[i].position;
    for (const a of sc.centreline) box.expandByPoint(new THREE.Vector3(a[0] + off.x, a[1], a[2] + off.z));
  });
  const c = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  const r = Math.max(size.x, size.z) * 0.7 + 200;
  v3.camera.position.set(c.x - r * 0.3, c.y + r * 0.8, c.z + r * 0.9);
  v3.controls.target.copy(c);
  v3.controls.update();
}

// a double click puts the orbit centre on the ground there
function focusAt(e) {
  if (!v3.root || v3.drive.on) return;
  const r = v3.renderer.domElement.getBoundingClientRect();
  const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  ray.setFromCamera(ndc, v3.camera);
  const hit = ray.intersectObjects(v3.root.children, true).find((h) => h.object.isMesh);
  if (!hit) return;
  const shift = hit.point.clone().sub(v3.controls.target);
  v3.controls.target.add(shift);
  v3.camera.position.add(shift.multiplyScalar(0.6));
  v3.controls.update();
}

// --- driving along the centre line ---
function pointAt(s) {
  const { pts, s: d } = v3.line;
  s = Math.max(0, Math.min(d[d.length - 1], s));
  let i = d.findIndex((x) => x >= s);
  if (i <= 0) return pts[0].clone();
  const t = (s - d[i - 1]) / (d[i] - d[i - 1] || 1);
  return pts[i - 1].clone().lerp(pts[i], t);
}
function placeDriver() {
  const p = pointAt(v3.drive.s).add(new THREE.Vector3(0, EYE, 0));
  const q = pointAt(v3.drive.s + AHEAD).add(new THREE.Vector3(0, EYE * 0.7, 0));
  v3.camera.position.copy(p);
  v3.camera.lookAt(q);
  document.getElementById("v3-pos").value = Math.round(v3.drive.s);
  document.getElementById("v3-km").textContent = `${(v3.drive.s / 1000).toFixed(2)} km`;
}
function setDrive(on) {
  v3.drive.on = on && !!v3.line;
  if (v3.controls) v3.controls.enabled = !v3.drive.on;
  document.getElementById("v3-mode-orbit").classList.toggle("on", !v3.drive.on);
  document.getElementById("v3-mode-drive").classList.toggle("on", v3.drive.on);
  document.getElementById("v3-drive").hidden = !v3.drive.on;
  if (v3.drive.on) placeDriver();
  else {
    setPlaying(false);
    if (v3.line && v3.controls) {
      v3.controls.target.copy(pointAt(v3.drive.s));
      v3.camera.position.copy(v3.controls.target).add(new THREE.Vector3(-60, 80, 60));
      v3.controls.update();
    }
  }
}
function setPlaying(on) {
  v3.drive.playing = on;
  document.getElementById("v3-play").textContent = on ? "Pause" : "Play";
}

function tick(t) {
  requestAnimationFrame(tick);
  const dt = Math.min(0.1, (t - v3.last) / 1000);
  v3.last = t;
  if (!v3.visible) return;
  if (v3.drive.on && v3.drive.playing && v3.line) {
    v3.drive.s += ((v3.drive.speed * 1000) / 3600) * dt;
    const end = v3.line.s[v3.line.s.length - 1];
    if (v3.drive.s >= end) {
      v3.drive.s = end;
      setPlaying(false);
    }
    placeDriver();
  } else if (!v3.drive.on) v3.controls.update();
  v3.renderer.render(v3.scene, v3.camera);
}

function wireHud() {
  document.getElementById("v3-mode-orbit").onclick = () => setDrive(false);
  document.getElementById("v3-mode-drive").onclick = () => setDrive(true);
  document.getElementById("v3-play").onclick = () => setPlaying(!v3.drive.playing);
  document.getElementById("v3-speed").onchange = (e) => (v3.drive.speed = +e.target.value);
  document.getElementById("v3-pos").oninput = (e) => {
    v3.drive.s = +e.target.value;
    if (v3.drive.on) placeDriver();
  };
}

window.viewer3d = {
  show,
  hide,
  clear: () => ((v3.key = null), clear()),
  space: () => (v3.drive.on ? setPlaying(!v3.drive.playing) : setDrive(true)),
  state: v3, // for checks
};
