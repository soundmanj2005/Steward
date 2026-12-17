/* Profile page (about you, apart from household Settings) and Reports > People my age.
   Loaded before app.js runs its init and only defines functions; uses app.js helpers
   ($, $$, api, usd, esc, banner, on, ME) when called. app.js calls initPeers(), loadProfile()
   and loadPeers(). */
"use strict";

let PROFILE = null;

async function loadProfile() {
  try { PROFILE = await api("/api/me/profile"); } catch { return; }
  const signedIn = PROFILE.mode === "users";
  $("#pf-name").value = PROFILE.display_name || "";
  $("#pf-email").value = PROFILE.email || "";
  $("#pf-year").value = PROFILE.birth_year || "";
  $("#pf-zip").value = PROFILE.zip || "";
  $("#pf-state").textContent = PROFILE.state || "";
  $("#pf-sub").textContent = signedIn
    ? `About you (${PROFILE.username}), not the household. Everyone who signs in has their own profile; household options are under Settings.`
    : "About you, not the household. Household options are under Settings. Once you add personal sign-ins, each person gets their own profile.";
  renderPfPhoto();
  renderProfile(ME.user);  // the round button picks up the name and photo
  if (!$("#reports-compare").hidden) loadPeers();
  loadRecovery();
}

function initialsOf(name) {
  return String(name || "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
}

function renderPfPhoto() {
  const photo = PROFILE?.photo;
  $("#pf-photo-img").hidden = !photo;
  if (photo) $("#pf-photo-img").src = photo; else $("#pf-photo-img").removeAttribute("src");
  $("#pf-photo-initials").textContent = photo ? "" : initialsOf($("#pf-name").value) || "?";
  $("#pf-photo-remove").hidden = !photo;
}

/* Shrinks a picture to a 256 px square (center crop) so the profile stays small */
function shrinkPhoto(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file), img = new Image();
    img.onload = () => {
      const side = Math.min(img.naturalWidth, img.naturalHeight), size = Math.min(256, side);
      const c = document.createElement("canvas");
      c.width = c.height = size;
      c.getContext("2d").drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, size, size);
      URL.revokeObjectURL(url);
      resolve(c.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("That file isn't a picture Steward can read")); };
    img.src = url;
  });
}

async function saveProfile(body, status) {
  const p = await api("/api/me/profile", { method: "PATCH", body: JSON.stringify(body) });
  PROFILE = p;
  if (status) status.textContent = "Saved.";
  $("#pf-state").textContent = p.state || "";
  renderPfPhoto();
  if (p.mode === "users") await loadMe();  // the avatar shows the new name
  else renderProfile(ME.user);
  loadPeers(); loadDashRetire(); loadHealthRank(); loadRecovery();  // the email can change how you'd reset a password
  return p;
}

const PE_WORD = {
  well_above: "Well above", above: "Above", even: "About the same as", below: "Below", well_below: "Well below",
};

function peAmount(m, v) {
  if (v === null || v === undefined) return "–";
  return m.percent ? `${v.toFixed(1)}%` : usd(v);
}

function peVerdict(m, d, whoText) {
  if (!m.verdict) return "";
  const good = m.scope === "guide" ? m.verdict === "above" : m.lower_is_better ? ["below", "well_below", "even"].includes(m.verdict) : ["above", "well_above", "even"].includes(m.verdict);
  const who = whoText ? whoText : m.scope === "age" ? `the median for ages ${d.group.toLowerCase()}` : m.scope === "all" ? "the median for all ages" : "the 20% target";
  const word = m.scope === "guide" ? { above: "At or above", even: "Under", below: "Well under" }[m.verdict] : PE_WORD[m.verdict];
  return `<span class="pe-verdict ${good ? "good" : "warn"}">${word} ${who}</span>`;
}

function peBar(m) {
  if (m.median === undefined || m.you === null || m.percentile !== undefined) return "";  // net worth has its own scale
  const top = Math.max(m.you, m.median * 2, 1);
  const pct = (v) => Math.max(0, Math.min(100, (v / top) * 100));
  return `<div class="b-track pe-track" role="img" aria-label="You ${peAmount(m, m.you)}, median ${peAmount(m, m.median)}">
      <div class="b-fill${m.lower_is_better && m.you > m.median ? " over" : ""}" style="width:${pct(m.you)}%"></div>
      <div class="b-pace" style="left:${pct(m.median)}%" title="Median ${peAmount(m, m.median)}"></div></div>`;
}

function peRank(m, d) {
  if (m.percentile === undefined) return "";
  const p = m.percentile;
  const line = p >= 99 ? "That's in the top 1% of households" : p <= 5 ? "That's in the bottom 10% of households"
    : `That's more than about ${Math.round(p)}% of households`;
  const ticks = [[10, "10th"], [25, "25th"], [50, "median"], [75, "75th"], [90, "90th"]];
  return `<p class="pe-rank"><strong>${line} ${esc(d.group.toLowerCase())}.</strong></p>
    <div class="pe-scale" aria-hidden="true">
      ${ticks.map(([t, l]) => `<span class="pe-tick" style="left:${t}%"><small>${l}</small></span>`).join("")}
      <span class="pe-you" style="left:${Math.min(Math.max(p, 1), 99)}%" title="You"></span>
    </div>
    <p class="card-sub">Percentiles for ages ${esc(d.group.toLowerCase())}: ${m.points.map((x) => `${x.p}th ${usd(x.value)}`).join(" · ")}.</p>`;
}

function peState(m, d) {
  const s = m.state;
  if (!s) return "";
  const pct = Math.round(Math.abs(s.ratio - 1) * 100);
  const vs = pct < 2 ? "about the same as" : `${pct}% ${s.ratio > 1 ? "more" : "less"} than`;
  const group = esc(d.group.toLowerCase());
  return `<div class="pe-state">
    <div class="pe-head"><h4>In ${esc(s.name)}</h4>${peVerdict({ ...m, verdict: s.age_verdict, scope: "state" }, d, `the estimate for ages ${group} in ${esc(s.name)}`)}</div>
    <div class="pe-nums">
      <div class="pe-num"><small>Median, all ages in ${esc(s.code)}</small>${usd(s.median)}</div>
      <div class="pe-num"><small>Estimate, ages ${group} in ${esc(s.code)}</small>${usd(s.age_estimate)}</div>
    </div>
    <p class="card-sub">Households in ${esc(s.name)} earn ${vs} the U.S. median (Census ACS 2023). The age estimate scales the national median for ages ${group} by that difference, since Census doesn't publish state medians by age in this table. Wealth, retirement savings and debt aren't published by state, so those stay national.</p>
  </div>`;
}

function peRow(m, d) {
  const bench = m.median === undefined ? "" : `
      <div class="pe-num"><small>${m.scope === "age" ? `Median, ages ${esc(d.group.toLowerCase())}` : "Median, all ages"}</small>${peAmount(m, m.median)}</div>
      ${m.mean !== undefined ? `<div class="pe-num"><small>Average</small>${peAmount(m, m.mean)}</div>` : ""}`;
  return `<div class="pe-row">
    <div class="pe-head"><h3>${esc(m.label)}</h3>${peVerdict(m, d)}</div>
    <div class="pe-nums">
      <div class="pe-num pe-me"><small>You${m.period ? `, ${esc(m.period)}` : ""}</small>${peAmount(m, m.you)}${m.months !== undefined && m.months !== null ? `<em>${m.months} months of spending</em>` : ""}</div>
      ${m.recent && m.recent.value !== null ? `<div class="pe-num"><small>Last 3 months, ${esc(m.recent.period)} (Dashboard score)</small>${peAmount(m, m.recent.value)}</div>` : ""}
      ${bench}
    </div>
    ${peBar(m)}
    ${peRank(m, d)}
    <p class="card-sub">${esc(m.note)}</p>
    ${peState(m, d)}
    ${peRetire(m, d)}
  </div>`;
}

/* Retirement: Fidelity's salary-multiple guideline for your age, what your W-2 says you put in,
   and which accounts were counted (so a missed 401(k) is easy to spot). */
function peGuide(m, d, short) {
  const g = m.guide;
  if (!g) return "";
  const salary = g.salary_basis === "w2" ? "your W-2 pay" : "your take-home income (read your W-2 for gross pay)";
  const c = g.contrib;
  return `<div class="pe-state pe-guide">
    <div class="pe-head"><h4>Fidelity guideline for age ${d.age}</h4>${peVerdict({ verdict: g.verdict, scope: "x" }, d, `the guideline`)}</div>
    <div class="pe-nums">
      <div class="pe-num"><small>You have</small>${g.multiple.toFixed(1)}× salary</div>
      <div class="pe-num"><small>Guideline at ${d.age}</small>${g.target_multiple.toFixed(1)}× · ${usd(g.target)}</div>
      ${c ? `<div class="pe-num"><small>You put in (${c.year} W-2)</small>${usd(c.amount)} · ${c.pct}% of pay</div>` : ""}
    </div>
    ${short ? "" : `<p class="card-sub">Fidelity suggests about 1× your salary saved by 30, 3× by 40, 6× by 50, 8× by 60 and 10× by 67, by saving around ${g.save_pct}% of pay a year counting any employer match. Salary here is ${salary}.${c ? " Your W-2 shows only what came out of your own pay, not your employer's match." : " Read your W-2 on the Documents tab to see what you put in."} A rule of thumb, not survey data.</p>`}
  </div>`;
}

function peAccounts(m) {
  if (!m.accounts) return "";
  if (!m.accounts.length) return `<p class="card-sub warn">No retirement accounts found. If you have a 401(k) or IRA, link it on Accounts, or add it as a manual account with "401k" or "IRA" in its name.</p>`;
  return `<details class="pe-accts"><summary>${m.accounts.length} account${m.accounts.length === 1 ? "" : "s"} counted</summary>
    <ul>${m.accounts.map((a) => `<li>${esc(a.name)}${a.subtype ? ` <small class="muted">${esc(a.subtype)}</small>` : ""} <span>${usd(a.balance)}</span></li>`).join("")}</ul>
    <p class="card-sub">Missing one? Accounts count when the bank reports them as a 401(k), 403(b), 457, IRA, Roth, pension or TSP, or have one of those in their name.</p></details>`;
}

function peRetire(m, d) {
  return m.key === "retirement" ? peGuide(m, d) + peAccounts(m) : "";
}

/* One line under the Dashboard health score: where your net worth ranks for your age. Context
   only; the score itself is graded on fixed standards, not against other people. */
async function loadHealthRank() {
  const el = $("#health-rank");
  if (!el) return;
  el.hidden = true;
  if (!on("peers") || !on("health")) return;
  let d;
  try { d = await api("/api/peers"); } catch { return; }
  if (!d.ready) {
    el.innerHTML = `<button class="link-btn" id="hr-add">Add your birth year</button> to see how you rank for your age.`;
    $("#hr-add").onclick = () => { showView("profile"); $("#pf-year").focus(); };
    el.hidden = false;
    return;
  }
  const nw = d.metrics.find((x) => x.key === "net_worth");
  const p = Math.round(nw.percentile);
  const rank = p >= 50 ? `Top ${Math.max(1, 100 - p)}%` : `Ahead of ${Math.max(p, 1)}%`;
  el.innerHTML = `<strong>${rank} for your age</strong> in net worth (households ${esc(d.group.toLowerCase())}). `
    + `<span class="muted">The score uses fixed standards, not other people.</span> <button class="link-btn" id="hr-more">Compare</button>`;
  $("#hr-more").onclick = () => showView("compare");
  el.hidden = false;
}

async function loadDashRetire() {
  if (!on("peers")) return;
  let d;
  try { d = await api("/api/peers"); } catch { $("#dash-retire").hidden = true; return; }
  $("#dash-retire").hidden = false;
  $("#dr-more").onclick = () => showView("compare");
  if (!d.ready) {
    $("#dr-sub").textContent = "Add the year you were born to see how your 401(k) and IRAs stack up.";
    $("#dr-body").innerHTML = `<button class="btn btn-primary" id="dr-profile">Add birth year</button>`;
    $("#dr-profile").onclick = () => { showView("profile"); $("#pf-year").focus(); };
    return;
  }
  const m = d.metrics.find((x) => x.key === "retirement");
  $("#dr-sub").textContent = `Households ${d.group.toLowerCase()}, Federal Reserve survey (2022, in 2024 dollars).`;
  $("#dr-body").innerHTML = `<div class="pe-row">
    <div class="pe-head">${peVerdict(m, d)}</div>
    <div class="pe-nums">
      <div class="pe-num pe-me"><small>You</small>${usd(m.you)}</div>
      <div class="pe-num"><small>Median, ages ${esc(d.group.toLowerCase())}</small>${usd(m.median)}</div>
      <div class="pe-num"><small>Average</small>${usd(m.mean)}</div>
    </div>
    ${peBar(m)}
    ${peGuide(m, d, true)}
    ${peAccounts(m)}</div>`;
}

async function loadPeers() {
  if (!on("peers")) return;
  let d;
  try { d = await api("/api/peers"); } catch (e) { $("#pe-list").innerHTML = `<p class="empty">${esc(e.message)}</p>`; return; }
  $("#pe-sources").innerHTML = d.sources.map((s) => `<li><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.name)}</a>. ${esc(s.detail)}</li>`).join("");
  $("#pe-ask").hidden = d.ready;
  if (!d.ready) {
    $("#pe-sub").textContent = "Add the year you were born and Steward lines your household up with published Federal Reserve survey numbers for your age group. Nothing is sent anywhere.";
    $("#pe-list").innerHTML = "";
    return;
  }
  $("#pe-sub").innerHTML = `You're ${d.age}, so you're compared with households headed by someone ${esc(d.group.toLowerCase())}, from the Federal Reserve's ${d.survey_year} Survey of Consumer Finances, in ${esc(d.dollars)}. ${d.state ? ` Income is also compared with ${esc(d.state.name)}, from your ZIP code.` : " Add your ZIP code to compare income with your state too."} <button class="link-btn" id="pe-change">${d.state ? "Change birth year or ZIP" : "Add ZIP code"}</button>`;
  $("#pe-change").onclick = () => { showView("profile"); $(d.state ? "#pf-year" : "#pf-zip").focus(); };
  $("#pe-list").innerHTML = d.metrics.map((m) => peRow(m, d)).join("");
}

function initPeers() {
  $("#pf-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { display_name: $("#pf-name").value, email: $("#pf-email").value, birth_year: $("#pf-year").value, zip: $("#pf-zip").value };
    try { await saveProfile(body, $("#pf-status")); } catch (err) { $("#pf-status").textContent = err.message; }
  };
  $("#pf-name").oninput = () => { if (!PROFILE?.photo) renderPfPhoto(); };
  // Checks the mail settings: sign-in codes and password resets use the same email and server
  $("#pf-test-email").onclick = async () => {
    const typed = $("#pf-email").value.trim(), saved = PROFILE?.email || "";
    if (!typed) { $("#pf-status").textContent = "Type your email and Save first."; $("#pf-email").focus(); return; }
    if (typed.toLowerCase() !== saved.toLowerCase()) { $("#pf-status").textContent = "Save your new email first, then send the test."; return; }
    const btn = $("#pf-test-email");
    btn.disabled = true; btn.textContent = "Sending…"; $("#pf-status").textContent = "";
    try {
      const r = await api("/api/me/email/test", { method: "POST", body: "{}" });
      $("#pf-status").textContent = `✓ Sent to ${r.to}. Check your inbox (and spam) in a minute.`;
    } catch (err) { $("#pf-status").textContent = err.message; }
    finally { btn.disabled = false; btn.textContent = "Send test email"; }
  };
  $("#pf-photo-file").onchange = async (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    try { await saveProfile({ photo: await shrinkPhoto(f) }, $("#pf-status")); } catch (err) { $("#pf-status").textContent = err.message; }
  };
  $("#pf-photo-remove").onclick = async () => {
    try { await saveProfile({ photo: "" }, $("#pf-status")); } catch (err) { $("#pf-status").textContent = err.message; }
  };
  $("#pe-ask").onsubmit = async (e) => {
    e.preventDefault();
    const body = { birth_year: $("#pe-year").value };
    if ($("#pe-zip").value.trim()) body.zip = $("#pe-zip").value;
    try { await saveProfile(body); loadProfile(); }
    catch (err) { banner(err.message, 6000); }
  };
}
