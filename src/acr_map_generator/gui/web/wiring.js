"use strict";
// --- wiring ---
// projects where they went before 0.5.0 (the app's folder itself): moving them into Projects is asked once
async function askOldProjects() {
  const o = await api("old_projects");
  if (!o) return;
  const d = $("old-projects-dialog");
  const n = o.projects.length;
  const gb = o.bytes / 1e9;
  const size = gb >= 0.1 ? `${gb.toFixed(1)} GB` : `${Math.max(1, Math.round(o.bytes / 1e6))} MB`;
  $("op-what").textContent = `Move ${n} project${n > 1 ? "s" : ""} (${o.projects.join(", ")}; ${size}) into ${o.folder}?`;
  d.returnValue = "";
  const answer = await new Promise((done) => {
    d.addEventListener("close", () => done(d.returnValue), { once: true });
    d.showModal();
  });
  if (answer !== "move" && answer !== "leave") return; // closed (Esc): asked again next time
  try {
    const r = await api("move_old_projects", answer === "move");
    state.info.initial_file = r.initial_file;
    if (answer === "move") setStatus(`Projects moved to ${r.folder}${r.notes.length ? ` (${r.notes.join("; ")})` : ""}`);
  } catch (e) {
    reportError(e.message);
  }
}

window.addEventListener("pywebviewready", async () => {
  addBackgrounds();
  state.info = await api("info");
  $("gravel").replaceChildren(...state.info.gravels.map((g) => el("option", { value: g, textContent: g })));
  $("gravel").onchange = () => {
    state.opts.gravel = $("gravel").value;
    if (state.stage) loadPreview();
  };
  $("open").onclick = async () => {
    if (!leaveOk()) return;
    try {
      await openFile(await api("choose_file"));
    } catch (e) {
      reportError(e.message);
    }
  };
  $("fetch-stage").onclick = () => state.stage && startFetch([state.stage.label]);
  $("fetch-all").onclick = () => startFetch(state.outlines.filter((o) => fetchNeed(o.label) !== "current").map((o) => o.label));
  $("fetch-cancel").onclick = () => api("build_cancel");
  wireProjects();
  for (const b of document.querySelectorAll("#steps .step")) b.onclick = () => setStep(+b.dataset.step);
  // the app's name, version, links and the About box
  const app = state.info.app || {};
  const repo = app.repository || "https://github.com/icq4ever/ACRMapGenerator";
  const openUrl = (url) => (e) => {
    e.preventDefault();
    window.pywebview.api.open_url(url);
  };
  $("app-name").textContent = `${app.name || "ACR Map Generator"}${app.version ? ` v${app.version}` : ""}`;
  $("app-github").onclick = openUrl(repo);
  // a newer release (core/update.py), asked once as the app starts; nothing when the check is off or offline
  api("check_update")
    .then((u) => {
      if (!u) return;
      const a = $("app-update");
      a.textContent = `v${u.latest} is out`;
      a.title = `A new version, ${u.name}, is out (this one is v${u.current}): what is new, and where to download it`;
      const rels = u.releases || [];
      a.onclick = (e) => {
        e.preventDefault();
        $("update-title").textContent = `ACR Map Generator v${u.latest} is out`;
        $("update-summary").textContent =
          `This one is v${u.current}.` + (rels.length > 1 ? ` What is new in the ${rels.length} releases since:` : " What is new:");
        $("update-notes").replaceChildren(
          ...rels.flatMap((r) => [
            el("h3", {}, r.name || `v${r.version}`, el("span", { className: "date", textContent: r.date || "" })),
            ...markdownNodes(r.notes),
          ]),
        );
        $("update-dialog").showModal();
      };
      $("update-open").onclick = () => {
        window.pywebview.api.open_url(u.url);
        $("update-dialog").close();
      };
      a.hidden = false;
    })
    .catch(() => {});
  $("about-title").textContent = $("app-name").textContent;
  $("about-summary").textContent = app.summary || "";
  $("about-author").textContent = app.author || "";
  $("about-repo").textContent = repo.replace(/^https?:\/\//, "");
  $("about-repo").onclick = openUrl(repo);
  $("about-notices").onclick = openUrl(`${repo}/blob/main/THIRD_PARTY_NOTICES.md`);
  if (app.license) $("about-license").textContent = app.license;
  $("about").onclick = () => $("about-dialog").showModal();
  $("about-close").onclick = () => $("about-dialog").close();
  $("update-close").onclick = () => $("update-dialog").close();
  closeOnBackdrop($("update-dialog"));
  closeOnBackdrop($("about-dialog"));
  $("one-colour").checked = view.oneColour;
  $("uniform-colour").value = view.colour;
  $("uniform-colour").hidden = !view.oneColour;
  const recolour = () => {
    $("uniform-colour").hidden = !view.oneColour;
    $("colour-hint").textContent = view.oneColour ? "" : "each stage: click its colour";
    saveView();
    if (state.file) {
      buildTree();
      markSelected();
      drawOverview();
    }
  };
  $("one-colour").onchange = () => {
    view.oneColour = $("one-colour").checked;
    recolour();
  };
  $("uniform-colour").oninput = () => {
    view.colour = $("uniform-colour").value;
    recolour();
  };
  $("save").onclick = saveFile;
  $("loc-apply").onclick = () => state.file && applyLocation();
  for (const id of ["loc-name", "loc-desc", "author-name", "author-email", "author-url"]) {
    $(id).onchange = applyLocation; // when the field is left
    $(id).oninput = () => ($("save").disabled = false); // Save applies what is typed
    $(id).onkeydown = (e) => {
      if (e.key === "Enter" && e.target.tagName === "INPUT") e.target.blur();
    };
  }
  const applyPlace = async () => {
    const o = state.stage;
    if (!o || $("stage-place").value.trim() === placeOf(o)) return;
    try {
      await api("set_place", o.label, $("stage-place").value);
      await refreshOutline(o);
      setStatus(`${codeOf(o)}: place ${placeOf(o) || "(none)"} · Save to write it into the file`);
    } catch (e) {
      reportError(e.message);
    }
  };
  $("stage-place").onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") e.target.blur();
    if (e.key === "Escape") $("stage-place-list").hidden = true;
  };
  // Suggest: names from the places at the stage's ends (Start – Finish, as rally stages are named), to pick from
  $("stage-place-suggest").onclick = async () => {
    const o = state.stage,
      list = $("stage-place-list");
    if (!o) return;
    setStatus(`${codeOf(o)}: asking OpenStreetMap for the places at its start and finish…`);
    try {
      const r = await api("stage_names", o.label);
      if (r.error) return reportError(r.error);
      if (!r.names.length) return setStatus(`${codeOf(o)}: no village or town found at its start or finish`);
      setStatus("");
      list.replaceChildren(
        ...r.names.map((n) => {
          const li = el("li", { textContent: n });
          li.onmousedown = (e) => {
            e.preventDefault();
            list.hidden = true;
            $("stage-place").value = n;
            applyPlace();
          };
          return li;
        }),
      );
      list.hidden = false;
      placeUnder(list, $("stage-place"));
    } catch (e) {
      reportError(e.message);
    }
  };
  document.addEventListener("mousedown", (e) => {
    if (!e.target.closest("#stage-place-list, #stage-place-suggest")) $("stage-place-list").hidden = true;
  });
  // the list stays put on the screen: a scroll of the panel under it closes it
  document.addEventListener("scroll", (e) => e.target.closest && !e.target.closest("#stage-place-list") && ($("stage-place-list").hidden = true), true);
  $("stage-place").onchange = applyPlace;
  $("osm-to-marks").onclick = osmToMarks;
  $("edit").onclick = () => toggleEdit();
  $("revert").onclick = revertStage;
  // the preview button opens and closes it; pressed while it is open (however it was closed)
  $("show-toml").onclick = () => ($("toml-panel").hidden ? showToml() : ($("toml-panel").hidden = true));
  $("close-toml").onclick = () => ($("toml-panel").hidden = true);
  new MutationObserver(() => $("show-toml").classList.toggle("on", !$("toml-panel").hidden)).observe($("toml-panel"), {
    attributes: true,
    attributeFilter: ["hidden"],
  });
  await askOldProjects(); // before a project is opened: it may be one of them
  if (state.info.initial_file) {
    try {
      setStatus(`Opening ${state.info.initial_file.split(/[\/]/).pop()}…`);
      await openFile(await api("open_file", state.info.initial_file));
    } catch (e) {
      reportError(e.message);
    }
  }
});
