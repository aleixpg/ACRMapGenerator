// Terrain: Rocky slopes ([rock_slopes] in the stage file; core/rock_slopes.py, process/rock_slopes.py). Which of the
// steep slopes beside the road are rock: how steep and how high a face has to be, and the seed that picks among them,
// seen on the map as the view "Rock" (the switch over it: builds/rock_slopes.py). Each change goes into the
// stage's Terrain draft (the stage file on Save) and the view is made again. Only the map so far: the build does not
// use it. terrain.render calls rockSlopes.render, the view's fillLidar rockSlopes.shown. Uses the globals of app.js
// and the files loaded after it (api, el, $, state, terrain, viewCache, ...).
"use strict";

const rockSlopes = { label: null, data: null, view: null, asked: 0 };
const ROCK_COLOURS = { rock: "rgb(224,72,40)", steep: "rgb(64,120,255)" }; // builds/rock_slopes.py's

rockSlopes.on = () => terrain.show === "rock" && terrain.canShow("rock");

rockSlopes.render = function (o) {
  if (!o) return;
  if (rockSlopes.label !== o.label) {
    Object.assign(rockSlopes, { label: o.label, data: null, view: null });
    rockSlopes.load(o);
  }
  rockSlopes.draw();
};

rockSlopes.load = async function (o) {
  try {
    const d = await api("rock_slopes", o.label);
    if (rockSlopes.label !== o.label) return;
    rockSlopes.data = d;
  } catch (e) {
    if (rockSlopes.label === o.label) $("terrain-rock").replaceChildren(el("div", { className: "warning small", textContent: e.message }));
    return;
  }
  rockSlopes.draw();
};

rockSlopes.set = async function (change) {
  const o = state.stage;
  if (!o) return;
  const asked = ++rockSlopes.asked;
  try {
    const d = await api("set_rock_slopes", o.label, change);
    terrain.markUnsaved(o);
    if (rockSlopes.label === o.label) rockSlopes.data = d;
  } catch (e) {
    reportError(e.message);
    rockSlopes.draw(); // the control back to what the stage has
    return;
  }
  rockSlopes.draw();
  delete viewCache.got[`rock_slopes_view|${o.label}`];
  if (rockSlopes.on()) {
    // the new pictures asked for before the old ones go, so the map does not flash; the last change's only
    try {
      setStatus(`${shown(o)}: finding the rocky slopes…`);
      const v = await api("rock_slopes_view", o.label);
      if (asked !== rockSlopes.asked) return;
      viewCache.got[`rock_slopes_view|${o.label}`] = v;
      if (state.stage === o && rockSlopes.on()) fillLidar("rock");
    } catch (e) {
      if (asked === rockSlopes.asked) reportError(e.message);
      return;
    }
  }
  setStatus(`${shown(o)}: rocky slopes · Save (Ctrl+S) keeps it`);
};

// the view is on the map: its figures in the panel and the legend
rockSlopes.shown = function (o, v) {
  if (rockSlopes.label !== o.label) return;
  rockSlopes.view = v;
  terrain.legend();
  rockSlopes.draw();
};

const rockHa = (m2) => `${(m2 / 10000).toFixed(m2 < 100000 ? 2 : 1)} ha`;

// its rows in the map's legend (terrain.legend)
rockSlopes.legend = function () {
  const v = rockSlopes.view;
  if (!rockSlopes.on() || !v || !v.exists) return [];
  return [
    legendRow(ROCK_COLOURS.rock, `rock: ${rockHa(v.rock_m2)}`),
    legendRow(ROCK_COLOURS.steep, `steep, not rock: ${rockHa(v.steep_m2 - v.rock_m2)}`),
    el("div", { className: "muted", textContent: `within ${v.near_m} m of the road` }),
  ];
};

rockSlopes.draw = function () {
  const box = $("terrain-rock");
  const d = rockSlopes.data;
  if (!d) {
    box.replaceChildren(el("div", { className: "muted small", textContent: "reading the stage…" }));
    return;
  }
  const c = d.config;
  if (!d.file) {
    box.replaceChildren(el("p", { className: "muted small", textContent: "No stage file yet: fetch the stage first (1 · Route)." }));
    return;
  }
  const range = (key, label, title, min, max, step, unit) => {
    const out = el("output", { textContent: `${c[key]}${unit}` });
    const i = el("input", { type: "range", min, max, step, value: c[key], title });
    i.oninput = () => (out.textContent = `${i.value}${unit}`);
    i.onchange = () => rockSlopes.set({ [key]: Number(i.value) });
    return el("div", { className: "row tight", title }, el("span", { className: "adv-label", textContent: label }), i, out);
  };
  const can = terrain.canShow("rock");
  const show = el("input", { type: "checkbox", checked: rockSlopes.on(), disabled: !can });
  show.onchange = () => terrain.setShow(show.checked ? "rock" : "");
  const [sLo, sHi] = d.ranges.min_slope_deg;
  // half the faces at a height above the one none is under (the stage file refuses it otherwise)
  const rows = [
    el("div", { className: "row tight", title: "Draw them on the map (the view Rock, over it)" }, el("label", {}, show, ` Show on the map${can ? "" : " (Build first)"}`)),
    range("min_slope_deg", "Steeper than", "Ground at least this steep (degrees from level) can be rock", sLo, sHi, 1, "°"),
    range("min_height_m", "No rock under", "A slope lower than this, from its foot to its top, has no rock", d.ranges.min_height_m[0], Math.min(d.ranges.min_height_m[1], c.half_height_m - 0.5), 0.5, " m"),
    range("half_height_m", "Half rock at", "Half of the slopes this high are rock: fewer of the lower ones, nearly all of the much higher ones. Lower: more rock", Math.max(d.ranges.half_height_m[0], c.min_height_m + 0.5), 20, 0.5, " m"),
  ];
  const seed = el("input", { type: "number", min: d.ranges.seed[0], max: d.ranges.seed[1], step: 1, value: c.seed, title: "Which slopes are rock: another number, others" });
  seed.onchange = () => seed.checkValidity() && rockSlopes.set({ seed: Number(seed.value) });
  const shuffle = el("button", { type: "button", textContent: "Shuffle", title: "Another seed: other slopes" });
  shuffle.onclick = () => rockSlopes.set({ seed: Math.floor(Math.random() * 1000000) });
  const defaults = el("button", { type: "button", textContent: "Defaults", title: "Every rocky slopes setting back to its default" });
  defaults.onclick = () => rockSlopes.set(Object.fromEntries(Object.keys(d.defaults).map((k) => [k, null])));
  rows.push(el("div", { className: "row tight" }, el("span", { className: "adv-label", textContent: "Seed" }), seed, shuffle, defaults));
  rows.push(el("p", { className: "muted small", textContent: "Only on the map for now: the build does not use it yet." }));
  box.replaceChildren(...rows);
};
