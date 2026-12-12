"use strict";
// --- steps: 1 Route, 2 Terrain, 3 Props, 4 Pacenotes, 5 Menu, 6 Build, 7 Install (STEP); the stage tree stays, the toolbar and the main view
// change ---
function setStep(n) {
  if (n !== STEP.route) {
    if (drawing.on) drawing.cancel();
    if (drawing.on) return; // kept: the user did not want to throw the line away
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.finish();
  }
  const before = state.stepNo;
  if (before === n) return;
  const across = onTerrainStep(before) && onTerrainStep(n); // Terrain <-> Props: the same editor, the other part
  if (before === STEP.route && state.route3d) set3d(false); // Route's 3D view stays chosen for when it comes back
  if ((before === STEP.route || onTerrainStep(before)) && !across) hideProfile(); // Build draws its own
  if (before === STEP.build) build.leave();
  if (before === STEP.notes) notes.leave();
  if (onTerrainStep(before) && !across) terrain.leave();
  state.stepNo = n;
  document.body.classList.toggle("step-install", n === STEP.install);
  for (const b of document.querySelectorAll("#steps .step")) b.classList.toggle("on", +b.dataset.step === n);
  for (const el of document.querySelectorAll("#topbar .step-tools")) el.hidden = !el.dataset.step.split(" ").map(Number).includes(n);
  drawFetch(); // Route only
  markFetch();
  for (const el of document.querySelectorAll("#step-pane .step-card")) el.hidden = +el.dataset.step !== n;
  const onMap = n === STEP.route || n === STEP.build || n === STEP.notes || onTerrainStep(n);
  $("step-pane").hidden = onMap;
  for (const id of ["map", "legend"]) $(id).style.visibility = onMap ? "" : "hidden";
  if (n === STEP.build) build.enter();
  if (n === STEP.notes) notes.enter();
  if (n === STEP.install) inst.enter();
  if (across) terrain.switchPart();
  else if (onTerrainStep(n)) terrain.enter();
  terrain.applyScenery(); // the trees and buildings stay on the map in Terrain, Props and Pacenotes
  updateTools(); // L edits the line in Route, refines it in Build
  if (n === STEP.route) {
    if (state.route3d) set3d(true);
    map.invalidateSize();
    if (state.routeStale) {
      // back to the route after the build view: the selected stage's preview again, or the overview
      state.routeStale = false;
      build.view = null;
      if (state.stage) selectStage(state.stage, true); // the map stays where it was in Build
      else showAll();
    }
  }
}

// a click on a dialog's dimmed backdrop closes it: pressed and let go there both (a drag that selects text in a box
// and ends outside it is not a click on the backdrop)
function closeOnBackdrop(d) {
  let down = false;
  d.addEventListener("mousedown", (e) => (down = e.target === d));
  d.addEventListener("click", (e) => {
    if (down && e.target === d) d.close();
    down = false;
  });
}

// --- projects: New project, Import, Settings (the projects folder) ---
// another project replaces the one open: its unsaved edits would be lost, asked first (Terrain's and Pacenotes' are
// kept in their drafts and show again when it opens)
function leaveOk() {
  const f = state.file;
  if (!f || !anyEdits()) return true;
  const kept = (f.terrain_unsaved || []).length || (f.pacenotes_unsaved || []).length;
  const lost = state.outlines.some((x) => x.edited) || f.location_edited || !f.saved;
  if (!lost) return true; // only drafts: they wait for it
  return confirm(
    `${f.location.name || f.location.id} has Route edits not saved yet: they are lost.` +
      (kept ? " (Terrain and Pacenotes changes not saved are kept and show again when it opens.)" : "") +
      " Go on?"
  );
}
function wireProjects() {
  const np = $("new-project-dialog");
  const showFolder = async () => {
    const s = await api("settings");
    $("np-folder").replaceChildren("In ", el("span", { className: "mono", textContent: s.projects_dir }));
  };
  // the country: typed by name (or code), picked from a list with the flags; #np-country keeps its code
  const cq = $("np-country-q"),
    clist = $("np-country-list");
  let cfound = [],
    cat = 0;
  const showTag = (code) => $("np-country-tag").replaceChildren(...(code ? [el("span", { className: "flag", textContent: flagOf(code) }), ` ${code}`] : []));
  const pickCountry = (code) => {
    code = (code || "").toUpperCase();
    $("np-country").value = code;
    showTag(code);
    if (code) cq.value = countryName(code);
    clist.hidden = true;
  };
  const showCountries = () => {
    clist.replaceChildren(
      ...cfound.map((c, i) => {
        const li = el("li", { className: i === cat ? "on" : "" }, el("span", { className: "flag", textContent: flagOf(c.code) }), el("span", { className: "cname", textContent: c.name }), el("span", { className: "ccode", textContent: c.code }));
        li.onmousedown = (e) => {
          e.preventDefault(); // the input keeps the focus
          pickCountry(c.code);
        };
        return li;
      }),
    );
    clist.hidden = !cfound.length;
    if (!clist.hidden) placeUnder(clist, cq);
  };
  cq.oninput = () => {
    const q = cq.value.trim().toLowerCase();
    cfound = findCountries(q);
    cat = 0;
    const exact = cfound.find((c) => c.code.toLowerCase() === q || c.name.toLowerCase() === q);
    $("np-country").value = exact ? exact.code : "";
    showTag(exact && exact.code);
    showCountries();
  };
  cq.onkeydown = (e) => {
    if (clist.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      cat = (cat + (e.key === "ArrowDown" ? 1 : cfound.length - 1)) % cfound.length;
      showCountries();
    } else if (e.key === "Enter" || e.key === "Tab") {
      if (e.key === "Enter") e.preventDefault(); // not the dialog's first button
      pickCountry(cfound[cat].code);
    } else if (e.key === "Escape") {
      e.preventDefault(); // the dialog stays open
      e.stopPropagation();
      clist.hidden = true;
    }
  };
  cq.onblur = () => {
    clist.hidden = true;
  };
  pickCountry($("np-country").value);
  let importing = null; // the route file being imported (the dialog then names its project)
  const showDialog = async (imp) => {
    importing = imp;
    $("np-title").textContent = imp ? "Import as a new project" : "New project";
    $("np-from").textContent = imp ? `From ${imp.file}: ${imp.stages} stage line${imp.stages === 1 ? "" : "s"}. The file is left as it is.` : "";
    $("np-from").hidden = !imp;
    $("np-name").value = imp ? imp.name : "";
    if (imp && imp.country) pickCountry(imp.country);
    $("np-error").textContent = imp && imp.exists ? "A project of this name is there already: give it another name" : "";
    $("np-error").hidden = !(imp && imp.exists);
    await showFolder();
    if (!np.open) np.showModal();
    $("np-name").focus();
  };
  $("new-project").onclick = async () => {
    if (leaveOk()) await showDialog(null);
  };
  $("np-file").onclick = async () => {
    try {
      const imp = await api("choose_import");
      if (imp) await showDialog(imp);
    } catch (err) {
      $("np-error").textContent = err.message;
      $("np-error").hidden = false;
    }
  };
  $("np-make").onclick = async (e) => {
    e.preventDefault(); // the dialog stays open on an error
    if (!$("np-name").reportValidity()) return;
    if (!/^[A-Z]{2}$/.test($("np-country").value)) {
      cq.setCustomValidity("Pick the country from the list");
      cq.reportValidity();
      cq.setCustomValidity("");
      return;
    }
    try {
      const name = $("np-name").value;
      const r = importing ? await api("import_route", importing.path, name, $("np-country").value) : await api("new_project", name, $("np-country").value);
      np.close();
      await openFile(r);
      if (!importing) setStatus(`New project ${r.location.name || r.location.id}: draw its first stage: right-click the location, New stage (or N)`);
    } catch (err) {
      $("np-error").textContent = err.message;
      $("np-error").hidden = false;
    }
  };
  const sd = $("settings-dialog");
  const showSettings = (s) => {
    $("st-work-dir").textContent = s.work_dir;
    $("st-default").disabled = s.work_dir === s.default_work_dir;
    $("st-warning").textContent = s.warning ? `⚠ ${s.warning}` : "";
    $("st-warning").hidden = !s.warning;
    // 7 · Install: the game's folder and the builder's work folder
    $("st-acr-dir").textContent = s.acr_dir || "not found";
    $("st-acr-default").disabled = !s.acr_dir_chosen;
    $("st-builder-work").textContent = s.builder_work || "not chosen";
    $("st-builder-warning").textContent = s.builder_work_problem ? `⚠ ${s.builder_work_problem}` : "";
    $("st-builder-warning").hidden = !s.builder_work_problem;
  };
  // the open project's LiDAR download (shared by its stages: read through the first one with a stage file)
  let lidarOf = null; // {label, bytes}
  const showLidar = async () => {
    lidarOf = null;
    $("st-lidar-delete").disabled = true;
    if (!state.file) return ($("st-lidar").textContent = "No project open.");
    $("st-lidar").textContent = "…";
    for (const o of state.outlines) {
      const s = await api("scenery", o.label).catch(() => null);
      if (s && s.data) {
        lidarOf = { label: o.label, bytes: s.data.lidar };
        break;
      }
    }
    $("st-lidar").textContent = !lidarOf || !lidarOf.bytes ? "Nothing downloaded." : `${fmtBytes(lidarOf.bytes)} on this computer`;
    $("st-lidar-delete").disabled = !lidarOf || !lidarOf.bytes;
  };
  $("st-lidar-delete").onclick = async () => {
    if (!lidarOf || !lidarOf.bytes) return;
    const freed = fmtBytes(lidarOf.bytes);
    if (!confirm(`Delete this project's LiDAR download (${freed}), shared by all its stages?

What was found in it stays, so its stages still build. It is downloaded again only when a stage's trees, buildings or road surface must be found again.`)) return;
    try {
      await api("delete_scenery_data", lidarOf.label);
      setStatus(`The project's LiDAR download deleted (${freed} freed)`);
      if (onTerrainStep() && state.stage) terrain.select(state.stage, true);
    } catch (e) {
      reportError(e.message);
    }
    showLidar();
  };
  // the open project as saved, as one zip without its downloads and builds (core/pack.py)
  $("st-pack").onclick = async () => {
    const out = $("st-pack-result");
    out.hidden = true;
    if (anyEdits()) {
      if (!confirm("There are edits not saved. The zip holds the project as saved.\n\nSave now, then make the zip?")) return;
      await saveFile();
      if (anyEdits()) return; // not saved (cancelled or failed)
    }
    try {
      const who = state.file.author || {};
      const keep =
        !who.name ||
        confirm(
          `Put who made it in the zip: ${[who.name, who.email, who.url].filter(Boolean).join(", ")}?\n\nOK: keep it. Cancel: leave the name, email and website out (the project itself keeps them).`,
        );
      const r = await api("pack_project", keep);
      if (r && r.error) return reportError(r.error);
      if (!r) return;
      const what = `${r.files.length} file${r.files.length > 1 ? "s" : ""} (${fmtBytes(r.bytes)}) zipped to ${r.path}`;
      out.textContent = what + (r.left_out.length ? `. Left out: ${r.left_out.join(", ")}` : "");
      out.hidden = false;
      setStatus(what);
    } catch (e) {
      reportError(e.message);
    }
  };
  state.showSettings = async () => {
    showSettings(await api("settings"));
    if (!sd.open) sd.showModal();
    $("st-pack").disabled = !(state.file && state.file.project);
    $("st-pack-result").hidden = true;
    showLidar();
  };
  $("settings").onclick = () => state.showSettings();
  // the log, whole, to the clipboard (to paste in an issue); the old way when the page may not use the clipboard API
  $("log-copy").onclick = async () => {
    const text = $("log").textContent;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const t = el("textarea", { value: text });
      document.body.append(t);
      t.select();
      document.execCommand("copy");
      t.remove();
    }
    setStatus(`Log copied (${text.split("\n").filter(Boolean).length} lines)`);
  };
  // the projects in the old folder go with it: move or copy, asked
  const askMove = (a) =>
    new Promise((done) => {
      const md = $("move-dialog");
      const n = a.projects.length;
      const gb = a.bytes / 1e9;
      const size = gb >= 0.1 ? `${gb.toFixed(1)} GB` : `${Math.max(1, Math.round(a.bytes / 1e6))} MB`;
      const slow = a.same_drive ? "" : " Another drive: a copy, it can take minutes.";
      $("mv-what").textContent = `${n} project${n > 1 ? "s" : ""} (${a.projects.join(", ")}; ${size}) to ${a.folder}, in its Projects folder.${slow}`;
      md.returnValue = "cancel";
      md.addEventListener("close", () => done(md.returnValue), { once: true });
      md.showModal();
    });
  const change = (call, ...args) => async () => {
    try {
      let s = await api(call, ...args);
      if (s && s.ask) {
        const mode = await askMove(s.ask);
        if (mode !== "move" && mode !== "copy") return;
        setStatus(`${mode === "move" ? "Moving" : "Copying"} the projects to ${s.ask.folder}…`);
        s = await api("set_work_dir", s.ask.folder, mode);
        setStatus(`Projects ${mode === "move" ? "moved" : "copied"} to ${s.projects_dir}${s.notes.length ? ` (${s.notes.join("; ")})` : ""}`);
      }
      if (s) showSettings(s);
      if (s && s.file) await openFile(s.file); // the project open went too
    } catch (err) {
      setStatus("");
      $("st-warning").textContent = err.message;
      $("st-warning").hidden = false;
    }
  };
  $("st-change").onclick = change("choose_work_dir");
  $("st-default").onclick = change("set_work_dir", null);
  const install = (call, ...args) => async () => {
    try {
      const s = await api(call, ...args);
      if (s) showSettings(s);
      $("st-install-error").hidden = true;
      if (state.stepNo === STEP.install) inst.refresh();
    } catch (err) {
      $("st-install-error").textContent = err.message;
      $("st-install-error").hidden = false;
    }
  };
  $("st-acr-change").onclick = install("choose_acr_dir");
  $("st-acr-default").onclick = install("set_acr_dir", null);
  $("st-builder-change").onclick = install("choose_builder_work");
  for (const d of [np, sd, $("move-dialog")]) closeOnBackdrop(d);
}
