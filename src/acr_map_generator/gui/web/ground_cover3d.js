// The 3D view's grass, flowers and loose stones: the game's own meshes where the Stage IR has them (builds.ir_cover), around the
// camera only, as a stage has a hundred thousand of them and none is seen from afar.
import * as THREE from "three";
import { drawable, geometryOf, lookOf, materialOf, modelKey } from "./game_models3d.js";

const COVER_M = 130; // m from the camera
const CELL = 26; // m
const STEP_M = 8; // how far the camera goes before they are chosen again
const MOST = 12000; // of one mesh
const ROW = 11; // numbers for each: its mesh, x, y, z, its turn (a quaternion), its size along each axis

// the rows by the square of the ground they stand on
export function cellsOf(rows, offset = { x: 0, z: 0 }) {
  const cells = new Map();
  for (let i = 0; i < rows.length; i += ROW) {
    const key = `${Math.floor((rows[i + 1] + offset.x) / CELL)} ${Math.floor((rows[i + 3] + offset.z) / CELL)}`;
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push(i);
  }
  return cells;
}

// the squares within COVER_M of a point, the nearest first
export function around(cells, x, z) {
  const at = [Math.floor(x / CELL), Math.floor(z / CELL)],
    n = Math.ceil(COVER_M / CELL),
    out = [];
  for (let i = -n; i <= n; i++)
    for (let j = -n; j <= n; j++) {
      const found = cells.get(`${at[0] + i} ${at[1] + j}`);
      if (found) out.push([i * i + j * j, found]);
    }
  return out.sort((a, b) => a[0] - b[0]).map(([, rows]) => rows);
}

// covers: [{meshes: [{mesh, materials}], rows, offset}], one for each stage; as gameModels: {group, choose, dispose}
export function groundCover(models, pictures, covers, parent) {
  const group = new THREE.Group(),
    drawn = new Map(); // {modelKey: [mesh, ...]}: one for each of the model's sections' materials
  group.name = "scenery";
  parent.add(group);
  const total = new Map();
  for (const { meshes, rows } of covers)
    for (let i = 0; i < rows.length; i += ROW) {
      const key = modelKey(meshes[rows[i]]);
      total.set(key, (total.get(key) || 0) + 1);
    }
  for (const [key, count] of total) {
    const m = models.get(key),
      looks = m?.materials.map(lookOf);
    if (!m || m.sections.some((s) => !drawable(looks[s.material], pictures))) continue;
    const materials = looks.map((l) => materialOf(l, pictures, COVER_M));
    const mesh = new THREE.InstancedMesh(geometryOf(m), materials, Math.min(MOST, count));
    mesh.count = 0;
    mesh.receiveShadow = true;
    mesh.frustumCulled = false;
    mesh.raycast = () => {}; // a click goes to the ground under it
    group.add(mesh);
    drawn.set(key, mesh);
  }
  const placed = covers.map((c) => ({ ...c, cells: cellsOf(c.rows, c.offset), drawn: c.meshes.map((m) => drawn.get(modelKey(m))) }));
  let was = null,
    used = 0;
  const m = new THREE.Matrix4(),
    p = new THREE.Vector3(),
    q = new THREE.Quaternion(),
    k = new THREE.Vector3();
  return {
    group,
    drawn: drawn.size === total.size ? covers.length : 0,
    choose(camera, triangles) {
      const from = camera.getWorldPosition(new THREE.Vector3());
      if (was && was.triangles === triangles && was.from.distanceTo(from) < STEP_M) return used;
      was = { from, triangles };
      used = 0;
      for (const mesh of drawn.values()) mesh.count = 0;
      for (const { rows, offset, cells, drawn: meshes } of placed)
        for (const cell of around(cells, from.x, from.z))
          for (const i of cell) {
            const mesh = meshes[rows[i]];
            p.set(rows[i + 1] + offset.x, rows[i + 2] + offset.y, rows[i + 3] + offset.z);
            if (!mesh || mesh.count >= mesh.instanceMatrix.count || p.distanceTo(from) > COVER_M + STEP_M) continue;
            const cost = mesh.geometry.index.count / 3;
            if (used + cost > triangles) continue;
            used += cost;
            m.compose(p, q.set(rows[i + 4], rows[i + 5], rows[i + 6], rows[i + 7]), k.set(rows[i + 8], rows[i + 9], rows[i + 10]));
            mesh.setMatrixAt(mesh.count++, m);
          }
      for (const mesh of drawn.values()) {
        mesh.instanceMatrix.clearUpdateRanges();
        mesh.instanceMatrix.addUpdateRange(0, 16 * mesh.count);
        mesh.instanceMatrix.needsUpdate = mesh.count > 0;
      }
      return used;
    },
    dispose() {
      for (const mesh of drawn.values()) {
        mesh.geometry.dispose();
        for (const x of mesh.material) x.dispose();
        mesh.dispose();
      }
      for (const x of pictures.values()) x.dispose();
      group.removeFromParent();
    },
  };
}
