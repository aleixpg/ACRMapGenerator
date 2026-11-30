// Step 3: the co-driver's calls on the map. Computed from the line the build uses (as the Stage IR export does), with
// the stage file's edits ([[pacenotes.edits]]): a click on a call changes its grade, direction or "don't cut", or
// removes it; a click on the road where a call is missing adds one. Each change is saved at once beside the stage file
// (stages/<id>.pacenotes.json);
// Update (step 2) puts them in the game.

const notes = {
  layer: L.layerGroup(),
  view: null, // pacenote_view() of the selected stage
  saved: [], // the Route step's overlays, hidden while this step shows
  undo: [], // edit lists before each change (Ctrl+Z)
};

const SEV_COLORS = { 1: "#d32f2f", 2: "#f4511e", 3: "#fb8c00", 4: "#fdd835", 5: "#9ccc65", 6: "#43a047", hairpin: "#8e24aa", square: "#5e35b1" };
const SEV_ORDER = ["6", "5", "4", "3", "2", "1", "square", "hairpin"];
const sevLabel = (s) => ({ hairpin: "HP", square: "SQ" })[s] || s;
const callText = (c) =>
  c.kind === "corner"
    ? `${c.direction === "left" ? "L" : "R"}${sevLabel(c.severity)}${c.modifiers && c.modifiers.includes("dont_cut") ? " don't cut" : ""}${(c.extras || []).map((w) => " " + w).join("")}`
    : c.kind === "distance"
      ? `→ ${c.distance_call_m} m`
      : "finish";

notes.enter = function () {
  for (const id of ["tools-view", "tools-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "none";
  }
  $("route-views").hidden = true;
  state.routeStale = true;
  const step1 = [layers.route, layers.marks, layers.osm, layers.drawn, layers.side, ...Object.values(lidarLayers), highlight, lineLayer, measure.layer];
  notes.saved = step1.filter((g) => map.hasLayer(g));
  notes.saved.forEach((g) => map.removeLayer(g));
  notes.layer.addTo(map);
  for (const id of ["stage-box", "location-edit", "toml-panel"]) $(id).hidden = true;
  $("legend").hidden = true;
  $("notes-box").hidden = false;
  map.invalidateSize();
  if (state.stage) notes.select(state.stage, true);
  else notes.none();
};

notes.leave = function () {
  for (const id of ["tools-view", "tools-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "";
  }
  map.closePopup();
  map.removeLayer(notes.layer);
  notes.saved.forEach((g) => g.addTo(map));
  notes.saved = [];
  $("notes-box").hidden = true;
  $("legend").hidden = true;
  $("route-views").hidden = false;
};

notes.none = function () {
  notes.layer.clearLayers();
  $("notes-title").textContent = "Pacenotes";
  $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: "Pick a stage in the list or on the map." }));
  $("notes-list").replaceChildren();
};

notes.select = async function (o, keepView = false) {
  state.stage = o;
  markSelected();
  $("notes-title").textContent = shown(o);
  $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: "computing the calls…" }));
  let v;
  try {
    v = await api("pacenote_view", o.label);
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (state.stage !== o || state.stepNo !== 3) return;
  notes.view = v;
  notes.draw();
  notes.versions();
  if (!keepView && v.line && v.line.length) map.fitBounds(L.latLngBounds(v.line.map(ll)).pad(0.08));
};

// named versions of the edits (stages/<id>.pacenotes.<name>.json): kept aside, one put in use with Load
notes.versions = async function () {
  const o = state.stage;
  if (!o) return;
  let r;
  try {
    r = await api("pacenote_versions", o.label);
  } catch (e) {
    return reportError(e.message);
  }
  if (state.stage !== o) return;
  const based = notes.view && notes.view.based_on;
  $("notes-version").replaceChildren(
    el("option", { value: "", textContent: r.versions.length ? "versions…" : "no versions yet" }),
    ...r.versions.map((x) => el("option", { value: x.name, textContent: `${x.name} (${x.edits ?? "?"} edits)`, selected: x.name === based }))
  );
  notes.showSaved();
};
// the version in use and whether there are changes not saved (they sit in a temporary file)
notes.showSaved = function () {
  const v = notes.view || {};
  const b = v.based_on;
  $("notes-based").textContent = `${b ? `version: ${b}` : "no version saved yet"}${v.unsaved ? " · changes not saved" : b ? " · saved" : ""}`;
  $("notes-based").classList.toggle("warn", !!v.unsaved);
  $("notes-save").disabled = !v.unsaved;
  $("notes-save").title = b ? `Save the changes as "${b}" (the build uses them)` : "Save the changes under a name (the build uses them)";
  $("notes-revert").disabled = !v.unsaved;
};
// Save / Save as: the edits shown become the named version, the one the build uses
notes.saveAs = async function (name) {
  const o = state.stage;
  if (!o || !notes.view || !name) return;
  try {
    const v = await api("save_pacenote_version", o.label, name);
    if (state.stage !== o) return;
    notes.view = v;
    notes.draw();
    setStatus(`${shown(o)}: pace notes saved as "${name}" (stages/${o.stage_id}.pacenotes.${name}.json) · Update (step 2) puts them in the game`);
    notes.versions();
    refreshStates();
  } catch (e) {
    reportError(e.message);
  }
};
const askVersionName = (dflt) => (prompt("Name of the version (letters, digits, _ and -):", dflt || "") || "").trim();
window.addEventListener("pywebviewready", () => {
  $("notes-save").onclick = () => {
    if (!notes.view) return;
    notes.saveAs(notes.view.based_on || askVersionName(""));
  };
  $("notes-save-as").onclick = () => {
    if (!notes.view) return;
    notes.saveAs(askVersionName(notes.view.based_on));
  };
  $("notes-revert").onclick = async () => {
    const o = state.stage;
    if (!o || !notes.view || !notes.view.unsaved) return;
    if (!confirm("Drop the changes not saved? (Ctrl+Z brings them back)")) return;
    notes.undo.push(notes.plain(notes.view.edits));
    try {
      notes.view = await api("discard_pacenote_draft", o.label);
      notes.draw();
      notes.showSaved();
      setStatus(`${shown(o)}: pace notes as saved`);
    } catch (e) {
      notes.undo.pop();
      reportError(e.message);
    }
  };
  $("notes-load").onclick = async () => {
    const o = state.stage,
      name = $("notes-version").value;
    if (!o || !name || !notes.view) return;
    if (notes.view.unsaved && !confirm(`Load "${name}"? The changes not saved are replaced (Ctrl+Z brings them back).`)) return;
    notes.undo.push(notes.plain(notes.view.edits));
    try {
      notes.view = await api("load_pacenote_version", o.label, name);
      notes.draw();
      notes.versions();
      setStatus(`${shown(o)}: pace notes "${name}" in use · Update (step 2) puts them in the game`);
      refreshStates();
    } catch (e) {
      notes.undo.pop();
      reportError(e.message);
    }
  };
});

notes.draw = function () {
  const v = notes.view;
  notes.layer.clearLayers();
  if (!v || !v.built) {
    $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: "Not built yet: build it in step 2 first (the calls come from its line)." }));
    $("notes-list").replaceChildren();
    $("legend").hidden = true;
    return;
  }
  if (v.error) {
    $("notes-meta").replaceChildren(el("div", { className: "error", textContent: v.error }));
    return;
  }
  // the line the build uses: a click on it adds a call there
  L.polyline(v.line.map(ll), { color: "#1d2228", weight: 9, opacity: 0.55, interactive: false }).addTo(notes.layer);
  const road = L.polyline(v.line.map(ll), { color: "#cfd8dc", weight: 5, opacity: 0.9 }).bindTooltip("click to add a call here", { sticky: true }).addTo(notes.layer);
  road.on("click", (e) => {
    L.DomEvent.stop(e);
    notes.addPopup(notes.snap(e.latlng));
  });
  for (const [p, t] of [[v.start, "S"], [v.finish, "F"]]) {
    L.marker(ll(p), { icon: L.divIcon({ className: "note-tf", html: t, iconSize: [18, 18] }), interactive: false }).addTo(notes.layer);
  }
  const corners = v.calls.filter((c) => c.kind === "corner");
  for (const c of corners) {
    const color = SEV_COLORS[c.severity] || "#90a4ae";
    L.polyline(c.coords.map(ll), { color: "#1d2228", weight: 11, opacity: 0.8, interactive: false }).addTo(notes.layer);
    const seg = L.polyline(c.coords.map(ll), { color, weight: 7, opacity: 1 }).addTo(notes.layer);
    const short = `${c.direction === "left" ? "L" : "R"}${sevLabel(c.severity)}${c.modifiers && c.modifiers.includes("dont_cut") ? "!" : ""}${c.extras && c.extras.length ? "+" : ""}`;
    const mark = L.marker(ll(c.mid), {
      draggable: true,
      icon: L.divIcon({ className: `note-label${c.edited ? " edited" : ""}`, html: short, iconSize: null }),
    }).addTo(notes.layer);
    mark.on("dragend", () => notes.move(c, notes.snap(mark.getLatLng())));
    for (const x of [seg, mark]) {
      x.bindTooltip(`call ${c.call}${c.subcall > 1 ? "." + c.subcall : ""}: ${callText(c)} · ${c.angle}°${c.edited ? " · changed by hand" : ""} · drag the label to move it`, { sticky: true });
      x.on("click", (e) => {
        L.DomEvent.stop(e);
        notes.editPopup(c);
      });
    }
  }
  // the surface tags where each surface starts (a legend checkbox shows or hides them, and the list's surface rows)
  const showSurf = view.noteSurfaces !== false;
  notes.surfLayer = L.layerGroup();
  for (const r of v.surfaces || []) {
    mapBadge({ lat: r.at[1], lon: r.at[0], surface: r.surface }, null, { title: `${r.surface} from here (${km(r.from_m / 1000)})` }).addTo(notes.surfLayer);
  }
  if (showSurf) notes.surfLayer.addTo(notes.layer);
  // removed calls stay visible where they were, to bring back
  for (const ed of v.edits.filter((e) => e.delete)) {
    L.marker(ll(ed.at), { icon: L.divIcon({ className: "note-label removed", html: "✕", iconSize: null }) })
      .bindTooltip("a call removed by hand: click to bring it back", { sticky: true })
      .on("click", () => notes.setEdits(v.edits.filter((x) => x.index !== ed.index)))
      .addTo(notes.layer);
  }
  // the list, call by call in driving order
  const byCall = new Map();
  for (const c of v.calls) byCall.set(c.call, [...(byCall.get(c.call) || []), c]);
  $("notes-meta").replaceChildren(
    el("div", { className: "muted", textContent: `${corners.length} corners in ${byCall.size} calls · ${v.edits.length} changed by hand` }),
    el("div", { className: "muted", textContent: "Click a call to change it, the road to add one. Saved at once beside the stage file (.pacenotes.json); Update (step 2) puts them in the game." })
  );
  const surfRows = [...(v.surfaces || [])];
  const rows = [];
  for (const [n, cs] of byCall.entries()) {
    const at = cs[0].at_m ?? 0;
    while (showSurf && surfRows.length && surfRows[0].from_m <= at) {
      const r = surfRows.shift();
      const li = el("li", { className: "surface-row" }, el("span", { className: "n" }), treeBadge({ surface: r.surface }), el("span", { textContent: ` ${r.surface} from here` }));
      li.onclick = () => map.setView(ll(r.at), Math.max(map.getZoom(), 16));
      rows.push(li);
    }
    rows.push([n, cs]);
  }
  $("notes-list").replaceChildren(
    ...rows.map((row) => {
      if (!Array.isArray(row)) return row;
      const [n, cs] = row;
      const first = cs.find((c) => c.kind === "corner");
      const li = el(
        "li",
        { className: cs.some((c) => c.edited) ? "edited" : "" },
        el("span", { className: "n", textContent: n }),
        el("span", { textContent: cs.map(callText).join(" · ") })
      );
      li.onclick = () => {
        if (!first) return map.setView(ll(cs[0].read), Math.max(map.getZoom(), 16));
        map.setView(ll(first.mid), Math.max(map.getZoom(), 17));
        notes.editPopup(first);
      };
      return li;
    })
  );
  const sw = (color, text) => el("div", {}, el("span", { className: "swatch", style: `background:${color}` }), el("span", { textContent: text }));
  const surfBox = el("input", { type: "checkbox", id: "legend-note-surfaces", checked: showSurf });
  surfBox.onchange = () => {
    view.noteSurfaces = surfBox.checked;
    saveView();
    notes.draw(); // the map's tags and the list's surface rows
  };
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Pacenotes" }),
    ...SEV_ORDER.map((s) => sw(SEV_COLORS[s], { hairpin: "hairpin", square: "square" }[s] || s)),
    el("div", { className: "muted", textContent: "dashed label: changed by hand · ✕: removed · ! don't cut" }),
    el("div", { className: "legend-sep" }),
    el("label", { className: "legend-toggle", title: "Show or hide where each surface starts, on the map and in the list" }, surfBox, el("span", { className: "tbadge surface", textContent: "GH" }), el("span", { textContent: "surfaces" }))
  );
  $("legend").hidden = false;
};

// the nearest point of the line the build uses
notes.snap = function (latlng) {
  const at = map.latLngToLayerPoint(latlng);
  const pts = notes.view.line.map((c) => map.latLngToLayerPoint(ll(c)));
  let best = null,
    bd = Infinity;
  for (let k = 1; k < pts.length; k++) {
    const q = L.LineUtil.closestPointOnSegment(at, pts[k - 1], pts[k]);
    const d = q.distanceTo(at);
    if (d < bd) [bd, best] = [d, q];
  }
  return best ? map.layerPointToLatLng(best) : latlng;
};

// the stage file's edits as the stage file takes them (no index)
notes.plain = (eds) => eds.map(({ index, ...e }) => e);

notes.setEdits = async function (edits) {
  const o = state.stage;
  if (!o || !notes.view) return;
  notes.undo.push(notes.plain(notes.view.edits));
  try {
    const v = await api("set_pacenote_edits", o.label, notes.plain(edits));
    if (state.stage !== o) return;
    notes.view = v;
    notes.draw();
    notes.showSaved();
    if (state.stepNo === 3) setStatus(`${shown(o)}: pace notes changed · not saved yet (Save keeps them)`);
    refreshStates();
  } catch (e) {
    notes.undo.pop();
    reportError(e.message);
  }
};

notes.undoLast = async function () {
  const prev = notes.undo.pop();
  if (!prev || !state.stage) return;
  try {
    notes.view = await api("set_pacenote_edits", state.stage.label, prev);
    notes.draw();
    notes.showSaved();
    setStatus(`${shown(state.stage)}: pace notes as they were`);
  } catch (e) {
    reportError(e.message);
  }
};

function sevSelect(value) {
  const s = el("select", { title: "Grade" });
  for (const v of SEV_ORDER) s.append(el("option", { value: v, textContent: { hairpin: "hairpin", square: "square" }[v] || v, selected: v === value }));
  return s;
}
function dirSelect(value) {
  const s = el("select", { title: "Direction" });
  for (const v of ["left", "right"]) s.append(el("option", { value: v, textContent: v, selected: v === value }));
  return s;
}

notes.editPopup = function (c) {
  const v = notes.view;
  const mine = c.edit_index != null ? v.edits.find((e) => e.index === c.edit_index) : null;
  const sev = sevSelect(c.severity),
    dir = dirSelect(c.direction);
  const cut = el("input", { type: "checkbox", checked: !!(c.modifiers && c.modifiers.includes("dont_cut")) });
  const change = (patch) => {
    const ed = mine ? { ...mine, ...patch } : { at: c.mid, ...patch };
    const rest = v.edits.filter((e) => !mine || e.index !== mine.index);
    map.closePopup();
    notes.setEdits([...rest, ed]);
  };
  sev.onchange = () => change({ severity: sev.value });
  dir.onchange = () => change({ direction: dir.value });
  cut.onchange = () => change({ dont_cut: cut.checked });
  const words = wordsPicker([...(c.extras || [])], (extras) => change({ extras }));
  const remove = el("button", { className: "danger", textContent: c.added ? "Remove this call" : "Remove the call" });
  remove.onclick = () => {
    map.closePopup();
    if (c.added) notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
    else change({ delete: true });
  };
  const back = el("button", { textContent: "Back to automatic", title: "Forget the changes to this call" });
  back.onclick = () => {
    map.closePopup();
    notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
  };
  const box = el(
    "div",
    { className: "note-popup" },
    el("div", { className: "muted", textContent: `call ${c.call}${c.subcall > 1 ? "." + c.subcall : ""} · turns ${c.angle}°${c.min_radius_m ? `, radius ${c.min_radius_m} m` : ""}${c.added ? " · added by hand" : c.edited ? " · changed by hand" : ""}` }),
    el("div", { className: "row" }, dir, sev, el("label", {}, cut, " don't cut")),
    words,
    el("div", { className: "row" }, remove, mine && !c.added ? back : "")
  );
  L.DomEvent.disableClickPropagation(box);
  L.popup({ closeButton: true }).setLatLng(ll(c.mid)).setContent(box).openOn(map);
};

// a call moved along the road: an added one just moves; a found one is removed where it was and added where it is
// dropped, with its grade, direction and words
notes.move = function (c, latlng) {
  const v = notes.view;
  const mine = c.edit_index != null ? v.edits.find((e) => e.index === c.edit_index) : null;
  const at = [latlng.lng, latlng.lat];
  if (c.added && mine) return notes.setEdits(v.edits.map((e) => (e.index === mine.index ? { ...e, at } : e)));
  const rest = v.edits.filter((e) => !mine || e.index !== mine.index);
  const moved = { at, add: true, severity: c.severity, direction: c.direction };
  if (c.modifiers && c.modifiers.includes("dont_cut")) moved.dont_cut = true;
  if (c.extras && c.extras.length) moved.extras = [...c.extras];
  notes.setEdits([...rest, { at: c.mid, delete: true }, moved]); // the removal first: it goes to the found corner
};

// the game's words to add after a corner: a choice by category, the chosen ones as chips (x removes)
function wordsPicker(chosen, onChange) {
  const words = (notes.view && notes.view.words) || {};
  const chips = el("div", { className: "note-words" });
  const draw = () =>
    chips.replaceChildren(
      ...chosen.map((w, i) => {
        const x = el("button", { className: "chip", textContent: `${w} ×`, title: "Remove this word" });
        x.onclick = () => onChange(chosen.filter((_, j) => j !== i));
        return x;
      })
    );
  draw();
  const pick = el("select", { title: "Add a word of the co-driver after the corner" }, el("option", { value: "", textContent: "add a word…" }));
  for (const [cat, ws] of Object.entries(words)) {
    const g = el("optgroup", { label: cat });
    for (const w of ws) g.append(el("option", { value: w, textContent: w }));
    pick.append(g);
  }
  pick.onchange = () => pick.value && onChange([...chosen, pick.value]);
  return el("div", { className: "note-words-box" }, chips, pick);
}

notes.addPopup = async function (latlng) {
  // the road's bend there sets the direction and the grade (they can be changed)
  let g = {};
  try {
    g = await api("pacenote_guess", state.stage.label, [latlng.lng, latlng.lat]);
  } catch (_) {}
  const sev = sevSelect(g.severity || "4"),
    dir = dirSelect(g.direction || "left");
  const add = el("button", { className: "primary", textContent: "Add the call" });
  add.onclick = () => {
    map.closePopup();
    notes.setEdits([...notes.view.edits, { at: [latlng.lng, latlng.lat], add: true, severity: sev.value, direction: dir.value }]);
  };
  const box = el(
    "div",
    { className: "note-popup" },
    el("div", { className: "muted", textContent: `A call here, where none was found (its corner: 10 m either side)${g.direction ? ` · the road turns ${g.angle}° ${g.direction} here, radius ${g.min_radius_m} m` : ""}` }),
    el("div", { className: "row" }, dir, sev, add)
  );
  L.DomEvent.disableClickPropagation(box);
  L.popup({ closeButton: true }).setLatLng(latlng).setContent(box).openOn(map);
};
