// Terrain: Roundabouts ([roundabouts] in the stage file; process/roundabouts.py finds them, export/roundabouts.py
// draws them). The stage's roundabouts on the map: their ring, the islands before them and the marks and kerbs the build
// paints and places. Found from the OSM roads while the stage file has none (the build finds the same); the first
// change writes them all into the stage file, where they stay as edited:
// - a roundabout: drag its centre to move it, the handle on its edge to change its radius (its outer edge); its width
//   and direction in the panel; Add a roundabout, then click where its centre goes;
// - an island: drag a corner (nose, entry, exit), the middle of a side (both its corners together) or the island's middle
//   (the whole of it); kerbed or painted, and how far its hatching runs before the nose, in the panel; Add an island,
//   then click where its nose goes.
// Each change goes into the stage file at once; Ctrl+Z undoes (terrain.undoLast); Build (5) uses them. terrain.render
// calls roundabouts.render, terrain.none / leave roundabouts.clear. Uses app.js's globals (api, el, $, state, map, ...).
"use strict";

const roundabouts = {
  label: null, // the stage shown
  data: null, // roundabouts_view() of it
  sel: null, // the roundabout picked (its index in data.items)
  layer: L.layerGroup(),
  adding: null, // "ring" or "island": the next click on the map places one
};

const RB = { ring: "#ff9800", dark: "#e65100", kerb: "#ffcc80", paint: "#ffffff", island: "#ffb74d" };
const RB_CORNERS = {
  nose: "Nose: the island's point away from the ring",
  entry: "Entry corner: at the ring, on the side of the lane coming in",
  exit: "Exit corner: at the ring, on the side of the lane going out",
};
const RB_SIDES = [
  ["nose", "entry", "the side along the lane coming in"],
  ["entry", "exit", "the side facing the ring"],
  ["exit", "nose", "the side along the lane going out"],
];
const M_PER_DEG = 111320;

// --- small geometry, points as the stage file has them ([lon, lat]) ---
const rbLL = (p) => L.latLng(p[1], p[0]);
const rbPt = (latlng) => [Math.round(latlng.lng * 1e7) / 1e7, Math.round(latlng.lat * 1e7) / 1e7];
// p moved e metres east and n metres north
function rbMove(p, e, n) {
  return [p[0] + e / (M_PER_DEG * Math.cos((p[1] * Math.PI) / 180)), p[1] + n / M_PER_DEG];
}
// q - p in metres (east, north)
function rbDelta(p, q) {
  return [(q[0] - p[0]) * M_PER_DEG * Math.cos((p[1] * Math.PI) / 180), (q[1] - p[1]) * M_PER_DEG];
}
const rbClone = (x) => JSON.parse(JSON.stringify(x));

roundabouts.render = function (o) {
  if (!o) return roundabouts.clear();
  if (!map.hasLayer(roundabouts.layer)) roundabouts.layer.addTo(map);
  if (roundabouts.label !== o.label) {
    roundabouts.cancelAdd();
    roundabouts.label = o.label;
    roundabouts.data = null;
    roundabouts.sel = null;
    roundabouts.load(o);
  }
  roundabouts.draw();
};

roundabouts.clear = function () {
  roundabouts.cancelAdd();
  roundabouts.layer.clearLayers();
  map.removeLayer(roundabouts.layer);
  roundabouts.label = null;
  roundabouts.data = null;
  roundabouts.sel = null;
};

roundabouts.load = async function (o) {
  if (!terrain.look || !terrain.look.file) return; // no stage file yet: draw() says so
  try {
    const d = await api("roundabouts_view", o.label);
    if (roundabouts.label !== o.label) return;
    roundabouts.data = d;
  } catch (e) {
    if (roundabouts.label === o.label) roundabouts.data = { error: e.message, items: [] };
  }
  roundabouts.draw();
};

// --- edits: each one into the stage file at once, what was there before kept on the Terrain step's Ctrl+Z ---
roundabouts.save = async function (change, what) {
  const o = state.stage;
  const d = roundabouts.data;
  if (!o || !d) return;
  const before = "items" in change ? { items: d.source === "stage file" ? rbClone(d.items) : null } : { enabled: d.enabled };
  try {
    const nd = await api("set_roundabouts", o.label, change);
    (terrain.undo[o.label] = terrain.undo[o.label] || []).push({ roundabouts: before });
    if (roundabouts.label !== o.label) return;
    roundabouts.data = nd;
    if (roundabouts.sel !== null && roundabouts.sel >= (nd.items || []).length) roundabouts.sel = null;
    setStatus(`${shown(o)}: ${what} · saved in its stage file (Ctrl+Z undoes); Build (5) uses it`);
  } catch (e) {
    reportError(e.message);
  }
  roundabouts.draw(); // also a dragged handle back where it was when the change was refused
};

// change a copy of the roundabouts (fn(items)), then save it
roundabouts.edit = function (fn, what) {
  const items = rbClone(roundabouts.data.items || []);
  fn(items);
  roundabouts.save({ items }, what);
};

// Ctrl+Z (terrain.undoLast): what was there before an edit back into the stage file
roundabouts.restore = async function (o, change, stack, last) {
  try {
    const d = await api("set_roundabouts", o.label, change);
    if (roundabouts.label === o.label) {
      roundabouts.data = d;
      if (roundabouts.sel !== null && roundabouts.sel >= (d.items || []).length) roundabouts.sel = null;
      roundabouts.draw();
    }
    setStatus(`${shown(o)}: roundabouts undone · saved in its stage file`);
  } catch (e) {
    stack.push(last);
    reportError(e.message);
  }
};

// --- adding: the next click on the map places a roundabout (its centre) or an island (its nose) ---
roundabouts.startAdd = function (what) {
  roundabouts.cancelAdd();
  roundabouts.adding = what;
  map.getContainer().style.cursor = "crosshair";
  map.once("click", roundabouts.placeAt);
  setStatus(what === "ring" ? "Click where the new roundabout's centre goes (Esc cancels)" : "Click where the new island's nose goes, out on its arm (Esc cancels)");
  roundabouts.draw();
};

roundabouts.cancelAdd = function () {
  if (!roundabouts.adding) return;
  roundabouts.adding = null;
  map.off("click", roundabouts.placeAt);
  map.getContainer().style.cursor = "";
};

roundabouts.placeAt = function (e) {
  const what = roundabouts.adding;
  roundabouts.cancelAdd();
  const d = roundabouts.data;
  if (!what || !d) return;
  const p = rbPt(e.latlng);
  if (what === "ring") {
    const k = (d.items || []).length;
    roundabouts.sel = k;
    roundabouts.edit((items) => items.push({ centre: p, radius_m: 15, width_m: 7.5, clockwise: !!d.left_hand, islands: [], openings: [] }), "Roundabout added");
    return;
  }
  const k = roundabouts.sel;
  roundabouts.edit((items) => items[k].islands.push(rbNewIsland(items[k], p)), "Island added");
};

// an island with its nose at p: its corners at the ring, either side of the line from the centre through p, the
// entry corner on the side of the lane coming in (the right of a driver coming in, where they drive on the right)
function rbNewIsland(r, p) {
  let [e, n] = rbDelta(r.centre, p);
  const dist = Math.hypot(e, n) || 1;
  const [ue, un] = [e / dist, n / dist];
  const reach = Math.max(dist, r.radius_m + 12);
  const nose = rbMove(r.centre, ue * reach, un * reach);
  const base = r.radius_m + 1.5;
  const side = r.clockwise ? -1 : 1; // the entry corner anticlockwise of the arm's axis on an anticlockwise ring
  const [pe, pn] = [-un * side, ue * side];
  return {
    nose: nose.map((x) => Math.round(x * 1e7) / 1e7),
    entry: rbMove(r.centre, ue * base + pe * 3, un * base + pn * 3).map((x) => Math.round(x * 1e7) / 1e7),
    exit: rbMove(r.centre, ue * base - pe * 3, un * base - pn * 3).map((x) => Math.round(x * 1e7) / 1e7),
    kind: "painted",
    hatch_m: 0,
  };
}

// --- the panel ---
roundabouts.pick = function (k, zoom = false) {
  roundabouts.cancelAdd();
  roundabouts.sel = k;
  roundabouts.draw();
  const r = k !== null && roundabouts.data.items[k];
  if (r && zoom) map.setView(rbLL(r.centre), Math.max(map.getZoom(), 18));
};

function rbNumber(value, min, max, step, title, onchange) {
  const i = el("input", { type: "number", min, max, step, value, title });
  i.onchange = () => i.checkValidity() && onchange(Number(i.value));
  return i;
}

roundabouts.draw = function () {
  const box = $("terrain-roundabouts");
  if (!box) return;
  roundabouts.drawMap();
  const d = roundabouts.data;
  if (!terrain.look || !terrain.look.file) {
    box.replaceChildren(el("p", { className: "muted small", textContent: "No stage file yet: fetch the stage first (1 · Route)." }));
    return;
  }
  if (!d) {
    box.replaceChildren(el("div", { className: "muted small", textContent: "finding the roundabouts…" }));
    return;
  }
  const rows = [];
  const on = el("input", { type: "checkbox", checked: d.enabled !== false, disabled: !!d.error && !d.items.length });
  on.onchange = () => roundabouts.save({ enabled: on.checked }, on.checked ? "Roundabouts drawn" : "Roundabouts not drawn");
  rows.push(
    el(
      "div",
      { className: "row tight", title: "The build paints the roundabouts' marks (ring lines, islands, give-way lines), raises their islands and draws the game's kerb round them; off: the road as the route's own lines have it" },
      el("label", {}, on, " Mark the roundabouts and their islands")
    )
  );
  if (d.error) rows.push(el("div", { className: "warning small", textContent: d.error }));
  const items = d.items || [];
  rows.push(
    el("div", {
      className: "muted small",
      textContent:
        d.source === "stage file"
          ? `${items.length} in the stage file, as edited here.`
          : `${items.length} found from the OSM roads (the build finds the same). Any change keeps them in the stage file.`,
    })
  );
  const list = el("ol", { className: "list rb-list" });
  items.forEach((r, k) => {
    const info = (d.info || [])[k];
    const isl = r.islands.length;
    const li = el(
      "li",
      { className: roundabouts.sel === k ? "sel" : "", title: "Show it on the map and edit it" },
      el("span", { className: "km", textContent: info ? km(info.route_m / 1000) : `#${k + 1}` }),
      el("span", { textContent: `${Math.round(2 * r.radius_m)} m across · ${isl} island${isl === 1 ? "" : "s"}${r.clockwise ? " · clockwise" : ""}` })
    );
    li.onclick = () => roundabouts.pick(k, true);
    list.append(li);
  });
  if (items.length) rows.push(list);
  const k = roundabouts.sel;
  const r = k !== null ? items[k] : null;
  if (r) rows.push(...roundabouts.editor(r, k));
  const add = el("button", { type: "button", textContent: roundabouts.adding === "ring" ? "Click on the map…" : "Add a roundabout", title: "Then click where its centre goes" });
  add.onclick = () => (roundabouts.adding === "ring" ? (roundabouts.cancelAdd(), roundabouts.draw()) : roundabouts.startAdd("ring"));
  const buttons = [add];
  if (d.source === "stage file") {
    const again = el("button", { type: "button", textContent: "Find again", title: "Drop the roundabouts kept in the stage file (with your changes): the build finds them from the OSM roads again" });
    again.onclick = () => confirm("Drop the roundabouts kept in the stage file, with your changes? The build finds them from the OSM roads again. Ctrl+Z brings them back.") && roundabouts.save({ items: null }, "Roundabouts found again");
    buttons.push(again);
  }
  rows.push(el("div", { className: "row tight" }, ...buttons));
  rows.push(
    el("p", {
      className: "muted small",
      textContent:
        "Pick one, then drag its centre to move it and the handle on its edge to change its size; on an island, drag a corner, the middle of a side (moves that side) or its middle (moves it whole). Ctrl+Z undoes. Build (5) uses them. The ring is road all round and each arm a few metres out (grey), and the stage's limit goes round them: a spin there is not off the stage.",
    })
  );
  box.replaceChildren(...rows);
};

// the picked roundabout's settings and its islands
roundabouts.editor = function (r, k) {
  const rows = [el("div", { className: "rb-head", textContent: `Roundabout ${k + 1}` })];
  const radius = rbNumber(r.radius_m, r.width_m + 1, 80, 0.1, "Its outer edge's radius (the edge of the road round it)", (v) =>
    roundabouts.edit((items) => (items[k].radius_m = v), "Roundabout resized")
  );
  const width = rbNumber(r.width_m, 4, Math.min(20, r.radius_m - 1), 0.1, "The ring's road width (from 8.5 m it gets a lane line)", (v) =>
    roundabouts.edit((items) => (items[k].width_m = v), "Ring width changed")
  );
  rows.push(el("div", { className: "row tight" }, el("span", { className: "adv-label", textContent: "Radius" }), radius, " m · width ", width, " m"));
  const cw = el("input", { type: "checkbox", checked: r.clockwise });
  cw.onchange = () => roundabouts.edit((items) => (items[k].clockwise = cw.checked), "Direction changed");
  rows.push(el("div", { className: "row tight", title: "Traffic goes round clockwise (where they drive on the left): the give-way lines on the other side of each arm" }, el("label", {}, cw, " Clockwise")));
  r.islands.forEach((isl, j) => {
    const kind = el("select", { title: "Kerbed: raised, the game's kerb round it, its lines in front; painted: hatched on the road" });
    kind.append(el("option", { value: "kerb", textContent: "Kerbed" }), el("option", { value: "painted", textContent: "Painted" }));
    kind.value = isl.kind;
    kind.onchange = () => roundabouts.edit((items) => (items[k].islands[j].kind = kind.value), "Island changed");
    const hatch = rbNumber(isl.hatch_m, 0, 40, 0.1, "A kerbed island's hatching: it runs this far before its nose (m)", (v) =>
      roundabouts.edit((items) => (items[k].islands[j].hatch_m = v), "Island's hatching changed")
    );
    hatch.disabled = isl.kind !== "kerb";
    // its curve: blank follows its road (the direction found at its nose), else m its axis bulges (+ left looking out)
    const bend = el("input", { type: "number", min: -20, max: 20, step: 0.1, value: isl.bend_m ?? "", placeholder: "auto", className: "rb-bend",
      title: "The island's curve: how far (m) its axis bulges to the left looking out from the ring (negative: right); blank: it follows its road" });
    bend.onchange = () => {
      if (!bend.checkValidity()) return;
      const v = bend.value === "" ? null : Number(bend.value);
      roundabouts.edit((items) => (v === null ? delete items[k].islands[j].bend_m : (items[k].islands[j].bend_m = v)), "Island's curve changed");
    };
    const del = el("button", { type: "button", textContent: "✕", title: "Remove this island" });
    del.onclick = () => roundabouts.edit((items) => items[k].islands.splice(j, 1), "Island removed");
    // two lines: the panel is too narrow for one
    rows.push(el("div", { className: "row tight rb-island" }, el("span", { className: "adv-label", textContent: `Island ${j + 1}` }), kind, del));
    rows.push(el("div", { className: "row tight rb-island" }, el("span", { className: "adv-label" }), "hatch ", hatch, " m · curve ", bend, " m"));
  });
  const addIsland = el("button", { type: "button", textContent: roundabouts.adding === "island" ? "Click on the map…" : "Add an island", title: "Then click where its nose goes, out on its arm" });
  addIsland.onclick = () => (roundabouts.adding === "island" ? (roundabouts.cancelAdd(), roundabouts.draw()) : roundabouts.startAdd("island"));
  const del = el("button", { type: "button", textContent: "Remove the roundabout", title: "No marks here: the route's own lines go through" });
  del.onclick = () => {
    if (!confirm(`Remove roundabout ${k + 1} and its ${r.islands.length} island(s)? Ctrl+Z brings it back.`)) return;
    roundabouts.sel = null;
    roundabouts.edit((items) => items.splice(k, 1), "Roundabout removed");
  };
  rows.push(el("div", { className: "row tight" }, addIsland, del));
  return rows;
};

// --- the map ---
function rbHandle(latlng, cls, size, title) {
  return L.marker(latlng, {
    draggable: true,
    keyboard: false,
    title,
    icon: L.divIcon({ className: `rb-handle ${cls}`, html: "<span></span>", iconSize: [size, size] }),
  });
}

roundabouts.drawMap = function () {
  const g = roundabouts.layer;
  g.clearLayers();
  const d = roundabouts.data;
  if (!d || !d.items || terrain.show === "3d") return;
  const dim = d.enabled === false;
  // what the build paints and the kerbs it places (as the stage file has them now)
  if (d.design) {
    // the arms' road the build adds (the ring is road all round too), under the marks
    for (const p of d.design.road || []) L.polygon(p, { stroke: false, fillColor: "#78909c", fillOpacity: dim ? 0.2 : 0.45, interactive: false }).addTo(g);
    for (const p of d.design.paint) L.polygon(p, { color: "#546e7a", weight: 0.5, opacity: 0.7, fillColor: RB.paint, fillOpacity: dim ? 0.35 : 0.95, interactive: false }).addTo(g);
    for (const p of d.design.kerbs) L.polyline(p, { color: RB.kerb, weight: 2, opacity: dim ? 0.4 : 1, interactive: false }).addTo(g);
  }
  d.items.forEach((r, k) => {
    const picked = roundabouts.sel === k;
    const c = rbLL(r.centre);
    const outer = L.circle(c, { radius: r.radius_m, color: RB.ring, weight: picked ? 2 : 1, dashArray: "6 4", fill: false, interactive: false }).addTo(g);
    const inner = L.circle(c, { radius: r.radius_m - r.width_m, color: RB.ring, weight: 1, fillColor: "#66bb6a", fillOpacity: 0.25, interactive: false }).addTo(g);
    const tris = r.islands.map((isl) =>
      L.polygon([rbLL(isl.nose), rbLL(isl.entry), rbLL(isl.exit)], { color: RB.island, weight: picked ? 2 : 1, dashArray: "4 3", fillOpacity: 0.08, interactive: false }).addTo(g)
    );
    // the centre: click to pick it, drag to move the ring (its islands stay on their arms)
    const centre = rbHandle(c, "centre", 16, `Roundabout ${k + 1}: click to edit it, drag to move it`).addTo(g);
    centre.on("click", () => roundabouts.pick(k));
    centre.on("drag", () => {
      outer.setLatLng(centre.getLatLng());
      inner.setLatLng(centre.getLatLng());
    });
    centre.on("dragend", () => {
      roundabouts.sel = k;
      const p = rbPt(centre.getLatLng());
      roundabouts.edit((items) => (items[k].centre = p), "Roundabout moved");
    });
    if (!picked) return;
    // its size: a handle on the outer edge (east of the centre), dragged anywhere: the radius its distance
    const rh = rbHandle(rbLL(rbMove(r.centre, r.radius_m, 0)), "radius", 12, "Drag to change its size (the radius of its outer edge)").addTo(g);
    const radiusAt = () => Math.min(80, Math.max(r.width_m + 1, map.distance(c, rh.getLatLng())));
    rh.on("drag", () => {
      outer.setRadius(radiusAt());
      inner.setRadius(radiusAt() - r.width_m);
    });
    rh.on("dragend", () => {
      const v = Math.round(radiusAt() * 2) / 2;
      roundabouts.edit((items) => (items[k].radius_m = v), "Roundabout resized");
    });
    // each island: its corners, the middle of each side, its middle
    r.islands.forEach((isl, j) => roundabouts.islandHandles(g, k, j, isl, tris[j]));
  });
};

roundabouts.islandHandles = function (g, k, j, isl, tri) {
  const pts = { nose: isl.nose.slice(), entry: isl.entry.slice(), exit: isl.exit.slice() };
  const corners = {};
  const sides = [];
  const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const centroid = () => [(pts.nose[0] + pts.entry[0] + pts.exit[0]) / 3, (pts.nose[1] + pts.entry[1] + pts.exit[1]) / 3];
  const refresh = (skip) => {
    tri.setLatLngs([rbLL(pts.nose), rbLL(pts.entry), rbLL(pts.exit)]);
    for (const [name, m] of Object.entries(corners)) if (m !== skip) m.setLatLng(rbLL(pts[name]));
    sides.forEach(([a, b, m]) => m !== skip && m.setLatLng(rbLL(mid(pts[a], pts[b]))));
    if (body !== skip) body.setLatLng(rbLL(centroid()));
  };
  const commit = (what) =>
    roundabouts.edit((items) => {
      const it = items[k].islands[j];
      for (const name of Object.keys(pts)) it[name] = pts[name].map((x) => Math.round(x * 1e7) / 1e7);
    }, what);
  // dragging moves the points named by the drag's offset from where it started
  const dragging = (m, names, what) => {
    let start = null;
    let from = null;
    m.on("dragstart", () => {
      start = rbPt(m.getLatLng());
      from = Object.fromEntries(names.map((n) => [n, pts[n].slice()]));
    });
    m.on("drag", () => {
      const now = rbPt(m.getLatLng());
      for (const n of names) pts[n] = [from[n][0] + now[0] - start[0], from[n][1] + now[1] - start[1]];
      refresh(m);
    });
    m.on("dragend", () => commit(what));
  };
  for (const name of Object.keys(RB_CORNERS)) {
    corners[name] = rbHandle(rbLL(pts[name]), `corner ${name}`, 12, `Island ${j + 1} · ${RB_CORNERS[name]}: drag to move it`).addTo(g);
    dragging(corners[name], [name], "Island's corner moved");
  }
  for (const [a, b, what] of RB_SIDES) {
    const m = rbHandle(rbLL(mid(pts[a], pts[b])), "side", 10, `Island ${j + 1} · ${what}: drag to move this side`).addTo(g);
    sides.push([a, b, m]);
    dragging(m, [a, b], "Island's side moved");
  }
  const body = rbHandle(rbLL(centroid()), "body", 12, `Island ${j + 1}: drag to move it whole`).addTo(g);
  dragging(body, ["nose", "entry", "exit"], "Island moved");
};

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && roundabouts.adding) {
    roundabouts.cancelAdd();
    roundabouts.draw();
    setStatus("");
  }
});
