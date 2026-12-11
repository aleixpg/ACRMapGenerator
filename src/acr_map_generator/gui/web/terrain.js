// Terrain and Props: per stage the road's surfaces along the route, its look in the game per surface kind, and what the
// build puts beside the road (guardrails, stone parapets, ditches, retaining walls, rockfaces of the game's boulders).
// One editor for two steps, the same stage, map and draft: Terrain (2) has the ground's part (surfaces, painted lines,
// ground look, ditches, walls, rockfaces, trees and buildings), Props (3) what stands along the road (guardrails,
// parapets). Each edits its own roadside kinds; the other step's are drawn faintly on the map.
// - Surfaces: the stretches of the route's surface placemarks (the same as 1 · Route's): Detect suggests them from OSM,
//   then each stretch's surface is picked in the list and each change dragged along the road, added or removed on the
//   map. They are route edits (set_marks): Save keeps them, Build writes them into the stage file.
// - Road look: one per surface stretch, picked with its surface (a word on its placemark: "GravelHard wales").
// - Beside the road: a row per kind. Place by terrain puts that kind by the rules on the LiDAR terrain
//   (export/roadside.py), keeping clear of the other kinds on the map, and writes where they go ([roadside] runs);
//   on the map they are then moved (drag an end along the road), added (the map's Roadside tool of the kind, then two
//   clicks along the road, on its side) or removed (right-click; Clear: the whole kind). What is on the map is what the build makes.
//   An older stage file with kinds turned on and none placed is built by the rules: the panel says so and offers to
//   place them. A ditch clicked (list or map) shows its depth (by the terrain, or its own) and lining.
// - Trees and buildings (LiDAR): [scenery], found in the stage's classified point cloud and placed by the build;
//   turned on only where the data can place them (scenery().support); what the last build placed shows on the map
//   when asked (scenery_view).
// - Advanced settings: the rest of [roadside] and [road_lines] the app shows (core.stage.ADVANCED); Defaults takes
//   them out.
// Every change but the surfaces goes into the stage's Terrain draft (<stage>.terrain.~draft.toml, core.stage
// edit_terrain); the one Save (Ctrl+S), with the rest of the project, puts it into the stage file.
// Ctrl+Z undoes a surface or roadside edit. Uses the globals of app.js and the files loaded after it (map, state, api, el, ...).
"use strict";

const ROADSIDE = {
  guardrail: { name: "Guardrail", plural: "Guardrails", color: "#cfd8dc", casing: "#37474f", key: "guardrails" },
  ditch: { name: "Ditch", plural: "Ditches", color: "#29b6f6", casing: "#01579b", key: "ditches" },
  wall: { name: "Wall", plural: "Walls", color: "#bcaaa4", casing: "#4e342e", key: "walls" },
  parapet: { name: "Parapet", plural: "Parapets", color: "#ffe0b2", casing: "#e65100", key: "parapets" },
  rockface: { name: "Rockface", plural: "Rockfaces", color: "#8d6e63", casing: "#212121", key: "rockfaces" },
  // the game's pieces in a line, by hand only (export/roadside.py LINE_PROPS): no rule, no toggle
  wire_fence: { name: "Wire fence", plural: "Wire fences", color: "#81c784", casing: "#1b5e20" },
  wooden_fence: { name: "Wooden fence", plural: "Wooden fences", color: "#a1887f", casing: "#3e2723" },
  crowd_barrier: { name: "Crowd barrier", plural: "Crowd barriers", color: "#e0e0e0", casing: "#424242" },
};
// the panel's rows: the ground's kinds (Terrain), then what stands beside the road (Props)
const ROADSIDE_ORDER = ["ditch", "wall", "rockface", "guardrail", "parapet"];
const PART_KINDS = { terrain: ["ditch", "wall", "rockface"], props: ["guardrail", "parapet", "wire_fence", "wooden_fence", "crowd_barrier"] };
// Props' rally-day kinds (view.js PROP_SETS: Rally lines, Rally day), under their own heading in the panel
const RALLY_KINDS = PROP_SETS.filter((s) => s.id.startsWith("rally")).flatMap((s) => s.kinds);
// the kinds the rules can place (Place by terrain); the others are placed by hand only
const byRule = (kind) => ROADSIDE_ORDER.includes(kind);
// a ditch's lining: its colour on the map (the ditch's blue casing kept)
const DITCH_FINISH = { concrete: { name: "Concrete", color: "#b0bec5" }, gravel: { name: "Gravel", color: "#a1887f" }, earth: { name: "Earth", color: "#8d6e3f" } };

const terrain = {
  layer: L.layerGroup(),
  saved: [], // the Route step's overlays, hidden while this step shows
  view: null, // roadside_view() of the selected stage
  look: null, // looks() row of the selected stage
  roadLooks: {}, // core.stage.ROAD_LOOKS: look -> {surface: [builder style, text]}
  roadAuto: {}, // the builder's own road per surface
  preview: null, // preview() of the selected stage: its route and surface stretches
  undo: {}, // stage label -> [{runs} or {marks}]: what was there before each edit (Ctrl+Z)
  adding: null, // {kind, first: {i, side}, marker}: placing a new run
  cutting: false, // Add a change: the next click on the road starts a new surface
  show: "", // under the roadside: "" the map, "terrain" the LiDAR terrain shaded, "3d" the last build in 3D
  on3d: false, // the 3D view is up (this step's)
  picked: null, // the ditch whose depth and lining show (its index in the stage file's runs)
  hl: null, // the run picked in the list or on the map: drawn with a glow (its index in the stage file's runs)
  scenery: null, // scenery() of the selected stage: its [scenery] choices and whether its data can place them
  sceneryView: null, // scenery_view() of the selected stage: the trees and buildings its last build placed
  sceneryLayer: L.layerGroup(), // those on the map (Show on the map)
  sceneryOn: view.mapScenery === true, // the legend's trees and buildings box (kept, in Terrain, Props and Pacenotes)
  sceneryFor: null, // the stage whose scenery is loaded (Pacenotes loads it when it is another)
};

// which step's part shows: "terrain" or "props"; a kind of it is edited here, the others only drawn
terrain.part = () => (state.stepNo === STEP.props ? "props" : "terrain");
terrain.kindsHere = () => PART_KINDS[terrain.part()];
terrain.here = (kind) => terrain.kindsHere().includes(kind);
// the panel's part of the step: its sections, its advanced settings, its heading and Place all's words
terrain.showPart = function () {
  const part = terrain.part();
  for (const e of document.querySelectorAll("#terrain-box [data-part]")) e.hidden = e.dataset.part !== part;
  $("roadside-head").textContent = part === "props" ? "Along the road" : "Roadside";
  $("terrain-generate").title =
    part === "props"
      ? "Guardrails and parapets placed by the rules on the LiDAR terrain (guardrails where the ground falls away, on the outside of tight bends and on bridges; parapets above the sea), replacing those on the map; into the stage file on Save"
      : "Ditches, walls and rockfaces placed by the rules on the LiDAR terrain (ditches along cuts; walls at steep cuts, the game's boulders where they are bare rock), replacing those on the map; into the stage file on Save";
};
// Terrain <-> Props: the same stage and map, the other part
terrain.switchPart = function () {
  terrain.cancelAdd(true);
  terrain.picked = terrain.hl = null;
  terrain.showPart();
  if (!state.stage) terrain.none();
  else if (terrain.look) terrain.render();
  terrain.applyScenery();
};

// of the map's tools, Terrain keeps the line (L) and the road's edges (W): the roadside goes along them
const TERRAIN_HIDDEN_TOOLS = ["tools-view", "tool-edit", "tool-sideadd", "tool-zone"];
terrain.enter = function () {
  terrain.showPart();
  for (const id of TERRAIN_HIDDEN_TOOLS) {
    const b = document.getElementById(id);
    if (b) b.style.display = "none";
  }
  $("route-views").hidden = true;
  state.routeStale = true;
  const step1 = [layers.route, layers.overview, layers.marks, layers.osm, layers.drawn, layers.side, ...Object.values(lidarLayers), highlight];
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
  if (state.lineEdit) toggleLine(false);
  if (isOn(() => edgeEdit.on)) edgeEdit.toggle(false);
  if (measure.on) measure.finish();
  measure.clear(); // the distance measured here stays here
  for (const id of TERRAIN_HIDDEN_TOOLS) {
    const b = document.getElementById(id);
    if (b) b.style.display = "";
  }
  map.closePopup();
  map.removeLayer(terrain.layer);
  map.removeLayer(terrain.sceneryLayer);
  terrain.saved.forEach((g) => g.addTo(map));
  terrain.saved = [];
  terrain.clearShow();
  $("legend").hidden = true; // its side roads' box: each step draws its own legend
  $("terrain-views").hidden = true;
  $("terrain-box").hidden = true;
  $("route-views").hidden = false;
};

// the line edited here (L), as in Route; done, the stage's stretches and roadside are read again along the new line
terrain.lineEdit = function (on) {
  terrain.cancelAdd(true);
  const was = state.lineEdit;
  toggleLine(on);
  if (was && !state.lineEdit && state.stage) {
    state.preview = null; // read again along the line as edited
    state.routeStale = true;
    terrain.select(state.stage, true);
  }
};

// --- the view under the roadside (the switch over the map): the map, one of Route's LiDAR pictures (the terrain
// shaded, the canopy, the Stage IR, the road surface, the point cloud: LIDAR), or the last build in 3D; each once the
// stage has what it is made from (VIEW_NEEDS: Fetch; the surface, the Stage IR and 3D: Build) ---
terrain.canShow = function (k) {
  const f = state.stage && state.fetch[state.stage.label];
  return !k || !!(f && (f.have || []).includes(VIEW_NEEDS[k]));
};
terrain.setShow = function (k) {
  terrain.show = k;
  terrain.applyShow();
};
// the switch's buttons: each on once the selected stage has what it is made from (again when the fetch states come in)
terrain.markViews = function () {
  for (const b of document.querySelectorAll("#terrain-views button")) {
    const k = b.dataset.tview;
    const ok = terrain.canShow(k);
    b.disabled = !ok;
    b.title = b.title.replace(/ \((?:Fetch|Build) first\)$/, "") + (ok ? "" : VIEW_BUILT.includes(k) ? " (Build first)" : " (Fetch first)");
  }
};
// the chosen view for the selected stage (the map when it has no such view yet)
terrain.applyShow = function () {
  const o = state.stage;
  terrain.markViews();
  const k = o && terrain.canShow(terrain.show) ? terrain.show : "";
  for (const b of document.querySelectorAll("#terrain-views button")) b.classList.toggle("on", b.dataset.tview === k);
  for (const kind of Object.keys(LIDAR)) {
    if (kind !== k) map.removeLayer(lidarLayers[kind]);
    else {
      lidarLayers[kind].addTo(map);
      fillLidar(kind); // the selected stage's (another stage chosen: its own)
    }
  }
  if (k === "3d") terrain.cancelAdd(true); // adding is on the map
  if (k === "3d" || terrain.on3d) set3d(k === "3d");
  terrain.on3d = k === "3d";
  const built = terrain.view && terrain.view.built;
  terrain.addButtons().forEach((b) => b.classList.toggle("disabled", !built || k === "3d"));
};
// back to the map alone (leaving the step, or no stage chosen); the choice stays for the next stage
terrain.clearShow = function () {
  for (const g of Object.values(lidarLayers)) map.removeLayer(g);
  if (terrain.on3d) set3d(false);
  terrain.on3d = false;
};
for (const b of document.querySelectorAll("#terrain-views button")) b.onclick = () => terrain.setShow(b.dataset.tview);

// no stage chosen: every stage's line, each one a click away
terrain.none = function (keepView = true) {
  terrain.cancelAdd(true);
  terrain.view = null;
  terrain.look = null;
  terrain.preview = null;
  $("legend").hidden = true; // the side roads' box is a stage's
  terrain.scenery = null;
  terrain.sceneryView = null;
  terrain.layer.clearLayers();
  terrain.drawScenery();
  terrain.clearShow();
  $("terrain-views").hidden = true;
  $("terrain-title").textContent = terrain.part() === "props" ? "Props" : "Terrain";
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
  stageProfile(o); // the elevation graph under the map, as in Route
  terrain.cancelAdd(true);
  terrain.picked = terrain.hl = null;
  state.stage = o;
  markSelected();
  $("terrain-title").textContent = shown(o);
  $("terrain-meta").replaceChildren(el("div", { className: "muted", textContent: "reading the stage…" }));
  let looks, v;
  try {
    looks = await api("looks");
    const row = looks.stages[o.label];
    v = row && row.file && !row.error ? await api("roadside_view", o.label) : null; // a file that does not read: its error shown
  } catch (e) {
    if (state.stage === o) $("terrain-meta").replaceChildren(el("div", { className: "warning small", textContent: e.message }));
    return;
  }
  if (state.stage !== o || !onTerrainStep()) return;
  terrain.look = looks.stages[o.label];
  terrain.roadLooks = looks.road_looks;
  terrain.roadAuto = looks.road_auto || {};
  terrain.view = v;
  // the surfaces: Route's preview when it is this stage's, else read now (the first time matches it to OSM roads)
  terrain.preview = state.preview && state.preview.label === o.label ? state.preview : null;
  terrain.loadScenery(o); // its own calls: the rest does not wait for them
  terrain.render(!keepView);
  $("terrain-views").hidden = false;
  terrain.applyShow();
  if (!terrain.preview) await terrain.loadPreview(o);
};

terrain.loadPreview = async function (o) {
  $("terrain-surf-source").textContent = "reading the route's surfaces… (the first time downloads the OSM roads: up to a minute)";
  try {
    const p = await api("preview", o.label, state.opts);
    state.matched[o.label] = p.route;
    if (state.stage !== o) return;
    state.preview = p; // Route's too: the same stage, the same options
    terrain.preview = p;
  } catch (e) {
    if (state.stage === o) $("terrain-surf-source").textContent = e.message;
    return;
  }
  if (onTerrainStep()) terrain.render();
};

// the panel and the map from terrain.view / terrain.look
terrain.render = function (fit = false) {
  const o = state.stage;
  const v = terrain.view;
  const look = terrain.look;
  $("terrain-controls").hidden = false;
  terrain.renderSurfaces();
  for (const b of document.querySelectorAll("#terrain-paint input")) b.checked = !!look[b.dataset.kind];
  terrain.renderAdvanced(look);
  const built = v && v.built;
  const meta = [];
  if (look.error) meta.push(el("div", { className: "warning small", textContent: `The stage file does not read: ${look.error}` }));
  else if (!look.file) meta.push(el("div", { className: "muted", textContent: "No stage file yet: the road is kept until Fetch writes it; then Place by terrain places what goes beside it." }));
  else if (!built) meta.push(el("div", { className: "muted", textContent: "Fetch the stage first (Route): they go along its centre line measured on the LiDAR terrain." }));
  else if (v.runs === null && terrain.byRules().length) {
    // an older stage file: kinds turned on, none placed: the build places them by the rules, not shown on the map
    const now = el("button", { textContent: "Place them now", title: "Put them on the map as the build would place them, to see and change them" });
    now.onclick = () => terrain.generate(terrain.byRules());
    const names = terrain.byRules().map((k) => ROADSIDE[k].plural.toLowerCase()).join(", ");
    meta.push(el("div", { className: "warning small" }, `Not on the map: the build places ${names} by the rules. `, now));
  }
  $("terrain-meta").replaceChildren(...meta);
  $("terrain-generate").disabled = !built;
  terrain.renderRows();
  terrain.addButtons().forEach((b) => b.classList.toggle("disabled", !built || terrain.show === "3d"));
  terrain.renderList();
  terrain.renderDitch();
  terrain.renderScenery();
  nativeGround.render(o); // Ground look (native_ground.js)
  terrain.draw();
  if (fit) {
    const pts = built ? v.line.lat.map((la, i) => [la, v.line.lon[i]]) : (o.trace || []).map(ll);
    if (pts.length > 1) map.fitBounds(L.latLngBounds(pts).pad(0.08));
  }
};

// --- the road's surfaces: the stretches of the route's surface placemarks (preview().surfaces) ---
terrain.categoryOf = (name) => {
  const s = state.info && state.info.surfaces.find((x) => x.name === name);
  return s ? s.category : "Gravel";
};
// [{km, to_km, surface}] along the route, from its start
terrain.stretches = function () {
  const p = terrain.preview;
  if (!p) return [];
  const cuts = [
    { km: 0, surface: p.surfaces.start, look: p.surfaces.start_look || null },
    ...p.surfaces.changes.map((c) => ({ km: c.km, surface: c.surface, look: c.look || null })),
  ];
  return cuts.map((c, i) => ({ ...c, to_km: i + 1 < cuts.length ? cuts[i + 1].km : p.route_km }));
};
// the surface kinds of the stretches, longest first: [{kind, km}]
terrain.kinds = function () {
  const by = {};
  for (const s of terrain.stretches()) {
    const k = terrain.categoryOf(s.surface);
    by[k] = (by[k] || 0) + Math.max(0, s.to_km - s.km);
  }
  return Object.entries(by)
    .map(([kind, km]) => ({ kind, km }))
    .sort((a, b) => b.km - a.km);
};
terrain.surfacePick = function (value) {
  const sel = el("select", { title: "Drives as: this stretch's surface, the physics (its grip, sound and co-driver call in the game)" });
  // the road's surfaces first (the stock stages' roads, which take a look); the others apart: kerbs, rock, grass, deep
  // snow, ice, for short stretches, untested or not for a road (docs/stage-format.md)
  const all = (state.info && state.info.surfaces) || [];
  const road = all.filter((s) => s.looks && s.looks.length);
  const other = all.filter((s) => !(s.looks && s.looks.length));
  const group = (label, list) => el("optgroup", { label }, ...list.map((s) => el("option", { value: s.name, textContent: s.name, title: s.category })));
  sel.append(group("Road", road), group("Other: short stretches, not a road's", other));
  sel.value = value;
  return sel;
};
// a stretch's look: one of the game's stages of its surface's kind (core/surfaces.py looks_for), or its kind's own;
// none for a surface that is not a road's (Concrete, Rock, ...)
terrain.lookPick = function (surface, value) {
  const info = state.info || {};
  const s = (info.surfaces || []).find((x) => x.name === surface);
  const looks = (s && s.looks) || [];
  const kind = s ? s.category : "";
  const own = (info.road_auto || {})[kind];
  const sel = el("select", {
    title: looks.length
      ? `This stretch's look: which of the game's stages its road is drawn like (how it drives is its surface's). The ${kind.toLowerCase()}'s own: ${own || "the builder's"}`
      : `${surface} is not a road's surface: drawn like the road around it`,
  });
  // the option shows what the look is like, not only its name ("Alsace dark · the darkest, newer, ..."); Auto the
  // kind's own by name ("Auto (Monte Carlo)")
  const text = (k) => info.road_looks[k][kind][1];
  const auto = looks.length ? (own ? `Auto (${own.split(",")[0]})` : "Auto") : "—";
  sel.append(el("option", { value: "", textContent: auto, title: own ? `${kind}'s own: ${own}` : "" }));
  for (const k of looks) sel.append(el("option", { value: k, textContent: text(k).replace(": ", " · "), title: text(k) }));
  sel.value = looks.includes(value) ? value : "";
  sel.disabled = !looks.length;
  if (looks.length) sel.title = `${sel.value ? text(sel.value) : `Auto: the ${kind.toLowerCase()}'s own, ${own || "the builder's"}`}
${sel.title}`;
  return sel;
};
terrain.stretchName = (s) => [s.surface, s.look].filter(Boolean).join(" ");
terrain.renderSurfaces = function () {
  const p = terrain.preview;
  const list = $("terrain-surf-list");
  const can = !!p && !p.errors.length;
  $("terrain-surf-detect").disabled = !can;
  $("terrain-surf-add").disabled = !can;
  if (!p) {
    list.replaceChildren();
    return;
  }
  const from = {
    placemarks: "From the route's surface placemarks.",
    "--surface": "One surface for the whole stage: Detect suggests the stretches from OSM.",
    OSM: "From OSM's surface tags (no surface placemarks yet): what the build uses now. Any change here turns them into placemarks.",
  };
  $("terrain-surf-source").textContent = p.errors.length ? p.errors.map((e) => e.text).join(" · ") : from[p.surfaces.source] || p.surfaces.source;
  const st = terrain.stretches();
  // the columns' heads: the surface is the physics (how the stretch drives), the look only how it is drawn
  // the × column's place, kept where there is no ×, so every row's menus are as wide
  const gap = () => el("button", { className: "icon", textContent: "×", disabled: true, style: "visibility:hidden" });
  const head = el(
    "li",
    { className: "head" },
    el("span", { className: "swatch", style: "visibility:hidden" }),
    el("span", { className: "km", textContent: "0.00–0.00 km", style: "visibility:hidden" }),
    el("span", { className: "col", textContent: "Drives as (physics)", title: "The surface: grip, sound and the co-driver's call in the game" }),
    el("span", { className: "col", textContent: "Looks like", title: "Which of the game's stages the road is drawn like; it does not change how it drives" }),
    gap(),
  );
  list.replaceChildren(
    head,
    ...st.map((s, i) => {
      const pick = terrain.surfacePick(s.surface);
      pick.onclick = (e) => e.stopPropagation();
      const lookOf = (surface) => (terrain.lookPick(surface, s.look).value || null); // kept when the new surface takes it
      pick.onchange = () =>
        terrain.setStretches(st.map((x, j) => (j === i ? { ...x, surface: pick.value, look: lookOf(pick.value) } : x)), `${km(s.km)}: ${pick.value}`);
      const lookSel = terrain.lookPick(s.surface, s.look);
      lookSel.onclick = (e) => e.stopPropagation();
      lookSel.onchange = () =>
        terrain.setStretches(st.map((x, j) => (j === i ? { ...x, look: lookSel.value || null } : x)), `${km(s.km)}: ${lookSel.value || "its kind's own look"}`);
      const items = [
        el("span", { className: "swatch", style: `background:${surfaceColor(s.surface)}` }),
        el("span", { className: "km", textContent: `${s.km.toFixed(2)}–${s.to_km.toFixed(2)} km` }),
        pick,
        lookSel,
      ];
      if (i) {
        const del = el("button", { className: "icon", textContent: "×", title: "Remove this change: the stretch before goes on" });
        del.onclick = (e) => {
          e.stopPropagation();
          terrain.setStretches(st.filter((_, j) => j !== i), `the change at ${km(s.km)} removed`);
        };
        items.push(del);
      } else {
        // the first stretch is the surface at the line start ([route] surface, look), not a change: it cannot go, only
        // change (a disabled button shows no title, so the span carries it)
        const first = gap();
        first.style.visibility = "";
        const why = "The road's first stretch: its surface and look at the line start, not a change. It cannot be removed; pick another surface or look instead";
        items.push(el("span", { title: why, onclick: (e) => e.stopPropagation() }, first));
      }
      const li = el("li", { title: `${terrain.stretchName(s)}, ${Math.round((s.to_km - s.km) * 1000)} m: click to see it on the map` }, ...items);
      li.onclick = () => {
        const pts = terrain.routeBetween(s.km, s.to_km);
        if (pts.length > 1) map.fitBounds(L.latLngBounds(pts).pad(0.15));
      };
      return li;
    })
  );
};

// --- along the route (preview().route, its km as the marks') ---
terrain.cum = function () {
  const p = terrain.preview;
  if (!terrain._cum || terrain._cum.route !== p.route) terrain._cum = { route: p.route, km: cumulativeKm(p.route) };
  return terrain._cum.km;
};
terrain.routeBetween = function (a, b) {
  const p = terrain.preview;
  const cum = terrain.cum();
  const pts = [ll(terrain.pointAtKm(a))];
  p.route.forEach((c, i) => {
    if (cum[i] > a && cum[i] < b) pts.push(ll(c));
  });
  pts.push(ll(terrain.pointAtKm(b)));
  return pts;
};
// [lon, lat] at km along the route
terrain.pointAtKm = function (k) {
  const r = terrain.preview.route;
  const cum = terrain.cum();
  if (k <= 0) return r[0];
  for (let i = 1; i < r.length; i++) {
    if (cum[i] >= k) {
      const t = (k - cum[i - 1]) / (cum[i] - cum[i - 1] || 1);
      return [r[i - 1][0] + t * (r[i][0] - r[i - 1][0]), r[i - 1][1] + t * (r[i][1] - r[i - 1][1])];
    }
  }
  return r[r.length - 1];
};
// km along the route of the nearest point to a map point
terrain.kmAt = function (latlng) {
  const r = terrain.preview.route;
  const cum = terrain.cum();
  const c = Math.cos((latlng.lat * Math.PI) / 180);
  let best = Infinity,
    at = 0;
  for (let i = 1; i < r.length; i++) {
    const ax = r[i - 1][0] * c,
      ay = r[i - 1][1],
      bx = r[i][0] * c,
      by = r[i][1];
    const px = latlng.lng * c,
      py = latlng.lat;
    const dx = bx - ax,
      dy = by - ay;
    const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1)));
    const d = Math.hypot(ax + t * dx - px, ay + t * dy - py);
    if (d < best) {
      best = d;
      at = cum[i - 1] + t * (cum[i] - cum[i - 1]);
    }
  }
  return at;
};

// --- surface edits: the stretches become the stage's surface placemarks (set_marks, as 1 · Route's), Ctrl+Z undoes ---
// stretches: [{km, surface}], the first from the route's start. A placemark with a surface and nothing else is
// replaced; one that is also a timing point (start GravelHard) keeps its timing and loses the surface.
terrain.setStretches = async function (stretches, what) {
  const o = state.stage;
  const p = terrain.preview;
  if (!o || !p) return;
  // no change to the same surface and look
  const st = [...stretches]
    .sort((a, b) => a.km - b.km)
    .filter((s, i, a) => !i || terrain.stretchName(s) !== terrain.stretchName(a[i - 1]));
  const before = o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon }));
  const ms = [];
  for (const m of o.marks) {
    if (m.surface && !m.timing) continue;
    ms.push({ name: m.surface ? markName(m.timing) : m.name, lat: m.lat, lon: m.lon });
  }
  st.forEach((s, i) => {
    const [lon, lat] = i ? terrain.pointAtKm(s.km) : p.route[0];
    ms.push({ name: markName(terrain.stretchName(s)), lon: +lon.toFixed(7), lat: +lat.toFixed(7) });
  });
  await terrain.commitMarks(o, ms, before, what);
};
terrain.commitMarks = async function (o, ms, before, what) {
  try {
    await api("set_marks", o.label, ms);
    if (before) (terrain.undo[o.label] = terrain.undo[o.label] || []).push({ marks: before });
    await refreshOutline(o);
    state.routeStale = true; // 1 · Route reads them again
    const p = await api("preview", o.label, state.opts);
    state.matched[o.label] = p.route;
    if (state.stage !== o) return;
    state.preview = terrain.preview = p;
    terrain.render();
    setStatus(`${shown(o)}: ${what} · a route edit: Save keeps it, Build (6) writes it into the stage file (Ctrl+Z undoes)`);
  } catch (e) {
    reportError(e.message);
    terrain.render(); // a dragged change back where it was
  }
};
terrain.detect = function () {
  const p = terrain.preview;
  if (!p) return;
  const osm = [{ km: 0, surface: p.osm_surfaces.start }, ...p.osm_surfaces.changes.map((c) => ({ km: c.km, surface: c.surface }))];
  if (p.surfaces.source === "placemarks" && !confirm(`Replace the stage's surface stretches by what OSM's tags suggest (${osm.length} stretch${osm.length > 1 ? "es" : ""})? Ctrl+Z brings them back.`)) return;
  terrain.setStretches(osm, `${osm.length} surface stretch${osm.length > 1 ? "es" : ""} from OSM: check them on the aerial imagery (B) and change any here`);
};
// Add a change: a click on the road starts a new stretch there, of the other kind (tarmac after gravel, gravel after
// the rest); its surface is then picked in the list
terrain.startCut = function () {
  if (terrain.cutting) return terrain.cancelCut();
  terrain.cancelAdd(true);
  terrain.cutting = true;
  $("terrain-surf-add").classList.add("on");
  map.getContainer().style.cursor = "crosshair";
  map.on("click", terrain.cutClick);
  setStatus("Click on the road where the new surface starts · Esc cancels");
};
terrain.cutClick = function (e) {
  const p = terrain.preview;
  const k = terrain.kmAt(e.latlng);
  terrain.cancelCut(true);
  if (k < 0.01 || k > p.route_km - 0.01) return setStatus("Not on the road between its ends: no change added");
  const st = terrain.stretches();
  const here = st.find((s) => k >= s.km && k < s.to_km) || st[st.length - 1];
  const surface = terrain.categoryOf(here.surface) === "Tarmac" ? "GravelHard" : "TarmacSmooth";
  terrain.setStretches([...st, { km: k, surface }], `${surface} from ${km(k)} (pick its surface in the list)`);
};
terrain.cancelCut = function (quiet = false) {
  if (!terrain.cutting) return;
  terrain.cutting = false;
  $("terrain-surf-add").classList.remove("on");
  map.off("click", terrain.cutClick);
  map.getContainer().style.cursor = "";
  if (!quiet) setStatus("No change added");
};
// the stretches on the map, under the roadside: the route in each one's colour, each change a handle to drag along
// the road (right-click removes it)
terrain.drawSurfaces = function () {
  const p = terrain.preview;
  if (!p) return;
  const st = terrain.stretches();
  for (const s of st) {
    L.polyline(terrain.routeBetween(s.km, s.to_km), { color: surfaceColor(s.surface), weight: 9, opacity: 0.55 })
      .bindTooltip(`${terrain.stretchName(s)} · ${km(s.km)} – ${km(s.to_km)} (${Math.round((s.to_km - s.km) * 1000)} m)`, { sticky: true })
      .addTo(terrain.layer);
  }
  st.forEach((s, i) => {
    if (!i || terrain.part() !== "terrain") return; // the changes are moved in Terrain
    const mk = L.marker(ll(terrain.pointAtKm(s.km)), {
      draggable: true,
      icon: L.divIcon({ className: "surface-cut", html: `<span style="background:${surfaceColor(s.surface)}"></span>`, iconSize: [14, 14] }),
      title: `${terrain.stretchName(st[i - 1])} → ${terrain.stretchName(s)} at ${km(s.km)}: drag along the road to move it, right-click to remove it`,
      zIndexOffset: 500,
    }).addTo(terrain.layer);
    mk.on("dragend", () => {
      const k = terrain.kmAt(mk.getLatLng());
      const lo = st[i - 1].km + 0.01,
        hi = (i + 1 < st.length ? st[i + 1].km : p.route_km) - 0.01;
      if (k < lo || k > hi) {
        setStatus("A change moves between its neighbours only: drag it less far, or remove it");
        return terrain.draw();
      }
      terrain.setStretches(st.map((x, j) => (j === i ? { ...x, km: k } : x)), `${s.surface} now from ${km(k)}`);
    });
    mk.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      terrain.setStretches(st.filter((_, j) => j !== i), `the change at ${km(s.km)} removed`);
    });
  });
};

// the map's Roadside tools (view.js), one per kind, with a picture of it on the mouse over
terrain.addButtons = () => [...document.querySelectorAll(".map-tools a[data-add]")];
// Drawn to one scale, 1 m = 20 px: the road's top at y 58 (its edge at x 72, the ground beyond from y 62), and a
// person 1.75 m tall standing on the road beside it (PERSON). Ditches, walls, parapets, guardrails and rockfaces in
// cross-section (the road on the left); the line props seen from the road, beyond the verge.
const ROAD = '<path class="r" d="M0 58h72v4H0z"/>';
const FLAT = '<path class="g" d="M0 62h160v28H0z"/>';
const PERSON = (x) =>
  `<g class="p"><circle cx="${x}" cy="26.5" r="3.4"/><rect x="${x - 4.5}" y="31" width="9" height="13" rx="3"/>` +
  `<rect x="${x - 6.6}" y="32" width="2.3" height="12" rx="1.1"/><rect x="${x + 4.3}" y="32" width="2.3" height="12" rx="1.1"/>` +
  `<rect x="${x - 4}" y="43" width="3.5" height="15" rx="1.2"/><rect x="${x + 0.5}" y="43" width="3.5" height="15" rx="1.2"/></g>` +
  `<text class="pl" x="${x}" y="20" text-anchor="middle">1.75 m</text>`;
const posts = (x0, x1, step, top, w, cls) => {
  let d = "";
  for (let x = x0; x <= x1 + 0.1; x += step) d += `M${x - w / 2} ${top}h${w}v${62 - top}h${-w}z`;
  return `<path class="${cls}" d="${d}"/>`;
};
const ROADSIDE_PICTURE = {
  guardrail: ["A steel guardrail on posts, beyond the edge where the ground falls away (and on tight bends, bridges)",
    '<path class="g" d="M0 62h86l46 26h28v2H0z"/>' + ROAD + '<path class="k" d="M81 47v19"/><path class="m" d="M75 47h5v6h-5z"/>'],
  ditch: ["A ditch along the edge where the ground rises beside the road (a cut), concrete or gravel lined, or dug in the earth",
    '<path class="g" d="M0 62h74l8 10h6l8-10 16-3 48-25v56H0z"/>' + ROAD + '<path class="w" d="M76 64.5l6 7.5h6l6-7.5-2 0-5 5.5h-4l-5-5.5z"/>'],
  wall: ["A retaining wall at the foot of a steep cut",
    '<path class="g" d="M0 62h160v28H0zM92 22l68-14v54H92z"/>' + ROAD +
    '<path class="s" d="M82 22h10v40H82z"/><path class="k" d="M82 32h10M82 42h10M82 52h10M87 22v10M85 32v10M89 42v10M87 52v10"/>'],
  parapet: ["A low stone parapet instead of a guardrail where the road runs above the sea",
    '<path class="g" d="M0 62h86l16 26H0z"/>' + ROAD + '<path class="s" d="M74 50h10v12H74z"/><path class="k" d="M74 56h10M79 50v6"/>' +
    '<path class="sea" d="M102 80c10-4 20 4 30 0s20 4 28 0v10h-58z"/>'],
  rockface: ["The game's boulders at the foot of a steep cut of bare rock",
    FLAT + '<path class="rock" d="M108 62l8-36 18-12 26-4v52z"/>' + ROAD + '<path class="b" d="M78 62l3-10 9-3 7 5 2 8zM96 62l5-14 10 2 4 12z"/>'],
  wire_fence: ["The game's wire fence: hexagonal netting on dark green posts, 1.7 m high, beyond the verge",
    FLAT + ROAD + '<svg x="86" y="29" width="74" height="33"><path class="n" d="' + // a nested svg clips the mesh
    Array.from({ length: 19 }, (_, i) => `M${(i - 6) * 6} 33l33 -33M${i * 6} 33l-33 -33`).join("") +
    'M0 0h74"/></svg>' + posts(86, 160, 40, 29, 1.6, "fp")],
  wooden_fence: ["The game's wooden fence: two rough log rails on posts, 1.2 m high, beyond the verge",
    FLAT + ROAD + '<path class="wood" d="M86 41.5l74 -1.5v3l-74 1.5zM86 51.5l74 -1v3l-74 1z"/>' + posts(88, 160, 60, 38, 3, "wood")],
  crowd_barrier: ["The service park's metal crowd barrier, 1.1 m high, beyond the verge: for the rally day",
    FLAT + ROAD + '<path class="bar" d="' +
    [86, 128].map((x) => `M${x} 61v-19q0-2 2-2h36q2 0 2 2v19M${x} 59h40` +
      Array.from({ length: 13 }, (_, i) => `M${x + 3 + i * 3} 42v17`).join("") + `M${x - 3} 62h6M${x + 37} 62h6`).join("") + '"/>'],
};
for (const b of terrain.addButtons().filter((x) => !x.dataset.set)) {
  const kind = b.dataset.add;
  const [text, art] = ROADSIDE_PICTURE[kind];
  const card = el("span", { className: "tool-card" });
  card.innerHTML = `<b>${ROADSIDE[kind].name}</b><svg viewBox="0 0 160 90">${art}${PERSON(40)}</svg><span>${text}. Click where it starts, on its side of the road, then where it ends.</span>`;
  b.append(card);
}

// the same picture beside a row's icon in the panel, on the mouse over: fixed, as the panel clips what leaves it
terrain.rowCard = el("div", { className: "tool-card roadside-card", hidden: true });
document.body.append(terrain.rowCard);
terrain.showRowCard = function (kind, at) {
  const [text, art] = ROADSIDE_PICTURE[kind];
  const card = terrain.rowCard;
  card.innerHTML = `<b>${ROADSIDE[kind].plural}</b><svg viewBox="0 0 160 90">${art}${PERSON(40)}</svg><span>${text}.</span>`;
  card.hidden = false;
  const r = at.getBoundingClientRect();
  card.style.left = `${r.right + 10}px`;
  card.style.top = `${Math.max(6, Math.min(r.top - 6, innerHeight - card.offsetHeight - 6))}px`;
};

// --- Props' split buttons (view.js PROP_SETS): the button places the kind used last (kept from session to session),
// ▾ opens the set's picker: its kinds (the recent ones first), each with its picture on the mouse over ---
const PROP_LAST = "acrmg.props.last.";
const PROP_RECENT = "acrmg.props.recent.";
const PROP_SEARCH_FROM = 9; // a search field once a set has this many kinds
const toolIcon = (kind) => `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${ICONS[kind]}</svg>`;
const stored = (key, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
};
// the button shows (and places) this kind
terrain.setKind = function (set, kind) {
  const b = document.getElementById(`tool-set-${set.id}`);
  if (!b) return;
  b.dataset.add = kind;
  b.title = `${set.name}: ${ROADSIDE[kind].name} · ▾ the others`;
  b.innerHTML = `${toolIcon(kind)}<span class="caret" title="${set.name}: pick another">▾</span>`;
};
for (const set of PROP_SETS.filter((s) => s.kinds.length)) {
  const last = stored(PROP_LAST + set.id, null);
  terrain.setKind(set, set.kinds.includes(last) ? last : set.kinds[0]);
  const b = document.getElementById(`tool-set-${set.id}`);
  b.addEventListener("mouseenter", () => terrain.picker.hidden && terrain.showRowCard(b.dataset.add, b));
  b.addEventListener("mouseleave", () => (terrain.rowCard.hidden = true));
}
terrain.picker = el("div", { className: "prop-picker", hidden: true });
document.body.append(terrain.picker);
terrain.closePicker = function () {
  terrain.picker.hidden = true;
  terrain.rowCard.hidden = true;
  document.removeEventListener("mousedown", terrain.pickerAway, true);
};
terrain.pickerAway = (e) => {
  if (!terrain.picker.contains(e.target) && !e.target.closest(".caret")) terrain.closePicker();
};
// a kind picked: the set's button shows it, it goes to the recent ones, and placing it starts
terrain.pickKind = function (set, kind) {
  terrain.closePicker();
  terrain.setKind(set, kind);
  localStorage.setItem(PROP_LAST + set.id, JSON.stringify(kind));
  localStorage.setItem(PROP_RECENT + set.id, JSON.stringify([kind, ...stored(PROP_RECENT + set.id, []).filter((k) => k !== kind)].slice(0, 6)));
  terrain.startAdd(kind);
};
terrain.openPicker = function (set, at) {
  const p = terrain.picker;
  if (!p.hidden) return terrain.closePicker();
  terrain.rowCard.hidden = true;
  const how = set.how === "line" ? "two clicks along the road: where it starts, on its side, then where it ends" : "a click beside the road, on its side";
  const item = (kind) => {
    const b = el("button", { className: "prop-item", title: ROADSIDE_PICTURE[kind][0] });
    b.innerHTML = `${toolIcon(kind)}<span>${ROADSIDE[kind].name}</span>`;
    b.onclick = () => terrain.pickKind(set, kind);
    b.onmouseenter = () => terrain.showRowCard(kind, p);
    b.onmouseleave = () => (terrain.rowCard.hidden = true);
    return b;
  };
  const list = el("div", { className: "prop-list" });
  const fill = (q = "") => {
    const hit = set.kinds.filter((k) => ROADSIDE[k].name.toLowerCase().includes(q.toLowerCase()));
    list.replaceChildren(...(hit.length ? hit.map(item) : [el("div", { className: "muted small", textContent: "No kind by that name" })]));
  };
  const parts = [el("div", { className: "prop-head" }, el("b", { textContent: set.name }), el("span", { className: "muted small", textContent: how }))];
  if (set.kinds.length >= PROP_SEARCH_FROM) {
    const q = el("input", { type: "search", placeholder: "Search", spellcheck: false });
    q.oninput = () => fill(q.value);
    parts.push(q);
  }
  const recent = stored(PROP_RECENT + set.id, []).filter((k) => set.kinds.includes(k));
  if (recent.length && set.kinds.length >= PROP_SEARCH_FROM) parts.push(el("div", { className: "prop-sub", textContent: "Recent" }), el("div", { className: "prop-list" }, ...recent.map(item)), el("div", { className: "prop-sub", textContent: "All" }));
  fill();
  parts.push(list);
  p.replaceChildren(...parts);
  p.hidden = false;
  const r = at.getBoundingClientRect();
  p.style.left = `${r.right + 8}px`;
  p.style.top = `${Math.max(6, Math.min(r.top, innerHeight - p.offsetHeight - 6))}px`;
  const q = p.querySelector("input");
  if (q) q.focus();
  document.addEventListener("mousedown", terrain.pickerAway, true);
};

// the kinds an older stage file has the build place by the rules (turned on, none placed)
terrain.byRules = () => {
  const v = terrain.view;
  const look = terrain.look || {};
  return v && v.runs === null ? ROADSIDE_ORDER.filter((k) => look[ROADSIDE[k].key]) : [];
};

// one row per kind: its icon (its picture on the mouse over), how many are on the map and how long, Place by terrain, Clear (adding one by hand:
// the map's Roadside tools)
terrain.renderRows = function () {
  const box = $("roadside-rows");
  terrain.rowCard.hidden = true;
  const v = terrain.view;
  const built = v && v.built;
  const runs = v && v.runs ? v.runs.filter((r) => r.from_m !== null) : [];
  let rally = false;
  box.replaceChildren(
    ...terrain.kindsHere().flatMap((kind) => {
      const d = ROADSIDE[kind];
      const head = RALLY_KINDS.includes(kind) && !rally ? [el("h4", { className: "terrain-sub", textContent: "Rally day" })] : [];
      rally ||= head.length > 0;
      const mine = runs.filter((r) => r.kind === kind);
      const m = mine.reduce((a, r) => a + (r.to_m - r.from_m), 0);
      const pic = el("span", { className: "roadside-icon" });
      pic.innerHTML = `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${ICONS[kind]}</svg>`;
      pic.onmouseenter = () => terrain.showRowCard(kind, pic);
      pic.onmouseleave = () => (terrain.rowCard.hidden = true);
      const place = el("button", { textContent: "Place by terrain", disabled: !built, hidden: !byRule(kind), title: `${d.plural} placed by the rules on the LiDAR terrain, replacing the ones on the map (the other kinds stay, and the new ones keep clear of them)` });
      place.onclick = () => terrain.generate([kind]);
      const clear = el("button", { textContent: "Clear", title: `Every ${d.name.toLowerCase()} off the map, and so out of the build`, hidden: !mine.length });
      clear.onclick = () => terrain.clear(kind);
      return [...head, el(
        "div",
        { className: "roadside-row" },
        pic,
        el("span", { className: "roadside-name" }, el("b", { textContent: d.plural }), el("span", { className: "muted small", textContent: mine.length ? `${mine.length} · ${Math.round(m)} m` : "none" })),
        el("span", { className: "roadside-acts" }, place, clear)
      )];
    })
  );
};

// the runs listed by kind: count and length; a click shows the run, × removes it
terrain.renderList = function () {
  const list = $("terrain-list");
  list.replaceChildren();
  const v = terrain.view;
  if (!v || !v.runs) return;
  const runs = v.runs.filter((r) => r.from_m !== null && terrain.here(r.kind));
  $("terrain-list-sum").textContent = `· ${runs.length}`;
  for (const r of [...runs].sort((a, b) => a.from_m - b.from_m)) {
    const kind = ROADSIDE[r.kind];
    const del = el("button", { className: "icon", textContent: "×", title: "Remove it" });
    del.onclick = (e) => {
      e.stopPropagation();
      terrain.remove(r.i);
    };
    const li = el(
      "li",
      {
        title: r.kind === "ditch" ? "Show it on the map, and its depth and lining" : "Show it on the map",
        className: terrain.picked === r.i || terrain.hl === r.i ? "sel" : "",
      },
      el("span", { className: "swatch", style: `background:${terrain.colour(r)};border-color:${kind.casing}` }),
      el("span", { className: "km", textContent: km(r.from_m / 1000) }),
      el("span", { textContent: `${kind.name}, ${r.side} · ${Math.round(r.to_m - r.from_m)} m${terrain.ditchText(r)}` }),
      del
    );
    li.onclick = () => {
      const pts = terrain.offsetLine(r.kind, r.side, r.from_m, r.to_m);
      if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.6), { maxZoom: 18 });
      terrain.hl = r.i;
      if (r.kind === "ditch") terrain.pick(r.i, pts.length ? pts[Math.floor(pts.length / 2)] : null);
      else {
        terrain.picked = null;
        terrain.renderDitch();
        terrain.renderList();
        terrain.draw();
      }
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
// the stage's side roads, to see where the roadside meets them (read only: they are edited in Route); the legend's
// box shows or hides them (view.terrainSideRoads, kept)
terrain.drawSideRoads = function () {
  terrain.sideLegend = null;
  const sr = terrain.preview && terrain.preview.side_roads;
  if (!sr || !sr.roads.length) return;
  if (view.terrainSideRoads !== false)
    for (const r of sr.roads) {
      const pts = r.coords.map(ll);
      L.polyline(pts, { color: SIDE_COLOR, weight: 7, opacity: 0.9, interactive: false }).addTo(terrain.layer);
      L.polyline(pts, { color: r.surface ? surfaceColor(r.surface) : SIDE_COLOR, weight: 3.5, opacity: 1 })
        .bindTooltip(`Side road: ${r.name || "(no name)"} · ${r.surface || "no surface given"}<br><span class="muted">edited in Route</span>`, { sticky: true })
        .addTo(terrain.layer);
    }
  const box = el("input", { type: "checkbox", checked: view.terrainSideRoads !== false });
  box.onchange = () => {
    view.terrainSideRoads = box.checked;
    saveView();
    terrain.draw();
  };
  terrain.sideLegend = el(
    "label",
    { className: "legend-toggle", title: "The stage's side roads (edited in Route): show or hide them on the map" },
    box,
    el("span", { className: "swatch", style: `background:${SIDE_COLOR}` }),
    el("span", { textContent: `side roads: ${sr.roads.length}` })
  );
};
// the map's legend in Terrain and Props: the side roads' box and the trees and buildings' box, when there are any
terrain.legend = function () {
  if (!onTerrainStep(state.stepNo)) return;
  const rows = [terrain.sideLegend, terrain.sceneryLegend()].filter(Boolean);
  $("legend").replaceChildren(...rows);
  $("legend").hidden = !rows.length;
};

terrain.draw = function () {
  terrain.layer.clearLayers();
  $("legend").hidden = true;
  const o = state.stage;
  const v = terrain.view;
  terrain.drawSideRoads(); // under the road's own lines
  terrain.legend();
  terrain.drawSurfaces();
  if (!v || !v.built) {
    if (o && o.trace) L.polyline(o.trace.map(ll), { color: stageColor(o), weight: 3, opacity: 0.9, interactive: false }).addTo(terrain.layer);
    return;
  }
  const line = v.line.lat.map((la, i) => [la, v.line.lon[i]]);
  L.polyline(line, { color: stageColor(o), weight: 3, opacity: 0.8, interactive: false }).addTo(terrain.layer);
  for (const r of v.runs || []) {
    if (r.from_m === null || r.off_road) continue;
    const kind = ROADSIDE[r.kind];
    const pts = terrain.offsetLine(r.kind, r.side, r.from_m, r.to_m);
    if (!terrain.here(r.kind)) {
      // the other step's: drawn faintly, to see what it keeps clear of; edited there
      L.polyline(pts, { color: kind.casing, weight: 5, opacity: 0.3, interactive: false }).addTo(terrain.layer);
      L.polyline(pts, { color: terrain.colour(r), weight: 3, opacity: 0.35, interactive: false }).addTo(terrain.layer);
      continue;
    }
    const style = { opacity: 1 }; // every run on the map is built
    if (terrain.hl === r.i) L.polyline(pts, { color: "#ffd400", weight: 16, opacity: 0.6, interactive: false }).addTo(terrain.layer); // picked
    L.polyline(pts, { color: kind.casing, weight: 7, ...style, interactive: false }).addTo(terrain.layer);
    const picked = terrain.picked === r.i;
    const pl = L.polyline(pts, { color: terrain.colour(r), weight: picked ? 6 : 4, ...style })
      .bindTooltip(
        `${kind.name}, ${r.side} · ${km(r.from_m / 1000)} – ${km(r.to_m / 1000)} (${Math.round(r.to_m - r.from_m)} m)${terrain.ditchText(r)}<br><span class="muted">${r.kind === "ditch" ? "click to set its depth and lining · " : ""}drag an end to move it · right-click to remove it</span>`,
        { sticky: true }
      )
      .addTo(terrain.layer);
    if (r.kind === "ditch")
      pl.on("click", (e) => {
        if (terrain.adding) return;
        L.DomEvent.stop(e); // not on to the map, which would close the popup it opens
        terrain.pick(r.i, e.latlng);
      });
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

// the stage has Terrain edits not saved yet (its Terrain draft): the one Save (Ctrl+S) puts them into its stage file
terrain.markUnsaved = function (o) {
  if (!o || !state.file) return;
  const ids = new Set(state.file.terrain_unsaved || []);
  ids.add(o.stage_id);
  state.file.terrain_unsaved = [...ids];
  updateSave();
};

// --- edits: each one into the stage's Terrain draft (set_roadside_runs), the runs before kept for Ctrl+Z ---
terrain.runs = () =>
  (terrain.view.runs || []).map((r) => ({
    kind: r.kind,
    side: r.side,
    start: r.start,
    end: r.end,
    ...(r.depth_m != null ? { depth_m: r.depth_m } : {}), // a ditch's own depth and lining
    ...(r.finish ? { finish: r.finish } : {}),
  }));
terrain.save = async function (runs, what, before = terrain.view && terrain.view.runs ? terrain.runs() : null) {
  const o = state.stage;
  try {
    const v = await api("set_roadside_runs", o.label, runs);
    terrain.markUnsaved(o);
    (terrain.undo[o.label] = terrain.undo[o.label] || []).push({ runs: before });
    if (state.stage !== o) return;
    terrain.view = v;
    terrain.render();
    setStatus(`${shown(o)}: ${what} · Save (Ctrl+S) keeps it (Ctrl+Z undoes)`);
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
  terrain.picked = terrain.hl = null; // the indices after it move
  terrain.change((runs) => runs.splice(i, 1), `${ROADSIDE[r.kind].name} removed`);
};
terrain.undoLast = async function () {
  const o = state.stage;
  const stack = o && terrain.undo[o.label];
  if (!stack || !stack.length) return setStatus("Nothing to undo");
  const last = stack.pop();
  if (last.marks) return terrain.commitMarks(o, last.marks, null, "surfaces undone");
  try {
    terrain.view = await api("set_roadside_runs", o.label, last.runs);
    terrain.markUnsaved(o);
    terrain.render();
    setStatus(`${shown(o)}: undone · Save (Ctrl+S) keeps it`);
  } catch (e) {
    stack.push(last);
    reportError(e.message);
  }
};

// Place by terrain: the kinds given by the rules, replacing theirs on the map; the others stay. In an older stage
// file whose build places kinds by the rules (none on the map), those come onto the map too: left out, the build
// would drop them once anything is placed.
terrain.generate = async function (kinds = ROADSIDE_ORDER) {
  const o = state.stage;
  const v = terrain.view;
  kinds = [...new Set([...kinds, ...terrain.byRules()])];
  const mine = v && v.runs ? v.runs.filter((r) => kinds.includes(r.kind)) : [];
  const names = kinds.map((k) => ROADSIDE[k].plural.toLowerCase()).join(", ");
  if (mine.length && !confirm(`Replace the ${mine.length} ${names} on the map (with your changes) by what the rules place now? Ctrl+Z brings them back.`)) return;
  const before = v && v.runs ? terrain.runs() : null;
  try {
    const nv = await api("roadside_generate", o.label, kinds);
    terrain.markUnsaved(o);
    (terrain.undo[o.label] = terrain.undo[o.label] || []).push({ runs: before });
    if (state.stage !== o) return;
    terrain.view = nv;
    terrain.picked = null;
    terrain.render();
    const n = nv.runs.filter((r) => kinds.includes(r.kind)).length;
    setStatus(`${shown(o)}: ${names}: ${n} placed by the rules · Save (Ctrl+S) keeps them`);
  } catch (e) {
    reportError(e.message);
  }
};

// Clear: every run of a kind off the map, and so out of the build
terrain.clear = function (kind) {
  const n = terrain.view.runs.filter((r) => r.kind === kind).length;
  if (!confirm(`Remove the ${n} ${ROADSIDE[kind].plural.toLowerCase()} from the map? They are not built then. Ctrl+Z brings them back.`)) return;
  terrain.picked = terrain.hl = null; // the indices move
  terrain.change((runs) => runs.splice(0, runs.length, ...runs.filter((r) => r.kind !== kind)), `${ROADSIDE[kind].plural} cleared`);
};

// adding: the kind's button, then two clicks along the road (the first one's side of the road is the run's side)
terrain.startAdd = function (kind) {
  const btn = terrain.addButtons().find((b) => b.dataset.add === kind);
  if (btn && btn.classList.contains("disabled")) return setStatus("Fetch the stage first (top right): the roadside goes along its measured line");
  if (terrain.adding && terrain.adding.kind === kind) return terrain.cancelAdd();
  terrain.cancelAdd(true);
  terrain.adding = { kind, first: null, marker: null };
  terrain.addButtons().forEach((b) => b.classList.toggle("active", b.dataset.add === kind));
  map.getContainer().style.cursor = "crosshair";
  map.on("click", terrain.addClick);
  map.on("mousemove", terrain.addMove);
  setStatus(`${ROADSIDE[kind].name}: click where it starts, on its side of the road, then where it ends · Esc ends`);
};
terrain.addClick = function (e) {
  const a = terrain.adding;
  if (!a) return;
  const p = terrain.at(e.latlng);
  if (!a.first) {
    a.first = p;
    const at = terrain.offsetLine(a.kind, p.side, terrain.view.line.m[p.i], terrain.view.line.m[p.i])[0]; // on its side
    a.marker = L.circleMarker(at, { radius: 6, color: ROADSIDE[a.kind].casing, fillColor: ROADSIDE[a.kind].color, fillOpacity: 1, interactive: false }).addTo(terrain.layer);
    setStatus(`${ROADSIDE[a.kind].name} on the ${p.side}: now click where it ends · Esc cancels`);
    return;
  }
  const [i0, i1] = [a.first.i, p.i].sort((x, y) => x - y);
  if (i0 === i1) return;
  const run = { kind: a.kind, side: a.first.side, start: terrain.pointAt(i0), end: terrain.pointAt(i1) };
  // the kind stays picked: the next two clicks add another, Esc ends
  for (const m of [a.marker, a.rubber]) if (m) terrain.layer.removeLayer(m);
  Object.assign(a, { first: null, marker: null, rubber: null });
  terrain.change((runs) => runs.push(run), `${ROADSIDE[run.kind].name} added on the ${run.side} · the next: two more clicks, Esc ends`);
};
// after the first click: the run as it would go, dashed, on the side clicked, from there to the mouse
terrain.addMove = function (e) {
  const a = terrain.adding;
  if (!a || !a.first) return;
  const L_ = terrain.view.line;
  const p = terrain.at(e.latlng);
  const [i0, i1] = [a.first.i, p.i].sort((x, y) => x - y);
  const pts = i0 === i1 ? [] : terrain.offsetLine(a.kind, a.first.side, L_.m[i0], L_.m[i1]);
  if (!a.rubber)
    a.rubber = L.polyline(pts, { color: ROADSIDE[a.kind].color, weight: 4, opacity: 0.95, dashArray: "6 6", interactive: false }).addTo(terrain.layer);
  else a.rubber.setLatLngs(pts);
};
terrain.cancelAdd = function (quiet = false) {
  terrain.cancelCut(quiet);
  const a = terrain.adding;
  if (!a) return;
  if (a.marker) terrain.layer.removeLayer(a.marker);
  if (a.rubber) terrain.layer.removeLayer(a.rubber);
  terrain.adding = null;
  map.off("click", terrain.addClick);
  map.off("mousemove", terrain.addMove);
  map.getContainer().style.cursor = "";
  terrain.addButtons().forEach((b) => b.classList.remove("active"));
  if (!quiet) setStatus(`${ROADSIDE[a.kind].name}: ${a.first ? "not added" : "done"}`);
};

// --- the panel's controls: the kinds, painted lines and advanced settings into the Terrain draft (set_look) ---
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
    if (res.stage.file) terrain.markUnsaved(o);
    terrain.look = res.stage;
    if (terrain.view && terrain.view.built) terrain.view = await api("roadside_view", o.label);
    terrain.render();
    setStatus(res.stage.file ? `${shown(o)}: Save (Ctrl+S) keeps it` : `${shown(o)}: kept until the stage is fetched`);
  } catch (e) {
    reportError(e.message);
    terrain.render(); // the controls back as they are
  }
}
$("terrain-surf-detect").onclick = () => terrain.detect();
$("terrain-surf-add").onclick = () => terrain.startCut();
for (const b of document.querySelectorAll("#terrain-paint input")) b.onchange = () => terrainSetLook({ [b.dataset.kind]: b.checked });

// --- advanced settings: [roadside] and [road_lines] keys beyond the kinds (core.stage.ADVANCED), each into the stage
// file at once (set_look advanced: {table: {key: value}}; Defaults: every one null, taken out of the file) ---
const ADVANCED_INPUTS = () => document.querySelectorAll("#terrain-advanced [data-key]");
terrain.advancedShown = function (i) {
  const out = i.parentElement.querySelector("output");
  if (!out) return;
  const v = Number(i.value);
  out.textContent = v === 0 && i.dataset.zero ? i.dataset.zero : `${+v.toFixed(2)}${i.dataset.unit || ""}`;
};
terrain.renderAdvanced = function (look) {
  const adv = look.advanced || {};
  for (const i of ADVANCED_INPUTS()) {
    const v = (adv[i.dataset.table] || {})[i.dataset.key];
    if (i.type === "checkbox") i.checked = !!v;
    else if (v !== undefined) i.value = v;
    terrain.advancedShown(i);
  }
};
for (const i of ADVANCED_INPUTS()) {
  const value = () => (i.type === "checkbox" ? i.checked : i.type === "range" ? Number(i.value) : i.value);
  if (i.type === "range") i.oninput = () => terrain.advancedShown(i);
  i.onchange = () => terrainSetLook({ advanced: { [i.dataset.table]: { [i.dataset.key]: value() } } });
}
$("terrain-advanced-defaults").onclick = () => {
  const change = {};
  for (const i of ADVANCED_INPUTS()) if (!i.closest(".adv-group").hidden) (change[i.dataset.table] ||= {})[i.dataset.key] = null; // this step's
  terrainSetLook({ advanced: change });
};
$("terrain-generate").onclick = () => terrain.generate(terrain.kindsHere().filter(byRule));

// --- a ditch's depth and lining (the run clicked) ---
terrain.finishOf = (r) => r.finish || (terrain.view && terrain.view.ditch ? terrain.view.ditch.finish : "concrete");
terrain.colour = (r) => (r.kind === "ditch" ? (DITCH_FINISH[terrain.finishOf(r)] || DITCH_FINISH.concrete).color : ROADSIDE[r.kind].color);
terrain.ditchText = function (r) {
  if (r.kind !== "ditch") return "";
  const f = DITCH_FINISH[terrain.finishOf(r)];
  return ` · ${f ? f.name.toLowerCase() : terrain.finishOf(r)} · ${r.depth_m != null ? `${Math.round(r.depth_m * 100)} cm` : "depth by the terrain"}`;
};
// a ditch clicked (on the map, or in the list): its depth and lining in a popup there (the #terrain-ditch box, moved
// into the popup while it is open and back under the panel when it closes)
const DITCH_HOME = $("terrain-ditch").parentElement;
terrain.ditchPopup = L.popup({ closeButton: true, autoPan: true, minWidth: 250, className: "ditch-popup" }).setContent($("terrain-ditch"));
terrain.ditchPopup.on("remove", () => {
  DITCH_HOME.append(terrain.ditchPopup.getContent());
  if (terrain.picked === null) return;
  terrain.picked = null; // closed by hand: nothing picked
  terrain.renderList();
  terrain.draw();
});
terrain.pick = function (i, at) {
  terrain.picked = i;
  terrain.hl = i;
  terrain.renderList();
  terrain.renderDitch();
  terrain.draw();
  if (!at || terrain.picked === null) return;
  if (map.hasLayer(terrain.ditchPopup)) terrain.ditchPopup.setLatLng(at); // open already: moved (reopening closes it first)
  else terrain.ditchPopup.setLatLng(at).openOn(map);
};
terrain.renderDitch = function () {
  const v = terrain.view;
  const r = v && v.runs && terrain.picked !== null ? v.runs[terrain.picked] : null;
  const box = $("terrain-ditch");
  if (!r || r.kind !== "ditch") {
    terrain.picked = null;
    box.hidden = true;
    if (map.hasLayer(terrain.ditchPopup)) map.closePopup(terrain.ditchPopup);
    return;
  }
  box.hidden = false;
  const about = v.ditch ? v.ditch.depth_m : 0.12;
  $("terrain-ditch-title").textContent = `Ditch, ${r.side} · ${km(r.from_m / 1000)} · ${Math.round(r.to_m - r.from_m)} m`;
  const auto = r.depth_m == null;
  $("terrain-ditch-auto").checked = auto;
  const depth = $("terrain-ditch-depth");
  depth.value = Math.round((auto ? about : r.depth_m) * 100);
  depth.disabled = auto;
  $("terrain-ditch-depth-v").textContent = auto ? `about ${Math.round(about * 100)} cm, more along higher cuts` : `${depth.value} cm`;
  const sel = $("terrain-ditch-finish");
  const def = DITCH_FINISH[v.ditch ? v.ditch.finish : "concrete"];
  sel.replaceChildren(
    el("option", { value: "", textContent: `The stage's (${def ? def.name.toLowerCase() : "concrete"})` }),
    ...Object.entries(DITCH_FINISH).map(([k, f]) => el("option", { value: k, textContent: f.name }))
  );
  sel.value = r.finish || "";
};
terrain.setDitch = function (patch, what) {
  const i = terrain.picked;
  if (i === null) return;
  terrain.change((runs) => {
    const r = runs[i];
    for (const [k, val] of Object.entries(patch)) {
      if (val === null || val === "") delete r[k];
      else r[k] = val;
    }
  }, what);
};
$("terrain-ditch-auto").onchange = (e) => {
  const about = terrain.view && terrain.view.ditch ? terrain.view.ditch.depth_m : 0.12;
  terrain.setDitch({ depth_m: e.target.checked ? null : Math.round(about * 100) / 100 }, e.target.checked ? "Ditch sized by the terrain" : "Ditch depth set");
};
$("terrain-ditch-depth").oninput = (e) => ($("terrain-ditch-depth-v").textContent = `${e.target.value} cm`);
$("terrain-ditch-depth").onchange = (e) => terrain.setDitch({ depth_m: Number(e.target.value) / 100 }, `Ditch ${e.target.value} cm deep`);
$("terrain-ditch-finish").onchange = (e) =>
  terrain.setDitch({ finish: e.target.value || null }, `Ditch lining: ${e.target.value ? DITCH_FINISH[e.target.value].name.toLowerCase() : "the stage's"}`);

// --- trees and buildings from the LiDAR ([scenery]): the choices into the stage file at once (set_scenery), turned on
// only where the stage's data can place them (scenery().support) ---
const SCENERY_INPUTS = ["scenery-enabled", "scenery-trees", "scenery-buildings", "scenery-cover", "scenery-distance", "scenery-clearance",
  "scenery-palette", "scenery-cover-band", "scenery-grass-density"];
const PALETTE_NAMES = { auto: "Auto", mediterranean: "Mediterranean", temperate: "Temperate", boreal: "Boreal" };
const DENSITY_NAMES = { sparse: "Sparse", normal: "Normal", dense: "Dense" };
const sceneryCanvas = L.canvas({ padding: 0.5 }); // many trees: drawn on one canvas
terrain.loadScenery = async function (o) {
  terrain.sceneryFor = o;
  terrain.scenery = null;
  terrain.sceneryView = null;
  terrain.renderScenery();
  terrain.drawScenery();
  let s,
    v = null;
  try {
    s = await api("scenery", o.label);
    if (s.file) v = await api("scenery_view", o.label).catch(() => null); // none on the map when it cannot be read
  } catch (e) {
    if (state.stage === o) $("scenery-support").replaceChildren(el("div", { className: "warning", textContent: e.message }));
    return;
  }
  if (state.stage !== o) return;
  terrain.scenery = s;
  terrain.sceneryView = v;
  terrain.renderScenery();
  terrain.drawScenery();
};
terrain.renderScenery = function () {
  const s = terrain.scenery;
  const box = $("scenery-support");
  const [enabled, trees, buildings, cover, dist, clear, pal, band, dens] = SCENERY_INPUTS.map($);
  if (!s) {
    box.replaceChildren(el("div", { className: "muted", textContent: "reading the stage's data…" }));
    for (const i of [enabled, trees, buildings, cover, dist, clear, pal, band, dens]) i.disabled = true;
    $("scenery-data").hidden = true;
    return;
  }
  const c = s.config;
  const sup = s.support;
  const notes = sup.notes || [];
  if (sup.ok) {
    const density = sup.density ? ` (${sup.density} points/m²)` : "";
    box.replaceChildren(
      el("div", { className: "ok", textContent: `LiDAR data OK: ${sup.pointcloud_title || sup.pointcloud}${density}` }),
      ...notes.map((n) => el("div", { className: "muted small", textContent: n }))
    );
  } else
    box.replaceChildren(
      el("div", { className: "warning", textContent: "Not available for this stage:" }),
      ...(notes.length ? notes : ["its data cannot place trees or buildings"]).map((n) => el("div", { className: "warning small", textContent: n }))
    );
  enabled.checked = !!c.enabled;
  enabled.disabled = !sup.ok && !c.enabled; // turned on before: it can still be turned off
  enabled.parentElement.title = sup.ok
    ? "Trees and buildings found in the stage's classified LiDAR point cloud, placed beside the road by the build (off unless ticked)"
    : `Not available: ${notes.join("; ") || "no LiDAR data for it"}`;
  trees.checked = !!c.trees;
  buildings.checked = !!c.buildings;
  trees.disabled = !c.enabled || (sup.ok && !sup.trees);
  buildings.disabled = !c.enabled || (sup.ok && !sup.buildings);
  $("scenery-cover").checked = c.ground_cover !== false;
  $("scenery-cover").disabled = !c.enabled;
  const ds = [...s.distances];
  if (!ds.includes(c.max_distance_m)) ds.push(c.max_distance_m); // one set in the stage file by hand
  dist.replaceChildren(...ds.sort((a, b) => a - b).map((d) => el("option", { value: String(d), textContent: `${d} m` })));
  dist.value = String(c.max_distance_m);
  clear.min = s.clearance_min.toFixed(2);
  clear.value = c.clearance_m.toFixed(2);
  dist.disabled = clear.disabled = !c.enabled;
  const far = $("scenery-far");
  const fr = s.far_trees || { min: 100, max: 240, step: 10 };
  far.min = fr.min;
  far.max = fr.max;
  far.step = fr.step;
  far.value = String(Math.max(c.far_trees_m, fr.min));
  far.disabled = !c.enabled || !c.trees;
  terrain.farLabel(c.far_trees_m, c.max_distance_m);
  pal.replaceChildren(...s.palettes.map((p) =>
    el("option", { value: p, textContent: p === "auto" ? `Auto (${PALETTE_NAMES[s.auto_palette] || s.auto_palette})` : PALETTE_NAMES[p] || p })));
  pal.value = c.palette;
  pal.disabled = !c.enabled;
  const bs = [...s.cover_bands];
  if (!bs.includes(c.cover_band_m)) bs.push(c.cover_band_m); // one set in the stage file by hand
  band.replaceChildren(...bs.sort((a, b) => a - b).map((d) => el("option", { value: String(d), textContent: `${d} m` })));
  band.value = String(c.cover_band_m);
  dens.replaceChildren(...s.grass_densities.map((d) => el("option", { value: d, textContent: DENSITY_NAMES[d] || d })));
  dens.value = c.grass_density;
  band.disabled = dens.disabled = !c.enabled || c.ground_cover === false;
  terrain.renderSceneryData();
};
// what the trees and buildings cost in the game: about how much the last Stage IR's trees, houses and ground cover add
// to the installed stage (the LiDAR downloaded for them on this computer: Settings)
const fmtBytes = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);
terrain.renderSceneryData = function () {
  const d = terrain.scenery && terrain.scenery.data;
  const box = $("scenery-data");
  box.hidden = !d || !d.mod;
  if (box.hidden) return;
  const m = d.mod;
  $("scenery-data-mod").textContent = m
    ? `In the game: about ${fmtBytes(m.total)} more in the installed stage (trees ${fmtBytes(m.trees)}, houses ${fmtBytes(m.houses)}, grass, bushes and stones ${fmtBytes(m.ground_cover)}; the last Stage IR)`
    : "";
};
// one change at a time, in the order made (as the road and roadside choices)
let sceneryQueue = Promise.resolve();
terrain.setScenery = function (change, what) {
  sceneryQueue = sceneryQueue.then(() => terrain.sendScenery(change, what));
  return sceneryQueue;
};
terrain.sendScenery = async function (change, what) {
  const o = state.stage;
  if (!o) return;
  try {
    const s = await api("set_scenery", o.label, change);
    if (s.file) terrain.markUnsaved(o);
    if (state.stage !== o) return;
    terrain.scenery = s;
    terrain.renderScenery();
    setStatus(s.file ? `${shown(o)}: ${what} · Save (Ctrl+S) keeps it` : `${shown(o)}: ${what} · kept until the stage is fetched`);
  } catch (e) {
    reportError(e.message);
    terrain.renderScenery(); // the controls back as they are
  }
};
$("scenery-enabled").onchange = (e) => terrain.setScenery({ enabled: e.target.checked }, `trees and buildings ${e.target.checked ? "on" : "off"}`);
$("scenery-trees").onchange = (e) => terrain.setScenery({ trees: e.target.checked }, `trees ${e.target.checked ? "on" : "off"}`);
$("scenery-cover").onchange = (e) => terrain.setScenery({ ground_cover: e.target.checked }, `ground cover ${e.target.checked ? "on" : "off"}`);
$("scenery-buildings").onchange = (e) => terrain.setScenery({ buildings: e.target.checked }, `buildings ${e.target.checked ? "on" : "off"}`);
$("scenery-palette").onchange = (e) =>
  terrain.setScenery({ palette: e.target.value }, `trees, grass and houses: ${e.target.selectedOptions[0]?.textContent || e.target.value}`);
$("scenery-cover-band").onchange = (e) => terrain.setScenery({ cover_band_m: Number(e.target.value) }, `grass out to ${e.target.value} m from the road`);
$("scenery-grass-density").onchange = (e) => terrain.setScenery({ grass_density: e.target.value }, `grass density ${e.target.value}`);
// the far trees' slider: its value, or why there are none (0 in the stage file; within the max. distance)
terrain.farLabel = function (m, near) {
  $("scenery-far-out").textContent = !m ? "off" : m <= near ? `${m} m (none: within the max. distance)` : `${m} m`;
};
$("scenery-far").oninput = (e) => terrain.farLabel(Number(e.target.value), terrain.scenery?.config.max_distance_m ?? 0);
$("scenery-far").onchange = (e) => terrain.setScenery({ far_trees_m: Number(e.target.value) }, `far trees out to ${e.target.value} m from the road`);
$("scenery-distance").onchange = (e) => terrain.setScenery({ max_distance_m: Number(e.target.value) }, `trees and buildings out to ${e.target.value} m from the road`);
$("scenery-clearance").onchange = (e) => {
  const s = terrain.scenery;
  if (!s) return;
  const min = s.clearance_min;
  const max = Number(e.target.max) || 5;
  const v = Math.round(Number(e.target.value) * 100) / 100;
  if (e.target.value === "" || !Number.isFinite(v) || v < min - 1e-9 || v > max) {
    reportError(`The clearance from the road is between ${min.toFixed(2)} and ${max.toFixed(2)} m: never under ${min.toFixed(2)} m (the rule)`);
    return terrain.renderScenery();
  }
  terrain.setScenery({ clearance_m: v }, `no tree or building nearer the road than ${v.toFixed(2)} m`);
};

// what the last build placed (scenery_view), on the map when Show on the map is ticked: trees as dots, buildings as
// their footprints
terrain.drawScenery = function () {
  const g = terrain.sceneryLayer;
  g.clearLayers();
  const v = terrain.sceneryView;
  const nt = v && v.trees ? v.trees.length : 0;
  const nb = v && v.buildings ? v.buildings.length : 0;
  const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
  const on = !!(terrain.scenery && terrain.scenery.config && terrain.scenery.config.enabled);
  $("scenery-stats").textContent = nt + nb
    ? `${n(nt, "tree", "trees")} · ${n(nb, "building", "buildings")} (the last build): the map's legend shows them`
    : on
      ? "Not placed yet: Build (6) places them, then the map's legend shows them"
      : "";
  $("scenery-show-row").hidden = !$("scenery-stats").textContent;
  if (nt + nb) {
    for (const b of v.buildings)
      L.polygon(b.map(ll), { renderer: sceneryCanvas, color: "#5d4037", weight: 1, fillColor: "#a1887f", fillOpacity: 0.7, interactive: false }).addTo(g);
    for (const [lon, lat, h, kind] of v.trees)
      L.circleMarker([lat, lon], { renderer: sceneryCanvas, radius: 3, color: "#1b5e20", weight: 1, fillColor: "#43a047", fillOpacity: 0.85 })
        .bindTooltip(`${kind || "Tree"}${h != null ? ` · ${Math.round(h)} m` : ""}`)
        .addTo(g);
  }
  terrain.applyScenery();
  terrain.legend();
  if (state.stepNo === STEP.notes && typeof notes !== "undefined") queueMicrotask(() => notes.draw()); // its legend has the box (not inside a draw of its own)
};
// the box in the map's legend (Terrain, Props, Pacenotes), or null when the last build placed none
terrain.sceneryLegend = function () {
  const v = terrain.sceneryView;
  const nt = v && v.trees ? v.trees.length : 0;
  const nb = v && v.buildings ? v.buildings.length : 0;
  if (!(nt + nb) || terrain.sceneryFor !== state.stage) return null;
  const box = el("input", { type: "checkbox", checked: terrain.sceneryOn });
  box.onchange = () => {
    terrain.sceneryOn = view.mapScenery = box.checked;
    saveView();
    terrain.applyScenery();
  };
  return el(
    "label",
    { className: "legend-toggle", title: "The trees (dots) and buildings (footprints) the last build placed: show or hide them on the map" },
    box,
    el("span", { className: "swatch", style: "background:#43a047" }),
    el("span", { textContent: `trees, buildings: ${nt} · ${nb}` })
  );
};
terrain.applyScenery = function () {
  const step = onTerrainStep(state.stepNo) || state.stepNo === STEP.notes;
  const on = terrain.sceneryOn && step && terrain.sceneryFor === state.stage && terrain.sceneryLayer.getLayers().length > 0;
  if (on) terrain.sceneryLayer.addTo(map);
  else map.removeLayer(terrain.sceneryLayer);
};
