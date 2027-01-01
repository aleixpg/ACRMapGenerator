// The rally items picked and moved in the 3D view (viewer3d.js, over 3 · Props): what the mouse does there, and how the
// pieces show until the server has placed them again. Which item a piece is of comes with the pieces (`items`,
// builds/rally_draft.py), as its number in the list they were made from; what a pick or a move is, rally_3d.js says
// (rally.view3d). A click picks one; the one picked is dragged over the ground; any other drag turns the view as always.
import * as THREE from "three";
import { heightAt } from "./ground_rays.js";

const NEAR = 8; // px: a click this near a piece is on it (a sign far away is a few pixels, a tape a line)
const SLACK = 4; // px: a mouse moved less than this did not drag
const HULL = 0.06; // m: how far the glow stands out of the pieces picked
const RING = 18; // px: the ring's radius at least, however far away
const GLOW = 0xffd400; // as on the map

// v3: viewer3d.js's state; wake: draw again; rayAt: a ray from the camera through a place on the screen
export function rallyEdit(v3, wake, rayAt) {
  const canvas = v3.renderer.domElement;
  const page = () => (typeof rally === "undefined" ? null : rally.view3d);
  let day = null, // the group of pieces, their `items` and `lonlat` in its userData.rs
    pieces = new Map(), // item -> [{mesh, i, at: its matrix as placed, now: as it is, by: from one to the other}]
    places = new Map(), // items not where the pieces were placed: {from, to: [lon, lat], turn: degrees}, or null: gone
    picked = [], // items
    frame = null, // where the ring goes: {at: [lon, lat], heading}
    drag = null,
    down = null; // where the button went down, and whether it dragged one
  const models = () => v3.sets.rallyNow.models; // the game's, drawn in place of the pieces near the camera (gameModels)
  const on = () => !!(day && day.visible && !v3.drive.on && page() && page().on());

  // --- places: longitude and latitude (the stage file's) and x, z (the view's), by the server's sums ---
  // of the terms u^i v^j: both, and how they grow along u and v
  function sums({ lon, lat }, u, v) {
    const out = [0, 0, 0, 0, 0, 0];
    let k = 0;
    for (let i = 0; i < 4; i++)
      for (let j = 0; j < 4 - i; j++, k++) {
        const term = u ** i * v ** j,
          du = i ? i * u ** (i - 1) * v ** j : 0,
          dv = j ? j * u ** i * v ** (j - 1) : 0;
        [lon[k], lat[k]].forEach((c, n) => {
          out[n] += c * term;
          out[2 + n] += c * du;
          out[4 + n] += c * dv;
        });
      }
    return out;
  }
  function lonlat(p) {
    const f = day.userData.rs.lonlat;
    return sums(f, (p.x - f.middle[0]) / f.half, (p.z - f.middle[1]) / f.half).slice(0, 2);
  }
  function xz([lon, lat]) {
    const f = day.userData.rs.lonlat;
    let u = 0,
      v = 0;
    for (let n = 0; n < 4; n++) {
      // nearly straight: each step is far nearer than the last
      const [x, y, xu, yu, xv, yv] = sums(f, u, v);
      const det = xu * yv - xv * yu;
      u += ((lon - x) * yv - (lat - y) * xv) / det;
      v += ((lat - y) * xu - (lon - x) * yu) / det;
    }
    return new THREE.Vector3(f.middle[0] + u * f.half, 0, f.middle[1] + v * f.half);
  }

  // --- the ground ---
  const terrain3d = () => v3.root && v3.root.getObjectByName("ground");
  const ground = (ray) => {
    const g = terrain3d();
    return g ? ray.intersectObject(g, true)[0] : undefined;
  };
  // the height there, the one nearest to `near`; null: off it
  function height(p, near) {
    const g = terrain3d();
    return g ? heightAt(g, p.x, p.z, near) : null;
  }

  // --- the pieces where the items are now ---
  const m = new THREE.Matrix4(),
    turned = new THREE.Matrix4(),
    away = new THREE.Matrix4();
  // next: where the items are (places); items: those picked; where: what the ring is for
  function arrange(next, items, where) {
    picked = items.filter((k) => pieces.has(k)); // one far from the road is not built
    frame = where;
    if (!picked.length) drag = null; // removed or undone while it was dragged
    if (!day) return;
    for (const k of new Set([...places.keys(), ...next.keys()])) {
      const place = next.get(k),
        mine = pieces.get(k) || [];
      if (!mine.length) continue;
      if (place) {
        const p = xz(place.from),
          q = xz(place.to),
          y0 = mine[0].at.elements[13];
        const was = height(p, y0),
          is = was === null ? null : height(q, was);
        turned.makeRotationY((-place.turn * Math.PI) / 180);
        away.makeTranslation(-p.x, 0, -p.z);
        m.makeTranslation(q.x, is === null ? 0 : is - was, q.z).multiply(turned).multiply(away);
      } else if (place === null) m.makeScale(0, 0, 0);
      else m.identity();
      for (const piece of mine) {
        piece.now.multiplyMatrices(piece.by.copy(m), piece.at);
        put(piece);
      }
    }
    places = next;
    v3.rallyDrawn++; // their shadows too
    glow();
  }
  // a piece drawn where it is now, and the game's model that stands for it
  const ball = new THREE.Sphere();
  function put({ mesh, i, now, by }) {
    mesh.boundingSphere.union(ball.copy(mesh.geometry.boundingSphere).applyMatrix4(now));
    if (models()?.move(mesh, i, now, by)) return;
    mesh.setMatrixAt(i, now);
    mesh.instanceMatrix.needsUpdate = true;
  }
  // the game's models came, where the pieces were placed, or went
  function modelled() {
    for (const mesh of models()?.group.children || []) mesh.renderOrder = 4; // as the pieces'
    for (const k of places.keys()) (pieces.get(k) || []).forEach(put);
    glow();
  }

  // a place on the ground, by the height one of its item's pieces is at
  function standing(k, at) {
    const p = xz(at),
      near = pieces.get(k)[0].now.elements[13];
    p.y = height(p, near) ?? near;
    return p;
  }

  // --- the one picked: its pieces in a glow, a ring on the ground that points where it looks ---
  // both after the ground and before the pieces (renderOrder), leaving no depth: the pieces are drawn over them, so the
  // glow shows around each one, and the ring, never under the ground, behind them
  const marks = new THREE.Group();
  marks.visible = false;
  v3.scene.add(marks);
  const hull = new THREE.MeshBasicMaterial({ color: GLOW, side: THREE.DoubleSide, depthWrite: false, fog: false });
  const ring = new THREE.Mesh(ringShape(), new THREE.MeshBasicMaterial({ color: GLOW, side: THREE.DoubleSide, depthTest: false, depthWrite: false, fog: false }));
  ring.renderOrder = 2;
  ring.frustumCulled = false;
  ring.onBeforeRender = (_r, _s, camera) => {
    // the same size on the screen from far away
    const { at, turn, least } = ring.userData;
    const px = (2 * camera.position.distanceTo(at) * Math.tan((camera.fov * Math.PI) / 360)) / canvas.clientHeight;
    ring.matrixWorld.makeRotationY(turn).scale(new THREE.Vector3().setScalar(Math.max(least, RING * px))).setPosition(at);
  };
  const shown = () => (marks.visible = !!day && day.visible && !v3.drive.on);
  function glow() {
    wake();
    shown();
    marks.clear();
    if (!day) return;
    const size = new THREE.Vector3(),
      middle = new THREE.Vector3(),
      scale = new THREE.Vector3();
    let least = 0.8; // m
    // the game's model, or the simple shape's pieces
    const shapes = new Map();
    for (const { mesh, i, now } of picked.flatMap((k) => pieces.get(k))) {
      const p = models()?.placeOf(mesh, i);
      if (p) shapes.set(p, [p.levels[0].mesh.geometry, p.matrix]);
      else shapes.set(now, [mesh.geometry, now]);
    }
    for (const [geometry, now] of shapes.values()) {
      const box = geometry.boundingBox || (geometry.computeBoundingBox(), geometry.boundingBox);
      box.getSize(size);
      box.getCenter(middle);
      const o = new THREE.Mesh(geometry, hull);
      o.matrix.copy(now);
      scale.setFromMatrixScale(o.matrix);
      if (picked.length === 1) least = Math.max(least, 0.3 + Math.hypot(size.x * scale.x, size.z * scale.z) / 2);
      const grow = new THREE.Vector3(...["x", "y", "z"].map((a) => 1 + (2 * HULL) / Math.max(size[a] * scale[a], 0.02)));
      o.matrix.multiply(m.makeTranslation(middle.x, middle.y, middle.z)).scale(grow).multiply(m.makeTranslation(-middle.x, -middle.y, -middle.z));
      o.matrixAutoUpdate = false;
      o.renderOrder = 3;
      marks.add(o);
    }
    if (!frame || !picked.length) return;
    const at = standing(picked[0], frame.at);
    at.y += 0.05;
    ring.userData = { at, turn: (-frame.heading * Math.PI) / 180, least };
    marks.add(ring);
  }

  // --- the mouse ---
  function itemOf({ object, instanceId: n }) {
    const { places, shown, of } = object.userData;
    if (!places) return of[shown ? shown[n] : n];
    const [{ mesh, i }] = places[n].shapes; // a game's model
    return mesh.userData.of[i];
  }
  const there = (k) => k !== null && k !== undefined && places.get(k) !== null;
  // the item under the cursor, or the nearest within NEAR; null: none, or the ground is before it
  function itemAt(e) {
    const ray = rayAt(e);
    const seen = (d) => {
      const g = ground(ray);
      return !g || d < g.distance * 1.02 + 2;
    };
    const hit = ray.intersectObjects([...day.children, ...(models()?.group.children || [])], false).find((h) => there(itemOf(h)));
    if (hit) return seen(hit.distance) ? itemOf(hit) : null;
    const r = canvas.getBoundingClientRect();
    const x = e.clientX - r.left,
      y = e.clientY - r.top;
    const a = new THREE.Vector3(),
      b = new THREE.Vector3();
    let best = null,
      least = NEAR,
      far = 0;
    for (const [k, mine] of pieces) {
      if (!there(k)) continue;
      for (const { mesh, now } of mine) {
        const [p, q] = (mesh.userData.ends ||= longest(mesh.geometry));
        a.copy(p).applyMatrix4(now);
        b.copy(q).applyMatrix4(now);
        const d = a.distanceTo(v3.camera.position);
        a.project(v3.camera);
        b.project(v3.camera);
        if (a.z > 1 || b.z > 1) continue; // behind the camera
        for (const v of [a, b]) v.set(((v.x + 1) * r.width) / 2, ((1 - v.y) * r.height) / 2, 0);
        const ux = b.x - a.x,
          uy = b.y - a.y;
        const f = Math.max(0, Math.min(1, ((x - a.x) * ux + (y - a.y) * uy) / (ux * ux + uy * uy || 1)));
        const px = Math.hypot(x - a.x - f * ux, y - a.y - f * uy);
        if (px < least) [best, least, far] = [k, px, d];
      }
    }
    return best !== null && seen(far) ? best : null;
  }

  canvas.addEventListener(
    "pointerdown",
    (e) => {
      if (drag) return e.stopImmediatePropagation(); // another finger meanwhile
      down = { x: e.clientX, y: e.clientY, dragged: false };
      if (e.button !== 0 || e.ctrlKey || e.shiftKey || e.metaKey || !picked.length || !on()) return;
      const k = itemAt(e);
      if (k === null || !picked.includes(k)) return;
      const p = standing(k, page().grab(k)).project(v3.camera);
      const r = canvas.getBoundingClientRect();
      // from the cursor to where it stands: it does not jump under the cursor
      drag = { id: e.pointerId, dx: r.left + ((p.x + 1) * r.width) / 2 - e.clientX, dy: r.top + ((1 - p.y) * r.height) / 2 - e.clientY };
      canvas.setPointerCapture(e.pointerId); // off the canvas too
      e.stopImmediatePropagation(); // the view stays
    },
    { capture: true } // before the view's own (viewer3d.js wirePivot, the orbit's)
  );
  let asked = null; // once a frame: the mouse sends more
  canvas.addEventListener("pointermove", (e) => {
    if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) > SLACK) down.dragged = true;
    if (e.buttons && !drag) return;
    if (!asked) requestAnimationFrame(moved);
    asked = { clientX: e.clientX, clientY: e.clientY };
  });
  function moved() {
    const e = asked;
    asked = null;
    if (!e) return; // dropped meanwhile
    if (!drag) return hover(e);
    if (!down.dragged) return;
    canvas.style.cursor = "grabbing";
    const hit = ground(rayAt({ clientX: e.clientX + drag.dx, clientY: e.clientY + drag.dy }));
    if (hit) page().drag(lonlat(hit.point)); // over the sky: it stays
  }
  function hover(e) {
    const k = on() ? itemAt(e) : null;
    canvas.style.cursor = k === null ? "" : picked.includes(k) ? "grab" : "pointer";
    canvas.title = k === null ? "" : page().name(k);
  }
  const end = (keep) => {
    if (!drag) return;
    if (asked && keep) moved(); // the last one, not drawn yet
    asked = drag = null;
    canvas.style.cursor = "";
    if (down.dragged) page().drop(keep);
  };
  canvas.addEventListener("pointerup", (e) => drag && e.pointerId === drag.id && end(true));
  // cancelled, or the button's release went to another window
  canvas.addEventListener("lostpointercapture", (e) => drag && e.pointerId === drag.id && end(false));
  addEventListener(
    "keydown",
    (e) => {
      if (e.key !== "Escape" || !drag) return;
      e.stopImmediatePropagation(); // back where it was, still picked
      down.dragged = true; // the button's release picks nothing
      end(false);
    },
    { capture: true }
  );
  canvas.addEventListener("click", (e) => {
    if (on() && down && !down.dragged) page().pick(itemAt(e));
  });

  return {
    // the pieces there now (null: none), as made from rs
    drawn(group, rs) {
      day = group;
      pieces = new Map();
      places = new Map();
      picked = []; // by the numbers of those before (page().drawn says it again)
      if (group) {
        group.userData.rs = rs;
        for (const mesh of group.children) {
          mesh.renderOrder = 4; // over their glow
          mesh.userData.of.forEach((k, i) => {
            if (k === null) return;
            const at = new THREE.Matrix4().fromArray(mesh.userData.at, 16 * i);
            if (!pieces.has(k)) pieces.set(k, []);
            pieces.get(k).push({ mesh, i, at, now: at.clone(), by: new THREE.Matrix4() });
          });
        }
      }
      glow();
      if (page()) page().drawn(group ? rs.objects : null);
    },
    arrange,
    modelled,
    shown, // the pieces came or went (the legend's box, driving)
  };
}

// the two ends of a shape's longest side, through its middle
function longest(geometry) {
  const box = geometry.boundingBox || (geometry.computeBoundingBox(), geometry.boundingBox);
  const size = box.getSize(new THREE.Vector3()),
    middle = box.getCenter(new THREE.Vector3());
  const side = ["x", "y", "z"].reduce((a, b) => (size[b] > size[a] ? b : a));
  return [box.min, box.max].map((p) => {
    const end = middle.clone();
    end[side] = p[side];
    return end;
  });
}

// a ring of radius 1 on the ground with a nose to the north
function ringShape() {
  const outer = new THREE.Shape(),
    nose = 0.32; // radians to either side
  outer.moveTo(0, 1.55);
  outer.lineTo(Math.sin(nose), Math.cos(nose));
  outer.absarc(0, 0, 1, Math.PI / 2 - nose, Math.PI / 2 + nose - 2 * Math.PI, true);
  outer.closePath();
  const hole = new THREE.Path();
  hole.absarc(0, 0, 0.84, 0, 2 * Math.PI, false);
  outer.holes.push(hole);
  return new THREE.ShapeGeometry(outer, 32).rotateX(-Math.PI / 2);
}
