// The location's logo in the game's menu (logo_style.py): 7 · Menu picks the style of the generated rally plate, each
// style shown with the location's name as the builder draws it (logo_previews, PowerShell). An image of the user's
// own, kept as the project's logo.png once saved (choose_own_logo, into 7 · Menu's draft), is used instead: put in the plate of the style (with or without
// the ACRMG band) or fitted as it is (set_logo_frame). Its tile ends the list (a dashed plate to choose one) and the
// preview shows it as the builder draws it (own_logo_preview). It can be kept, with its style and options, as one of
// "my templates" (save_logo_template), listed after the styles in every project and used with a click.
"use strict";

const logo = {
  previews: null, // {name, previews: style -> data URL} for the name they were drawn with
  loading: false,
  error: "",
  own: null, // {key, preview}: the own logo's preview and what it was drawn from (info.own_key)
  ownLoading: false,
  layers: null, // {key, image, frame, band, mask (alpha), box}: what the plate is drawn from while the image is moved
  layersLoading: false,
  view: null, // {zoom, x, y} being moved, until saved (the project file's otherwise)
  saveTimer: 0,
  templates: null, // [{id, name, style, preview, ...frame options}]: "my templates", the app's, not the project's
  templatesLoading: false,
  plates: null, // {key: name|plates_key, round, wide}: the car's rally plates as the builder draws them
  platesLoading: false,
  // an own image of the door's wide banner ("plate", logo_style.PARTS), apart from the logo's
  partLayers: {}, // part -> {key, image, ...}: as layers
  partLoading: {},
  partViews: {}, // part -> {zoom, x, y, ...} being moved, until saved
  partTimers: {},
  wheelKey: null, // the editor that takes the wheel ("view" or a part), once clicked
};

// the editor clicked last (logoEditor's vk), which keeps the wheel when it is drawn again; a click elsewhere drops it
document.addEventListener(
  "pointerdown",
  (e) => {
    if (!(e.target instanceof Element && e.target.closest("canvas.logo-edit"))) logo.wheelKey = null;
  },
  true
);

function logoInfo() {
  return state.file && state.file.logo;
}

logo.render = function () {
  const box = $("menu-logo");
  const info = logoInfo();
  box.hidden = !info;
  if (!info) return;
  const name = state.file.location ? (state.file.location.name || "").split(",")[0].trim().toUpperCase() : "";
  const have = logo.previews && logo.previews.name === name ? logo.previews.previews : null;
  if (!have && !logo.loading && !logo.error && state.stepNo === STEP.menu) logo.load(); // PowerShell: only when shown
  const ownPic = info.own && logo.own && logo.own.key === info.own_key ? logo.own.preview : null;
  const framed = !!info.own_used && info.frame; // an own image in use, put in the plate of its frame style
  const layersKey = info.own ? `${info.own_key.split("|")[0]}|${info.frame_style}|${name}` : "";
  const layers = framed && logo.layers && logo.layers.key === layersKey ? logo.layers : null;
  if (framed && !layers && !logo.layersLoading && state.stepNo === STEP.menu) logo.loadLayers();
  if (info.own && !ownPic && !logo.ownLoading && !logo.error && state.stepNo === STEP.menu) logo.loadOwn();
  const label = (key) => t(`menu.logo.style.${key}`);
  const pic = (key, cls) =>
    have && have[key] ? el("img", { src: have[key], alt: label(key), className: cls || "" }) : el("span", { className: "muted small", textContent: logo.loading ? t("menu.logo.drawing") : "" });
  const notes = [];
  if (info.own && info.own_where === "local") notes.push(el("p", { className: "notice small", textContent: t("menu.logo.ownLocal", { file: info.own }) }));
  if (info.error) notes.push(el("p", { className: "error small", textContent: t("menu.logo.error", { error: info.error }) }));
  if (logo.error) notes.push(el("p", { className: "error small", textContent: t("menu.logo.previewError", { error: logo.error }) }));
  // the right side: the style pointed at in the list, else the one in use; large, and about the menu's size
  const preview = el("div", { className: "logo-preview" });
  const ownImg = () =>
    ownPic ? el("img", { src: ownPic, alt: t("menu.logo.ownName") }) : el("span", { className: "muted small", textContent: logo.ownLoading ? t("menu.logo.drawing") : "" });
  const check = (label, on, disabled, change) => {
    const box = el("input", { type: "checkbox", checked: on, disabled });
    box.onchange = () => change(box.checked);
    return el("label", { className: "check" + (disabled ? " muted" : "") }, box, el("span", { textContent: label }));
  };
  const textColour = (info) => {
    const sel = el(
      "select",
      { disabled: !info.frame || !info.text, title: t("menu.logo.ownTextColour") },
      el("option", { value: "white", textContent: t("menu.logo.textWhite"), selected: info.text_colour !== "black" }),
      el("option", { value: "black", textContent: t("menu.logo.textBlack"), selected: info.text_colour === "black" })
    );
    sel.onchange = () => logo.setFrame({ text_colour: sel.value });
    return sel;
  };
  const showOwn = () => {
    const acts = [];
    const keep = el("button", { type: "button", textContent: t("menu.logo.templateSave") });
    keep.onclick = () => logo.saveTemplate(ownPic);
    if (info.own_where === "project") {
      const again = el("button", { type: "button", textContent: t("menu.logo.ownAgain") });
      again.onclick = () => logo.chooseOwn();
      const rm = el("button", { type: "button", textContent: t("menu.logo.ownRemove") });
      rm.onclick = () => logo.removeOwn();
      acts.push(el("div", { className: "acts" }, keep, again, rm)); // over the large preview
    } else acts.push(el("div", { className: "acts" }, keep));
    const opts = el(
      "div",
      { className: "opts" },
      check(t("menu.logo.ownFrame"), info.frame, false, (on) => logo.setFrame({ frame: on })),
      check(t("menu.logo.ownTag"), info.tag, !info.frame, (on) => logo.setFrame({ tag: on })),
      check(t("menu.logo.ownText"), info.text, !info.frame, (on) => logo.setFrame({ text: on })),
      textColour(info)
    );
    preview.classList.remove("dim");
    const edit = framed && layers ? logoEditor(info, layers) : null; // move and zoom it in the plate
    preview.replaceChildren(
      el("div", { className: "big" + (edit ? " editing" : "") }, edit ? edit.canvas : ownImg(), ...acts),
      ...(edit ? [edit.tools] : []),
      el("div", { className: "small-row" }, ownImg(), el("span", { textContent: t("menu.logo.menuSize") })),
      el("div", { className: "caption", textContent: t("menu.logo.ownName") + (info.own_used ? ` · ${t("menu.logo.picked")}` : "") + (framed ? ` · ${label(info.frame_style)}` : "") }),
      opts,
      el("p", { className: "muted small", textContent: info.own })
    );
  };
  const inUse = (key) => !info.own_used && key === info.choice; // a style is not in use while the own image is
  // pointing at a tile shows it on the right, but not while the own image's editor is there (it would jump): the
  // tile's name is on hover, and a click picks it
  const point = (fn) => () => !info.own_used && fn();
  const show = (key) => {
    preview.classList.remove("dim");
    const tags = [inUse(key) ? t("menu.logo.picked") : "", key === info.default ? t("menu.logo.default") : ""].filter(Boolean);
    preview.replaceChildren(
      el("div", { className: "big" }, pic(key)),
      el("div", { className: "small-row" }, pic(key), el("span", { textContent: t("menu.logo.menuSize") })),
      el("div", { className: "caption", textContent: label(key) + (tags.length ? ` · ${tags.join(" · ")}` : "") })
    );
  };
  if (!logo.templates && !logo.templatesLoading && state.stepNo === STEP.menu) logo.loadTemplates();
  const showTemplate = (tp) => {
    preview.classList.remove("dim");
    const img = () => (tp.preview ? el("img", { src: tp.preview, alt: tp.name }) : el("span", { className: "muted small", textContent: tp.name }));
    preview.replaceChildren(
      el("div", { className: "big" }, img()),
      el("div", { className: "small-row" }, img(), el("span", { textContent: t("menu.logo.menuSize") })),
      el("div", { className: "caption", textContent: `${tp.name} · ${t("menu.logo.templateMine")}` + (tp.frame ? ` · ${label(tp.style)}` : "") })
    );
  };
  const rows = Object.keys(info.styles).map((key) => {
    // a thumbnail only; its name (and in use, default) on hover
    const tags = [inUse(key) ? t("menu.logo.picked") : "", key === info.default ? t("menu.logo.default") : ""].filter(Boolean);
    const b = el(
      "button",
      { type: "button", className: "logo-row" + (inUse(key) ? " on" : ""), title: label(key) + (tags.length ? ` · ${tags.join(" · ")}` : ""), "aria-label": label(key) },
      el("span", { className: "logo-thumb" }, pic(key))
    );
    b.onmouseenter = b.onfocus = point(() => show(key));
    b.onclick = () => logo.set(key);
    return b;
  });
  // the own image: its tile when there is one (in use), else a tile to choose one
  const ownTile = info.own
    ? el("button", { type: "button", className: "logo-row own" + (info.own_used ? " on" : ""), title: t("menu.logo.ownName") + (info.own_used ? ` · ${t("menu.logo.picked")}` : "") }, el("span", { className: "logo-thumb" }, ownImg()))
    : el("button", { type: "button", className: "logo-row own add", title: t("menu.logo.ownHint") }, el("span", { className: "logo-thumb" }, plateOutline(), el("span", { className: "add-label", textContent: t("menu.logo.ownChoose") })));
  ownTile.onmouseenter = ownTile.onfocus = point(() => (info.own ? showOwn() : show(info.choice)));
  ownTile.onclick = () => (!info.own ? logo.chooseOwn() : info.own_used ? showOwn() : logo.useOwn());
  const tplRows = (logo.templates || []).map((tp) => {
    const b = el(
      "button",
      { type: "button", className: "logo-row", title: `${tp.name} · ${t("menu.logo.templateMine")}`, "aria-label": tp.name },
      el("span", { className: "logo-thumb" }, tp.preview ? el("img", { src: tp.preview, alt: tp.name }) : el("span", { className: "muted small", textContent: tp.name }))
    );
    b.onmouseenter = b.onfocus = point(() => showTemplate(tp));
    b.onclick = () => logo.applyTemplate(tp);
    const del = el("button", { type: "button", className: "tpl-del", title: t("menu.logo.templateDelete"), "aria-label": t("menu.logo.templateDelete"), textContent: "×" });
    del.onclick = () => logo.deleteTemplate(tp);
    return el("span", { className: "logo-tpl" }, b, del);
  });
  const list = el("div", { className: "logo-list" }, ...rows, ...tplRows, ownTile);
  const rest = () => (info.own_used ? showOwn() : show(info.choice));
  list.onmouseleave = point(rest);
  rest();
  box.replaceChildren(
    el("h3", { textContent: t("menu.logo.heading") }),
    el("p", { className: "muted small", textContent: t("menu.logo.intro") }),
    ...notes,
    el("div", { className: "logo-pick" }, list, preview),
    ...plateSection(info, name)
  );
};

// the car's rally plates (scripts/rally-plates.ps1): the door's wide banner beside the race number, in the logo's
// style or an image of the user's own moved and zoomed as the logo's, and the round sticker: the logo as it is
function plateSection(info, name) {
  const key = `${name}|${info.plates_key}`;
  const have = logo.plates && logo.plates.key === key ? logo.plates : null;
  if (!have && !logo.platesLoading && !logo.error && state.stepNo === STEP.menu) logo.loadPlates();
  const drawn = (k) => (have ? el("img", { src: have[k], alt: t(`menu.plate.${k}`) }) : el("span", { className: "muted small", textContent: logo.platesLoading ? t("menu.logo.drawing") : "" }));
  const editors = {};
  for (const part of ["plate"]) {
    const p = info[part];
    if (!p || !p.file) continue;
    const lkey = `${p.key.split("|")[0]}|${p.style}|${name}`;
    const L = logo.partLayers[part] && logo.partLayers[part].key === lkey ? logo.partLayers[part] : null;
    if (!L && !logo.partLoading[part] && state.stepNo === STEP.menu) logo.loadPartLayers(part);
    if (L) editors[part] = logoEditor({ ...p, frame_style: p.style, styles: info.styles, border: info.plate_border }, L, part);
  }
  const check = (label, on, disabled, change) => {
    const box = el("input", { type: "checkbox", checked: on, disabled });
    box.onchange = () => change(box.checked);
    return el("label", { className: "check" + (disabled ? " muted" : "") }, box, el("span", { textContent: label }));
  };
  const partBlock = (part) => {
    const p = info[part];
    const what = "wide";
    const head = el("div", { className: "caption", textContent: t(`menu.plate.${what}`) });
    if (!p.file) {
      const b = el("button", { type: "button", textContent: t("menu.plate.own"), title: t("menu.plate.ownHint") });
      b.onclick = () => logo.choosePart(part);
      return el("div", { className: "logo-preview plate-edit" }, head, el("div", { className: "small-row" }, drawn(what), el("span", { textContent: t("menu.plate.style") })), el("div", { className: "opts" }, b));
    }
    const set = (changes) => logo.setPart(part, changes);
    const colour = el(
      "select",
      { disabled: !p.text, title: t("menu.logo.ownTextColour") },
      el("option", { value: "white", textContent: t("menu.logo.textWhite"), selected: p.text_colour !== "black" }),
      el("option", { value: "black", textContent: t("menu.logo.textBlack"), selected: p.text_colour === "black" })
    );
    colour.onchange = () => set({ text_colour: colour.value });
    const again = el("button", { type: "button", textContent: t("menu.logo.ownAgain") });
    again.onclick = () => logo.choosePart(part);
    const rm = el("button", { type: "button", textContent: t("menu.logo.ownRemove") });
    rm.onclick = () => logo.removePart(part);
    const ed = editors[part];
    return el(
      "div",
      { className: "logo-preview plate-edit" },
      head,
      el(
        "div",
        { className: "opts" },
        check(t("menu.logo.ownTag"), p.tag, false, (on) => set({ tag: on })),
        check(t("menu.logo.ownText"), p.text, false, (on) => set({ text: on })),
        colour,
        again,
        rm
      ),
      ...(ed ? [ed.tools] : []),
      el("div", { className: "small-row" }, drawn(what), el("span", { textContent: t("menu.plate.drawn") })),
      el("p", { className: "muted small", textContent: p.file })
    );
  };
  const border = el("input", { type: "checkbox", checked: info.plate_border });
  border.onchange = () => logo.setPlateBorder(border.checked);
  return [
    el("h3", { textContent: t("menu.plate.heading") }),
    el("p", { className: "muted small", textContent: t("menu.plate.intro") }),
    el(
      "div",
      { className: "plate-pics" },
      el("div", { className: "door-plate" }, el("div", { className: "number", textContent: "7" }), el("div", { className: "banner" }, editors.plate ? editors.plate.canvas : drawn("wide"))),
      el("div", { className: "round-sticker", title: t("menu.plate.roundHint") }, drawn("round"))
    ),
    el("label", { className: "check" }, border, el("span", { textContent: t("menu.plate.border") })),
    el("div", { className: "plate-parts" }, partBlock("plate")),
  ];
}

logo.loadPlates = async function () {
  logo.platesLoading = true;
  try {
    logo.plates = await api("plate_previews");
  } catch (e) {
    logo.error = e.message;
  }
  logo.platesLoading = false;
  logo.render();
};

logo.setPlateBorder = async function (on) {
  try {
    const r = await api("set_plate_border", on);
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.render();
    setStatus(t("menu.plate.set", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.load = async function () {
  logo.loading = true;
  logo.render();
  try {
    logo.previews = await api("logo_previews");
  } catch (e) {
    logo.error = e.message;
  }
  logo.loading = false;
  logo.render();
};

logo.set = async function (key) {
  if (logoInfo().choice === key && !logoInfo().own_used) return; // a style over the own image: picked even when the same
  try {
    const r = await api("set_logo_style", key);
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.error = ""; // drawn again
    logo.render();
    setStatus(t("menu.logo.set", { style: t(`menu.logo.style.${key}`), step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

// the plate's outline (the template's round banner, scaled into the 485x218 logo as the builder does), dashed
function plateOutline() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "40 377.5 800 359.6"); // 800x352 centred in the logo's 485:218
  svg.setAttribute("class", "plate-outline");
  const path = document.createElementNS(ns, "path");
  path.setAttribute(
    "d",
    "M53.196 497.174 C53.196 479.339 67.966 464.881 86.186 464.881 L201.649 464.881 C270.928 380.917 609.072 380.917 678.351 464.881 L793.814 464.881 C812.034 464.881 826.804 479.339 826.804 497.174 L826.804 674.789 C826.804 692.624 812.034 707.083 793.814 707.083 L86.186 707.083 C67.966 707.083 53.196 692.624 53.196 674.789 Z"
  );
  svg.append(path);
  return svg;
}

// the own image in the plate as scripts/location-logo-frame.ps1 puts it there (the same sums), on a canvas the size
// of the plate (800x352): dragged to move it, the wheel or the slider to zoom it; saved once it is let go. With part,
// an own image of the door's banner (800x240, no mask) as scripts/plate-wide.ps1 draws it; info is then that part's options, with frame_style, styles and border
function logoEditor(info, L, part) {
  const views = part ? logo.partViews : logo;
  const vk = part || "view";
  const v = views[vk] || (views[vk] = { zoom: info.zoom, x: info.x, y: info.y, rotate: info.rotate, background: info.background, text_y: info.text_y });
  const wide = !L.frame; // the door's banner
  const canvas = el("canvas", { width: wide ? 800 : L.frame.width, height: wide ? 240 : L.frame.height, className: "logo-edit", title: t("menu.logo.moveHint") });
  const ctx = canvas.getContext("2d");
  const off = document.createElement("canvas");
  off.width = canvas.width;
  off.height = canvas.height;
  const octx = off.getContext("2d");
  const b = L.box || { x: 0, y: 0, w: canvas.width, h: canvas.height };
  const clamp = () => {
    v.zoom = Math.min(8, Math.max(0.1, v.zoom));
    const s = Math.max(b.w / L.image.width, b.h / L.image.height) * v.zoom;
    // larger: still covering the inside; smaller: staying inside it (as the builder holds it)
    const a = (v.rotate * Math.PI) / 180,
      dw = L.image.width * s,
      dh = L.image.height * s;
    const rw = Math.abs(dw * Math.cos(a)) + Math.abs(dh * Math.sin(a)), // the turned image's bounding box
      rh = Math.abs(dw * Math.sin(a)) + Math.abs(dh * Math.cos(a));
    const mx = Math.abs(rw - b.w) / 2 / b.w,
      my = Math.abs(rh - b.h) / 2 / b.h;
    v.x = Math.max(-mx, Math.min(mx, v.x));
    v.y = Math.max(-my, Math.min(my, v.y));
    return s;
  };
  const draw = () => {
    const s = clamp();
    const dw = L.image.width * s,
      dh = L.image.height * s;
    const cx = b.x + b.w / 2 + v.x * b.w,
      cy = b.y + b.h / 2 + v.y * b.h;
    octx.globalCompositeOperation = "source-over";
    octx.fillStyle = v.background || L.plate; // behind the image's transparent parts
    octx.fillRect(0, 0, off.width, off.height);
    octx.imageSmoothingQuality = "high";
    octx.save();
    octx.translate(cx, cy);
    octx.rotate((v.rotate * Math.PI) / 180);
    octx.drawImage(L.image, -dw / 2, -dh / 2, dw, dh);
    octx.restore();
    if (L.mask) {
      octx.globalCompositeOperation = "destination-in";
      octx.drawImage(L.mask, 0, 0);
    }
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(off, 0, 0);
    if (wide) {
      if (info.border) {
        ctx.strokeStyle = L.rim; // 8 px inside the edge
        ctx.lineWidth = 8;
        ctx.strokeRect(4, 4, canvas.width - 8, canvas.height - 8);
      }
      if (info.tag) ctx.drawImage(L.tab, 0, 0, canvas.width, canvas.height);
      if (info.text) wideText(ctx, L.name, info.text_colour, v.text_y);
    } else {
      ctx.drawImage(L.frame, 0, 0);
      if (info.tag) ctx.drawImage(L.band, 0, 0);
      if (info.text) plateText(ctx, L.name, info.text_colour, v.text_y);
    }
    zoom.value = String(Math.log2(v.zoom));
    turn.value = String(v.rotate);
    if (document.activeElement !== turnText) turnText.value = String(Math.round(v.rotate * 10) / 10);
    textY.value = String(v.text_y || 0);
  };
  const save = (now) => {
    const timers = part ? logo.partTimers : logo;
    const tk = part || "saveTimer";
    clearTimeout(timers[tk]);
    timers[tk] = setTimeout(() => (part ? logo.setPart(part, {}) : logo.setFrame({})), now ? 0 : 500);
  };
  let drag = null;
  canvas.tabIndex = 0; // clicked, it takes the wheel; left (a click elsewhere), the wheel scrolls the page again
  if (logo.wheelKey === vk) setTimeout(() => canvas.isConnected && canvas.focus({ preventScroll: true })); // drawn again once saved
  canvas.onpointerdown = (e) => {
    logo.wheelKey = vk;
    canvas.focus({ preventScroll: true });
    drag = { px: e.clientX, py: e.clientY, x: v.x, y: v.y };
    canvas.setPointerCapture(e.pointerId);
    canvas.classList.add("dragging");
  };
  canvas.onpointermove = (e) => {
    if (!drag) return;
    const k = canvas.width / canvas.clientWidth; // screen pixels to the plate's
    v.x = drag.x + ((e.clientX - drag.px) * k) / b.w;
    v.y = drag.y + ((e.clientY - drag.py) * k) / b.h;
    draw();
  };
  canvas.onpointerup = canvas.onpointercancel = () => {
    if (!drag) return;
    drag = null;
    canvas.classList.remove("dragging");
    save(true);
  };
  canvas.onwheel = (e) => {
    if (document.activeElement !== canvas) return; // not clicked yet: the page scrolls
    e.preventDefault();
    v.zoom *= Math.exp(-e.deltaY * 0.0015);
    draw();
    save(false);
  };
  // the slider in powers of two (0.1 to 8): as fine below 1 as above
  const zoom = el("input", { type: "range", min: String(Math.log2(0.1)), max: "3", step: "0.01", value: String(Math.log2(v.zoom)) });
  zoom.oninput = () => {
    v.zoom = 2 ** Number(zoom.value);
    draw();
    save(false);
  };
  const turn = el("input", { type: "range", min: "-180", max: "180", step: "1", value: String(v.rotate) });
  const turnText = el("input", { type: "number", min: "-180", max: "180", step: "0.5", className: "deg", title: t("menu.logo.rotateExact") });
  const setTurn = (deg, snap) => {
    deg = ((((Number(deg) || 0) + 180) % 360) + 360) % 360 - 180;
    if (snap && Math.abs(deg) <= 3) deg = 0; // the slider stops at 0
    v.rotate = deg;
    draw();
    save(false);
  };
  turn.oninput = () => setTurn(turn.value, true);
  turnText.onchange = () => setTurn(turnText.value, false);
  // the text up or down (pixels of the plate), when it is written
  const textY = el("input", { type: "range", min: wide ? "-100" : "-150", max: wide ? "100" : "150", step: "1", value: String(v.text_y || 0), disabled: !info.text });
  textY.oninput = () => {
    v.text_y = Math.abs(Number(textY.value)) <= 3 ? 0 : Number(textY.value); // stops at its place
    draw();
    save(false);
  };
  const reset = el("button", { type: "button", textContent: t("menu.logo.moveReset") });
  reset.onclick = () => {
    Object.assign(v, { zoom: 1, x: 0, y: 0, rotate: 0 });
    draw();
    save(true);
  };
  const colour = el("input", { type: "color", value: v.background || L.plate, title: t("menu.logo.background") });
  colour.oninput = () => {
    v.background = colour.value;
    draw();
    save(false);
  };
  const plate = el("button", { type: "button", textContent: t("menu.logo.backgroundPlate"), disabled: !v.background });
  plate.onclick = () => {
    v.background = null;
    colour.value = L.plate;
    plate.disabled = true;
    draw();
    save(true);
  };
  colour.addEventListener("input", () => (plate.disabled = false));
  // the frame: one swatch per style (its plate in its rim), apart from the style tiles
  const swatches = Object.keys(info.styles).map((key) => {
    const c = (L.colours || {})[key] || {};
    const b = el("button", { type: "button", className: "swatch" + (key === info.frame_style ? " on" : ""), title: t(`menu.logo.style.${key}`), "aria-label": t(`menu.logo.style.${key}`) });
    b.style.background = c.plate || "#444";
    b.style.borderColor = c.rim || "#fff";
    b.onclick = () => key !== info.frame_style && (part ? logo.setPart(part, { style: key }) : logo.setFrameStyle(key));
    return b;
  });
  const tools = el(
    "div",
    { className: "move-tools" },
    el("span", { textContent: t("menu.logo.zoom") }),
    zoom,
    reset,
    el("span", { className: "muted small", textContent: t("menu.logo.moveHint") }),
    el("span", { className: "break" }),
    el("span", { textContent: t("menu.logo.rotate") }),
    turn,
    turnText,
    el("span", { textContent: "°" }),
    el("span", { className: "break" }),
    el("span", { className: info.text ? "" : "muted", textContent: t("menu.logo.textY") }),
    textY,
    el("span", { className: "break" }),
    el("span", { textContent: t("menu.logo.background") }),
    colour,
    plate,
    el("span", { className: "break" }),
    el("span", { textContent: t("menu.logo.frameColour") }),
    el("span", { className: "swatches" }, ...swatches)
  );
  draw();
  return { canvas, tools };
}

// "RALLY" over the name on the 800x352 plate as scripts/rally-plate-text.ps1 writes them (Barlow Bold, the same
// sizes and baselines, a long name squeezed); white with a soft shadow, or black
function plateText(ctx, name, colour, dy) {
  ctx.save();
  ctx.fillStyle = colour === "black" ? "#000" : "#fff";
  if (colour !== "black") Object.assign(ctx, { shadowColor: "rgba(0,0,0,.5)", shadowOffsetY: 4, shadowBlur: 8 });
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  ctx.font = "bold 56px AcrmgBarlow";
  ctx.translate(0, dy || 0);
  ctx.fillText("RALLY", 400, 120);
  ctx.font = "bold 120px AcrmgBarlow";
  const w = ctx.measureText(name).width;
  ctx.translate(400, 241);
  if (w > 667) ctx.scale(667 / w, 1);
  ctx.fillText(name, 0, 0);
  ctx.restore();
}

// "RALLY" over the name on the door's 800x240 banner as WideText (scripts/rally-plate-text.ps1) writes them:
// left-aligned, the name squeezed past 618 px
function wideText(ctx, name, colour, dy) {
  ctx.save();
  ctx.fillStyle = colour === "black" ? "#000" : "#fff";
  if (colour !== "black") Object.assign(ctx, { shadowColor: "rgba(0,0,0,.5)", shadowOffsetY: 4, shadowBlur: 8 });
  ctx.textAlign = "left";
  ctx.textBaseline = "alphabetic";
  ctx.font = "bold 56px AcrmgBarlow";
  ctx.translate(0, dy || 0);
  ctx.fillText("RALLY", 54, 102);
  ctx.font = "bold 111px AcrmgBarlow";
  const w = ctx.measureText(name).width;
  ctx.translate(54, 201);
  if (w > 618) ctx.scale(618 / w, 1);
  ctx.fillText(name, 0, 0);
  ctx.restore();
}

// the own image used again over the style picked, and the frame it is put in (apart from the style tiles)
logo.useOwn = async function () {
  try {
    const r = await api("use_own_logo");
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.render();
    setStatus(t("menu.logo.ownSet", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.setFrameStyle = async function (key) {
  try {
    const r = await api("set_frame_style", key);
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.error = "";
    logo.render();
    setStatus(t("menu.logo.ownFrameSet", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

// what an editor draws from (own_logo_layers, part_layers): the images read, the font added, the mask's white as alpha
// and the box it fills (as the builder finds it: red over 8)
async function readLayers(r) {
  const load = (src) =>
    new Promise((ok, bad) => {
      const im = new Image();
      im.onload = () => ok(im);
      im.onerror = () => bad(new Error("an image could not be read"));
      im.src = src;
    });
  const names = ["image", "frame", "band", "mask", "tab"].filter((k) => r[k]);
  const pics = Object.fromEntries(await Promise.all(names.map(async (k) => [k, await load(r[k])])));
  if (![...document.fonts].some((f) => f.family === "AcrmgBarlow")) {
    const font = new FontFace("AcrmgBarlow", `url(${r.font})`, { weight: "bold" });
    document.fonts.add(await font.load());
  }
  let mask = null,
    box = null;
  if (pics.mask) {
    const maskPng = pics.mask;
    mask = document.createElement("canvas");
    mask.width = maskPng.width;
    mask.height = maskPng.height;
    const mctx = mask.getContext("2d");
    mctx.drawImage(maskPng, 0, 0);
    const d = mctx.getImageData(0, 0, mask.width, mask.height);
    let x0 = mask.width,
      y0 = mask.height,
      x1 = -1,
      y1 = -1;
    for (let y = 0; y < mask.height; y++)
      for (let x = 0; x < mask.width; x++) {
        const i = (y * mask.width + x) * 4,
          a = d.data[i];
        d.data[i + 3] = a;
        if (a > 8) {
          if (x < x0) x0 = x;
          if (y < y0) y0 = y;
          if (x > x1) x1 = x;
          if (y > y1) y1 = y;
        }
      }
    mctx.putImageData(d, 0, 0);
    box = { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 };
  }
  return { key: r.key, name: r.name, plate: r.plate, rim: r.rim, colours: r.colours, ...pics, mask, box };
}

logo.loadLayers = async function () {
  logo.layersLoading = true;
  try {
    const r = await api("own_logo_layers");
    logo.layers = r.image ? await readLayers(r) : null;
  } catch (e) {
    logo.error = e.message;
  }
  logo.layersLoading = false;
  logo.render();
};

logo.loadPartLayers = async function (part) {
  logo.partLoading[part] = true;
  try {
    const r = await api("part_layers", part);
    logo.partLayers[part] = r.image ? await readLayers(r) : null;
  } catch (e) {
    logo.error = e.message;
  }
  logo.partLoading[part] = false;
  logo.render();
};

// changes to how a plate's own image is shown, over the project file's (and what is being moved), or its frame's style
logo.setPart = async function (part, changes) {
  const p = logoInfo()[part];
  const o = { ...p, ...(logo.partViews[part] || {}), ...changes };
  try {
    const r = await api("set_part", part, o.frame, o.tag, o.zoom, o.x, o.y, o.background || null, o.rotate, o.text, o.text_colour, o.text_y || 0, changes.style || null); // the style only when picked: else it follows the logo's
    logo.error = "";
    logo.partTimers[part] = 0;
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.render();
    setStatus(t("menu.plate.set", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.choosePart = async function (part) {
  try {
    let r = await api("choose_part_image", part);
    if (!r) return; // the dialog was closed
    if (r.svg) r = await api("save_part_png", part, await rasterSvg(r.svg));
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.partViews[part] = null; // a new image starts centred
    logo.error = ""; // drawn again
    logo.render();
    setStatus(t("menu.plate.ownSet", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message, e.logged);
  }
};

logo.removePart = async function (part) {
  if (!confirm(t("menu.plate.ownRemoveConfirm", { what: t("menu.plate.wide") }))) return;
  try {
    const r = await api("remove_part_image", part);
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.partViews[part] = null;
    logo.render();
    setStatus(t("menu.plate.ownRemoved", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

// changes to how the own logo is shown, over the project file's (and what is being moved, logo.view)
logo.setFrame = async function (changes) {
  const info = logoInfo();
  const o = {
    frame: info.frame,
    tag: info.tag,
    zoom: info.zoom,
    x: info.x,
    y: info.y,
    rotate: info.rotate,
    background: info.background,
    text: info.text,
    text_colour: info.text_colour,
    text_y: info.text_y,
    ...(logo.view || {}),
    ...changes,
  };
  try {
    const r = await api("set_logo_frame", o.frame, o.tag, o.zoom, o.x, o.y, o.background || null, o.rotate, o.text, o.text_colour, o.text_y || 0);
    logo.error = ""; // drawn again
    logo.saveTimer = 0;
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.render();
    setStatus(t("menu.logo.ownFrameSet", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.loadOwn = async function () {
  logo.ownLoading = true;
  logo.render();
  try {
    const r = await api("own_logo_preview");
    logo.own = r.preview ? { key: r.key, preview: r.preview } : null;
  } catch (e) {
    logo.error = e.message;
  }
  logo.ownLoading = false;
  logo.render();
};

logo.chooseOwn = async function () {
  try {
    let r = await api("choose_own_logo");
    if (!r) return; // the dialog was closed
    if (r.svg) r = await api("save_own_logo_png", await rasterSvg(r.svg)); // the builder reads no SVG: a large PNG of it
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.own = null;
    logo.view = null; // a new image starts centred, as the project file has it
    logo.error = ""; // drawn again
    logo.render();
    setStatus(t("menu.logo.ownSet", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message, e.logged);
  }
};

// an SVG as a PNG data URL, its longer side 2400 px (aspect kept), transparent where it draws nothing
async function rasterSvg(url) {
  const im = new Image();
  await new Promise((ok, bad) => {
    im.onload = ok;
    im.onerror = () => bad(Object.assign(new Error(t("menu.logo.svgError")), { logged: inEnglish("menu.logo.svgError") }));
    im.src = url;
  });
  const w = im.naturalWidth || 300,
    h = im.naturalHeight || 150;
  const k = 2400 / Math.max(w, h);
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(w * k));
  c.height = Math.max(1, Math.round(h * k));
  c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
  return c.toDataURL("image/png");
}

logo.removeOwn = async function () {
  if (!confirm(t("menu.logo.ownRemoveConfirm"))) return;
  try {
    const r = await api("remove_own_logo");
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.own = null;
    logo.view = null;
    logo.render();
    setStatus(t("menu.logo.ownRemoved", { step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.loadTemplates = async function () {
  logo.templatesLoading = true;
  try {
    logo.templates = await api("logo_templates");
  } catch (e) {
    logo.templates = [];
    logo.error = e.message;
  }
  logo.templatesLoading = false;
  logo.render();
};

// the own logo as it is shown now (its preview, if drawn) kept as a template, under a name asked for
logo.saveTemplate = async function (preview) {
  const name = (prompt(t("menu.logo.templateName"), (state.file.location && state.file.location.name ? state.file.location.name.split(",")[0].trim() : "")) || "").trim();
  if (!name) return;
  try {
    const r = await api("save_logo_template", name, preview || null);
    logo.templates = r.templates;
    logo.render();
    setStatus(t("menu.logo.templateSaved", { name }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.applyTemplate = async function (tp) {
  const info = logoInfo();
  if (info.own_where === "local") return reportText("menu.logo.ownLocal", { file: info.own });
  if (!confirm(t("menu.logo.templateApply", { name: tp.name, replace: info.own ? t("menu.logo.templateReplace") : "" }))) return;
  try {
    const r = await api("apply_logo_template", tp.id);
    pictures.kept(r.file); // the bar's Save lit: kept in 7 · Menu's draft until saved
    logo.own = null;
    logo.view = null; // as the template has it
    logo.error = "";
    logo.render();
    setStatus(t("menu.logo.templateApplied", { name: tp.name, step: `${STEP.install} · ${t("steps.install")}` }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.deleteTemplate = async function (tp) {
  if (!confirm(t("menu.logo.templateDeleteConfirm", { name: tp.name }))) return;
  try {
    logo.templates = await api("delete_logo_template", tp.id);
    logo.render();
    setStatus(t("menu.logo.templateDeleted", { name: tp.name }));
  } catch (e) {
    reportError(e.message);
  }
};

logo.enter = function () {
  logo.error = ""; // try again: PowerShell may have been installed since
  if (!logo.saveTimer) logo.view = null; // as the project file has it (another project may be open)
  for (const part of Object.keys(logo.partViews)) if (!logo.partTimers[part]) logo.partViews[part] = null;
  logo.render();
};
