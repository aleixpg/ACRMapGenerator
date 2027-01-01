// The account on ACRMG Hub, in Settings (#hub-account), of ACR Map Generator and of ACRMG Hub: log in (in the system's
// browser), change the name shown, log out, delete the account. The Python side is gui/common.py, core/account.py.
const hubAccount = { state: null, part: "", said: null, busy: false, timer: null, changed: null };
// changed: (loggedInNow) => the app's own part of it, told when another account, or none, is logged in

const ACCOUNT_FAILURES = ["offline", "browser", "late", "bad_code", "bad_name", "login_needed", "login_again"];
// "too_many" is not a key: i18next takes _many for a plural
const accountFailure = (code) => t(code === "too_many" ? "account.failed.wait" : `account.failed.${ACCOUNT_FAILURES.includes(code) ? code : "answer"}`);
const accountName = (a) => (a.name ? `${a.name} (${a.handle})` : a.handle);

hubAccount.show = async function () {
  hubAccount.part = "";
  hubAccount.said = null;
  await hubAccount.call("account_state");
  if (hubAccount.state && hubAccount.state.account) await hubAccount.call("account_refresh");
};

// what a call came to; said: () => a line under it, told again when the language changes
hubAccount.call = async function (name, ...args) {
  try {
    const r = await api(name, ...args);
    const before = hubAccount.state;
    hubAccount.state = r;
    const id = (s) => (s && s.account ? s.account.id : null);
    const now = !!(before && before.login && before.login.state !== "done" && r.login && r.login.state === "done");
    if (hubAccount.changed && (now || !before || id(before) !== id(r))) setTimeout(() => hubAccount.changed(now));
    // not reached while only looking: who is logged in is known all the same
    if (r.failed && !(name === "account_refresh" && r.failed !== "login_needed")) hubAccount.said = { error: true, text: () => accountFailure(r.failed) };
    hubAccount.draw();
    hubAccount.watch();
    return r;
  } catch (e) {
    hubAccount.said = { error: true, text: () => e.message };
    hubAccount.draw();
    return null;
  }
};

// while the browser has the login: looked at each second
hubAccount.watch = function () {
  const login = hubAccount.state.login;
  if (hubAccount.timer || !login || !["waiting", "checking"].includes(login.state)) return;
  hubAccount.timer = setTimeout(async () => {
    hubAccount.timer = null;
    const r = await hubAccount.call("account_state");
    if (!r || !r.login) return;
    if (r.login.state === "cancelled") hubAccount.said = { text: () => t("account.cancelled") };
    if (r.login.state === "failed") hubAccount.said = { error: true, text: () => accountFailure(r.login.failed) };
    hubAccount.draw();
  }, 1000);
};

// a button's call: the buttons wait for it, and what was said before goes
hubAccount.press = async function (name, ...args) {
  if (hubAccount.busy) return null;
  hubAccount.busy = true;
  hubAccount.said = null;
  hubAccount.draw();
  const r = await hubAccount.call(name, ...args);
  hubAccount.busy = false;
  if (r && !r.failed) {
    hubAccount.part = "";
    if (r.deleted) hubAccount.said = { text: () => t("account.deleted") };
    if ("told" in r) hubAccount.said = { text: () => t(r.told ? "account.loggedOut" : "account.loggedOutHere") };
  } else if (r && ["login_needed", "login_again"].includes(r.failed)) hubAccount.part = "";
  hubAccount.draw();
  return r;
};

hubAccount.draw = function () {
  const box = $("hub-account");
  const s = hubAccount.state;
  const own = s && s.account;
  const typed = $("hub-account-name"); // a redraw keeps what is being typed
  const typing = typed && document.activeElement === typed;
  const button = (key, onclick, className = "") => el("button", { type: "button", className, textContent: t(key), disabled: hubAccount.busy, onclick });
  const open = (part) => () => {
    hubAccount.part = part;
    hubAccount.said = null;
    hubAccount.draw();
    if (part === "name") $("hub-account-name").focus();
  };
  const login = () => hubAccount.press("account_login", document.documentElement.lang);
  const out = [];
  const actions = (...buttons) => out.push(el("div", { className: "actions" }, ...buttons));
  const waits = s && s.login && ["waiting", "checking"].includes(s.login.state) ? s.login.state : "";
  if (s) out.push(el("p", { className: "small", textContent: own ? accountName(own) : t("account.none") }));
  if (waits) {
    out.push(el("p", { className: "small", textContent: t(waits === "waiting" ? "account.waiting" : "account.checking") }));
    if (waits === "waiting") actions(button("account.cancel", () => hubAccount.press("account_cancel")));
  } else if (own && hubAccount.part === "name") {
    const input = el("input", { type: "text", id: "hub-account-name", maxLength: 40, spellcheck: false, autocomplete: "off", value: typed ? typed.value : own.name || "" });
    const send = () => hubAccount.press("account_rename", input.value);
    input.onkeydown = (e) => {
      if (e.key !== "Enter" || e.isComposing) return;
      e.preventDefault(); // it would close Settings
      send();
    };
    out.push(el("label", { className: "small" }, el("span", { textContent: t("account.name") }), input));
    out.push(el("p", { className: "muted small", textContent: t("account.name.help", { handle: own.handle }) }));
    actions(button("account.cancel", open("")), button("account.ok", send, "primary"));
  } else if (own && hubAccount.part === "delete") {
    out.push(el("p", { className: "warning small", textContent: t("account.delete.ask", { name: accountName(own) }) }));
    actions(button("account.cancel", open("")), button("account.delete.ok", () => hubAccount.press("account_delete")));
  } else if (own) {
    const again = s.failed === "login_again" ? button("account.login", login) : null;
    actions(button("account.delete", open("delete")), button("account.rename", open("name")), button("account.logout", () => hubAccount.press("account_logout")), again);
  } else if (s) actions(button("account.login", login));
  const said = hubAccount.said;
  if (said) out.push(el("p", { className: said.error ? "error small" : "small", textContent: said.text() }));
  box.replaceChildren(...out);
  if (typing && $("hub-account-name")) $("hub-account-name").focus();
};

onLanguage(() => hubAccount.state && hubAccount.draw());
