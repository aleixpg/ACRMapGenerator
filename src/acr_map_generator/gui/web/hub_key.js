// The author's key on ACRMG Hub, in Settings under the account (#hub-key): registered once after the login, reported
// lost or stolen, the packs on the hub signed again with a new one. The Python side is gui/api.py hub_key_*.
const hubKey = { state: null, said: null, busy: false };

const HUB_KEY_FAILURES = ["login_again", "key_taken", "too_many_keys", "key_not_active", "not_signed"];
const hubKeyFailure = (code) => (HUB_KEY_FAILURES.includes(code) ? t(`account.key.failed.${code}`) : accountFailure(code));

// a call, the buttons waiting for it; its answer, null when it failed (said)
hubKey.call = async function (name, ...args) {
  hubKey.busy = true;
  hubKey.said = null;
  hubKey.draw();
  let r = null;
  try {
    r = await api(name, ...args);
    if (r.failed) hubKey.said = { error: true, code: r.failed, text: () => hubKeyFailure(r.failed) };
    else hubKey.state = r;
  } catch (e) {
    hubKey.said = { error: true, text: () => e.message };
  }
  hubKey.busy = false;
  hubKey.draw();
  if (r && r.failed === "login_needed") hubAccount.call("account_state");
  return r && !r.failed ? r : null;
};

hubAccount.changed = async function (loggedInNow) {
  hubKey.state = hubKey.said = null;
  if (!hubAccount.state.account) return hubKey.draw();
  const s = await hubKey.call("hub_key_state");
  if (s && loggedInNow && !s.here) hubKey.register(); // what the login was for
};

hubKey.register = async function () {
  if (!(await authorKey.ready(hubKey.state.key))) return;
  if (!(await hubKey.call("hub_key_register"))) return;
  hubKey.said = { text: () => t("account.key.registered") };
  hubKey.draw();
};

hubKey.stolen = async function () {
  if (confirm(t("account.key.stolen.ask")) && (await hubKey.call("hub_key_end", null, "revoked"))) hubKey.another();
};

// a new key in place of one reported, then registered
hubKey.another = async function () {
  const p = await authorKey.password(t("account.key.new"), t("pack.key.make.help"), { fresh: true });
  if (p === null) return;
  const k = await authorKey.run("", () => api("key_replace", p));
  if (!k) return;
  Object.assign(hubKey.state, { key: k, here: null }); // not there yet: when registering fails, the button for it stays
  await hubKey.register();
};

hubKey.end = async function (key, how) {
  if (confirm(t(`account.key.other.${how}.ask`, { key: key.fingerprint }))) await hubKey.call("hub_key_end", key.public_key, how === "lost" ? "former" : "revoked");
};

hubKey.again = async function () {
  if (!(await authorKey.ready(hubKey.state.key))) return;
  if (!(await hubKey.call("hub_sign_again"))) return;
  hubKey.said = { text: () => t("account.key.again.done") };
  hubKey.draw();
};

hubKey.draw = function () {
  const s = hubKey.state;
  const button = (key, onclick, className = "") => el("button", { type: "button", className, textContent: t(key), disabled: hubKey.busy, onclick });
  const line = (text, className = "small") => el("p", { className, textContent: text });
  const out = [];
  if (s) {
    const ended = s.here === "former" || s.here === "revoked";
    out.push(line(t(ended ? "account.key.ended" : s.here ? "account.key.here" : "account.key.not"), ended ? "warning small" : "small"));
    out.push(el("div", { className: "actions" }, ended ? button("account.key.new", hubKey.another, "primary") : s.here ? button("account.key.stolen", hubKey.stolen) : button("account.key.register", hubKey.register, "primary")));
    if (s.again.length) {
      out.push(line(t("account.key.again", { names: s.again.map((p) => `${p.name} (${p.revision})`).join(", ") }), "warning small"));
      if (s.here === "active") out.push(el("div", { className: "actions" }, button("account.key.again.do", hubKey.again, "primary")));
    }
    for (const k of s.others) {
      out.push(line(t("account.key.other", { key: k.fingerprint })), line(t("account.key.other.help"), "muted small"));
      out.push(el("div", { className: "actions" }, button("account.key.other.lost", () => hubKey.end(k, "lost")), button("account.key.other.stolen", () => hubKey.end(k, "stolen"))));
    }
  }
  const said = hubKey.said;
  if (said) out.push(line(said.text(), said.error ? "error small" : "small"));
  if (said && said.code === "login_again") out.push(el("div", { className: "actions" }, button("account.login", () => hubAccount.press("account_login", document.documentElement.lang))));
  $("hub-key").replaceChildren(...out);
};

onLanguage(() => hubKey.draw());
