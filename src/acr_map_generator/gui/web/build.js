// Build: run the build of a stage (or all) in the background, and show what it measured: the road (the
// stage's line coloured by surface, and its edges at the LiDAR width), the timing points on it, where the start really goes (the game
// needs a straight, level, wide enough stretch there), and the elevation profile. Uses the globals of app.js and the files loaded after it (map, state,
// api, el, ...).
"use strict";

const STEP_ICONS = { ok: "✓", stale: "●", missing: "○", "n/a": "–", running: "", built: "✓", skipped: "✓", failed: "✗" };
const STATE_TITLES = {
  built: "built and up to date",
  stale: "built, but something changed since: Update",
  changed: "the route or its placemarks were edited since the last build: Update",
  none: "not built yet",
  error: "its stage file does not load",
};

const build = {
  layer: L.layerGroup(),
  view: null, // built_view() of the selected stage
  states: {}, // stage label -> build_states() row
  job: null, // build_status() while a build runs
  timer: null,
  saved: [], // the Route step's overlays, hidden while this step shows
  cursor: null, // the map marker that follows the profile
  peek: null,
  show: "centreline", // or "ir": the Stage IR the build made
  ir: null, // ir_view() of the selected stage
};

const pct = (g) => `${g >= 0 ? "+" : ""}${(g * 100).toFixed(1)} %`;

// --- entering and leaving the step ---
build.enter = function () {
  // the Route step's map tools (route, marks, edit, line) do not apply here: B and D stay
  for (const id of ["tools-view", "tool-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "none";
  }
  $("view-switch").hidden = false;
  $("route-views").hidden = true;
  layersControl.getContainer().classList.add("step2");
  state.routeStale = true;
  const step1 = [layers.route, layers.marks, layers.osm, layers.drawn, layers.side, ...Object.values(lidarLayers), highlight, lineLayer, measure.layer];
  build.saved = step1.filter((g) => map.hasLayer(g));
  build.saved.forEach((g) => map.removeLayer(g));
  build.layer.addTo(map);
  for (const id of ["stage-box", "location-edit", "toml-panel"]) $(id).hidden = true;
  $("legend").hidden = true;
  $("build-box").hidden = false;
  map.invalidateSize();
  refreshStates();
  if (state.stage) build.select(state.stage, true); // the map stays where it was in Route
  else showBuildNone();
};
build.leave = function () {
  for (const id of ["tools-view", "tool-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "";
  }
  togglePins(false);
  map.removeLayer(build.pinLayer);
  map.removeLayer(build.hl);
  $("view-note").hidden = true;
  $("view-switch").hidden = true;
  $("route-views").hidden = false;
  if (build.show === "3d") set3d(false);
  layersControl.getContainer().classList.remove("step2");
  map.removeLayer(build.layer);
  build.saved.forEach((g) => g.addTo(map));
  build.saved = [];
  fillAllLidar(); // the stage may have changed in Build
  $("build-box").hidden = true;
  $("profile").hidden = true;
  $("legend").hidden = true;
  for (const li of $("tree").querySelectorAll(".bstate")) li.textContent = "";
};

function showBuildNone() {
  togglePins(false);
  build.pinLayer.clearLayers();
  build.hl.clearLayers();
  $("view-note").hidden = true;
  $("build-checks").replaceChildren();
  if (build.show === "3d") set3d(true); // every stage
  build.view = null;
  build.layer.clearLayers();
  $("profile").hidden = true;
  $("legend").hidden = true;
  $("build-title").textContent = "Build";
  $("build-meta").replaceChildren(
    el("div", { className: "muted", textContent: "Pick a stage in the list or on the map, or build every stage at once (Build all)." })
  );
  build.ir = null;
  for (const id of ["build-steps", "build-result", "build-start", "build-errors", "build-ir", "build-roadside"]) $(id).replaceChildren();
  $("build-progress").hidden = !build.job || !build.job.running;
  updateBuildButtons();
}

// --- one stage ---
build.select = async function (o, keepView = false) {
  state.stage = o;
  markSelected();
  $("build-title").textContent = shown(o);
  $("build-meta").replaceChildren(el("div", { className: "muted", textContent: o.file }));
  updateBuildButtons();
  loadSidePreview(o);
  renderRoadside(o);
  await loadBuilt(o, !keepView);
};

// what the build puts beside the road (Terrain, step 2, and Props, step 3): the kinds turned on, placed there or by the rules, the road's
// material; a link to change them
async function renderRoadside(o) {
  const box = $("build-roadside");
  box.replaceChildren();
  let res;
  try {
    res = await api("looks");
  } catch (e) {
    return;
  }
  const r = res.stages[o.label];
  if (state.stage !== o || state.stepNo !== STEP.build || !r) return;
  const on = Object.values(ROADSIDE).filter((d) => r[d.key]);
  const kind = (d) => Object.keys(ROADSIDE).find((k) => ROADSIDE[k] === d);
  const names = on.map((d, i) => (i ? d.plural.toLowerCase() : d.plural));
  const list = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
  // what is on the map is built; an older stage file with kinds turned on and none placed: the rules at build
  const placed = r.placed ? Object.values(ROADSIDE).filter((d) => r.placed[kind(d)]) : [];
  let text;
  if (r.placed) text = placed.length ? `${placed.map((d) => `${d.plural}: ${r.placed[kind(d)]}`).join(" · ")}, as placed in Terrain and Props.` : "Nothing on the map: no guardrails, parapets, ditches, walls or rockfaces.";
  else if (!on.length) text = "Nothing: no guardrails, parapets, ditches, walls or rockfaces.";
  else text = `${list}: placed by the rules when it builds (not on the map: Terrain and Props can place them).`;
  // the road's look per surface kind the stage has (each stretch drawn with its kind's)
  const kinds = r.surfaces.length ? r.surfaces : Object.keys(r.road_look || {});
  const lookOf = (k) => (r.road_look && r.road_look[k] ? (res.road_looks[r.road_look[k]] || {})[k] : null);
  const look = kinds.length ? kinds.map((k) => `${kinds.length > 1 ? `${k}: ` : ""}${lookOf(k) ? lookOf(k)[1].split(":")[0] : "the builder's default"}`).join(" · ") : "the builder's default";
  const go = el("button", { textContent: "Terrain", title: "Terrain (Ctrl+2): the road's surfaces and look, and the ditches, walls and rockfaces on the map" });
  go.onclick = () => setStep(STEP.terrain);
  const props = el("button", { textContent: "Props", title: "Props (Ctrl+3): the guardrails and parapets on the map" });
  props.onclick = () => setStep(STEP.props);
  box.replaceChildren(el("div", { textContent: text }), el("div", { className: "muted", textContent: `Road: ${look}` }), el("div", { className: "row tight" }, el("span", { className: "muted", textContent: "See or change them in" }), go, props));
}

async function loadBuilt(o, fit) {
  try {
    const [v, ir] = await Promise.all([api("built_view", o.label, state.opts), api("ir_view", o.label)]);
    if (state.stage !== o || state.stepNo !== STEP.build) return;
    build.view = v;
    build.ir = ir;
    renderIr(ir);
    renderBuilt(v, fit);
  } catch (e) {
    reportError(e.message);
    $("build-errors").replaceChildren(el("div", { textContent: e.message }));
  }
}

function renderBuilt(v, fit) {
  const o = state.stage;
  const meta = [v.file + (v.no_file ? " (not written yet: Build writes it from the route)" : "")];
  $("build-meta").replaceChildren(...meta.map((t) => el("div", { className: "muted", textContent: t })));
  if (lineNow(v)) {
    $("build-meta").append(
      el("div", {
        className: "notice",
        textContent: "The line or its placemarks changed since the last build: Update builds from them. The line on the map is the line now; the road edges, widths and the Stage IR are from the last build.",
      })
    );
  }
  renderSteps(buildRows(v.status || []));
  renderResult(v);
  renderStart(v);
  drawOverview(); // the selected stage: drawn here when built, else as drawn
  drawBuilt(v);
  renderChecks(v);
  drawPins(v);
  viewNote(v);
  if (fit) {
    const pts = v.built ? v.line.lat.map((la, i) => [la, v.line.lon[i]]) : o.trace.map(ll);
    if (pts.length > 1) map.fitBounds(L.latLngBounds(pts).pad(0.08));
  }
}

// Build lists the build's own steps; the data steps (fetched in Route) are one row, "data"
const FETCH_STEPS = ["terrain", "roads", "route", "reach", "side_candidates", "canopy", "junctions", "corridor", "pointcloud", "vista", "imagery", "centreline"];
function buildRows(rows) {
  const data = rows.filter((r) => FETCH_STEPS.includes(r.step) && r.state !== "n/a");
  const ok = data.every((r) => r.state === "ok");
  const head = {
    step: "data",
    state: ok ? "ok" : data.every((r) => r.state === "missing") ? "missing" : "stale",
    reason: ok ? "" : "to fetch (Route; Update fetches it too)",
    doc: "The stage's data around its line (terrain, OSM roads, canopy, point cloud, aerial imagery) and the centre line measured on it: its steps are listed in Route, Fetch makes them",
  };
  return [head, ...rows.filter((r) => !FETCH_STEPS.includes(r.step))];
}

function renderSteps(rows, box = $("build-steps"), stageId = build.view && build.view.stage_id) {
  const job = build.job;
  const live = job && job.stage === stageId ? job.steps[job.stage] || {} : {};
  box.replaceChildren(
    ...rows.map((r) => {
      const now = live[r.step];
      const st = now || r.state;
      const icon = el("span", { className: `sicon s-${st}`, textContent: STEP_ICONS[st] ?? "" });
      const when = !now && r.seconds != null ? `${r.seconds} s` : now === "running" ? "…" : "";
      return el(
        "li",
        { title: `${r.doc}${r.reason && !now ? ` · ${r.reason}` : ""}` },
        icon,
        el("span", { className: "sname", textContent: r.step }),
        el("span", { className: "muted sreason", textContent: now ? now : r.state === "ok" ? "" : r.reason || r.state }),
        el("span", { className: "muted stime", textContent: when })
      );
    })
  );
}

function row(k, v) {
  return el("div", { className: "meta-row wide" }, el("span", { className: "k", textContent: k }), el("span", { textContent: v }));
}
function renderResult(v) {
  if (!v.built) {
    $("build-result").replaceChildren(el("div", { className: "muted", textContent: "Not built yet: the centre line, width and profile show here once it is." }));
    return;
  }
  const s = v.stats;
  const w = s.width_m || {};
  const rows = [
    row("length", `${(s.length_m / 1000).toFixed(2)} km of road (line start to line end)`),
    row("width", `median ${w.median} m (narrowest 5 % under ${w.p5} m, widest 5 % over ${w.p95} m)`),
    row("height", `${s.elevation_m[0].toFixed(0)}–${s.elevation_m[1].toFixed(0)} m (start ${s.start_elevation_m.toFixed(0)} m, end ${s.finish_elevation_m.toFixed(0)} m)`),
    row("road bed", `found on ${(100 - s.low_confidence_pct).toFixed(1)} % (elsewhere the line follows OSM)`),
    row("off OSM", `${s.offset_mean_abs_m} m on average from the OSM road (95 % within ${s.offset_p95_abs_m} m)`),
  ];
  if (v.structures.length) {
    rows.push(row("bridges", v.structures.map((x) => `${(x.from_m / 1000).toFixed(2)}–${(x.to_m / 1000).toFixed(2)} km`).join(", ")));
  }
  if (v.timing && v.timing.error) rows.push(el("div", { className: "error", textContent: v.timing.error }));
  $("build-result").replaceChildren(...rows);
}

function checkText(c, rules) {
  return [
    [c.straight, `straight (${c.sag_m.toFixed(2)} m off a line; ≤ ${rules.max_sag_m})`],
    [c.level, `level (${(c.grade * 100).toFixed(1)} %; under ${rules.max_grade * 100} %)`],
    [c.wide, `wide (${c.width_m.toFixed(2)} m; ${rules.min_width_m} m or more)`],
  ].map(([ok, t]) => el("li", { className: ok ? "ok" : "bad" }, el("span", { className: "sicon", textContent: ok ? "✓" : "✗" }), el("span", { textContent: t })));
}
function goTo(p, zoom = 17) {
  map.setView([p.lat, p.lon], Math.max(map.getZoom(), zoom));
}
function renderStart(v) {
  const s = v.start;
  const box = $("build-start");
  if (!v.built || !s || !s.requested) {
    box.replaceChildren();
    return;
  }
  const r = s.rules;
  const ok = s.check.straight && s.check.level && s.check.wide;
  const kids = [
    el(
      "div",
      { className: "muted" },
      `A start placemark is used where it is. Without one, the build starts at the first spot (within ${r.search_m / 1000} km) with ${r.plain_m} m of straight, level, at least ${r.min_width_m} m wide road either side.`
    ),
  ];
  const req = s.requested;
  const where = (p, text) => {
    const d = el("div", { className: "where", textContent: text });
    d.onclick = () => goTo(p);
    return d;
  };
  if (s.off_road) kids.push(el("div", { className: "error", textContent: `The start placemark is off the road: ${s.off_road}` }));
  if (s.pending) {
    kids.push(el("div", { className: "notice", textContent: "The start placemark has moved since the last build: Build again to use it (Save keeps it in the project)." }));
  }
  kids.push(where(req, `${s.requested_given ? "Start placemark" : "No start placemark: from"} at ${km(req.m / 1000)}:`));
  kids.push(el("ul", { className: "checks" }, ...checkText(s.check, r)));
  // the start the build uses narrower than the rule: the game may not start the stage (#90; Wales' stages average 4.5 m)
  const used = s.at_check || s.check;
  if (used && !used.wide) {
    kids.push(
      el("div", {
        className: "error",
        textContent: `The road at the start is ${used.width_m.toFixed(2)} m wide: keep it at least ${r.min_width_m} m (Wales' stages average 4.5 m), or the stage may not start in the game. Move the start, or widen the road's edges there (Route, W).`,
      })
    );
  }
  if (s.moved_m > 0) {
    kids.push(where(s.at, `The build starts at ${km(s.at.m / 1000)}, ${fmtM(s.moved_m)} further on.`));
    kids.push(startHere(s.at, "Put a start placemark here"));
  } else if (ok) {
    kids.push(el("div", { className: "ok", textContent: "The start is at the placemark, on a plain stretch." }));
  } else {
    kids.push(
      el("div", {
        className: "notice",
        textContent: s.requested_given
          ? "The start stays at the placemark. In a first test the countdown did not begin on a bend; check it in the game."
          : "No plain spot found: the build starts here.",
      })
    );
  }
  const alt = s.plain_alternative;
  if (alt && !ok && alt.m !== s.at.m) {
    const fits = alt.check.straight && alt.check.level && alt.check.wide;
    kids.push(where(alt, `The first ${fits ? "straight, level, wide" : "straight, level"} spot is at ${km(alt.m / 1000)} (${alt.check.width_m.toFixed(1)} m wide).`));
    kids.push(startHere(alt, "Put the start placemark there"));
  }
  box.replaceChildren(...kids);
}

// a button that moves the stage's start placemark to p (a start that is also a surface change leaves the surface
// where it was); the stage file follows on the next build
function startHere(p, text) {
  const b = el("button", { className: "start-here", textContent: text, title: "Moves the start placemark (saved into the project with Save); Build again to use it" });
  b.onclick = () => moveStart(state.stage, p);
  return el("div", {}, b);
}
async function moveStart(o, p) {
  const before = o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon }));
  const ms = before.map((m) => ({ ...m }));
  const i = o.marks.findIndex((m) => m.timing === "start");
  const word = o.in_folder ? "start" : `${o.code} start`;
  if (i >= 0 && o.marks[i].surface) {
    ms[i].name = o.in_folder ? o.marks[i].surface : `${o.code} ${o.marks[i].surface}`;
    ms.push({ name: word, lat: p.lat, lon: p.lon });
  } else if (i >= 0) Object.assign(ms[i], { lat: p.lat, lon: p.lon });
  else ms.push({ name: word, lat: p.lat, lon: p.lon });
  try {
    await api("set_marks", o.label, ms);
    (state.undo[o.label] = state.undo[o.label] || []).push({ marks: before });
    await refreshOutline(o);
    state.preview = null;
    await refreshStates();
    if (state.stage === o) await loadBuilt(o, false); // judged again from the new place at once
    setStatus(`${shown(o)}: start placemark moved to ${km(p.m / 1000)} · Build again to use it`);
  } catch (e) {
    reportError(e.message);
  }
}

// the stage's placemarks as drawn: all of them before a build; after, the surfaces (the timing shows on the centre
// line). After a build (line given: the built centre line) a surface tag can be moved along the road (dragged, it
// goes to the nearest point of the line) or removed (right-click), as in Route: into the route (Save writes it
// into the project) and the stage file on the next Update
function drawRouteMarks(o, surfacesOnly, line = null) {
  o.marks.forEach((m, i) => {
    if (surfacesOnly && !m.surface) return;
    const mk = surfacesOnly ? { name: m.surface, surface: m.surface, lat: m.lat, lon: m.lon } : m;
    const movable = surfacesOnly && line;
    const b = mapBadge(mk, null, {
      draggable: !!movable,
      title: `${markTitle(m)} (placemark)${movable ? '<br><span class="muted">drag along the road to move it · right-click to remove it</span>' : ""}`,
    }).addTo(build.layer);
    if (!movable) return;
    b.on("dragend", () => {
      const k = nearest(line.pts, b.getLatLng());
      changeSurfaceMark(o, i, { lat: line.L.lat[k], lon: line.L.lon[k], m: line.L.m[k] });
    });
    b.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      if (confirm(`Remove the ${m.surface} tag here? (the surface before it goes on)`)) changeSurfaceMark(o, i, null);
    });
  });
}

// a surface tag moved to p (or removed: p null). A tag that is also start / finish... keeps that where it was: only
// the surface moves (or goes)
async function changeSurfaceMark(o, i, p) {
  const before = o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon }));
  const ms = before.map((m) => ({ ...m }));
  const m = o.marks[i];
  const surfaceName = o.in_folder ? m.surface : `${o.code} ${m.surface}`;
  if (m.timing) {
    ms[i].name = o.in_folder ? m.timing : `${o.code} ${m.timing}`; // the timing stays here
    if (p) ms.push({ name: surfaceName, lat: p.lat, lon: p.lon });
  } else if (p) Object.assign(ms[i], { lat: p.lat, lon: p.lon });
  else ms.splice(i, 1);
  try {
    await api("set_marks", o.label, ms);
    (state.undo[o.label] = state.undo[o.label] || []).push({ marks: before });
    await refreshOutline(o);
    state.preview = null;
    await refreshStates();
    if (state.stage === o) await loadBuilt(o, false);
    setStatus(`${shown(o)}: ${m.surface} ${p ? `moved to ${km(p.m / 1000)}` : "tag removed"} · Save keeps it in the project; Update uses it`);
  } catch (e) {
    reportError(e.message);
  }
}

// --- the map ---
// Show changed: 3D at once (the selected stage, or every stage), else the map's view of the selected stage
function applyShow() {
  if (build.show === "3d") set3d(true);
  else if (build.view) drawBuilt(build.view);
  else set3d(false);
  viewNote(build.view);
}

function set3d(on) {
  $("map").style.visibility = on ? "hidden" : "";
  if (on) {
    $("legend").hidden = true;
    $("profile").hidden = true;
    if (window.viewer3d) window.viewer3d.show(state.stage ? state.stage.label : state.outlines.map((o) => o.label));
  } else if (window.viewer3d) window.viewer3d.hide();
  if (!on) map.invalidateSize();
  // back to Terrain's or Props' map: the elevation graph the 3D view hid, again (stageProfile drops it when the step
  // was being left; Build draws its own; Pacenotes has its timeline)
  if (!on && onTerrainStep()) stageProfile(state.stage);
}

function drawBuilt(v) {
  if (!state.stage) return; // between reopening the project (after a save) and selecting the stage again
  set3d(build.show === "3d");
  if (build.show === "3d") return;
  if (build.show === "terrain") {
    build.layer.clearLayers();
    build.cursor = null;
    drawTerrain(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "pointcloud") {
    build.layer.clearLayers();
    build.cursor = null;
    drawPointcloud(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "canopy") {
    build.layer.clearLayers();
    build.cursor = null;
    drawCanopy(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "surface") {
    build.layer.clearLayers();
    build.cursor = null;
    drawSurface(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "ir" && build.ir && build.ir.exists) {
    build.layer.clearLayers();
    build.cursor = null;
    drawIr(build.ir);
    if (lineNow(v)) drawRoad(v, build.layer, false); // the line now, over the Stage IR made from an older one
    if (v.built) drawProfile(v);
    return;
  }
  drawCentre(v);
}

function drawCentre(v) {
  build.layer.clearLayers();
  build.cursor = null;
  if (!v.built) {
    $("profile").hidden = true;
    $("legend").hidden = true;
    if (state.stage) {
      const nums = splitNumbers(state.stage.marks);
      state.stage.marks.forEach((m, i) => mapBadge(m, nums[i], { title: `${markTitle(m)} (placemark)` }).addTo(build.layer));
    }
    return;
  }
  const L_ = v.line;
  const pts = L_.lat.map((la, i) => [la, L_.lon[i]]);
  const o = state.stage;
  // the centre line and its bridged spans in their own group: holding Space hides them, the OSM road and the LiDAR
  // suggestion stay to compare with the background (while the line is refined the group is not shown)
  const clg = build.centre;
  clg.clearLayers();
  if (!build.pinEdit) clg.addTo(build.layer);
  // bridged spans
  for (const x of v.structures) {
    const seg = pts.filter((_, i) => L_.m[i] >= x.from_m && L_.m[i] <= x.to_m);
    if (seg.length > 1) {
      L.polyline(seg, { color: "#8e44ad", weight: 18, opacity: 0.35 })
        .bindTooltip(`bridged: the terrain dips ${x.depth_m.toFixed(1)} m under the road here (bridge or culvert)`, { sticky: true })
        .addTo(clg);
    }
  }
  drawRoad(v, clg); // hidden while the line is refined (the pink curve is the line then)
  drawSuggestion(v, build.layer);
  drawJunctions(v, build.layer);
  const hover = L.polyline(pts, { weight: 20, opacity: 0 }).addTo(build.layer);
  hover.bindTooltip("", { sticky: true });
  hover.on("mousemove", (e) => {
    const i = nearest(pts, e.latlng);
    hover.setTooltipContent(pointText(L_, i));
    profileCursor(i);
  });
  hover.on("mouseout", () => profileCursor(null));

  drawRouteMarks(o, true, { pts, L: L_ });
  // timing on the centre line
  const t = v.timing || {};
  (t.splits || []).forEach((p, k) => mapBadge({ timing: "split", ...p }, k + 1, { title: `split ${k + 1} · ${km(p.m / 1000)}` }).addTo(build.layer));
  if (t.finish) mapBadge({ timing: "finish", ...t.finish }, null, { title: `finish · ${km(t.finish.m / 1000)}${t.finish_given ? "" : " (none placed: 150 m before the line end)"}` }).addTo(build.layer);
  if (t.stop) mapBadge({ timing: "stop", ...t.stop }, null, { title: `stop · ${km(t.stop.m / 1000)}` }).addTo(build.layer);
  const s = v.start || {};
  if (s.requested) {
    const moved = s.moved_m > 0;
    const sb = mapBadge({ timing: "start", ...s.requested }, null, {
      opacity: moved ? 0.55 : 1,
      draggable: true,
      title:
        (moved ? `start placemark · ${km(s.requested.m / 1000)} (the build starts further on)` : `start · ${km(s.requested.m / 1000)}`) +
        `<br><span class="muted">drag along the road to move it</span>`,
    }).addTo(build.layer);
    sb.on("dragend", () => {
      const i = nearest(pts, sb.getLatLng());
      moveStart(o, { lat: L_.lat[i], lon: L_.lon[i], m: L_.m[i] });
    });
    if (moved) L.circleMarker([s.requested.lat, s.requested.lon], { radius: 17, color: "#d32f2f", weight: 3, fill: false, dashArray: "4 4", interactive: false }).addTo(build.layer);
    if (s.at && s.moved_m > 0) {
      mapBadge({ timing: "start", ...s.at }, null, { title: `the build starts here · ${km(s.at.m / 1000)}: the first straight, level, wide enough spot` }).addTo(build.layer);
      const seg = pts.filter((_, i) => L_.m[i] >= s.requested.m && L_.m[i] <= s.at.m);
      if (seg.length > 1) L.polyline(seg, { color: "#2e9d47", weight: 3, dashArray: "2 6", interactive: false }).addTo(build.layer);
    }
    const plain = s.check.straight && s.check.level && s.check.wide;
    const alt = s.plain_alternative;
    if (!plain && !moved) {
      L.circleMarker([s.requested.lat, s.requested.lon], { radius: 17, color: "#f57c00", weight: 3, fill: false, dashArray: "4 4", interactive: false }).addTo(build.layer);
    }
    if (alt && !plain && alt.m !== s.at.m) {
      L.marker([alt.lat, alt.lon], {
        icon: L.divIcon({ className: "", html: `<div class="badge round" style="background:#f57c00">S?</div>`, iconSize: [24, 24], iconAnchor: [12, 12] }),
      })
        .bindTooltip(`first plain spot · ${km(alt.m / 1000)} · ${alt.check.width_m.toFixed(1)} m wide`, { direction: "top", className: "mark-label" })
        .addTo(build.layer);
    }
  }
  drawBuildLegend();
  drawProfile(v);
}

function nearest(pts, latlng) {
  let best = 0,
    bd = Infinity;
  for (let j = 0; j < pts.length; j++) {
    const dy = pts[j][0] - latlng.lat,
      dx = (pts[j][1] - latlng.lng) * Math.cos((latlng.lat * Math.PI) / 180);
    const d = dx * dx + dy * dy;
    if (d < bd) {
      bd = d;
      best = j;
    }
  }
  return best;
}
function pointText(line, i) {
  return (
    `${km(line.m[i] / 1000)} · width ${line.width[i].toFixed(1)} m · grade ${pct(line.grade[i])} · ${line.z[i].toFixed(0)} m` +
    (lineNow(build.view) ? " (last build)" : "")
  );
}

function drawBuildLegend() {
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "The road" }),
    ...roadRows(build.view),
    el("div", { className: "legend-sep" }),
    suggestionRow("LiDAR suggestion"),
    junctionRow(build.view)
  );
  $("legend").hidden = false;
}

// --- the elevation profile, under the map ---
// the elevation along the stage's centre line (Build, and Route once fetched); `layer`: where the cursor on the map
// goes
function drawProfile(v, layer = build.layer) {
  build.profile = { v, layer };
  const box = $("profile");
  box.hidden = false;
  map.invalidateSize();
  const W = Math.max(200, box.clientWidth),
    H = box.clientHeight || 130;
  const pad = { l: 44, r: 12, t: 10, b: 20 };
  const L_ = v.line;
  const len = L_.m[L_.m.length - 1];
  const zmin = Math.min(...L_.z),
    zmax = Math.max(...L_.z);
  const zr = Math.max(10, zmax - zmin);
  const x = (m) => pad.l + ((W - pad.l - pad.r) * m) / len;
  const y = (z) => H - pad.b - ((H - pad.t - pad.b) * (z - zmin)) / zr;
  const step = Math.max(1, Math.floor(L_.m.length / (W - pad.l - pad.r)));
  let d = "";
  for (let i = 0; i < L_.m.length; i += step) d += `${d ? "L" : "M"}${x(L_.m[i]).toFixed(1)},${y(L_.z[i]).toFixed(1)}`;
  const area = `${d}L${x(len).toFixed(1)},${H - pad.b}L${pad.l},${H - pad.b}Z`;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", W);
  svg.setAttribute("height", H);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, val] of Object.entries(attrs)) n.setAttribute(k, val);
    if (text != null) n.textContent = text;
    svg.append(n);
    return n;
  };
  add("path", { d: area, class: "p-area" });
  add("path", { d, class: "p-line" });
  for (const z of [zmin, zmax]) add("text", { x: pad.l - 6, y: y(z) + 4, class: "p-axis", "text-anchor": "end" }, `${z.toFixed(0)} m`);
  for (let k = 0; k <= len / 1000; k++) add("text", { x: x(k * 1000), y: H - 5, class: "p-axis", "text-anchor": "middle" }, `${k} km`);
  const t = v.timing || {},
    s = v.start || {};
  const mark = (m, cls, label) => {
    add("line", { x1: x(m), x2: x(m), y1: pad.t, y2: H - pad.b, class: `p-mark ${cls}` });
    add("text", { x: x(m) + 3, y: pad.t + 9, class: `p-label ${cls}` }, label);
  };
  if (s.at) {
    const c = s.moved_m > 0 ? s.at_check || s.check : s.check;
    mark(s.at.m, c && c.straight && c.level && c.wide ? "start" : "start bad", "S");
  }
  (t.splits || []).forEach((p, k) => mark(p.m, "split", String(k + 1)));
  if (t.finish) mark(t.finish.m, "finish", "F");
  const cur = add("line", { x1: 0, x2: 0, y1: pad.t, y2: H - pad.b, class: "p-cursor", visibility: "hidden" });
  const tip = add("text", { x: 0, y: pad.t + 22, class: "p-tip", visibility: "hidden" }, "");
  build.profileAt = (i) => {
    if (i == null) {
      cur.setAttribute("visibility", "hidden");
      tip.setAttribute("visibility", "hidden");
      return;
    }
    const px = x(L_.m[i]);
    cur.setAttribute("x1", px);
    cur.setAttribute("x2", px);
    cur.setAttribute("visibility", "visible");
    tip.textContent = pointText(L_, i);
    tip.setAttribute("x", Math.min(px + 6, W - 330));
    tip.setAttribute("visibility", "visible");
  };
  svg.onmousemove = (e) => {
    const r = svg.getBoundingClientRect();
    const m = ((e.clientX - r.left - pad.l) / (W - pad.l - pad.r)) * len;
    let i = L_.m.findIndex((v2) => v2 >= m);
    if (i < 0) i = L_.m.length - 1;
    profileCursor(i);
  };
  svg.onmouseleave = () => profileCursor(null);
  svg.onclick = (e) => {
    const r = svg.getBoundingClientRect();
    const m = ((e.clientX - r.left - pad.l) / (W - pad.l - pad.r)) * len;
    let i = L_.m.findIndex((v2) => v2 >= m);
    if (i >= 0) map.panTo([L_.lat[i], L_.lon[i]]);
  };
  box.replaceChildren(svg);
}
function profileCursor(i) {
  const { v, layer } = build.profile || {};
  if (!v || !v.built) return;
  if (build.profileAt) build.profileAt(i);
  if (i == null) {
    if (build.cursor) layer.removeLayer(build.cursor);
    build.cursor = null;
    return;
  }
  const p = [v.line.lat[i], v.line.lon[i]];
  if (build.cursor && !layer.hasLayer(build.cursor)) build.cursor = null; // the layer was cleared meanwhile
  if (!build.cursor) build.cursor = L.circleMarker(p, { radius: 7, color: "#fff", weight: 3, fillColor: "#111", fillOpacity: 1, interactive: false }).addTo(layer);
  else build.cursor.setLatLng(p);
}
function redrawProfile() {
  const pr = build.profile;
  if ($("profile").hidden || document.body.classList.contains("no-profile") || !pr || !pr.v.built) return;
  if (state.stepNo === STEP.build && build.view && build.view.built) drawProfile(build.view);
  else if (state.stepNo === STEP.route || onTerrainStep()) drawProfile(pr.v, pr.layer); // Terrain and Props
}
new ResizeObserver(redrawProfile).observe($("map-wrap"));

// --- running a build ---
// what the build button does for a stage: "build" (nothing built yet), "update" (built, something changed since),
// "current" (up to date: nothing to run unless "Rebuild all steps" is ticked)
function buildNeed(label) {
  const s = build.states[label];
  if (!s || !s.file || s.state === "none" || s.state === "error") return "build";
  const o = state.outlines.find((x) => x.label === label);
  return s.state === "built" && !s.route_changed && !(o && o.edited) ? "current" : "update"; // an edit not saved yet too
}
// the 3D view of Pacenotes needs the Stage IR's terrain for the line as it is now; its calls come live from
// pacenote_view, so a Stage IR out of date only by the calls (or the menu, or the package) is enough
function ir3dNeed(label) {
  const s = build.states[label];
  if (!s || !s.file || s.state === "error" || !s.stage_ir || s.stage_ir === "missing") return true;
  const o = state.outlines.find((x) => x.label === label);
  return !!(s.route_changed || (o && o.edited) || (s.todo || []).some((k) => k !== "stage_ir" && k !== "package"));
}
function needTitle(label) {
  const s = build.states[label] || {};
  const need = buildNeed(label);
  if (need === "build") return "Build the stage from the project as saved (edits are saved first): LiDAR terrain, centre line, Stage IR";
  if (need === "current") return "Built and up to date. Tick Rebuild all steps to run every step again.";
  const what = s.route_changed ? "the route or its placemarks changed" : "something changed since the last build";
  return `Update: ${what}. Runs only what is out of date${s.todo && s.todo.length ? `: ${s.todo.join(", ")}` : ""}.`;
}
function updateBuildButtons() {
  const running = !!(build.job && build.job.running);
  const force = $("build-force").checked;
  const word = { build: "Build", update: "Update", current: "Rebuild" };
  // the selected stage
  const o = state.stage;
  const code = o ? codeOf(o) || "stage" : "stage";
  const need = o ? buildNeed(o.label) : "build";
  $("build-stage").textContent = need === "current" && !force ? `${code} up to date` : `${force ? "Rebuild" : word[need]} ${code}`;
  $("build-stage").title = o ? (force ? "Run every step again, even those that are up to date" : needTitle(o.label)) : "Pick a stage";
  $("build-stage").disabled = running || !o || (need === "current" && !force);
  // every stage of the file
  const needs = state.outlines.map((x) => buildNeed(x.label));
  const all = needs.includes("build") ? "build" : needs.includes("update") ? "update" : "current";
  $("build-all").textContent = all === "current" && !force ? "All up to date" : `${force ? "Rebuild" : word[all]} all`;
  $("build-all").title = force
    ? "Run every step of every stage again"
    : { build: "Build every stage of the file, one after the other (those built already: only what is out of date)", update: "Update every stage that changed, one after the other", current: "Every stage is built and up to date" }[all];
  $("build-all").disabled = running || !state.outlines.length || (all === "current" && !force);
  $("build-cancel").hidden = !running;
  $("build-cancel").disabled = !!(build.job && build.job.cancelling);
}

// targets: what to build (default every step); force: run the steps up to date too (default: Rebuild all steps)
async function startBuild(labels, targets = null, force = $("build-force").checked) {
  if (!labels.length) return;
  // the build reads the project as saved (the stages' route files): edits not saved are saved first
  if (anyEdits()) {
    if (!confirm("There are edits not saved. The build uses the project as saved.\n\nSave now, then build?")) return;
    await saveFile();
    if (anyEdits()) return; // not saved (cancelled or failed)
    labels = labels.filter((k) => state.outlines.some((o) => o.label === k));
    if (!labels.length) return;
  }
  try {
    build.job = await api("build", labels, state.opts, force, targets);
  } catch (e) {
    reportError(e.message);
    return;
  }
  setBusy(+1);
  $("build-errors").replaceChildren();
  updateBuildButtons();
  pollBuild();
  build.timer = setInterval(pollBuild, 700);
}

async function pollBuild() {
  let j;
  try {
    j = await window.pywebview.api.build_status();
  } catch (_) {
    return;
  }
  if (!j) return;
  build.job = j;
  const o = state.outlines.find((x) => x.stage_id === j.stage);
  const n = j.stages.indexOf(j.stage) + 1;
  const prog = j.progress ? ` ${j.progress[0]}/${j.progress[1]}` : "";
  if (j.running) {
    setStatus(
      `${j.cancelling ? "Stopping after this step: " : j.fetch ? "Fetching " : "Building "}${o ? shown(o) : j.stage}${j.stages.length > 1 ? ` (${n}/${j.stages.length})` : ""}: ${j.step || "…"}${prog}`
    );
  }
  $("build-progress").hidden = !j.running;
  if (j.running) {
    const total = j.progress ? j.progress[0] / Math.max(1, j.progress[1]) : null;
    $("build-bar").style.width = total == null ? "100%" : `${(total * 100).toFixed(0)}%`;
    $("build-bar").classList.toggle("indeterminate", total == null);
    $("build-progress-text").textContent = `${j.step || ""}${prog}`;
  }
  if (build.view && build.view.status && state.stage && state.stage.stage_id === j.stage) renderSteps(buildRows(build.view.status));
  if (state.stepNo === STEP.route) renderFetchSteps();
  updateBuildButtons();
  updateFetchButtons();
  if (!j.running) {
    clearInterval(build.timer);
    build.timer = null;
    setBusy(-1);
    const errs = Object.entries(j.errors);
    const word = (j.fetch ? { done: "Fetched", failed: "Fetch failed", cancelled: "Fetch stopped" } : { done: "Built", failed: "Build failed", cancelled: "Build stopped" })[j.state] || j.state;
    setStatus(`${word} in ${j.seconds} s${errs.length ? `: ${errs.map(([k, v]) => `${k}: ${v}`).join("; ")}` : ""}`);
    $("build-errors").replaceChildren(...errs.map(([k, v]) => el("div", { textContent: `${k}: ${v}` })));
    await refreshStates();
    refreshFetch();
    for (const k of Object.keys(lidarCache)) delete lidarCache[k]; // remade by the build
    if (state.stepNo === STEP.route) {
      fillAllLidar();
      loadFetchChecks();
    }
    if (state.stepNo === STEP.terrain && state.stage) terrain.select(state.stage, true); // the line measured again
    build.sf = build.pc = build.hs = build.cv = null;
    if (state.stepNo === STEP.build && state.stage) await loadBuilt(state.stage, !build.view || !build.view.built);
    const then = build.whenDone; // e.g. Pacenotes' 3D, waiting for its Stage IR
    build.whenDone = null;
    if (then) then(j);
  }
}

async function refreshStates() {
  if (!state.file) return;
  try {
    const r = await api("build_states", state.opts);
    build.states = r.stages;
    if (r.job && r.job.running && !build.timer) {
      build.job = r.job;
      setBusy(+1);
      build.timer = setInterval(pollBuild, 700);
    }
  } catch (e) {
    reportError(e.message);
    return;
  }
  updateBuildButtons();
  if (state.stepNo !== STEP.build) return;
  for (const li of $("tree").querySelectorAll("li[data-label]")) {
    const s = build.states[li.dataset.label];
    const span = li.querySelector(".bstate");
    if (!span || !s) continue;
    const st = s.route_changed && s.file && s.state !== "error" ? "changed" : s.state;
    span.textContent = { built: "✓", stale: "●", changed: "●", none: "○", error: "!" }[st] || "";
    span.className = `bstate b-${st}`;
    span.title = STATE_TITLES[st] + (s.error ? `: ${s.error}` : "");
  }
}

window.addEventListener("pywebviewready", () => {
  // the view switch over the map (and over the 3D view): centre line, Stage IR, 3D
  for (const b of document.querySelectorAll("#view-switch button")) {
    b.onclick = () => {
      build.show = b.dataset.show;
      for (const x of document.querySelectorAll("#view-switch button")) x.classList.toggle("on", x === b);
      applyShow();
    };
  }
  $("build-stage").onclick = () => state.stage && startBuild([state.stage.label]);
  // Build all / Update all: the stages with something to do (all of them with Rebuild all steps)
  $("build-all").onclick = () =>
    startBuild(state.outlines.filter((o) => $("build-force").checked || buildNeed(o.label) !== "current").map((o) => o.label));
  $("build-force").addEventListener("change", updateBuildButtons);
  $("build-cancel").onclick = async () => {
    await window.pywebview.api.build_cancel();
    pollBuild();
  };
});

// --- the Stage IR: what goes to the game ---
const IR_TIMING = { start: ["S", "#2e9d47"], time: [null, "#e08a00"], finish: ["F", "#d93025"] };

function renderIr(ir) {
  const box = $("build-ir");
  if (!ir || !ir.exists) {
    box.replaceChildren(el("div", { className: "muted", textContent: "Not made yet: the last build step (stage_ir) writes it." }));
    return;
  }
  const s = ir.summary;
  const mix = Object.entries(s.surface_mix || {}).map(([k, v]) => `${k} ${v} %`).join(" / ");
  const tiles = s.ground_tiles ? (s.ground_tiles.high || 0) + (s.ground_tiles.low || 0) : 0;
  const rows = [
    row("id", ir.variant + (ir.variants.length > 1 ? ` (also: ${ir.variants.filter((x) => x !== ir.variant).join(", ")})` : "")),
    row("timed", `${(s.length_m / 1000).toFixed(2)} km (${(s.total_distance_m / 1000).toFixed(2)} km of road)`),
    row("surfaces", mix || "–"),
    row("gates", `${s.gates}, every ${s.gate_spacing_m} m`),
    row("terrain", `${(s.collision_triangles / 1e6).toFixed(2)} M triangles; ground colour ${tiles} tiles`),
    row("calls", `${s.calls} pacenote calls`),
    row("made", new Date(ir.built_at * 1000).toLocaleString()),
  ];
  for (const x of ir.steep) {
    const bridged = ir.structures.some((b) => b.from_m < x.to && b.to_m > x.from);
    const d = el("div", {
      className: "where error",
      textContent: `Gates climb up to ${(x.max_grade * 100).toFixed(0)} % from ${km(x.from / 1000)} to ${km(x.to / 1000)} (from the line start)${bridged ? ": a bridged span" : ""}`,
    });
    d.onclick = () => x.coords.length && map.fitBounds(L.latLngBounds(x.coords.map(ll)).pad(0.3));
    rows.push(d);
  }
  const list = el(
    "ol",
    { className: "list calls" },
    ...ir.calls.map((c) => {
      const li = el("li", { className: "where" }, el("span", { className: "km", textContent: c.km.toFixed(2) }), el("span", { textContent: c.text }));
      li.onclick = () => map.setView(ll(c.at), Math.max(map.getZoom(), 17));
      return li;
    })
  );
  rows.push(el("details", {}, el("summary", { textContent: `Pacenote calls (${ir.calls.length})` }), list));
  box.replaceChildren(...rows);
}

function drawIr(ir, g = build.layer) {
  // surfaces under the road
  for (const s of ir.surfaces) {
    if (s.coords.length > 1) {
      L.polyline(s.coords.map(ll), { color: surfaceColor(s.surface), weight: 10, opacity: 0.55 })
        .bindTooltip(`${s.surface} (${s.code}) · ${km(s.from_km)}–${km(s.to_km)}`, { sticky: true })
        .addTo(g);
    }
  }
  for (const b of ir.structures) {
    if (b.coords.length > 1) {
      L.polyline(b.coords.map(ll), { color: "#8e44ad", weight: 18, opacity: 0.3 })
        .bindTooltip(`bridged span: the terrain dips ${b.depth_m.toFixed(1)} m under the road`, { sticky: true })
        .addTo(g);
    }
  }
  for (const x of ir.steep) {
    if (x.coords.length > 1) {
      L.polyline(x.coords.map(ll), { color: "#ff2fb4", weight: 6, dashArray: "6 6" })
        .bindTooltip(`steep gate steps: up to ${(x.max_grade * 100).toFixed(0)} %`, { sticky: true })
        .addTo(g);
    }
  }
  // the road as the game gets it: both edges and every gate (hidden while the edges are edited (W): the lines edited
  // are the ones to see, the last build's would only be in the way)
  const road = L.layerGroup();
  for (const side of ["left", "right"]) {
    L.polyline(ir.edges[side].map(ll), { color: "#1d2228", weight: 4, opacity: 0.7, interactive: false }).addTo(road);
    L.polyline(ir.edges[side].map(ll), { color: "#ffffff", weight: 2, opacity: 1, interactive: false }).addTo(road);
  }
  L.polyline(ir.gates.map(([a, b]) => [ll(a), ll(b)]), { color: "#1d2228", weight: 1, opacity: 0.5, interactive: false }).addTo(road);
  build.irRoad = { layer: road, group: g };
  if (!isOn(() => edgeEdit.on) && view.roadEdges !== false) road.addTo(g);
  for (const t of ir.timing) {
    const color = (IR_TIMING[t.type] || [null, "#888"])[1];
    const what = t.type === "time" ? `split ${t.split_id}` : t.type;
    L.polyline(t.line.map(ll), { color, weight: 6, opacity: 1 }).bindTooltip(`${what} gate · ${km(t.km)}`).addTo(g);
    const m = [(t.line[0][0] + t.line[1][0]) / 2, (t.line[0][1] + t.line[1][1]) / 2];
    mapBadge({ timing: t.type === "time" ? "split" : t.type, lon: m[0], lat: m[1] }, t.type === "time" ? t.split_id : null, {
      title: `${what} · ${km(t.km)}`,
    }).addTo(g);
  }
  for (const tr of ir.triggers) {
    L.polygon(tr.polygon.map(ll), { color: "#8e44ad", weight: 2, fillOpacity: 0.3 })
      .bindTooltip(`${tr.name}: the stop zone${tr.distance_from_finish != null ? `, ${fmtM(tr.distance_from_finish)} after the finish` : ""}`)
      .addTo(g);
  }
  for (const c of ir.calls) {
    L.marker(ll(c.at), {
      icon: L.divIcon({ className: "", html: `<div class="call-label">${c.text}</div>`, iconSize: null, iconAnchor: [0, 0] }),
      zIndexOffset: 500,
    })
      .bindTooltip(`call ${c.call} · ${km(c.km)} after the start`, { direction: "top", className: "mark-label" })
      .addTo(g);
  }
  const used = ir.surfaces.map((s) => s.surface).filter((s, i, a) => a.indexOf(s) === i);
  const sw = (color, text) => el("div", {}, el("span", { className: "swatch", style: `background:${color}` }), el("span", { textContent: text }));
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Stage IR" }),
    ...used.map((s) => sw(surfaceColor(s), s)),
    edgesToggle("road edges (gates: thin dark lines across)"),
    sw("#8e44ad", "bridged span, stop zone"),
    ...(ir.steep.length ? [sw("#ff2fb4", "steep gate steps (> 20 %)")] : [])
  );
  $("legend").hidden = false;
}

// the legend's road edges: shown or hidden, the Stage IR's and those drawn (W), kept as a view setting
function edgesToggle(text, colour = "#fff") {
  const box = el("input", { type: "checkbox", checked: view.roadEdges !== false });
  box.onchange = () => {
    view.roadEdges = box.checked;
    saveView();
    edgeEdit.applyShown();
    if (typeof applyEdges === "function") applyEdges(); // the 3D view's
  };
  return el("label", { className: "legend-toggle", title: "Show or hide the road's edges: the last build's, and those drawn by hand (W)" }, box, el("span", { className: "swatch", style: `background:${colour}` }), el("span", { textContent: text }));
}

// --- the point cloud: ground intensity along the route, with the centre line over it ---
async function drawPointcloud(v) {
  const o = state.stage;
  if (!o) return;
  if (!build.pc || build.pc.key !== o.label) {
    try {
      build.pc = { key: o.label, data: await api("pointcloud_view", o.label) };
    } catch (e) {
      reportError(e.message);
      return;
    }
  }
  if (state.stage !== o || build.show !== "pointcloud") return;
  const pc = build.pc.data;
  const g = build.layer;
  g.clearLayers();
  const sw = (color, text, dash) =>
    el("div", {}, el("span", { className: dash ? "dash" : "swatch", style: dash ? `border-color:${color}` : `background:${color}` }), el("span", { textContent: text }));
  if (!pc.exists) {
    $("legend").replaceChildren(
      el("div", { className: "legend-head", textContent: "Point cloud" }),
      el("div", { textContent: "Not read yet: Build reads it along the route (the pointcloud step)." })
    );
    $("legend").hidden = false;
    return;
  }
  for (const t of pc.tiles) L.imageOverlay(t.url, [t.south_west, t.north_east], { opacity: 0.9, interactive: false }).addTo(g);
  const ln = linesOver(g);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  const s = pc.stats || {};
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Ground intensity (LiDAR)" }),
    sw("#222", "dark: asphalt"),
    sw("#ddd", "light: grass, gravel, fields"),
    el("div", { className: "muted", textContent: "faint: under trees, from few ground points (2 m blocks); none: no ground point" }),
    el("div", { className: "legend-sep" }),
    ...roadRows(v),
    junctionRow(v),
    el("div", { className: "muted", textContent: `${s.route_km != null ? `${s.route_km} km of road, ${s.open_km} km open` : `${s.open_km} km of open road`} · ${(s.ground_points / 1e6).toFixed(1)} M ground points · ${((s.bytes || 0) / 1e6).toFixed(0)} MB read` })
  );
  $("legend").hidden = false;
}

// --- which line is the game's, and drawing it by hand in every map view ---
// The coloured (or yellow) line is the stage's line, the road the build uses; the Stage IR and the 3D view show what
// the last build made from it. It is refined here (L): the stage's line changes at once, Save keeps it.
build.pinEdit = false; // drawing the line by hand
build.pinLayer = L.layerGroup();

function viewNote(v) {
  const box = $("view-note");
  if (!v || !v.built || build.show === "3d") {
    box.hidden = true;
    return;
  }
  const what = {
    centreline: "The line (coloured by surface) is the road the build uses; the white lines are its edges.",
    terrain: "The line (coloured by surface) is the road the build uses, over the shaded LiDAR terrain.",
    pointcloud: "The line (coloured by surface) is the road the build uses; hold Space to hide it.",
    ir: "This is the Stage IR the last build made: what the builder makes the game mod from.",
  }[build.show];
  const parts = [what];
  if (!v.ir_current) {
    parts.push(build.show === "ir" ? "It was made from an older line (the line now is drawn over it): Update to remake it." : "The Stage IR was made from an older line: Update to remake it.");
  }
  box.textContent = parts.join(" ");
  box.classList.toggle("warn", !v.ir_current);
  box.hidden = false;
}

function renderChecks(v) {
  const box = $("build-checks");
  if (!v.built) {
    box.replaceChildren();
    return;
  }
  const head = el(
    "div",
    { className: "actions tight" },
    el("button", { id: "pin-edit", className: build.pinEdit ? "on" : "", textContent: build.pinEdit ? "Done" : "Draw the line (L)", title: "Refine the stage's line (the road): drag a vertex, drag a faint middle point to add one, right-click to delete. Works in every map view." }),
    ...(state.stage && state.stage.edited ? [el("span", { className: "muted", textContent: "edited: Save keeps it, Update builds from it" })] : [])
  );
  const kids = [head];
  if (build.pinEdit) kids.push(el("div", { className: "notice", textContent: "Drag a vertex onto the road (the two ends too: the line then starts or ends there), double-click one to round the line through it, drag a faint middle point to add one, right-click to delete (Ctrl+Z undoes). Pink vertices are the ones moved. The line is the road: Save keeps it, Update builds the stage from it." }));
  kids.push(...checkItems(v, true));
  box.replaceChildren(...kids);
  $("pin-edit").onclick = () => togglePins();
}

// the LiDAR suggestion's stretches and the stretches to check (the centre line step's), each shown on the map on a
// click; `use`: with a Use button on each suggestion (Build, where the line is refined)
function checkItems(v, use) {
  const kids = [];
  if (v.suggested && v.suggested.length) {
    kids.push(el("div", { className: "muted", textContent: "Where the LiDAR suggestion (blue dashed) differs from the line: check it against the aerial or the terrain view, and use it if it is right." }));
    kids.push(
      el(
        "ol",
        { className: "list checks-list" },
        ...v.suggested.map((g) => {
          const li = el(
            "li",
            { className: "where check-suggest", title: "Show on the map" },
            el("span", { className: "km", textContent: `${(g.from_m / 1000).toFixed(2)}` }),
            el("span", { className: "tag", textContent: "LiDAR" }),
            el("span", { textContent: `up to ${g.max_m} m beside the line, ${Math.round(g.to_m - g.from_m)} m long` })
          );
          if (use) {
            const b = el("button", { className: "use", textContent: "Use", title: "Make this stretch of the line follow the LiDAR suggestion (L edits it further; Save keeps it)" });
            b.onclick = (e) => {
              e.stopPropagation();
              useSuggestion(g.points);
            };
            li.append(b);
          }
          li.onclick = () => showCheck({ coords: g.points });
          return li;
        })
      )
    );
  }
  const label = { off: "LiDAR", low: "no road bed", trees: "under trees" };
  if (v.checks.length) {
    kids.push(
      el(
        "ol",
        { className: "list checks-list" },
        ...v.checks.map((c) => {
          const li = el(
            "li",
            { className: `where check-${c.kind}`, title: "Show on the map" },
            el("span", { className: "km", textContent: `${(c.from_m / 1000).toFixed(2)}` }),
            el("span", { className: "tag", textContent: label[c.kind] }),
            el("span", { textContent: c.text })
          );
          li.onclick = () => showCheck(c);
          return li;
        })
      )
    );
  } else kids.push(el("div", { className: "muted", textContent: "Nothing to check: the line stays with the road everywhere." }));
  return kids;
}

build.hl = L.layerGroup(); // the check shown: stays until another one is (or the stage changes)
function showCheck(c) {
  const pts = c.coords.map(ll);
  if (!pts.length) return;
  build.hl.clearLayers();
  if (!build.hl._map) build.hl.addTo(map);
  L.polyline(pts, { color: "#ff2fb4", weight: 14, opacity: 0.45, interactive: false }).addTo(build.hl);
  map.fitBounds(L.latLngBounds(pts).pad(0.6), { maxZoom: 18 });
}

// --- refining the line (L in Build) ---
// The stage's line (the route's, as in Route: the road) is shown as vertices: few where it is straight, more in bends
// (simplified from it). Drag a vertex, drag a faint middle point to add one, right-click to delete. Moved vertices are
// joined by a smooth curve (centripetal Catmull-Rom); between untouched vertices the line stays as it was. Each change
// goes into the line at once (an edit, as in Route): Save keeps it, Update builds from it.
const SIMPLIFY_M = 0.75; // m: how far the shown vertices may let the line stray
const MAX_GAP_M = 30; // m: longest gap between two shown vertices
const KEEP_M = 0.1; // m: the line is kept to this (as the project stores it)
build.verts = []; // [{lat, lon, touched, i}] (i: index in build.base of an untouched vertex), kept while editing
build.base = []; // the line ([lon, lat]) when editing started: the untouched stretches come from it
build.vertsKey = null; // the stage the list belongs to
build.undo = []; // earlier vertex lists
build.redo = []; // vertex lists Ctrl+Z went back from (Ctrl+Y), until the next edit

function metres(lat0) {
  const k = 111320;
  return (p) => [p.lon * k * Math.cos((lat0 * Math.PI) / 180), p.lat * k];
}

// Douglas-Peucker on points {lat, lon}, keeping a vertex at least every maxGap m
function simplify(pts, tol = SIMPLIFY_M, maxGap = MAX_GAP_M) {
  if (pts.length < 3) return pts.slice();
  const xy = pts.map(metres(pts[0].lat));
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack = [[0, pts.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    let worst = -1,
      wd = 0;
    const [ax, ay] = xy[a],
      [bx, by] = xy[b];
    const len = Math.hypot(bx - ax, by - ay) || 1e-9;
    for (let i = a + 1; i < b; i++) {
      const d = Math.abs((bx - ax) * (ay - xy[i][1]) - (ax - xy[i][0]) * (by - ay)) / len;
      if (d > wd) {
        wd = d;
        worst = i;
      }
    }
    if (worst > 0 && (wd > tol || len > maxGap)) {
      keep[worst] = 1;
      stack.push([a, worst], [worst, b]);
    } else if (len > maxGap && b - a > 1) {
      const mid = (a + b) >> 1;
      keep[mid] = 1;
      stack.push([a, mid], [mid, b]);
    }
  }
  return pts.filter((_, i) => keep[i]);
}

// the editable vertices of the line: simplified, each with its index in the line
function editVertices(line) {
  const pts = line.map(([lon, lat], i) => ({ lat, lon, touched: false, i }));
  return simplify(pts);
}

// a smooth curve through the vertices (centripetal Catmull-Rom), as [lat, lon]; `before` and `after`, the vertices
// beyond its ends (when there are), set its direction there: it leaves and joins the line around it without a corner
function curveThrough(verts, before = null, after = null) {
  if (verts.length < 2 || (verts.length < 3 && !before && !after)) return verts.map((p) => [p.lat, p.lon]);
  const m = metres(verts[0].lat);
  const xy = verts.map(m);
  const k = 111320,
    c = Math.cos((verts[0].lat * Math.PI) / 180);
  const P = [before ? m(before) : [2 * xy[0][0] - xy[1][0], 2 * xy[0][1] - xy[1][1]], ...xy, after ? m(after) : [2 * xy.at(-1)[0] - xy.at(-2)[0], 2 * xy.at(-1)[1] - xy.at(-2)[1]]];
  const lerp = (a, b, ta, tb, t) => [((tb - t) * a[0] + (t - ta) * b[0]) / (tb - ta), ((tb - t) * a[1] + (t - ta) * b[1]) / (tb - ta)];
  const out = [[verts[0].lat, verts[0].lon]];
  for (let i = 1; i < P.length - 2; i++) {
    const [p0, p1, p2, p3] = [P[i - 1], P[i], P[i + 1], P[i + 2]];
    const d = (a, b) => Math.sqrt(Math.hypot(b[0] - a[0], b[1] - a[1])) + 1e-9;
    const t0 = 0,
      t1 = t0 + d(p0, p1),
      t2 = t1 + d(p1, p2),
      t3 = t2 + d(p2, p3);
    const n = Math.max(2, Math.ceil(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 2)); // a point every ~2 m
    for (let s = 1; s <= n; s++) {
      const t = t1 + ((t2 - t1) * s) / n;
      const a1 = lerp(p0, p1, t0, t1, t),
        a2 = lerp(p1, p2, t1, t2, t),
        a3 = lerp(p2, p3, t2, t3, t);
      const b1 = lerp(a1, a2, t0, t2, t),
        b2 = lerp(a2, a3, t1, t3, t);
      const q = lerp(b1, b2, t1, t2, t);
      out.push([q[1] / k, q[0] / (k * c)]);
    }
  }
  return out;
}

// the whole line ([lon, lat]) from the vertices: the line as it was between untouched vertices, a smooth curve
// through each run of moved ones and the vertex either side of it (from the untouched vertex before those to the one
// after: the curve leaves the line and joins it again in its own direction, without a corner)
function lineOf(verts, base) {
  const bent = verts.map((p, i) => !!(p.touched || (verts[i - 1] && verts[i - 1].touched) || (verts[i + 1] && verts[i + 1].touched)));
  const out = [];
  const push = ([lon, lat]) => {
    const q = out.at(-1);
    if (!q || q[0] !== lon || q[1] !== lat) out.push([lon, lat]);
  };
  if (verts.length === 1) push([verts[0].lon, verts[0].lat]);
  let k = 0;
  while (k < verts.length - 1) {
    const a = verts[k],
      b = verts[k + 1];
    if (!bent[k] && !bent[k + 1] && a.i !== undefined && b.i !== undefined && b.i > a.i) {
      for (let i = a.i; i <= b.i; i++) push(base[i]); // untouched: the line as it was
      k++;
      continue;
    }
    let j = k + 1; // a curve from k through the moved vertices to the next untouched one (or the end)
    while (j < verts.length - 1 && bent[j]) j++;
    for (const [lat, lon] of curveThrough(verts.slice(k, j + 1), verts[k - 1], verts[j + 1])) push([lon, lat]);
    k = j;
  }
  return simplify(out.map(([lon, lat]) => ({ lat, lon })), KEEP_M, Infinity).map((p) => [p.lon, p.lat]);
}

let committing = false,
  queued = null;
async function commitRefined(coords) {
  const o = state.stage;
  if (!o) return;
  if (committing) {
    queued = coords; // after the one running: only the latest edit
    return;
  }
  committing = true;
  try {
    await api("set_line", o.label, coords);
    await refreshOutline(o);
    delete state.matched[o.label]; // Route matches it to the roads again
    if (state.stage === o && build.view) {
      renderBuilt(build.view); // the line now, over the last build's edges
      loadSidePreview(o); // its surface colours
    }
    refreshStates(); // Update for this stage, at once
    setStatus(`${shown(o)}: line refined (${coords.length} points) · Save keeps it; Update builds the stage from it`);
  } catch (e) {
    reportError(e.message);
  } finally {
    committing = false;
    if (queued) {
      const next = queued;
      queued = null;
      commitRefined(next);
    }
  }
}

function editVerts(change) {
  build.undo.push(build.verts.map((p) => ({ ...p })));
  build.redo = [];
  const verts = build.verts.map((p) => ({ ...p }));
  change(verts);
  build.verts = verts;
  drawPins(build.view);
  commitRefined(lineOf(verts, build.base));
}

// the LiDAR suggestion's stretch put into the line: the vertices between its ends replaced by its points
function useSuggestion(points) {
  const o = state.stage;
  if (!o) return;
  if (build.vertsKey !== o.label || !build.verts.length) startEditing(o);
  const near = (lon, lat) => {
    let best = 0,
      bd = Infinity;
    build.verts.forEach((p, i) => {
      const d = (p.lat - lat) ** 2 + ((p.lon - lon) * Math.cos((lat * Math.PI) / 180)) ** 2;
      if (d < bd) {
        bd = d;
        best = i;
      }
    });
    return best;
  };
  let a = near(points[0][0], points[0][1]),
    b = near(points.at(-1)[0], points.at(-1)[1]);
  let pts = points;
  if (a > b) {
    [a, b] = [b, a];
    pts = points.slice().reverse();
  }
  editVerts((vs) => vs.splice(a + 1, Math.max(0, b - a - 1), ...pts.slice(1, -1).map(([lon, lat]) => ({ lat, lon, touched: true }))));
}

function startEditing(o) {
  build.base = o.trace.map((c) => [...c]);
  build.verts = editVertices(build.base);
  build.vertsKey = o.label;
  build.undo = [];
  build.redo = [];
}

function drawPins(v) {
  build.pinLayer.clearLayers();
  if (!build.pinLayer._map) build.pinLayer.addTo(map);
  const o = state.stage;
  if (!o || build.show === "3d") return;
  if (!build.pinEdit) return; // the line itself is drawn with the road (fillRoad)
  if (build.vertsKey !== o.label || !build.verts.length) startEditing(o);
  const verts = build.verts;
  // the line as edited
  const shownLine = lineOf(verts, build.base).map(([lon, lat]) => [lat, lon]);
  L.polyline(shownLine, { color: "#1d2228", weight: 6, opacity: 0.5, interactive: false }).addTo(build.pinLayer);
  L.polyline(shownLine, { color: "#ff2fb4", weight: 3, opacity: 0.95, interactive: false }).addTo(build.pinLayer);
  const view = map.getBounds().pad(0.3);
  verts.forEach((p, i) => {
    if (!view.contains([p.lat, p.lon])) return;
    const end = i === 0 || i === verts.length - 1;
    const m = L.marker([p.lat, p.lon], {
      draggable: true, // the ends too: the line then starts or ends where they are dropped
      zIndexOffset: 2000,
      icon: L.divIcon({ className: "", html: `<div class="cl-vtx${p.touched ? " touched" : ""}${end ? " end" : ""}"></div>`, iconSize: [12, 12], iconAnchor: [6, 6] }),
    }).addTo(build.pinLayer);
    m.on("dragend", () => {
      const q = m.getLatLng();
      editVerts((vs) => Object.assign(vs[i], { lat: q.lat, lon: q.lng, touched: true }));
    });
    if (end) return; // an end stays (it can be moved, not removed)
    m.on("dblclick", (e) => {
      L.DomEvent.stop(e.originalEvent); // not the map's zoom
      if (!p.touched) editVerts((vs) => (vs[i].touched = true)); // where it is: the line rounded through it
    });
    m.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      editVerts((vs) => {
        vs.splice(i, 1);
        if (vs[i - 1]) vs[i - 1].touched = true;
        if (vs[i]) vs[i].touched = true;
      });
    });
  });
  for (let i = 0; i + 1 < verts.length; i++) {
    const a = verts[i],
      b = verts[i + 1];
    const mid = [(a.lat + b.lat) / 2, (a.lon + b.lon) / 2];
    if (!view.contains(mid)) continue;
    const h = L.marker(mid, {
      draggable: true,
      icon: L.divIcon({ className: "", html: '<div class="cl-mid"></div>', iconSize: [10, 10], iconAnchor: [5, 5] }),
    }).addTo(build.pinLayer);
    h.on("dragend", () => {
      const q = h.getLatLng();
      editVerts((vs) => vs.splice(i + 1, 0, { lat: q.lat, lon: q.lng, touched: true }));
    });
  }
}

async function undoManual() {
  const prev = build.undo.pop();
  if (!prev) return;
  build.redo.push(build.verts.map((p) => ({ ...p })));
  build.verts = prev;
  drawPins(build.view);
  await commitRefined(lineOf(prev, build.base));
}

async function redoManual() {
  const next = build.redo.pop();
  if (!next) return setStatus("Nothing to redo");
  build.undo.push(build.verts.map((p) => ({ ...p })));
  build.verts = next;
  drawPins(build.view);
  await commitRefined(lineOf(next, build.base));
}

function togglePins(on) {
  build.pinEdit = on === undefined ? !build.pinEdit : on;
  build.verts = []; // a fresh vertex list each time editing starts
  $("map").classList.toggle("pinning", build.pinEdit);
  if (build.view) {
    if (build.show !== "3d") drawBuilt(build.view);
    renderChecks(build.view);
    drawPins(build.view);
  }
  updateTools();
}

// only the vertices in view are shown: redraw them when the map moves
map.on("moveend", () => {
  if (state.stepNo === STEP.build && build.pinEdit && build.view) drawPins(build.view);
});

// the lines over a picture view (terrain, point cloud) in their own group: holding Space hides them, not the picture
build.lines = L.layerGroup();
function linesOver(g) {
  build.lines.clearLayers();
  build.lines.addTo(g);
  return build.lines;
}
const pictureView = () => ["terrain", "pointcloud", "canopy", "surface"].includes(build.show);
build.centre = L.layerGroup(); // the centre line view's coloured line and bridges (drawCentre)
// what holding Space hides in this view: the lines over a picture; the centre line and the side roads; else
// (empty) the whole layer
function peekGroups() {
  if (pictureView()) return [build.lines];
  if (build.show === "centreline") return [build.centre, toggles.junctions.group].filter(Boolean);
  return [];
}

// --- the road surface: the area grown from the OSM lines over the point cloud, on the point cloud ---
async function drawSurface(v) {
  const o = state.stage;
  if (!o) return;
  try {
    if (!build.sf || build.sf.key !== o.label) {
      setStatus(`${shown(o)}: drawing the road surface…`);
      build.sf = { key: o.label, data: await api("surface_view", o.label) };
      setStatus("");
    }
    if (!build.pc || build.pc.key !== o.label) build.pc = { key: o.label, data: await api("pointcloud_view", o.label) };
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (state.stage !== o || build.show !== "surface") return;
  const sf = build.sf.data,
    pc = build.pc.data;
  const g = build.layer;
  g.clearLayers();
  const sw = (color, text, dash) =>
    el("div", {}, el("span", { className: dash ? "dash" : "swatch", style: dash ? `border-color:${color}` : `background:${color}` }), el("span", { textContent: text }));
  if (!sf.exists) {
    $("legend").replaceChildren(el("div", { className: "legend-head", textContent: "Road surface" }), el("div", { textContent: "Not made yet: Update makes it (the surface step, from the point cloud)." }));
    $("legend").hidden = false;
    return;
  }
  if (pc.exists) for (const t of pc.tiles) L.imageOverlay(t.url, [t.south_west, t.north_east], { opacity: 0.9, interactive: false }).addTo(g);
  for (const t of sf.tiles) L.imageOverlay(t.url, [t.south_west, t.north_east], { opacity: 1, interactive: false }).addTo(g);
  // the lines over it (holding Space hides them, the surface stays): OSM, side roads, the centre line the build uses
  const ln = linesOver(g);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Road surface (first cut)" }),
    el("div", { className: "muted", textContent: `grown from the OSM lines over the point cloud · ${((sf.road_m2 || 0) / 10000).toFixed(2)} ha` }),
    ...(sf.surfaces || [{ surface: "road surface", color: "rgba(255,138,61,0.6)" }]).map((s) => sw(s.color, s.surface)),
    el("div", { className: "muted", textContent: "under trees (few ground points): a band along the line · yellow: the centre line (hold Space to hide the lines)" }),
    el("div", { className: "legend-sep" }),
    ...roadRows(v),
    junctionRow(v)
  );
  $("legend").hidden = false;
}

// --- the canopy: vegetation height along the route, with the stretches the build treats as road under trees ---
async function drawCanopy(v) {
  const o = state.stage;
  if (!o) return;
  if (!build.cv || build.cv.key !== o.label) {
    try {
      setStatus(`${shown(o)}: drawing the vegetation…`);
      build.cv = { key: o.label, data: await api("canopy_view", o.label) };
      setStatus("");
    } catch (e) {
      reportError(e.message);
      return;
    }
  }
  if (state.stage !== o || build.show !== "canopy") return;
  const cv = build.cv.data;
  const g = build.layer;
  g.clearLayers();
  const sw = (color, text, dash) =>
    el("div", {}, el("span", { className: dash ? "dash" : "swatch", style: dash ? `border-color:${color}` : `background:${color}` }), el("span", { textContent: text }));
  if (!cv.exists) {
    $("legend").replaceChildren(el("div", { className: "legend-head", textContent: "Canopy" }), el("div", { textContent: "Not fetched yet: Fetch gets it (the canopy step), where the country has its own LiDAR (France, Wales, Estonia)." }));
    $("legend").hidden = false;
    return;
  }
  for (const t of cv.tiles) L.imageOverlay(t.url, [t.south_west, t.north_east], { opacity: 1, interactive: false }).addTo(g);
  const ln = linesOver(g);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  let underKm = 0;
  if (v.built && !build.pinEdit) {
    const pts = v.line.lat.map((la, i) => [la, v.line.lon[i]]);
    // the stretches under trees (the centre line keeps near OSM there; the point cloud sees little)
    let a = -1;
    for (let i = 0; i <= pts.length; i++) {
      const on = i < pts.length && v.line.trees[i];
      if (on && a < 0) a = i;
      if (!on && a >= 0) {
        if (i - a > 1) {
          L.polyline(pts.slice(a, i), { color: "#0b3d17", weight: 9, opacity: 0.85, interactive: false }).addTo(ln);
          L.polyline(pts.slice(a, i), { color: "#9be15d", weight: 3, dashArray: "2 6", opacity: 1 })
            .bindTooltip(`under trees: ${km(v.line.m[a] / 1000)} to ${km(v.line.m[i - 1] / 1000)}`, { sticky: true })
            .addTo(ln);
          underKm += (v.line.m[i - 1] - v.line.m[a]) / 1000;
        }
        a = -1;
      }
    }
  }
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Canopy (LiDAR vegetation height)" }),
    el("div", { className: "muted", textContent: `${cv.res} m · ${cv.buffer_m} m either side · nothing drawn under ${cv.show_m} m (grass, crops)` }),
    sw("rgba(186,228,150,0.6)", `shrubs (under ${cv.tree_m} m)`),
    sw("rgb(95,160,80)", `trees (${cv.tree_m} m and taller)`),
    sw("rgb(18,92,34)", `tall trees (${cv.full_m} m and taller)`),
    el("div", { className: "legend-sep" }),
    ...roadRows(v),
    sw("#9be15d", `road under trees${underKm ? `: ${underKm.toFixed(2)} km` : ""}`, true),
    ...roadRows(v),
    junctionRow(v)
  );
  $("legend").hidden = false;
}

// --- the terrain: the LiDAR ground along the route, shaded (road cuts and banks show, also under trees) ---
async function drawTerrain(v) {
  const o = state.stage;
  if (!o) return;
  if (!build.hs || build.hs.key !== o.label) {
    try {
      setStatus(`${shown(o)}: shading the terrain…`);
      build.hs = { key: o.label, data: await api("terrain_view", o.label) };
      setStatus("");
    } catch (e) {
      reportError(e.message);
      return;
    }
  }
  if (state.stage !== o || build.show !== "terrain") return;
  const hs = build.hs.data;
  const g = build.layer;
  g.clearLayers();
  const sw = (color, text, dash) =>
    el("div", {}, el("span", { className: dash ? "dash" : "swatch", style: dash ? `border-color:${color}` : `background:${color}` }), el("span", { textContent: text }));
  if (!hs.exists) {
    $("legend").replaceChildren(el("div", { className: "legend-head", textContent: "Terrain" }), el("div", { textContent: "Not fetched yet: Build fetches it (the corridor step)." }));
    $("legend").hidden = false;
    return;
  }
  for (const t of hs.tiles) L.imageOverlay(t.url, [t.south_west, t.north_east], { opacity: 1, interactive: false }).addTo(g);
  const ln = linesOver(g);
  drawSuggestion(v, ln);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Terrain (LiDAR, shaded)" }),
    el("div", { className: "muted", textContent: `ground only: trees and buildings removed · ${hs.res} m · ${hs.buffer_m} m either side` }),
    el("div", { className: "legend-sep" }),
    ...roadRows(v),
    suggestionRow("LiDAR suggestion (where the terrain finds the road bed)"),
    junctionRow(v)
  );
  $("legend").hidden = false;
}

// the LiDAR suggestion over the map: where the terrain search finds the road bed (advice; "Use" takes a stretch)
const SUGGEST_COLOR = "#29b6f6";
function drawSuggestion(v, g) {
  const sg = toggleGroup("suggest", g);
  if (!v || !v.suggestion) return;
  const pts = v.suggestion.lat.map((la, i) => [la, v.suggestion.lon[i]]);
  L.polyline(pts, { color: "#1d2228", weight: 5, opacity: 0.5, interactive: false }).addTo(sg);
  L.polyline(pts, { color: SUGGEST_COLOR, weight: 2.5, dashArray: "6 5", opacity: 1 }).bindTooltip("LiDAR suggestion: where the terrain finds the road bed", { sticky: true }).addTo(sg);
}
const suggestionRow = (text) => toggleRow("suggest", SUGGEST_COLOR, text, "Show or hide the LiDAR suggestion on the map");

// junctions: each side road that leaves the route, its first metres from OSM (the junctions step); kept ones solid,
// paths and the like (off by default) dashed; a dot where the side road stops (the tape)
const JUNCTION_COLOR = "#ff8a3d";
// Build draws the side roads as they are now (Route's, edited or not: what the next Update uses), editable like
// in Route (a click: their settings); without them yet, those of the last build
function drawJunctions(v, g) {
  const jg = toggleGroup("junctions", g);
  const sr = state.preview && state.stage && state.preview.label === state.stage.label && state.preview.side_roads;
  if (sr) {
    sr.roads.forEach((r, i) => {
      const pts = r.coords.map(ll);
      const sel = sideSelected() === i;
      const len = cumulativeKm(r.coords).at(-1) * 1000;
      if (sel) L.polyline(pts, { color: "#ffffff", weight: 16, opacity: 0.85, interactive: false }).addTo(jg);
      L.polyline(pts, { color: SIDE_COLOR, weight: sel ? 9 : 7, opacity: 0.9, interactive: false }).addTo(jg);
      const line = L.polyline(pts, { color: r.surface ? surfaceColor(r.surface) : SIDE_COLOR, weight: sel ? 5 : 3.5, opacity: 1 })
        .bindTooltip(`Side road: ${r.name || "(no name)"} · ${r.surface || "no surface given"} · ${len.toFixed(0)} m · click for its settings (Update uses them)`, { sticky: true })
        .addTo(jg);
      line.on("click", (e) => {
        if (sideDraw.on) return; // drawing: the click is a point (the map takes it)
        L.DomEvent.stop(e);
        sideRoadPopup(e.latlng, i);
      });
      L.circleMarker(pts[pts.length - 1], { radius: 3, color: "#1d2228", weight: 1.5, fillColor: SIDE_COLOR, fillOpacity: 1, interactive: false }).addTo(jg);
    });
    return;
  }
  if (!v || !v.junctions) return;
  for (const r of v.junctions) {
    const pts = r.lat.map((la, i) => [la, r.lon[i]]);
    const name = r.name ? ` "${r.name}"` : "";
    const stop = { length: `taped ${r.length_m} m in`, junction: `${r.length_m} m, to the next junction`, end: `${r.length_m} m, where the road ends`, route: `${r.length_m} m, back to the route`, fork: `${r.length_m} m, to a fork`, joins: `${r.length_m} m, joins another side road`, branches: `${r.length_m} m, too many branches` }[r.stop];
    const tip = `Junction at ${km(r.m / 1000)}, ${r.side}: ${r.highway}${name}${r.acr_surface ? ` · ${r.acr_surface}` : ""} · ${stop}${r.enabled ? "" : " · off (not a road for cars)"}`;
    L.polyline(pts, { color: "#1d2228", weight: r.enabled ? 6 : 4, opacity: 0.6, interactive: false }).addTo(jg);
    L.polyline(pts, { color: r.enabled ? JUNCTION_COLOR : "#c8c8c8", weight: r.enabled ? 3.5 : 2, dashArray: r.enabled ? null : "3 4", opacity: 1 })
      .bindTooltip(tip, { sticky: true })
      .addTo(jg);
    if (r.enabled && r.stop === "length") {
      L.circleMarker(pts[pts.length - 1], { radius: 3, color: "#1d2228", weight: 1.5, fillColor: JUNCTION_COLOR, fillOpacity: 1 }).bindTooltip(tip).addTo(jg);
    }
  }
}
// the junctions layer drawn again in place (a side road changed in Build)
function redrawJunctions() {
  const t = toggles.junctions;
  if (!t.host) return;
  if (t.group) t.host.removeLayer(t.group);
  drawJunctions(build.view, t.host);
}
// Build edits the session's side roads too: they come with Route's preview of the stage
async function loadSidePreview(o) {
  try {
    const p = await api("preview", o.label, state.opts);
    if (state.stage !== o || state.stepNo !== STEP.build) return;
    state.preview = p;
    redrawJunctions();
    fillRoad();
  } catch (_) {} // the stage's roads not matched (no file yet): the last build's side roads stay
}
const junctionRow = (v) => {
  const sr = state.preview && state.stage && state.preview.label === state.stage.label && state.preview.side_roads;
  if (sr) return toggleRow("junctions", JUNCTION_COLOR, `side roads: ${sr.roads.length} (click one for its settings; Update uses them)`, "Show or hide the side roads on the map");
  const js = (v && v.junctions) || [];
  const n = new Set(js.map((r) => r.junction)).size;
  return toggleRow("junctions", JUNCTION_COLOR, `side roads at junctions (OSM, first 40 m): ${n} junctions, ${js.filter((r) => r.enabled).length} kept`, "Show or hide the side roads at the junctions on the map. Dashed: paths, found but off.");
};

// lines the legend shows or hides with a checkbox, without a redraw: each in its own group; view[key] is kept
// between runs (suggest: the LiDAR suggestion, osm: the OpenStreetMap road)
const toggles = { suggest: { group: null, host: null }, osm: { group: null, host: null }, junctions: { group: null, host: null } };
function toggleGroup(key, host) {
  const t = toggles[key];
  t.group = L.layerGroup();
  t.host = host;
  if (view[key] !== false) t.group.addTo(host);
  return t.group;
}
function toggleRow(key, color, text, title) {
  const box = el("input", { type: "checkbox", id: `legend-${key}`, checked: view[key] !== false });
  box.addEventListener("change", () => {
    view[key] = box.checked;
    saveView();
    const { group, host } = toggles[key];
    if (group && host) box.checked ? group.addTo(host) : host.removeLayer(group);
  });
  return el("label", { className: "legend-toggle", title }, box, el("span", { className: "dash", style: `border-color:${color}` }), el("span", { textContent: text }));
}
// the stage's line as it is now, when it differs from the last build (refined, or saved and not built yet): the map
// shows the last build, this blue dashed line is what Update builds from
function lineNow(v) {
  const o = state.stage;
  const behind = (v && v.status ? v.status : []).some((r) => (r.step === "route" || r.step === "centreline") && r.state !== "ok");
  return o && v && v.built && (v.route_changed || o.edited || behind) ? o.trace : null;
}
// --- the road: the stage's line as it is now, coloured by surface (its placemarks, as in Route), and its edges at the
// last build's LiDAR width (faded when the line changed since) ---
build.road = { group: null, v: null };
function drawRoad(v, host, edges = true) {
  build.road = { group: L.layerGroup().addTo(host), v, edges };
  fillRoad();
}
function fillRoad() {
  const { group: g, v, edges } = build.road;
  if (!g) return;
  g.clearLayers();
  const o = state.stage;
  if (!o || !v || !v.built || build.pinEdit) return;
  const stale = !!lineNow(v);
  if (stale) {
    // the line changed since the last build: its line white dashed (blue dashed is the LiDAR suggestion; the
    // edges come back with Update)
    const built = v.line.lat.map((la, i) => [la, v.line.lon[i]]);
    L.polyline(built, { color: "#1d2228", weight: 6, opacity: 0.75, interactive: false }).addTo(g);
    L.polyline(built, { color: "#ffffff", weight: 3, opacity: 1, dashArray: "8 6" }).bindTooltip("the last build's line", { sticky: true }).addTo(g);
  } else {
    for (const side of edges ? roadEdges(v.line) : []) {
      L.polyline(side, { color: "#1d2228", weight: 3, opacity: 0.5, interactive: false }).addTo(g);
      L.polyline(side, { color: "#ffffff", weight: 1.5, opacity: 1, interactive: false }).addTo(g);
    }
  }
  const p = state.preview;
  const segs = p && p.label === o.label && p.segments;
  if (!segs) {
    L.polyline(o.trace.map(ll), { color: "#1d2228", weight: 6, opacity: 0.6, interactive: false }).addTo(g);
    L.polyline(o.trace.map(ll), { color: "#ffd400", weight: 3, opacity: 1, interactive: false }).addTo(g);
    return;
  }
  for (const seg of segs) {
    const run = seg.style === "runup" || seg.style === "runout";
    L.polyline(seg.coords.map(ll), { color: run ? "#ffffff" : casingFor(surfaceColor(seg.style)), weight: run ? 5 : 7, opacity: 0.9, interactive: false }).addTo(g);
  }
  for (const seg of segs) {
    const run = seg.style === "runup" || seg.style === "runout";
    L.polyline(seg.coords.map(ll), { color: run ? RUN_COLOR : surfaceColor(seg.style), weight: run ? 3 : 4, dashArray: run ? "6 6" : null, opacity: 1, interactive: false }).addTo(g);
  }
}
// the edges of the built road ([[lat, lon], ...] left and right): its width either side of its line
function roadEdges(line) {
  const k = 111320,
    c = Math.cos((line.lat[0] * Math.PI) / 180);
  const n = line.lat.length,
    left = [],
    right = [];
  for (let i = 0; i < n; i++) {
    const i0 = Math.max(0, i - 1),
      i1 = Math.min(n - 1, i + 1);
    const dx = (line.lon[i1] - line.lon[i0]) * k * c,
      dy = (line.lat[i1] - line.lat[i0]) * k;
    const d = Math.hypot(dx, dy) || 1,
      h = line.width[i] / 2;
    const ex = (-dy / d) * h,
      ey = (dx / d) * h;
    left.push([line.lat[i] + ey / k, line.lon[i] + ex / (k * c)]);
    right.push([line.lat[i] - ey / k, line.lon[i] - ex / (k * c)]);
  }
  return [left, right];
}
const roadRows = (v) => {
  const row = (style, text) => el("div", {}, el("span", { className: "swatch", style }), el("span", { textContent: text }));
  return [
    row("background:linear-gradient(90deg,#fbc02d 50%,#8d6e63 50%)", "the line: the road the build uses, coloured by surface"),
    lineNow(v)
      ? row("background:repeating-linear-gradient(90deg,#fff 0 6px,#1d2228 6px 10px);height:3px", "white dashed: the last build's line; Update builds from the line now (and draws its edges)")
      : row("background:#fff;height:2px", "road edges: the LiDAR width"),
  ];
};
