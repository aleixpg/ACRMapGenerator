// What the open project gives to others: its routes as one KMZ to look at, or the project itself as a zip to go on with.
// In the location's panel, and its right-click menu in the tree.
"use strict";
const exporting = {
  // every stage's line and timing, as they are now, where the user chooses
  async kml() {
    try {
      const r = await api("export_kml");
      if (r && r.error) return reportError(r.error);
      if (r) setStatus(t("pacenotes.exportKml.done", { count: r.stages, path: r.path }));
    } catch (e) {
      reportError(e.message);
    }
  },
  // the project as saved, without its downloads and builds (core/pack.py)
  async project() {
    const out = $("export-result");
    out.hidden = true;
    if (anyEdits()) {
      if (!confirm(t("map.export.project.saveFirst"))) return;
      await saveFile();
      if (anyEdits()) return; // not saved (cancelled or failed)
    }
    try {
      const r = await api("pack_project"); // who made it goes with it: a design shared keeps its authors
      if (r && r.error) return reportError(r.error);
      if (!r) return;
      const what = t("map.export.project.done", { count: r.files.length, size: fmtBytes(r.bytes), path: r.path });
      out.replaceChildren(el("div", { textContent: what }), ...(r.left_out.length ? [el("div", { className: "muted", textContent: t("map.export.project.leftOut", { names: r.left_out.join(", ") }) })] : []));
      out.hidden = false;
      setStatus(what);
    } catch (e) {
      reportError(e.message);
    }
  },
  // a route file opened by itself is no project yet: no zip of it
  isProject: () => !!(state.file && state.file.project),
  // the location's panel shown (fetch.js): what the last export said was about then
  render() {
    $("export-project").disabled = !this.isProject();
    $("export-result").hidden = true;
  },
  // the items of the location's right-click menu
  items() {
    return [[t("map.export.kml"), () => this.kml()], ...(this.isProject() ? [[t("map.export.project"), () => this.project()]] : [])];
  },
};
$("export-kml").onclick = () => exporting.kml();
$("export-project").onclick = () => exporting.project();
