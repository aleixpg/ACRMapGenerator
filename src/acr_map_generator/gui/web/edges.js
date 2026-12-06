"use strict";
// --- the road's edges (Route, W): one line per side, as the last Fetch measured it (blue from the aerial imagery,
// orange from the terrain) with the stretches drawn by hand in their place (green). Its points drag like the line's:
// on the measured edge one every EDGE_HANDLE m; dragging one draws a stretch from the point before to the point after
// (joined to a drawn stretch it meets). On a drawn stretch: its own points, a faint middle point drags in a new one,
// right-click deletes one (a stretch left with its two ends goes: the measured edge is back). Each change is kept at
// once (<stage>.edges.geojson); Fetch measures the line with them.

const EDGE_STEP = 2; // m between the measured edge's points (process/centreline.STEP)
const EDGE_HANDLE = 10; // measured points (20 m) between two points to drag
const EDGE_COLOURS = { 0: "#ff9f1c", 1: "#2d9cff", 2: "#3ddc84" }; // the DTM, the imagery, drawn
const EDGE_WORDS = { 0: "measured in the terrain (DTM)", 1: "seen in the aerial imagery", 2: "drawn by hand" };
const EDGE_SIDES = ["left", "right"];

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
          ? `The road's edges of ${shown(o)}: blue seen in the aerial imagery, orange measured in the terrain, green drawn by hand · drag a point to move the edge there · right-click a green point to delete it · Ctrl+Z undo · Fetch measures the line with them · W done`
          : `${shown(o)} has no measured edges yet: Fetch it first (W done)`
      );
    } catch (e) {
      reportError(e.message);
    }
  },

  // the measured point of a side nearest to p ([lat, lon])
  nearest(side, p) {
    const pts = this.view[side];
    const k = Math.cos((p[0] * Math.PI) / 180);
    let best = 0,
      bd = Infinity;
    for (let i = 0; i < pts.length; i++) {
      const dy = pts[i][0] - p[0],
        dx = (pts[i][1] - p[1]) * k;
      const d = dx * dx + dy * dy;
      if (d < bd) [bd, best] = [d, i];
    }
    return best;
  },

  // a side's drawn stretches, in order along the line: {k (in drawn), a, b (the measured points at its ends)}
  stretches(side) {
    return this.drawn
      .map((e, k) => ({ e, k }))
      .filter(({ e }) => e.side === side)
      .map(({ e, k }) => {
        const a = this.nearest(side, e.coords[0]),
          b = this.nearest(side, e.coords[e.coords.length - 1]);
        return { k, a: Math.min(a, b), b: Math.max(a, b), reversed: b < a };
      })
      .sort((x, y) => x.a - y.a);
  },

  draw() {
    edgeLayer.clearLayers();
    if (!this.on || !this.view || !this.view.built) return;
    const bounds = map.getBounds().pad(0.3);
    const vIcon = (drawn) => L.divIcon({ className: "", html: `<div class="vtx edge${drawn ? " drawn" : ""}"></div>`, iconSize: [12, 12], iconAnchor: [6, 6] });
    const mIcon = L.divIcon({ className: "", html: '<div class="mid edge"></div>', iconSize: [10, 10], iconAnchor: [5, 5] });
    for (const side of EDGE_SIDES) {
      const pts = this.view[side],
        src = this.view[`${side}_source`];
      const line = (coords, s) => {
        const pl = L.polyline(coords, { pane: "lineEdit", color: EDGE_COLOURS[s] || "#999", weight: 3, opacity: 0.95, interactive: false });
        pl.addTo(edgeLayer);
        return pl;
      };
      // the measured edge from point p to q (inclusive), in runs of one source each, and its points to drag
      const measured = (p, q) => {
        if (q < p) return;
        // the line reaches the point either side, so it meets the drawn stretches without a gap
        const lo = Math.max(0, p - 1),
          hi = Math.min(pts.length - 1, q + 1);
        let a = lo;
        for (let i = lo + 1; i <= hi + 1; i++) {
          if (i <= hi && src[i] === src[a]) continue;
          line(pts.slice(a, Math.min(i + 1, hi + 1)), src[a] === 2 ? 0 : src[a]); // drawn before: shown as measured
          a = i;
        }
        for (let i = Math.ceil(p / EDGE_HANDLE) * EDGE_HANDLE; i <= q; i += EDGE_HANDLE) {
          if (!bounds.contains(pts[i])) continue;
          const m = L.marker(pts[i], { icon: vIcon(false), draggable: true, zIndexOffset: 2000, title: `${side} edge, ${EDGE_WORDS[src[i]] || ""}: drag to draw it here` });
          m.on("dragend", () => this.drawAt(side, i, m.getLatLng()));
          m.addTo(edgeLayer);
        }
      };
      let at = 0;
      for (const st of this.stretches(side)) {
        measured(at, st.a - 1);
        const e = this.drawn[st.k];
        const poly = line(e.coords, 2);
        const moved = (i, q) => e.coords.map((c, j) => (j === i ? [q.lat, q.lng] : c));
        e.coords.forEach((c, i) => {
          const m = L.marker(c, { icon: vIcon(true), draggable: true, zIndexOffset: 2100, title: `${side} edge, drawn: drag to move · right-click to delete` });
          m.on("drag", (ev) => poly.setLatLngs(moved(i, ev.latlng)));
          m.on("dragend", () => this.change((d) => (d[st.k].coords = moved(i, m.getLatLng()))));
          m.on("contextmenu", (ev) => {
            L.DomEvent.preventDefault(ev.originalEvent);
            this.change((d) => {
              d[st.k].coords.splice(i, 1);
              if (d[st.k].coords.length <= 2) d.splice(st.k, 1); // only its ends left: the measured edge is back
            });
          });
          m.addTo(edgeLayer);
        });
        for (let i = 0; i + 1 < e.coords.length; i++) {
          const [a, b] = [e.coords[i], e.coords[i + 1]];
          const added = (q) => [...e.coords.slice(0, i + 1), [q.lat, q.lng], ...e.coords.slice(i + 1)];
          const m = L.marker([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], { icon: mIcon, draggable: true, zIndexOffset: 1500, title: "drag to add a point" });
          m.on("drag", (ev) => poly.setLatLngs(added(ev.latlng)));
          m.on("dragend", () => this.change((d) => (d[st.k].coords = added(m.getLatLng()))));
          m.addTo(edgeLayer);
        }
        at = Math.max(at, st.b + 1);
      }
      measured(at, pts.length - 1);
    }
  },

  // a point of the measured edge dragged to q: a stretch from the point before to the point after, through q, joined
  // with the drawn stretches of that side it meets
  drawAt(side, i, q) {
    const pts = this.view[side];
    const a = Math.max(0, i - EDGE_HANDLE),
      b = Math.min(pts.length - 1, i + EDGE_HANDLE);
    this.change((d) => {
      const meet = this.stretches(side).filter((st) => st.a <= b + 1 && st.b >= a - 1);
      const lo = Math.min(a, ...meet.map((st) => st.a)),
        hi = Math.max(b, ...meet.map((st) => st.b));
      const verts = [{ at: i, c: [q.lat, q.lng] }];
      for (const st of meet) {
        const cs = d[st.k].coords;
        const ordered = st.reversed ? [...cs].reverse() : cs;
        ordered.forEach((c, j) => {
          const end = j === 0 || j === ordered.length - 1;
          const n = this.nearest(side, c);
          if (end && n !== lo && n !== hi) return; // an end inside the joined stretch: not an end any more
          verts.push({ at: n + (j === 0 ? -0.1 : j === ordered.length - 1 ? 0.1 : 0), c });
        });
      }
      if (!meet.some((st) => st.a === lo)) verts.push({ at: lo - 0.1, c: pts[lo] });
      if (!meet.some((st) => st.b === hi)) verts.push({ at: hi + 0.1, c: pts[hi] });
      verts.sort((x, y) => x.at - y.at);
      const keep = new Set(meet.map((st) => st.k));
      const rest = d.filter((_, k) => !keep.has(k));
      d.splice(0, d.length, ...rest, { side, coords: verts.map((v) => v.c) });
    });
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
        this.drawn = v.drawn || [];
        this.draw();
      }
      refreshFetch(); // the line is to be measured again: Fetch says so
    } catch (e) {
      reportError(e.message);
    }
  },
};
// the points to drag are drawn where the map shows
map.on("moveend", () => edgeEdit.on && edgeEdit.draw());
