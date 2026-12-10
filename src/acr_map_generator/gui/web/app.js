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
  edit: false, // placemarks of the selected stage can be moved, deleted, added
  lineEdit: false, // the selected stage's drawn line can be reshaped
  undo: {}, // stage label -> earlier placemark lists, lines, side roads (Ctrl+Z)
  redo: {}, // stage label -> what Ctrl+Z undid (Ctrl+Y / Ctrl+Shift+Z), until the next edit
  stepNo: 1, // the app opens on Route (STEP.route)
};
// the steps, in their order: the number is the step's place (its button, Ctrl+1 to Ctrl+7)
const STEP = { route: 1, terrain: 2, props: 3, notes: 4, menu: 5, build: 6, install: 7 };
// Terrain and Props are one editor (terrain.js): the same stage, map and Terrain draft, each with its part of the panel
const onTerrainStep = (n = state.stepNo) => n === STEP.terrain || n === STEP.props;

const TIMING_COLORS = { start: "#2e9d47", split: "#e08a00", finish: "#d93025", stop: "#8e44ad" };
const RUN_COLOR = "#8a9099";
const STAGE_COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46a5a5", "#f032e6", "#9a6324", "#808000", "#000075"];

// --- map ---
const MAX_ZOOM = 22; // closer than the tiles go (19): to place points on a hairpin; the tiles are enlarged
// the zoom range set here, not taken from the layers: a background made of layers with ranges of their own (the aerial
// one: the OSM map up to zoom 10 under it) would otherwise pull the map out as they are added one by one;
// no zoom on double-click: double-click edits (rounds a vertex, ends a line) and zooming in by mistake loses the place
const map = L.map("map", { zoomControl: true, minZoom: 0, maxZoom: MAX_ZOOM, doubleClickZoom: false }).setView([46.5, 2.5], 6);
// a tile that failed (the server busy a moment, the connection dropped) is asked for again, up to 3 times, 1, 2 and
// 3 s later: Leaflet leaves it grey otherwise until the map moves
L.TileLayer.addInitHook(function () {
  this.on("tileerror", (e) => {
    const tile = e.tile,
      n = (tile._retries || 0) + 1;
    if (n > 3) return;
    tile._retries = n;
    setTimeout(() => {
      if (!tile.isConnected) return; // gone from the map meanwhile
      const url = this.getTileUrl(e.coords);
      tile.src = "";
      tile.src = url;
    }, 1000 * n);
  });
});
const bases = {
  OpenStreetMap: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxNativeZoom: 19, // the last level the server has; past it the tiles are enlarged
    maxZoom: MAX_ZOOM,
    attribution: "© OpenStreetMap contributors",
  }),
  // the best imagery there is: a country's own aerial where there is one, over Sentinel-2 (10 m, made by the app
  // from zoom 11: gui/satellite.py) elsewhere; zoomed out further, the OSM map under them. The imagery is added once
  // the app gives it (addBackgrounds)
  "Aerial / satellite": L.layerGroup([
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 10, zIndex: 0, attribution: "© OpenStreetMap contributors" }),
  ]),
};
bases.OpenStreetMap.addTo(map);
// a country's own backgrounds (the imagery providers' map layers, sources/imagery/), listed while the map's centre
// is inside the country's border (core/borders.py)
const NATIONAL = {}; // name -> its area: {boxes, contains(latlng)}
const SHARPEST = []; // a country's sharpest aerial imagery: what B shows there
// a country's sharpest aerial in "Aerial / satellite", there only while the view overlaps its area (else its
// attribution would show far from it): [layer, area]
const OVER_SATELLITE = [];
const shownBases = () => Object.keys(bases).filter((n) => !NATIONAL[n] || NATIONAL[n].contains(map.getCenter()));
// whether a point is inside a border (a GeoJSON MultiPolygon, lon/lat): even-odd over each polygon's rings
function inBorder(geom, ll) {
  const x = ll.lng,
    y = ll.lat;
  return geom.coordinates.some((poly) => {
    let inside = false;
    for (const ring of poly)
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const [xi, yi] = ring[i],
          [xj, yj] = ring[j];
        if (yi > y !== yj > y && x < xi + ((y - yi) * (xj - xi)) / (yj - yi)) inside = !inside;
      }
    return inside;
  });
}
// a provider's area: its border's polygons (each with its box), else its envelope
function nationalArea(envelope, geom) {
  const [west, south, east, north] = envelope;
  const env = L.latLngBounds([south, west], [north, east]);
  if (!geom) return { boxes: [env], contains: (ll) => env.contains(ll), intersects: (b) => b.intersects(env) };
  const boxes = geom.coordinates.map((poly) => L.latLngBounds(poly[0].map(([lng, lat]) => [lat, lng])));
  return {
    boxes,
    parts: geom.coordinates.map((rings, i) => ({ box: boxes[i], rings })),
    contains: (ll) => boxes.some((b) => b.contains(ll)) && inBorder(geom, ll),
    intersects: (b) => boxes.some((x) => b.intersects(x)),
  };
}
// a national layer's tiles cut to its border (options.parts): a server fills the part of a tile outside its country
// white (IGN beyond France), which would cover the next country's imagery and Sentinel-2's
function clipped(Base) {
  return Base.extend({
    createTile(coords, done) {
      const parts = this.options.parts;
      if (!parts) return Base.prototype.createTile.call(this, coords, done);
      const size = this.getTileSize();
      const canvas = L.DomUtil.create("canvas");
      canvas.width = size.x;
      canvas.height = size.y;
      // the border in the tile's pixels, now while the layer is on the map (it may be off once the image comes)
      const tile = this._tileCoordsToBounds(coords);
      const origin = coords.scaleBy(size);
      const rings = [];
      for (const p of parts)
        if (p.box.intersects(tile))
          for (const ring of p.rings) rings.push(ring.map(([lng, lat]) => this._map.project([lat, lng], coords.z).subtract(origin)));
      const img = new Image();
      img.onload = () => {
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, size.x, size.y);
        ctx.globalCompositeOperation = "destination-in"; // keep the image inside the border only
        ctx.beginPath();
        for (const ring of rings) ring.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y)));
        ctx.fill("evenodd");
        done(null, canvas);
      };
      img.onerror = (e) => done(e, canvas);
      img.src = this.getTileUrl(coords);
      return canvas;
    },
  });
}
const ClippedTiles = clipped(L.TileLayer);
const ClippedWms = clipped(L.TileLayer.WMS);
// a background's tile layer by how its server numbers tiles (registry.MapLayer.scheme)
function nationalLayer(n, opts) {
  if (n.scheme === "wms")
    return new ClippedWms(n.url, { ...opts, layers: n.layer, format: "image/jpeg", version: "1.3.0" });
  if (n.scheme === "nrw") // zoom counted from 5, two digits
    return new ClippedTiles(n.url.replace("{z}", "{zz}"), { ...opts, zz: (d) => String(d.z - 5).padStart(2, "0") });
  return new ClippedTiles(n.url, { ...opts, tms: n.scheme === "tms" });
}
// the imagery backgrounds the app gives (pywebviewready): Sentinel-2, and each country's own over it in its area
async function addBackgrounds() {
  const b = await window.pywebview.api.backgrounds();
  if (!b || b.error) return;
  const sat = b.satellite;
  bases["Aerial / satellite"].addLayer(
    L.tileLayer(sat.url, {
      minZoom: sat.min_zoom,
      maxNativeZoom: sat.native_zoom, // about 10 m per pixel: Sentinel-2's own; closer, the tiles are enlarged
      maxZoom: MAX_ZOOM,
      zIndex: 1,
      attribution: sat.attribution,
    }),
  );
  for (const n of b.national) {
    const area = nationalArea(n.envelope, n.border && b.borders[n.border]);
    const [west, south, east, north] = n.envelope;
    // tiles asked for only over the provider's envelope
    const opts = {
      maxNativeZoom: n.max_native_zoom,
      maxZoom: MAX_ZOOM,
      bounds: L.latLngBounds([south, west], [north, east]),
      attribution: n.attribution,
      parts: area.parts, // its tiles cut to the border
    };
    bases[n.name] = nationalLayer(n, opts);
    NATIONAL[n.name] = area;
    if (n.sharpest) {
      SHARPEST.push(n.name);
      OVER_SATELLITE.push([nationalLayer(n, { ...opts, zIndex: 2 }), area]);
    }
  }
  listNational();
}
const layers = {
  overview: L.layerGroup().addTo(map), // every visible stage as drawn
  osm: L.layerGroup(), // OSM surfaces of the selected stage
  route: L.layerGroup().addTo(map), // the selected stage's route by surface
  marks: L.layerGroup().addTo(map), // the selected stage's placemarks
  drawn: L.layerGroup(), // the selected stage's line as drawn (off by default)
  side: L.layerGroup().addTo(map), // the selected stage's side roads (its sideRoads folder, or filled in from OSM)
};
const highlight = L.layerGroup().addTo(map); // the stretch a clicked warning is about (not a toggle)
const lineLayer = L.layerGroup().addTo(map); // the drawn line with its handles while it is edited
// its own pane, above the route lines (overlayPane 400) and below the markers (600): redrawn routes stay under it
map.createPane("lineEdit").style.zIndex = 450;
map.createPane("car").style.zIndex = 640; // where the car is (Pacenotes): over the calls' labels (markers, 600)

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
    this.clear(); // each D a new measure
    this.on = true;
    map.getContainer().classList.add("measuring");
    updateTools();
    setStatus("Measuring: click to add points (they snap to the selected route) · right-click or Backspace: the last one away · Esc: finish");
  },
  finish() {
    this.on = false;
    map.getContainer().classList.remove("measuring");
    if (this.rubber) map.removeLayer(this.rubber), (this.rubber = null);
    updateTools();
    setStatus(this.points.length > 1 ? "Measured: Esc clears it, D measures again" : "");
    if (this.points.length < 2) this.clear();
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
    if (!this.points.length && this.rubber) map.removeLayer(this.rubber), (this.rubber = null);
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
map.on("click", (e) => measure.on && !drawing.on && measure.add(e.latlng));
// measuring: a right-click takes the last point away (the map's own right-click menus wait)
map.on("contextmenu", (e) => {
  if (!measure.on || drawing.on) return;
  L.DomEvent.stop(e);
  measure.undo();
});
map.on("mousemove", (e) => {
  if (!measure.on || !measure.points.length) return;
  const last = measure.points[measure.points.length - 1].latlng;
  const q = measure.snap(e.latlng).latlng;
  if (!measure.rubber) measure.rubber = L.polyline([last, q], { color: "#fff", weight: 2, dashArray: "2 6", interactive: false }).addTo(map);
  measure.rubber.setLatLngs([last, q]);
  measure.rubber.bindTooltip(fmtM(map.distance(last, q)), { sticky: true, className: "measure-label" }).openTooltip(q);
});
// the layers box: backgrounds and OSM's surfaces (R and M toggle the route and the placemarks); Build adds what it
// shows (build.js)
// the built stage's LiDAR pictures under the route (Route): what Build shows, once the stage was built
map.createPane("lidar").style.zIndex = 350; // above the background (200), under the lines (overlayPane 400)
const LIDAR = {
  terrain: { title: "LiDAR terrain (shaded)", api: "terrain_view", opacity: 1 },
  canopy: { title: "Vegetation (canopy height)", api: "canopy_view", opacity: 1 },
  pointcloud: { title: "Point cloud (ground intensity)", api: "pointcloud_view", opacity: 0.9 },
  surface: { title: "Road surface (from the point cloud)", api: "surface_view", opacity: 1 },
  ir: { title: "Stage IR (the last build)", api: "ir_view", opacity: 1 },
};
const lidarLayers = Object.fromEntries(Object.keys(LIDAR).map((k) => [k, L.layerGroup()]));
const lidarCache = {}; // "kind|label" -> the view (tiles)
async function fillLidar(kind) {
  const g = lidarLayers[kind];
  g.clearLayers();
  const o = state.stage;
  if (!o || !map.hasLayer(g)) return;
  const key = `${kind}|${o.label}`;
  try {
    if (!lidarCache[key]) {
      setStatus(`${shown(o)}: ${LIDAR[kind].title.toLowerCase()}…`);
      lidarCache[key] = await api(LIDAR[kind].api, o.label);
      setStatus("");
    }
  } catch (e) {
    reportError(e.message);
    return;
  }
  const v = lidarCache[key];
  if (state.stage !== o || !map.hasLayer(g)) return;
  if (!v.exists) return setStatus(`${shown(o)}: no ${LIDAR[kind].title.toLowerCase()} yet. ${VIEW_BUILT.includes(kind) ? "Build the stage" : "Fetch the stage"} first`);
  if (kind === "ir") return drawIr(v, g);
  for (const t of v.tiles) L.imageOverlay(t.url, [t.south_west, t.north_east], { opacity: LIDAR[kind].opacity, interactive: false, pane: "lidar" }).addTo(g);
}
function fillAllLidar() {
  for (const k of Object.keys(LIDAR)) if (map.hasLayer(lidarLayers[k])) fillLidar(k);
  if (state.route3d && state.stepNo === STEP.route) set3d(true); // the stage selected now
}
const layersControl = L.control
  .layers(Object.fromEntries(shownBases().map((n) => [n, bases[n]])), { "Surfaces from OSM": layers.osm, ...Object.fromEntries(Object.entries(LIDAR).map(([k, d]) => [d.title, lidarLayers[k]])) })
  .addTo(map);
map.zoomControl.setPosition("topright"); // + and − under the layers button; the top left is the search's and the tools'
// the switch over the map (Route): one LiDAR picture at a time, or none; the layers menu stays in step with it
// and 3D, over the map like Build's
function setRouteView(kind) {
  for (const k of Object.keys(LIDAR)) {
    if (k === kind) lidarLayers[k].addTo(map);
    else map.removeLayer(lidarLayers[k]);
  }
  const was = state.route3d;
  state.route3d = kind === "3d";
  if (state.route3d || was) set3d(state.route3d);
  if (was && !state.route3d) loadFetchChecks(); // the elevation graph the 3D view hid, drawn again
  syncRouteViews();
}
function syncRouteViews() {
  for (const b of document.querySelectorAll("#route-views button")) {
    const k = b.dataset.lidar;
    const on = k === "3d" ? state.route3d : k ? map.hasLayer(lidarLayers[k]) : !state.route3d && !Object.values(lidarLayers).some((g) => map.hasLayer(g));
    b.classList.toggle("on", !!on);
  }
}
for (const b of document.querySelectorAll("#route-views button")) b.onclick = () => setRouteView(b.dataset.lidar);
map.on("overlayremove", syncRouteViews);
map.on("overlayadd", syncRouteViews);
map.on("overlayadd", (e) => {
  for (const k of Object.keys(LIDAR)) if (e.layer === lidarLayers[k]) {
    if (!state.stage) setStatus("Select a stage: the LiDAR pictures are its own (Build makes them)");
    fillLidar(k);
  }
});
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

// --- finding a place (Ctrl+F): a name looked up in OSM's Nominatim on Enter (never while typing: its usage policy),
// or a position typed in ("58.03, 26.48"); the map goes there, a list when there are several ---
const placeSearch = {
  box: null,
  input: null,
  list: null,
  pin: null,
  async run() {
    const text = this.input.value.trim();
    if (!text) return;
    this.list.replaceChildren(el("div", { className: "muted", textContent: "searching…" }));
    this.list.hidden = false;
    let r;
    try {
      r = await api("search_place", text);
    } catch (e) {
      r = { error: e.message };
    }
    if (r.error) return this.list.replaceChildren(el("div", { className: "error", textContent: r.error }));
    const found = r.places || [];
    if (!found.length) return this.list.replaceChildren(el("div", { className: "muted", textContent: `Nothing found for "${text}"` }));
    if (found.length === 1) return this.go(found[0]);
    this.list.replaceChildren(
      ...found.map((p) => {
        const b = el("button", { className: "place", textContent: p.name, title: p.kind || "" });
        b.onclick = () => this.go(p);
        return b;
      })
    );
  },
  go(p) {
    this.list.hidden = true;
    if (p.bbox) {
      const [s, w, n, e] = p.bbox;
      map.fitBounds([[s, w], [n, e]], { maxZoom: 15 });
    } else map.setView([p.lat, p.lon], Math.max(map.getZoom(), 14));
    if (this.pin) map.removeLayer(this.pin);
    this.pin = L.circleMarker([p.lat, p.lon], { radius: 6, color: "#fff", weight: 2, fillColor: "#e53935", fillOpacity: 1, interactive: false })
      .bindTooltip(p.name.split(",")[0], { permanent: true, direction: "right", className: "mark-label" })
      .addTo(map);
    setTimeout(() => {
      if (this.pin) map.removeLayer(this.pin);
      this.pin = null;
    }, 8000);
    setStatus(`${p.name}`);
  },
  focus() {
    this.input.focus();
    this.input.select();
  },
};
// top left, level with the view switch; the map's tools under it
const SearchControl = L.Control.extend({
  options: { position: "topleft" },
  onAdd() {
    const box = el("div", { className: "place-search" });
    const input = el("input", { type: "search", placeholder: "Find a place (Ctrl+F)", title: "A place name, or lat, lon (Ctrl+F)", spellcheck: false });
    const list = el("div", { className: "place-list" });
    list.hidden = true;
    input.onkeydown = (e) => {
      if (e.key === "Enter") placeSearch.run();
      else if (e.key === "Escape") {
        list.hidden = true;
        input.blur();
      }
      e.stopPropagation(); // the map's keys (R, M, E...) are not for this box
    };
    input.onsearch = () => !input.value && (list.hidden = true); // the clear (×) button
    box.append(input, list);
    L.DomEvent.disableClickPropagation(box);
    L.DomEvent.disableScrollPropagation(box);
    Object.assign(placeSearch, { box, input, list });
    return box;
  },
});
new SearchControl().addTo(map);

// --- compare with the aerial: toggles and keys (R route, M marks, B background, hold Space to peek) ---
let baseName = "OpenStreetMap";
map.on("baselayerchange", (e) => (baseName = e.name));
function setBase(name) {
  map.removeLayer(bases[baseName]);
  bases[name].addTo(map);
  map.fire("baselayerchange", { name, layer: bases[name] });
  updateTools();
}
// B: the map, or the sharpest imagery here (the country's own aerial where there is one, else aerial / satellite)
function nextBase() {
  if (baseName !== "OpenStreetMap") return setBase("OpenStreetMap");
  const names = shownBases();
  setBase(SHARPEST.find((n) => names.includes(n)) || "Aerial / satellite");
}
// a country's own backgrounds are in the menu while the map's centre is in that country; leaving it with one of
// them on goes back to the aerial / satellite one
const listed = new Set(shownBases());
function listNational() {
  const view = map.getBounds();
  for (const [layer, area] of OVER_SATELLITE) {
    const g = bases["Aerial / satellite"];
    if (area.intersects(view)) g.hasLayer(layer) || g.addLayer(layer);
    else if (g.hasLayer(layer)) g.removeLayer(layer);
  }
  for (const [name, area] of Object.entries(NATIONAL)) {
    const here = area.contains(map.getCenter());
    if (here && !listed.has(name)) {
      layersControl.addBaseLayer(bases[name], name);
      listed.add(name);
    } else if (!here && listed.has(name)) {
      if (baseName === name) setBase("Aerial / satellite");
      layersControl.removeLayer(bases[name]);
      listed.delete(name);
    }
  }
}
map.on("moveend", listNational);
const routeOn = { value: true };
function setRoute(on) {
  routeOn.value = on;
  for (const g of [layers.route, layers.overview]) on ? g.addTo(map) : map.removeLayer(g);
  on && view.sideRoads !== false ? layers.side.addTo(map) : map.removeLayer(layers.side); // the legend can hide them
  if (!on) map.removeLayer(layers.osm);
  updateTools();
}
// the elevation graph under the map (Route, Terrain, Build; in Pacenotes its timeline): G shows or hides it, kept between runs
function toggleProfile(on = document.body.classList.contains("no-profile")) {
  document.body.classList.toggle("no-profile", !on);
  localStorage.setItem("acrmg.profile.off", on ? "" : "1");
  map.invalidateSize();
  if (on && typeof redrawProfile === "function") redrawProfile();
  if (on && state.stepNo === STEP.notes) notes.timeline();
  updateTools();
}
if (localStorage.getItem("acrmg.profile.off")) document.body.classList.add("no-profile");
function setMarks(on) {
  on ? layers.marks.addTo(map) : map.removeLayer(layers.marks);
  updateTools();
}
// Props' kinds, by way of placing (a line: two clicks along the road; a point: one) and by section (Along the road,
// Rally day): a button each on the map, its picker listing the kinds (issue #125). Sets with no kinds yet show no button.
const PROP_SETS = [
  { id: "road-lines", name: "Road lines", how: "line", kinds: ["guardrail", "parapet", "wire_fence", "wooden_fence"] },
  { id: "rally-lines", name: "Rally lines", how: "line", kinds: ["crowd_barrier"] },
  { id: "road-objects", name: "Road objects", how: "point", kinds: [] },
  { id: "rally-day", name: "Rally day", how: "point", kinds: [] },
];
// the map's tools in three groups: what shows (view), what is edited (one mode at a time), and tools. Icons with
// their key in the corner; the title says what each does.
const ICONS = {
  route: '<path d="M3 15c4 0 4-10 8-10s4 10 6 10" />',
  marks: '<path d="M10 17s-5-5-5-8.5a5 5 0 0 1 10 0C15 12 10 17 10 17z" /><circle cx="10" cy="8.5" r="1.6" />',
  editMarks:
    '<path d="M8 16s-4-4.2-4-7a4 4 0 0 1 8 0c0 1.2-.7 2.6-1.5 3.8" /><path d="M12.5 16.5l4.5-4.5 1.5 1.5-4.5 4.5h-1.5z" />',
  line: '<path d="M3 15l5-8 5 5 4-8" /><circle cx="3" cy="15" r="1.5" /><circle cx="8" cy="7" r="1.5" /><circle cx="13" cy="12" r="1.5" /><circle cx="17" cy="4" r="1.5" />',
  sideAdd: '<path d="M7 18V10L3 4M7 10l6-6" /><path d="M14 12v6M11 15h6" />',
  zone: '<path d="M4 6l11-3 2 11-11 3z" stroke-dasharray="2.5 2" />',
  edges: '<path d="M3 17C7 12 8 6 7 3" /><path d="M13 17c-1-5 1-10 4-14" /><path d="M10 15v-2M10 10V8M10 5V3" stroke-dasharray="1 0" />',
  measure: '<path d="M3 13l10-10 4 4-10 10z" /><path d="M6 10l1.5 1.5M8.5 7.5l1.5 1.5M11 5l1.5 1.5" />',
  base: '<path d="M10 3l8 4-8 4-8-4z" /><path d="M2 11l8 4 8-4" />',
  guardrail: '<path d="M2 7.5h16M2 11h16" /><path d="M5 7.5V17M10 7.5V17M15 7.5V17" />',
  ditch: '<path d="M1 8h6l2.5 5.5h1L13 8h6" /><path d="M8.5 11.5h3" stroke-dasharray="1 1.5" />',
  wall: '<path d="M3 3.5h14v14H3z" /><path d="M3 8h14M3 12.5h14M8 3.5V8M12 8v4.5M8 12.5v5" />',
  parapet: '<path d="M2 5.5h16v5.5H2z" /><path d="M7 5.5V11M12 5.5V11" /><path d="M2 16c2-1.5 4 1.5 6 0s4 1.5 6 0 3 1 4 0" />',
  rockface: '<path d="M2 17l2.5-5 3.5 1 2-5.5 4 3 4 6.5z" /><path d="M8 13l2 4" />',
  wire_fence: '<path d="M4 4v13M16 4v13M4 5h12" /><path d="M4 8l12 8M16 8L4 16M4 12l8 5M16 12l-8 5" stroke-width="1" />',
  wooden_fence: '<path d="M4 3v15M15 3v15" /><path d="M2 7l16-1M2 12.5l16-1" stroke-width="2.2" />',
  crowd_barrier: '<path d="M3 6h14v9H3z" /><path d="M6 6v9M9 6v9M12 6v9M15 6v9" stroke-width="1" /><path d="M2 18l2-3M18 18l-2-3" />',
  profile: '<path d="M2 16l4-6 3 3 4-8 5 7" /><path d="M2 18h16" />',
};
const Tools = L.Control.extend({
  options: { position: "topleft" },
  onAdd() {
    const d = L.DomUtil.create("div", "map-tools");
    let bar = null;
    const group = (id, caption) => {
      const g = L.DomUtil.create("div", "tools-group", d);
      g.id = id;
      L.DomUtil.create("div", "tools-cap", g).textContent = caption;
      bar = L.DomUtil.create("div", "leaflet-bar", g);
    };
    const mk = (id, icon, key, title, fn) => {
      const b = L.DomUtil.create("a", "", bar);
      b.id = id;
      b.href = "#";
      if (title) b.title = key ? `${title} (${key})` : title;
      b.innerHTML = `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${ICONS[icon]}</svg>${key ? `<span class="key">${key}</span>` : ""}`;
      L.DomEvent.on(b, "click", (e) => {
        L.DomEvent.preventDefault(e);
        if (e.target.closest(".tool-card")) return; // the picture beside it is not the button
        fn(e);
      });
      return b;
    };
    group("tools-view", "View");
    mk("tool-route", "route", "R", "Route by surface on/off", () => setRoute(!map.hasLayer(layers.route)));
    mk("tool-marks", "marks", "M", "Placemarks on/off", () => setMarks(!map.hasLayer(layers.marks)));
    group("tools-edit", "Edit");
    mk("tool-edit", "editMarks", "E", "Edit the placemarks: drag to move, click the map to add, right-click to delete", () => toggleEdit());
    mk("tool-line", "line", "L", "Edit the line: drag a point to move it, double-click one to round the line through it, drag a faint middle point to add one, right-click to delete", () =>
      state.stepNo === STEP.build ? togglePins() : onTerrainStep() ? terrain.lineEdit() : toggleLine()
    );
    mk("tool-sideadd", "sideAdd", "A", "Add a side road: start on the route or on a side road, then click its points; the last one again (or Enter) finishes", () => sideDraw.toggle());
    mk("tool-zone", "zone", "Z", "Side-road zone: draw a polygon and give the side roads' length in it", () => zone.toggle());
    mk("tool-edges", "edges", "W", "The road's edges (width): as measured, and drawn by hand where they are wrong", () => {
      if (onTerrainStep()) terrain.cancelAdd(true);
      edgeEdit.toggle();
    });
    group("tools-tools", "Tools");
    mk("tool-measure", "measure", "D", "Measure distances: click to add points; near the route they snap to it", () => measure.toggle());
    mk("tool-profile", "profile", "G", "Elevation graph under the map on/off", () => toggleProfile());
    mk("tool-base", "base", "B", "Background: the map, or the sharpest imagery here (the country's own aerial where there is one, e.g. IGN in France; else satellite)", nextBase);
    // Terrain: one of each kind put beside the road by hand (its picture shows on the mouse over; terrain.js)
    group("tools-roadside", "Roadside");
    for (const kind of ["ditch", "wall", "rockface"]) mk(`tool-add-${kind}`, kind, "", "", () => terrain.startAdd(kind)).dataset.add = kind;
    // Props: a split button per set (PROP_SETS): the kind used last, ▾ the others (terrain.js)
    group("tools-props", "Props");
    for (const set of PROP_SETS.filter((s) => s.kinds.length)) {
      const b = mk(`tool-set-${set.id}`, set.kinds[0], "", "", (e) => (e.target.closest(".caret") ? terrain.openPicker(set, b) : terrain.startAdd(b.dataset.add)));
      b.dataset.set = set.id;
      b.classList.add("split");
    }
    L.DomEvent.disableClickPropagation(d);
    return d;
  },
});
new Tools().addTo(map);
// the layers button and + / − start level with the left tools' first button (under the place search)
function alignRightTools() {
  const bar = [...document.querySelectorAll(".map-tools .leaflet-bar")].find((b) => b.offsetParent && b.closest(".tools-group").style.display !== "none");
  const corner = map.getContainer().querySelector(".leaflet-top.leaflet-right");
  if (!bar || !corner) return;
  const top = bar.getBoundingClientRect().top - map.getContainer().getBoundingClientRect().top - 10; // 10: the control's own margin
  corner.style.top = `${Math.max(0, Math.round(top))}px`;
}
new ResizeObserver(() => alignRightTools()).observe(document.querySelector(".map-tools"));
function updateTools() {
  const set = (id, on) => {
    const b = document.getElementById(id);
    if (b) b.classList.toggle("off", !on);
  };
  set("tool-route", map.hasLayer(layers.route));
  set("tool-marks", map.hasLayer(layers.marks));
  const eb = document.getElementById("tool-edit");
  if (eb) eb.classList.toggle("active", state.edit);
  const lb = document.getElementById("tool-line");
  if (lb) {
    const step2 = state.stepNo === STEP.build;
    lb.classList.toggle("active", step2 ? typeof build !== "undefined" && build.pinEdit : state.lineEdit);
    lb.title = step2
      ? "Refine the line (L): drag a vertex, drag a faint middle point to add one, right-click to delete; Ctrl+Z undo. Save keeps it; Update builds the stage from it."
      : "Edit the selected stage's line (L): drag a point to move it, double-click one to round the line through it, drag a faint middle point to add one, right-click to delete; Ctrl+Z undo";
  }
  const mb = document.getElementById("tool-measure");
  if (mb) mb.classList.toggle("active", measure.on);
  const ab = document.getElementById("tool-sideadd");
  if (ab) ab.classList.toggle("active", isOn(() => sideDraw.on));
  const zb = document.getElementById("tool-zone");
  if (zb) zb.classList.toggle("active", isOn(() => zone.on));
  const wb = document.getElementById("tool-edges");
  if (wb) wb.classList.toggle("active", isOn(() => edgeEdit.on));
  requestAnimationFrame(alignRightTools);
  const rg = document.getElementById("tools-roadside");
  if (rg) rg.style.display = state.stepNo === STEP.terrain ? "" : "none";
  const pg = document.getElementById("tools-props");
  if (pg) pg.style.display = state.stepNo === STEP.props ? "" : "none";
  const pb = document.getElementById("tool-profile");
  if (pb) {
    pb.classList.toggle("off", document.body.classList.contains("no-profile"));
    pb.style.display = [STEP.route, STEP.terrain, STEP.props, STEP.notes, STEP.build].includes(state.stepNo) ? "" : "none"; // where there is one
  }
  const b = document.getElementById("tool-base");
  if (b) b.title = `Background: ${baseName}; B: ${baseName === "OpenStreetMap" ? "the imagery" : "the map"}`;
  updateModeBanner();
}

// a mode's flag, false while its object is not made yet (updateTools runs before the script's end)
function isOn(get) {
  try {
    return !!get();
  } catch (_) {
    return false;
  }
}
// while a mode takes the map's clicks, a band over the map says which and how to leave it
function updateModeBanner() {
  const box = document.getElementById("mode-banner");
  if (!box) return;
  const step2 = state.stepNo === STEP.build;
  const modes = [
    [isOn(() => sideDraw.on), "Adding a side road", "start on the route or a side road · click its points · last point again or Enter: done · Backspace: undo · Esc: cancel"],
    [isOn(() => zone.on), "Drawing a side-road zone", "click its corners · first corner or Enter: close · Backspace: undo · Esc: cancel"],
    [state.edit, "Editing the placemarks", "drag to move · click the map to add · right-click to delete · E: done"],
    [isOn(() => edgeEdit.on), "Editing the road's edges", "drag a point to move it · drag a faint middle point to add one · right-click a point to delete it · Ctrl+Z undo · W: done"],
    [!step2 && state.lineEdit, "Editing the line", "drag a point · double-click one: round through it · drag a faint middle point to add one · right-click to delete · click the start or end, then Shift+click the map: extend · L: done"],
    [step2 && isOn(() => build.pinEdit), "Refining the line", "drag a point · double-click one: round through it · drag a faint middle point to add one · right-click to delete · L: done"],
    [measure.on, "Measuring", "click to add points · right-click or Backspace: the last one away · Esc: finish (Esc again clears it)"],
  ];
  const on = modes.find((m) => m[0]);
  box.hidden = !on;
  if (on) box.replaceChildren(el("b", { textContent: on[1] }), el("span", { textContent: ` · ${on[2]}` }));
}
let peek = null; // [layer, the group or map it was taken from] hidden while Space is held
// keys go where the mouse is: over the map (or the 3D view over it), what was clicked before (a field, a list, a
// button) lets go of the focus, so the map's keys work; elsewhere a field keeps its keys (typing a name)
let overMap = false;
$("map-wrap").addEventListener("mouseenter", () => (overMap = true));
$("map-wrap").addEventListener("mouseleave", () => (overMap = false));
document.addEventListener(
  "keydown",
  () => {
    const f = document.activeElement;
    if (overMap && f && f !== document.body && !$("map-wrap").contains(f) && !f.closest("dialog")) f.blur();
  },
  true // before every other key handler
);
// a checkbox or button clicked with the mouse does not keep the focus: Space and Enter are the app's keys, not a
// second click on it (the keyboard can still tab to one: that keeps it)
document.addEventListener("click", (e) => {
  if (!e.detail) return; // from the keyboard
  const c = e.target instanceof Element && e.target.closest("button, input[type=checkbox], input[type=radio]");
  if (c && !c.closest("dialog")) c.blur();
});
document.addEventListener("keydown", (e) => {
  const f = document.activeElement; // the focus now (let go of above when the mouse is over the map)
  // typing in a field: not one hidden since (e.g. the 3D view's boxes, kept focused once the map is back)
  const inField = f instanceof Element && f.closest("input, select, textarea") && f.getClientRects().length > 0;
  const redoKey = (e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "y" || (e.shiftKey && e.key.toLowerCase() === "z"));
  if (!inField && redoKey) {
    e.preventDefault();
    if (state.stepNo === STEP.build) {
      const lineRedo = build.redo.length && state.stage && build.vertsKey === state.stage.label;
      if (build.pinEdit || lineRedo) redoManual();
      else redoEdit();
      return;
    }
    if (state.stepNo === STEP.route) redoEdit();
    return;
  }
  if (!inField && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (state.stepNo === STEP.build) {
      const lineUndo = build.undo.length && state.stage && build.vertsKey === state.stage.label;
      if (build.pinEdit || lineUndo) undoManual(); // the line refined (also by Use on a LiDAR suggestion)
      else undoEdit(); // e.g. a side road changed in Build
      return;
    }
    if (state.stepNo === STEP.notes) return notes.undoLast();
    if (isOn(() => edgeEdit.on)) return edgeEdit.undo();
    if (onTerrainStep() && !state.lineEdit) return terrain.undoLast();
    undoEdit();
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f" && !$("map").hidden && $("map").style.visibility !== "hidden") {
    e.preventDefault();
    placeSearch.focus();
    return;
  }
  if ((e.ctrlKey || e.metaKey) && ["1", "2", "3", "4", "5", "6", "7"].includes(e.key)) {
    e.preventDefault();
    setStep(+e.key);
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key === "`") {
    e.preventDefault();
    showLog();
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    saveFile();
    return;
  }
  // no reload: it would lose unsaved edits (left on with ACRMG_GUI_DEBUG=1)
  if ((e.key === "F5" || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "r")) && !(state.info && state.info.debug)) {
    e.preventDefault();
    return;
  }
  if (inField || e.ctrlKey || e.altKey || e.metaKey) return;
  const k = e.key.toLowerCase();
  if (state.stepNo === STEP.notes && !notes.drive && k === " " && !e.repeat) {
    e.preventDefault();
    return notes.playToggle(); // Map: play / pause the calls along the road
  }
  if (state.stepNo === STEP.notes && notes.drive) {
    // Drive: Space plays / pauses, C changes the call there (Recce), ← → 50 m back / on, Esc closes the call's box
    if (k === " " && !e.repeat) {
      e.preventDefault();
      window.viewer3d.space();
    } else if (k === "c" && !e.repeat) notes.recce();
    else if (k === "escape") notes.closeRecce();
    else if (k === "arrowleft" || k === "arrowright") {
      e.preventDefault();
      window.viewer3d.step(k === "arrowleft" ? -50 : 50);
    }
    return;
  }
  if (state.stepNo === STEP.notes) {
    // the map's B (background) and D (measure), as in Route; S the surfaces' colours
    if (!e.repeat && k === "b") nextBase();
    else if (!e.repeat && k === "s" && !e.ctrlKey && !e.metaKey) $("legend-note-surfaces") && $("legend-note-surfaces").click();
    else if (!e.repeat && k === "g") toggleProfile();
    else if (!e.repeat && k === "d") measure.toggle();
    else if (k === "escape" && (measure.on || measure.points.length)) measure.escape();
    else if (k === "backspace" && measure.on) {
      e.preventDefault();
      measure.undo();
    }
    return;
  }
  if (onTerrainStep()) {
    // the line (L) and the road's edges (W) are edited here too, beside the roadside they decide
    if (k === " ") {
      // held: the roadside, the line and the edges away, the ground under them shows
      e.preventDefault();
      if (!peek) {
        peek = [terrain.layer, terrain.sceneryLayer, lineLayer, edgeLayer].filter((g) => map.hasLayer(g)).map((g) => [g, map]);
        peek.forEach(([g, from]) => from.removeLayer(g));
      }
    } else if (k === "escape" && (measure.on || measure.points.length)) measure.escape();
    else if (k === "backspace" && measure.on) {
      e.preventDefault();
      measure.undo();
    } else if (!e.repeat && k === "escape") {
      if (!terrain.picker.hidden) return terrain.closePicker();
      terrain.cancelAdd();
      if (state.lineEdit) terrain.lineEdit(false);
      if (isOn(() => edgeEdit.on)) edgeEdit.toggle(false);
    } else if (!e.repeat && k === "b") nextBase();
    else if (!e.repeat && k === "g") toggleProfile();
    else if (!e.repeat && k === "d") {
      terrain.cancelAdd(true);
      measure.toggle();
    }
    else if (!e.repeat && k === "l") terrain.lineEdit();
    else if (!e.repeat && k === "w") {
      terrain.cancelAdd(true);
      edgeEdit.toggle();
    }
    return;
  }
  if (state.stepNo === STEP.build && build.show === "3d") {
    if (k === " " && !e.repeat) {
      e.preventDefault();
      window.viewer3d && window.viewer3d.space();
    }
    return;
  }
  if (state.stepNo === STEP.build) {
    // the build view: B for the background, P to correct the line (pins), hold Space to hide the lines: over a
    // picture (terrain, canopy, point cloud) all of them, in the centre line view the centre line and the side roads
    if (sideDraw.on && !e.repeat && k === "enter") sideDraw.finish();
    else if (sideDraw.on && !e.repeat && k === "escape") sideDraw.cancel();
    else if (sideDraw.on && k === "backspace") {
      e.preventDefault();
      sideDraw.undo();
    } else if (!e.repeat && k === "a") sideDraw.toggle();
    else if (!e.repeat && k === "b") nextBase();
    else if (!e.repeat && k === "g") toggleProfile();
    else if (!e.repeat && k === "l") togglePins();
    else if (!e.repeat && k === "escape" && build.pinEdit) togglePins(false);
    else if (!e.repeat && k === "escape" && sideSel) clearSideSelection();
    else if (k === " ") {
      e.preventDefault();
      if (!peek) {
        const pg = peekGroups().filter((g) => build.layer.hasLayer(g));
        if (pg.length) peek = pg.map((g) => [g, build.layer]);
        else peek = map.hasLayer(build.layer) ? [[build.layer, map]] : [];
        peek.forEach(([g, from]) => from.removeLayer(g));
      }
    }
    return;
  }
  if (state.stepNo !== STEP.route) return; // the map's keys belong to Route
  if (k === " ") {
    e.preventDefault();
    if (!peek) {
      peek = [...Object.values(layers), highlight, lineLayer, edgeLayer].filter((g) => map.hasLayer(g)).map((g) => [g, map]);
      peek.forEach(([g, from]) => from.removeLayer(g));
    }
  } else if (!e.repeat && k === "r") setRoute(!map.hasLayer(layers.route));
  else if (!e.repeat && k === "m") setMarks(!map.hasLayer(layers.marks));
  else if (!e.repeat && k === "b") nextBase();
  else if (!e.repeat && k === "g") toggleProfile();
  else if (!e.repeat && k === "d") measure.toggle();
  else if (!e.repeat && k === "e") toggleEdit();
  else if (!e.repeat && k === "z") zone.toggle();
  else if (!e.repeat && k === "w") edgeEdit.toggle();
  else if (!e.repeat && k === "escape" && isOn(() => edgeEdit.on)) edgeEdit.toggle(false);
  else if (sideDraw.on && !e.repeat && k === "enter") sideDraw.finish();
  else if (sideDraw.on && !e.repeat && k === "escape") sideDraw.cancel();
  else if (sideDraw.on && k === "backspace") {
    e.preventDefault();
    sideDraw.undo();
  } else if (!e.repeat && k === "a") sideDraw.toggle();
  else if (!e.repeat && k === "escape" && sideSel && !zone.on && !drawing.on && !measure.on) clearSideSelection();
  else if (zone.on && !e.repeat && k === "enter") zone.finish();
  else if (zone.on && !e.repeat && k === "escape") zone.cancel();
  else if (zone.on && k === "backspace") {
    e.preventDefault();
    zone.undo();
  }
  else if (drawing.on && !e.repeat && k === "f") drawing.toggleFollow();
  else if (state.lineEdit && !e.repeat && k === "f") {
    drawing.follow = !drawing.follow;
    toggleLine(true); // the hint says which
  }
  else if (drawing.on && k === "backspace") {
    e.preventDefault();
    drawing.undo();
  } else if (drawing.on && !e.repeat && k === "enter") drawing.finish();
  else if (drawing.on && !e.repeat && k === "escape") drawing.cancel();
  else if (!e.repeat && k === "n" && state.file) newStage();
  else if (!e.repeat && k === "l") toggleLine();
  else if (!e.repeat && e.key === "F2" && state.stage) {
    e.preventDefault();
    startRename(state.stage);
  }
  else if (k === "escape" && (measure.on || measure.points.length)) measure.escape();
  else if (k === "backspace" && measure.on) {
    e.preventDefault();
    measure.undo();
  }
});
document.addEventListener("keyup", (e) => {
  if (e.key === " ") e.preventDefault();
  if (e.key === " " && peek) {
    // a group goes back only while its view still shows (a redraw meanwhile draws it anew)
    for (const [g, from] of peek) if (from === map || (peekGroups().includes(g) && !from.hasLayer(g))) from.addLayer(g);
    peek = null;
  }
});
updateTools();

const ll = (c) => [c[1], c[0]];
// a casing that contrasts with a line colour: white under dark lines, dark grey under pale ones (snow, concrete)
function casingFor(color) {
  const n = parseInt(color.slice(1), 16);
  const lum = 0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255);
  return lum > 170 ? "#3a3f45" : "#ffffff";
}
function surfaceColor(name) {
  const s = state.info && state.info.surfaces.find((x) => x.name === name);
  return s ? s.color : "#2e7dff";
}
// stages in one colour (default: Google Earth's yellow), or each in its own: the file's line colour, else a palette
const view = { oneColour: true, colour: "#fbc02d" };
try {
  const v = JSON.parse(localStorage.getItem("acrmg.view") || "{}");
  Object.assign(view, v);
} catch (_) {}
function saveView() {
  try {
    localStorage.setItem("acrmg.view", JSON.stringify(view));
  } catch (_) {}
}
// a stage's name as shown: its new name when renamed, else the file's
function shown(o) {
  return (o && (o.name || o.label)) || "";
}

// the stage's name in the tree; double-click (or F2 on the selected stage) to rename it
// code in bold, place light: "SS1 Maurines" (or folder "SS1" with description "Maurines")
function codeOf(o) {
  return shown(o).split(" ")[0];
}
function placeOf(o) {
  return (o && o.place) || shown(o).split(" ").slice(1).join(" ");
}
function stageName(o) {
  const span = el(
    "span",
    { className: "name", title: "double-click to rename (the stage code)" },
    el("b", { textContent: codeOf(o) }),
    placeOf(o) ? el("span", { className: "place", textContent: ` ${placeOf(o)}` }) : null
  );
  span.ondblclick = (e) => {
    e.stopPropagation();
    startRename(o, span);
  };
  return span;
}

function startRename(o, span) {
  span = span || $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"] .node.stage .name`);
  if (!span) return;
  const input = el("input", { className: "rename", value: shown(o) });
  let done = false;
  const finish = async (keep) => {
    if (done) return;
    done = true;
    const name = input.value.trim();
    if (keep && name && name !== shown(o)) {
      try {
        await api("rename", o.label, name);
        await refreshOutline(o);
        drawOverview();
        if (state.stage === o) {
          $("stage-title").textContent = shown(o);
          await loadPreview(); // the stage file id may have changed
        }
        return;
      } catch (e) {
        reportError(e.message);
      }
    }
    input.replaceWith(span);
  };
  input.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") finish(true);
    else if (e.key === "Escape") finish(false);
  };
  input.onblur = () => finish(true);
  input.onclick = (e) => e.stopPropagation();
  span.replaceWith(input);
  input.focus();
  input.select();
}

function stageColor(o) {
  if (view.oneColour) return view.colour;
  return o.color || STAGE_COLORS[state.outlines.indexOf(o) % STAGE_COLORS.length];
}
// the stage's colour in the tree: a swatch, or (one colour per stage) a picker that saves into the file
function stageSwatch(o) {
  if (view.oneColour) return el("span", { className: "lineicon", style: `background:${stageColor(o)}` });
  const pick = el("input", { type: "color", className: "stage-colour", value: stageColor(o), title: "The stage's line colour (saved into the project)" });
  pick.onclick = (e) => e.stopPropagation();
  pick.onchange = async () => {
    try {
      await api("set_color", o.label, pick.value);
      await refreshOutline(o);
      drawOverview();
    } catch (e) {
      reportError(e.message);
    }
  };
  return pick;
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
// the looks a stretch of this surface can take (core/surfaces.py looks_for), [] for a surface that is not a road's
function looksOf(surface) {
  const s = state.info && state.info.surfaces.find((x) => x.name === surface);
  return (s && s.looks) || [];
}
// a look's name for a surface ("Wales (Hafren): dark, wet gravel"), the look itself if unknown
function lookText(surface, look) {
  const s = state.info && state.info.surfaces.find((x) => x.name === surface);
  const by = state.info && state.info.road_looks && state.info.road_looks[look];
  return (s && by && by[s.category] && by[s.category][1]) || look;
}
function markTitle(m, k) {
  const what = [m.timing, m.surface, m.look].filter(Boolean).join(" + ");
  return `${m.name}${what && what !== m.name ? ` (${what})` : ""}${k != null ? ` · ${km(k)}` : ""}`;
}
function mapBadge(m, n, { osm = false, title = null, opacity = 1, draggable = false } = {}) {
  const b = badgeSpec(m, n);
  const style = b.bg ? `background:${b.bg}` : "";
  return L.marker([m.lat, m.lon], {
    opacity,
    draggable,
    autoPan: draggable,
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
// every call to Python shows in the status bar: a spinner while any is running, and the latest log line
const QUIET_CALLS = new Set(["log", "page_error"]);
let busyCount = 0,
  busyTimer = null;
function setBusy(delta) {
  busyCount = Math.max(0, busyCount + delta);
  $("spinner").hidden = busyCount === 0;
  if (busyCount > 0 && !busyTimer) busyTimer = setInterval(pullLog, 400);
  if (busyCount === 0 && busyTimer) {
    clearInterval(busyTimer);
    busyTimer = null;
    pullLog().then(() => ($("status-detail").textContent = ""));
  }
}
async function pullLog() {
  try {
    const r = await window.pywebview.api.log();
    if (r && r.lines && r.lines.length) {
      $("log").textContent += r.lines.join("\n") + "\n";
      $("log").scrollTop = $("log").scrollHeight;
      logNews(r.lines);
      if (busyCount > 0) $("status-detail").textContent = r.lines[r.lines.length - 1].trim();
    }
  } catch (_) {}
}
async function api(name, ...args) {
  const quiet = QUIET_CALLS.has(name);
  if (!quiet) setBusy(+1);
  try {
    const r = await window.pywebview.api[name](...args);
    if (r && r.error) throw new Error(r.error);
    return r;
  } finally {
    if (!quiet) setBusy(-1);
  }
}
// the project bar: the location, its stages, unsaved edits (Save is there in every step)
function projectBar() {
  const f = state.file;
  const dirty = !!f && anyEdits();
  $("project-name").textContent = f
    ? `${f.location.name || f.location.id} · ${state.outlines.length} stage${state.outlines.length === 1 ? "" : "s"}`
    : "";
  $("unsaved").hidden = !dirty;
  $("save").classList.toggle("unsaved", dirty);
}
function updateSave() {
  $("save").disabled = !anyEdits();
  projectBar();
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
// a country (ISO 3166-1 alpha-2): its flag (two regional indicator letters, drawn by the .flag font) and its English name
function flagOf(code) {
  if (!/^[A-Za-z]{2}$/.test(code || "")) return "";
  return String.fromCodePoint(...[...code.toUpperCase()].map((c) => 0x1f1e6 + c.charCodeAt(0) - 65));
}
function countryName(code) {
  try {
    return new Intl.DisplayNames("en", { type: "region" }).of(code.toUpperCase()) || code;
  } catch {
    return code; // not a code Intl knows
  }
}
// every country Intl can name (its region codes; the groupings and private-use codes left out), by name
let COUNTRIES = null;
function countries() {
  if (COUNTRIES) return COUNTRIES;
  const skip = new Set(["EU", "EZ", "UN", "QO", "XA", "XB", "ZZ"]);
  const out = [];
  for (let a = 65; a <= 90; a++)
    for (let b = 65; b <= 90; b++) {
      const code = String.fromCharCode(a, b);
      if (skip.has(code)) continue;
      const name = countryName(code);
      if (name && name !== code) out.push({ code, name });
    }
  return (COUNTRIES = out.sort((x, y) => x.name.localeCompare(y.name)));
}
// the countries a typed text finds: its code first, then names starting with it, then names holding it
function findCountries(q, n = 8) {
  q = q.trim().toLowerCase();
  if (!q) return [];
  const fold = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const fq = fold(q);
  const rank = (c) => (c.code.toLowerCase() === q ? 0 : fold(c.name).startsWith(fq) ? 1 : fold(c.name).includes(fq) ? 2 : 3);
  return countries()
    .map((c) => [rank(c), c])
    .filter(([r]) => r < 3)
    .sort((x, y) => x[0] - y[0])
    .slice(0, n)
    .map(([, c]) => c);
}
// a pick list just under its field, on the screen itself: a dialog or a panel around it does not cut it off
function placeUnder(list, field) {
  const r = field.getBoundingClientRect();
  const below = innerHeight - r.bottom - 8;
  Object.assign(list.style, { position: "fixed", left: `${r.left}px`, minWidth: `${Math.max(240, r.width)}px` });
  if (below >= 160 || below >= r.top) Object.assign(list.style, { top: `${r.bottom + 2}px`, bottom: "", maxHeight: `${Math.min(260, below)}px` });
  else Object.assign(list.style, { top: "", bottom: `${innerHeight - r.top + 2}px`, maxHeight: `${Math.min(260, r.top - 8)}px` }); // no room below: above it
}
function countryTag(code) {
  if (!code) return "";
  return el("span", { title: countryName(code) }, el("span", { className: "flag", textContent: flagOf(code) }), ` ${code}`);
}
function pollLog(on) {
  if (!on) pullLog(); // while a call runs, the status bar polls the log (setBusy)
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

// --- the log: a panel over the status bar, shown and hidden with its button (Ctrl+`); its height dragged ---
const LOG_KEY = "acrmg.log";
function showLog(on) {
  const want = on === undefined ? $("log-panel").hidden : on;
  $("log-panel").hidden = !want;
  $("log-toggle").classList.toggle("on", want);
  if (want) {
    $("log-toggle").classList.remove("new", "warn");
    $("log").scrollTop = $("log").scrollHeight;
  }
  try {
    localStorage.setItem(LOG_KEY + ".open", want ? "1" : "0");
  } catch (_) {}
}
// new lines while the log is hidden: a dot on its button, in the warning colour for a warning or an error
function logNews(lines) {
  if (!$("log-panel").hidden) return;
  $("log-toggle").classList.add("new");
  if (lines.some((x) => /warning|error|failed|⚠/i.test(x))) $("log-toggle").classList.add("warn");
}
(function logPanel() {
  try {
    const h = localStorage.getItem(LOG_KEY + ".h");
    if (h) document.documentElement.style.setProperty("--log-h", h);
    if (localStorage.getItem(LOG_KEY + ".open") === "1") showLog(true);
  } catch (_) {}
  $("log-toggle").onclick = () => showLog();
  $("log-close").onclick = () => showLog(false);
  const bar = $("log-resize");
  bar.addEventListener("mousedown", (e) => {
    e.preventDefault();
    bar.classList.add("drag");
    document.body.classList.add("resizing-log");
    const bottom = $("statusbar").getBoundingClientRect().top;
    const move = (ev) => {
      const h = Math.max(60, Math.min(bottom - ev.clientY, window.innerHeight * 0.7));
      document.documentElement.style.setProperty("--log-h", `${h}px`);
    };
    const up = () => {
      bar.classList.remove("drag");
      document.body.classList.remove("resizing-log");
      removeEventListener("mousemove", move);
      removeEventListener("mouseup", up);
      try {
        localStorage.setItem(LOG_KEY + ".h", getComputedStyle(document.documentElement).getPropertyValue("--log-h"));
      } catch (_) {}
    };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  });
})();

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
async function openFile(result, keepView = false) {
  if (!result) return;
  const instead = result.opened_instead_of; // a route file whose saved copy is beside it opens as that copy
  setStatus(instead ? `Opening ${result.name}, the saved copy of ${instead}…` : `Opening ${result.name}…`);
  state.file = result;
  state.stage = null;
  state.preview = null;
  $("file").textContent = instead ? `${result.file}  (your saved copy of ${instead})` : result.file;
  $("file").classList.remove("muted");
  // the project is in OneDrive, or was saved by a newer app
  const warns = result.warnings || [];
  $("file-warnings").replaceChildren(...warns.map((w) => el("div", { textContent: `⚠ ${w}` })));
  $("file-warnings").hidden = !warns.length;
  $("stage-box").hidden = true;
  $("toml-panel").hidden = true;
  state.outlines = (await api("outlines")).stages;
  state.visible = new Set(state.outlines.map((o) => o.label));
  state.matched = {};
  $("export-kml").disabled = false;
  updateSave();
  buildTree();
  showAll(keepView);
  matchAll();
  state.fetch = {};
  refreshFetch();
  checkImagery(state.outlines.map((o) => o.label));
  api("warm_satellite").catch(() => {}); // the satellite tiles around the stages, made ahead in the background
  if (state.stepNo === STEP.install) inst.refresh();
}

// every stage matched to OSM roads in the background, one after the other, so the overview shows road shapes
async function matchAll() {
  const run = ++state.matching;
  const todo = state.outlines.filter((o) => !state.matched[o.label]);
  for (let i = 0; i < todo.length; i++) {
    if (run !== state.matching) return;
    const o = todo[i];
    if (!state.stage) setStatus(`Matching all stages to OSM roads: ${i + 1}/${todo.length} (${shown(o)})…`);
    try {
      const p = await api("preview", o.label, state.opts);
      state.matched[o.label] = p.route;
      if (run === state.matching) drawOverview();
    } catch (e) {
      reportError(`${shown(o)}: ${e.message}`);
    }
  }
  if (run === state.matching && !state.stage && $("status").textContent.startsWith("Matching all")) setStatus("");
  if (run === state.matching && !Object.keys(state.fetch).length) refreshFetch(); // not read while matching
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
      el("span", { className: "info" }, countryTag(loc.country))
    )
  );
  root.firstChild.onclick = () => {
    showAll();
    showLocation();
  };
  root.firstChild.oncontextmenu = (e) => {
    e.preventDefault();
    contextMenu(e, [["New stage (N)", newStage]]);
  };
  root.firstChild.title += " · click: every stage on the map, and the location's name and description · right-click: New stage";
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
    { className: `node stage${o.deleted ? " deleted" : ""}`, title: o.file + (o.exists ? " (exists)" : " (new)") + (o.deleted ? " · deleted: gone on Save (right-click: Keep stage)" : "") },
    twisty,
    box,
    stageSwatch(o),
    stageName(o),
    el("span", { className: "bstate" }),
    el("span", { className: "info", textContent: `${o.deleted ? "deleted · " : o.new ? "new · " : o.edited ? "edited · " : ""}${km(o.length_km)}${o.exists ? " · ✎" : ""}` })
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
  head.oncontextmenu = (e) => {
    e.preventDefault();
    contextMenu(e, [o.deleted ? ["Keep stage", () => keepStage(o)] : ["Delete stage…", () => deleteStage(o)]]);
  };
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
  if (o.side_roads) kids.append(sideRoadsNode(o));
  const nums = splitNumbers(o.marks);
  o.marks.forEach((m, i) => {
    const what = [m.timing, m.surface, m.look].filter(Boolean).join(" + ");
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
  updateFetchButtons();
  renderFetchSteps();
}

// a small menu at the mouse (right-click): items [text, action]
function contextMenu(e, items) {
  document.querySelectorAll(".ctx-menu").forEach((m) => m.remove());
  const menu = el("div", { className: "ctx-menu" });
  for (const [text, run] of items) {
    const b = el("button", { textContent: text });
    b.onclick = () => {
      menu.remove();
      run();
    };
    menu.append(b);
  }
  menu.style.left = `${e.clientX}px`;
  menu.style.top = `${e.clientY}px`;
  document.body.append(menu);
  setTimeout(() => document.addEventListener("mousedown", (ev) => !menu.contains(ev.target) && menu.remove(), { once: true }));
}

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
const VIEW_NEEDS = { terrain: "corridor", canopy: "canopy", pointcloud: "pointcloud", surface: "surface", ir: "stage_ir", "3d": "stage_ir" };
const VIEW_BUILT = ["surface", "ir", "3d"];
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
  $("loc-meta").textContent = `id ${f.location.id}` + (f.location.country ? ` · country ${f.location.country} (from the position)` : " · country: set in the stage files");
  $("location-edit").hidden = false;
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

// --- one stage ---
// keepView: the map stays where it is (a step change), else it shows the stage
async function selectStage(o, keepView = false) {
  checkImagery([o.label]);
  edgeEdit.showFor(o); // its road's edges drawn (those of the stage before go)
  if (state.stepNo === STEP.notes) return notes.select(o, keepView);
  if (state.stepNo === STEP.install) {
    // no map here: the stage is picked for Install stage / Uninstall stage
    state.stage = o;
    markSelected();
    return inst.select(o);
  }
  if (onTerrainStep()) return terrain.select(o, keepView);
  if (state.stepNo === STEP.build) {
    state.preview = null;
    build.view = null;
    return build.select(o, keepView);
  }
  $("location-edit").hidden = true;
  if (state.edit && state.stage !== o) toggleEdit(false);
  if (state.lineEdit && state.stage !== o) toggleLine(false);
  if (isOn(() => edgeEdit.on) && state.stage !== o) edgeEdit.toggle(false);
  highlight.clearLayers();
  state.stage = o;
  state.preview = null;
  state.visible.add(o.label);
  const li = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (li) li.querySelector("input").checked = true;
  markSelected();
  layers.route.clearLayers();
  layers.drawn.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  layers.side.clearLayers();
  $("legend").hidden = true;
  drawOverview();
  drawStageMarks();
  if (!keepView) map.fitBounds(L.latLngBounds(o.trace.map(ll)).pad(0.08));
  fillAllLidar();
  loadFetchChecks();
  await loadPreview();
}

async function loadPreview() {
  const o = state.stage;
  setStatus(`Matching ${shown(o)} to OSM roads… (the first time downloads them: up to a minute)`);
  $("stage-box").hidden = false;
  $("stage-title").textContent = shown(o);
  $("stage-place").value = placeOf(o);
  stageMeta([["file", o.file], ["route", "matching to OSM roads…"]]);
  $("errors").replaceChildren();
  pollLog(true);
  try {
    const p = await api("preview", o.label, state.opts);
    state.matched[o.label] = p.route;
    if (state.stage !== o) return; // another stage was chosen meanwhile
    state.preview = p;
    render(p);
    setStatus("");
    if (p.edited !== o.edited) await refreshOutline(o); // side roads filled in from OSM: an edit to save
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
    ...rows.map(([k, v]) => el("div", { className: "meta-row" }, el("span", { className: "k", textContent: k }), el("span", { className: k === "file" ? "mono" : "", textContent: v })))
  );
}

function render(p) {
  $("stage-box").hidden = false;
  $("revert").hidden = !(state.stage && state.stage.edited);
  $("revert").textContent = state.stage && state.stage.new ? "Remove stage" : "Revert";
  $("stage-title").textContent = shown(state.stage);
  $("stage-place").value = placeOf(state.stage);
  const timedKm = (() => {
    const s = p.marks.find((m) => m.timing === "start"), f = p.marks.find((m) => m.timing === "finish");
    return s && f ? km(f.km - s.km) : null;
  })();
  stageMeta([
    ["file", p.file + (state.stage.exists ? " (exists)" : " (new)")],
    ["route", km(p.route_km) + (timedKm ? `, timed ${timedKm}` : "")],
    ["roads", p.roads.join(", ") || "no numbered roads"],
  ]);
  $("errors").replaceChildren(...p.errors.map((n) => noteItem("div", n)));

  const sp = p.surfaces;
  const from = {
    placemarks: "from the placemarks",
    "--surface": "one surface for the stage",
    OSM: "from OSM (no surface placemarks)",
  };
  $("surface-source").textContent = from[sp.source] || sp.source;
  $("gravel").disabled = sp.source !== "OSM";
  $("osm-to-marks").hidden = sp.source !== "OSM";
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
  layers.drawn.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  layers.side.clearLayers();
  drawOverview(); // the other stages, dimmed

  const cum = cumulativeKm(p.route);
  const osmCuts = [{ km: 0, surface: p.osm_surfaces.start }, ...p.osm_surfaces.changes];
  osmCuts.forEach((c, i) => {
    const end = i + 1 < osmCuts.length ? osmCuts[i + 1].km : Infinity;
    const pts = p.route.filter((_, j) => cum[j] >= c.km - 0.002 && cum[j] <= end + 0.002).map(ll);
    if (pts.length > 1) L.polyline(pts, { color: surfaceColor(c.surface), weight: 14, opacity: 0.35 }).addTo(layers.osm);
  });

  // a white casing under every stretch, so the colours read on any background
  for (const seg of p.segments) {
    const run = seg.style === "runup" || seg.style === "runout";
    const casing = run ? "#ffffff" : casingFor(surfaceColor(seg.style));
    L.polyline(seg.coords.map(ll), { color: casing, weight: run ? 6 : 9, opacity: 0.9, interactive: false }).addTo(layers.route);
  }
  for (const seg of p.segments) {
    const run = seg.style === "runup" || seg.style === "runout";
    L.polyline(seg.coords.map(ll), {
      color: run ? RUN_COLOR : surfaceColor(seg.style),
      weight: run ? 4 : 6,
      dashArray: run ? "6 6" : null,
      opacity: 1,
    }).addTo(layers.route);
  }
  // the line as drawn (or as edited), for comparing with the route on the roads
  L.polyline(state.stage.trace.map(ll), { color: "#d93025", weight: 2, dashArray: "3 6", interactive: false }).addTo(layers.drawn);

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

  drawStageMarks();
  drawSideRoads(p);
  drawLegend(p);
}

// --- side roads: the stage folder's sideRoads sub-folder (filled in from OSM until the file has one) ---
const SIDE_COLOR = "#ff8a3d";
const SIDE_SOURCE = {
  file: "from the route file",
  osm: "filled in from OSM: Save writes them into the file (sideRoads folder)",
  edited: "edited: Save writes them into the file",
};
function drawSideRoads(p) {
  layers.side.clearLayers();
  const sr = p && p.side_roads;
  if (!sr) return;
  (sr.zones || []).forEach((z, i) => {
    const poly = L.polygon(z.coords.map(ll), { color: SIDE_COLOR, weight: 2, dashArray: "6 4", fillOpacity: 0.07 })
      .bindTooltip(`side roads ${z.length_m} m`, { permanent: true, direction: "center", className: "zone-label" })
      .addTo(layers.side);
    poly.on("click", () => editZoneLength(i));
    poly.on("contextmenu", (e) => {
      L.DomEvent.stop(e);
      removeZone(i);
    });
  });
  sr.roads.forEach((r, i) => {
    const pts = r.coords.map(ll);
    const len = cumulativeKm(r.coords).at(-1) * 1000;
    const tip = `Side road: ${r.name || "(no name)"} · ${r.surface || "no surface given"} · ${len.toFixed(0)} m to the tape · ${SIDE_SOURCE[sr.source]}<br><b>right-click to remove it</b>`;
    const sel = sideSelected() === i;
    // the selected one: a white glow under it, wider, until another is chosen
    if (sel) L.polyline(pts, { color: "#ffffff", weight: 16, opacity: 0.85, interactive: false }).addTo(layers.side);
    // an orange casing (a side road), its surface's colour inside
    L.polyline(pts, { color: SIDE_COLOR, weight: sel ? 9 : 7, opacity: 0.9, interactive: false }).addTo(layers.side);
    const line = L.polyline(pts, { color: r.surface ? surfaceColor(r.surface) : SIDE_COLOR, weight: sel ? 5 : 3.5, opacity: 1 })
      .bindTooltip(tip, { sticky: true })
      .addTo(layers.side);
    line.on("click", (e) => {
      if (sideDraw.on) return; // drawing: the click is a point (the map takes it)
      L.DomEvent.stop(e);
      sideRoadPopup(e.latlng, i);
    });
    line.on("contextmenu", (e) => {
      L.DomEvent.stop(e);
      removeSideRoad(i);
    });
    L.circleMarker(pts[pts.length - 1], { radius: 3, color: "#1d2228", weight: 1.5, fillColor: SIDE_COLOR, fillOpacity: 1, interactive: false }).addTo(layers.side);
  });
}
// the side roads drawn again after a change: on Route's map, or over Build's view (its junctions layer)
function redrawSideRoads(p, legend = true) {
  if (state.stepNo === STEP.build) return redrawJunctions();
  drawSideRoads(p);
  if (legend) drawLegend(p);
}

// the side road chosen in the tree or on the map: it stays marked on both until another is chosen
let sideSel = null; // {label, i}
function sideSelected() {
  return sideSel && state.stage && sideSel.label === state.stage.label ? sideSel.i : -1;
}
// the choice dropped (a click on the map elsewhere, Esc): nothing marked on the map or in the tree
function clearSideSelection() {
  if (!sideSel) return;
  sideSel = null;
  for (const n of document.querySelectorAll("#tree .node[data-side].sel")) n.classList.remove("sel");
  map.closePopup();
  if (state.preview) redrawSideRoads(state.preview, false);
}
map.on("click", () => {
  // a click on a side road stops before it gets here; while a tool takes clicks, the choice stays
  if (zone.on || sideDraw.on || state.edit || state.lineEdit || measure.on || drawing.on || isOn(() => edgeEdit.on)) return;
  clearSideSelection();
});

function selectSideRoad(i, zoom) {
  const o = state.stage,
    p = state.preview;
  if (!o || !p || !p.side_roads || !p.side_roads.roads[i]) return;
  sideSel = { label: o.label, i };
  redrawSideRoads(p, false);
  const li = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (li) {
    // the stage and its sideRoads folder opened, so the row shows
    if (li.classList.contains("collapsed")) {
      li.classList.remove("collapsed");
      li.querySelector(".twisty").textContent = "▼";
    }
    const folder = li.querySelector(".node[data-side]")?.closest("ul")?.parentElement;
    if (folder && folder.classList.contains("collapsed")) {
      folder.classList.remove("collapsed");
      sideOpen.add(o.label);
      const tw = folder.querySelector(".twisty");
      if (tw) tw.textContent = "▼";
    }
    for (const n of li.querySelectorAll(".node[data-side]")) n.classList.toggle("sel", Number(n.dataset.side) === i);
    const n = li.querySelector(`.node[data-side="${i}"]`);
    if (n) n.scrollIntoView({ block: "nearest" });
  }
  if (zoom) map.fitBounds(L.latLngBounds(p.side_roads.roads[i].coords.map(ll)).pad(1.5), { maxZoom: 18 });
}

const LENGTH_TITLE =
  "Length (m) of this piece. Where it forks, a larger value takes its branches on: it is the reach from its start";
// a click on a side road on the map: every side road under the pointer (a fork, a shared stretch), each with its
// settings (surface, length, remove), in a popup there; the one clicked is chosen in the tree too
function sideRoadPopup(latlng, hit) {
  const o = state.stage,
    p = state.preview;
  if (!o || !p || !p.side_roads) return;
  const at = map.latLngToLayerPoint(latlng);
  const near = p.side_roads.roads
    .map((r, i) => {
      const pts = r.coords.map((c) => map.latLngToLayerPoint(ll(c)));
      let d = Infinity;
      for (let k = 1; k < pts.length; k++) d = Math.min(d, L.LineUtil.pointToSegmentDistance(at, pts[k - 1], pts[k]));
      return { i, d };
    })
    .filter((x) => x.d <= 10 || x.i === hit)
    .map((x) => x.i);
  selectSideRoad(hit, false);
  const box = el("div", { className: "side-popup" });
  box.append(el("div", { className: "muted", textContent: near.length > 1 ? `${near.length} side roads here` : "Side road" }));
  for (const i of near) {
    const r = p.side_roads.roads[i];
    const m = cumulativeKm(r.coords).at(-1) * 1000;
    const pick = el("select", { title: "Surface" }, el("option", { value: "", textContent: "surface?" }));
    for (const s of (state.info && state.info.surfaces) || []) pick.append(el("option", { value: s.name, textContent: s.name, selected: r.surface === s.name }));
    // after a change the popup opens again in the same place, on what is there now
    const again = () => {
      const q = state.preview && state.preview.side_roads;
      if (!q || !q.roads.length) return map.closePopup();
      const at2 = map.latLngToLayerPoint(latlng);
      let best = 0,
        bd = Infinity;
      q.roads.forEach((r2, k) => {
        const pts = r2.coords.map((c) => map.latLngToLayerPoint(ll(c)));
        for (let j = 1; j < pts.length; j++) {
          const d = L.LineUtil.pointToSegmentDistance(at2, pts[j - 1], pts[j]);
          if (d < bd) [bd, best] = [d, k];
        }
      });
      sideRoadPopup(latlng, best);
    };
    pick.onchange = async () => {
      await setSideRoadSurface(i, pick.value);
      again();
    };
    const len = el("input", { type: "number", min: 1, max: 2000, step: 10, value: Math.round(m), title: LENGTH_TITLE });
    len.onchange = async () => {
      const v = parseFloat(len.value);
      if (v >= 1 && v <= 2000) {
        await sideCall("set_side_road_length", i, v);
        again();
      }
    };
    const del = el("button", { className: "danger", textContent: "Remove", title: "Remove this side road" });
    del.onclick = async () => {
      await removeSideRoad(i);
      again();
    };
    const name = el("a", { href: "#", className: i === hit ? "sel" : "", textContent: r.name || "(no name)", title: "Choose it (in the tree too)" });
    name.onclick = (e) => {
      e.preventDefault();
      selectSideRoad(i, false);
      for (const a of box.querySelectorAll("a")) a.classList.toggle("sel", a === name);
    };
    box.append(el("div", { className: "side-popup-row" }, name, pick, el("span", {}, len, " m"), del));
  }
  L.DomEvent.disableClickPropagation(box);
  L.popup({ closeButton: true, autoPan: true, maxWidth: 520 }).setLatLng(latlng).setContent(box).openOn(map);
}

// a side road's length in the tree: typed, it is traced again along OSM (a hand-drawn one is only cut)
function lengthBox(o, i, m) {
  const box = el("input", { type: "number", className: "side-length", min: 1, max: 2000, step: 10, value: Math.round(m), title: LENGTH_TITLE });
  box.onclick = (e) => e.stopPropagation();
  box.onchange = () => {
    const v = parseFloat(box.value);
    if (state.stage !== o) return setStatus(`Select ${shown(o)} first to change its side roads`);
    if (v >= 1 && v <= 2000) sideCall("set_side_road_length", i, v);
  };
  return el("span", { className: "info" }, box, " m");
}

// +OSM: the side roads OSM has that the list lacks (a branch not followed before), added; the rest kept
function addOsmButton(o) {
  const b = el("button", { className: "side-add", textContent: "+OSM", title: "Add the side roads OSM has that are not in the list (every branch, zone lengths); the others stay as they are" });
  b.onclick = async (e) => {
    e.stopPropagation();
    if (state.stage !== o) return setStatus(`Select ${shown(o)} first`);
    try {
      const before = state.preview && state.preview.side_roads;
      const r = await api("add_missing_side_roads", o.label);
      setStatus(r.added ? `${shown(o)}: ${r.added} side road${r.added > 1 ? "s" : ""} added from OSM (Save writes them)` : `${shown(o)}: no side road missing`);
      if (r.added) {
        if (before) pushUndo(o, { side: JSON.parse(JSON.stringify({ roads: before.roads, zones: before.zones || [] })) });
        await sideCall("set_side_zones", (before && before.zones) || [], { remember: false });
      }
    } catch (err) {
      reportError(err.message);
    }
  };
  return b;
}

// +Draw: a side road by hand (as the A key)
function drawButton(o) {
  const b = el("button", { className: "side-add", textContent: "+Draw", title: "Draw a side road by hand (A): start on the route or on a side road" });
  b.onclick = (e) => {
    e.stopPropagation();
    if (state.stage !== o) return setStatus(`Select ${shown(o)} first`);
    sideDraw.start();
  };
  return b;
}

// Refill: the folder filled again from OSM (zones kept), after the rules changed or edits went wrong
function refillButton(o) {
  const b = el("button", { className: "side-add", textContent: "Refill", title: "Replace the side roads with OSM's (every branch, roads that meet drawn once, zone lengths). The zones stay; edits to the side roads are lost" });
  b.onclick = async (e) => {
    e.stopPropagation();
    if (state.stage !== o) return setStatus(`Select ${shown(o)} first`);
    if (!confirm(`Replace the side roads of ${shown(o)} with OSM's? (the zones stay; your edits to the side roads are lost)`)) return;
    try {
      rememberSide();
      const r = await api("refill_side_roads", o.label);
      sideSel = null;
      await sideCall("set_side_zones", (state.preview.side_roads && state.preview.side_roads.zones) || [], { remember: false });
      setStatus(`${shown(o)}: ${r.count} side roads from OSM (Save writes them)`);
    } catch (err) {
      reportError(err.message);
    }
  };
  return b;
}

// the stage's sideRoads folder in the tree: opens like a folder, one item per side road (click: show it on the map;
// right-click: remove it). Which stages have it open is kept while the tree is redrawn.
const sideOpen = new Set();
function sideRoadsNode(o) {
  const sr = o.side_roads;
  const li = el("li", { className: sideOpen.has(o.label) ? "" : "collapsed" });
  const twisty = el("span", { className: "twisty", textContent: sideOpen.has(o.label) ? "▼" : "▶" });
  const head = el(
    "div",
    { className: "node", title: `sideRoads: ${SIDE_SOURCE[sr.source]}` },
    twisty,
    el("span", { className: "icon", textContent: "📁" }),
    el("span", { className: "name", textContent: `sideRoads · ${sr.roads.length}` }),
    el("span", { className: "info", textContent: sr.source === "file" ? "" : sr.source === "osm" ? "from OSM" : "edited" }),
    addOsmButton(o),
    refillButton(o),
    drawButton(o)
  );
  const toggle = () => {
    li.classList.toggle("collapsed");
    const open = !li.classList.contains("collapsed");
    open ? sideOpen.add(o.label) : sideOpen.delete(o.label);
    twisty.textContent = open ? "▼" : "▶";
  };
  twisty.onclick = (e) => {
    e.stopPropagation();
    toggle();
  };
  head.onclick = () => {
    toggle();
    const pts = sr.roads.flatMap((r) => r.coords.map(ll));
    if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.1));
  };
  li.append(head);
  const items = el("ul");
  (sr.zones || []).forEach((z, i) => {
    const node = el(
      "div",
      { className: "node", title: "A zone: the side roads whose junction is in it reach this length. Click: change it; right-click: remove it" },
      el("span", { className: "twisty" }),
      el("span", { className: "icon", textContent: "▱" }),
      el("span", { className: "name", textContent: `zone · ${z.length_m} m` })
    );
    node.onclick = () => {
      map.fitBounds(L.latLngBounds(z.coords.map(ll)).pad(0.2));
      if (state.stage === o) editZoneLength(i);
    };
    node.oncontextmenu = (e) => {
      e.preventDefault();
      if (state.stage === o) removeZone(i);
    };
    items.append(el("li", {}, node));
  });
  sr.roads.forEach((r, i) => {
    const m = cumulativeKm(r.coords).at(-1) * 1000;
    // its surface: a choice in the tree (the last word of its name in the route file)
    const pick = el("select", { className: "side-surface", title: "This side road's surface" }, el("option", { value: "", textContent: "surface?" }));
    for (const s of (state.info && state.info.surfaces) || []) pick.append(el("option", { value: s.name, textContent: s.name, selected: r.surface === s.name }));
    pick.onclick = (e) => e.stopPropagation();
    pick.onchange = () => {
      if (state.stage === o) setSideRoadSurface(i, pick.value);
      else setStatus(`Select ${shown(o)} first to change its side roads`);
    };
    const node = el(
      "div",
      { className: "node", title: `${r.name || "(no name)"}: ${m.toFixed(0)} m from the junction to the tape · right-click to remove` },
      el("span", { className: "twisty" }),
      el("span", { className: "lineicon", style: `background:${r.surface ? surfaceColor(r.surface) : SIDE_COLOR}; outline: 2px solid ${SIDE_COLOR}` }),
      el("span", { className: "name", textContent: r.name || "(no name)" }),
      pick,
      lengthBox(o, i, m)
    );
    node.dataset.side = i;
    if (sideSel && sideSel.label === o.label && sideSel.i === i) node.classList.add("sel");
    node.onclick = () => {
      if (state.stage !== o) return map.fitBounds(L.latLngBounds(r.coords.map(ll)).pad(1.5), { maxZoom: 18 });
      selectSideRoad(i, true);
    };
    node.oncontextmenu = (e) => {
      e.preventDefault();
      if (state.stage === o) removeSideRoad(i);
      else setStatus(`Select ${shown(o)} first to remove its side roads`);
    };
    items.append(el("li", {}, node));
  });
  li.append(items);
  return li;
}
// --- side-road zones: a polygon in which the side roads reach a given length (sideRoads folder, "150 m") ---
const zone = {
  on: false,
  pts: [],
  layer: L.layerGroup(),
  toggle() {
    this.on ? this.cancel() : this.start();
  },
  start() {
    if (!state.stage || !state.preview || !state.preview.side_roads) return setStatus("Select a stage first: zones set the length of its side roads");
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.toggle();
    this.on = true;
    this.pts = [];
    this.layer.addTo(map);
    $("map").style.cursor = "crosshair";
    setStatus("Side-road zone: click its corners; click the first corner or press Enter to close it. Backspace: undo, Esc: cancel");
    updateTools();
  },
  add(latlng) {
    if (this.pts.length >= 3 && map.latLngToContainerPoint(this.pts[0]).distanceTo(map.latLngToContainerPoint(latlng)) < 12) return this.finish();
    this.pts.push(latlng);
    this.draw();
  },
  undo() {
    this.pts.pop();
    this.draw();
  },
  draw() {
    this.layer.clearLayers();
    if (this.pts.length > 1) L.polyline(this.pts, { color: SIDE_COLOR, weight: 2, dashArray: "6 4", interactive: false }).addTo(this.layer);
    this.pts.forEach((p, i) => L.circleMarker(p, { radius: i ? 3 : 5, color: SIDE_COLOR, weight: 2, fillOpacity: 1, interactive: false }).addTo(this.layer));
  },
  async finish() {
    if (this.pts.length < 3) return setStatus("A zone needs three corners at least");
    const coords = this.pts.map((p) => [p.lng, p.lat]);
    this.cancel();
    const v = prompt("Side roads in this zone reach (m):", "150");
    const length = parseFloat(v);
    if (!v || !(length >= 1 && length <= 2000)) return;
    const zones = [...(state.preview.side_roads.zones || []), { length_m: length, coords }];
    await sideCall("set_side_zones", zones);
  },
  cancel() {
    this.on = false;
    this.pts = [];
    this.layer.clearLayers();
    map.removeLayer(this.layer);
    $("map").style.cursor = "";
    setStatus("");
    updateTools();
  },
};
map.on("click", (e) => zone.on && zone.add(e.latlng));

// --- a side road drawn by hand: it starts on the route or on a side road (snapped there), then its points ---
const sideDraw = {
  on: false,
  pts: [],
  layer: L.layerGroup(),
  rubber: null,
  toggle() {
    this.on ? this.cancel() : this.start();
  },
  start() {
    const p = state.preview;
    if (!state.stage || !p || !p.side_roads) return setStatus("Select a stage first: its side roads are drawn on its route");
    if (zone.on) zone.cancel();
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.toggle();
    if (state.stepNo === STEP.build && typeof build !== "undefined" && build.pinEdit) togglePins(false);
    this.on = true;
    this.pts = [];
    this.layer.addTo(map);
    $("map").style.cursor = "crosshair";
    setStatus("New side road: click on the route or on a side road to start it there");
    updateTools();
  },
  // the route and the side roads, as polylines of layer points, to snap the first point onto
  snap(latlng) {
    const p = state.preview;
    const at = map.latLngToLayerPoint(latlng);
    const lines = [p.route || [], ...p.side_roads.roads.map((r) => r.coords)];
    let best = null,
      bd = 25; // px
    for (const line of lines) {
      const pts = line.map((c) => map.latLngToLayerPoint(ll(c)));
      for (let k = 1; k < pts.length; k++) {
        const q = L.LineUtil.closestPointOnSegment(at, pts[k - 1], pts[k]);
        const d = q.distanceTo(at);
        if (d < bd) [bd, best] = [d, q];
      }
    }
    return best && map.layerPointToLatLng(best);
  },
  add(latlng) {
    if (!this.pts.length) {
      const s = this.snap(latlng);
      if (!s) return setStatus("Start the side road on the route or on a side road (click on it)");
      this.pts.push(s);
      setStatus("New side road: click its points; click the last one again or press Enter to finish (Backspace: undo, Esc: cancel)");
    } else {
      const last = this.pts[this.pts.length - 1];
      if (this.pts.length >= 2 && map.latLngToContainerPoint(last).distanceTo(map.latLngToContainerPoint(latlng)) < 10) return this.finish();
      this.pts.push(latlng);
    }
    this.draw();
  },
  undo() {
    this.pts.pop();
    this.draw();
  },
  draw() {
    this.layer.clearLayers();
    if (this.pts.length > 1) L.polyline(this.pts, { color: SIDE_COLOR, weight: 4, dashArray: "6 4", interactive: false }).addTo(this.layer);
    this.pts.forEach((p, i) => L.circleMarker(p, { radius: i ? 3 : 5, color: SIDE_COLOR, weight: 2, fillOpacity: 1, interactive: false }).addTo(this.layer));
    this.rubber = null;
  },
  move(latlng) {
    if (!this.on || !this.pts.length) return;
    if (!this.rubber) this.rubber = L.polyline([], { color: SIDE_COLOR, weight: 2, dashArray: "2 6", interactive: false }).addTo(this.layer);
    this.rubber.setLatLngs([this.pts[this.pts.length - 1], latlng]);
  },
  async finish() {
    if (this.pts.length < 2) return setStatus("A side road needs a start and one more point at least");
    const coords = this.pts.map((p) => [p.lng, p.lat]);
    const end = this.pts[this.pts.length - 1];
    this.cancel();
    const name = (prompt("Name of the side road (can be left empty):", "") || "").trim();
    const p = state.preview;
    if (!p || !p.side_roads) return;
    await setSideRoads([...p.side_roads.roads, { name, surface: "", coords }]);
    const i = state.preview.side_roads.roads.length - 1;
    sideRoadPopup(end, i); // its surface and length, at once
    setStatus(`${shown(state.stage)}: side road added (choose its surface; Save writes it, Ctrl+Z takes it back)`);
  },
  cancel() {
    this.on = false;
    this.pts = [];
    this.rubber = null;
    this.layer.clearLayers();
    map.removeLayer(this.layer);
    $("map").style.cursor = "";
    setStatus("");
    updateTools();
  },
};
map.on("click", (e) => sideDraw.on && sideDraw.add(e.latlng));
map.on("mousemove", (e) => sideDraw.move(e.latlng));
async function editZoneLength(i) {
  const z = state.preview.side_roads.zones[i];
  const v = prompt("Side roads in this zone reach (m):", String(z.length_m));
  const length = parseFloat(v);
  if (!v || !(length >= 1 && length <= 2000)) return;
  await sideCall("set_side_zones", state.preview.side_roads.zones.map((x, j) => (j === i ? { ...x, length_m: length } : x)));
}
async function removeZone(i) {
  if (!confirm("Remove this side-road zone? (its side roads keep their length)")) return;
  await sideCall("set_side_zones", state.preview.side_roads.zones.filter((_, j) => j !== i));
}
// the side roads and zones as they are, kept for Ctrl+Z before a change
function rememberSide() {
  const o = state.stage,
    sr = state.preview && state.preview.side_roads;
  if (!o || !sr) return;
  const copy = JSON.parse(JSON.stringify({ roads: sr.roads, zones: sr.zones || [] }));
  pushUndo(o, { side: copy });
}
async function restoreSide(o, side) {
  if (state.stage !== o) return;
  sideSel = null;
  await sideCall("restore_side_roads", side.roads, side.zones, { remember: false });
  setStatus(`${shown(o)}: side roads as they were`);
}
// a side-road change in the session, then the stage drawn again from it (an options object last: {remember})
async function sideCall(fn, ...args) {
  const o = state.stage;
  if (!o) return;
  const opts = args.length && args[args.length - 1] && typeof args[args.length - 1] === "object" && "remember" in args[args.length - 1] ? args.pop() : {};
  if (opts.remember !== false) rememberSide();
  try {
    await api(fn, o.label, ...args);
    const p = await api("preview", o.label, state.opts);
    if (state.stage !== o) return;
    state.preview = p;
    redrawSideRoads(p);
    await refreshOutline(o);
  } catch (e) {
    reportError(e.message);
  }
}
async function removeSideRoad(i) {
  const p = state.preview;
  if (!p || !p.side_roads) return;
  if (sideSel && state.stage && sideSel.label === state.stage.label) {
    if (sideSel.i === i) sideSel = null;
    else if (sideSel.i > i) sideSel = { ...sideSel, i: sideSel.i - 1 };
  }
  await setSideRoads(p.side_roads.roads.filter((_, j) => j !== i));
}
async function setSideRoadSurface(i, surface) {
  const p = state.preview;
  if (!p || !p.side_roads) return;
  await setSideRoads(p.side_roads.roads.map((r, j) => (j === i ? { ...r, surface } : r)));
}
async function setSideRoads(roads) {
  const o = state.stage,
    p = state.preview;
  if (!o || !p) return;
  rememberSide();
  try {
    await api("set_side_roads", o.label, roads);
  } catch (e) {
    reportError(e.message);
    return;
  }
  p.side_roads = { source: "edited", roads };
  redrawSideRoads(p);
  await refreshOutline(o);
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
  const sr = p.side_roads;
  if (sr) {
    // a toggle: the side roads shown or hidden on the map (kept)
    const box = el("input", { type: "checkbox", checked: view.sideRoads !== false });
    box.onchange = () => {
      view.sideRoads = box.checked;
      saveView();
      box.checked && routeOn.value ? layers.side.addTo(map) : map.removeLayer(layers.side);
    };
    $("legend").append(
      el("div", { className: "legend-sep" }),
      el(
        "label",
        { className: "legend-toggle", title: `${SIDE_SOURCE[sr.source]} · show or hide them on the map` },
        box,
        el("span", { className: "swatch", style: `background:${SIDE_COLOR}` }),
        el("span", { textContent: `side roads: ${sr.roads.length}${sr.source === "file" ? "" : sr.source === "osm" ? " (from OSM, not saved)" : " (edited, not saved)"}` })
      )
    );
    if (view.sideRoads === false) map.removeLayer(layers.side);
  }
  $("legend").append(el("div", { className: "legend-sep" }), edgesToggle("road edges drawn (W)", EDGE_COLOURS[2]));
  if (state.stage) edgeEdit.showFor(state.stage); // however the stage was selected (a project opened, a step)
  $("legend").hidden = false;
}

async function showToml() {
  if (!state.preview) return;
  $("toml-panel").hidden = false;
  $("toml-name").textContent = state.preview.file;
  $("toml").textContent = "…";
  try {
    $("toml").textContent = (await api("stage_text", state.stage.label, state.opts)).text;
  } catch (e) {
    $("toml").textContent = e.message;
  }
}

// --- the selected stage's placemarks: shown, or edited ---
function drawStageMarks() {
  layers.marks.clearLayers();
  const o = state.stage;
  if (!o) return;
  const p = state.preview;
  if (state.edit) {
    const nums = splitNumbers(o.marks);
    o.marks.forEach((m, i) => {
      const mk = mapBadge(m, nums[i], {
        draggable: true,
        title: `${markTitle(m)}<br><span class="muted">click to change · drag to move · right-click to delete</span>`,
      });
      mk.on("dragend", () => {
        const at = snapToRoute(mk.getLatLng(), 25);
        editMarks((ms) => Object.assign(ms[i], { lat: at.lat, lon: at.lng }));
      });
      mk.on("contextmenu", (e) => {
        L.DomEvent.preventDefault(e.originalEvent);
        editMarks((ms) => ms.splice(i, 1));
      });
      mk.on("click", () => {
        const current = m.timing && !m.surface ? m.timing : !m.timing && m.surface ? m.surface : null;
        // a surface change keeps its look while the new surface takes it
        const withLook = (word) => (m.look && !m.timing && looksOf(word).includes(m.look) ? `${word} ${m.look}` : word);
        markMenu(mk.getLatLng(), `${m.name}: change to`, (word) => editMarks((ms) => (ms[i].name = markName(withLook(word)))), {
          current,
          look: !m.timing && m.surface ? { surface: m.surface, value: m.look, pick: (name) => editMarks((ms) => (ms[i].name = markName(name))) } : null,
          onDelete: () => editMarks((ms) => ms.splice(i, 1)),
        });
      });
      mk.addTo(layers.marks);
    });
    drawOsmSuggestions(o);
    return;
  }
  if (p) {
    const nums = splitNumbers(p.marks);
    p.marks.forEach((m, i) => mapBadge(m, nums[i], { title: markTitle(m, m.km) }).addTo(layers.marks));
    for (const c of p.surfaces.source === "OSM" ? p.surfaces.changes : []) {
      const m = { surface: c.surface, lat: c.lat, lon: c.lon };
      mapBadge(m, null, { osm: true, title: `${c.surface} · ${km(c.km)}<br>${c.note}` }).addTo(layers.marks);
    }
  } else {
    const nums = splitNumbers(o.marks);
    o.marks.forEach((m, i) => mapBadge(m, nums[i]).addTo(layers.marks));
  }
}

// while editing: OSM's surface changes that have no placemark yet, faint; a click makes one a placemark
function drawOsmSuggestions(o) {
  const p = state.preview;
  if (!p) return;
  const osm = p.osm_surfaces;
  const start = p.route[0];
  const suggestions = [{ surface: osm.start, lon: start[0], lat: start[1], km: 0, note: osm.start_note }, ...osm.changes];
  for (const c of suggestions) {
    const near = o.marks.some((m) => m.surface === c.surface && map.distance([m.lat, m.lon], [c.lat, c.lon]) < 40);
    if (near) continue;
    const m = { surface: c.surface, lat: c.lat, lon: c.lon };
    const mk = mapBadge(m, null, {
      osm: true,
      title: `OSM suggests ${c.surface} here (${km(c.km)})<br>${c.note}<br><b>click to add it as a placemark</b>`,
    });
    mk.on("click", () => editMarks((ms) => ms.push({ name: markName(c.surface), lat: c.lat, lon: c.lon })));
    mk.addTo(layers.marks);
  }
}

function snapToRoute(latlng, px) {
  const p = state.preview;
  if (!p) return latlng;
  const at = map.latLngToContainerPoint(latlng);
  let best = null,
    bd = Infinity;
  for (const c of p.route) {
    const d = map.latLngToContainerPoint(ll(c)).distanceTo(at);
    if (d < bd) (bd = d), (best = c);
  }
  return bd <= px ? L.latLng(ll(best)) : latlng;
}

function toggleEdit(on) {
  const want = on === undefined ? !state.edit : on;
  if (want && !state.stage) {
    setStatus("Select a stage first, then edit its placemarks");
    return;
  }
  if (want && state.lineEdit) toggleLine(false);
  if (want && isOn(() => edgeEdit.on)) edgeEdit.toggle(false);
  if (want && !map.hasLayer(layers.marks)) setMarks(true); // placemarks hidden (M) could not be edited
  state.edit = want;
  if (want && measure.on) measure.finish();
  map.getContainer().classList.toggle("editing", want);
  $("edit").textContent = want ? "Done editing" : "Edit placemarks";
  $("edit").classList.toggle("primary", want);
  updateTools();
  drawStageMarks();
  setStatus(
    want
      ? `Editing ${state.stage.label}: click a placemark to change it, drag to move, right-click to delete, click the map to add · Ctrl+Z undo · E done`
      : ""
  );
}

function markName(word) {
  const o = state.stage;
  return o.in_folder ? word : `${o.code} ${word}`;
}

const FAR_MARK_M = 200; // a placemark this far from its stage's line (a start before it: the run-up is ~100 m)
// metres from a placemark to the stage's line (as drawn), along the ground
function metresFromLine(o, m) {
  const R = 6371008.8,
    k = Math.PI / 180,
    cos = Math.cos(m.lat * k);
  const xy = (lat, lon) => L.point((lon - m.lon) * k * R * cos, (lat - m.lat) * k * R);
  const pts = o.trace.map(([lon, lat]) => xy(lat, lon));
  if (pts.length === 1) return pts[0].distanceTo(L.point(0, 0));
  let d = Infinity;
  for (let i = 1; i < pts.length; i++) d = Math.min(d, L.LineUtil.pointToSegmentDistance(L.point(0, 0), pts[i - 1], pts[i]));
  return d;
}

async function editMarks(change) {
  const o = state.stage;
  const before = o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon }));
  const ms = before.map((m) => ({ ...m }));
  change(ms);
  // a placemark put or moved far from the stage's line is likely meant for another stage: asked first
  const moved = ms.filter((m) => !before.some((b) => b.lat === m.lat && b.lon === m.lon));
  const far = moved.filter((m) => metresFromLine(o, m) > FAR_MARK_M);
  if (far.length && !confirm(`${far.map((m) => m.name).join(", ")}: ${Math.round(metresFromLine(o, far[0]))} m from ${shown(o)}'s line.

Placemarks belong to the stage selected (${shown(o)}). Put it there anyway?`)) return;
  pushUndo(o, { marks: before });
  await commitMarks(o, ms);
}

// an edit kept for Ctrl+Z (what was there before it); a new edit ends what Ctrl+Y could redo
function pushUndo(o, entry) {
  (state.undo[o.label] = state.undo[o.label] || []).push(entry);
  state.redo[o.label] = [];
}
// the stage as it is now, in the kind of an undo entry (to go back to it: Ctrl+Y after Ctrl+Z, or the other way)
function nowLike(o, entry) {
  if (entry.side) {
    const sr = state.preview && state.preview.side_roads;
    return sr ? { side: JSON.parse(JSON.stringify({ roads: sr.roads, zones: sr.zones || [] })) } : null;
  }
  if (entry.line) return { line: o.trace.map((c) => [...c]) };
  return { marks: o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon })) };
}
async function applyEntry(o, entry) {
  if (entry.side) await restoreSide(o, entry.side);
  else if (entry.line) await commitLine(o, entry.line);
  else await commitMarks(o, entry.marks);
}
async function undoEdit() {
  const o = state.stage;
  const stack = o && state.undo[o.label];
  if (!stack || !stack.length) return;
  const last = stack.pop();
  const now = nowLike(o, last);
  if (now) (state.redo[o.label] = state.redo[o.label] || []).push(now);
  await applyEntry(o, last);
}
async function redoEdit() {
  const o = state.stage;
  const stack = o && state.redo[o.label];
  if (!stack || !stack.length) return setStatus("Nothing to redo");
  const next = stack.pop();
  const now = nowLike(o, next);
  if (now) (state.undo[o.label] = state.undo[o.label] || []).push(now);
  await applyEntry(o, next);
}

async function commitMarks(o, ms) {
  try {
    await api("set_marks", o.label, ms);
    await refreshOutline(o);
    if (state.stepNo === STEP.build) {
      // an undo in the build view: judge the start again there
      state.preview = null;
      await refreshStates();
      await loadBuilt(o, false);
      return;
    }
    drawStageMarks();
    await loadPreview();
  } catch (e) {
    reportError(e.message);
  }
}

async function refreshOutline(o) {
  Object.assign(o, await api("outline", o.label));
  refreshFetchSoon(); // the line may have left its data
  const old = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (old) {
    const open = !old.classList.contains("collapsed");
    const fresh = stageNode(o);
    if (open) {
      fresh.classList.remove("collapsed");
      fresh.querySelector(".twisty").textContent = "▼";
    }
    old.replaceWith(fresh);
    markSelected();
  }
  updateSave();
  $("revert").hidden = !o.edited;
  $("revert").textContent = o.new ? "Remove stage" : "Revert";
}

// Delete stage (right-click in the tree): a new one at once; one in the project is struck through until Save, which
// puts its folder into the recycle bin
async function deleteStage(o) {
  const what = o.new
    ? `Remove the new stage ${shown(o)}? It is not saved yet.`
    : `Delete ${shown(o)}?

On Save its folder goes into the recycle bin, whole: its route, stage file, pacenotes, the data fetched and its Stage IRs (restored from there, it is back when the project opens again). Until then it is struck through, and right-click, Keep stage, takes it back.

A folder larger than the recycle bin may be deleted outright by the system. A stage installed in the game stays there: remove it there.`;
  if (!confirm(what)) return;
  try {
    const r = await api("delete_stage", o.label);
    state.file = r.file;
    if (o.new) return await reloadStages(null);
    await refreshOutline(o);
    setStatus(`${shown(o)} deleted: Save removes it (right-click it: Keep stage)`);
  } catch (e) {
    reportError(e.message);
  }
}
async function keepStage(o) {
  try {
    const r = await api("keep_stage", o.label);
    state.file = r.file;
    await refreshOutline(o);
    setStatus("");
  } catch (e) {
    reportError(e.message);
  }
}

async function revertStage() {
  const o = state.stage;
  if (o && o.new) {
    if (!confirm(`Remove the new stage ${shown(o)}?`)) return;
    try {
      const r = await api("remove_stage", o.label);
      state.file = r.file;
      await reloadStages(null);
    } catch (e) {
      reportError(e.message);
    }
    return;
  }
  if (!o || !confirm(`Forget the edits of ${shown(o)} and use the file's placemarks again?`)) return;
  await api("revert", o.label);
  state.undo[o.label] = [];
  state.redo[o.label] = [];
  await refreshOutline(o);
  drawStageMarks();
  drawLineHandles();
  if (isOn(() => edgeEdit.on)) edgeEdit.load(o); // the road's edges as in the file
  drawOverview();
  await loadPreview();
}

async function afterSave(r, what) {
  const id = state.stage && state.stage.stage_id; // found again by its stage id (its folder may be saved as "SS1")
  const view = { center: map.getCenter(), zoom: map.getZoom() }; // the map stays where it was
  // Build's line refining goes on after the save, with its undo (the line saved is the line refined)
  const refining = state.stepNo === STEP.build && build.vertsKey ? { pinEdit: build.pinEdit, verts: build.verts, base: build.base, undo: build.undo, redo: build.redo, key: build.vertsKey } : null;
  await openFile(r.file, true);
  const o = id && state.outlines.find((x) => x.stage_id === id);
  if (o) await selectStage(o, true); // keep the view: a save changes nothing on the map
  if (refining && o && o.label === refining.key && state.stepNo === STEP.build) {
    if (refining.pinEdit) togglePins(true);
    Object.assign(build, { verts: refining.verts, base: refining.base, undo: refining.undo, redo: refining.redo, vertsKey: refining.key });
    drawPins(build.view);
  }
  map.setView(view.center, view.zoom, { animate: false });
  const notesSaved = (r.pacenotes || []).length ? ` · pacenotes of ${r.pacenotes.join(", ")} saved (Build puts them in the Stage IR)` : "";
  setStatus(`${what} ${r.path || state.file.project || ""}` + (r.from ? " (the file opened stays as it was; the app now works on the project)" : "") + notesSaved);
}

async function saveFile() {
  if (!state.file || !(await applyLocation())) return;
  if (!anyEdits()) return;
  try {
    let r = await api("save");
    if (r.error) return reportError(r.error);
    if (r.confirm_move) {
      // the location or a stage was renamed: its folder or files, stage ids, data and Stage IR ids move
      const m = r.confirm_move;
      const ids = m.stages.map(([a, b]) => `  ${a} → ${b}`).join("\n");
      const where = m.from !== m.to ? `The location's name changed, so it moves: ${m.from} → ${m.to}` : "A stage's name changed, so its files move.";
      if (!confirm(`${where}${ids ? `

Stage ids (and their data, Stage IR ids):
${ids}` : ""}

A stage already installed in the game stays there under its old name and is no longer updated: remove it there, then build and install it again.

Move and save?`)) return;
      r = await api("save", false, true);
      if (r.error) return reportError(r.error);
    }
    if (r.confirm_overwrite) {
      if (!confirm(`${r.confirm_overwrite} is there from an earlier save.

Replace it with these edits? (Cancel: keep it; Save as… writes elsewhere)`)) return;
      r = await api("save", true, true);
    }
    await afterSave(r, "Saved");
  } catch (e) {
    reportError(e.message);
  }
}

// OSM's surfaces as placemarks: the start surface at the line start, a placemark at each change; then edit them
async function osmToMarks() {
  const p = state.preview;
  if (!p || p.surfaces.source !== "OSM") return;
  const sp = p.surfaces;
  const start = p.route[0];
  const add = [
    { name: markName(sp.start), lon: start[0], lat: start[1] },
    ...sp.changes.map((c) => ({ name: markName(c.surface), lon: c.lon, lat: c.lat })),
  ];
  await editMarks((ms) => ms.push(...add));
  if (!state.edit) toggleEdit(true);
  setStatus(`${add.length} surface placemarks from OSM: drag, click or right-click them to adjust (B for the aerial imagery) · Ctrl+Z undo`);
}

// --- the drawn line: points to drag, faint middle points to drag in a new one, right-click to delete ---
function toggleLine(on) {
  const want = on === undefined ? !state.lineEdit : on;
  if (want && !state.stage) {
    setStatus("Select a stage first, then edit its line");
    return;
  }
  if (want && state.edit) toggleEdit(false);
  if (want && measure.on) measure.finish();
  if (want && isOn(() => edgeEdit.on)) edgeEdit.toggle(false);
  state.lineEdit = want;
  extendFrom = null;
  map.getContainer().classList.toggle("line-editing", want);
  // the stage's line as it was drawn (by surface) is hidden while it is edited, as in Build: only the line edited shows
  if (want) map.removeLayer(layers.route);
  else if (routeOn.value && state.stepNo === STEP.route) layers.route.addTo(map); // Terrain draws its own road
  drawOverview(); // and its overview line (drawn until it is matched to the roads)
  updateTools();
  drawLineHandles();
  setStatus(
    want
      ? `Editing the line of ${shown(state.stage)}: drag a point to move it, double-click one to round the line through it, drag a faint middle point to add one, right-click a point to delete it · to extend it: click its start or end (the larger points), then Shift+click the map (${drawing.follow ? "along the roads" : "straight"}, F; ${fmtM(EXTEND_MAX_M)} at a time) · Ctrl+Z undo · L done`
      : ""
  );
}

// the line's vertices as Build shows them (build.js): few where it is straight, more in bends; moved ones are joined
// by a smooth curve, the line between untouched ones stays as it was. Each change is one edit (Ctrl+Z). The vertices
// stay while the line is what they made (as in Build); the line changed otherwise (undo, extended, rounded, another
// stage), they are taken from it again.
const lineVerts = { label: null, base: null, verts: null, line: null };
const sameLine = (a, b) => a && b && a.length === b.length && a.every((p, i) => Math.abs(p[0] - b[i][0]) < 2e-7 && Math.abs(p[1] - b[i][1]) < 2e-7);
function drawLineHandles() {
  lineLayer.clearLayers();
  const o = state.stage;
  if (!state.lineEdit || !o) return;
  if (lineVerts.label !== o.label || !sameLine(lineVerts.line, o.trace)) {
    const b = o.trace.map((c) => [...c]);
    Object.assign(lineVerts, { label: o.label, base: b, verts: editVertices(b), line: b });
  }
  const { base, verts } = lineVerts;
  const lineFrom = (vs) => lineOf(vs, base).map(([lon, lat]) => [lat, lon]);
  // the line now (the vertices kept may have made it from `base`, the line when editing started)
  const poly = L.polyline(o.trace.map(ll), { pane: "lineEdit", color: "#d93025", weight: 3, dashArray: "6 5", interactive: false }).addTo(lineLayer);
  const vIcon = L.divIcon({ className: "", html: '<div class="vtx"></div>', iconSize: [12, 12], iconAnchor: [6, 6] });
  // the line's start and end: larger, and a click (not a drag) chooses one to extend from
  const endIcon = (sel) => L.divIcon({ className: "", html: `<div class="vtx end${sel ? " sel" : ""}"></div>`, iconSize: [18, 18], iconAnchor: [9, 9] });
  const mIcon = L.divIcon({ className: "", html: '<div class="mid"></div>', iconSize: [10, 10], iconAnchor: [5, 5] });
  // the vertices after a change: the line (a curve through the moved ones) on the map while dragging, then committed
  const changed = (change) => {
    const vs = verts.map((p) => ({ ...p }));
    change(vs);
    return vs;
  };
  const commit = (change) => {
    const vs = changed(change);
    const line = lineOf(vs, base);
    Object.assign(lineVerts, { verts: vs, line }); // kept: the next draw finds the line they made
    return commitLineEdit((c) => c.splice(0, c.length, ...line));
  };
  const moveTo = (i, q) => (vs) => Object.assign(vs[i], { lat: q.lat, lon: q.lng, touched: true });
  const insertAt = (i, q) => (vs) => vs.splice(i + 1, 0, { lat: q.lat, lon: q.lng, touched: true });
  verts.forEach((p, i) => {
    const end = i === 0 ? "start" : i === verts.length - 1 ? "end" : null;
    const v = end
      ? L.marker([p.lat, p.lon], { icon: endIcon(extendFrom === end), draggable: true, zIndexOffset: 2100, title: `the line's ${end}: click to extend it from here (then Shift+click the map) · drag to move · right-click to delete` })
      : L.marker([p.lat, p.lon], { icon: vIcon, draggable: true, zIndexOffset: 2000, title: "drag to move · double-click to round the line through it · right-click to delete" });
    if (end)
      v.on("click", () => {
        extendFrom = extendFrom === end ? null : end; // a second click lets go of it
        drawLineHandles();
        setStatus(extendFrom ? `Extending ${shown(o)} from its ${end}: Shift+click the map, within ${fmtM(EXTEND_MAX_M)} · click the point again to stop` : "");
      });
    v.on("drag", (e) => poly.setLatLngs(lineFrom(changed(moveTo(i, e.latlng)))));
    if (!end)
      v.on("dblclick", (e) => {
        L.DomEvent.stop(e.originalEvent); // not the map's zoom
        if (!p.touched) commit((vs) => (vs[i].touched = true)); // where it is: the line rounded through it
      });
    v.on("dragend", () => commit(moveTo(i, v.getLatLng())));
    v.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      if (verts.length > 2)
        commit((vs) => {
          vs.splice(i, 1);
          if (vs[i - 1]) vs[i - 1].touched = true;
          if (vs[i]) vs[i].touched = true;
        });
    });
    v.addTo(lineLayer);
  });
  for (let i = 0; i + 1 < verts.length; i++) {
    const a = verts[i],
      b = verts[i + 1];
    const m = L.marker([(a.lat + b.lat) / 2, (a.lon + b.lon) / 2], {
      icon: mIcon,
      draggable: true,
      zIndexOffset: 1500,
      title: "drag to add a point",
    });
    m.on("drag", (e) => poly.setLatLngs(lineFrom(changed(insertAt(i, e.latlng)))));
    m.on("dragend", () => commit(insertAt(i, m.getLatLng())));
    m.addTo(lineLayer);
  }
}

async function commitLineEdit(change) {
  const o = state.stage;
  const before = o.trace.map((c) => [...c]);
  const coords = before.map((c) => [...c]);
  change(coords);
  pushUndo(o, { line: before });
  await commitLine(o, coords);
}

async function commitLine(o, coords) {
  try {
    await api("set_line", o.label, coords);
    await refreshOutline(o);
    drawLineHandles();
    delete state.matched[o.label];
    drawOverview();
    if (onTerrainStep()) state.preview = null; // Terrain reads it again when the editing is done
    else await loadPreview(); // matched to the roads again
  } catch (e) {
    reportError(e.message);
  }
}

// adding: a click on the map while editing opens a small menu at that point (snapped to the route)
const TIMING_WORDS = [
  ["start", "S", TIMING_COLORS.start],
  ["split", "1·2", TIMING_COLORS.split],
  ["finish", "F", TIMING_COLORS.finish],
];
// the surfaces with their own button in the placemark menu (the others are in its list)
const QUICK_SURFACES = ["TarmacSmooth", "GravelHard", "GravelFine", "Concrete"];

// the placemark menu: timing badges, the main surfaces, the others in a list; for an existing placemark also
// "delete". Used to add a placemark (a click on the map) and to change one (a click on it).
function markMenu(at, title, pick, { current = null, look = null, onDelete = null } = {}) {
  const box = el("div", { className: "add-menu" });
  const choose = (word) => {
    map.closePopup();
    pick(word);
  };
  const row1 = el("div", { className: "add-row" });
  for (const [word, text, color] of TIMING_WORDS) {
    const b = el("button", { className: "badge round", style: `background:${color}`, textContent: text, title: word });
    if (current === word) b.classList.add("current");
    b.onclick = () => choose(word);
    row1.append(b);
  }
  const stop = el("button", { className: "badge stop", textContent: "STOP", title: "stop" });
  if (current === "stop") stop.classList.add("current");
  stop.onclick = () => choose("stop");
  row1.append(stop);
  const row2 = el("div", { className: "add-row" });
  // the surface is the physics; the look (below) only how the stretch is drawn
  row2.append(el("span", { className: "muted", textContent: "drives:", title: "The surface from here on: grip, sound and the co-driver's call in the game" }));
  for (const s of QUICK_SURFACES) {
    const b = el("button", { className: "badge surface", textContent: abbrev(s), title: s });
    if (current === s) b.classList.add("current");
    b.onclick = () => choose(s);
    row2.append(b);
  }
  const more = el("select", { title: "other surfaces" }, el("option", { value: "", textContent: "more…" }));
  // as Terrain's menu: the road's surfaces first, the others (short stretches, not a road's) apart
  const rest = state.info.surfaces.filter((s) => !QUICK_SURFACES.includes(s.name));
  const isRoad = (s) => s.looks && s.looks.length;
  for (const [label, list] of [["Road", rest.filter(isRoad)], ["Other: short stretches, not a road's", rest.filter((s) => !isRoad(s))]]) {
    if (list.length) more.append(el("optgroup", { label }, ...list.map((s) => el("option", { value: s.name, textContent: s.name, selected: current === s.name }))));
  }
  more.onchange = () => more.value && choose(more.value);
  row2.append(more);
  box.append(el("div", { className: "muted", textContent: title }), row1, row2);
  // a surface change's look: which of the game's stages its stretch is drawn like (how it drives is its surface's)
  if (look && looksOf(look.surface).length) {
    const kind = (state.info.surfaces.find((x) => x.name === look.surface) || {}).category || "";
    const sel = el("select", { title: "This stretch's look: which of the game's stages its road is drawn like" });
    const own = (state.info.road_auto || {})[kind];
    // as the Terrain step's menu (terrain.lookPick): what each look is like, Auto the kind's own by name
    sel.append(el("option", { value: "", textContent: own ? `look: Auto (${own.split(",")[0]})` : "look: Auto", title: `${kind}'s own: ${own || "the builder's"}` }));
    for (const k of looksOf(look.surface))
      sel.append(el("option", { value: k, textContent: `look: ${lookText(look.surface, k).replace(": ", " · ")}`, title: lookText(look.surface, k) }));
    sel.value = look.value || "";
    sel.onchange = () => {
      map.closePopup();
      look.pick([look.surface, sel.value].filter(Boolean).join(" "));
    };
    box.append(el("div", { className: "add-row" }, sel));
  }
  if (onDelete) {
    const del = el("button", { className: "danger", textContent: "Delete" });
    del.onclick = () => {
      map.closePopup();
      onDelete();
    };
    box.append(del);
  }
  L.popup({ closeButton: true, autoPan: true }).setLatLng(at).setContent(box).openOn(map);
}

map.on("click", (e) => {
  if (!state.edit || measure.on || drawing.on) return;
  const at = snapToRoute(e.latlng, 30);
  markMenu(at, at === e.latlng ? "Add here:" : "Add on the route:", (word) =>
    editMarks((ms) => ms.push({ name: markName(word), lat: at.lat, lon: at.lng }))
  );
});

document.addEventListener("contextmenu", (e) => {
  if (state.info && state.info.debug) return;
  if (e.target instanceof Element && e.target.closest("pre, input, select, textarea")) return;
  e.preventDefault();
});

// --- drawing a new stage: click points; legs between them follow the roads (F: straight), Enter / double-click
// to finish, Backspace to take back the last leg, Esc to cancel ---
const drawLayer = L.layerGroup().addTo(map);
const drawing = {
  on: false,
  name: "",
  coords: [], // [lon, lat], the line so far (legs that have come back)
  legs: [], // points each click added, for Backspace
  queue: [], // clicks still waiting for their leg (drawn straight meanwhile)
  follow: true,
  busy: false,
  rubber: null,
  start(name) {
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.finish();
    Object.assign(this, { on: true, name, coords: [], legs: [], queue: [], busy: false });
    map.getContainer().classList.add("drawing");
    // the stage shows in the tree right away
    const tree = $("tree").querySelector("ul");
    if (tree) {
      tree.append(
        el(
          "li",
          { id: "drawing-node" },
          el("div", { className: "node stage sel" }, el("span", { className: "twisty" }), el("span", { className: "lineicon", style: `background:${view.colour}` }), el("span", { className: "name", textContent: name }), el("span", { className: "info", textContent: "drawing…" }))
        )
      );
    }
    this.draw();
    // the roads around the map's centre now, so the first legs come back fast
    this.hint("getting the roads around here…");
    const c = map.getCenter();
    api("draw_snap", [c.lng, c.lat])
      .then(() => this.on && !this.busy && this.hint())
      .catch((e) => reportError(e.message))
      .finally(() => pollLog(false));
  },
  hint(extra) {
    if (!this.on) return;
    setStatus(
      `Drawing ${this.name} (${this.lengthText()}): click to add points · ${this.follow ? "following the roads" : "straight lines"} (F) · ` +
        `right-click or Backspace: take back a point · Enter or double-click to finish · Esc cancel` + (extra ? ` · ${extra}` : "")
    );
  },
  toggleFollow() {
    this.follow = !this.follow;
    this.hint();
  },
  stop() {
    this.on = false;
    this.queue = [];
    drawLayer.clearLayers();
    if (this.rubber) map.removeLayer(this.rubber), (this.rubber = null);
    const node = $("drawing-node");
    if (node) node.remove();
    map.getContainer().classList.remove("drawing");
    setStatus("");
  },
  cancel() {
    if (this.coords.length + this.queue.length > 1 && !confirm(`Throw away the line of ${this.name}?`)) return;
    this.stop();
  },
  undo() {
    if (this.queue.length) this.queue.pop();
    else if (this.legs.length) this.coords.splice(this.coords.length - this.legs.pop());
    this.draw();
  },
  add(latlng) {
    this.queue.push({ p: [latlng.lng, latlng.lat], follow: this.follow });
    this.draw();
    this.next();
  },
  // the waiting clicks, one after the other
  async next() {
    if (this.busy || !this.queue.length || !this.on) return;
    this.busy = true;
    const { p, follow } = this.queue[0];
    try {
      if (!this.coords.length) {
        this.hint("finding the road…");
        const r = await api("draw_snap", p);
        this.coords.push(...r.coords);
        this.legs.push(r.coords.length);
      } else {
        this.hint(follow ? "following the roads… (a new area downloads its roads first)" : "");
        const last = this.coords[this.coords.length - 1];
        const r = await api("draw_leg", last, p, follow);
        const add = r.coords.filter((c, i) => !(i === 0 && c[0] === last[0] && c[1] === last[1]));
        this.coords.push(...add);
        this.legs.push(add.length);
        if (follow && !r.on_roads) setTimeout(() => this.hint("no road there: a straight line"), 0);
      }
    } catch (e) {
      reportError(e.message);
    } finally {
      this.queue.shift();
      this.busy = false;
      pollLog(false);
    }
    if (!this.on) return;
    this.draw();
    if (this.queue.length) this.next();
    else this.hint();
    if (this.finishing) this.finish();
  },
  lengthKm() {
    const pts = this.coords.map(ll);
    let m = 0;
    for (let i = 1; i < pts.length; i++) m += map.distance(pts[i - 1], pts[i]);
    let pend = 0;
    let prev = pts.length ? pts[pts.length - 1] : null;
    for (const q of this.queue) {
      const p = ll(q.p);
      if (prev) pend += map.distance(prev, p);
      prev = p;
    }
    return { done: m / 1000, pending: pend / 1000 };
  },
  lengthText() {
    const { done, pending } = this.lengthKm();
    return pending > 0 ? `~${(done + pending).toFixed(2)} km` : `${done.toFixed(2)} km`;
  },
  draw() {
    drawLayer.clearLayers();
    const info = document.querySelector("#drawing-node .info");
    if (info) info.textContent = `drawing… ${this.lengthText()}`;
    const pts = this.coords.map(ll);
    const pending = this.queue.map((q) => ll(q.p));
    if (pts.length) {
      L.polyline(pts, { pane: "lineEdit", color: "#fff", weight: 7, opacity: 0.9, interactive: false }).addTo(drawLayer);
      L.polyline(pts, { pane: "lineEdit", color: view.colour, weight: 4, interactive: false }).addTo(drawLayer);
    }
    if (pending.length) {
      const from = pts.length ? [pts[pts.length - 1]] : [];
      L.polyline([...from, ...pending], { pane: "lineEdit", color: view.colour, weight: 3, dashArray: "4 6", interactive: false }).addTo(drawLayer);
    }
    let i = 0;
    for (const n of this.legs) {
      i += n;
      if (i > 0) L.circleMarker(pts[i - 1], { pane: "lineEdit", radius: 5, color: "#111", weight: 2, fillColor: "#fff", fillOpacity: 1, interactive: false }).addTo(drawLayer);
    }
    for (const q of pending) {
      L.circleMarker(q, { pane: "lineEdit", radius: 5, color: "#111", weight: 2, fillColor: "#ffd400", fillOpacity: 1, interactive: false }).addTo(drawLayer);
    }
  },
  async finish() {
    if (this.busy || this.queue.length) {
      this.finishing = true; // once the waiting legs are in
      this.hint("finishing…");
      return;
    }
    this.finishing = false;
    if (this.coords.length < 2) {
      this.hint("click at least two points");
      return;
    }
    const name = this.name,
      coords = this.coords;
    this.stop();
    try {
      const r = await api("add_stage", name, coords, this.place || "");
      state.file = r.file;
      await reloadStages(r.label);
      setStatus(`${name} added: press E to put its start, splits, finish and stop, then Save`);
    } catch (e) {
      reportError(e.message);
    }
  },
};
// a dashed line from the last point to the mouse while drawing
map.on("mousemove", (e) => {
  if (!drawing.on) return;
  const last = drawing.queue.length ? ll(drawing.queue[drawing.queue.length - 1].p) : drawing.coords.length ? ll(drawing.coords[drawing.coords.length - 1]) : null;
  if (!last) return;
  if (!drawing.rubber) {
    drawing.rubber = L.polyline([last, e.latlng], { pane: "lineEdit", color: view.colour, weight: 2, dashArray: "2 6", interactive: false }).addTo(map);
    drawing.rubber.bindTooltip("", { sticky: true, className: "measure-label" });
  }
  drawing.rubber.setLatLngs([last, e.latlng]);
  const { done, pending } = drawing.lengthKm();
  const total = done + pending + map.distance(last, e.latlng) / 1000;
  drawing.rubber.setTooltipContent(`~${total.toFixed(2)} km`).openTooltip(e.latlng);
});
map.on("click", (e) => drawing.on && drawing.add(e.latlng));

// extending a stage's line: while its line is edited, its start or end chosen (a click on it), a Shift+click on the map
// adds a leg from that end to there. Both asked for: a plain click (to pan, or to let go of something) added
// kilometres of road unnoticed, to whichever end was nearer. A leg is
// EXTEND_MAX_M at most (along the roads; a click farther than that in a straight line is refused before any download):
// a longer stretch is extended in steps
const EXTEND_MAX_M = 1000;
let extending = false;
let extendFrom = null; // "start" or "end": the end of the line chosen to extend from (a click on it)
map.on("click", async (e) => {
  if (!state.lineEdit || drawing.on || measure.on || extending || !state.stage) return;
  const o = state.stage;
  // a click right by the line was meant for it (a handle), not for extending
  const at = map.latLngToContainerPoint(e.latlng);
  if (o.trace.some((c) => map.latLngToContainerPoint(ll(c)).distanceTo(at) < 30)) return;
  if (!extendFrom || !e.originalEvent.shiftKey) {
    setStatus(
      extendFrom
        ? `Shift+click the map to extend ${shown(o)} from its ${extendFrom}`
        : `To extend ${shown(o)}: click its start or end (the larger points), then Shift+click the map`
    );
    return;
  }
  const first = o.trace[0],
    last = o.trace[o.trace.length - 1];
  const atEnd = extendFrom === "end";
  const p = [e.latlng.lng, e.latlng.lat];
  const tooFar = (m) => setStatus(`Too far to extend in one go (${fmtM(m)}): Shift+click within ${fmtM(EXTEND_MAX_M)} of the line's ${atEnd ? "end" : "start"}, and again from there`);
  const straight = map.distance(e.latlng, ll(atEnd ? last : first));
  if (straight > EXTEND_MAX_M) return tooFar(straight);
  extending = true;
  setStatus(`Extending ${shown(o)} ${atEnd ? "at its end" : "at its start"}… (a new area downloads its roads first)`);
  try {
    const r = atEnd ? await api("draw_leg", last, p, drawing.follow) : await api("draw_leg", p, first, drawing.follow);
    const leg = r.coords;
    const along = leg.slice(1).reduce((s, q, i) => s + map.distance(ll(leg[i]), ll(q)), 0);
    if (along > EXTEND_MAX_M) return tooFar(along); // the roads go round: longer than the click looks
    await commitLineEdit((c) => {
      if (atEnd) c.push(...leg.filter((q, i) => !(i === 0 && q[0] === last[0] && q[1] === last[1])));
      else c.unshift(...leg.filter((q, i) => !(i === leg.length - 1 && q[0] === first[0] && q[1] === first[1])));
    });
    toggleLine(true); // the hint again
    if (drawing.follow && !r.on_roads) setStatus("No road there: extended with a straight line · Ctrl+Z to take it back");
  } catch (err) {
    reportError(err.message);
  } finally {
    extending = false;
    pollLog(false);
  }
});
map.on("contextmenu", (e) => {
  if (!drawing.on) return;
  L.DomEvent.preventDefault(e.originalEvent);
  drawing.undo(); // right-click: take back the last point
});
map.on("dblclick", (e) => {
  if (!drawing.on) return;
  L.DomEvent.stop(e);
  setTimeout(() => drawing.finish(), 0); // after the click of the double-click is in
});

function nextStageName() {
  const nums = state.outlines.map((o) => parseInt((shown(o).match(/^SS(\d+)/i) || [])[1] || "0", 10));
  return `SS${Math.max(0, ...nums) + 1} `;
}

function newStage() {
  if (!state.file || drawing.on) return;
  const name = (prompt("Stage code of the new stage (e.g. SS3):", nextStageName().trim()) || "").trim();
  if (!name) return;
  const asked = prompt(`Place of ${name}, its menu name (e.g. Fridefont; can be left empty):`, "");
  if (asked === null) return; // Esc / Cancel: no new stage (OK on an empty box leaves the place empty)
  const place = asked.trim();
  if (state.outlines.some((o) => shown(o).toLowerCase() === name.toLowerCase())) {
    reportError(`another stage is called ${name}`);
    return;
  }
  showAll();
  if (!routeOn.value) setRoute(true); // the lines hidden (R): the new one would not show once drawn
  drawing.start(name);
  drawing.place = place;
}

// the stages again after one was added or removed; `select`: the label to select
async function reloadStages(select) {
  state.outlines = (await api("outlines")).stages;
  for (const o of state.outlines) state.visible.add(o.label);
  buildTree();
  updateSave();
  const o = select && state.outlines.find((x) => x.label === select);
  if (o) await selectStage(o);
  else showAll();
  matchAll();
}

// --- steps: 1 Route, 2 Terrain, 3 Props, 4 Pacenotes, 5 Menu, 6 Build, 7 Install (STEP); the stage tree stays, the toolbar and the main view
// change ---
function setStep(n) {
  if (n !== STEP.route) {
    if (drawing.on) drawing.cancel();
    if (drawing.on) return; // kept: the user did not want to throw the line away
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.finish();
  }
  const before = state.stepNo;
  if (before === n) return;
  const across = onTerrainStep(before) && onTerrainStep(n); // Terrain <-> Props: the same editor, the other part
  if (before === STEP.route && state.route3d) set3d(false); // Route's 3D view stays chosen for when it comes back
  if ((before === STEP.route || onTerrainStep(before)) && !across) hideProfile(); // Build draws its own
  if (before === STEP.build) build.leave();
  if (before === STEP.notes) notes.leave();
  if (onTerrainStep(before) && !across) terrain.leave();
  state.stepNo = n;
  document.body.classList.toggle("step-install", n === STEP.install);
  for (const b of document.querySelectorAll("#steps .step")) b.classList.toggle("on", +b.dataset.step === n);
  for (const el of document.querySelectorAll("#topbar .step-tools")) el.hidden = !el.dataset.step.split(" ").map(Number).includes(n);
  drawFetch(); // Route only
  markFetch();
  for (const el of document.querySelectorAll("#step-pane .step-card")) el.hidden = +el.dataset.step !== n;
  const onMap = n === STEP.route || n === STEP.build || n === STEP.notes || onTerrainStep(n);
  $("step-pane").hidden = onMap;
  for (const id of ["map", "legend"]) $(id).style.visibility = onMap ? "" : "hidden";
  if (n === STEP.build) build.enter();
  if (n === STEP.notes) notes.enter();
  if (n === STEP.install) inst.enter();
  if (across) terrain.switchPart();
  else if (onTerrainStep(n)) terrain.enter();
  terrain.applyScenery(); // the trees and buildings stay on the map in Terrain, Props and Pacenotes
  updateTools(); // L edits the line in Route, refines it in Build
  if (n === STEP.route) {
    if (state.route3d) set3d(true);
    map.invalidateSize();
    if (state.routeStale) {
      // back to the route after the build view: the selected stage's preview again, or the overview
      state.routeStale = false;
      build.view = null;
      if (state.stage) selectStage(state.stage, true); // the map stays where it was in Build
      else showAll();
    }
  }
}

// a click on a dialog's dimmed backdrop closes it: pressed and let go there both (a drag that selects text in a box
// and ends outside it is not a click on the backdrop)
function closeOnBackdrop(d) {
  let down = false;
  d.addEventListener("mousedown", (e) => (down = e.target === d));
  d.addEventListener("click", (e) => {
    if (down && e.target === d) d.close();
    down = false;
  });
}

// --- projects: New project, Import, Settings (the projects folder) ---
// another project replaces the one open: its unsaved edits would be lost, asked first (Terrain's and Pacenotes' are
// kept in their drafts and show again when it opens)
function leaveOk() {
  const f = state.file;
  if (!f || !anyEdits()) return true;
  const kept = (f.terrain_unsaved || []).length || (f.pacenotes_unsaved || []).length;
  const lost = state.outlines.some((x) => x.edited) || f.location_edited || !f.saved;
  if (!lost) return true; // only drafts: they wait for it
  return confirm(
    `${f.location.name || f.location.id} has Route edits not saved yet: they are lost.` +
      (kept ? " (Terrain and Pacenotes changes not saved are kept and show again when it opens.)" : "") +
      " Go on?"
  );
}
function wireProjects() {
  const np = $("new-project-dialog");
  const showFolder = async () => {
    const s = await api("settings");
    $("np-folder").replaceChildren("In ", el("span", { className: "mono", textContent: s.projects_dir }));
  };
  // the country: typed by name (or code), picked from a list with the flags; #np-country keeps its code
  const cq = $("np-country-q"),
    clist = $("np-country-list");
  let cfound = [],
    cat = 0;
  const showTag = (code) => $("np-country-tag").replaceChildren(...(code ? [el("span", { className: "flag", textContent: flagOf(code) }), ` ${code}`] : []));
  const pickCountry = (code) => {
    code = (code || "").toUpperCase();
    $("np-country").value = code;
    showTag(code);
    if (code) cq.value = countryName(code);
    clist.hidden = true;
  };
  const showCountries = () => {
    clist.replaceChildren(
      ...cfound.map((c, i) => {
        const li = el("li", { className: i === cat ? "on" : "" }, el("span", { className: "flag", textContent: flagOf(c.code) }), el("span", { className: "cname", textContent: c.name }), el("span", { className: "ccode", textContent: c.code }));
        li.onmousedown = (e) => {
          e.preventDefault(); // the input keeps the focus
          pickCountry(c.code);
        };
        return li;
      }),
    );
    clist.hidden = !cfound.length;
    if (!clist.hidden) placeUnder(clist, cq);
  };
  cq.oninput = () => {
    const q = cq.value.trim().toLowerCase();
    cfound = findCountries(q);
    cat = 0;
    const exact = cfound.find((c) => c.code.toLowerCase() === q || c.name.toLowerCase() === q);
    $("np-country").value = exact ? exact.code : "";
    showTag(exact && exact.code);
    showCountries();
  };
  cq.onkeydown = (e) => {
    if (clist.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      cat = (cat + (e.key === "ArrowDown" ? 1 : cfound.length - 1)) % cfound.length;
      showCountries();
    } else if (e.key === "Enter" || e.key === "Tab") {
      if (e.key === "Enter") e.preventDefault(); // not the dialog's first button
      pickCountry(cfound[cat].code);
    } else if (e.key === "Escape") {
      e.preventDefault(); // the dialog stays open
      e.stopPropagation();
      clist.hidden = true;
    }
  };
  cq.onblur = () => {
    clist.hidden = true;
  };
  pickCountry($("np-country").value);
  let importing = null; // the route file being imported (the dialog then names its project)
  const showDialog = async (imp) => {
    importing = imp;
    $("np-title").textContent = imp ? "Import as a new project" : "New project";
    $("np-from").textContent = imp ? `From ${imp.file}: ${imp.stages} stage line${imp.stages === 1 ? "" : "s"}. The file is left as it is.` : "";
    $("np-from").hidden = !imp;
    $("np-name").value = imp ? imp.name : "";
    if (imp && imp.country) pickCountry(imp.country);
    $("np-error").textContent = imp && imp.exists ? "A project of this name is there already: give it another name" : "";
    $("np-error").hidden = !(imp && imp.exists);
    await showFolder();
    if (!np.open) np.showModal();
    $("np-name").focus();
  };
  $("new-project").onclick = async () => {
    if (leaveOk()) await showDialog(null);
  };
  $("np-file").onclick = async () => {
    try {
      const imp = await api("choose_import");
      if (imp) await showDialog(imp);
    } catch (err) {
      $("np-error").textContent = err.message;
      $("np-error").hidden = false;
    }
  };
  $("np-make").onclick = async (e) => {
    e.preventDefault(); // the dialog stays open on an error
    if (!$("np-name").reportValidity()) return;
    if (!/^[A-Z]{2}$/.test($("np-country").value)) {
      cq.setCustomValidity("Pick the country from the list");
      cq.reportValidity();
      cq.setCustomValidity("");
      return;
    }
    try {
      const name = $("np-name").value;
      const r = importing ? await api("import_route", importing.path, name, $("np-country").value) : await api("new_project", name, $("np-country").value);
      np.close();
      await openFile(r);
      if (!importing) setStatus(`New project ${r.location.name || r.location.id}: draw its first stage: right-click the location, New stage (or N)`);
    } catch (err) {
      $("np-error").textContent = err.message;
      $("np-error").hidden = false;
    }
  };
  const sd = $("settings-dialog");
  const showSettings = (s) => {
    $("st-work-dir").textContent = s.work_dir;
    $("st-default").disabled = s.work_dir === s.default_work_dir;
    $("st-warning").textContent = s.warning ? `⚠ ${s.warning}` : "";
    $("st-warning").hidden = !s.warning;
    // 7 · Install: the game's folder and the builder's work folder
    $("st-acr-dir").textContent = s.acr_dir || "not found";
    $("st-acr-default").disabled = !s.acr_dir_chosen;
    $("st-builder-work").textContent = s.builder_work || "not chosen";
    $("st-builder-warning").textContent = s.builder_work_problem ? `⚠ ${s.builder_work_problem}` : "";
    $("st-builder-warning").hidden = !s.builder_work_problem;
  };
  // the open project's LiDAR download (shared by its stages: read through the first one with a stage file)
  let lidarOf = null; // {label, bytes}
  const showLidar = async () => {
    lidarOf = null;
    $("st-lidar-delete").disabled = true;
    if (!state.file) return ($("st-lidar").textContent = "No project open.");
    $("st-lidar").textContent = "…";
    for (const o of state.outlines) {
      const s = await api("scenery", o.label).catch(() => null);
      if (s && s.data) {
        lidarOf = { label: o.label, bytes: s.data.lidar };
        break;
      }
    }
    $("st-lidar").textContent = !lidarOf || !lidarOf.bytes ? "Nothing downloaded." : `${fmtBytes(lidarOf.bytes)} on this computer`;
    $("st-lidar-delete").disabled = !lidarOf || !lidarOf.bytes;
  };
  $("st-lidar-delete").onclick = async () => {
    if (!lidarOf || !lidarOf.bytes) return;
    const freed = fmtBytes(lidarOf.bytes);
    if (!confirm(`Delete this project's LiDAR download (${freed}), shared by all its stages?

What was found in it stays, so its stages still build. It is downloaded again only when a stage's trees, buildings or road surface must be found again.`)) return;
    try {
      await api("delete_scenery_data", lidarOf.label);
      setStatus(`The project's LiDAR download deleted (${freed} freed)`);
      if (onTerrainStep() && state.stage) terrain.select(state.stage, true);
    } catch (e) {
      reportError(e.message);
    }
    showLidar();
  };
  state.showSettings = async () => {
    showSettings(await api("settings"));
    if (!sd.open) sd.showModal();
    showLidar();
  };
  $("settings").onclick = () => state.showSettings();
  // the log, whole, to the clipboard (to paste in an issue); the old way when the page may not use the clipboard API
  $("log-copy").onclick = async () => {
    const text = $("log").textContent;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const t = el("textarea", { value: text });
      document.body.append(t);
      t.select();
      document.execCommand("copy");
      t.remove();
    }
    setStatus(`Log copied (${text.split("\n").filter(Boolean).length} lines)`);
  };
  // the projects in the old folder go with it: move or copy, asked
  const askMove = (a) =>
    new Promise((done) => {
      const md = $("move-dialog");
      const n = a.projects.length;
      const gb = a.bytes / 1e9;
      const size = gb >= 0.1 ? `${gb.toFixed(1)} GB` : `${Math.max(1, Math.round(a.bytes / 1e6))} MB`;
      const slow = a.same_drive ? "" : " Another drive: a copy, it can take minutes.";
      $("mv-what").textContent = `${n} project${n > 1 ? "s" : ""} (${a.projects.join(", ")}; ${size}) to ${a.folder}, in its Projects folder.${slow}`;
      md.returnValue = "cancel";
      md.addEventListener("close", () => done(md.returnValue), { once: true });
      md.showModal();
    });
  const change = (call, ...args) => async () => {
    try {
      let s = await api(call, ...args);
      if (s && s.ask) {
        const mode = await askMove(s.ask);
        if (mode !== "move" && mode !== "copy") return;
        setStatus(`${mode === "move" ? "Moving" : "Copying"} the projects to ${s.ask.folder}…`);
        s = await api("set_work_dir", s.ask.folder, mode);
        setStatus(`Projects ${mode === "move" ? "moved" : "copied"} to ${s.projects_dir}${s.notes.length ? ` (${s.notes.join("; ")})` : ""}`);
      }
      if (s) showSettings(s);
      if (s && s.file) await openFile(s.file); // the project open went too
    } catch (err) {
      setStatus("");
      $("st-warning").textContent = err.message;
      $("st-warning").hidden = false;
    }
  };
  $("st-change").onclick = change("choose_work_dir");
  $("st-default").onclick = change("set_work_dir", null);
  const install = (call, ...args) => async () => {
    try {
      const s = await api(call, ...args);
      if (s) showSettings(s);
      $("st-install-error").hidden = true;
      if (state.stepNo === STEP.install) inst.refresh();
    } catch (err) {
      $("st-install-error").textContent = err.message;
      $("st-install-error").hidden = false;
    }
  };
  $("st-acr-change").onclick = install("choose_acr_dir");
  $("st-acr-default").onclick = install("set_acr_dir", null);
  $("st-builder-change").onclick = install("choose_builder_work");
  for (const d of [np, sd, $("move-dialog")]) closeOnBackdrop(d);
}

// --- wiring ---
// projects where they went before 0.5.0 (the app's folder itself): moving them into Projects is asked once
async function askOldProjects() {
  const o = await api("old_projects");
  if (!o) return;
  const d = $("old-projects-dialog");
  const n = o.projects.length;
  const gb = o.bytes / 1e9;
  const size = gb >= 0.1 ? `${gb.toFixed(1)} GB` : `${Math.max(1, Math.round(o.bytes / 1e6))} MB`;
  $("op-what").textContent = `Move ${n} project${n > 1 ? "s" : ""} (${o.projects.join(", ")}; ${size}) into ${o.folder}?`;
  d.returnValue = "";
  const answer = await new Promise((done) => {
    d.addEventListener("close", () => done(d.returnValue), { once: true });
    d.showModal();
  });
  if (answer !== "move" && answer !== "leave") return; // closed (Esc): asked again next time
  try {
    const r = await api("move_old_projects", answer === "move");
    state.info.initial_file = r.initial_file;
    if (answer === "move") setStatus(`Projects moved to ${r.folder}${r.notes.length ? ` (${r.notes.join("; ")})` : ""}`);
  } catch (e) {
    reportError(e.message);
  }
}

window.addEventListener("pywebviewready", async () => {
  addBackgrounds();
  state.info = await api("info");
  $("gravel").replaceChildren(...state.info.gravels.map((g) => el("option", { value: g, textContent: g })));
  $("gravel").onchange = () => {
    state.opts.gravel = $("gravel").value;
    if (state.stage) loadPreview();
  };
  $("open").onclick = async () => {
    if (!leaveOk()) return;
    try {
      await openFile(await api("choose_file"));
    } catch (e) {
      reportError(e.message);
    }
  };
  $("fetch-stage").onclick = () => state.stage && startFetch([state.stage.label]);
  $("fetch-all").onclick = () => startFetch(state.outlines.filter((o) => fetchNeed(o.label) !== "current").map((o) => o.label));
  $("fetch-cancel").onclick = () => api("build_cancel");
  wireProjects();
  for (const b of document.querySelectorAll("#steps .step")) b.onclick = () => setStep(+b.dataset.step);
  // the app's name, version, links and the About box
  const app = state.info.app || {};
  const repo = app.repository || "https://github.com/icq4ever/ACRMapGenerator";
  const openUrl = (url) => (e) => {
    e.preventDefault();
    window.pywebview.api.open_url(url);
  };
  $("app-name").textContent = `${app.name || "ACR Map Generator"}${app.version ? ` v${app.version}` : ""}`;
  $("app-github").onclick = openUrl(repo);
  $("about-title").textContent = $("app-name").textContent;
  $("about-summary").textContent = app.summary || "";
  $("about-author").textContent = app.author || "";
  $("about-repo").textContent = repo.replace(/^https?:\/\//, "");
  $("about-repo").onclick = openUrl(repo);
  $("about-notices").onclick = openUrl(`${repo}/blob/main/THIRD_PARTY_NOTICES.md`);
  if (app.license) $("about-license").textContent = app.license;
  $("about").onclick = () => $("about-dialog").showModal();
  $("about-close").onclick = () => $("about-dialog").close();
  closeOnBackdrop($("about-dialog"));
  $("one-colour").checked = view.oneColour;
  $("uniform-colour").value = view.colour;
  $("uniform-colour").hidden = !view.oneColour;
  const recolour = () => {
    $("uniform-colour").hidden = !view.oneColour;
    $("colour-hint").textContent = view.oneColour ? "" : "each stage: click its colour";
    saveView();
    if (state.file) {
      buildTree();
      markSelected();
      drawOverview();
    }
  };
  $("one-colour").onchange = () => {
    view.oneColour = $("one-colour").checked;
    recolour();
  };
  $("uniform-colour").oninput = () => {
    view.colour = $("uniform-colour").value;
    recolour();
  };
  $("save").onclick = saveFile;
  $("loc-apply").onclick = () => state.file && applyLocation();
  for (const id of ["loc-name", "loc-desc", "author-name", "author-email", "author-url"]) {
    $(id).onchange = applyLocation; // when the field is left
    $(id).oninput = () => ($("save").disabled = false); // Save applies what is typed
    $(id).onkeydown = (e) => {
      if (e.key === "Enter" && e.target.tagName === "INPUT") e.target.blur();
    };
  }
  const applyPlace = async () => {
    const o = state.stage;
    if (!o || $("stage-place").value.trim() === placeOf(o)) return;
    try {
      await api("set_place", o.label, $("stage-place").value);
      await refreshOutline(o);
      setStatus(`${codeOf(o)}: place ${placeOf(o) || "(none)"} · Save to write it into the file`);
    } catch (e) {
      reportError(e.message);
    }
  };
  $("stage-place").onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") e.target.blur();
    if (e.key === "Escape") $("stage-place-list").hidden = true;
  };
  // Suggest: names from the places at the stage's ends (Start – Finish, as rally stages are named), to pick from
  $("stage-place-suggest").onclick = async () => {
    const o = state.stage,
      list = $("stage-place-list");
    if (!o) return;
    setStatus(`${codeOf(o)}: asking OpenStreetMap for the places at its start and finish…`);
    try {
      const r = await api("stage_names", o.label);
      if (r.error) return reportError(r.error);
      if (!r.names.length) return setStatus(`${codeOf(o)}: no village or town found at its start or finish`);
      setStatus("");
      list.replaceChildren(
        ...r.names.map((n) => {
          const li = el("li", { textContent: n });
          li.onmousedown = (e) => {
            e.preventDefault();
            list.hidden = true;
            $("stage-place").value = n;
            applyPlace();
          };
          return li;
        }),
      );
      list.hidden = false;
      placeUnder(list, $("stage-place"));
    } catch (e) {
      reportError(e.message);
    }
  };
  document.addEventListener("mousedown", (e) => {
    if (!e.target.closest("#stage-place-list, #stage-place-suggest")) $("stage-place-list").hidden = true;
  });
  // the list stays put on the screen: a scroll of the panel under it closes it
  document.addEventListener("scroll", (e) => e.target.closest && !e.target.closest("#stage-place-list") && ($("stage-place-list").hidden = true), true);
  $("stage-place").onchange = applyPlace;
  $("osm-to-marks").onclick = osmToMarks;
  $("edit").onclick = () => toggleEdit();
  $("revert").onclick = revertStage;
  // the preview button opens and closes it; pressed while it is open (however it was closed)
  $("show-toml").onclick = () => ($("toml-panel").hidden ? showToml() : ($("toml-panel").hidden = true));
  $("close-toml").onclick = () => ($("toml-panel").hidden = true);
  new MutationObserver(() => $("show-toml").classList.toggle("on", !$("toml-panel").hidden)).observe($("toml-panel"), {
    attributes: true,
    attributeFilter: ["hidden"],
  });
  await askOldProjects(); // before a project is opened: it may be one of them
  if (state.info.initial_file) {
    try {
      setStatus(`Opening ${state.info.initial_file.split(/[\/]/).pop()}…`);
      await openFile(await api("open_file", state.info.initial_file));
    } catch (e) {
      reportError(e.message);
    }
  }
});
