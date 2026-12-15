/* W-2s: read a W-2 (PDF or photo) on the server, check the boxes, save, and use the numbers in
   the Tax helper and the Go independent planner. Lives at the top of the Documents tab.
   Loaded before app.js runs its init and only defines functions; uses app.js helpers ($, $$, api,
   usd, esc, banner, on, fullDate) when called. app.js calls initW2() and loadW2(). */
"use strict";

const w2State = { data: null, editing: null, file: null };

const W2_NUM = (v) => (v === null || v === undefined || v === "" ? "" : String(v));

async function loadW2() {
  if (!on("w2") || !on("documents")) return;
  let d;
  try { d = w2State.data = await api("/api/w2"); } catch { return; }
  const ocr = d.ocr || {};
  $("#w2-file").disabled = !(ocr.pdfs || ocr.photos);
  // what saving would change elsewhere
  const s = d.suggestions;
  if (s && s.items.length) {
    const changed = s.items.filter((i) => Number(i.from || 0) !== Number(i.to || 0));
    const ap = d.applied && d.applied.year === s.year ? d.applied : null;
    $("#w2-apply").innerHTML = changed.length ? `<div class="w2-apply">
      <strong>Use your ${s.year} W-2 in the rest of Steward</strong>
      <table class="data"><tbody>${s.items.map((i) => {
        const same = Number(i.from || 0) === Number(i.to || 0);
        const pct = i.key.endsWith("401k") || i.key.endsWith("state_rate");
        const show = (v) => v === null || v === undefined || v === "" ? "blank" : pct ? `${v}%` : usd(Number(v));
        return `<tr><td><input type="checkbox" data-w2-key="${i.key}"${same || i.unchecked ? "" : " checked"}${same ? " disabled" : ""}></td>
          <td>${esc(i.label)}<small>${esc(i.how)}</small></td><td class="num">${show(i.from)} → <strong>${show(i.to)}</strong></td></tr>`;
      }).join("")}</tbody></table>
      <div class="filters"><button class="btn btn-primary" id="w2-apply-btn" type="button">Use these numbers</button>
        <span class="muted small">${ap ? `Last used ${fullDate(ap.on)}.` : "You can still change any of them later."}</span></div></div>`
      : `<p class="muted small">The Tax helper and the planner already use your ${s.year} W-2.</p>`;
    const btn = $("#w2-apply-btn");
    if (btn) btn.onclick = applyW2;
  } else $("#w2-apply").innerHTML = "";

  $("#w2-years").innerHTML = d.years.length ? d.years.map((y) => {
    const p = y.pay;
    const lines = p.lines.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${usd(v)}</td></tr>`).join("");
    const diff = p.history_from ? `<p class="muted small">Steward's transactions start ${fullDate(p.history_from)}, so it can't check all of ${y.year}'s paychecks against this.</p>` : p.paychecks ? `<p class="muted small">Steward found ${usd(p.deposits)} in ${p.paychecks} paycheck deposit${p.paychecks === 1 ? "" : "s"} in ${y.year}.
      ${Math.abs(p.difference) < 50 ? "That matches." : p.difference > 0 ? `That's ${usd(p.difference)} less than expected: other deductions (dental, vision, life insurance, ESPP), a paycheck going to an account Steward doesn't see, or deposits not categorized as Paycheck.` : `That's ${usd(-p.difference)} more than expected, often a bonus paid late or a reimbursement categorized as Paycheck.`}</p>` : "";
    return `<div class="w2-year"><h3 class="sub-h">${y.year} · ${esc(y.employers.join(", "))}</h3>
      <div class="cf-totals">${totalsRow([
        ["Gross pay", usd(p.gross), SERIES()[0], "box 5 plus your health premium"],
        ["Taxable wages", usd(y.wages), SERIES()[1], "box 1"],
        ["Federal tax withheld", usd(y.federal_withheld), SERIES()[2], p.effective_federal !== null ? `${p.effective_federal}% of box 1` : ""],
        ["Into retirement", usd(y.retirement), SERIES()[3], y.hsa ? `plus ${usd(y.hsa)} to your HSA` : "box 12"],
      ])}</div>
      <details><summary>Where your pay went</summary><table class="data"><tbody>${lines}
        <tr><th>Should have reached your bank</th><th class="num">${usd(p.expected_take_home)}</th></tr></tbody></table>${diff}</details>
      <div class="w2-forms">${y.forms.map((f) => `<button class="btn" data-w2-edit="${f.id}">${esc(f.employer || "W-2")}: edit</button>`).join("")}</div></div>`;
  }).join("") : `<p class="empty">No W-2 yet. Read last year's (it comes by January 31) or type the boxes in.</p>`;
  $$("[data-w2-edit]").forEach((b) => b.onclick = () => {
    const f = d.years.flatMap((y) => y.forms).find((x) => x.id === Number(b.dataset.w2Edit));
    openW2(f, { title: "Edit W-2" });
  });
}

async function applyW2() {
  const keys = $$("[data-w2-key]").filter((x) => x.checked && !x.disabled).map((x) => x.dataset.w2Key);
  if (!keys.length) return banner("Tick the numbers you want to use.", 4000);
  try {
    await api("/api/w2/apply", { method: "POST", body: JSON.stringify({ year: w2State.data.suggestions.year, keys }) });
  } catch (e) { return banner(esc(e.message), 6000); }
  banner(`Updated ${keys.length} number${keys.length === 1 ? "" : "s"} from your W-2.`, 4000);
  loadW2();
  if (typeof loadTaxes === "function") loadTaxes().catch(() => {});
  if (typeof loadIndependence === "function") loadIndependence().catch(() => {});
}

/* ------------------------------------------------------------------ the form */
function w2BoxRow(b = {}) {
  const codes = Object.entries(w2State.data?.codes || {});
  return `<div class="w2-row w2-12" data-w2-12>
    <label>Code <select class="select" data-f="code"><option value="">—</option>${codes.map(([c, l]) => `<option value="${c}"${c === b.code ? " selected" : ""} title="${esc(l)}">${c}: ${esc(l)}</option>`).join("")}</select></label>
    <label>Amount <input class="input" type="number" min="0" step="0.01" data-f="amount" value="${W2_NUM(b.amount)}"></label></div>`;
}
function w2StateRow(s = {}) {
  return `<div class="w2-row" data-w2-st>
    <label>State (15) <input class="input" maxlength="2" data-f="state" value="${esc(s.state || "")}" placeholder="NJ"></label>
    <label>State wages (16) <input class="input" type="number" min="0" step="0.01" data-f="wages" value="${W2_NUM(s.wages)}"></label>
    <label>State tax (17) <input class="input" type="number" min="0" step="0.01" data-f="tax" value="${W2_NUM(s.tax)}"></label>
    <label>Local wages (18) <input class="input" type="number" min="0" step="0.01" data-f="local_wages" value="${W2_NUM(s.local_wages)}"></label>
    <label>Local tax (19) <input class="input" type="number" min="0" step="0.01" data-f="local_tax" value="${W2_NUM(s.local_tax)}"></label>
    <label>Locality (20) <input class="input" data-f="locality" value="${esc(s.locality || "")}"></label></div>`;
}

function openW2(w, { title = "Check your W-2", sub = "", warn = [], file = null } = {}) {
  w2State.editing = w && w.id ? w.id : null;
  w2State.file = file;
  const boxes = w2State.data?.boxes || {};
  $("#w2-d-title").textContent = title;
  $("#w2-d-sub").textContent = sub;
  $("#w2-warn").innerHTML = warn.length ? `<div class="fc-warn">${warn.map(esc).join("<br>")}</div>` : "";
  $("#w2-year").value = w?.year || new Date().getFullYear() - 1;
  $("#w2-employer").value = w?.employer || "";
  $("#w2-ein").value = w?.ein || "";
  $("#w2-boxes").innerHTML = Object.entries(boxes).map(([k, [box, label]]) =>
    `<label>${box}. ${esc(label)} <input class="input" type="number" min="0" step="0.01" data-w2-box="${k}" value="${W2_NUM(w?.[k])}"></label>`).join("");
  const b12 = [...(w?.box12 || [])];
  while (b12.length < 4) b12.push({});
  $("#w2-box12").innerHTML = b12.map(w2BoxRow).join("");
  $("#w2-retirement").checked = !!w?.retirement_plan;
  const st = w?.states?.length ? w.states : [{}];
  $("#w2-states").innerHTML = st.map(w2StateRow).join("");
  $("#w2-keep-wrap").hidden = !file;
  $("#w2-keep").checked = false;
  $("#w2-delete").hidden = !w2State.editing;
  $("#w2-error").hidden = true;
  $("#w2-dialog").dataset.source = w?.source || (file ? "scan" : "manual");
  $("#w2-dialog").showModal();
}

function w2Body() {
  const rows = (sel) => $$(sel).map((r) => Object.fromEntries([...r.querySelectorAll("[data-f]")].map((x) => [x.dataset.f, x.value])));
  const body = { year: $("#w2-year").value, employer: $("#w2-employer").value, ein: $("#w2-ein").value,
    retirement_plan: $("#w2-retirement").checked, source: $("#w2-dialog").dataset.source,
    box12: rows("#w2-box12 [data-w2-12]").filter((b) => b.code || b.amount),
    states: rows("#w2-states [data-w2-st]") };
  $$("[data-w2-box]").forEach((x) => body[x.dataset.w2Box] = x.value);
  return body;
}

async function saveW2(e) {
  e.preventDefault();
  const body = w2Body();
  try {
    await api(w2State.editing ? `/api/w2/${w2State.editing}` : "/api/w2", { method: w2State.editing ? "PUT" : "POST", body: JSON.stringify(body) });
  } catch (err) {
    $("#w2-error").textContent = err.message; $("#w2-error").hidden = false; return;
  }
  if (w2State.file && $("#w2-keep").checked) {
    const fd = new FormData();
    fd.append("files", w2State.file, w2State.file.name);
    fd.append("title", `${body.year} W-2${body.employer ? " " + body.employer : ""}`);
    fd.append("kind", "w2"); fd.append("year", body.year); fd.append("issuer", body.employer || "");
    await fetch("/api/documents", { method: "POST", body: fd }).catch(() => {});
    if (typeof loadDocuments === "function") loadDocuments();
  }
  w2State.file = null;
  $("#w2-dialog").close();
  banner("W-2 saved. Check the numbers to use below, then press Use these numbers.", 6000);
  await loadW2();
  $("#w2-card").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function readW2(file) {
  if (!file) return;
  banner("Reading your W-2 on your server…");
  const fd = new FormData();
  fd.append("file", file, file.name);
  let d;
  try {
    const r = await fetch("/api/w2/read", { method: "POST", body: fd });
    d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.message || "Couldn't read that file");
  } catch (e) { $("#w2-file").value = ""; return banner(esc(e.message), 7000); }
  $("#w2-file").value = "";
  banner("", 1);
  const boxes = Object.keys(w2State.data?.boxes || {});
  const found = boxes.filter((k) => d[k]).length + (d.box12 || []).length;
  const warn = [...(d.checks || [])];
  if (!d.read) warn.unshift("Steward couldn't find any text in this file. Type the boxes in from the form.");
  else if (!found) warn.unshift("Steward read the file but couldn't match the boxes. Type them in from the form.");
  openW2({ ...d, source: "scan" }, {
    title: "Check what Steward read",
    sub: `Found ${found} number${found === 1 ? "" : "s"}. Compare each one with your W-2 and fix anything that's off before saving. Blank boxes were empty or unreadable.`,
    warn, file });
}

function initW2() {
  $("#w2-file").onchange = (e) => readW2(e.target.files[0]);
  $("#w2-type").onclick = () => openW2(null, { title: "Type in your W-2", sub: "Copy the boxes from the form. Leave empty boxes blank." });
  $("#w2-form").onsubmit = saveW2;
  $("#w2-cancel").onclick = () => { w2State.file = null; $("#w2-dialog").close(); };
  $("#w2-add-state").onclick = () => $("#w2-states").insertAdjacentHTML("beforeend", w2StateRow());
  $("#w2-delete").onclick = async () => {
    if (!w2State.editing) return;
    const ok = await ask({ title: "Delete this W-2?", body: "The Tax helper and planner keep the numbers they already use.", ok: "Delete" });
    if (!ok) return;
    await api(`/api/w2/${w2State.editing}`, { method: "DELETE" });
    $("#w2-dialog").close();
    loadW2();
  };
}
