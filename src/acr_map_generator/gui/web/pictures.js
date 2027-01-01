// 7 · Menu's own pictures (menu_pictures.py, #457): the location's tile and each stage's art. What is chosen, moved or
// removed waits in the menu's draft until the project is saved (the bar's Save, Ctrl+S); each slot the game shows (the tile; the backdrop, banner and lobby picture) is the largest crop of its
// shape around one centre, made smaller by one zoom, as the builder's MenuArt.Placed. The crops are drawn as frames
// over the image: drag to move them, the slider to zoom, or the wheel once the image is clicked (a page scrolled past it
// is not caught). Small previews show each slot as the game will.
"use strict";

const pictures = {
  got: {}, // "<kind>:<key>" -> menu_picture() (image, origin, placement, slots)
  loading: {}, // "<kind>:<key>" -> true while asked
  timers: {},
};

const PICTURE_COLOURS = { tile: "#ffd400", backdrop: "#ffd400", banner: "#4fc3f7", lobby: "#ef5350" };

pictures.id = (kind, key) => `${kind}:${key || ""}`;

pictures.forget = function () {
  pictures.got = {};
};

pictures.load = async function (kind, key) {
  const id = pictures.id(kind, key);
  if (pictures.loading[id]) return;
  pictures.loading[id] = true;
  try {
    pictures.got[id] = await api("menu_picture", kind, key || null);
  } catch (e) {
    pictures.got[id] = { error: e.message };
  }
  pictures.loading[id] = false;
  menuView.render();
};

// The crop of a w x h slot in an sw x sh image placed by p: as menu_pictures.crop and MenuArt.Placed
function pictureCrop(sw, sh, w, h, p) {
  const ta = w / h,
    sa = sw / sh;
  let cw = sa > ta ? sh * ta : sw,
    ch = sa > ta ? sh : sw / ta;
  cw /= p.zoom;
  ch /= p.zoom;
  const x = Math.min(Math.max(p.x * sw - cw / 2, 0), sw - cw);
  const y = Math.min(Math.max(p.y * sh - ch / 2, 0), sh - ch);
  return { x, y, w: cw, h: ch };
}

function picturePlacement(p) {
  const n = (v, d, lo, hi) => (Number.isFinite(+v) ? Math.min(hi, Math.max(lo, +v)) : d);
  return { zoom: n(p.zoom, 1, 1, 8), x: n(p.x, 0.5, 0, 1), y: n(p.y, 0.5, 0, 1) };
}

// One picture's block: its title, then the image with its frames and previews, or a place to choose one
pictures.block = function (kind, key, title) {
  const id = pictures.id(kind, key);
  const d = pictures.got[id];
  const head = el("h4", { textContent: title });
  if (!d) {
    pictures.load(kind, key);
    return el("div", { className: "pic-block" }, head, el("p", { className: "muted small", textContent: t("menu.preview.loading") }));
  }
  if (d.error) return el("div", { className: "pic-block" }, head, el("p", { className: "error small", textContent: d.error }));
  const sizes = d.slots.map(([slot, w, h]) => t("menu.pictures.slot", { name: t(`menu.preview.picture.${slot}`), w, h })).join(", ");
  if (!d.image) {
    const choose = el("button", { className: "pic-choose", textContent: t("menu.pictures.choose") });
    choose.onclick = () => pictures.choose(kind, key);
    return el(
      "div",
      { className: "pic-block" },
      head,
      el("p", { className: "muted small", textContent: t(`menu.pictures.${kind}Help`, { sizes }) }),
      choose,
      el("p", { className: "small" }, menuTemplate(t("menu.pictures.templateUntil"), "Wales"))
    );
  }
  return el("div", { className: "pic-block" }, head, el("p", { className: "muted small", textContent: t(`menu.pictures.${kind}Help`, { sizes }) }), pictures.editor(kind, key, d));
};

pictures.editor = function (kind, key, d) {
  const v = picturePlacement(d.placement);
  const im = d.image;
  const box = el("div", { className: `pic-stage pic-${kind}` });
  const img = el("img", { src: im.url, draggable: false, alt: "" });
  const frames = d.slots.map(([slot]) => {
    const f = el("div", { className: `pic-frame pic-${slot}` }, el("span", { textContent: t(`menu.preview.picture.${slot}`) }));
    f.style.borderColor = f.firstChild.style.background = PICTURE_COLOURS[slot];
    return f;
  });
  box.append(img, ...frames);
  // the slots as the game shows them, drawn from the preview image (its own size is the image's at most 1600 px)
  const shots = d.slots.map(([slot, w, h]) => {
    const scale = Math.min(1, (kind === "tile" ? 150 : 300) / w);
    const c = el("canvas", { width: Math.round(w * scale), height: Math.round(h * scale), title: t("menu.pictures.slot", { name: t(`menu.preview.picture.${slot}`), w, h }) });
    c.style.borderColor = PICTURE_COLOURS[slot];
    return { slot, w, h, c };
  });
  const draw = () => {
    d.slots.forEach(([, w, h], i) => {
      const r = pictureCrop(im.w, im.h, w, h, v);
      Object.assign(frames[i].style, { left: `${(r.x / im.w) * 100}%`, top: `${(r.y / im.h) * 100}%`, width: `${(r.w / im.w) * 100}%`, height: `${(r.h / im.h) * 100}%` });
    });
    if (!img.complete || !img.naturalWidth) return;
    const k = img.naturalWidth / im.w; // the preview image's pixels per the image's
    for (const s of shots) {
      const r = pictureCrop(im.w, im.h, s.w, s.h, v);
      s.c.getContext("2d").drawImage(img, r.x * k, r.y * k, r.w * k, r.h * k, 0, 0, s.c.width, s.c.height);
    }
    zoom.value = String(Math.log2(v.zoom));
  };
  img.onload = draw;
  const id = pictures.id(kind, key);
  const save = (now) => {
    clearTimeout(pictures.timers[id]);
    pictures.timers[id] = setTimeout(async () => {
      try {
        const r = await api("set_menu_picture", kind, key || null, v.zoom, v.x, v.y);
        d.placement = r.placement;
        pictures.kept(r.file);
      } catch (e) {
        reportError(e.message);
      }
    }, now ? 0 : 400);
  };
  let drag = null;
  box.tabIndex = 0; // clicked, it takes the wheel; left (a click elsewhere), the wheel scrolls the page again
  box.onpointerdown = (e) => {
    box.focus({ preventScroll: true });
    drag = { px: e.clientX, py: e.clientY, x: v.x, y: v.y };
    box.setPointerCapture(e.pointerId);
    box.classList.add("dragging");
  };
  box.onpointermove = (e) => {
    if (!drag) return;
    v.x = Math.min(1, Math.max(0, drag.x + (e.clientX - drag.px) / box.clientWidth));
    v.y = Math.min(1, Math.max(0, drag.y + (e.clientY - drag.py) / box.clientHeight));
    draw();
  };
  box.onpointerup = box.onpointercancel = () => {
    if (!drag) return;
    drag = null;
    box.classList.remove("dragging");
    save(true);
  };
  box.onwheel = (e) => {
    if (document.activeElement !== box) return; // not clicked yet: the page scrolls
    e.preventDefault();
    v.zoom = Math.min(8, Math.max(1, v.zoom * Math.exp(-e.deltaY * 0.0015)));
    draw();
    save(false);
  };
  const zoom = el("input", { type: "range", min: "0", max: "3", step: "0.01", value: String(Math.log2(v.zoom)), title: t("menu.pictures.zoom") });
  zoom.oninput = () => {
    v.zoom = 2 ** Number(zoom.value);
    draw();
    save(false);
  };
  const reset = el("button", { textContent: t("menu.pictures.reset"), title: t("menu.pictures.resetTitle") });
  reset.onclick = () => {
    Object.assign(v, { zoom: 1, x: 0.5, y: 0.5 });
    draw();
    save(true);
  };
  const other = el("button", { textContent: t("menu.pictures.other") });
  other.onclick = () => pictures.choose(kind, key);
  const tools = el("div", { className: "pic-tools" }, el("label", { className: "small" }, t("menu.pictures.zoom"), " ", zoom), reset, other);
  if (d.origin === "local") {
    tools.append(el("span", { className: "muted small", textContent: t("menu.pictures.local") }));
  } else {
    const remove = el("button", { textContent: t("menu.pictures.remove") });
    remove.onclick = () => pictures.remove(kind, key);
    tools.append(remove);
  }
  draw();
  return el(
    "div",
    { className: "pic-editor" },
    el("div", { className: "pic-main" }, box, tools, el("p", { className: "muted small", textContent: t("menu.pictures.drag") })),
    el("div", { className: "pic-shots" }, ...shots.map((s) => el("figure", {}, s.c, el("figcaption", { className: "small muted", textContent: t(`menu.preview.picture.${s.slot}`) }))))
  );
};

pictures.choose = async function (kind, key) {
  try {
    let r = await api("choose_menu_picture", kind, key || null);
    if (!r) return; // the dialog was closed
    if (r.svg) r = await api("save_menu_picture_png", kind, key || null, await rasterSvg(r.svg)); // the builder reads no SVG
    pictures.kept(r.file);
    delete pictures.got[pictures.id(kind, key)];
    setStatus(t("menu.pictures.set"));
    menuView.enter(); // the template's pictures listed again
  } catch (e) {
    reportError(e.message, e.logged);
  }
};

pictures.remove = async function (kind, key) {
  if (!confirm(t("menu.pictures.removeConfirm"))) return;
  try {
    const r = await api("remove_menu_picture", kind, key || null);
    pictures.kept(r.file);
    delete pictures.got[pictures.id(kind, key)];
    menuView.enter();
  } catch (e) {
    reportError(e.message);
  }
};

// an answer's project info: the bar's Save lit while the menu's draft has changes
pictures.kept = function (file) {
  if (!file) return;
  state.file = file;
  updateSave();
  pictures.showUnsaved();
};

// the line at the top of 7 · Menu, while its pictures, the logo or the plates have changes not saved
pictures.showUnsaved = function () {
  const box = $("menu-unsaved");
  if (box) box.replaceChildren(pictures.unsavedLine());
};

// 7 · Menu's changes not saved (pictures, logo, plates): a line with Save and Discard
pictures.unsavedLine = function () {
  if (!state.file || !state.file.menu_unsaved) return "";
  const save = el("button", { className: "primary", textContent: t("menu.pictures.save") });
  save.onclick = () => saveFile();
  const drop = el("button", { textContent: t("menu.pictures.discard") });
  drop.onclick = async () => {
    if (!confirm(t("menu.pictures.discardConfirm"))) return;
    try {
      pictures.kept((await api("discard_menu_pictures")).file);
      logo.enter(); // the logo as saved
      menuView.enter();
    } catch (e) {
      reportError(e.message);
    }
  };
  return el("div", { className: "pic-unsaved" }, el("span", { textContent: t("menu.pictures.unsaved") }), save, drop);
};
