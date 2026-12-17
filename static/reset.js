/* Forgot-password flow, used on the sign-in page and on Profile > Password and recovery.
   StewardReset.mount(el, { username, askUsername, noneHelp, onDone, onCancel }) draws the steps in el:
   1. who (only when askUsername), 2. pick how to prove it's you, 3. prove it, 4. new password.
   Talks only to /api/auth/reset/*. Self-contained: no helpers from app.js. */
"use strict";
window.StewardReset = (() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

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

  function mount(el, opts = {}) {
    let username = opts.username || "", methods = [], method = null, ticket = null;
    const id = (s) => el.querySelector(`[data-r="${s}"]`);

    function frame(inner, { back = true } = {}) {
      el.innerHTML = `<div class="reset-flow">
        <p class="err reset-err" data-r="err" role="alert" aria-live="assertive" hidden></p>
        ${inner}
        ${back ? `<button class="back reset-back" type="button" data-r="cancel">${opts.cancelLabel || "Back to sign in"}</button>` : ""}
      </div>`;
      const c = id("cancel");
      if (c) c.onclick = () => opts.onCancel?.();
      const first = el.querySelector("input:not([type=radio]), input[type=radio]:checked, button.btn-primary");
      first?.focus();
    }
    const err = (m) => { const e = id("err"); if (e) { e.textContent = m; e.hidden = !m; } };
    const busy = (btn, on, label) => { btn.disabled = on; btn.textContent = label; };

    function askWho() {
      frame(`<form data-r="who" novalidate>
          <p class="reset-lead">Type your username and Steward will show the ways you can prove it's you.</p>
          <div class="field"><label for="r-user">Username</label>
            <input id="r-user" class="input" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" value="${esc(username)}"></div>
          <button class="btn btn-primary" type="submit" data-r="go">Continue</button>
        </form>`);
      id("who").onsubmit = async (e) => {
        e.preventDefault(); err("");
        username = el.querySelector("#r-user").value.trim();
        if (!username) { err("Type your username."); return; }
        await loadOptions(id("go"));
      };
    }

    async function loadOptions(btn) {
      if (btn) busy(btn, true, "Checking…");
      try {
        const r = await post("/api/auth/reset/options", { username });
        methods = r.methods || [];
      } catch (e) { err(e.message); if (btn) busy(btn, false, "Continue"); return; }
      if (!methods.length) return none();
      if (methods.length === 1) return prove(methods[0]);
      pick();
    }

    function none() {
      frame(`<p class="reset-lead">${opts.askUsername ? "There's no way to reset the password for that username here. Check the spelling, or:" : "Nothing is set up yet to reset this password here."}</p>
        <div class="reset-help">${opts.noneHelp || ""}</div>`);
    }

    function pick() {
      frame(`<form data-r="pick" novalidate>
          <fieldset class="reset-methods"><legend>How do you want to prove it's you?</legend>
          ${methods.map((m, i) => `<label class="reset-method"><input type="radio" name="r-method" value="${i}" ${i === 0 ? "checked" : ""}> ${esc(m.label)}</label>`).join("")}
          </fieldset>
          <button class="btn btn-primary" type="submit">Continue</button>
        </form>`);
      id("pick").onsubmit = (e) => {
        e.preventDefault();
        prove(methods[Number(el.querySelector("input[name=r-method]:checked").value)]);
      };
    }

    function prove(m) {
      method = m;
      const other = methods.length > 1 ? `<button class="back" type="button" data-r="other">Try another way</button>` : "";
      if (m.kind === "email") {
        frame(`<form data-r="prove" novalidate>
            <p class="reset-lead">${esc(m.label)}. It works for 15 minutes.</p>
            <button class="btn" type="button" data-r="send">Send the code</button>
            <p class="note" data-r="sent" role="status"></p>
            <div class="field"><label for="r-code">6-digit code from the email</label>
              <input id="r-code" class="input" inputmode="numeric" autocomplete="one-time-code" maxlength="7" spellcheck="false"></div>
            <button class="btn btn-primary" type="submit" data-r="go">Continue</button>
            ${other}
          </form>`);
        id("send").onclick = async () => {
          err(""); busy(id("send"), true, "Sending…");
          try {
            await post("/api/auth/reset/email", { username });
            id("sent").textContent = "Sent. Check your inbox (and spam) for an email from Steward.";
            busy(id("send"), false, "Send a new code");
            el.querySelector("#r-code").focus();
          } catch (e) { err(e.message); busy(id("send"), false, "Send the code"); }
        };
      } else if (m.kind === "questions") {
        frame(`<form data-r="prove" novalidate>
            <p class="reset-lead">Answer your security questions. Capitals, spaces and punctuation don't matter.</p>
            ${m.questions.map((q, i) => `<div class="field"><label for="r-a${i}">${esc(q)}</label>
              <input id="r-a${i}" class="input r-answer" autocomplete="off" spellcheck="false"></div>`).join("")}
            <button class="btn btn-primary" type="submit" data-r="go">Continue</button>
            ${other}
          </form>`);
      } else {
        frame(`<form data-r="prove" novalidate>
            <div class="field"><label for="r-code">6-digit code from your authenticator app</label>
              <input id="r-code" class="input" inputmode="numeric" autocomplete="one-time-code" maxlength="11" spellcheck="false">
              <p class="note">Lost your phone? Type one of your recovery codes instead (like 3fa9c-07b1e). It's used up.</p></div>
            <button class="btn btn-primary" type="submit" data-r="go">Continue</button>
            ${other}
          </form>`);
      }
      if (id("other")) id("other").onclick = pick;
      id("prove").onsubmit = async (e) => {
        e.preventDefault(); err("");
        const body = { username, method: m.kind };
        if (m.kind === "questions") {
          body.answers = [...el.querySelectorAll(".r-answer")].map((x) => x.value);
          if (body.answers.some((a) => !a.trim())) { err("Answer every question."); return; }
        } else {
          body.code = el.querySelector("#r-code").value.trim();
          if (!body.code) { err("Type the code."); el.querySelector("#r-code").focus(); return; }
        }
        busy(id("go"), true, "Checking…");
        try { ticket = (await post("/api/auth/reset/verify", body)).ticket; newPassword(); }
        catch (e2) { err(e2.message); busy(id("go"), false, "Continue"); }
      };
    }

    function newPassword() {
      frame(`<form data-r="new" novalidate>
          <p class="reset-lead">That's you. Pick a new password: at least 10 characters. A short sentence is easy to remember and hard to guess.</p>
          <input type="text" name="username" autocomplete="username" value="${esc(username)}" hidden>
          <div class="field"><label for="r-new">New password</label>
            <input id="r-new" class="input" type="password" autocomplete="new-password" minlength="10"></div>
          <div class="field"><label for="r-new2">New password again</label>
            <input id="r-new2" class="input" type="password" autocomplete="new-password" minlength="10"></div>
          <label class="reset-show"><input type="checkbox" data-r="show"> Show passwords</label>
          <button class="btn btn-primary" type="submit" data-r="go">Save new password</button>
        </form>`, { back: false });
      id("show").onchange = (e) => el.querySelectorAll("#r-new, #r-new2").forEach((x) => { x.type = e.target.checked ? "text" : "password"; });
      id("new").onsubmit = async (e) => {
        e.preventDefault(); err("");
        const a = el.querySelector("#r-new").value, b = el.querySelector("#r-new2").value;
        if (a.length < 10) { err("Use at least 10 characters."); return; }
        if (a !== b) { err("The two passwords don't match."); return; }
        busy(id("go"), true, "Saving…");
        try { await post("/api/auth/reset/finish", { ticket, password: a }); opts.onDone?.(); }
        catch (e2) {
          err(e2.message); busy(id("go"), false, "Save new password");
          if (/start the reset again/i.test(e2.message)) setTimeout(() => (opts.askUsername ? askWho() : loadOptions()), 2500);
        }
      };
    }

    if (opts.askUsername) askWho(); else loadOptions();
  }

  return { mount };
})();
