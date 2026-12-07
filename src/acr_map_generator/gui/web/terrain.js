// Terrain: per stage the road's game material and what the build puts beside the road (guardrails, ditches, retaining
// walls). Generate places them by the rules on the LiDAR terrain (export/roadside.py) and writes where they go into
// the stage file ([roadside] runs); on the map they are then moved (drag an end along the road), added (a kind's Add,
// then two clicks along the road, on its side) or removed (right-click). Every change is written into the stage file
// at once; Ctrl+Z undoes. The build uses them as they are. Uses app.js's globals (map, state, api, el, ...).
"use strict";

const ROADSIDE = {
  guardrail: { name: "Guardrail", plural: "Guardrails", color: "#cfd8dc", casing: "#37474f", key: "guardrails" },
  ditch: { name: "Ditch", plural: "Ditches", color: "#29b6f6", casing: "#01579b", key: "ditches" },
  wall: { name: "Wall", plural: "Walls", color: "#bcaaa4", casing: "#4e342e", key: "walls" },
};

const terrain = {
  layer: L.layerGroup(),
  saved: [], // the Route step's overlays, hidden while this step shows
  view: null, // roadside_view() of the selected stage
  look: null, // looks() row of the selected stage
  roadLooks: {}, // core.stage.ROAD_LOOKS: look -> {surface: [builder style, text]}
  roadAuto: {}, // the builder's own road per surface
  undo: {}, // stage label -> earlier runs (Ctrl+Z)
  adding: null, // {kind, first: {i, side}, marker}: placing a new run
  show: "", // under the roadside: "" the map, "terrain" the LiDAR terrain shaded, "3d" the last build in 3D
  on3d: false, // the 3D view is up (this step's)
};

terrain.enter = function () {
  for (const id of ["tools-view", "tools-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "none";
  }
  $("route-views").hidden = true;
  state.routeStale = true;
  const step1 = [layers.route, layers.overview, layers.marks, layers.osm, layers.drawn, layers.side, ...Object.values(lidarLayers), highlight, lineLayer, measure.layer];
  terrain.saved = step1.filter((g) => map.hasLayer(g));
  terrain.saved.forEach((g) => map.removeLayer(g));
  terrain.layer.addTo(map);
  for (const id of ["stage-box", "location-edit", "toml-panel"]) $(id).hidden = true;
  $("legend").hidden = true;
  $("terrain-box").hidden = false;
  map.invalidateSize();
  if (state.stage) terrain.select(state.stage, true);
  else terrain.none();
};

terrain.leave = function () {
  terrain.cancelAdd(true);
  for (const id of ["tools-view", "tools-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "";
  }
  map.closePopup();
  map.removeLayer(terrain.layer);
  terrain.saved.forEach((g) => g.addTo(map));
  terrain.saved = [];
  terrain.clearShow();
  $("terrain-views").hidden = true;
  $("terrain-box").hidden = true;
  $("route-views").hidden = false;
};

// --- the view under the roadside (the switch over the map): the map, the LiDAR terrain shaded, or the last build in
// 3D; each once the stage has what it is made from (Fetch; the 3D: Build) ---
const TERRAIN_VIEW_NEEDS = { terrain: "corridor", "3d": "stage_ir" };
terrain.canShow = function (k) {
  const f = state.stage && state.fetch[state.stage.label];
  return !k || !!(f && (f.have || []).includes(TERRAIN_VIEW_NEEDS[k]));
};
terrain.setShow = function (k) {
  terrain.show = k;
  terrain.applyShow();
};
// the chosen view for the selected stage (the map when it has no such view yet)
terrain.applyShow = function () {
  const o = state.stage;
  for (const b of document.querySelectorAll("#terrain-views button")) {
    const k = b.dataset.tview;
    const ok = terrain.canShow(k);
    b.disabled = !ok;
    b.title = b.title.replace(/ \((?:Fetch|Build) first\)$/, "") + (ok ? "" : k === "3d" ? " (Build first)" : " (Fetch first)");
  }
  const k = o && terrain.canShow(terrain.show) ? terrain.show : "";
  for (const b of document.querySelectorAll("#terrain-views button")) b.classList.toggle("on", b.dataset.tview === k);
  if (k === "terrain") {
    lidarLayers.terrain.addTo(map);
    fillLidar("terrain");
  } else map.removeLayer(lidarLayers.terrain);
  if (k === "3d") terrain.cancelAdd(true); // adding is on the map
  if (k === "3d" || terrain.on3d) set3d(k === "3d");
  terrain.on3d = k === "3d";
  const built = terrain.view && terrain.view.built;
  for (const b of document.querySelectorAll("#terrain-add button")) b.disabled = !built || k === "3d";
};
// back to the map alone (leaving the step, or no stage chosen); the choice stays for the next stage
terrain.clearShow = function () {
  map.removeLayer(lidarLayers.terrain);
  if (terrain.on3d) set3d(false);
  terrain.on3d = false;
};
for (const b of document.querySelectorAll("#terrain-views button")) b.onclick = () => terrain.setShow(b.dataset.tview);

// no stage chosen: every stage's line, each one a click away
terrain.none = function (keepView = true) {
  terrain.cancelAdd(true);
  terrain.view = null;
  terrain.look = null;
  terrain.layer.clearLayers();
  terrain.clearShow();
  $("terrain-views").hidden = true;
  $("terrain-title").textContent = "Terrain";
  $("terrain-meta").replaceChildren(el("div", { className: "muted", textContent: "Pick a stage in the list or on the map." }));
  $("terrain-controls").hidden = true;
  const shownStages = state.outlines.filter((o) => state.visible.has(o.label) && o.trace && o.trace.length > 1);
  for (const o of shownStages) {
    L.polyline(o.trace.map(ll), { color: stageColor(o), weight: 4, opacity: 0.9 })
      .bindTooltip(`${shown(o)} · ${km(o.length_km)}`, { sticky: true })
      .on("click", () => selectStage(o))
      .addTo(terrain.layer);
  }
  const all = shownStages.flatMap((o) => o.trace.map(ll));
  if (!keepView && all.length > 1) map.fitBounds(L.latLngBounds(all).pad(0.08));
};

terrain.select = async function (o, keepView = false) {
  terrain.cancelAdd(true);
  state.stage = o;
  markSelected();
  $("terrain-title").textContent = shown(o);
  $("terrain-meta").replaceChildren(el("div", { className: "muted", textContent: "reading the stage…" }));
  let looks, v;
  try {
    looks = await api("looks");
    v = looks.stages[o.label] && looks.stages[o.label].file ? await api("roadside_view", o.label) : null;
  } catch (e) {
    if (state.stage === o) $("terrain-meta").replaceChildren(el("div", { className: "warning small", textContent: e.message }));
    return;
  }
  if (state.stage !== o || state.stepNo !== STEP.terrain) return;
  terrain.look = looks.stages[o.label];
  terrain.roadLooks = looks.road_looks;
  terrain.roadAuto = looks.road_auto || {};
  terrain.view = v;
  terrain.render(!keepView);
  $("terrain-views").hidden = false;
  terrain.applyShow();
};

// the panel and the map from terrain.view / terrain.look
terrain.render = function (fit = false) {
  const o = state.stage;
  const v = terrain.view;
  const look = terrain.look;
  $("terrain-controls").hidden = false;
  terrain.renderRoad(look);
  for (const b of document.querySelectorAll("#terrain-kinds input")) b.checked = !!look[b.dataset.kind];
  const built = v && v.built;
  const meta = [];
  if (!look.file) meta.push(el("div", { className: "muted", textContent: "No stage file yet: the road and the kinds are kept until Fetch writes it; then Generate places them." }));
  else if (!built) meta.push(el("div", { className: "muted", textContent: "Fetch the stage first (Route): they go along its centre line measured on the LiDAR terrain." }));
  else if (v.runs === null) meta.push(el("div", { className: "muted", textContent: "Not placed yet: Generate places them by the rules here, to see and change them. Without it the build places them by the same rules." }));
  $("terrain-meta").replaceChildren(...meta);
  $("terrain-generate").disabled = !built;
  for (const b of document.querySelectorAll("#terrain-add button")) b.disabled = !built || terrain.show === "3d";
  $("terrain-rules").hidden = !(v && v.runs);
  terrain.renderList();
  terrain.draw();
  if (fit) {
    const pts = built ? v.line.lat.map((la, i) => [la, v.line.lon[i]]) : o.trace.map(ll);
    if (pts.length > 1) map.fitBounds(L.latLngBounds(pts).pad(0.08));
  }
};

terrain.renderRoad = function (look) {
  const sel = $("terrain-road");
  const surfaces = look.surfaces && look.surfaces.length ? look.surfaces : ["Tarmac", "Gravel", "Snow"];
  const auto = surfaces.map((x) => terrain.roadAuto[x]).filter(Boolean);
  sel.replaceChildren(el("option", { value: "auto", textContent: "the builder's default", title: auto.join("; ") }));
  const listed = new Set(["auto"]);
  for (const surface of surfaces) {
    const group = el("optgroup", { label: surface });
    for (const [value, by] of Object.entries(terrain.roadLooks)) {
      if (!by[surface] || listed.has(value)) continue; // one value: greece is Elatia's asphalt and Loutraki's gravel
      listed.add(value);
      group.append(el("option", { value, textContent: by[surface][1] }));
    }
    if (group.children.length) sel.append(group);
  }
  if (!listed.has(look.road_look)) sel.append(el("option", { value: look.road_look, textContent: `${look.road_look} (not this surface)` }));
  sel.value = look.road_look;
  sel.title = `The road's look in the game, one of the game's own stages' for the stage's surface (${surfaces.join(", ").toLowerCase()}); the same value as 6 · Install's Road look`;
};

// the runs listed by kind: count and length; a click shows the run, × removes it
terrain.renderList = function () {
  const list = $("terrain-list");
  list.replaceChildren();
  const v = terrain.view;
  if (!v || !v.runs) return;
  const runs = v.runs.filter((r) => r.from_m !== null);
  const tot = {};
  for (const r of runs) {
    const t = (tot[r.kind] = tot[r.kind] || { n: 0, m: 0 });
    t.n += 1;
    t.m += r.to_m - r.from_m;
  }
  $("terrain-meta").replaceChildren(
    el("div", {
      className: "muted",
      textContent: Object.keys(ROADSIDE)
        .map((k) => `${ROADSIDE[k].plural}: ${tot[k] ? `${tot[k].n} · ${Math.round(tot[k].m)} m` : "none"}${v.kinds[k] ? "" : " (off: not built)"}`)
        .join(" · "),
    })
  );
  for (const r of [...runs].sort((a, b) => a.from_m - b.from_m)) {
    const kind = ROADSIDE[r.kind];
    const del = el("button", { className: "icon", textContent: "×", title: "Remove it" });
    del.onclick = (e) => {
      e.stopPropagation();
      terrain.remove(r.i);
    };
    const li = el(
      "li",
      { title: "Show it on the map", className: v.kinds[r.kind] ? "" : "off" },
      el("span", { className: "swatch", style: `background:${kind.color};border-color:${kind.casing}` }),
      el("span", { className: "km", textContent: km(r.from_m / 1000) }),
      el("span", { textContent: `${kind.name}, ${r.side} · ${Math.round(r.to_m - r.from_m)} m` }),
      del
    );
    li.onclick = () => {
      const pts = terrain.offsetLine(r.kind, r.side, r.from_m, r.to_m);
      if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.6), { maxZoom: 18 });
    };
    list.append(li);
  }
};

// --- geometry along the built centre line ---
terrain.index = function (m) {
  const a = terrain.view.line.m;
  let lo = 0,
    hi = a.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (a[mid] < m) lo = mid + 1;
    else hi = mid;
  }
  return lo;
};
// the run's line beside the road: the centre line from a to b moved out to the road edge plus the kind's offset
terrain.offsetLine = function (kind, side, a, b) {
  const L_ = terrain.view.line;
  const off = terrain.view.offsets[kind];
  const sg = side === "left" ? 1 : -1;
  const i0 = terrain.index(a),
    i1 = Math.max(terrain.index(b), i0 + 1);
  const out = [];
  for (let i = i0; i <= Math.min(i1, L_.m.length - 1); i++) {
    const j0 = Math.max(i - 1, 0),
      j1 = Math.min(i + 1, L_.m.length - 1);
    const c = Math.cos((L_.lat[i] * Math.PI) / 180);
    const dx = (L_.lon[j1] - L_.lon[j0]) * c,
      dy = L_.lat[j1] - L_.lat[j0];
    const len = Math.hypot(dx, dy) || 1;
    const d = (sg * ((sg > 0 ? L_.left_m : L_.right_m)[i] + off)) / 111320; // degrees of latitude
    out.push([L_.lat[i] + (dx / len) * d, L_.lon[i] - ((dy / len) * d) / c]);
  }
  return out;
};
// the nearest centre-line point to a map point, and which side of the road it is on
terrain.at = function (latlng) {
  const L_ = terrain.view.line;
  const i = nearest(L_.lat.map((la, k) => [la, L_.lon[k]]), latlng);
  const j = Math.min(i + 1, L_.m.length - 1),
    h = j === i ? Math.max(i - 1, 0) : i;
  const c = Math.cos((L_.lat[i] * Math.PI) / 180);
  const dx = (L_.lon[j] - L_.lon[h]) * c,
    dy = L_.lat[j] - L_.lat[h];
  const px = (latlng.lng - L_.lon[i]) * c,
    py = latlng.lat - L_.lat[i];
  return { i, side: dx * py - dy * px > 0 ? "left" : "right" };
};
terrain.pointAt = (i) => [terrain.view.line.lon[i], terrain.view.line.lat[i]];

// --- the map ---
terrain.draw = function () {
  terrain.layer.clearLayers();
  const o = state.stage;
  const v = terrain.view;
  if (!v || !v.built) {
    if (o && o.trace) L.polyline(o.trace.map(ll), { color: stageColor(o), weight: 4, opacity: 0.9 }).addTo(terrain.layer);
    return;
  }
  const line = v.line.lat.map((la, i) => [la, v.line.lon[i]]);
  L.polyline(line, { color: stageColor(o), weight: 3, opacity: 0.8, interactive: false }).addTo(terrain.layer);
  for (const r of v.runs || []) {
    if (r.from_m === null || r.off_road) continue;
    const kind = ROADSIDE[r.kind];
    const on = v.kinds[r.kind];
    const pts = terrain.offsetLine(r.kind, r.side, r.from_m, r.to_m);
    const style = { opacity: on ? 1 : 0.45, dashArray: on ? null : "4 6" };
    L.polyline(pts, { color: kind.casing, weight: 7, ...style, interactive: false }).addTo(terrain.layer);
    const pl = L.polyline(pts, { color: kind.color, weight: 4, ...style })
      .bindTooltip(
        `${kind.name}, ${r.side} · ${km(r.from_m / 1000)} – ${km(r.to_m / 1000)} (${Math.round(r.to_m - r.from_m)} m)${on ? "" : " · off: not built"}<br><span class="muted">drag an end to move it · right-click to remove it</span>`,
        { sticky: true }
      )
      .addTo(terrain.layer);
    pl.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      terrain.remove(r.i);
    });
    for (const end of ["start", "end"]) {
      const p = end === "start" ? pts[0] : pts[pts.length - 1];
      const mk = L.marker(p, {
        draggable: true,
        icon: L.divIcon({ className: "roadside-end", html: `<span style="border-color:${kind.casing};background:${kind.color}"></span>`, iconSize: [12, 12] }),
        title: `Drag along the road to move this end of the ${kind.name.toLowerCase()}`,
      }).addTo(terrain.layer);
      mk.on("drag", () => {
        const { i } = terrain.at(mk.getLatLng());
        const m = v.line.m[i];
        const [a, b] = end === "start" ? [m, r.to_m] : [r.from_m, m];
        pl.setLatLngs(terrain.offsetLine(r.kind, r.side, Math.min(a, b), Math.max(a, b)));
      });
      mk.on("dragend", () => {
        const { i } = terrain.at(mk.getLatLng());
        terrain.change((runs) => {
          runs[r.i][end] = terrain.pointAt(i);
        }, `${kind.name} moved`);
      });
    }
  }
};

// --- edits: each one written into the stage file at once (set_roadside_runs), the runs before kept for Ctrl+Z ---
terrain.runs = () => (terrain.view.runs || []).map((r) => ({ kind: r.kind, side: r.side, start: r.start, end: r.end }));
terrain.save = async function (runs, what, before = terrain.view && terrain.view.runs ? terrain.runs() : null) {
  const o = state.stage;
  try {
    const v = await api("set_roadside_runs", o.label, runs);
    (terrain.undo[o.label] = terrain.undo[o.label] || []).push(before);
    if (state.stage !== o) return;
    terrain.view = v;
    terrain.render();
    setStatus(`${shown(o)}: ${what} · saved in its stage file (Ctrl+Z undoes); Build (5) uses it`);
  } catch (e) {
    reportError(e.message);
    terrain.draw(); // a dragged end back where it was
  }
};
terrain.change = function (fn, what) {
  const runs = terrain.runs();
  fn(runs);
  terrain.save(runs, what);
};
terrain.remove = function (i) {
  const r = terrain.view.runs[i];
  if (!confirm(`Remove this ${ROADSIDE[r.kind].name.toLowerCase()} (${r.side}, ${Math.round(r.to_m - r.from_m)} m)?`)) return;
  terrain.change((runs) => runs.splice(i, 1), `${ROADSIDE[r.kind].name} removed`);
};
terrain.undoLast = async function () {
  const o = state.stage;
  const stack = o && terrain.undo[o.label];
  if (!stack || !stack.length) return setStatus("Nothing to undo");
  const runs = stack.pop();
  try {
    terrain.view = await api("set_roadside_runs", o.label, runs);
    terrain.render();
    setStatus(`${shown(o)}: undone · saved in its stage file`);
  } catch (e) {
    stack.push(runs);
    reportError(e.message);
  }
};

terrain.generate = async function () {
  const o = state.stage;
  const v = terrain.view;
  if (v && v.runs && v.runs.length && !confirm(`Replace the ${v.runs.length} placed here (with your changes) by what the rules place now? Ctrl+Z brings them back.`)) return;
  const before = v && v.runs ? terrain.runs() : null;
  try {
    const nv = await api("roadside_generate", o.label);
    (terrain.undo[o.label] = terrain.undo[o.label] || []).push(before);
    if (state.stage !== o) return;
    terrain.view = nv;
    terrain.render();
    setStatus(`${shown(o)}: ${nv.runs.length} placed by the rules · saved in its stage file; Build (5) uses them`);
  } catch (e) {
    reportError(e.message);
  }
};

// back to the rules: the placed runs dropped, the build places them itself
terrain.useRules = function () {
  if (!confirm("Drop the placed ones (and your changes)? The build then places them by the rules. Ctrl+Z brings them back.")) return;
  terrain.save(null, "back to the rules");
};

// adding: the kind's button, then two clicks along the road (the first one's side of the road is the run's side)
terrain.startAdd = function (kind) {
  if (terrain.adding && terrain.adding.kind === kind) return terrain.cancelAdd();
  terrain.cancelAdd(true);
  terrain.adding = { kind, first: null, marker: null };
  for (const b of document.querySelectorAll("#terrain-add button")) b.classList.toggle("on", b.dataset.add === kind);
  map.getContainer().style.cursor = "crosshair";
  map.on("click", terrain.addClick);
  setStatus(`${ROADSIDE[kind].name}: click where it starts, on its side of the road, then where it ends · Esc cancels`);
};
terrain.addClick = function (e) {
  const a = terrain.adding;
  if (!a) return;
  const p = terrain.at(e.latlng);
  if (!a.first) {
    a.first = p;
    const v = terrain.view;
    a.marker = L.circleMarker([v.line.lat[p.i], v.line.lon[p.i]], { radius: 6, color: ROADSIDE[a.kind].casing, fillColor: ROADSIDE[a.kind].color, fillOpacity: 1 }).addTo(terrain.layer);
    setStatus(`${ROADSIDE[a.kind].name} on the ${p.side}: now click where it ends · Esc cancels`);
    return;
  }
  const [i0, i1] = [a.first.i, p.i].sort((x, y) => x - y);
  if (i0 === i1) return;
  const run = { kind: a.kind, side: a.first.side, start: terrain.pointAt(i0), end: terrain.pointAt(i1) };
  terrain.cancelAdd(true);
  terrain.change((runs) => runs.push(run), `${ROADSIDE[run.kind].name} added on the ${run.side}`);
};
terrain.cancelAdd = function (quiet = false) {
  const a = terrain.adding;
  if (!a) return;
  if (a.marker) terrain.layer.removeLayer(a.marker);
  terrain.adding = null;
  map.off("click", terrain.addClick);
  map.getContainer().style.cursor = "";
  for (const b of document.querySelectorAll("#terrain-add button")) b.classList.remove("on");
  if (!quiet) setStatus(`${ROADSIDE[a.kind].name}: not added`);
};

// --- the panel's controls: the road material and the kinds into the stage file at once (set_look) ---
// one change at a time, in the order made: two quick ticks each get the other's answer
let terrainLookQueue = Promise.resolve();
function terrainSetLook(change) {
  terrainLookQueue = terrainLookQueue.then(() => terrainSendLook(change));
  return terrainLookQueue;
}
async function terrainSendLook(change) {
  const o = state.stage;
  if (!o) return;
  try {
    const res = await api("set_look", o.label, change);
    terrain.look = res.stage;
    if (terrain.view && terrain.view.built) terrain.view = await api("roadside_view", o.label);
    terrain.render();
    setStatus(res.stage.file ? `${shown(o)}: saved in its stage file; Build (5) uses it` : `${shown(o)}: kept until the stage is fetched`);
  } catch (e) {
    reportError(e.message);
    terrain.render(); // the controls back as they are
  }
}
$("terrain-road").onchange = () => terrainSetLook({ road_look: $("terrain-road").value });
for (const b of document.querySelectorAll("#terrain-kinds input")) b.onchange = () => terrainSetLook({ [b.dataset.kind]: b.checked });
$("terrain-generate").onclick = () => terrain.generate();
$("terrain-rules").onclick = () => terrain.useRules();
for (const b of document.querySelectorAll("#terrain-add button")) b.onclick = () => terrain.startAdd(b.dataset.add);
