"use strict";
// --- Export a pack (8 · Install): the project's built stages in one signed file, for others to install and drive
// (export/stage_pack.py, docs/acrmgpack.md) ---
const pack = { plan: null, job: null, timer: null, off: new Set(), hub: null }; // off: the stages unticked, by id; hub: pack_hub's

// a problem in the app's language ({code, stage, values, text}); one without a code as it came
function packProblem(p) {
  if (!p.code) return p.text;
  const text = t(`pack.problem.${p.code}`, p.values);
  return p.stage ? `${p.stage}: ${text}` : text;
}

pack.open = async function () {
  if (anyEdits()) {
    if (!confirm(t("pack.save.confirm"))) return;
    await saveFile();
    if (anyEdits()) return; // not saved (cancelled or failed)
  }
  try {
    pack.plan = await api("pack_plan");
  } catch (e) {
    return reportError(e.message);
  }
  pack.job = null; // what an earlier export wrote is not this one's
  pack.off = new Set();
  $("pk-email").checked = false;
  for (const r of document.getElementsByName("pk-access")) {
    r.checked = r.value === (pack.plan.supporter ? pack.plan.access : "free");
    r.onchange = () => pack.draw();
  }
  pack.draw();
  if (!$("pack-dialog").open) $("pack-dialog").showModal();
};

pack.chosen = () => pack.plan.stages.filter((s) => !s.problem && !pack.off.has(s.id)).map((s) => s.id);

pack.access = () => document.querySelector("[name=pk-access]:checked").value;

pack.draw = function () {
  const p = pack.plan;
  if (!p) return;
  const j = pack.job;
  const running = !!(j && j.running);
  $("pk-problem").hidden = !p.problem;
  $("pk-problem").textContent = p.problem ? packProblem(p.problem) : "";
  $("pk-stages").replaceChildren(
    ...p.stages.map((s) => {
      const box = el("input", { type: "checkbox", checked: !s.problem && !pack.off.has(s.id), disabled: running || !!s.problem });
      box.onchange = () => {
        pack.off[box.checked ? "delete" : "add"](s.id);
        pack.draw();
      };
      const note = s.problem ? packProblem(s.problem) : s.stale ? t("pack.stale") : "";
      const row = el("label", { className: s.problem ? "off" : "" }, box);
      row.append(
        el("span", { className: "pk-code", textContent: s.folder.toUpperCase() }),
        el("span", { className: "pk-name", textContent: s.name }),
        el("span", { className: `pk-note ${s.problem ? "muted" : "warning"}`, textContent: note }),
      );
      return row;
    }),
  );
  $("pk-email-row").hidden = !p.email;
  $("pk-email").disabled = running;
  $("pk-access").disabled = running;
  $("pk-access").hidden = !p.supporter;
  const free = !p.supporter || pack.access() === "free";
  const own = "Personal use only"; // a pack's while it is for supporters only (core/stage.py PERSONAL)
  const licence = (name) => (LICENCE_KEYS[name] ? `${name} (${t(`route.licence.${LICENCE_KEYS[name]}.short`)})` : name);
  $("pk-sealed").hidden = free;
  $("pk-licence").hidden = !p.licence;
  $("pk-licence").textContent = t(free || p.licence === own ? "pack.licence" : "pack.licence.supporter", {
    licence: licence(p.licence),
    now: licence(own),
  });
  $("pk-progress").hidden = !running;
  if (running) {
    const [done, total] = j.progress || [0, 0];
    $("pk-bar").style.width = `${total ? ((100 * done) / total).toFixed(0) : 0}%`;
    $("pk-progress-text").textContent = total ? t("pack.writing", { done: fmtBytes(done), total: fmtBytes(total) }) : t("pack.reading");
  }
  const failed = j && j.state === "failed" ? packProblem(j.problem) : j && j.state === "cancelled" ? t("pack.cancelled") : "";
  $("pk-error").hidden = !failed;
  $("pk-error").textContent = failed;
  const r = j && j.result;
  $("pk-result").hidden = !r;
  if (r) {
    $("pk-done").textContent = t(r.same ? "pack.done.same" : "pack.done", { revision: r.revision, size: fmtBytes(r.bytes) });
    $("pk-path").textContent = r.path;
    $("pk-sha").textContent = r.sha256;
    $("pk-nologo").hidden = r.logo;
    $("pk-private").hidden = !r.private.length;
    $("pk-private").textContent = r.private.length ? t("pack.private", { files: r.private.join(", ") }) : "";
    $("pk-share").hidden = !(pack.hub && pack.hub.opens);
    $("pk-get-hub").hidden = !(pack.hub && pack.hub.opens === false);
  }
  const k = p.key;
  drawKeyState("pk-key-state", k);
  $("pk-key").disabled = running;
  $("pk-stop").hidden = !running;
  $("pk-close").disabled = running;
  $("pk-export").disabled = anyJob() || !!p.problem || !!k.error || !pack.chosen().length;
};

pack.fail = function (e) {
  $("pk-error").textContent = e.message;
  $("pk-error").hidden = false;
  reportError(e.message);
};

pack.export = async function () {
  if (!(await authorKey.ready())) return;
  let j;
  try {
    j = await api("pack_export", pack.chosen(), $("pk-email").checked && !!pack.plan.email, pack.access());
  } catch (e) {
    return pack.fail(e);
  }
  if (!j) return; // no folder chosen
  pack.job = j;
  setBusy(+1);
  pack.jobChanged();
  pack.timer = setInterval(pack.poll, 500);
};

// whether ACRMG Hub is there to open the file: asked again when the window is back in front, as it may be installed meanwhile
pack.lookForHub = async function () {
  if (!$("pack-dialog").open || !(pack.job && pack.job.result)) return;
  try {
    pack.hub = await api("pack_hub");
  } catch (_) {
    pack.hub = null; // not known: Show in its folder is there
  }
  pack.draw();
};

pack.jobChanged = function () {
  pack.draw();
  updateInstallButtons();
  updateBuildButtons();
  updateFetchButtons();
};

pack.poll = async function () {
  let j;
  try {
    j = await window.pywebview.api.pack_status();
  } catch (_) {
    return;
  }
  if (!j || !pack.timer) return;
  pack.job = j;
  if (!j.running) {
    clearInterval(pack.timer);
    pack.timer = null;
    setBusy(-1);
    if (j.result) setStatus(t(j.result.same ? "pack.done.same" : "pack.done", { revision: j.result.revision, size: fmtBytes(j.result.bytes) }));
    try {
      pack.plan = await api("pack_plan");
    } catch (_) {}
    if (j.result && !pack.plan.key.backed_up) setTimeout(() => confirm(t("pack.key.backup.ask")) && authorKey.backup(), 300);
  }
  pack.jobChanged();
  pack.lookForHub();
};

// --- the author's key (Settings): made, backed up, taken from a backup (core/signing.py) ---
const authorKey = { state: null };

// the key's state as a line, here and in Settings
function drawKeyState(id, k) {
  const named = k.fingerprint ? t("pack.key.state", { key: k.fingerprint }) : t("pack.key.locked");
  const state = k.missing ? t("pack.key.missing", { key: k.missing, folder: k.folder }) : k.fingerprint || k.locked ? `${named} · ${t(k.backed_up ? "pack.key.backedUp" : "pack.key.notBackedUp")}` : t("pack.key.none");
  $(id).textContent = k.error || state;
  $(id).className = `small ${k.error ? "error" : k.missing || (k.fingerprint && !k.backed_up) ? "warning" : ""}`;
}

authorKey.show = async function () {
  try {
    authorKey.draw(await api("key_state"));
  } catch (e) {
    authorKey.fail(e);
  }
};

authorKey.draw = function (k) {
  authorKey.state = k;
  $("st-key-error").hidden = true;
  drawKeyState("st-key-state", k);
  $("st-key-make").hidden = !!(k.fingerprint || k.locked || k.error);
  $("st-key-backup").hidden = !k.fingerprint;
  $("st-key-folder").textContent = k.fingerprint || k.locked ? k.folder : "";
  if (pack.plan) {
    pack.plan.key = k; // the export dialog under Settings
    pack.draw();
  }
};

authorKey.fail = function (e) {
  $("st-key-error").textContent = e.message;
  $("st-key-error").hidden = false;
  if (pack.plan) $("pk-error").textContent = e.message;
  if (pack.plan) $("pk-error").hidden = false;
  reportError(e.message);
};

// a password asked for: of the new key, twice (may be empty), else of one there is. null: cancelled
authorKey.password = (heading, help, { fresh = false, wrong = false } = {}) =>
  new Promise((done) => {
    const d = $("key-dialog");
    let answer = null;
    const says = (key) => {
      $("key-error").hidden = !key;
      $("key-error").textContent = key ? t(key) : "";
    };
    $("key-heading").textContent = heading;
    $("key-help").textContent = help;
    $("key-pass").value = $("key-again").value = "";
    $("key-again-row").hidden = $("key-never").hidden = !fresh;
    says(wrong ? "pack.key.wrong" : "");
    $("key-ok").onclick = (e) => {
      e.preventDefault(); // Enter too: it presses this button
      if (fresh && $("key-pass").value !== $("key-again").value) return says("pack.key.notSame");
      answer = $("key-pass").value;
      d.close();
    };
    $("key-cancel").onclick = () => d.close();
    d.addEventListener(
      "close",
      () => {
        $("key-pass").value = $("key-again").value = "";
        done(answer);
      },
      { once: true },
    );
    d.showModal();
    $("key-pass").focus();
  });

// a call that may want a password: asked until it is right. The key's state; null: cancelled, or failed (said)
authorKey.run = async function (heading, first, withPassword) {
  try {
    let r = await first();
    for (let wrong = false; r && r.password; wrong = true) {
      const p = await authorKey.password(heading, r.file || "", { wrong });
      if (p === null) return null;
      r = await withPassword(p);
    }
    if (r) authorKey.draw(r);
    return r;
  } catch (e) {
    authorKey.fail(e);
    return null;
  }
};

authorKey.make = async function () {
  const gone = (authorKey.state || pack.plan.key).missing;
  if (gone && !confirm(t("pack.key.missing.ask", { key: gone }))) return null;
  const p = await authorKey.password(t("pack.key.make"), t("pack.key.make.help"), { fresh: true });
  if (p === null) return null;
  const r = await authorKey.run("", () => api("key_make", p, !!gone));
  if (r) setStatus(t("pack.key.made"));
  return r;
};

authorKey.backup = async function () {
  const r = await authorKey.run("", () => api("key_backup"));
  if (r) setStatus(t(r.same_drive ? "pack.key.saved.sameDrive" : "pack.key.saved"));
  if (r && r.same_drive) alert(t("pack.key.saved.sameDrive"));
};

authorKey.restore = async function () {
  const again = (p) => api("key_restore", p);
  const r = await authorKey.run(t("pack.key.restore"), () => again(null), again);
  if (r) setStatus(t(r.restored ? "pack.key.restored" : "pack.key.same"));
};

// before a pack is signed: the key made when there is none, its password once while the app runs
authorKey.ready = async function (key = pack.plan.key) {
  const k = (authorKey.state = key);
  if (!k.fingerprint && !k.locked) return !!(await authorKey.make());
  if (!k.locked) return true;
  return !!(await authorKey.run(t("pack.key.unlock"), async () => ({ password: true }), (p) => api("key_unlock", p)));
};

window.addEventListener("pywebviewready", () => {
  $("pack-open").onclick = () => pack.open();
  $("pk-export").onclick = () => pack.export();
  $("pk-stop").onclick = () => window.pywebview.api.pack_cancel();
  $("pk-show").onclick = () => api("pack_show").catch(pack.fail);
  $("pk-share").onclick = () => api("pack_share").catch(pack.fail);
  $("pk-get").onclick = () => window.pywebview.api.open_url(pack.hub.url);
  window.addEventListener("focus", pack.lookForHub);
  $("pk-key").onclick = () => state.showSettings();
  $("st-key-make").onclick = () => authorKey.make();
  $("st-key-backup").onclick = () => authorKey.backup();
  $("st-key-restore").onclick = () => authorKey.restore();
  // Esc does not close it while a pack is written (its Cancel stops that first)
  $("pack-dialog").addEventListener("cancel", (e) => pack.job && pack.job.running && e.preventDefault());
});
