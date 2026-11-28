// ACR Map Generator GUI page. Talks to Python through window.pywebview.api (gui/api.py).
//
// A route file is shown as a tree (location > stages > line and placemarks) and all its stages on the map at
// once ("overview"). Selecting a stage matches it to OSM roads (preview) and draws its route by surface on top.
"use strict";

const $ = (id) => document.getElementById(id);
function reportError(msg) {
  try {
    window.pywebview && window.pywebview.api.page_error(String(msg));
  } catch (_) {}
  const s = document.getElementById("status");
  if (s) s.textContent = "Error: " + msg;
}
window.addEventListener("error", (e) => reportError(`${e.message} (${e.filename}:${e.lineno})`));
window.addEventListener("unhandledrejection", (e) =>
  reportError(e.reason && e.reason.stack ? e.reason.stack : e.reason)
);

const state = {
  info: null,
  file: null, // open_file() result
  outlines: [], // per stage: label, stage_id, exists, line, length_km, trace, marks
  visible: new Set(), // stage labels shown on the map
  stage: null, // selected outline
  preview: null,
  matched: {}, // stage label -> route on OSM roads (lon, lat), once matched
  matching: 0, // bumps when a new file is opened: stops an old background run
  opts: { gravel: "GravelHard" },
};

const TIMING_COLORS = { start: "#2e9d47", split: "#e08a00", finish: "#d93025", stop: "#8e44ad" };
const RUN_COLOR = "#8a9099";
const STAGE_COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46a5a5", "#f032e6", "#9a6324", "#808000", "#000075"];

// --- map ---
const map = L.map("map", { zoomControl: true }).setView([46.5, 2.5], 6);
const IGN = (layer) =>
  "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&STYLE=normal&TILEMATRIXSET=PM" +
  `&LAYER=${layer}&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&FORMAT=image/jpeg`;
const bases = {
  OpenStreetMap: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "© OpenStreetMap contributors",
  }),
  "IGN aerial (France)": L.tileLayer(IGN("ORTHOIMAGERY.ORTHOPHOTOS"), {
    maxZoom: 19,
    attribution: "© IGN – BD ORTHO (Etalab 2.0)",
  }),
  "IGN infrared (France)": L.tileLayer(IGN("ORTHOIMAGERY.ORTHOPHOTOS.IRC"), {
    maxZoom: 19,
    attribution: "© IGN – BD ORTHO IRC (Etalab 2.0)",
  }),
};
bases.OpenStreetMap.addTo(map);
const layers = {
  overview: L.layerGroup().addTo(map), // every visible stage as drawn
  osm: L.layerGroup(), // OSM surfaces of the selected stage
  route: L.layerGroup().addTo(map), // the selected stage's route by surface
  marks: L.layerGroup().addTo(map), // the selected stage's placemarks
};
const highlight = L.layerGroup().addTo(map); // the stretch a clicked warning is about (not a toggle)

// --- tape measure ---
const measure = {
  on: false,
  points: [], // {latlng, km}: km along the selected route when snapped to it, else null
  layer: L.layerGroup().addTo(map),
  rubber: null,
  toggle() {
    this.on ? this.finish() : this.start();
  },
  start() {
    this.on = true;
    map.getContainer().classList.add("measuring");
    map.doubleClickZoom.disable();
    updateTools();
    setStatus("Measuring: click to add points (they snap to the selected route) · Backspace undo · Esc finish");
  },
  finish() {
    this.on = false;
    map.getContainer().classList.remove("measuring");
    map.doubleClickZoom.enable();
    if (this.rubber) map.removeLayer(this.rubber), (this.rubber = null);
    updateTools();
    setStatus("");
  },
  escape() {
    if (this.on) this.finish();
    else this.clear();
  },
  clear() {
    this.points = [];
    this.layer.clearLayers();
  },
  undo() {
    this.points.pop();
    this.draw();
  },
  snap(latlng) {
    // nearest point of the selected stage's route, if within 15 px
    const p = state.preview;
    if (!p) return { latlng, km: null };
    const cum = cumulativeKm(p.route);
    const at = map.latLngToLayerPoint(latlng);
    let best = -1,
      bd = Infinity;
    p.route.forEach((c, j) => {
      const d = map.latLngToLayerPoint(ll(c)).distanceTo(at);
      if (d < bd) (bd = d), (best = j);
    });
    return bd <= 15 ? { latlng: L.latLng(ll(p.route[best])), km: cum[best] } : { latlng, km: null };
  },
  add(latlng) {
    this.points.push(this.snap(latlng));
    this.draw();
  },
  draw() {
    this.layer.clearLayers();
    const pts = this.points;
    if (!pts.length) return;
    let total = 0;
    L.polyline(pts.map((q) => q.latlng), { color: "#111", weight: 5, opacity: 0.35 }).addTo(this.layer);
    L.polyline(pts.map((q) => q.latlng), { color: "#fff", weight: 2, dashArray: "6 5" }).addTo(this.layer);
    pts.forEach((q, i) => {
      L.circleMarker(q.latlng, { radius: q.km != null ? 6 : 4, color: "#111", weight: 2, fillColor: q.km != null ? "#ffd400" : "#fff", fillOpacity: 1 }).addTo(this.layer);
      if (i === 0) return;
      const a = pts[i - 1];
      const d = map.distance(a.latlng, q.latlng);
      total += d;
      const along = a.km != null && q.km != null ? Math.abs(q.km - a.km) * 1000 : null;
      const text = (along != null ? `${fmtM(along)} along the route · ` : "") + `${fmtM(d)} straight` + (i > 1 ? `<br>total ${fmtM(total)}` : "");
      // the label is a marker of its own (permanent tooltips can outlive their layer)
      L.marker(q.latlng, {
        interactive: false,
        icon: L.divIcon({ className: "", html: `<div class="measure-label">${text}</div>`, iconSize: null, iconAnchor: [0, 0] }),
      }).addTo(this.layer);
    });
  },
};
function fmtM(m) {
  return m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`;
}
map.on("click", (e) => measure.on && measure.add(e.latlng));
map.on("mousemove", (e) => {
  if (!measure.on || !measure.points.length) return;
  const last = measure.points[measure.points.length - 1].latlng;
  const q = measure.snap(e.latlng).latlng;
  if (!measure.rubber) measure.rubber = L.polyline([last, q], { color: "#fff", weight: 2, dashArray: "2 6", interactive: false }).addTo(map);
  measure.rubber.setLatLngs([last, q]);
  measure.rubber.bindTooltip(fmtM(map.distance(last, q)), { sticky: true, className: "measure-label" }).openTooltip(q);
});
L.control
  .layers(bases, {
    "All stages (as drawn)": layers.overview,
    "Surfaces from OSM": layers.osm,
    "Route by surface": layers.route,
    Placemarks: layers.marks,
  })
  .addTo(map);
L.control.scale({ imperial: false }).addTo(map);
new ResizeObserver(() => map.invalidateSize()).observe($("map-wrap"));
// the legend is a map control: stacked right above the scale, on the same left edge
const legendControl = L.control({ position: "bottomleft" });
legendControl.onAdd = () => {
  const d = $("legend");
  L.DomEvent.disableClickPropagation(d);
  return d;
};
legendControl.addTo(map);

// --- compare with the aerial: toggles and keys (R route, M marks, B background, hold Space to peek) ---
const baseNames = Object.keys(bases);
let baseIndex = 0;
map.on("baselayerchange", (e) => (baseIndex = baseNames.indexOf(e.name)));
function nextBase() {
  map.removeLayer(bases[baseNames[baseIndex]]);
  baseIndex = (baseIndex + 1) % baseNames.length;
  bases[baseNames[baseIndex]].addTo(map);
  map.fire("baselayerchange", { name: baseNames[baseIndex], layer: bases[baseNames[baseIndex]] });
  updateTools();
}
const routeOn = { value: true };
function setRoute(on) {
  routeOn.value = on;
  for (const g of [layers.route, layers.overview]) on ? g.addTo(map) : map.removeLayer(g);
  if (!on) map.removeLayer(layers.osm);
  updateTools();
}
function setMarks(on) {
  on ? layers.marks.addTo(map) : map.removeLayer(layers.marks);
  updateTools();
}
const Tools = L.Control.extend({
  options: { position: "topleft" },
  onAdd() {
    const d = L.DomUtil.create("div", "leaflet-bar map-tools");
    const mk = (id, text, title, fn) => {
      const b = L.DomUtil.create("a", "", d);
      b.id = id;
      b.href = "#";
      b.textContent = text;
      b.title = title;
      L.DomEvent.on(b, "click", (e) => {
        L.DomEvent.preventDefault(e);
        fn();
      });
    };
    mk("tool-route", "R", "Route by surface on/off (R)", () => setRoute(!map.hasLayer(layers.route)));
    mk("tool-marks", "M", "Placemarks on/off (M)", () => setMarks(!map.hasLayer(layers.marks)));
    mk("tool-base", "B", "Next background (B): OpenStreetMap, IGN aerial, IGN infrared", nextBase);
    mk("tool-measure", "D", "Measure distances (D). Click to add points; near the selected route they snap to it and the distance along the route is shown too. Backspace: undo, Esc: finish, Esc again: clear", () => measure.toggle());
    L.DomEvent.disableClickPropagation(d);
    return d;
  },
});
new Tools().addTo(map);
function updateTools() {
  const set = (id, on) => {
    const b = document.getElementById(id);
    if (b) b.classList.toggle("off", !on);
  };
  set("tool-route", map.hasLayer(layers.route));
  set("tool-marks", map.hasLayer(layers.marks));
  const mb = document.getElementById("tool-measure");
  if (mb) mb.classList.toggle("active", measure.on);
  const b = document.getElementById("tool-base");
  if (b) b.title = `Background: ${baseNames[baseIndex]} (B for the next)`;
}
let peek = null; // overlays hidden while Space is held
document.addEventListener("keydown", (e) => {
  const inField = e.target instanceof Element && e.target.closest("input, select, textarea");
  if (inField || e.ctrlKey || e.altKey || e.metaKey) return;
  const k = e.key.toLowerCase();
  if (k === " ") {
    e.preventDefault();
    if (!peek) {
      peek = [...Object.values(layers), highlight].filter((g) => map.hasLayer(g));
      peek.forEach((g) => map.removeLayer(g));
    }
  } else if (!e.repeat && k === "r") setRoute(!map.hasLayer(layers.route));
  else if (!e.repeat && k === "m") setMarks(!map.hasLayer(layers.marks));
  else if (!e.repeat && k === "b") nextBase();
  else if (!e.repeat && k === "d") measure.toggle();
  else if (k === "escape" && (measure.on || measure.points.length)) measure.escape();
  else if (k === "backspace" && measure.on) {
    e.preventDefault();
    measure.undo();
  }
});
document.addEventListener("keyup", (e) => {
  if (e.key === " ") e.preventDefault();
  if (e.key === " " && peek) {
    peek.forEach((g) => g.addTo(map));
    peek = null;
  }
});
updateTools();

const ll = (c) => [c[1], c[0]];
function surfaceColor(name) {
  const s = state.info && state.info.surfaces.find((x) => x.name === name);
  return s ? s.color : "#2e7dff";
}
function stageColor(o) {
  return STAGE_COLORS[state.outlines.indexOf(o) % STAGE_COLORS.length];
}
function markColor(m) {
  return m.timing ? TIMING_COLORS[m.timing] : surfaceColor(m.surface);
}

// badges: S / 1 / 2 / F, a STOP octagon, yellow surface tags (TS = TarmacSmooth, GF = GravelFine, ...)
function abbrev(name) {
  const caps = (name || "?").match(/[A-Z]/g);
  return caps ? caps.join("") : name.slice(0, 2);
}
function splitNumbers(marks) {
  let n = 0;
  return marks.map((m) => (m.timing === "split" ? ++n : null));
}
function badgeSpec(m, n) {
  if (m.timing === "start") return { cls: "round", text: "S", bg: TIMING_COLORS.start, size: [24, 24] };
  if (m.timing === "split") return { cls: "round", text: String(n || "·"), bg: TIMING_COLORS.split, size: [24, 24] };
  if (m.timing === "finish") return { cls: "round", text: "F", bg: TIMING_COLORS.finish, size: [24, 24] };
  if (m.timing === "stop") return { cls: "stop", text: "STOP", bg: null, size: [30, 30] };
  const text = abbrev(m.surface);
  return { cls: "surface", text, bg: null, size: [Math.max(22, 10 + 8 * text.length), 18] };
}
function markTitle(m, k) {
  const what = [m.timing, m.surface].filter(Boolean).join(" + ");
  return `${m.name}${what && what !== m.name ? ` (${what})` : ""}${k != null ? ` · ${km(k)}` : ""}`;
}
function mapBadge(m, n, { osm = false, title = null, opacity = 1 } = {}) {
  const b = badgeSpec(m, n);
  const style = b.bg ? `background:${b.bg}` : "";
  return L.marker([m.lat, m.lon], {
    opacity,
    zIndexOffset: m.timing ? 1000 : 0,
    icon: L.divIcon({
      className: "",
      html: `<div class="badge ${b.cls}${osm ? " osm" : ""}" style="${style}">${b.text}</div>`,
      iconSize: b.size,
      iconAnchor: [b.size[0] / 2, b.size[1] / 2],
    }),
  }).bindTooltip(title || markTitle(m), { direction: "top", offset: [0, -b.size[1] / 2], className: "mark-label" });
}
function treeBadge(m, n) {
  const b = badgeSpec(m, n);
  return el("span", {
    className: `tbadge ${b.cls === "round" ? "" : b.cls}`,
    style: b.bg ? `background:${b.bg}` : "",
    textContent: b.cls === "stop" ? "STOP" : b.text,
  });
}

// --- helpers ---
async function api(name, ...args) {
  const r = await window.pywebview.api[name](...args);
  if (r && r.error) throw new Error(r.error);
  return r;
}
function setStatus(text) {
  $("status").textContent = text || "";
}
function el(tag, props = {}, ...children) {
  const e = Object.assign(document.createElement(tag), props);
  for (const c of children) if (c != null) e.append(c);
  return e;
}
const km = (v) => `${v.toFixed(2)} km`;
let logTimer = null;
function pollLog(on) {
  clearInterval(logTimer);
  const pull = async () => {
    try {
      const r = await api("log");
      if (r.lines.length) {
        $("log").textContent += r.lines.join("\n") + "\n";
        $("log").scrollTop = $("log").scrollHeight;
      }
    } catch (_) {}
  };
  if (on) logTimer = setInterval(pull, 500);
  else pull();
}
function cumulativeKm(coords) {
  const out = [0];
  for (let i = 1; i < coords.length; i++) out.push(out[i - 1] + map.distance(ll(coords[i - 1]), ll(coords[i])) / 1000);
  return out;
}
function roadAt(runs, k) {
  const r = runs.find((x) => k >= x.from_km && k <= x.to_km);
  return r ? r.road : "";
}

// --- resizable side panel ---
(function splitter() {
  const KEY = "acrmg.aside";
  try {
    const w = localStorage.getItem(KEY);
    if (w) document.documentElement.style.setProperty("--aside-w", w);
  } catch (_) {}
  const bar = $("splitter");
  bar.addEventListener("mousedown", (e) => {
    e.preventDefault();
    bar.classList.add("drag");
    document.body.classList.add("resizing");
    const move = (ev) => {
      const w = Math.max(240, Math.min(ev.clientX, window.innerWidth * 0.7));
      document.documentElement.style.setProperty("--aside-w", `${w}px`);
    };
    const up = () => {
      bar.classList.remove("drag");
      document.body.classList.remove("resizing");
      removeEventListener("mousemove", move);
      removeEventListener("mouseup", up);
      try {
        localStorage.setItem(KEY, getComputedStyle(document.documentElement).getPropertyValue("--aside-w"));
      } catch (_) {}
    };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  });
})();

// --- file: tree and overview ---
async function openFile(result) {
  if (!result) return;
  state.file = result;
  state.stage = null;
  state.preview = null;
  $("file").textContent = result.file;
  $("file").classList.remove("muted");
  $("stage-box").hidden = true;
  $("toml-panel").hidden = true;
  state.outlines = (await api("outlines")).stages;
  state.visible = new Set(state.outlines.map((o) => o.label));
  state.matched = {};
  buildTree();
  showAll();
  matchAll();
}

// every stage matched to OSM roads in the background, one after the other, so the overview shows road shapes
async function matchAll() {
  const run = ++state.matching;
  const todo = state.outlines.filter((o) => !state.matched[o.label]);
  for (let i = 0; i < todo.length; i++) {
    if (run !== state.matching) return;
    const o = todo[i];
    if (!state.stage) setStatus(`Matching all stages to OSM roads: ${i + 1}/${todo.length} (${o.label})…`);
    try {
      const p = await api("preview", o.label, state.opts);
      state.matched[o.label] = p.route;
      if (run === state.matching) drawOverview();
    } catch (e) {
      reportError(`${o.label}: ${e.message}`);
    }
  }
  if (run === state.matching && !state.stage) setStatus("");
}

function buildTree() {
  const loc = state.file.location;
  const tree = $("tree");
  tree.replaceChildren();
  const root = el(
    "li",
    {},
    el(
      "div",
      { className: "node root", title: `location id ${loc.id}` + (loc.country ? ` · ${loc.country}` : "") },
      el("span", { className: "icon", textContent: "📁" }),
      el("span", { className: "name", textContent: loc.name || loc.id }),
      el("span", { className: "info", textContent: loc.country || "" })
    )
  );
  root.firstChild.onclick = showAll;
  const stages = el("ul");
  for (const o of state.outlines) stages.append(stageNode(o));
  root.append(stages);
  tree.append(root);
  $("tree-box").hidden = false;
}

function stageNode(o) {
  const li = el("li", { className: "collapsed" });
  li.dataset.label = o.label;
  const twisty = el("span", { className: "twisty", textContent: "▶" });
  const box = el("input", { type: "checkbox", checked: state.visible.has(o.label), title: "Show on the map" });
  const head = el(
    "div",
    { className: "node stage", title: `stages/${o.stage_id}.toml` + (o.exists ? " (exists)" : " (new)") },
    twisty,
    box,
    el("span", { className: "lineicon", style: `background:${stageColor(o)}` }),
    el("span", { className: "name", textContent: o.label }),
    el("span", { className: "info", textContent: `${km(o.length_km)}${o.exists ? " · ✎" : ""}` })
  );
  twisty.onclick = (e) => {
    e.stopPropagation();
    li.classList.toggle("collapsed");
    twisty.textContent = li.classList.contains("collapsed") ? "▶" : "▼";
  };
  box.onclick = (e) => e.stopPropagation();
  box.onchange = () => {
    if (box.checked) state.visible.add(o.label);
    else state.visible.delete(o.label);
    drawOverview();
  };
  head.onclick = () => selectStage(o);
  li.append(head);

  const kids = el("ul");
  const line = el(
    "div",
    { className: "node", title: "the drawn line" },
    el("span", { className: "twisty" }),
    el("span", { className: "lineicon", style: `background:${stageColor(o)}` }),
    el("span", { className: "name", textContent: `line · ${o.trace.length} points` }),
    el("span", { className: "info", textContent: km(o.length_km) })
  );
  line.onclick = () => map.fitBounds(L.latLngBounds(o.trace.map(ll)).pad(0.08));
  kids.append(el("li", {}, line));
  const nums = splitNumbers(o.marks);
  o.marks.forEach((m, i) => {
    const what = [m.timing, m.surface].filter(Boolean).join(" + ");
    const node = el(
      "div",
      { className: "node", title: what },
      el("span", { className: "twisty" }),
      treeBadge(m, nums[i]),
      el("span", { className: "name", textContent: m.name }),
      el("span", { className: "info", textContent: what !== m.name ? what : "" })
    );
    node.onclick = () => map.setView([m.lat, m.lon], Math.max(map.getZoom(), 16));
    kids.append(el("li", {}, node));
  });
  for (const n of o.unknown) {
    kids.append(
      el(
        "li",
        {},
        el(
          "div",
          { className: "node", title: "not a placemark name: ignored" },
          el("span", { className: "twisty" }),
          el("span", { className: "icon", textContent: "?" }),
          el("span", { className: "name muted", textContent: n })
        )
      )
    );
  }
  li.append(kids);
  return li;
}

function markSelected() {
  for (const li of $("tree").querySelectorAll("li[data-label]")) {
    li.firstChild.classList.toggle("sel", !!state.stage && li.dataset.label === state.stage.label);
  }
}

function drawOverview() {
  layers.overview.clearLayers();
  for (const o of state.outlines) {
    if (!state.visible.has(o.label)) continue;
    const selected = state.stage === o;
    if (selected && state.preview) continue; // drawn in detail
    const onRoads = state.matched[o.label];
    const line = L.polyline((onRoads || o.trace).map(ll), {
      color: stageColor(o),
      weight: selected ? 5 : 4,
      opacity: state.stage && !selected ? 0.35 : 0.9,
      dashArray: onRoads ? null : "6 6",
    })
      .bindTooltip(`${o.label} · ${km(o.length_km)}${onRoads ? "" : " (as drawn; matching to OSM roads…)"}`, { sticky: true })
      .on("click", () => !measure.on && selectStage(o))
      .addTo(layers.overview);
    if (!state.stage) {
      for (const m of o.marks.filter((x) => x.timing === "start" || x.timing === "finish")) {
        mapBadge(m, null, { title: `${o.label}: ${m.name}` }).addTo(layers.overview);
      }
    }
    if (!state.stage) {
      const mid = o.trace[Math.floor(o.trace.length / 2)];
      L.tooltip({ permanent: true, direction: "center", className: "mark-label" })
        .setLatLng(ll(mid))
        .setContent(o.label)
        .addTo(layers.overview);
    }
    line.bringToBack();
  }
}

function showAll() {
  highlight.clearLayers();
  state.stage = null;
  state.preview = null;
  layers.route.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  $("legend").hidden = true;
  $("stage-box").hidden = true;
  $("toml-panel").hidden = true;
  markSelected();
  drawOverview();
  const pts = state.outlines.filter((o) => state.visible.has(o.label)).flatMap((o) => o.trace.map(ll));
  if (pts.length > 1) map.fitBounds(L.latLngBounds(pts).pad(0.08));
}

// --- one stage ---
async function selectStage(o) {
  highlight.clearLayers();
  state.stage = o;
  state.preview = null;
  state.visible.add(o.label);
  const li = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (li) li.querySelector("input").checked = true;
  markSelected();
  layers.route.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  $("legend").hidden = true;
  drawOverview();
  const nums = splitNumbers(o.marks);
  o.marks.forEach((m, i) => mapBadge(m, nums[i]).addTo(layers.marks));
  map.fitBounds(L.latLngBounds(o.trace.map(ll)).pad(0.08));
  await loadPreview();
}

async function loadPreview() {
  const o = state.stage;
  setStatus(`Matching ${o.label} to OSM roads… (the first time downloads them: up to a minute)`);
  $("stage-box").hidden = false;
  $("stage-title").textContent = o.label;
  stageMeta([["file", `stages/${o.stage_id}.toml`], ["route", "matching to OSM roads…"]]);
  $("errors").replaceChildren();
  pollLog(true);
  try {
    const p = await api("preview", o.label, state.opts);
    state.matched[o.label] = p.route;
    if (state.stage !== o) return; // another stage was chosen meanwhile
    state.preview = p;
    render(p);
    setStatus("");
  } catch (e) {
    if (state.stage !== o) return;
    setStatus("");
    reportError(e.message);
    $("errors").replaceChildren(el("div", { textContent: e.message }));
  } finally {
    pollLog(false);
  }
}

// a warning or error; with a place along the route (from_km, to_km) it is a link that shows it on the map
function noteItem(tag, n) {
  const item = el(tag, { textContent: n.text });
  if (n.from_km != null) {
    item.classList.add("where");
    item.title = n.from_km === n.to_km ? `Show on the map: ${km(n.from_km)}` : `Show on the map: ${km(n.from_km)} to ${km(n.to_km)}`;
    item.onclick = () => {
      for (const x of document.querySelectorAll(".where.on")) x.classList.remove("on");
      item.classList.add("on");
      showStretch(n.from_km, n.to_km);
    };
  }
  return item;
}

function showStretch(a, b) {
  const p = state.preview;
  if (!p) return;
  highlight.clearLayers();
  const cum = cumulativeKm(p.route);
  const at = (k) => {
    let j = cum.findIndex((c) => c >= k);
    if (j < 0) j = cum.length - 1;
    return ll(p.route[j]);
  };
  if (b - a < 0.02) {
    // a point: a ring around it
    const c = at(a);
    L.circleMarker(c, { radius: 22, color: "#ff2fb4", weight: 4, fill: false, className: "pulse" }).addTo(highlight);
    map.setView(c, Math.max(map.getZoom(), 17));
    return;
  }
  const pts = p.route.filter((_, j) => cum[j] >= a && cum[j] <= b).map(ll);
  const line = [at(a), ...pts, at(b)];
  L.polyline(line, { color: "#ff2fb4", weight: 16, opacity: 0.45, lineCap: "round" }).addTo(highlight);
  L.polyline(line, { color: "#ff2fb4", weight: 3, opacity: 1, dashArray: "2 6" }).addTo(highlight);
  for (const c of [line[0], line[line.length - 1]]) {
    L.circleMarker(c, { radius: 6, color: "#fff", weight: 2, fillColor: "#ff2fb4", fillOpacity: 1 }).addTo(highlight);
  }
  map.fitBounds(L.latLngBounds(line).pad(0.35), { maxZoom: 18 });
}

function stageMeta(rows) {
  $("stage-meta").replaceChildren(
    ...rows.map(([k, v]) => el("div", { className: "meta-row" }, el("span", { className: "k", textContent: k }), el("span", { textContent: v })))
  );
}

function render(p) {
  $("stage-box").hidden = false;
  $("written").textContent = "";
  $("stage-title").textContent = p.label;
  const timedKm = (() => {
    const s = p.marks.find((m) => m.timing === "start"), f = p.marks.find((m) => m.timing === "finish");
    return s && f ? km(f.km - s.km) : null;
  })();
  stageMeta([
    ["file", `stages/${p.stage_id}.toml` + (state.stage.exists ? " (exists)" : " (new)")],
    ["route", `${km(p.route_km)} on OSM roads` + (timedKm ? `, timed ${timedKm}` : "")],
    ["roads", p.roads.join(", ") || "no numbered roads"],
  ]);
  $("errors").replaceChildren(...p.errors.map((n) => noteItem("div", n)));
  $("write").disabled = p.errors.length > 0;

  const sp = p.surfaces;
  const from = {
    placemarks: "from the placemarks",
    "--surface": "one surface for the stage",
    OSM: "from OSM (no surface placemarks)",
  };
  $("surface-source").textContent = from[sp.source] || sp.source;
  $("gravel").disabled = sp.source !== "OSM";
  const items = [{ km: 0, surface: sp.start, note: sp.start_note }, ...sp.changes];
  $("surface-list").replaceChildren(
    ...items.map((c) =>
      el(
        "li",
        { title: c.note },
        el("span", { className: "km", textContent: c.km.toFixed(2) }),
        treeBadge({ surface: c.surface }),
        el("span", { textContent: c.surface })
      )
    )
  );

  const timed = p.marks.filter((m) => m.timing);
  const tnums = splitNumbers(timed);
  $("marks").replaceChildren(
    ...(timed.length
      ? timed.map((m, i) =>
          el(
            "li",
            {},
            el("span", { className: "km", textContent: m.km.toFixed(2) }),
            treeBadge(m, tnums[i]),
            el("span", { textContent: m.timing + (m.name !== m.timing ? ` (${m.name})` : "") })
          )
        )
      : [el("li", { className: "muted", textContent: "none: the build places start, splits and finish" })])
  );
  $("warnings-box").hidden = !p.warnings.length;
  $("warnings").replaceChildren(...p.warnings.map((n) => noteItem("li", n)));

  drawDetail(p);
  if (!$("toml-panel").hidden) showToml();
}

function drawDetail(p) {
  layers.route.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  drawOverview(); // the other stages, dimmed

  const cum = cumulativeKm(p.route);
  const osmCuts = [{ km: 0, surface: p.osm_surfaces.start }, ...p.osm_surfaces.changes];
  osmCuts.forEach((c, i) => {
    const end = i + 1 < osmCuts.length ? osmCuts[i + 1].km : Infinity;
    const pts = p.route.filter((_, j) => cum[j] >= c.km - 0.002 && cum[j] <= end + 0.002).map(ll);
    if (pts.length > 1) L.polyline(pts, { color: surfaceColor(c.surface), weight: 14, opacity: 0.35 }).addTo(layers.osm);
  });

  for (const seg of p.segments) {
    const run = seg.style === "runup" || seg.style === "runout";
    L.polyline(seg.coords.map(ll), {
      color: run ? RUN_COLOR : surfaceColor(seg.style),
      weight: run ? 4 : 6,
      dashArray: run ? "6 6" : null,
      opacity: 0.95,
    }).addTo(layers.route);
  }

  const hover = L.polyline(p.route.map(ll), { weight: 18, opacity: 0 }).addTo(layers.route);
  hover.bindTooltip("", { sticky: true });
  hover.on("mousemove", (e) => {
    let best = 0,
      bd = Infinity;
    for (let j = 0; j < p.route.length; j++) {
      const d = map.distance(e.latlng, ll(p.route[j]));
      if (d < bd) {
        bd = d;
        best = j;
      }
    }
    hover.setTooltipContent(`${km(cum[best])} · ${roadAt(p.road_runs, cum[best])}`);
  });

  const nums = splitNumbers(p.marks);
  p.marks.forEach((m, i) => mapBadge(m, nums[i], { title: markTitle(m, m.km) }).addTo(layers.marks));
  for (const c of p.surfaces.source === "OSM" ? p.surfaces.changes : []) {
    const m = { surface: c.surface, lat: c.lat, lon: c.lon };
    mapBadge(m, null, { osm: true, title: `${c.surface} · ${km(c.km)}<br>${c.note}` }).addTo(layers.marks);
  }
  drawLegend(p);
}

function drawLegend(p) {
  const names = [...new Set(p.segments.map((s) => s.style))];
  $("legend").replaceChildren(
    ...names.map((n) => {
      const run = n === "runup" || n === "runout";
      return el(
        "div",
        {},
        el("span", { className: "swatch", style: `background:${run ? RUN_COLOR : surfaceColor(n)}` }),
        el("span", { textContent: n === "runup" ? "run-up" : n === "runout" ? "after the finish" : n })
      );
    })
  );
  $("legend").hidden = false;
}

async function showToml() {
  if (!state.preview) return;
  $("toml-panel").hidden = false;
  $("toml-name").textContent = `stages/${state.preview.stage_id}.toml`;
  $("toml").textContent = "…";
  try {
    $("toml").textContent = (await api("stage_text", state.stage.label, state.opts)).text;
  } catch (e) {
    $("toml").textContent = e.message;
  }
}

async function write() {
  const o = state.stage;
  if (o.exists && !confirm(`stages/${o.stage_id}.toml exists. Replace its route, timing and source?`)) return;
  setStatus("Writing…");
  try {
    const r = await api("write", o.label, state.opts);
    $("written").textContent = `${r.created ? "Created" : "Updated"} ${r.path}`;
    o.exists = true;
  } catch (e) {
    $("written").textContent = e.message;
  } finally {
    setStatus("");
    pollLog(false);
  }
}

// --- wiring ---
window.addEventListener("pywebviewready", async () => {
  state.info = await api("info");
  $("gravel").replaceChildren(...state.info.gravels.map((g) => el("option", { value: g, textContent: g })));
  $("gravel").onchange = () => {
    state.opts.gravel = $("gravel").value;
    if (state.stage) loadPreview();
  };
  $("open").onclick = async () => {
    try {
      await openFile(await api("choose_file"));
    } catch (e) {
      reportError(e.message);
    }
  };
  $("show-all").onclick = showAll;
  $("show-toml").onclick = showToml;
  $("close-toml").onclick = () => ($("toml-panel").hidden = true);
  $("write").onclick = write;
  if (state.info.initial_file) {
    try {
      await openFile(await api("open_file", state.info.initial_file));
    } catch (e) {
      reportError(e.message);
    }
  }
});
