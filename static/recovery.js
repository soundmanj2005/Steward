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
  if (!shared) {
    rows.push(`<li><div><strong>Authenticator app or recovery code</strong>
        <small class="${RECOV.totp ? "good" : ""}">${RECOV.totp ? "✓ Ready. Uses your two-step sign-in app, or one of its recovery codes." : "Turn on two-step sign-in above to use this too."}</small></div></li>`);
  }
  $("#recov-list").innerHTML = rows.join("");
  $("#sq-edit").onclick = openQuestions;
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
