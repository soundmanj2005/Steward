/* Profile > Password and recovery: change the password (personal or the shared one), reset it
   without the current one, and set up the ways to reset a forgotten password (email code,
   security questions, authenticator app). Uses app.js helpers ($, api, banner, esc) when called;
   app.js calls initRecovery() once and peers.js calls loadRecovery() with the profile. */
"use strict";

let RECOV = null;

async function loadRecovery() {
  try { RECOV = await api("/api/me/recovery"); } catch { return; }
  const card = $("#pw-card");
  card.hidden = RECOV.mode === "open";
  if (card.hidden) return;
  $("#pw-user").value = RECOV.username || "steward";
  const shared = RECOV.mode === "password";
  $("#pw-sub").textContent = shared
    ? "Everyone shares one password until you add personal sign-ins. Change it here, and set up how you'd reset it if you forget it."
    : "Change your password, and set up how you'd reset it if you forget it.";
  $("#pw-shared-note").hidden = !shared;
  $("#pw-shared-note").innerHTML = shared
    ? (RECOV.app_password
      ? "You're using a password set in Steward, so <code>STEWARD_PASSWORD</code> in .env or the Unraid template isn't used. To go back to it, run <code>python -m app.users reset-shared</code> on the server."
      : "Right now the password is <code>STEWARD_PASSWORD</code> from .env or the Unraid template. Changing it here replaces that one (it stays in the file but is no longer used). Everyone else gets signed out.")
    : "";

  const rows = [];
  const emailOk = RECOV.smtp && RECOV.email;
  rows.push(`<li><div><strong>Email me a code</strong>
      <small class="${emailOk ? "good" : ""}">${emailOk ? `✓ Ready. Codes go to ${esc(RECOV.email)}, the email on your profile above.`
        : !RECOV.email ? "Add your email to your profile above."
        : "Steward can't send email yet: add STEWARD_SMTP_HOST, STEWARD_SMTP_USER and STEWARD_SMTP_PASSWORD to .env (or the Unraid template) and restart."}</small></div></li>`);
  const n = RECOV.questions.length;
  rows.push(`<li><div><strong>Security questions</strong>
      <small class="${n ? "good" : ""}">${n ? `✓ Set: ${RECOV.questions.map(esc).join(" · ")}` : "Not set up."}</small></div>
      <button class="btn" type="button" id="sq-edit">${n ? "Change" : "Set up"}</button></li>`);
  rows.push(`<li><div><strong>Authenticator app or recovery code</strong>
      <small class="${RECOV.totp ? "good" : ""}">${RECOV.totp ? "✓ Ready. Uses your authenticator app, or one of your recovery codes." : "Turn on the authenticator app under Two-step sign-in above to use this too."}</small></div></li>`);
  $("#recov-list").innerHTML = rows.join("");
  $("#sq-edit").onclick = openQuestions;
  renderMfa();
}

/* ---------------- Two-step sign-in (optional): authenticator app and/or emailed codes ---------------- */
function renderMfa() {
  const m = RECOV.mfa;
  const mailNote = !m.smtp
    ? "Steward can't send email yet: add STEWARD_SMTP_HOST, STEWARD_SMTP_USER and STEWARD_SMTP_PASSWORD to .env (or the Unraid template) and restart."
    : !m.email_to ? "Add your email to your profile above first." : `Codes go to ${esc(m.email_to)}, the email on your profile.`;
  const rows = [
    `<li><div><strong>Authenticator app</strong>
      <small class="${m.totp ? "good" : ""}">${m.totp ? "✓ On. Signing in asks for the 6-digit code from your app."
        : "Off. Works with Google Authenticator, Microsoft Authenticator, 1Password, Authy and others, even with no signal."}</small></div>
      <button class="btn" type="button" id="mfa-totp">${m.totp ? "Turn off" : "Set up"}</button></li>`,
    `<li><div><strong>Email me a code</strong>
      <small class="${m.email ? "good" : ""}">${m.email ? `✓ On. ${mailNote}` : `Off. ${mailNote}`}</small></div>
      <button class="btn" type="button" id="mfa-email" ${!m.email && (!m.smtp || !m.email_to) ? "disabled" : ""}>${m.email ? "Turn off" : "Set up"}</button></li>`,
  ];
  if (m.on) {
    rows.push(`<li><div><strong>Recovery codes</strong>
      <small>${m.recovery_left} left. Each one works once in place of a code, if you lose your phone or email stops working.</small></div>
      <button class="btn" type="button" id="mfa-codes">New codes</button></li>`);
  }
  $("#mfa-list").innerHTML = rows.join("");
  $("#mfa-h").textContent = m.on ? "Two-step sign-in (on)" : "Two-step sign-in (optional, off)";
  $("#mfa-totp").onclick = () => (m.totp ? mfaOff("totp") : mfaTotpSetup());
  $("#mfa-email").onclick = () => (m.email ? mfaOff("email") : mfaEmailSetup());
  $("#mfa-codes") && ($("#mfa-codes").onclick = mfaNewCodes);
}

const MFA_PW = `<label>Your current password <input id="mfa-pw" class="input" type="password" autocomplete="current-password" required></label>`;
function mfaPanel(html, onsubmit) {
  const f = $("#mfa-form");
  f.innerHTML = html;
  f.hidden = false;
  f.onsubmit = async (e) => {
    e.preventDefault();
    const btn = f.querySelector("button[type=submit]");
    if (btn) btn.disabled = true;
    try { await onsubmit(); } catch (err) { banner(esc(err.message), 6000); } finally { if (btn) btn.disabled = false; }
  };
  f.querySelector("[data-cancel]")?.addEventListener("click", mfaClose);
  f.scrollIntoView({ block: "nearest" });
  f.querySelector("input")?.focus();
}
function mfaClose() { const f = $("#mfa-form"); f.hidden = true; f.innerHTML = ""; }
const mfaButtons = (label) => `<div class="filters wide"><button class="btn btn-primary" type="submit">${label}</button>
  <button class="btn" type="button" data-cancel>Cancel</button></div>`;

function mfaShowCodes(codes, lead) {
  if (!codes) { mfaClose(); banner(lead + " Your recovery codes still work.", 5000); return loadRecovery(); }
  mfaPanel(`<p class="good wide">✓ ${esc(lead)}</p>
    <p class="card-sub wide">Save these recovery codes somewhere safe (a password manager is ideal). Each one works once in place of a code:</p>
    <pre class="code wide">${codes.map(esc).join("\n")}</pre>
    <div class="filters wide"><button class="btn btn-primary" type="submit">I saved them</button></div>`, async () => { mfaClose(); loadRecovery(); });
}

function mfaTotpSetup() {
  mfaPanel(`<p class="card-sub wide">Type your password to start. Steward then shows a QR code to scan.</p>${MFA_PW}${mfaButtons("Continue")}`, async () => {
    const s = await api("/api/me/2fa/setup", { method: "POST", body: JSON.stringify({ password: $("#mfa-pw").value }) });
    mfaPanel(`<div class="tfa-box wide">${s.qr_svg ? `<div class="qr">${s.qr_svg}</div>` : ""}
      <div><ol class="tips"><li>Open your authenticator app and add an account by scanning this code${s.qr_svg ? "" : " (or typing the key)"}.</li>
        <li>Or type this key: <code class="key">${esc(s.secret)}</code></li><li>Enter the 6-digit code it shows.</li></ol>
        <label>Code from the app <input id="mfa-code" class="input short-input" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="123456" required></label>
      </div></div>${mfaButtons("Turn on")}`, async () => {
      const r = await api("/api/me/2fa/enable", { method: "POST", body: JSON.stringify({ code: $("#mfa-code").value }) });
      mfaShowCodes(r.recovery_codes, "The authenticator app is on. Other devices were signed out.");
    });
  });
}

function mfaEmailSetup() {
  mfaPanel(`<p class="card-sub wide">Steward emails a code to ${esc(RECOV.mfa.email_to || "")} to make sure it arrives.</p>${MFA_PW}${mfaButtons("Send a code")}`, async () => {
    await api("/api/me/2fa/email/send", { method: "POST", body: JSON.stringify({ password: $("#mfa-pw").value }) });
    mfaPanel(`<p class="card-sub wide">Sent. Check your email (and spam) for the 6-digit code.</p>
      <label>Code from the email <input id="mfa-code" class="input short-input" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="123456" required></label>
      ${mfaButtons("Turn on")}`, async () => {
      const r = await api("/api/me/2fa/email/enable", { method: "POST", body: JSON.stringify({ code: $("#mfa-code").value }) });
      mfaShowCodes(r.recovery_codes, "Email codes are on. Other devices were signed out.");
    });
  });
}

function mfaOff(kind) {
  const what = kind === "totp" ? "the authenticator app" : "email codes";
  const other = kind === "totp" ? RECOV.mfa.email : RECOV.mfa.totp;
  mfaPanel(`<p class="card-sub wide">Turn off ${what}? ${other ? "The other way stays on." : "Two-step sign-in will be off: your password alone opens Steward, and your recovery codes stop working."}</p>
    ${MFA_PW}${mfaButtons("Turn off")}`, async () => {
    await api(kind === "totp" ? "/api/me/2fa/disable" : "/api/me/2fa/email/disable", { method: "POST", body: JSON.stringify({ password: $("#mfa-pw").value }) });
    mfaClose();
    banner(`Turned off ${what}.`, 4000);
    loadRecovery();
  });
}

function mfaNewCodes() {
  mfaPanel(`<p class="card-sub wide">New recovery codes replace all the old ones.</p>${MFA_PW}${mfaButtons("Make new codes")}`, async () => {
    const r = await api("/api/me/2fa/codes", { method: "POST", body: JSON.stringify({ password: $("#mfa-pw").value }) });
    mfaShowCodes(r.recovery_codes, "New recovery codes made; the old ones no longer work.");
  });
}

function openQuestions() {
  const choices = RECOV.choices, have = RECOV.questions;
  const opts = (sel) => choices.map((q) => `<option ${q === sel ? "selected" : ""}>${esc(q)}</option>`).join("")
    + `<option value="__own" ${sel && !choices.includes(sel) ? "selected" : ""}>Write my own question…</option>`;
  $("#sq-rows").innerHTML = Array.from({ length: RECOV.how_many }, (_, i) => {
    const sel = have[i] || choices[i];
    const own = sel && !choices.includes(sel);
    return `<div class="sq-row">
      <label>Question ${i + 1} <select class="select sq-q">${opts(sel)}</select></label>
      <label class="sq-custom" ${own ? "" : "hidden"}>Your question <input class="input sq-own" maxlength="150" value="${own ? esc(sel) : ""}"></label>
      <label>Answer <input class="input sq-a" autocomplete="off" spellcheck="false" required></label>
    </div>`;
  }).join("");
  $$("#sq-rows .sq-q").forEach((s) => s.onchange = () => {
    const own = s.closest(".sq-row").querySelector(".sq-custom");
    own.hidden = s.value !== "__own";
    if (!own.hidden) own.querySelector("input").focus();
  });
  $("#sq-clear").hidden = !have.length;
  $("#sq-pw").value = "";
  $("#sq-form").hidden = false;
  $("#sq-form").scrollIntoView({ block: "nearest" });
  $("#sq-rows .sq-a").focus();
}

async function saveQuestions(items) {
  RECOV = await api("/api/me/recovery/questions", { method: "PUT", body: JSON.stringify({ password: $("#sq-pw").value, items }) });
  $("#sq-form").hidden = true;
  $("#sq-pw").value = "";
  loadRecovery();
}

function initRecovery() {
  $("#sq-cancel").onclick = () => { $("#sq-form").hidden = true; };
  $("#sq-form").onsubmit = async (e) => {
    e.preventDefault();
    const items = [...$$("#sq-rows .sq-row")].map((r) => {
      const sel = r.querySelector(".sq-q").value;
      return { q: sel === "__own" ? r.querySelector(".sq-own").value.trim() : sel, a: r.querySelector(".sq-a").value };
    });
    if (items.some((x) => !x.a.trim())) return banner("Answer all three questions.", 5000);
    if (!$("#sq-pw").value) return banner("Type your current password to save.", 5000);
    try { await saveQuestions(items); banner("Security questions saved.", 4000); }
    catch (err) { banner(esc(err.message), 6000); }
  };
  $("#sq-clear").onclick = async () => {
    if (!$("#sq-pw").value) { banner("Type your current password first.", 5000); $("#sq-pw").focus(); return; }
    try { await saveQuestions([]); banner("Security questions removed.", 4000); }
    catch (err) { banner(esc(err.message), 6000); }
  };

  $("#pw-form").onsubmit = async (e) => {
    e.preventDefault();
    if ($("#pw-new").value !== $("#pw-new2").value) return banner("The two new passwords don't match.", 5000);
    try {
      await api("/api/me/password", { method: "POST", body: JSON.stringify({ current: $("#pw-cur").value, new: $("#pw-new").value }) });
      banner("Password changed. Other devices were signed out.", 5000);
      e.target.reset();
      loadRecovery();
    } catch (err) { banner(esc(err.message), 6000); }
  };

  $("#pw-forgot").onclick = () => {
    const box = $("#pw-reset");
    box.hidden = false;
    $("#pw-forgot").hidden = true;
    const close = () => { box.hidden = true; box.innerHTML = ""; $("#pw-forgot").hidden = false; };
    StewardReset.mount(box, {
      username: RECOV?.username || "",
      cancelLabel: "Cancel",
      noneHelp: RECOV?.mode === "password"
        ? "<p>Nothing is set up to reset it yet, and setting that up needs your current password. Change <code>STEWARD_PASSWORD</code> on the server instead (and run <code>python -m app.users reset-shared</code> if you set a password in Steward).</p>"
        : "<p>Nothing is set up to reset it yet, and setting that up needs your current password. Ask the owner to set a new one under Settings &gt; People.</p>",
      onCancel: close,
      onDone: () => {
        try { sessionStorage.setItem("steward-next", "#profile"); } catch {}
        location.href = "/login";   // a reset signs you out everywhere, this browser too
      },
    });
  };
}
