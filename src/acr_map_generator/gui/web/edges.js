"use strict";
// --- the road's edges (Route, W): the edges the last Fetch measured, coloured by where they come from, and the
// stretches drawn by hand. A click on an edge starts a stretch there (EDGE_SPAN m either way, its ends on the edge);
// its points drag like the line's, a faint middle point drags in a new one, right-click deletes one (a stretch with
// fewer than two goes). Each change is kept at once (<stage>.edges.geojson); Fetch measures the line with them.

const EDGE_SPAN = 20; // m either side of a click: the stretch it starts
const EDGE_STEP = 2; // m between the measured edge's points (process/centreline.STEP)
const EDGE_COLOURS = { 0: "#ff9f1c", 1: "#2d9cff", 2: "#3ddc84" }; // the DTM, the imagery, drawn
const EDGE_WORDS = { 0: "the terrain (DTM)", 1: "the aerial imagery", 2: "drawn by hand" };

const edgeLayer = L.layerGroup().addTo(map);
const edgeEdit = {
  on: false,
  label: null,
  view: null, // road_edges: {left, right, left_source, right_source, drawn}
  drawn: [], // [{side, coords: [[lat, lon], ...]}]
  undoStack: [],

  async toggle(on) {
    const want = on === undefined ? !this.on : on;
    const o = state.stage;
    if (want && !o) return setStatus("Select a stage first, then edit its road's edges");
    if (want) {
      if (state.edit) toggleEdit(false);
      if (state.lineEdit) toggleLine(false);
      if (measure.on) measure.finish();
    }
    this.on = want;
    map.getContainer().classList.toggle("edge-editing", want);
    if (!want) {
      edgeLayer.clearLayers();
      this.view = null;
      updateTools();
      setStatus("");
      return;
    }
    updateTools();
    await this.load(o);
  },

  async load(o) {
    try {
      const v = await api("road_edges", o.label);
      if (!this.on || state.stage !== o) return;
      if (this.label !== o.label) this.undoStack = [];
      Object.assign(this, { label: o.label, view: v, drawn: v.drawn || [] });
      this.draw();
      setStatus(
        v.built
          ? `The road's edges of ${shown(o)}: blue from the aerial imagery, orange from the terrain, green drawn by hand · click an edge to draw a stretch of it, drag its points · right-click a point to delete it · Ctrl+Z undo · Fetch measures the line with them · W done`
          : `${shown(o)} has no measured edges yet: Fetch it first (W done)`
      );
    } catch (e) {
      reportError(e.message);
    }
  },

  // the measured edge of one side, in runs of one source each, clickable to start a stretch
  drawSide(side) {
    const v = this.view;
    const pts = v[side],
      src = v[`${side}_source`];
    if (!pts || !pts.length) return;
    let a = 0;
    for (let i = 1; i <= pts.length; i++) {
      if (i < pts.length && src[i] === src[a]) continue;
      const run = pts.slice(a, Math.min(i + 1, pts.length));
      const s = src[a];
      const line = L.polyline(run, { pane: "lineEdit", color: EDGE_COLOURS[s] || "#999", weight: 3, opacity: 0.95 });
      line.bindTooltip(`${side} edge: ${EDGE_WORDS[s] || "?"} · click to draw it here`, { sticky: true });
      line.on("click", (e) => {
        L.DomEvent.stopPropagation(e);
        this.start(side, e.latlng);
      });
      line.addTo(edgeLayer);
      a = i;
    }
  },

  draw() {
    edgeLayer.clearLayers();
    if (!this.on || !this.view) return;
    if (this.view.built) ["left", "right"].forEach((s) => this.drawSide(s));
    const vIcon = L.divIcon({ className: "", html: '<div class="vtx edge"></div>', iconSize: [12, 12], iconAnchor: [6, 6] });
    const mIcon = L.divIcon({ className: "", html: '<div class="mid"></div>', iconSize: [10, 10], iconAnchor: [5, 5] });
    this.drawn.forEach((e, k) => {
      const poly = L.polyline(e.coords, { pane: "lineEdit", color: EDGE_COLOURS[2], weight: 4, dashArray: "6 4", interactive: false }).addTo(edgeLayer);
      const moved = (i, q) => e.coords.map((c, j) => (j === i ? [q.lat, q.lng] : c));
      e.coords.forEach((c, i) => {
        const m = L.marker(c, { icon: vIcon, draggable: true, zIndexOffset: 2000, title: `${e.side} edge, drawn: drag to move · right-click to delete` });
        m.on("drag", (ev) => poly.setLatLngs(moved(i, ev.latlng)));
        m.on("dragend", () => this.change((d) => (d[k].coords = moved(i, m.getLatLng()))));
        m.on("contextmenu", (ev) => {
          L.DomEvent.preventDefault(ev.originalEvent);
          this.change((d) => {
            d[k].coords.splice(i, 1);
            if (d[k].coords.length < 2) d.splice(k, 1);
          });
        });
        m.addTo(edgeLayer);
      });
      for (let i = 0; i + 1 < e.coords.length; i++) {
        const [a, b] = [e.coords[i], e.coords[i + 1]];
        const added = (q) => [...e.coords.slice(0, i + 1), [q.lat, q.lng], ...e.coords.slice(i + 1)];
        const m = L.marker([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], { icon: mIcon, draggable: true, zIndexOffset: 1500, title: "drag to add a point" });
        m.on("drag", (ev) => poly.setLatLngs(added(ev.latlng)));
        m.on("dragend", () => this.change((d) => (d[k].coords = added(m.getLatLng()))));
        m.addTo(edgeLayer);
      }
    });
  },

  // a click on the measured edge: a stretch from EDGE_SPAN m before to EDGE_SPAN m after, through the click
  start(side, at) {
    const pts = this.view[side];
    let best = 0,
      bd = Infinity;
    pts.forEach((p, i) => {
      const d = map.distance(at, p);
      if (d < bd) [bd, best] = [d, i];
    });
    const n = Math.round(EDGE_SPAN / EDGE_STEP);
    const a = Math.max(0, best - n),
      b = Math.min(pts.length - 1, best + n);
    this.change((d) => d.push({ side, coords: [pts[a], [at.lat, at.lng], pts[b]] }));
  },

  async change(fn) {
    const before = JSON.parse(JSON.stringify(this.drawn));
    const d = JSON.parse(JSON.stringify(this.drawn));
    fn(d);
    this.undoStack.push(before);
    await this.save(d);
  },

  async undo() {
    if (!this.undoStack.length) return setStatus("Nothing to undo in the road's edges");
    await this.save(this.undoStack.pop());
  },

  async save(d) {
    const o = state.stage;
    if (!o) return;
    this.drawn = d;
    this.draw();
    try {
      const v = await api("set_road_edges", o.label, d);
      if (state.stage === o && this.on) {
        this.view = v;
        this.drawn = v.drawn || [];
        this.draw();
      }
      refreshFetch(); // the line is to be measured again: Fetch says so
    } catch (e) {
      reportError(e.message);
    }
  },
};
