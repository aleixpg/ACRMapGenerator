// Props' trees and shrubs planted by hand ([planting] in the stage file; core/planting.py): with its tool a click plants one, and
// the button held down and moved plants a row of them, one every few metres; the right button moves the map. One planted is dragged to move it, its card
// changes its kind and height, right-click removes it. The trees found in the LiDAR (terrain.js drawScenery) are not
// changed here. Each change goes into the stage's Terrain draft (set_planting); Ctrl+Z undoes it (terrain.undo).
// terrain.js calls load, draw, startAdd, cancelAdd. The kinds and their pictures: rally_kinds.js TREES.
"use strict";

const planting = {
  label: null, // the stage whose trees `trees` are
  trees: [], // [{at: [lon, lat], kind, height}]
  most: 5000,
  layer: L.layerGroup(),
  drawn: null, // the bounds drawn: a stage can have thousands
  adding: null, // {kind, stroke: [trees], dots} with the tool on
  hl: null, // the tree picked: its index
  height: { broadleaf: 10, conifer: 14, shrub: 1.5 }, // m, the next ones' (the tool's card)
  gap: { broadleaf: 6, conifer: 6, shrub: 1.5 }, // m between two of a row
  queue: Promise.resolve(),
};
const TREE_FAR = 240; // m from the road: the terrain reaches 250
planting.has = (kind) => kind in TREES;
planting.here = () => state.stepNo === STEP.props && terrain.view && terrain.view.built && terrain.show !== "3d";
planting.count = () => (state.stage && planting.label === state.stage.label ? planting.trees.length : 0);

planting.load = async function (o) {
  if (planting.label !== o.label) Object.assign(planting, { label: o.label, trees: [], hl: null });
  const d = await api("planting", o.label).catch(() => null); // no stage file yet: none
  if (planting.label !== o.label || !d) return planting.draw();
  Object.assign(planting, { trees: d.trees, most: d.most });
  planting.draw();
  boxes.legend();
};
planting.change = function (fn, what) {
  const o = state.stage;
  const before = planting.trees;
  const trees = structuredClone(before);
  fn(trees);
  if (trees.length > planting.most) return setStatus(t("props.tree.most", { count: planting.most }));
  (terrain.undo[o.label] = terrain.undo[o.label] || []).push({ planting: before });
  planting.put(o, trees, t("props.status.changed", { stage: shown(o), what }));
};
// these into the draft, on the map at once
planting.put = function (o, trees, said) {
  planting.trees = trees;
  planting.draw();
  boxes.legend();
  planting.queue = planting.queue.then(async () => {
    try {
      await api("set_planting", o.label, trees);
      terrain.markUnsaved(o);
      setStatus(said);
    } catch (e) {
      reportError(e.message);
      planting.load(o);
    }
  });
};
planting.undo = function (before) {
  planting.closeCard();
  planting.put(state.stage, before, t("props.status.changedNoUndo", { stage: shown(state.stage), what: t("props.did.undone") }));
};
planting.remove = function (i) {
  const { name } = TREES[`tree_${planting.trees[i].kind}`];
  planting.closeCard();
  planting.change((a) => a.splice(i, 1), t("props.did.removed", { name }));
};

// --- the map: shown with the trees and buildings' box, in every step that has it; changed in Props ---
// a tree a dot, a shrub a square standing on its corner
const PlantedDiamond = L.CircleMarker.extend({
  _updatePath() {
    const { x, y } = this._point;
    const r = this._radius * 1.25; // as large to the eye as a dot
    this._renderer._setPath(this, this._empty() ? "M0 0" : `M${x} ${y - r}L${x + r} ${y}L${x} ${y + r}L${x - r} ${y}Z`);
  },
});
planting.dot = function ({ at, kind }, picked = false) {
  const { color } = TREES[`tree_${kind}`];
  return new (kind === "shrub" ? PlantedDiamond : L.CircleMarker)([at[1], at[0]], {
    radius: picked ? 6 : 4.5, // a little more than those found in the LiDAR
    color: picked ? "#ffd400" : "#fff",
    weight: picked ? 3 : 1,
    fillColor: color,
    fillOpacity: 0.9,
    interactive: planting.here() && !planting.adding,
    bubblingMouseEvents: false,
  });
};
planting.draw = function () {
  if (!planting.here()) planting.closeCard();
  planting.layer.clearLayers();
  if (!planting.count() || !onBoxStep() || !boxOn("scenery")) return map.removeLayer(planting.layer);
  planting.layer.addTo(map);
  const box = (planting.drawn = map.getBounds().pad(0.3));
  // Props with a variant picked (the list under the stage): those outside its road faded (#530)
  const L_ = state.stepNo === STEP.props && terrain.view && terrain.view.built ? terrain.view.line : null;
  const span = L_ && variants.span(L_);
  planting.trees.forEach((tree, i) => {
    if (!box.contains([tree.at[1], tree.at[0]])) return;
    const mk = planting.dot(tree, planting.hl === i).addTo(planting.layer);
    if (span && !variants.insideAt(L_, tree.at[0], tree.at[1])) mk.setStyle({ opacity: 0.3, fillOpacity: 0.3 });
    if (!mk.options.interactive) return;
    const { name } = TREES[`tree_${tree.kind}`];
    mk.bindTooltip(`${name} · ${tree.kind === "shrub" ? tree.height : Math.round(tree.height)} m<br><span class="muted">${t("props.map.tree")}</span>`, { sticky: true });
    mk.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      planting.remove(i);
    });
    mk.on("mousedown", (e) => e.originalEvent.button === 0 && !terrain.adding && !rally.adding && planting.grab(i, mk, e));
  });
};
// the button down on a tree: let go where it is picks it, moved takes it along
planting.grab = function (i, mk, e) {
  const from = e.containerPoint;
  let moved = false;
  map.dragging.disable();
  const move = (ev) => {
    moved = moved || ev.containerPoint.distanceTo(from) > 3;
    if (moved) mk.setLatLng(ev.latlng);
  };
  map.on("mousemove", move);
  document.addEventListener("mouseup", () => {
    map.off("mousemove", move);
    map.dragging.enable();
    if (!moved) return planting.pick(i);
    const p = mk.getLatLng();
    planting.change((a) => (a[i].at = [p.lng, p.lat]), t("props.did.moved", { name: TREES[`tree_${planting.trees[i].kind}`].name }));
  }, { once: true });
};
map.on("moveend", () => planting.drawn && !planting.drawn.contains(map.getBounds()) && planting.draw());

// --- the card (rally.js RallyCard's box): the tree picked, or with the tool on what it plants ---
planting.pick = function (i) {
  terrain.gap.close();
  rally.closeCard();
  planting.hl = i;
  planting.draw();
  planting.card();
};
planting.unpick = function () {
  if (planting.hl === null) return;
  planting.hl = null;
  planting.draw();
};
// the card of the tree picked, where one is (its index may be another's after a change)
planting.closeCard = () => planting.hl !== null && rally.closeCard();
const treeHeight = (h, kind) => {
  const [low, high] = TREES[`tree_${kind}`].high;
  return Math.min(high, Math.max(low, Math.round(h * 10) / 10));
};
planting.card = function () {
  const tool = planting.adding;
  const tree = tool ? null : planting.trees[planting.hl];
  const kind = tool ? tool.kind : tree.kind;
  const [low, top] = TREES[`tree_${kind}`].high;
  const step = kind === "shrub" ? 0.1 : 1;
  const num = (value, min, max, title, set) => {
    const f = el("input", { type: "number", min, max, step, value, title });
    f.onchange = () => {
      f.value = Math.min(max, Math.max(min, +f.value || value));
      set(+f.value);
    };
    return f;
  };
  const rows = [];
  const high = num(tool ? planting.height[kind] : tree.height, low, top, t(kind === "shrub" ? "props.shrub.height.title" : "props.tree.height.title", { min: low, max: top }), (h) => {
    planting.height[kind] = h;
    if (!tool) planting.change((a) => (a[planting.hl].height = treeHeight(h, kind)), t("props.tree.did.height", { m: h }));
  });
  rows.push(el("label", { className: "row tight" }, t("props.tree.height"), " ", high, " m"));
  if (tool) {
    rows.push(el("label", { className: "row tight" }, t("props.tree.gap"), " ", num(planting.gap[kind], kind === "shrub" ? 0.5 : 2, 50, t("props.tree.gap.title", { min: kind === "shrub" ? 0.5 : 2 }), (m) => (planting.gap[kind] = m)), " m"));
    const all = el("button", { textContent: t("props.tree.clear"), disabled: !planting.trees.length });
    all.onclick = () => {
      if (!confirm(t("props.tree.clear.confirm", { count: planting.trees.length }))) return;
      planting.change((a) => a.splice(0), t("props.tree.did.clear"));
      planting.card();
    };
    rows.push(el("div", { className: "row tight" }, all));
  } else {
    const kinds = el("div", { className: "row tight" });
    for (const [k, d] of Object.entries(TREES)) {
      const b = el("button", { textContent: d.name, disabled: d.kind === kind });
      b.onclick = () => {
        const { height } = tree; // as high as it was where the new kind can be, else that kind's usual
        const fits = height >= d.high[0] && height <= d.high[1];
        planting.change((a) => Object.assign(a[planting.hl], { kind: d.kind, height: fits ? height : planting.height[d.kind] }), t("props.did.model", { name: d.name }));
        planting.card();
      };
      kinds.append(b);
    }
    const del = el("button", { textContent: t("props.card.remove") });
    del.onclick = () => planting.remove(planting.hl);
    rows.unshift(kinds);
    rows.push(el("div", { className: "row tight" }, del));
  }
  const { name, color } = TREES[`tree_${kind}`];
  rally.showCard(name, color, rows);
};

// --- planting: the kind stays picked; Esc ends. The left button plants, so the right one moves the map while the tool is on ---
planting.startAdd = function (kind) {
  if (!terrain.view || !terrain.view.built) return setStatus(t("props.status.fetchFirst"));
  if (planting.adding && planting.adding.kind === TREES[kind].kind) return terrain.cancelAdd();
  terrain.cancelAdd(true);
  terrain.gap.close();
  rally.closeCard();
  if (!boxOn("scenery")) {
    view[BOX_KEYS.scenery] = true; // they would not be seen
    saveView();
    boxes.apply("scenery");
  }
  planting.adding = { kind: TREES[kind].kind, stroke: null, dots: [] };
  terrain.addButtons().forEach((b) => b.classList.toggle("active", b.dataset.add === kind));
  map.getContainer().style.cursor = "crosshair";
  map.getContainer().classList.add("planting"); // nothing else on the map takes the mouse (style.css)
  map.dragging.disable();
  map.on("mousedown", planting.down);
  map.on("mousemove", planting.move);
  document.addEventListener("mouseup", planting.up);
  planting.draw();
  planting.card();
  setStatus(t("props.tree.status", { name: TREES[kind].name }));
};
// the stroke taken on to here: one every gap, those between two places of a quick mouse too
planting.drop = function (latlng) {
  const { stroke, kind } = planting.adding;
  const gap = planting.gap[kind];
  if (!stroke.length) return planting.add(latlng);
  const [lng, lat] = stroke[stroke.length - 1].at;
  const far = map.distance(latlng, [lat, lng]);
  for (let m = gap; m <= far; m += gap)
    if (planting.add(L.latLng(lat + ((latlng.lat - lat) * m) / far, lng + ((latlng.lng - lng) * m) / far)) === false) return;
};
planting.add = function (latlng) {
  const a = planting.adding;
  if (terrain.at(latlng).away > TREE_FAR) {
    setStatus(t("props.status.tooFar"));
    return false;
  }
  // no two the same height
  const tree = { at: [latlng.lng, latlng.lat], kind: a.kind, height: treeHeight(planting.height[a.kind] * (0.85 + Math.random() * 0.3), a.kind) };
  a.stroke.push(tree);
  a.dots.push(planting.dot(tree).addTo(map));
};
// no menu, and nothing removed, where the right button is let go
map.getContainer().addEventListener("contextmenu", (e) => {
  if (!planting.adding) return;
  e.preventDefault();
  e.stopPropagation();
}, true);
planting.pan = function (e) {
  let [x, y] = [e.clientX, e.clientY];
  const move = (ev) => {
    map.panBy([x - ev.clientX, y - ev.clientY], { animate: false });
    [x, y] = [ev.clientX, ev.clientY];
  };
  document.addEventListener("mousemove", move);
  const up = (ev) => {
    if (ev.button !== 2) return;
    document.removeEventListener("mousemove", move);
    document.removeEventListener("mouseup", up);
  };
  document.addEventListener("mouseup", up);
};
planting.down = function (e) {
  if (e.originalEvent.button === 2) return planting.pan(e.originalEvent);
  if (e.originalEvent.button !== 0) return;
  planting.adding.stroke = [];
  planting.drop(e.latlng);
};
planting.move = (e) => planting.adding.stroke && planting.drop(e.latlng);
planting.up = function (e) {
  const a = planting.adding;
  if (!a || !a.stroke || e.button !== 0) return;
  if (map.getContainer().contains(e.target)) planting.drop(map.mouseEventToLatLng(e)); // up to where it is let go
  const { stroke } = a;
  for (const d of a.dots) map.removeLayer(d);
  Object.assign(a, { stroke: null, dots: [] });
  if (!stroke.length) return;
  planting.change((list) => list.push(...stroke), t("props.tree.did.planted", { count: stroke.length }));
  planting.card();
};
planting.cancelAdd = function (quiet) {
  const a = planting.adding;
  if (!a) return;
  for (const d of a.dots) map.removeLayer(d);
  planting.adding = null;
  map.off("mousedown", planting.down);
  map.off("mousemove", planting.move);
  document.removeEventListener("mouseup", planting.up);
  map.dragging.enable();
  map.getContainer().style.cursor = "";
  map.getContainer().classList.remove("planting");
  terrain.addButtons().forEach((b) => b.classList.remove("active"));
  rally.box.hidden = true;
  planting.draw();
  if (!quiet) setStatus(t("props.status.done", { name: TREES[`tree_${a.kind}`].name }));
};
addEventListener("keydown", (e) => {
  if (state.stepNo !== STEP.props || planting.hl === null || (e.target.closest && e.target.closest("input, textarea, select"))) return;
  if (e.key !== "Delete") return;
  planting.remove(planting.hl);
});
onLanguage(() => {
  planting.draw();
  if (!rally.box.hidden && (planting.adding || planting.hl !== null)) planting.card();
});
