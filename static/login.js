"use strict";
(() => {
  try { const t = localStorage.getItem("steward-theme"); if (t) document.documentElement.dataset.themePref = t; } catch {}
  let ticket = null;
  let shared = false;   // true when Steward uses the one STEWARD_PASSWORD instead of personal sign-ins
  const $ = (s) => document.querySelector(s);
  const show = (m) => { $("#err").textContent = m; $("#err").hidden = !m; };

  async function post(path, body) {
    let r;
    try {
      r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), credentials: "same-origin" });
    } catch {
      throw new Error("Can't reach Steward. Check your connection and try again.");
    }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || j.message || (r.status >= 500 ? "Steward hit a problem. Try again in a moment." : "Something went wrong"));
    return j;
  }
  // Go back to the tab you were on (a #hash inside Steward), never to another address
  const done = () => {
    let next = "";
    try { next = sessionStorage.getItem("steward-next") || location.hash; sessionStorage.removeItem("steward-next"); } catch {}
    location.replace("/" + (next.startsWith("#") ? next : ""));
  };
  const busy = (btn, on, label) => { btn.disabled = on; btn.textContent = label; };
  const field = (id) => $("#" + id);

  let usernameRequired = true;
  function showStep(n) {
    $("#step1").hidden = n !== 1; $("#step2").hidden = n !== 2; $("#step3").hidden = n !== 3;
    if (n === 3) { $("#lead").textContent = "Reset your password."; return; }
    $("#lead").textContent = n === 2 ? "One more step." : shared ? "Type Steward's password to see your money." : "Sign in to see your money.";
    (n === 2 ? field("code") : shared || field("username").value ? field("password") : field("username")).focus();
  }

  // Show / hide password
  $("#show-pw").onclick = () => {
    const pw = field("password"), on = pw.type === "password";
    pw.type = on ? "text" : "password";
    $("#show-pw").textContent = on ? "Hide" : "Show";
    $("#show-pw").setAttribute("aria-pressed", String(on));
    pw.focus();
  };
  const caps = (e) => { if (e.getModifierState) $("#caps").hidden = !e.getModifierState("CapsLock"); };
  field("password").addEventListener("keydown", caps);
  field("password").addEventListener("keyup", caps);
  field("password").addEventListener("blur", () => { $("#caps").hidden = true; });

  $("#step1").onsubmit = async (e) => {
    e.preventDefault(); show(""); $("#ok").hidden = true;
    const username = field("username").value.trim(), password = field("password").value;
    if (!shared && !username) { show("Type your username."); field("username").focus(); return; }
    if (!password) { show("Type your password."); field("password").focus(); return; }
    busy($("#go1"), true, "Signing in…");
    try {
      const r = await post("/api/auth/login", { username, password });
      if (r.need_code) { ticket = r.ticket; field("code").value = ""; codeStep(r); showStep(2); }
      else done();
    } catch (err) { show(err.message); field("password").select(); }
    finally { busy($("#go1"), false, "Sign in"); }
  };

  $("#step2").onsubmit = async (e) => {
    e.preventDefault(); show("");
    if (!field("code").value.trim()) { show(canEmail ? "Type the 6-digit code." : "Type the code from your authenticator app."); field("code").focus(); return; }
    busy($("#go2"), true, "Checking…");
    try { await post("/api/auth/totp", { ticket, code: field("code").value.trim() }); done(); }
    catch (err) {
      show(err.message); field("code").select();
      if (/sign in again/i.test(err.message)) { field("password").value = ""; showStep(1); }
    }
    finally { busy($("#go2"), false, "Continue"); }
  };
  // Which second step this sign-in uses: the authenticator app, an emailed code, or either
  let canEmail = false, emailHint = "";
  function codeStep(r) {
    canEmail = !!r.email; emailHint = r.email_hint || "";
    const viaMail = r.email && !r.totp;
    $("#code-label").textContent = viaMail ? "6-digit code from your email" : "6-digit code from your authenticator app";
    $("#code-note").textContent = viaMail
      ? (r.sent ? `We emailed a code to ${emailHint}. It works for 10 minutes. ` : "") + "Email not arriving? Type one of your recovery codes instead (like 3fa9c-07b1e)."
      : "Lost your phone? Type one of your recovery codes instead (like 3fa9c-07b1e).";
    $("#send-code").hidden = !r.email;
    $("#send-code").textContent = viaMail ? "Email me a new code" : "Email me a code instead";
    if (r.send_error) show(r.send_error);
  }
  $("#send-code").onclick = async () => {
    show(""); $("#ok").hidden = true;
    busy($("#send-code"), true, "Sending…");
    try {
      await post("/api/auth/code/email", { ticket });
      $("#ok").textContent = `Code sent to ${emailHint}. Check your email (and spam).`; $("#ok").hidden = false;
      $("#code-label").textContent = "6-digit code from your email or authenticator app";
      field("code").focus();
    } catch (err) {
      show(err.message);
      if (/sign in again/i.test(err.message)) { field("password").value = ""; showStep(1); }
    }
    finally { busy($("#send-code"), false, "Email me a new code"); }
  };

  $("#forgot-btn").onclick = () => {
    show(""); $("#ok").hidden = true;
    showStep(3);
    StewardReset.mount($("#step3"), {
      username: shared ? "" : field("username").value.trim(),
      askUsername: usernameRequired,
      noneHelp: $(mode === "password" ? "#forgot-shared" : "#forgot-users").outerHTML,
      onCancel: () => showStep(1),
      onDone: () => {
        field("password").value = "";
        showStep(1);
        $("#ok").textContent = "Password changed. Sign in with the new one.";
        $("#ok").hidden = false;
      },
    });
  };
  // In the Steward phone app, go back to its own page to type a different server address
  if (/StewardApp/.test(navigator.userAgent)) {
    $("#change-server").hidden = false;
    $("#change-server").onclick = () => { location.href = "http://localhost/?change=1"; };
  }
  $("#back").onclick = () => { ticket = null; show(""); $("#ok").hidden = true; field("password").value = ""; showStep(1); };

  // With only STEWARD_PASSWORD set there is no username: keep the field for password
  // managers, but hide it and fill in a fixed name so they save one entry for this site.
  let mode = "users";
  fetch("/api/auth/me", { credentials: "same-origin" }).then((r) => r.json()).then((me) => {
    mode = me.mode;
    if (me.signed_in) { done(); return; }   // still signed in on this device: go straight in
    if (me.mode === "open") $("#forgot-btn").hidden = true;
    if (me.mode !== "password") return;
    if (me.username_required) return;
    usernameRequired = false;   // STEWARD_USERNAME is set: ask for both, like personal sign-ins
    shared = true;
    field("username").value = "steward";
    $("#user-field").hidden = true;
    showStep(1);
  }).catch(() => {});

  if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
