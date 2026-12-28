// What to do first, said on the map: with no project open, a panel over the dimmed map (make one, or open one); in a
// project with no stage yet, a card that leaves the map free to move (draw one).
"use strict";
const start = {
  ready: false, // the app's start is over: the last project is open, or there is none
  update() {
    const none = this.ready && !state.file && $("step-pane").hidden; // Menu and Install have no map, and say it themselves
    const empty = !!state.file && !state.outlines.length && !drawing.on && state.stepNo === STEP.route;
    $("start-none").hidden = !none;
    $("start-empty").hidden = !empty;
    if (empty) $("start-empty-title").textContent = t("map.start.empty.title", { name: state.file.location.name || state.file.location.id });
  },
  // a tool that needs a stage, without one chosen: `key` says so, unless the project itself is missing
  stageFirst(key) {
    if (state.file) return setStatus(t(key));
    setStatus(t("map.start.first"));
    if (!$("start-none").hidden) $("start-none").firstElementChild.animate({ scale: [1, 1.04, 1] }, { duration: 300 });
  },
};
$("start-new").onclick = () => $("new-project").click();
$("start-open").onclick = () => $("open").click();
$("start-draw").onclick = $("new-stage").onclick = () => newStage();
onLanguage(() => start.update());
