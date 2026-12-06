// 5 · Install: each stage's ACR mod built from its Stage IR with the bundled builder and installed in the game, next
// to the other stage mods (install.py). The page shows what the builder needs, the project's options and, per stage,
// whether it is installed; the builder runs in the background (install_status), its output in the log.
"use strict";

const inst = {
  states: null, // install_states(): requirements, settings, options, stages
  job: null, // install_status() while a job runs
  timer: null,
};

const INST_STATES = {
  installed: ["✓ installed", "inst-ok", "Installed from the Stage IR as it is"],
  outdated: ["● out of date", "inst-old", "Installed, but"],
  none: ["○ not installed", "", "Not in the game"],
  no_ir: ["no Stage IR yet", "muted", "4 · Build makes it"],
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
  renderInstallStages(r);
  renderInstallOptions(r);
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
  $("inst-reqs").replaceChildren(
    ...reqs.map((q) => {
      const li = el(
        "li",
        { className: q.ok ? "ok" : "missing" },
        el("span", { className: "mark", textContent: q.ok ? "✓" : "✗" }),
        el("b", { textContent: q.title }),
        q.detail ? el("span", { className: "muted", textContent: ` ${q.detail}` }) : null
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

function renderInstallStages(r) {
  const has = !!(state.file && r.stages);
  $("inst-no-file").hidden = has;
  $("inst-stages").hidden = !has;
  $("inst-options-box").hidden = !has;
  if (!has) return;
  const rows = state.outlines.map((o) => {
    const s = r.stages[o.label] || { state: "none" };
    const [text, cls, title] = INST_STATES[s.state] || [s.state, "", ""];
    const why = s.why ? `${title}: ${s.why.join(", ")}` : title;
    const tr = el(
      "tr",
      {},
      el("td", { textContent: shown(o) }),
      el("td", {}, el("code", { textContent: s.acr_id || "" })),
      el("td", { className: cls, textContent: s.error ? "! stage file" : text, title: s.error || why }),
      el("td", { className: "muted", textContent: s.installed_at ? new Date(s.installed_at * 1000).toLocaleString() : "" })
    );
    tr.dataset.label = o.label;
    tr.onclick = () => selectStage(o);
    return tr;
  });
  $("inst-stages").tBodies[0].replaceChildren(...rows);
  markInstallRows();
}

function markInstallRows() {
  for (const tr of $("inst-stages").tBodies[0].rows) tr.classList.toggle("on", !!state.stage && tr.dataset.label === state.stage.label);
}

function renderInstallOptions(r) {
  if (!r.options) return;
  const o = r.options,
    d = r.defaults;
  $("inst-row").value = o.location_row || "";
  $("inst-row").placeholder = d.location_row;
  const opt = (value, text) => el("option", { value, textContent: text });
  $("inst-template").replaceChildren(opt("", "by surface"), ...r.templates.map((t) => opt(t, t)));
  $("inst-template").value = o.template || "";
  $("inst-sky").replaceChildren(opt("", "the host level's"), ...r.skies.map((t) => opt(t, t + (t === d.sky ? " (the country's)" : ""))));
  $("inst-sky").value = o.sky || "";
}

function updateInstallButtons() {
  const busy = !!(inst.job && inst.job.running);
  const ready = installReady();
  const rows = state.file && inst.states && inst.states.stages ? state.outlines.map(installRow).filter(Boolean) : [];
  const sel = state.stage ? installRow(state.stage) : null;
  const isIn = (s) => s && (s.state === "installed" || s.state === "outdated");
  $("install-stage").disabled = busy || !ready || !sel || sel.state === "no_ir" || !!sel.error;
  $("install-stage").textContent = sel && sel.state === "outdated" ? "Update stage" : "Install stage";
  $("install-all").disabled = busy || !ready || !rows.some((s) => s.state === "none" || s.state === "outdated");
  $("uninstall-stage").disabled = busy || !isIn(sel);
  $("uninstall-all").disabled = busy || !rows.some(isIn);
  $("install-check").disabled = busy || !inst.states || !inst.states.requirements.find((q) => q.key === "game").ok;
  $("install-cancel").hidden = !busy;
  $("inst-options-apply").disabled = busy;
  $("inst-options-default").disabled = busy;
  for (const b of $("inst-reqs").querySelectorAll("button")) b.disabled = busy;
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

window.addEventListener("pywebviewready", () => {
  $("install-stage").onclick = () => state.stage && startInstallJob("install", [state.stage.label]);
  $("install-all").onclick = () => {
    const todo = state.outlines.filter((o) => {
      const s = installRow(o);
      return s && (s.state === "none" || s.state === "outdated");
    });
    if (todo.length) startInstallJob("install", todo.map((o) => o.label));
  };
  $("uninstall-stage").onclick = () => {
    const o = state.stage;
    if (o && confirm(`Take ${shown(o)} out of the game? The other stages stay installed.`)) startInstallJob("uninstall", [o.label]);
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
  const setOptions = async (options) => {
    try {
      const r = await api("set_install_options", options);
      inst.states = r;
      renderInstallStages(r);
      renderInstallOptions(r);
      updateInstallButtons();
      setStatus(options ? "Options applied: the stages installed before show out of date until installed again" : "Options back to the defaults");
    } catch (e) {
      reportError(e.message);
    }
  };
  $("inst-options-apply").onclick = () => setOptions({ location_row: $("inst-row").value.trim(), template: $("inst-template").value, sky: $("inst-sky").value });
  $("inst-options-default").onclick = () => setOptions(null);
});
