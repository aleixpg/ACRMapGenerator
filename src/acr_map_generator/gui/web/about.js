"use strict";
// --- About: the terms of use and the software used, each with its licence (scripts/make_licences.py makes both files) ---
async function openAbout() {
  $("about-terms").open = false;
  $("about-dialog").showModal();
  const list = $("about-software");
  if (list.childElementCount) return;
  try {
    const all = await (await fetch("licences.json")).json();
    list.replaceChildren(...all.map(licenceEntry));
  } catch {
    list.textContent = t("about.failed");
  }
}
// one of the list: its text is put in when it is first opened
function licenceEntry(x) {
  const box = el("details", {}, el("summary", {}, el("b", { textContent: x.name }), el("span", { className: "muted", textContent: x.licence })));
  box.ontoggle = () => {
    if (box.childElementCount > 1) return;
    box.append(...markdownNodes(`<${x.url}>`), el("pre", { textContent: x.text || t("about.noText") }));
  };
  return box;
}
// in English, the text that applies
async function drawTerms() {
  const box = $("about-terms").querySelector("div");
  if (!$("about-terms").open || box.childElementCount) return;
  try {
    const answer = await fetch("TERMS.md");
    if (!answer.ok) throw new Error(answer.status);
    box.replaceChildren(...markdownNodes((await answer.text()).replace(/^# .*/, "")));
  } catch {
    box.textContent = t("about.failed");
  }
}
$("about-terms").ontoggle = drawTerms;
