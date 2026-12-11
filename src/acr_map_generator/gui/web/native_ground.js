// Terrain: Ground look ([native_ground] in the stage file; native_terrain_texturing.py). The ground drawn in the game's
// own tiling textures instead of the aerial imagery: grass by default, dirt on banks, rock on the steepest faces, gravel
// on the verge, each a choice of the game's textures; their size, the slopes, how big the patches mixing a class's
// textures are and the seed that places them. Each change goes into the stage file at once; Install (7) uses it (the
// stage needs no new build). terrain.render calls nativeGround.render. Uses the globals of app.js and the files loaded after it (api, el, $, state, ...).
"use strict";

const nativeGround = { label: null, data: null };

// class -> [name, what it covers]
const NG_CLASSES = {
  grass: ["Grass", "Open ground: everything not taken by the others"],
  dirt: ["Banks", "Ground at least as steep as Dirt from"],
  rock: ["Steep faces", "Ground at least as steep as Rock from"],
  verge: ["Verge", "The strip beside the road the build makes (drives as hard gravel)"],
};

nativeGround.render = function (o) {
  if (!o) return;
  if (nativeGround.label !== o.label) {
    nativeGround.label = o.label;
    nativeGround.data = null;
    nativeGround.load(o);
  }
  nativeGround.draw();
};

nativeGround.load = async function (o) {
  try {
    const d = await api("native_ground", o.label);
    if (nativeGround.label !== o.label) return;
    nativeGround.data = d;
  } catch (e) {
    if (nativeGround.label === o.label) $("terrain-ground").replaceChildren(el("div", { className: "warning small", textContent: e.message }));
    return;
  }
  nativeGround.draw();
};

nativeGround.set = async function (change) {
  const o = state.stage;
  if (!o) return;
  try {
    const d = await api("set_native_ground", o.label, change);
    terrain.markUnsaved(o);
    if (nativeGround.label === o.label) nativeGround.data = d;
    setStatus(`${shown(o)}: ground look · Save (Ctrl+S) keeps it; Install (7) uses it (no new build needed)`);
  } catch (e) {
    reportError(e.message);
  }
  nativeGround.draw();
};

// a range with its value shown beside it
function ngRange(key, label, title, min, max, step, value, unit) {
  const out = el("output", { textContent: `${value}${unit}` });
  const i = el("input", { type: "range", min, max, step, value, title });
  i.oninput = () => (out.textContent = `${i.value}${unit}`);
  i.onchange = () => nativeGround.set({ [key]: Number(i.value) });
  return el("div", { className: "row tight", title }, el("span", { className: "adv-label", textContent: label }), i, out);
}

nativeGround.draw = function () {
  const box = $("terrain-ground");
  const d = nativeGround.data;
  if (!d) {
    box.replaceChildren(el("div", { className: "muted small", textContent: "reading the stage…" }));
    return;
  }
  const c = d.config;
  const on = el("input", { type: "checkbox", checked: !!c.enabled, disabled: !d.file });
  on.onchange = () => nativeGround.set({ enabled: on.checked });
  const head = el(
    "div",
    {
      className: "row tight",
      title:
        "The ground in the game's own tiling textures (grass, dirt on banks, rock on steep faces, gravel on the verge) instead of the aerial photo stretched over it. Only the look: the heights and what the car drives on stay the same",
    },
    el("label", {}, on, " The game's own textures (not the aerial photo)")
  );
  const rows = [head];
  if (!d.file) rows.push(el("p", { className: "muted small", textContent: "No stage file yet: fetch the stage first (1 · Route)." }));
  if (c.enabled) {
    for (const [cls, [name, title]] of Object.entries(NG_CLASSES)) {
      const sel = el("select", { title });
      for (const [value, text] of Object.entries(d.choices[cls])) sel.append(el("option", { value, textContent: text }));
      sel.value = c[cls];
      sel.onchange = () => nativeGround.set({ [cls]: sel.value });
      rows.push(el("label", { className: "field", title }, name, sel));
    }
    const size = el("select", { title: "How big the textures are drawn: larger repeats less often" });
    for (const s of d.tile_scales) size.append(el("option", { value: s, textContent: s === 1 ? "× 1 (as the game's)" : `× ${s}` }));
    if (!d.tile_scales.includes(c.tile_scale)) size.append(el("option", { value: c.tile_scale, textContent: `× ${c.tile_scale}` }));
    size.value = c.tile_scale;
    size.onchange = () => nativeGround.set({ tile_scale: Number(size.value) });
    rows.push(el("label", { className: "field" }, "Texture size", size));
    // rock must be steeper than dirt (the stage file refuses it otherwise): each stops a degree short of the other
    const [dLo, dHi] = d.ranges.dirt_slope_deg, [rLo, rHi] = d.ranges.rock_slope_deg;
    rows.push(ngRange("dirt_slope_deg", "Dirt from", "Ground at least this steep (degrees from level) is drawn as dirt", dLo, Math.min(dHi, c.rock_slope_deg - 1), 1, c.dirt_slope_deg, "°"));
    rows.push(ngRange("rock_slope_deg", "Rock from", "Ground at least this steep is drawn as rock (steeper than Dirt from)", Math.max(rLo, c.dirt_slope_deg + 1), rHi, 1, c.rock_slope_deg, "°"));
    rows.push(ngRange("patch_m", "Patch size", "A class's textures (e.g. two grasses) are mixed in patches about this wide", ...d.ranges.patch_m, 5, c.patch_m, " m"));
    const seed = el("input", { type: "number", min: 0, max: 999999, step: 1, value: c.seed, title: "Which texture goes where: another number, other patches" });
    seed.onchange = () => seed.checkValidity() && nativeGround.set({ seed: Number(seed.value) });
    const shuffle = el("button", { type: "button", textContent: "Shuffle", title: "Another seed: the patches elsewhere" });
    shuffle.onclick = () => nativeGround.set({ seed: Math.floor(Math.random() * 1000000) });
    rows.push(el("div", { className: "row tight" }, el("span", { className: "adv-label", textContent: "Seed" }), seed, shuffle));
    const defaults = el("button", { type: "button", textContent: "Defaults", title: "Every ground look setting back to its default (still on)" });
    defaults.onclick = () => nativeGround.set(Object.fromEntries(Object.keys(d.defaults).filter((k) => k !== "enabled").map((k) => [k, null])));
    rows.push(el("div", { className: "row tight" }, defaults));
    rows.push(el("p", { className: "muted small", textContent: "Install (7) uses it: install the stage again to see it in the game." }));
  }
  box.replaceChildren(...rows);
};
