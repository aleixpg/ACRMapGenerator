// What to do first, the map left free to move: with no project open, in the panel on the left (draw the first stage, its
// project made and named once it is drawn; or a route file, or a project to open); in a project with no stage yet, a card
// on the map (draw one). The steps after Route wait for a stage.
"use strict";
const DRAW_ZOOM = 11; // further out than this no road can be told from another: go to the place first
const start = {
  ready: false, // the app's start is over: the last project is open, or there is none
  update() {
    const none = this.ready && !state.file && $("step-pane").hidden; // Menu and Install have no map, and say it themselves
    const empty = !!state.file && !state.outlines.length && !drawing.on && state.stepNo === STEP.route;
    $("start-none").hidden = !none;
    $("start-choose").hidden = drawing.on;
    $("start-drawing").hidden = !drawing.on;
    $("start-empty").hidden = !empty;
    if (empty) $("start-empty-title").textContent = t("map.start.empty.title", { name: state.file.location.name || state.file.location.id });
    this.steps();
    this.length();
  },
  // the steps after Route, only once there is a stage: greyed until then, their tooltip says why
  steps() {
    const on = !!state.file && state.outlines.length > 0;
    for (const b of document.querySelectorAll("#steps .step")) {
      if (+b.dataset.step === STEP.route) continue;
      b.dataset.title ??= b.dataset.i18nTitle; // its own tooltip's key
      b.dataset.i18nTitle = on ? b.dataset.title : "map.start.first";
      b.title = t(b.dataset.i18nTitle);
      b.disabled = !on;
    }
    if (!on && state.stepNo !== STEP.route) setStep(STEP.route); // an empty project opened there, or its last stage gone
  },
  // the length drawn so far, in the panel (there is no tree to show it yet)
  length() {
    if (!$("start-drawing").hidden) $("start-length").textContent = drawing.lengthText();
  },
  // near enough to draw? else the panel and the status line say to go to the place, the search box ready for its name
  near() {
    const ok = map.getZoom() >= DRAW_ZOOM;
    $("start-zoom").hidden = ok;
    if (!ok) {
      setStatus(t("map.start.zoom"));
      placeSearch.focus();
    }
    return ok;
  },
  // a tool that needs a stage, without one chosen: `key` says so, unless there is no stage at all
  stageFirst(key) {
    if (state.file && key) return setStatus(t(key));
    setStatus(t("map.start.first"));
    if (!$("start-none").hidden) $("start-none").animate({ backgroundColor: ["transparent", "var(--sel)", "transparent"] }, { duration: 700 });
  },
};
$("start-open").onclick = () => $("open").click();
$("start-first").onclick = $("start-draw").onclick = $("new-stage").onclick = () => newStage();
$("start-done").onclick = () => drawing.finish();
$("start-cancel").onclick = () => drawing.cancel();
map.on("zoomend", () => map.getZoom() >= DRAW_ZOOM && ($("start-zoom").hidden = true));
onLanguage(() => start.update());
