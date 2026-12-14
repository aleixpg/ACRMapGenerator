// 7 · Install: each stage's ACR mod built from its Stage IR with the bundled builder and installed in the game, next
// to the other stage mods (install/). The page shows what the builder needs and, per stage, whether it is
// installed; the builder runs in the background (install_status), its output in the log.
"use strict";

const inst = {
  states: null, // install_states(): requirements, stages, job
  job: null, // install_status() while a job runs
  timer: null,
};

const INST_STATES = {
  installed: ["✓ installed", "inst-ok", "Installed from the Stage IR as it is"],
  outdated: ["● out of date", "inst-old", "Installed, but"],
  none: ["○ not installed", "", "Not in the game"],
  no_ir: ["no Stage IR yet", "muted", "6 · Build makes it"],
};
const INST_WORDS = {
  install: ["Installing", "Installed", "Install failed", "Install stopped"],
  uninstall: ["Uninstalling", "Uninstalled", "Uninstall failed", "Uninstall stopped"],
  check: ["Checking the install", "Checked", "Check failed", "Check stopped"],
  mappings: ["Reading the game's mappings (the game starts and closes)", "Mappings read", "Reading the mappings failed", "Stopped"],
  extract: ["Extracting the host level from the game", "Host level extracted", "Extracting failed", "Stopped"],
};

inst.enter = () => inst.refresh();
inst.select = () => {
  markInstallRows();
  updateInstallButtons();
  showInstallSpec();
};

inst.refresh = async function () {
  let r;
  try {
    r = await api("install_states");
  } catch (e) {
    reportError(e.message);
    return;
  }
  inst.states = r;
  renderInstallReqs(r.requirements);
  renderLostStages(r.lost || []);
  renderInstallLocation(r.location);
  renderInstallStages(r);
  showInstallSpec();
  if (r.job && r.job.running && !inst.timer) {
    inst.job = r.job;
    setBusy(+1);
    inst.timer = setInterval(pollInstall, 1000);
  }
  updateInstallButtons();
};

function installReady() {
  return inst.states && inst.states.requirements.every((q) => q.ok);
}
function installRow(o) {
  return inst.states && inst.states.stages ? inst.states.stages[o.label] : null;
}

function renderInstallReqs(reqs) {
  // folded once everything is there; open while something is missing
  const missing = reqs.filter((q) => !q.ok).length;
  $("inst-reqs-sum").textContent = missing ? `· ${missing} missing` : "· all there";
  $("inst-reqs-sum").classList.toggle("warn", !!missing);
  if (missing) $("inst-reqs-box").open = true;
  $("inst-reqs").replaceChildren(
    ...reqs.map((q) => {
      const li = el(
        "li",
        { className: q.ok ? "ok" : "missing" },
        el("span", { className: "mark", textContent: q.ok ? "✓" : "✗" }),
        el("b", { textContent: q.title }),
        q.detail ? el("span", { className: /^([A-Za-z]:[\\/]|\\\\|\/)/.test(q.detail) ? "muted mono" : "muted", textContent: ` ${q.detail}` }) : null // a path: monospace
      );
      if (!q.ok && q.fix) {
        const b = el("button", { textContent: q.fix === "mappings" ? "Read them" : "Extract", title: q.fix === "mappings" ? "acr-mappings dump: starts the game, reads its types and closes it (a minute or two)" : "mods/stage/build.ps1 -ExtractOnly: the host level and texture templates from the game's files" });
        b.onclick = () => startInstallJob("install_fix", q.fix);
        b.disabled = !!(inst.job && inst.job.running);
        li.append(" ", b);
      }
      if (!q.ok && q.settings) {
        const a = el("a", { href: "#", textContent: "Settings" });
        a.onclick = (e) => {
          e.preventDefault();
          state.showSettings();
        };
        li.append(" ", a);
      }
      if (!q.ok && q.command) li.append(el("div", {}, el("code", { textContent: q.command })));
      return li;
    })
  );
}

// Stages still in the game whose Stage IR is gone (deleted from their project, or the project deleted or moved:
// install.lost_stages). They have no row to remove them from, and every install and uninstall stops on them
function renderLostStages(lost) {
  const box = $("inst-lost");
  box.hidden = !lost.length;
  if (box.hidden) return;
  const one = lost.length === 1;
  const ids = lost.map((s) => s.id);
  const b = el("button", { textContent: "Take out of the game", title: `Take ${ids.join(", ")} out of the game (the other stages stay; the game must be closed)` });
  b.onclick = () => {
    if (confirm(`Take ${ids.join(", ")} out of the game? The other stages stay installed.`)) startInstallJob("uninstall_lost", ids);
  };
  box.replaceChildren(
    el("div", { textContent: `Still in the game, but ${one ? "its" : "their"} Stage IR is gone (the stage or its project was deleted or moved). Nothing can be installed or removed until ${one ? "it is" : "they are"} taken out, or installed again from the project where it is now:` }),
    el("ul", {}, ...lost.map((s) => el("li", {}, el("b", { textContent: s.id }), el("span", { className: "muted mono", textContent: ` ${s.ir}` })))),
    b
  );
}

// The looks a stage's road is drawn with (install.looks_used): each surface stretch has its own, chosen in 2 · Terrain
// (or on its placemark in 1 · Route); shown here, most of the road first. A Stage IR from before the looks per stretch:
// the look of its surface kind, chosen here as before ([install] road_look)
function roadLookPick(o, s) {
  if (s.looks && s.looks.length) {
    const short = (text) => text.split(":")[0];
    const all = s.looks.map((x) => `${x.text} (${x.km.toFixed(1)} km)`).join("\n");
    return el("span", {
      textContent: s.looks.map((x) => short(x.text)).join(", "),
      title: `The road's looks, per surface stretch:\n${all}\nChanged per stretch in 2 · Terrain (Build again to apply)`,
    });
  }
  const looks = (inst.states && inst.states.road_looks) || {};
  const ofSurface = Object.entries(looks).filter(([, by]) => by[s.surface]);
  if (!ofSurface.length) return el("span", { className: "muted", textContent: s.surface ? "—" : "" });
  const short = (text) => text.split(":")[0];
  const styled = ofSurface.find(([, by]) => by[s.surface][0] === s.road_style); // what auto picks (gravel by its surface)
  const auto = s.road_look === "auto" && styled ? short(styled[1][s.surface][1]) : ((inst.states.road_auto || {})[s.surface] || "the builder's").split(",")[0];
  const pick = el(
    "select",
    { title: `The ${s.surface.toLowerCase()} road's look in the game: one of the game's own ${s.surface.toLowerCase()} stages' (also 2 · Terrain's Road look, with the stage's other surfaces). Auto: the builder's own (${(inst.states.road_auto || {})[s.surface] || ""})` },
    el("option", { value: "auto", textContent: `Auto (${auto})` }),
    ...ofSurface.map(([value, by]) => el("option", { value, textContent: short(by[s.surface][1]), title: by[s.surface][1] }))
  );
  pick.value = s.road_look || "auto";
  pick.onclick = (e) => e.stopPropagation(); // not a row click
  pick.onchange = async () => {
    try {
      const r = await api("set_road_look", o.label, s.surface, pick.value);
      inst.states = r;
      renderInstallStages(r);
      updateInstallButtons();
    } catch (e) {
      reportError(e.message);
    }
  };
  return pick;
}

// The location the stages are listed under in the game's menu (install.menu_location)
function renderInstallLocation(loc) {
  const box = $("inst-location");
  box.hidden = !(state.file && loc);
  if (box.hidden) return;
  box.replaceChildren(
    el("span", { className: "muted", textContent: "In the game's menu: " }),
    el("b", { textContent: loc.name || "(no name)" }),
    loc.country ? el("span", {}, " · ", el("span", { className: "flag", textContent: flagOf(loc.country) }), ` ${countryName(loc.country)}`) : "",
    loc.surfaces.length ? el("span", { textContent: ` · ${loc.surfaces.join(" / ")}` }) : "",
    loc.row ? el("span", { className: "muted", title: "The location's row in the game's tables", textContent: ` (row ${loc.row})` }) : "",
    edgePostsBox()
  );
}

// The builder's white posts along both road edges: a check of the road's width, off by default (the project file's
// [install] edge_posts)
function edgePostsBox() {
  const box = el("input", { type: "checkbox", checked: !!(inst.states && inst.states.edge_posts) });
  box.onchange = async () => {
    try {
      const r = await api("set_edge_posts", box.checked);
      inst.states = r;
      renderInstallStages(r);
      updateInstallButtons();
    } catch (e) {
      box.checked = !box.checked;
      reportError(e.message);
    }
  };
  return el(
    "label",
    { className: "inst-posts", title: "White posts along both edges of the road every 50 m, to check its width in the game. They are not real roadside posts. Installed stages: Update" },
    box,
    " Edge posts (check the road's width)"
  );
}

// The selected stage's spec: the file the builder makes its mod from, written by Install
async function showInstallSpec() {
  const box = $("inst-spec");
  const o = state.stage;
  if (!state.file || !o || state.stepNo !== STEP.install) {
    box.hidden = true;
    return;
  }
  let r;
  try {
    r = await api("install_spec", o.label);
  } catch (e) {
    box.hidden = true;
    return;
  }
  if (state.stage !== o) return; // another stage chosen meanwhile
  box.hidden = false;
  $("inst-spec-name").textContent = `${shown(o)}: ${r.path}`;
  $("inst-spec-text").textContent = r.text ?? "Not written yet: Install writes it (from the Stage IR, with the location row and the sky above).";
  $("inst-spec-text").classList.toggle("muted", r.text == null);
}

function renderInstallStages(r) {
  const has = !!(state.file && r.stages);
  $("inst-no-file").hidden = has;
  $("inst-stages").hidden = !has;
  if (!has) return;
  const rows = state.outlines.map((o) => {
    const s = r.stages[o.label] || { state: "none" };
    const [text, cls, title] = INST_STATES[s.state] || [s.state, "", ""];
    const why = s.why ? `${title}: ${s.why.join(", ")}` : title;
    const tr = el(
      "tr",
      {},
      el(
        "td",
        {},
        shown(o),
        s.name && s.name !== shown(o) ? el("span", { className: "muted", title: "Its name in the game's menu", textContent: ` · ${s.name}` }) : ""
      ),
      el(
        "td",
        {},
        s.length_km != null ? `${s.length_km.toFixed(2)} km` : "",
        s.start_narrow_m != null ? el("span", { className: "warn", textContent: " ⚠ start", title: narrowText(s) }) : ""
      ),
      el("td", { textContent: s.surface || "" }),
      el("td", {}, roadLookPick(o, s)),
      el("td", {}, el("code", { textContent: s.acr_id || "" })),
      el("td", { className: cls, textContent: s.error ? "! stage file" : text, title: s.error || why }),
      el("td", { className: "muted", textContent: skyText(s.sky), title: skyTitle(s.sky) }),
      el("td", {}, wxCell(s.weather)), // weather.js
      el("td", { className: "muted", textContent: s.installed_at ? new Date(s.installed_at * 1000).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : "" }),
      el("td", { className: "inst-acts" }, ...rowActions(o, s))
    );
    tr.dataset.label = o.label;
    tr.onclick = () => selectStage(o);
    return tr;
  });
  $("inst-stages").tBodies[0].replaceChildren(...rows);
  markInstallRows();
}

// a stage's own buttons, on its row: Install (Update when out of date) and Remove
function rowActions(o, s) {
  if (s.error) return [];
  if (s.state === "no_ir") return [el("span", { className: "muted small", textContent: "Build first (5)" })];
  const out = [];
  if (s.state === "none" || s.state === "outdated") {
    const b = el("button", {
      className: "primary",
      textContent: s.state === "outdated" ? "Update" : "Install",
      title: `Build ${shown(o)}'s ACR mod from its Stage IR with the bundled builder and install it in the game (the game must be closed)`,
    });
    b.dataset.act = "install";
    b.onclick = (e) => {
      e.stopPropagation();
      if (startsOk([o])) startInstallJob("install", [o.label]);
    };
    out.push(b);
  }
  if (s.state === "installed" || s.state === "outdated") {
    const b = el("button", { textContent: "Remove", title: `Take ${shown(o)} out of the game (the others stay)` });
    b.dataset.act = "remove";
    b.onclick = (e) => {
      e.stopPropagation();
      if (confirm(`Take ${shown(o)} out of the game? The other stages stay installed.`)) startInstallJob("uninstall", [o.label]);
    };
    out.push(b);
  }
  if (s.credits || s.ir_credits) out.push(...creditsButtons(o, s)); // the installed CREDITS.md, else the Stage IR's
  return out;
}

// Credits: the stage's CREDITS.md opened, the one installed beside its files in ~mods (s.credits), else its Stage
// IR's (installed before the credits were written, or not installed); its folder button: the folder shown, the file
// selected
function creditsButtons(o, s) {
  const open = (folder) => async (e) => {
    e.stopPropagation();
    const r = s.credits ? await api("open_credits", s.acr_id, folder) : await api("open_ir_credits", o.stage_id, "", folder);
    if (r && r.error) alert(r.error);
  };
  const where = s.credits ? "the game's ~mods, with the stage's files" : "the Stage IR's folder; Install puts it beside the stage's files in the game";
  const file = el("button", {
    textContent: "Credits",
    title: `Open the stage's CREDITS.md (${where}): who made it, the tool, the design's licence and the open data. Keep it with the stage's files when you share them`,
  });
  file.onclick = open(false);
  const folder = el("button", { textContent: "📁", title: `Show CREDITS.md in its folder (${where})` });
  folder.onclick = open(true);
  return [file, folder];
}

// The sky the builder gives a stage (install.stage_sky): the sun of its start on a summer day at the game's 15:59
function utcText(h) {
  const m = Math.round(Math.abs(h) * 60);
  return `UTC${h < 0 ? "−" : "+"}${Math.floor(m / 60)}${m % 60 ? ":" + String(m % 60).padStart(2, "0") : ""}`;
}

function skyText(k) {
  if (!k) return "host's";
  const d = new Date(k.date + "T12:00:00Z");
  return `${utcText(k.utc_offset)} · ${d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })}`;
}

function skyTitle(k) {
  if (!k) return "No start in the Stage IR: the host level's sky (Wales)";
  const ns = k.lat < 0 ? "S" : "N", ew = k.lon < 0 ? "W" : "E";
  return (
    `The sun at the stage's start, ${Math.abs(k.lat).toFixed(2)}°${ns} ${Math.abs(k.lon).toFixed(2)}°${ew}, ` +
    `on ${k.date} at the game's 15:59 local time (${utcText(k.utc_offset)}: the legal time there, summer time included)`
  );
}

function markInstallRows() {
  for (const tr of $("inst-stages").tBodies[0].rows) tr.classList.toggle("on", !!state.stage && tr.dataset.label === state.stage.label);
}

function updateInstallButtons() {
  const busy = !!(inst.job && inst.job.running);
  const ready = installReady();
  const rows = state.file && inst.states && inst.states.stages ? state.outlines.map(installRow).filter(Boolean) : [];
  const isIn = (s) => s && (s.state === "installed" || s.state === "outdated");
  for (const b of $("inst-stages").querySelectorAll("button[data-act]")) b.disabled = busy || (b.dataset.act === "install" && !ready);
  $("install-all").disabled = busy || !ready || !rows.some((s) => s.state === "none" || s.state === "outdated");
  $("uninstall-all").disabled = busy || !rows.some(isIn);
  $("install-check").disabled = busy || !inst.states || !inst.states.requirements.find((q) => q.key === "game").ok;
  $("install-cancel").hidden = !busy;
  for (const b of document.querySelectorAll("#inst-reqs button, #inst-lost button")) b.disabled = busy;
}

async function startInstallJob(call, ...args) {
  try {
    inst.job = await api(call, ...args);
  } catch (e) {
    $("inst-error").textContent = e.message;
    $("inst-error").hidden = false;
    reportError(e.message);
    return;
  }
  $("inst-error").hidden = true;
  setBusy(+1);
  updateInstallButtons();
  pollInstall();
  inst.timer = setInterval(pollInstall, 1000);
}

async function pollInstall() {
  let j;
  try {
    j = await window.pywebview.api.install_status();
  } catch (_) {
    return;
  }
  if (!j) return;
  inst.job = j;
  const words = INST_WORDS[j.kind] || [j.kind, "Done", "Failed", "Stopped"];
  const o = state.outlines.find((x) => x.stage_id === j.stage);
  const done = j.steps.filter((s) => s.status === "done").length;
  $("inst-progress").hidden = !j.running;
  if (j.running) {
    const what = `${o ? shown(o) + ": " : ""}${j.step || "…"}`;
    setStatus(`${j.cancelling ? "Stopping: " : ""}${words[0]}: ${what} (step ${Math.min(done + 1, j.steps.length)}/${j.steps.length})`);
    $("inst-bar").style.width = `${((done / Math.max(1, j.steps.length)) * 100).toFixed(0)}%`;
    $("inst-progress-text").textContent = what;
  }
  updateInstallButtons();
  if (j.running) return;
  clearInterval(inst.timer);
  inst.timer = null;
  setBusy(-1);
  let msg = { done: words[1], failed: words[2], cancelled: words[3] }[j.state] || j.state;
  if (j.kind === "check" && j.state === "done") msg = j.exit_code === 3 ? "Out of date: other stage mods changed since the install. Install again (Install all, or Update stage)" : "The install is current";
  setStatus(`${msg} in ${j.seconds} s${j.error ? `: ${j.error}` : ""}`);
  $("inst-error").textContent = j.error ? `${j.error} (the log has the builder's output)` : "";
  $("inst-error").hidden = !j.error;
  await inst.refresh();
}

// a stage whose start is narrower than the build's rule (install.start_min_width): the game may not start it (#90)
function narrowText(s) {
  return `The road at the start is ${s.start_narrow_m.toFixed(2)} m wide: under 4.5 m the game may not start the stage. Widen it in Route (W) or move the start, then Update.`;
}
function startsOk(list) {
  const narrow = list.filter((o) => (installRow(o) || {}).start_narrow_m != null);
  if (!narrow.length) return true;
  const lines = narrow.map((o) => `${shown(o)}: ${installRow(o).start_narrow_m.toFixed(2)} m`).join("\n");
  return confirm(`The road at the start is narrower than 4.5 m:\n${lines}\n\nThe game may not start these stages. Install anyway?`);
}

window.addEventListener("pywebviewready", () => {
  $("install-all").onclick = () => {
    const todo = state.outlines.filter((o) => {
      const s = installRow(o);
      return s && (s.state === "none" || s.state === "outdated");
    });
    if (todo.length && startsOk(todo)) startInstallJob("install", todo.map((o) => o.label));
  };
  $("uninstall-all").onclick = () => {
    const todo = state.outlines.filter((o) => {
      const s = installRow(o);
      return s && (s.state === "installed" || s.state === "outdated");
    });
    if (todo.length && confirm(`Take ${todo.length} stage${todo.length > 1 ? "s" : ""} of ${state.file.location.name || state.file.location.id} out of the game?`))
      startInstallJob("uninstall", todo.map((o) => o.label));
  };
  $("install-check").onclick = () => startInstallJob("install_check");
  $("install-cancel").onclick = async () => {
    await window.pywebview.api.install_cancel();
    pollInstall();
  };
  $("inst-settings").onclick = (e) => {
    e.preventDefault();
    state.showSettings();
  };
});
