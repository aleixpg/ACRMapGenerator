"use strict";
// --- Under the stage chosen in the Stages list: its other ways to drive it ([[variants]]), beside it in the game's menu: a
// shorter one, the other direction, or both. The one clicked is the one every step with the list shows (#530): 1 · Route
// changes it (its start and finish dragged along the road), 3 · Props its own rally day items, 4 · Pacenotes its calls,
// 5 · Cameras its cameras (#537); what is not its own is faded on their maps. 2 · Terrain is the full stage's. ---
const VARIANT_COLOR = "#1a73e8";
const ROOM_COLOR = "#2e9d4f"; // where a point dragged may go
const variants = { of: null, list: [], most: 0, file: false, full_m: 0, fullTurned: [], hasTurned: false, open: null, naming: false, box: el("ul", { className: "variants" }), asked: null, hooks: [], drawn: 0 };

// the steps the list shows in, the one picked counting there (7 · Menu lists them all: #530)
variants.here = (n = state.stepNo) => n === STEP.route || n === STEP.props || n === STEP.notes || n === STEP.replay || n === STEP.build;
// a stage as the list knows it: Save reads the stages again, the same one is a new object then
variants.key = (o) => (o ? o.stage_id || o.label : null);
variants.mine = () => !!state.stage && variants.key(state.stage) === variants.key(variants.of);
// the variant picked on the stage selected (null: the full stage), whichever step: what Props and Pacenotes ask for
variants.name = () => (variants.mine() ? variants.open : null);
// fn({picked}): the one picked changed (picked) or the list was read again; each step redraws what it shows of it
variants.onChange = (fn) => variants.hooks.push(fn);
variants.changed = (picked) => variants.hooks.forEach((fn) => fn({ picked }));

// read again; one asked for the same stage and not answered yet is that answer
variants.load = function (o) {
  if (variants.key(variants.of) !== variants.key(o)) {
    variants.open = null;
    variants.of = o; // (Full stage's list: this stage's placemarks)
    variants.asked = null;
    variants.show(null); // not the stage before's meanwhile
  }
  variants.of = o;
  variants.place();
  if (variants.asked && variants.asked.key === variants.key(o)) return variants.asked.done;
  const asked = { key: variants.key(o) };
  asked.done = (async () => {
    let r = null;
    try {
      r = await api("variants", o.label);
    } catch (e) {
      reportError(e.message);
    }
    if (variants.asked === asked) variants.asked = null;
    if (variants.key(state.stage) === asked.key && variants.key(variants.of) === asked.key) variants.show(r);
  })();
  variants.asked = asked;
  return asked.done;
};
// the stage selected (every step's select, markSelected): its list, when the step has it and it is not read yet
variants.follow = function () {
  if (state.stage && variants.here() && !variants.mine()) variants.load(state.stage);
  variants.place();
};

variants.show = function (r) {
  const { variants: list = [], most = 0, file = false, full_m = 0, full_turned_splits: fullTurned = [], full_turned: hasTurned = false } = r || {};
  Object.assign(variants, { list, most, file, full_m, fullTurned, hasTurned });
  variants.drawn++; // (span's: worked out again)
  // the one picked removed (Route, or Ctrl+Z of its adding): the full stage, for every step
  const gone = variants.open !== null && r && !list.some((v) => v.name === variants.open);
  if (gone) variants.open = null;
  variants.redraw();
  variants.changed(gone);
};
variants.redraw = function () {
  variants.rows();
  if (state.stepNo === STEP.route) {
    variants.draw();
    drawStageMarks(); // the full stage's start, finish and splits, or none with a variant open
  } else layers.variant.clearLayers(); // Route's, drawn again there
  if (typeof redrawProfile === "function") redrawProfile(); // its road only, the way it is driven
};
// the elevation profile's part for the variant open: its start to its finish along the line built (line: m, lat, lon),
// driven backwards when reversed, with its start, splits and finish: {a, b, back, marks: [[m, class, label]]}, or null
variants.profilePart = function (line) {
  const v = variants.chosen();
  if (!v || !v.points.start || !v.points.finish) return null;
  // the nearest point of the line (within: which of its metres may be), or of all of it when none is
  const mAt = ([lon, lat], within = () => true) => {
    const c = Math.cos((lat * Math.PI) / 180);
    let best = -1,
      least = Infinity;
    for (let i = 0; i < line.m.length; i++) {
      if (!within(line.m[i])) continue;
      const d = ((line.lon[i] - lon) * c) ** 2 + (line.lat[i] - lat) ** 2;
      if (d < least) [best, least] = [i, d];
    }
    return best < 0 ? mAt([lon, lat]) : line.m[best];
  };
  const s = mAt(v.points.start);
  // its finish about its length on from its start, the way it is driven: a road that passes near itself has another
  // point as near
  const near = (m) => (v.reverse ? s - m : m - s) > 0.6 * v.length_m && (v.reverse ? s - m : m - s) < 1.4 * v.length_m;
  const f = mAt(v.points.finish, near);
  const [lo, hi] = [Math.min(s, f), Math.max(s, f)];
  const marks = [[s, "start", "S"]];
  for (const [n, p] of Object.entries(v.points)) if (n.startsWith("split")) marks.push([mAt(p, (m) => m > lo && m < hi), "split", n.slice(6)]);
  marks.push([f, "finish", "F"]);
  // its stop zone past the finish: on its road too (the map's fading), not on the profile
  const stop = v.points.stop ? mAt(v.points.stop, (m) => (v.reverse ? m <= f : m >= f)) : null;
  return { a: Math.min(s, f), b: Math.max(s, f), back: v.reverse, marks, stop };
};
// its part of a line built (line: m, lat, lon), worked out once for each line, list and one picked: {a, b, back, marks}
// or null (the full stage, or no variant picked). The props, the roadside and the rally items outside [a, b] are faded
const spans = new WeakMap();
variants.span = function (line) {
  const key = `${variants.drawn}/${variants.open}/${state.stepNo}`;
  const had = spans.get(line);
  if (had && had.key === key) return had.span;
  const part = variants.profilePart(line);
  const span = part && part.stop != null ? { ...part, a: Math.min(part.a, part.stop), b: Math.max(part.b, part.stop) } : part;
  spans.set(line, { key, span });
  return span;
};
// whether a place (m along that line) is on the road of the variant picked: every place is, with the full stage
variants.inside = (line, m) => {
  const s = variants.span(line);
  return !s || (m >= s.a - 1 && m <= s.b + 1);
};
// the road before and after the variant's (latlngs of a line, i0 to i1 its): washed over, with what is drawn on it (its
// edges, the roadside), as Route fades the rest of the stage
variants.wash = function (layer, latlngs, i0, i1) {
  for (const part of [latlngs.slice(0, i0 + 1), latlngs.slice(i1)])
    if (part.length > 1) L.polyline(part, { color: "#fff", weight: 18, opacity: 0.6, interactive: false, pane: "wash" }).addTo(layer);
};
// the same for a place on the map (lon, lat): the m of the line's point nearest it, looked for in a grid of the line's
// points made once for each line (a stage has thousands of points, Props as many trees)
const grids = new WeakMap();
const CELL = 0.002; // degrees: about 150-220 m
variants.mAt = function (line, lon, lat) {
  let g = grids.get(line);
  if (!g) {
    g = new Map();
    for (let i = 0; i < line.m.length; i++) {
      const k = `${Math.floor(line.lat[i] / CELL)},${Math.floor(line.lon[i] / CELL)}`;
      if (!g.has(k)) g.set(k, []);
      g.get(k).push(i);
    }
    grids.set(line, g);
  }
  const [y, x] = [Math.floor(lat / CELL), Math.floor(lon / CELL)];
  const c = Math.cos((lat * Math.PI) / 180);
  let best = -1,
    least = Infinity;
  const look = (ids) => {
    for (const i of ids) {
      const d = ((line.lon[i] - lon) * c) ** 2 + (line.lat[i] - lat) ** 2;
      if (d < least) [best, least] = [i, d];
    }
  };
  for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) look(g.get(`${y + dy},${x + dx}`) || []);
  if (best < 0) look(line.m.keys()); // far from the road: all of it
  return line.m[best];
};
variants.insideAt = (line, lon, lat) => !variants.span(line) || variants.inside(line, variants.mAt(line, lon, lat));
// the variant picked, in a step that has the list, on the stage shown; or null (the full stage)
variants.chosen = function () {
  if (!variants.here() || !variants.mine()) return null;
  return variants.list.find((v) => v.name === variants.open) || null;
};
// the same in Route only, where its start, finish and splits are the map's (#529)
variants.shown = () => (state.stepNo === STEP.route ? variants.chosen() : null);
// a start, finish, stop or split put by a click on the road (E) with a variant open: that variant's. A split goes in
// the order the variant is driven
variants.setPoint = function (word, at) {
  const v = variants.shown();
  if (!v) return;
  const i = variants.list.indexOf(v);
  const km = (q) => variants.onLine(q[1], q[0]).km;
  if (word !== "split") {
    // as far as a drag may take it (its limits), on the road
    const on = v.limits[word] ? variants.onLine(at.lat, at.lng, v.limits[word]) : { lon: at.lng, lat: at.lat };
    return variants.edit((vs) => (vs[i][word] = { lon: on.lon, lat: on.lat }));
  }
  const [lo, hi] = [km(v.points.start), km(v.points.finish)].sort((a, b) => a - b);
  const k = km([at.lng, at.lat]);
  if (!(lo < k && k < hi)) return setStatus(t("route.variants.outside", { name: v.title }));
  const p = { lon: at.lng, lat: at.lat };
  const along = (q) => variants.onLine(q.lat, q.lon).km * (v.reverse ? -1 : 1);
  variants.edit((vs) => (vs[i].splits = [...vs[i].splits, p].sort((a, b) => along(a) - along(b))));
};

// as the stage file has it: the points it gives itself (the others follow the full stage's), its calls changed by
// hand, its own rally day items (3 · Props) and cameras (5 · Cameras), for a removed one to come back with them (Ctrl+Z)
variants.raw = function (v) {
  const p = (n) => (v.given.includes(n) ? { lon: v.points[n][0], lat: v.points[n][1] } : null);
  const splits = v.given.filter((n) => n.startsWith("split")).map(p);
  return { name: v.name, label: v.label, reverse: v.reverse, start: p("start"), splits, finish: p("finish"), stop: p("stop"), pacenotes: v.pacenotes, rally: v.rally, replay: v.replay };
};

// change(list): the whole list as raw() gives it, changed in place
variants.edit = async function (change) {
  const o = state.stage;
  const before = variants.list.map(variants.raw);
  const list = JSON.parse(JSON.stringify(before));
  change(list);
  if (await variants.commit(o, list)) pushUndo(o, { variants: before });
};
variants.commit = async function (o, list) {
  let r;
  try {
    r = await api("set_variants", o.label, list);
  } catch (e) {
    reportError(e.message);
    if (state.stage === o) variants.redraw(); // a point dragged goes back
    return false;
  }
  terrain.markUnsaved(o); // kept in the same draft as Terrain's edits until Save
  rally.forget(o, (r.variants || []).map((v) => v.name)); // 3 · Props' undos of one removed
  replay.forget(o, (r.variants || []).map((v) => v.name)); // and 5 · Cameras'
  if (state.stage === o) variants.show(r);
  return true;
};

// v: the new one as raw() gives it, without a name (core.variants.set_text gives it one); it is then the one shown
variants.add = async function (v) {
  const had = new Set(variants.list.map((x) => x.name));
  await variants.edit((vs) => vs.push(v));
  const added = variants.list.find((x) => !had.has(x.name));
  if (added) variants.pick(added.name);
};
// the stage's line as drawn: the nearest point on it (between two parts of it, 0 to 1), and its km along the line
variants.onLine = function (lat, lon, [from, to] = [0, 1]) {
  const { trace } = state.stage;
  const cum = kmAlong(trace);
  const [a, b] = [from * cum.at(-1), to * cum.at(-1)];
  const cos = Math.cos((lat * Math.PI) / 180);
  let best = { d: Infinity };
  for (let i = 1; i < trace.length; i++) {
    const long = cum[i] - cum[i - 1];
    if (!long || cum[i] < a || cum[i - 1] > b) continue;
    const [ax, ay, bx, by] = [(trace[i - 1][0] - lon) * cos, trace[i - 1][1] - lat, (trace[i][0] - lon) * cos, trace[i][1] - lat];
    const [dx, dy] = [bx - ax, by - ay];
    const [u0, u1] = [Math.max(0, (a - cum[i - 1]) / long), Math.min(1, (b - cum[i - 1]) / long)];
    const u = Math.max(u0, Math.min(u1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1)));
    const d = Math.hypot(ax + u * dx, ay + u * dy);
    if (d < best.d) best = { d, km: cum[i - 1] + u * (cum[i] - cum[i - 1]), lon: lon + (ax + u * dx) / cos, lat: lat + ay + u * dy };
  }
  return best;
};
// where a new shorter one starts: the middle half of the stage, to drag from there
variants.middle = function () {
  const { trace, marks } = state.stage;
  const mark = (timing, none) => {
    const m = marks.find((x) => x.timing === timing);
    return m ? variants.onLine(m.lat, m.lon).km : none;
  };
  const a = mark("start", 0),
    b = mark("finish", kmAlong(trace).at(-1));
  const at = (k) => {
    const [lon, lat] = pointAtKm(trace, k);
    return { lon, lat };
  };
  return { start: at(a + (b - a) / 4), finish: at(b - (b - a) / 4) };
};

// name: null for the full stage. quiet: the step that picks it shows it already (its Ctrl+Z), the others are not told
variants.pick = function (name, quiet = false) {
  const was = variants.open;
  if (name !== was) rally.settle(); // a turn still shown only goes to the variant it was made on
  variants.open = name;
  variants.naming = false;
  variants.redraw();
  if (name !== was && !quiet) variants.changed(true);
};

// the list under its stage in the tree, whatever draws the tree again; in the steps that have it. Route's buttons and
// its edits are Route's (editing); the stage's own timing placemarks are listed under Full stage (style.css)
variants.place = function () {
  const o = state.stage;
  const li = variants.here() && o && variants.mine() && $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  const editing = state.stepNo === STEP.route;
  if (variants.box.classList.contains("editing") !== editing) {
    variants.box.classList.toggle("editing", editing);
    variants.naming = false;
    variants.rows();
  }
  if (!li) variants.box.remove();
  else if (variants.box.parentNode !== li) li.firstChild.after(variants.box);
};

variants.rows = function () {
  if (state.stepNo !== STEP.route) return variants.pickRows();
  const full = variants.list.length >= variants.most;
  const why = (none) => (!variants.file ? t("route.variants.noFile") : full ? t("route.variants.most", { most: variants.most }) : none);
  const row = (way, name, m, title, onclick) =>
    el("div", { className: "node", title, onclick }, el("span", { className: "heads", textContent: way }), name, el("span", { className: "info", textContent: m ? km(m / 1000) : "" }));
  const button = (text, title, disabled, onclick) => el("button", { textContent: text, title, disabled, onclick });
  const named = (text) => el("span", { className: "name", textContent: text });
  variants.box.replaceChildren(
    el(
      "li",
      { className: variants.open === null ? "on" : "" },
      row("→", named(t("route.variants.full")), variants.full_m, t("route.variants.full.title"), () => variants.pick(null)),
      variants.open === null ? variants.fullList() : ""
    ),
    ...variants.list.map((v, i) => {
      const open = v.name === variants.open;
      const naming = open && variants.naming;
      const li = el("li", { className: open ? "on" : "" }, row(v.reverse ? "←" : "→", naming ? variants.nameInput(v, i) : named(v.title), v.length_m, t("route.variants.pick"), () => open || variants.pick(v.name)));
      if (open && !naming) li.append(variants.pointsList(v));
      if (v.error) li.append(el("div", { className: "error", textContent: v.error }));
      if (naming) li.append(el("div", { className: "muted", textContent: t("route.variants.rename.hint") }));
      else if (open)
        li.append(
          el(
            "div",
            { className: "todo" },
            button(
              t("route.variants.addTurned"),
              v.has_turned ? t("route.variants.addTurned.has") : why(t("route.variants.addTurned.title")),
              v.has_turned || full,
              () => variants.add({ ...v.turned, reverse: !v.reverse, turned_of: v.name })
            ),
            button(t("route.variants.rename"), t("route.variants.rename.title"), false, () => {
              variants.naming = true;
              variants.rows();
              const input = variants.box.querySelector("input");
              input.focus();
              input.select();
            }),
            button(t("route.variants.remove"), t("route.variants.remove.title"), false, () => variants.edit((vs) => vs.splice(i, 1)))
          ),
          el("div", { className: "muted", textContent: t("route.variants.hint") })
        );
      return li;
    }),
    el(
      "li",
      { className: "todo add" },
      button(t("route.variants.addShort"), why(t("route.variants.addShort.title")), !variants.file || full, () => variants.add(variants.middle())),
      button(t("route.variants.addReverse"), variants.hasTurned ? t("route.variants.addReverse.has") : why(t("route.variants.addReverse.title")), variants.hasTurned || !variants.file || full, () => variants.add({ reverse: true, splits: variants.fullTurned }))
    )
  );
};
// under the row open: what belongs to it, its start, finish, stop and splits. The full stage's are the stage's placemarks;
// a variant's are its own, or the full stage's it takes (faded: dragged, one is its own)
const pointNode = (m, n, text, { faded = false, title = "", at } = {}) => {
  const node = el("div", { className: `node${faded ? " inherited" : ""}`, title }, treeBadge(m, n), el("span", { className: "name", textContent: text }));
  node.onclick = (e) => {
    e.stopPropagation();
    map.setView([at[1], at[0]], Math.max(map.getZoom(), 16));
  };
  return el("li", {}, node);
};
variants.fullList = function () {
  const o = variants.of;
  if (!o) return "";
  const nums = splitNumbers(o.marks);
  const kids = o.marks.flatMap((m, i) => (m.timing ? [pointNode(m, nums[i], m.name, { title: markTitle(m), at: [m.lon, m.lat] })] : []));
  return el("ul", { className: "vpoints" }, ...kids);
};
variants.pointsList = function (v) {
  const kids = Object.entries(v.points).map(([n, at]) => {
    const split = n.startsWith("split") ? Number(n.slice(6)) : null;
    const faded = !v.given.includes(n);
    return pointNode({ timing: split ? "split" : n }, split, n, { faded, title: faded ? t("route.variants.inherited") : "", at });
  });
  const splits = Object.keys(v.points).filter((n) => n.startsWith("split")).length;
  if (splits < 2) kids.push(el("li", { className: "muted", textContent: t(splits ? "route.variants.oneSplit" : "route.variants.noSplits") }));
  return el("ul", { className: "vpoints" }, ...kids);
};

// its name in the menu, changed in its row: Enter or a click elsewhere keeps it, Esc does not; empty: the one it has by itself
variants.nameInput = function (v, i) {
  const input = el("input", { value: v.label || v.title, autocomplete: "off" });
  let done = false;
  const finish = async (keep) => {
    if (done) return;
    done = true;
    variants.naming = false;
    const label = input.value.trim();
    if (keep && label !== (v.label || v.title)) await variants.edit((vs) => (vs[i].label = label));
    else variants.rows();
  };
  input.onkeydown = (e) => {
    e.stopPropagation(); // not the map's keys
    if (e.key === "Enter") finish(true);
    if (e.key === "Escape") finish(false);
  };
  input.onblur = () => finish(true);
  return input;
};

variants.draw = function () {
  layers.variant.clearLayers();
  const i = variants.list.findIndex((v) => v.name === variants.open);
  const v = variants.list[i];
  if (!v || !variants.mine()) return;
  const line = v.line.map(ll);
  // the rest of the stage's road faded (#529)
  L.polyline(state.stage.trace.map(ll), { color: "#fff", weight: 12, opacity: 0.55, interactive: false, pane: "lineEdit" }).addTo(layers.variant);
  L.polyline(line, { color: "#fff", weight: 8, opacity: 0.9, interactive: false, pane: "lineEdit" }).addTo(layers.variant);
  L.polyline(line, { color: VARIANT_COLOR, weight: 5, interactive: false, pane: "lineEdit" }).addTo(layers.variant);
  for (const [n, [lon, lat]] of Object.entries(v.points)) {
    const split = n.startsWith("split") ? Number(n.slice(6)) : null;
    const timing = split ? "split" : n;
    const own = v.given.includes(n);
    const tip = [t("route.variants.drag"), own ? t(split ? "route.variants.removeSplit" : "route.variants.backToFull") : t("route.variants.inherited")].join(" · ");
    const mk = mapBadge({ timing, lon, lat }, split, { draggable: true, title: `${v.title}: ${n}<br><span class="muted">${tip}</span>` });
    // right-click: a split of its own goes, a start, finish or stop of its own is the full stage's again
    if (own)
      mk.on("contextmenu", (e) => {
        L.DomEvent.preventDefault(e.originalEvent);
        variants.edit((vs) => (split ? vs[i].splits.splice(split - 1, 1) : (vs[i][n] = null)));
      });
    mk.setZIndexOffset(2000); // over the full stage's own badges
    // it stays on the road, where the build can have it: that stretch is shown while it is dragged
    let on = { lon, lat };
    let room = null;
    mk.on("dragstart", () => {
      const [from, to] = v.limits[n].map((part) => part * kmAlong(state.stage.trace).at(-1));
      room = L.polyline(lineBetween(state.stage.trace, from, to), { color: ROOM_COLOR, weight: 14, opacity: 0.45, interactive: false, pane: "lineEdit" }).addTo(layers.variant).bringToBack();
    });
    mk.on("drag", () => {
      const { lng, lat } = mk.getLatLng();
      on = variants.onLine(lat, lng, v.limits[n]);
      mk.setLatLng([on.lat, on.lon]);
    });
    mk.on("dragend", () => {
      if (room) room.remove();
      const p = { lon: on.lon, lat: on.lat };
      variants.edit((vs) => (split ? (vs[i].splits[split - 1] = p) : (vs[i][n] = p)));
    });
    mk.addTo(layers.variant);
  }
};

// outside Route: the rows, one click picks it, and the one picked's start, finish and splits, to see
variants.pickRows = function () {
  const row = (way, name, m, onclick) =>
    el("div", { className: "node", title: t("route.variants.pick.here"), onclick }, el("span", { className: "heads", textContent: way }), el("span", { className: "name", textContent: name }), el("span", { className: "info", textContent: m ? km(m / 1000) : "" }));
  variants.box.replaceChildren(
    el("li", { className: variants.open === null ? "on" : "" }, row("→", t("route.variants.full"), variants.full_m, () => variants.pick(null)), variants.open === null ? variants.fullList() : ""),
    ...variants.list.map((v) => {
      const li = el("li", { className: v.name === variants.open ? "on" : "" }, row(v.reverse ? "←" : "→", v.title, v.length_m, () => variants.pick(v.name)));
      if (v.name === variants.open) li.append(variants.pointsList(v));
      if (v.error) li.append(el("div", { className: "error", textContent: v.error }));
      return li;
    })
  );
};

onLanguage(() => {
  if (variants.mine()) variants.redraw();
});
