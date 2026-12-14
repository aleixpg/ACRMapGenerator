// Props' rally day ([rally] in the stage file; export/rally.py, export/rally_view.py): the control, radio and medical
// signs, red and white tape on its poles, no-public signs, barriers, vehicles, spectators; and by hand only the chicane's
// bales with chevrons, its boards and cones (rally_kinds.js). The rules place them (the build does, until something is
// changed here); from the first change on, what is on the map is what is built, like the roadside's runs.
// Everything is free on the map, on the road too: a click with its tool (view.js PROP_SETS) puts one there, dragging
// moves it, the handle of the one picked turns it, its card changes which way its chevrons point. A tape is drawn point
// by point (the last one again, or Enter, finishes) and changed by its points.
// Each change goes into the stage's Terrain draft (set_rally; the stage file on Save); Ctrl+Z undoes it (terrain.undo).
// terrain.js calls load, render, draw, startAdd, cancelAdd.
"use strict";

const rally = {
  label: null, // the stage whose rally day `data` is
  data: null, // rally_view(): {config, groups, placed, objects, notes}
  layer: L.layerGroup(), // in terrain.layer: redrawn with it
  adding: null, // {kind, heading} or {kind: "tape", pts, rubber}
  hl: null, // the object picked: its index
  handle: null, // what turns it
  busy: 0,
  queue: Promise.resolve(), // the changes on their way to the draft, in the order made
};
rally.has = (kind) => kind in RALLY;
rally.here = () => state.stepNo === STEP.props && terrain.view && terrain.view.built && terrain.show !== "3d";
rally.on = () => !!(rally.data && rally.data.config && rally.data.config.enabled);

rally.load = async function (o) {
  if (rally.label !== o.label) Object.assign(rally, { label: o.label, data: null, hl: null });
  rally.busy++;
  let d;
  try {
    d = await api("rally_view", o.label);
  } catch (e) {
    d = { error: e.message, objects: [] };
  }
  rally.busy--;
  if (rally.label !== o.label) return;
  rally.data = d;
  rally.show(o);
};
rally.show = function (o) {
  if (state.stage !== o || !onTerrainStep()) return;
  rally.render();
  rally.draw();
  terrain.legend(); // its rally items box, with how many
};

// --- changes: into the Terrain draft; what was there before is kept for Ctrl+Z (terrain.undo: {rally}) ---
rally.kept = () => ({ ...rally.data.config, objects: rally.data.placed ? rally.data.objects : null });
rally.remember = (o, before) => (terrain.undo[o.label] = terrain.undo[o.label] || []).push({ rally: before });
// the map shows it at once (fn changes a copy of the list), the draft gets it in its turn
rally.change = function (fn, what) {
  const o = state.stage;
  if (rally.busy) {
    setStatus(t("props.status.wait"));
    return rally.draw(); // a dragged one back where it was
  }
  const before = rally.kept();
  const objects = structuredClone(rally.data.objects);
  fn(objects);
  rally.data = { ...rally.data, objects, placed: true, notes: [] };
  rally.remember(o, before);
  rally.show(o);
  rally.queue = rally.queue.then(async () => {
    try {
      await api("set_rally", o.label, { objects });
      terrain.markUnsaved(o);
      setStatus(t("props.status.changed", { stage: shown(o), what }));
    } catch (e) {
      reportError(e.message);
      rally.load(o);
    }
  });
};
// what the server works out: some kinds by the rules, the settings, an undo
rally.ask = function (call, args, what, undo = true) {
  const o = state.stage;
  rally.hl = null;
  map.closePopup(rally.popup);
  rally.busy++;
  rally.render();
  rally.queue = rally.queue.then(async () => {
    const before = rally.label === o.label && rally.data ? rally.kept() : null;
    try {
      const d = await api(call, o.label, ...args);
      terrain.markUnsaved(o);
      if (undo && before) rally.remember(o, before);
      if (rally.label === o.label) rally.data = d;
      setStatus(t(undo ? "props.status.changed" : "props.status.changedNoUndo", { stage: shown(o), what }));
    } catch (e) {
      reportError(e.message);
    }
    rally.busy--;
    rally.show(o);
  });
  return rally.queue;
};
rally.set = (change, what) => rally.ask("set_rally", [change], what);
rally.place = (kinds, what, change = null) => rally.ask("place_rally", [kinds, change], what);
rally.undo = (before) => rally.ask("set_rally", [before], t("props.did.undone"), false);
rally.remove = function (i) {
  const d = RALLY[rally.data.objects[i].kind];
  rally.hl = null;
  map.closePopup(rally.popup);
  rally.change((a) => a.splice(i, 1), t("props.did.removed", { name: d.name }));
};

// --- the panel ---
rally.render = function () {
  const d = rally.data;
  const built = terrain.view && terrain.view.built;
  const on = rally.on();
  $("rally-on").disabled = !built || !d || !d.config;
  $("rally-on").checked = on;
  $("rally-controls").hidden = !on || !built;
  const meta = [];
  if (d && d.error) meta.push(el("div", { className: "warning small", textContent: d.error }));
  else if (built && rally.busy) meta.push(el("div", { className: "muted small", textContent: t("props.placing") }));
  else if (on && built) {
    const said = d.placed ? t("props.placed.changed") : t("props.placed.rules");
    meta.push(el("div", { className: "muted small", textContent: said }));
    if (d.placed) {
      const back = el("button", { textContent: t("props.back"), title: t("props.back.title") });
      back.onclick = () => confirm(t("props.back.confirm")) && rally.set({ objects: null }, t("props.did.back"));
      meta.push(el("div", { className: "row tight" }, back));
    }
    for (const n of d.notes || []) meta.push(el("div", { className: "warning small", textContent: n[0].toUpperCase() + n.slice(1) }));
  }
  $("rally-meta").replaceChildren(...meta);
  if (!on || !built) return;
  const count = {};
  for (const o of d.objects) count[o.kind] = (count[o.kind] || 0) + 1;
  $("rally-rows").replaceChildren(
    ...Object.entries(d.groups).map(([g, kinds]) => {
      const [name, what, icon] = [t(`props.group.${g}`), t(`props.group.${g}.title`), RALLY_GROUPS[g]];
      const n = kinds.reduce((a, k) => a + (count[k] || 0), 0);
      const pic = el("span", { className: "roadside-icon" });
      pic.innerHTML = toolIcon(icon);
      pic.onmouseenter = () => terrain.showRowCard(icon, pic);
      pic.onmouseleave = () => (terrain.rowCard.hidden = true);
      const place = el("button", { textContent: t("props.row.place"), title: t("props.row.place.title", { what }), hidden: g === "chicane", disabled: rally.busy > 0 });
      place.onclick = () => rally.place(kinds, t("props.did.byRules", { name: name.toLowerCase() }));
      const clear = el("button", { textContent: t("props.row.clear"), title: t("props.row.clear.title", { name }), hidden: !n });
      clear.onclick = () => {
        if (n > 5 && !confirm(t("props.row.clear.confirm", { count: n, name: name.toLowerCase() }))) return;
        rally.hl = null;
        rally.change((a) => a.splice(0, a.length, ...a.filter((x) => !kinds.includes(x.kind))), t("props.did.cleared", { name }));
      };
      const each = kinds.filter((k) => count[k]).map((k) => `${RALLY[k].plural}: ${count[k]}`).join("\n");
      return el(
        "div",
        { className: "roadside-row" },
        pic,
        el("span", { className: "roadside-name", title: [what, each].filter(Boolean).join("\n") }, el("b", { textContent: name }), el("span", { className: "muted small", textContent: n ? `${n}` : g === "chicane" ? t("props.row.byHand") : t("props.none") })),
        el("span", { className: "roadside-acts" }, place, clear)
      );
    })
  );
  const r = $("rally-public");
  if (document.activeElement !== r) r.value = Math.min(d.config.max_spectators, +r.max);
  $("rally-public-v").textContent = d.config.max_spectators || t("props.none");
  $("rally-marshals").checked = !!d.config.marshals;
};
// put in by the builder at the install, not in the Stage IR: a change shows in 7 · Install as to install again
$("rally-marshals").onchange = (e) =>
  rally.set({ marshals: e.target.checked }, t(e.target.checked ? "props.did.marshals" : "props.did.noMarshals"));
$("rally-on").onchange = (e) => rally.set({ enabled: e.target.checked }, t(e.target.checked ? "props.did.on" : "props.did.off"));
$("rally-public").oninput = (e) => ($("rally-public-v").textContent = +e.target.value || t("props.none"));
// the spectators' number and places: theirs alone are placed again when the list is as changed here
rally.public = (change, what) => (rally.data.placed ? rally.place(["spectator"], what, change) : rally.set(change, what));
$("rally-public").onchange = (e) => {
  e.target.blur();
  rally.public({ max_spectators: +e.target.value }, +e.target.value ? t("props.did.spectators", { count: +e.target.value }) : t("props.did.noSpectators"));
};
$("rally-shuffle").onclick = () => rally.public({ seed: (rally.data.config.seed + 1) % 1000000 }, t("props.did.shuffled"));

// --- the map ---
const metresPerPixel = () => (156543.034 * Math.cos((map.getCenter().lat * Math.PI) / 180)) / 2 ** map.getZoom();
const RALLY_FAR = 16; // below this zoom they are dots
// as seen from above: at its size where that shows, at least a mark; its nose where it looks
rally.icon = function (o, picked) {
  const d = RALLY[o.kind];
  const far = map.getZoom() < RALLY_FAR;
  const px = 1 / metresPerPixel();
  let [w, l] = d.size.map((m) => m * px);
  const k = Math.max(1, (far ? 5 : o.kind === "spectator" ? 6 : 9) / Math.max(w, l));
  w = Math.max(w * k, 3);
  l = Math.max(l * k, 3);
  const nose = far || o.kind === "cone" || o.kind === "hay_bale" ? "" : "<i></i>";
  const arrow = !far && d.other ? `<u>${o.kind.endsWith("left") ? "◄" : "►"}</u>` : "";
  return L.divIcon({
    className: `rally-mk${RALLY_ROUND.includes(o.kind) ? " round" : ""}${picked ? " sel" : ""}`,
    iconSize: [20, 20],
    html: `<b style="transform:translate(-50%,-50%) rotate(${o.heading || 0}deg);width:${w.toFixed(1)}px;height:${l.toFixed(1)}px;background:${d.color}">${nose}</b>${arrow}`,
  });
};
rally.draw = function () {
  rally.layer.clearLayers();
  rally.handle = null;
  if (!rally.on() || !rally.here() || rally.label !== (state.stage || {}).label || !boxOn("rally")) return; // hidden: the legend's box
  rally.layer.addTo(terrain.layer);
  const box = map.getBounds().pad(0.3); // what the map shows: a long stage has hundreds
  rally.drawn = box;
  rally.data.objects.forEach((o, i) => {
    if (o.kind === "tape") {
      if (o.line.some((p) => box.contains([p[1], p[0]]))) rally.drawTape(o, i);
    } else if (box.contains([o.at[1], o.at[0]])) rally.drawPoint(o, i);
  });
};
rally.drawPoint = function (o, i) {
  const d = RALLY[o.kind];
  const mk = L.marker([o.at[1], o.at[0]], { draggable: true, icon: rally.icon(o, rally.hl === i), zIndexOffset: rally.hl === i ? 800 : 0, keyboard: false })
    .bindTooltip(`${d.name}<br><span class="muted">${t(d.other ? "props.map.pointArrows" : "props.map.point")}</span>`)
    .addTo(rally.layer);
  mk.on("dragstart", () => rally.handle && rally.layer.removeLayer(rally.handle));
  mk.on("dragend", () => {
    const p = mk.getLatLng();
    if (rally.hl === i) rally.popup.setLatLng(p);
    rally.change((a) => (a[i].at = [p.lng, p.lat]), t("props.did.moved", { name: d.name }));
  });
  mk.on("click", (e) => {
    if (rally.adding || terrain.adding) return;
    L.DomEvent.stop(e);
    rally.pick(i);
  });
  mk.on("contextmenu", (e) => {
    L.DomEvent.preventDefault(e.originalEvent);
    rally.remove(i);
  });
  if (rally.hl === i) rally.drawHandle(o, i, mk);
};
const rallyDot = (at, cls, title) =>
  L.marker(at, { draggable: true, zIndexOffset: 900, title, icon: L.divIcon({ className: `rally-turn ${cls}`, html: "<span></span>", iconSize: [14, 14] }) });
// the handle that turns the one picked, in front of it
rally.drawHandle = function (o, i, mk) {
  const at = map.latLngToLayerPoint([o.at[1], o.at[0]]);
  const h0 = ((o.heading || 0) * Math.PI) / 180;
  const reach = 26 + RALLY[o.kind].size[1] / 2 / metresPerPixel();
  const tip = map.layerPointToLatLng(at.add([Math.sin(h0) * reach, -Math.cos(h0) * reach]));
  const stem = L.polyline([[o.at[1], o.at[0]], tip], { color: "#ffd400", weight: 2, interactive: false });
  const knob = rallyDot(tip, "", t("props.map.turn"));
  const heading = () => {
    const b = map.latLngToLayerPoint(knob.getLatLng());
    return (Math.round((Math.atan2(b.x - at.x, at.y - b.y) * 180) / Math.PI) + 360) % 360;
  };
  knob.on("drag", () => {
    stem.setLatLngs([[o.at[1], o.at[0]], knob.getLatLng()]);
    mk.getElement().querySelector("b").style.transform = `translate(-50%,-50%) rotate(${heading()}deg)`;
  });
  knob.on("dragend", () => {
    const h = heading();
    rally.change((a) => (a[i].heading = h), t("props.did.turned", { name: RALLY[o.kind].name }));
    rally.card(i);
  });
  rally.handle = L.layerGroup([stem, knob]).addTo(rally.layer);
};
rally.metres = (pts) => pts.slice(1).reduce((a, p, i) => a + map.distance(pts[i], p), 0);
rally.drawTape = function (o, i) {
  const picked = rally.hl === i;
  const pts = o.line.map((p) => [p[1], p[0]]);
  if (picked) L.polyline(pts, { color: "#ffd400", weight: 14, opacity: 0.6, interactive: false }).addTo(rally.layer);
  L.polyline(pts, { color: "#fff", weight: 5, interactive: false }).addTo(rally.layer);
  L.polyline(pts, { color: "#d50000", weight: 5, dashArray: "7 7", lineCap: "butt", interactive: false }).addTo(rally.layer);
  const pl = L.polyline(pts, { color: "#000", weight: 16, opacity: 0 }) // not seen: what takes the mouse
    .bindTooltip(`${RALLY.tape.name} · ${Math.round(rally.metres(pts))} m<br><span class="muted">${t("props.map.tape")}</span>`, { sticky: true })
    .addTo(rally.layer);
  pl.on("click", (e) => {
    if (rally.adding || terrain.adding) return;
    L.DomEvent.stop(e);
    rally.pick(i);
  });
  pl.on("contextmenu", (e) => {
    L.DomEvent.preventDefault(e.originalEvent);
    rally.remove(i);
  });
  if (!picked) return;
  pts.forEach((p, k) => {
    const mk = rallyDot(p, "", t(pts.length > 2 ? "props.map.tapePoint" : "props.map.tapeEnd")).addTo(rally.layer);
    mk.on("dragend", () => {
      const q = mk.getLatLng();
      rally.change((a) => (a[i].line[k] = [q.lng, q.lat]), t("props.did.tapeMoved"));
    });
    mk.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      if (pts.length > 2) rally.change((a) => a[i].line.splice(k, 1), t("props.did.tapePointRemoved"));
    });
    if (!k) return;
    const mid = rallyDot([(p[0] + pts[k - 1][0]) / 2, (p[1] + pts[k - 1][1]) / 2], "faint", t("props.map.tapeBend")).addTo(rally.layer);
    mid.on("dragend", () => {
      const q = mid.getLatLng();
      rally.change((a) => a[i].line.splice(k, 0, [q.lng, q.lat]), t("props.did.tapeBent"));
    });
  });
};

// the one picked: its card, with its arrows, the way it looks, one more like it
rally.popup = L.popup({ closeButton: true, autoPan: false, minWidth: 220, offset: [0, -16], className: "ditch-popup" });
rally.pick = function (i) {
  if (rally.hl !== null && rally.hl !== i) map.closePopup(rally.popup);
  rally.hl = i;
  rally.draw();
  rally.card(i);
};
rally.card = function (i) {
  const o = rally.data.objects[i];
  const d = RALLY[o.kind];
  if (o.kind === "tape") return setStatus(t("props.status.tapePicked"));
  const turn = (h, what) => {
    rally.change((a) => (a[i].heading = h), what);
    rally.card(i);
  };
  const deg = el("input", { type: "number", min: 0, max: 359, step: 5, value: Math.round(o.heading || 0), title: t("props.card.heading.title") });
  deg.onchange = () => turn(((+deg.value % 360) + 360) % 360, t("props.did.turned", { name: d.name }));
  const cars = el("button", { textContent: t("props.card.faceCars"), title: t("props.card.faceCars.title") });
  cars.onclick = () => turn(rally.facing("", L.latLng(o.at[1], o.at[0])), t("props.did.facing", { name: d.name }));
  const rows = [el("div", { className: "row tight" }, t("props.card.looks"), " ", deg, "° ", cars)];
  if (d.other) {
    const arrows = el("div", { className: "row tight" }, t("props.card.arrows"), " ");
    for (const side of ["left", "right"]) {
      const kind = o.kind.replace(/left|right/, side);
      const b = el("button", { textContent: t(`props.card.${side}`), disabled: kind === o.kind, title: t(`props.card.${side}.title`) });
      b.onclick = () => {
        rally.change((a) => (a[i].kind = kind), RALLY[kind].name);
        rally.card(i);
      };
      arrows.append(b);
    }
    rows.unshift(arrows);
  }
  const more = el("button", { textContent: t("props.card.more"), title: t("props.card.more.title") });
  more.onclick = () => rally.startAdd(o.kind, o.heading);
  const del = el("button", { textContent: t("props.card.remove") });
  del.onclick = () => rally.remove(i);
  rows.push(el("div", { className: "row tight" }, more, del));
  rally.popup.setLatLng([o.at[1], o.at[0]]).setContent(el("div", {}, el("b", { textContent: d.name }), ...rows));
  if (!map.hasLayer(rally.popup)) rally.popup.openOn(map);
};
rally.unpick = function () {
  if (rally.hl === null) return;
  rally.hl = null;
  if (rally.here()) rally.draw();
};
map.on("popupclose", (e) => e.popup === rally.popup && rally.unpick());
map.on("click", () => !rally.adding && rally.unpick()); // beside everything: nothing picked
map.on("zoomend", () => rally.here() && rally.draw());
map.on("moveend", () => rally.here() && rally.drawn && !rally.drawn.contains(map.getBounds()) && rally.draw());

// the way one looks when put at a place: signs and the chicane at the cars, vehicles along the road, people at the
// road, a no-public sign away from it
rally.facing = function (kind, at) {
  const { i, side } = terrain.at(at);
  const L_ = terrain.view.line;
  const a = Math.max(i - 1, 0),
    b = Math.min(i + 1, L_.m.length - 1);
  const go = (Math.atan2((L_.lon[b] - L_.lon[a]) * Math.cos((at.lat * Math.PI) / 180), L_.lat[b] - L_.lat[a]) * 180) / Math.PI;
  const out = go + (side === "left" ? -90 : 90);
  const h = RALLY_CARS.includes(kind) ? go : kind === "spectator" ? out + 180 : kind === "no_public" ? out : go + 180;
  return (Math.round(h) + 720) % 360;
};

// --- adding: the kind stays picked, each click one more; Esc ends ---
rally.startAdd = function (kind, heading = null) {
  if (!rally.data || !rally.data.config || !terrain.view || !terrain.view.built) return setStatus(t("props.status.fetchFirst"));
  if (!rally.on()) return setStatus(t("props.status.turnOn"));
  if (rally.adding && rally.adding.kind === kind && heading === null) return terrain.cancelAdd();
  terrain.cancelAdd(true);
  map.closePopup(rally.popup);
  rally.unpick();
  rally.adding = kind === "tape" ? { kind, pts: [], rubber: null } : { kind, heading };
  terrain.addButtons().forEach((b) => b.classList.toggle("active", b.dataset.add === kind));
  map.getContainer().style.cursor = "crosshair";
  map.on("click", rally.addClick);
  map.on("mousemove", rally.addMove);
  setStatus(kind === "tape" ? t("props.status.addTape", { name: RALLY.tape.name }) : t("props.status.add", { name: RALLY[kind].name }));
};
rally.addClick = function (e) {
  const a = rally.adding;
  if (!a) return;
  const at = [e.latlng.lng, e.latlng.lat];
  const L_ = terrain.view.line;
  const { i } = terrain.at(e.latlng);
  if (map.distance(e.latlng, [L_.lat[i], L_.lon[i]]) > 190) return setStatus(t("props.status.tooFar"));
  if (a.kind !== "tape") {
    const o = { kind: a.kind, at, heading: a.heading === null ? rally.facing(a.kind, e.latlng) : a.heading };
    return rally.change((list) => list.push(o), t("props.did.added", { name: RALLY[a.kind].name }));
  }
  const last = a.pts[a.pts.length - 1];
  if (last && map.latLngToContainerPoint([last[1], last[0]]).distanceTo(map.latLngToContainerPoint(e.latlng)) < 10) return rally.finishTape();
  a.pts.push(at);
  rally.addMove(e);
  setStatus(a.pts.length < 2 ? t("props.status.tapeNext", { name: RALLY.tape.name }) : t("props.status.tapeLength", { name: RALLY.tape.name, metres: Math.round(rally.metres(a.pts.map((p) => [p[1], p[0]]))) }));
};
rally.addMove = function (e) {
  const a = rally.adding;
  if (!a || a.kind !== "tape" || !a.pts.length) return;
  const pts = [...a.pts.map((p) => [p[1], p[0]]), e.latlng];
  if (!a.rubber) a.rubber = L.polyline(pts, { color: "#d50000", weight: 4, dashArray: "7 7", interactive: false }).addTo(map);
  else a.rubber.setLatLngs(pts);
};
rally.finishTape = function () {
  const a = rally.adding;
  if (!a || a.kind !== "tape" || a.pts.length < 2) return;
  if (a.rubber) map.removeLayer(a.rubber);
  const line = a.pts;
  Object.assign(a, { pts: [], rubber: null });
  rally.change((list) => list.push({ kind: "tape", line }), t("props.did.tapeAdded"));
};
rally.cancelAdd = function (quiet) {
  const a = rally.adding;
  if (!a) return;
  if (a.rubber) map.removeLayer(a.rubber);
  rally.adding = null;
  map.off("click", rally.addClick);
  map.off("mousemove", rally.addMove);
  map.getContainer().style.cursor = "";
  terrain.addButtons().forEach((b) => b.classList.remove("active"));
  if (!quiet) setStatus(t("props.status.done", { name: RALLY[a.kind].name }));
};
addEventListener("keydown", (e) => {
  if (state.stepNo !== STEP.props || (e.target.closest && e.target.closest("input, textarea, select"))) return;
  if (e.key === "Enter" && rally.adding) rally.finishTape();
  if (e.key === "Delete" && rally.hl !== null) rally.remove(rally.hl);
});
// the language changed (Settings): the panel, the map's tooltips and the card of the one picked drawn again in it
onLanguage(() => {
  const o = state.stage;
  if (!o || !rally.data || rally.label !== o.label) return;
  rally.show(o);
  const picked = rally.hl !== null && rally.data.objects[rally.hl];
  if (picked && picked.kind !== "tape" && map.hasLayer(rally.popup)) rally.card(rally.hl);
});
