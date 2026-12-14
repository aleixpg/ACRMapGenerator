"use strict";
// --- Fetch (Route): each stage's data, fetched around its line; where its line has none yet ---
state.fetch = {}; // stage label -> fetch_states() row: {state: none / update / current, missing: [[lon, lat], ...]...}
const fetchLayer = L.layerGroup().addTo(map);
let fetchTimer = null;
function refreshFetchSoon() {
  clearTimeout(fetchTimer);
  fetchTimer = setTimeout(refreshFetch, 500);
}
async function refreshFetch(tries = 3) {
  if (!state.file) return;
  try {
    state.fetch = (await api("fetch_states")).stages || {};
  } catch (e) {
    // e.g. while the project opens and its stages are matched to the roads: tried again, then said
    if (tries > 1) setTimeout(() => refreshFetch(tries - 1), 1500);
    else reportError(`What each stage's data covers could not be read: ${e.message}`);
    return;
  }
  updateFetchButtons();
  drawFetch();
  markFetch();
  renderFetchSteps();
  if (onTerrainStep()) terrain.markViews(); // its view switch waited for them (after a Save, an Open)
}
// the selected stage's data steps (Route), live while a fetch runs
// Route's views: each once the stage has what it is made from (Fetch; the road surface and the Stage IR: Build)
const VIEW_NEEDS = { terrain: "corridor", canopy: "canopy", pointcloud: "pointcloud", surface: "surface", rock: "centreline", ir: "stage_ir", "3d": "stage_ir" };
const VIEW_BUILT = ["surface", "rock", "ir", "3d"];
function updateRouteViews() {
  const o = state.stage;
  const f = o && state.fetch[o.label];
  for (const b of document.querySelectorAll("#route-views button")) {
    const k = b.dataset.lidar;
    if (!k) continue;
    const ok = !!(f && (f.have || []).includes(VIEW_NEEDS[k]));
    const none = !ok && !!(f && (f.none || []).includes(VIEW_NEEDS[k]));
    b.disabled = !ok;
    b.title = b.title.replace(/ \((?:Fetch first|Build first|no such data here yet)\)$/, "") + (ok ? "" : none ? " (no such data here yet)" : VIEW_BUILT.includes(k) ? " (Build first)" : " (Fetch first)");
    if (!ok && (k === "3d" ? state.route3d : map.hasLayer(lidarLayers[k]))) setRouteView("");
  }
}
function renderFetchSteps() {
  updateRouteViews();
  const o = state.stage;
  if (!o) $("fetch-checks").replaceChildren();
  const f = o && state.fetch[o.label];
  if (f && f.error) return $("fetch-steps").replaceChildren(el("li", { className: "error", textContent: f.error }));
  if (!f || !f.steps) return $("fetch-steps").replaceChildren(el("li", { className: "muted", textContent: o ? "…" : "" }));
  renderSteps(f.steps, $("fetch-steps"), o.stage_id);
}
// the selected stage's checks (Route): the LiDAR suggestion and the stretches to look at, from its last Fetch
const fetchCursor = L.layerGroup().addTo(map); // the elevation graph's place on the map (Route)
function hideProfile() {
  if ($("profile").hidden) return;
  $("profile").hidden = true;
  fetchCursor.clearLayers();
  build.cursor = null;
  map.invalidateSize();
}
// the mouse over the stage's road on the map: its place on the graph under the map (the line and the distance, as when
// the mouse is on the graph). Route, Terrain, Build: the elevation graph; Pacenotes: its timeline
const graphHover = { shown: false, raf: 0, at: null };
function graphLine() {
  if (document.body.classList.contains("no-profile")) return null;
  if (state.stepNo === STEP.notes) {
    const v = notes.view;
    if (notes.drive || $("notes-timeline").hidden || !v || !v.line || !notes.timelineHover) return null;
    return { n: v.line.length, at: (i) => [v.line[i][1], v.line[i][0]], show: (i) => notes.timelineHover(i == null ? null : i * 4) };
  }
  const pr = build.profile;
  if ($("profile").hidden || !pr || !pr.v.built || !build.profileAt) return null;
  const L_ = pr.v.line;
  return { n: L_.m.length, at: (i) => [L_.lat[i], L_.lon[i]], show: (i) => build.profileAt(i) };
}
function graphHoverAt(pt) {
  const g = graphLine();
  if (!g) return;
  let best = -1,
    bd = 14 * 14; // px: near enough to the road
  for (let i = 0; i < g.n; i++) {
    const q = map.latLngToContainerPoint(g.at(i));
    const d = (q.x - pt.x) ** 2 + (q.y - pt.y) ** 2;
    if (d < bd) [bd, best] = [d, i];
  }
  if (best >= 0) {
    g.show(best);
    graphHover.shown = true;
  } else if (graphHover.shown) {
    g.show(null);
    graphHover.shown = false;
  }
}
map.on("mousemove", (e) => {
  graphHover.at = e.containerPoint;
  if (!graphHover.raf)
    graphHover.raf = requestAnimationFrame(() => {
      graphHover.raf = 0;
      graphHoverAt(graphHover.at);
    });
});
map.on("mouseout", () => {
  if (!graphHover.shown) return;
  const g = graphLine();
  if (g) g.show(null);
  graphHover.shown = false;
});
// the selected stage's elevation graph in Terrain, as in Route (once fetched); Pacenotes has its timeline
async function stageProfile(o) {
  const here = () => onTerrainStep();
  if (!o) return hideProfile();
  try {
    const v = await api("built_view", o.label, state.opts);
    if (state.stage !== o || !here()) return;
    if (!v.built) return hideProfile();
    fetchCursor.clearLayers();
    build.cursor = null;
    drawProfile(v, fetchCursor);
  } catch (e) {
    hideProfile();
  }
}
async function loadFetchChecks() {
  const o = state.stage;
  const box = $("fetch-checks");
  build.hl.clearLayers();
  if (!o) {
    hideProfile();
    return box.replaceChildren();
  }
  try {
    const v = await api("built_view", o.label, state.opts);
    if (state.stage !== o || state.stepNo !== STEP.route) return;
    if (!v.built) {
      hideProfile();
      return box.replaceChildren(el("div", { className: "muted", textContent: "Fetch measures the line on the LiDAR: its checks and its elevation (under the map) show then." }));
    }
    fetchCursor.clearLayers();
    build.cursor = null;
    drawProfile(v, fetchCursor); // the elevation along it, under the map
    const kids = checkItems(v, false);
    if (lineNow(v)) kids.unshift(el("div", { className: "muted", textContent: "From the line as it was at the last Fetch: Fetch again for the line now." }));
    const note = imageryNote(o.label);
    if (note) kids.unshift(note);
    box.replaceChildren(...kids);
  } catch (e) {
    box.replaceChildren(el("div", { className: "error", textContent: e.message }));
  }
}
// stages whose imagery came from Sentinel-2 because their country's server failed at Fetch: whether that server
// answers now (asked in the background when the project opens and when a stage is selected; each server at most
// every 10 minutes). Where it does, Fetch has the sharper imagery to get: the buttons turn orange.
async function checkImagery(labels) {
  if (!labels.length) return;
  let r;
  try {
    r = await api("imagery_check", labels);
  } catch (e) {
    return; // a check only: nothing said
  }
  const back = Object.entries(r).filter(([, v]) => v.answers);
  const was = (label) => (state.fetch[label] && state.fetch[label].imagery_fallback) || {};
  if (!Object.keys(r).length || Object.entries(r).every(([k, v]) => was(k).answers === v.answers)) return;
  await refreshFetch();
  if (state.stepNo === STEP.route) loadFetchChecks();
  if (back.length) {
    const o = state.outlines.find((x) => x.label === back[0][0]);
    const f = was(back[0][0]);
    setStatus(`${f.title || back[0][1].failed} answers again: Fetch ${o ? shown(o) : "the stage"} for its sharper aerial imagery`);
  }
}
// the selected stage's note on its imagery when it came from Sentinel-2 instead of its country's
function imageryNote(label) {
  const fb = state.fetch[label] && state.fetch[label].imagery_fallback;
  if (!fb) return null;
  const was = `The aerial imagery is Sentinel-2's (10 m): ${fb.title} did not answer at the last Fetch.`;
  if (fb.answers) return el("div", { className: "notice", textContent: `${was} It answers again: Fetch gets its imagery (${Math.round(fb.res * 100)} cm).` });
  return el("div", { className: "muted", textContent: `${was} ${fb.answers === false ? "It does not answer now either; the app asks again when the stage is selected." : "Asking whether it answers now…"}` });
}
function fetchNeed(label) {
  const f = state.fetch[label];
  return f ? f.state : null; // null: not known yet
}
function updateFetchButtons() {
  if (!$("fetch-stage")) return;
  const running = !!(build.job && build.job.running);
  const o = state.stage;
  const code = o ? codeOf(o) || "stage" : "stage";
  const need = o ? fetchNeed(o.label) : null;
  $("fetch-stage").textContent = !o ? "Fetch" : need === "current" ? `${code} fetched` : `Fetch ${code}`;
  $("fetch-stage").disabled = running || !o || need === "current";
  const any = state.outlines.some((x) => fetchNeed(x.label) !== "current");
  $("fetch-all").textContent = any ? "Fetch all" : "All fetched";
  $("fetch-all").disabled = running || !state.outlines.length || !any;
  // something to fetch: the buttons stand out (orange, as the tree's ◐ and the map's red dashes say)
  $("fetch-stage").classList.toggle("todo", !$("fetch-stage").disabled);
  $("fetch-all").classList.toggle("todo", !$("fetch-all").disabled);
  $("fetch-cancel").hidden = !running;
}
// the stretches of the lines with no data yet: red dashes (the rest of each line has its data)
function drawFetch() {
  fetchLayer.clearLayers();
  if (state.stepNo !== STEP.route || !state.file) return;
  for (const o of state.outlines) {
    if (!state.visible.has(o.label)) continue;
    const f = state.fetch[o.label];
    for (const seg of (f && f.missing) || []) {
      if (seg.length < 2) continue;
      L.polyline(seg.map(ll), { color: "#1d2228", weight: 9, opacity: 0.45, interactive: false }).addTo(fetchLayer);
      L.polyline(seg.map(ll), { color: "#ff5252", weight: 5, opacity: 1, dashArray: "3 7" })
        .bindTooltip(`${shown(o)}: no data here yet: Fetch gets it`, { sticky: true })
        .addTo(fetchLayer);
    }
  }
}
function markFetch() {
  if (state.stepNo !== STEP.route) return;
  for (const li of $("tree").querySelectorAll("li[data-label]")) {
    const span = li.querySelector(".bstate");
    const s = fetchNeed(li.dataset.label);
    if (!span) continue;
    span.textContent = s === "none" ? "○" : s === "update" ? "◐" : "";
    span.className = `bstate f-${s}`;
    span.title = { none: "no data fetched yet: Fetch", update: "its data to fetch (again) where the line moved, or something changed: Fetch" }[s] || "";
  }
}
async function startFetch(labels) {
  if (!labels.length) return;
  // the fetch reads the project as saved (the stages' route files): edits not saved are saved first
  if (anyEdits()) {
    if (!confirm("There are edits not saved. Fetch gets the data for the project as saved.\n\nSave now, then fetch?")) return;
    await saveFile();
    if (anyEdits()) return;
    labels = labels.filter((k) => state.outlines.some((o) => o.label === k));
    if (!labels.length) return;
  }
  try {
    build.job = await api("fetch", labels, state.opts);
  } catch (e) {
    reportError(e.message);
    return;
  }
  setBusy(+1);
  updateFetchButtons();
  pollBuild();
  build.timer = setInterval(pollBuild, 700);
}

function drawOverview() {
  layers.overview.clearLayers();
  for (const o of state.outlines) {
    if (!state.visible.has(o.label)) continue;
    const selected = state.stage === o;
    if (selected && (state.stepNo === STEP.build ? build.view && build.view.built : state.preview)) continue; // drawn in detail
    if (selected && state.lineEdit && state.stepNo !== STEP.build) continue; // being edited: only the line edited shows
    // the line is the road: drawn as it is (matching to OSM only adds road names and surfaces)
    const line = L.polyline(o.trace.map(ll), {
      color: stageColor(o),
      weight: selected ? 5 : 4,
      opacity: state.stage && !selected ? (state.stepNo === STEP.build ? 0.25 : 0.35) : 0.9,
    })
      .bindTooltip(`${shown(o)} · ${km(o.length_km)}`, { sticky: true })
      .on("click", () => !measure.on && !state.edit && !state.lineEdit && !drawing.on && selectStage(o))
      .addTo(layers.overview);
    if (!state.stage) {
      for (const m of o.marks.filter((x) => x.timing === "start" || x.timing === "finish")) {
        mapBadge(m, null, { title: `${shown(o)}: ${m.name}` }).addTo(layers.overview);
      }
    }
    if (!state.stage) {
      const mid = o.trace[Math.floor(o.trace.length / 2)];
      L.tooltip({ permanent: true, direction: "center", className: "mark-label" })
        .setLatLng(ll(mid))
        .setContent(shown(o))
        .addTo(layers.overview);
    }
    line.bringToBack();
  }
  drawFetch(); // a stage shown or hidden: its stretches with no data too
}

// edits waiting to be saved: a stage's, or the location's
function anyEdits() {
  // edits, a route file opened that is not the project yet (Save writes it into the project), pacenotes and Terrain
  // choices not saved
  const f = state.file;
  return (
    state.outlines.some((x) => x.edited) ||
    !!(f && (f.location_edited || !f.saved || (f.pacenotes_unsaved || []).length || (f.terrain_unsaved || []).length))
  );
}

// the location panel: the KML document's name and description
function showLocation() {
  const f = state.file;
  if (!f) return;
  $("loc-name").value = f.location.name || "";
  $("loc-desc").value = f.description || "";
  const a = f.author || {};
  $("author-name").value = a.name || "";
  $("author-email").value = a.email || "";
  $("author-url").value = a.url || "";
  renderLicence();
  renderWeather(); // weather.js
  $("loc-meta").textContent = `id ${f.location.id}` + (f.location.country ? ` · country ${f.location.country} (from the position)` : " · country: set in the stage files");
  $("location-edit").hidden = false;
}

// the licence of the project's design: the project file's [project] licence, set at once (set_licence)
function renderLicence() {
  const f = state.file;
  const pick = $("loc-licence");
  const names = f.licences || [];
  pick.replaceChildren(el("option", { value: "", textContent: "None given" }), ...names.map((n) => el("option", { value: n, textContent: n })));
  pick.value = f.licence || "";
  pick.disabled = !f.project;
  pick.onchange = async () => {
    const r = await api("set_licence", pick.value);
    if (r && r.error) {
      alert(r.error);
      pick.value = f.licence || "";
      return;
    }
    state.file = r.file;
    setStatus(pick.value ? `Licence of the design: ${pick.value} · each stage's CREDITS.md names it` : "No licence given for the design");
  };
}

// the location panel's fields differ from what the app holds (typed, not applied yet)
function locationTyped() {
  const f = state.file;
  if (!f || $("location-edit").hidden) return false;
  const a = f.author || {};
  const norm = (s) => (s || "").trim();
  return (
    norm($("loc-name").value) !== norm(f.location.name) ||
    norm($("loc-desc").value) !== norm(f.description) ||
    norm($("author-name").value) !== norm(a.name) ||
    norm($("author-email").value) !== norm(a.email) ||
    norm($("author-url").value) !== norm(a.url)
  );
}

// the location panel's name, description and author into the app: when a field is left (or Enter), by Apply, and
// before saving; they wait for Save like every edit (a renamed location's folder moves then, after a question).
// false when it could not be
async function applyLocation() {
  if (!locationTyped()) return true;
  try {
    const renamed = $("loc-name").value.trim() !== (state.file.location.name || "").trim();
    await api("edit_author", $("author-name").value, $("author-email").value, $("author-url").value);
    const r = await api("edit_location", $("loc-name").value, $("loc-desc").value);
    state.file = r.file;
    if (renamed) {
      await reloadStages(null); // the stage ids follow the name
      showLocation();
    } else {
      buildTree();
      updateSave();
    }
    setStatus(state.file.location_edited ? "Location changed · Save (Ctrl+S) keeps it" : "");
    return true;
  } catch (e) {
    reportError(e.message);
    return false;
  }
}

function showAll(keepView = false) {
  if (onTerrainStep()) {
    state.stage = null;
    markSelected();
    terrain.none(keepView);
    return;
  }
  if (state.stepNo === STEP.notes) {
    state.stage = null;
    markSelected();
    notes.none(keepView);
    return;
  }
  if (state.stepNo === STEP.build) {
    state.stage = null;
    markSelected();
    showBuildNone();
    drawOverview();
    const all = state.outlines.filter((o) => state.visible.has(o.label)).flatMap((o) => o.trace.map(ll));
    if (all.length > 1 && !keepView) map.fitBounds(L.latLngBounds(all).pad(0.08));
    return;
  }
  $("location-edit").hidden = true;
  if (state.edit) toggleEdit(false);
  if (state.lineEdit) toggleLine(false);
  highlight.clearLayers();
  state.stage = null;
  state.preview = null;
  layers.route.clearLayers();
  layers.drawn.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  layers.side.clearLayers();
  $("legend").hidden = true;
  $("stage-box").hidden = true;
  $("toml-panel").hidden = true;
  markSelected();
  drawOverview();
  const pts = state.outlines.filter((o) => state.visible.has(o.label)).flatMap((o) => o.trace.map(ll));
  if (pts.length > 1 && !keepView) map.fitBounds(L.latLngBounds(pts).pad(0.08));
}
