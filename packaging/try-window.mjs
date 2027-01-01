// Tries the app's window, open on the project in examples/la_fauge.zip, through its browser's debugging port
// (WebView2 on Windows, Qt WebEngine on Linux):
//
//   node packaging/try-window.mjs <port> <screenshot.png>
//
// The page loads all its files, Python answers it, the project shows, and each step opens without a script error.
// It asks nothing of the map's servers: they may not answer. The window is left open, with nothing going on in it.
import { writeFileSync } from "node:fs";

const [port, picture] = process.argv.slice(2);
const pause = (ms) => new Promise((done) => setTimeout(done, ms));

async function until(what, seconds, ask) {
  const end = Date.now() + seconds * 1000;
  for (;;) {
    const got = await ask().catch((e) => void (until.last = e));
    if (got) return got;
    if (Date.now() > end) throw new Error(`${what}: not within ${seconds} s ${until.last ?? ""}`);
    await pause(250);
  }
}

const target = await until("the window's page", 90, async () => {
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  return pages.find((p) => p.type === "page" && p.url.startsWith("http://127.0.0.1"));
});
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((open, fail) => Object.assign(socket, { onopen: open, onerror: fail }));

const errors = [];
const waiting = new Map();
socket.onmessage = ({ data }) => {
  const { id, method, params, result, error } = JSON.parse(data);
  if (method === "Runtime.exceptionThrown") {
    const e = params.exceptionDetails;
    errors.push(`${e.exception?.description ?? e.text} (${e.url ?? ""}:${e.lineNumber})`);
  }
  if (!waiting.has(id)) return;
  const [done, fail] = waiting.get(id);
  waiting.delete(id);
  if (error) fail(new Error(error.message));
  else done(result);
};
let sent = 0;
function send(method, params = {}) {
  return new Promise((done, fail) => {
    waiting.set(++sent, [done, fail]);
    setTimeout(() => fail(new Error(`${method}: no answer`)), 20_000).unref();
    socket.send(JSON.stringify({ id: sent, method, params }));
  });
}
async function page(expression) {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
}
async function shot() {
  const { data } = await send("Page.captureScreenshot");
  writeFileSync(picture, Buffer.from(data, "base64"));
}

const failed = [];
function check(what, ok, more = "") {
  console.log(`${ok ? "ok  " : "FAIL"} ${what} ${more}`);
  if (!ok) failed.push(what);
}

await send("Runtime.enable"); // gives the errors from before too
try {
  const info = await until("Python's answer", 60, () => page("window.pywebview?.api?.info?.()"));
  check("Python answers the page", !info.error && info.app.name, JSON.stringify(info.error ?? info.app.version));
  await page(`document.getElementById("welcome-dialog").close()`);
  const stages = await until("the project", 60, () => page("document.querySelectorAll('#tree .node.stage').length"));
  check("the project shows", stages === 4, `${stages} stages`);

  for (const font of ["Inter", "JetBrains Mono"]) {
    const faces = await page(`document.fonts.load("700 16px '${font}'").then((f) => f.length, () => 0)`);
    check(`the font ${font}`, faces > 0);
  }
  for (let n = 1; n <= 8; n++) {
    await page(`document.querySelector('#steps .step[data-step="${n}"]').click()`);
    await pause(1000);
    check(`step ${n}`, await page(`document.querySelector('#steps .step[data-step="${n}"]').classList.contains("on")`));
  }
  await page(`document.querySelector('#steps .step[data-step="1"]').click()`);
  await pause(1000);
  await until("the end of what the steps asked of Python", 60, () => page(`document.getElementById("spinner").hidden`));
  const missing = await page(`performance.getEntriesByType("resource")
    .filter((r) => r.name.startsWith(location.origin + "/") && r.responseStatus >= 400).map((r) => r.name)`);
  check("all of the page's files are there", !missing.length, missing.join(" "));
  check("no script error", !errors.length, errors.join("\n     "));
} finally {
  await shot().catch((e) => console.log(`no screenshot: ${e.message}`));
}
socket.close();
if (failed.length) {
  console.log(`failed: ${failed.join(", ")}`);
  process.exit(1);
}
