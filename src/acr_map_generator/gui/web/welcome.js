// The welcome card: once after the app is installed or updated (Api.welcome), a thank-you, how to credit a stage that
// is shown or published, and a word on supporting the app. It can be closed after a 5 second countdown (the button
// and Esc wait), then it is not shown again until the next version (Api.welcome_seen).
"use strict";
const WELCOME_WAIT = 5; // s before it can be closed
let welcomeClosed = Promise.resolve(); // a question asked as the app starts waits for the card (askRestore, #542)

async function showWelcome(openUrl) {
  let closed;
  welcomeClosed = new Promise((done) => (closed = done)); // set before the first await: the project opens meanwhile
  let w;
  try {
    w = await api("welcome");
  } catch {
    w = null;
  }
  if (!w) return closed();
  const d = $("welcome-dialog");
  const close = $("welcome-close");
  const text = $("welcome-close-text");
  const fill = close.querySelector(".fill");
  $("welcome-title").textContent = `ACR Map Generator ${w.version}`;
  $("welcome-sub").textContent = t("welcome.install");
  $("welcome-kofi").onclick = openUrl("https://ko-fi.com/studio42");
  $("welcome-sponsors").onclick = openUrl("https://github.com/sponsors/icq4ever");
  let left = WELCOME_WAIT;
  const tick = () => {
    close.disabled = left > 0;
    text.textContent = left > 0 ? t("welcome.closeIn", { count: left }) : t("common.close");
    fill.style.width = `${((WELCOME_WAIT - left) / WELCOME_WAIT) * 100}%`;
  };
  // Esc waits for the countdown too: its key as well, the browser sends no cancel event before the page's first click
  d.addEventListener("cancel", (e) => left > 0 && e.preventDefault());
  d.addEventListener("keydown", (e) => e.key === "Escape" && left > 0 && e.preventDefault());
  close.onclick = () => {
    if (left > 0) return;
    d.close();
  };
  // closed with the button, or with Esc once the countdown is over
  const seen = () => {
    api("welcome_seen").catch(() => {});
    closed();
  };
  d.addEventListener("close", seen, { once: true });
  tick();
  d.showModal();
  d.focus(); // not the first link: Enter must not open a support page
  const timer = setInterval(() => {
    left -= 1;
    tick();
    if (left <= 0) {
      clearInterval(timer);
      close.focus();
    }
  }, 1000);
}
