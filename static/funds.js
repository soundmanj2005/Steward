/* Sinking funds: money set aside each month for a known cost (car insurance, tires, a vacation).
   Lives under Budgets > Sinking funds. Any transaction can also be assigned to a fund from the
   Transactions tab and keeps its category.
   Loaded before app.js and only defines functions; they use app.js helpers ($, api, usd, esc, ask,
   banner, on, catOptions ...) when called. app.js calls initFunds(), loadFunds() and decorateTxFunds(). */
"use strict";

const fdState = { list: [], data: null, openId: null, editing: null, repeats: [], templates: [], txItems: [], tags: {}, tagTx: null, christmas: null };
const FD_STATE = {
  funded: ["paid", "Fully funded"],
  on_track: ["ok", "On track"],
  behind: ["due_soon", "Behind"],
  past_due: ["overdue", "Due date passed"],
  spending: ["due_soon", "Spending now"],
  done: ["paid", "Done"],
};

function fdDue(f) {
  const p = f.spending;
  if (p && p.state === "running") return `Spending ${dayLabel(p.start)} – ${fullDate(p.end)} · ${p.days_left} day${p.days_left === 1 ? "" : "s"} left`;
  if (p && p.state === "ended") return `Spent ${dayLabel(p.start)} – ${fullDate(p.end)}`;
  if (f.days_left < 0) return `Was due ${fullDate(f.due)}`;
  if (f.days_left === 0) return "Due today";
  const m = f.months_left;
  return `Due ${fullDate(f.due)} · ${f.days_left < 45 ? `${f.days_left} day${f.days_left === 1 ? "" : "s"}` : `${m} month${m === 1 ? "" : "s"}`}`;
}

function fdBar(f) {
  const st = f.state === "behind" ? "close" : f.state === "past_due" ? "over" : "";
  return `<div class="b-fill ${st}" style="width:${Math.min(f.percent, 100)}%"></div>` +
    (f.elapsed > 0 && f.elapsed < 1 && f.state !== "funded" ? `<span class="b-pace" style="left:calc(${f.elapsed * 100}% - 1px)" title="Where you'd be if saving evenly"></span>` : "");
}

/* ------------------------------------------------------------------ list */
async function loadFunds({ quiet = false } = {}) {
  if (!on("funds")) return;
  let d;
  try { d = await api("/api/funds"); } catch { return; }
  fdState.list = d.funds;
  fdState.repeats = d.repeats;
  fdState.templates = d.templates;
  fdState.christmas = d.christmas;
  $("#fd-christmas").hidden = d.has_christmas;
  const t = d.totals;
  $("#b-fd-count").textContent = d.funds.length ? `(${d.funds.length})` : "";
  $("#fd-empty").hidden = d.funds.length > 0;
  $("#fd-totals").hidden = !d.funds.length;
  $("#fd-contribute").hidden = !(t.left_this_month >= 0.01);
  $("#fd-contribute").textContent = `Record this month's ${usd(t.left_this_month, true)}`;
  $("#fd-totals").innerHTML = [
    ["Saved in funds", usd(t.balance), css("--series-1")],
    ["Set aside each month", usd(t.per_month), css("--series-2"), t.left_this_month >= 0.01 ? `${usd(t.left_this_month)} still to put in this month` : "This month is done"],
    ["Total targets", usd(t.target), css("--series-3"), t.behind ? `${t.behind} behind` : ""],
  ].map(([k, v, c, sub]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong>${sub ? `<small class="muted">${sub}</small>` : ""}</div>`).join("");
  $("#fd-templates").innerHTML = d.templates.map((x, i) => `<button class="chip" data-fdtpl="${i}">+ ${esc(x.name)}</button>`).join("");
  $$("#fd-templates [data-fdtpl]").forEach((b) => b.onclick = () => {
    const t = d.templates[Number(b.dataset.fdtpl)];
    openFundForm(null, t.christmas ? { ...t, period: { start: d.christmas.start, end: d.christmas.end } } : t);
  });
  $("#fd-list").innerHTML = d.funds.map((f) => {
    const [cls, label] = FD_STATE[f.state];
    return `<button class="goal fd-item${f.id === fdState.openId ? " is-open" : ""}" data-fd="${f.id}">
      <div class="goal-head"><div><strong>${esc(f.name)}</strong><small>${fdDue(f)}${f.category ? ` · ${esc(f.category)}` : ""} · ${esc(f.repeat_label.toLowerCase())}</small></div>
        <span class="state ${cls}">${label}</span></div>
      <div class="b-track" role="progressbar" aria-valuenow="${Math.round(f.percent)}" aria-valuemin="0" aria-valuemax="100" aria-label="${esc(f.name)} saved">${fdBar(f)}</div>
      <div class="goal-nums"><span><strong>${usd(f.balance)}</strong> of ${usd(f.target)}</span>
        <span>${f.state === "spending" ? `${usd(f.spending.spent)} spent · ${f.balance >= 0 ? `${usd(f.balance)} left` : `<span class="bad">▲ ${usd(-f.balance)} over</span>`}`
          : f.state === "done" ? `${usd(f.spending.spent)} spent` : f.state === "funded" ? "Ready" : f.state === "past_due" ? "Edit to set the next date" : `${usd(f.per_month)}/mo${f.left_this_month >= 0.01 ? ` · ${usd(f.left_this_month)} left this month` : " · this month done ✓"}`}</span></div>
    </button>`;
  }).join("");
  $$("#fd-list [data-fd]").forEach((b) => b.onclick = () => openFund(Number(b.dataset.fd)));
  if (fdState.openId) {
    if (d.funds.some((f) => f.id === fdState.openId)) renderFund({ quiet }); else closeFund();
  }
  if (fdState.txItems.length) decorateTxFunds(fdState.txItems);
}

let fdRefreshing = null;
function refreshFundList() {
  clearTimeout(fdRefreshing);
  fdRefreshing = setTimeout(() => loadFunds({ quiet: true }), 150);
}

/* ------------------------------------------------------------------ one fund */
function openFund(id) {
  fdState.openId = id;
  closeFundForm();
  $$("#fd-list [data-fd]").forEach((b) => b.classList.toggle("is-open", Number(b.dataset.fd) === id));
  $("#fd-cand-q").value = "";
  $("#fd-entry-date").value = TODAY_ISO();
  renderFund();
  loadCandidates();
  $("#fd-detail").scrollIntoView({ behavior: "smooth", block: "start" });
}

function closeFund() {
  fdState.openId = null;
  $("#fd-detail").hidden = true;
  $("#ev-detail").hidden = true;
  evState.id = null;
  $$("#fd-list [data-fd]").forEach((b) => b.classList.remove("is-open"));
}

function renderFund({ quiet = false } = {}) {
  const f = fdState.list.find((x) => x.id === fdState.openId);
  if (!f) return closeFund();
  fdState.data = f;
  // Its spending period (people, gift lists, tagged purchases) shows under the fund
  const eid = f.spending?.event_id || null;
  if (!quiet || evState.id !== eid) {
    evState.id = eid;
    if (eid) loadEvent(); else $("#ev-detail").hidden = true;
  }
  $("#fd-detail").hidden = false;
  $("#fd-title").textContent = f.name;
  $("#fd-sub").textContent = `${f.spending ? `Saving until ${fullDate(f.spending.start)}, spending through ${fullDate(f.spending.end)}` : fdDue(f)} · ${f.repeat_label}${f.category ? ` · pays for ${f.category}` : ""}${f.separate ? "" : " · also counted in monthly budgets"}`;
  $("#fd-d-totals").innerHTML = [
    ["Saved", usd(f.balance, true), css("--series-1"), `${Math.round(f.percent)}% of ${usd(f.target)}`],
    ...(f.state === "spending" || f.state === "done" ? [] : [["Per month", usd(f.per_month, true), css("--series-2"), f.left_this_month >= 0.01 ? `${usd(f.left_this_month, true)} left this month` : "This month is done"]]),
    ...(f.state === "spending" || f.state === "done" ? [] : [["Still needed", usd(f.remaining, true), css("--series-3")]]),
    ...(f.paid_out ? [[f.spending ? "Spent this round" : "Paid out this round", usd(f.paid_out, true), css("--border")]] : []),
  ].map(([k, v, c, sub]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong>${sub ? `<small class="muted">${sub}</small>` : ""}</div>`).join("");
  $("#fd-entries").innerHTML = f.entries.length ? f.entries.map((e) => `
    <div class="ev-tx fd-entry">
      <div class="ev-tx-main"><div>${esc(e.tx_merchant || e.tx_name || e.note || (e.amount > 0 ? "Money in" : "Money out"))}</div>
        <small class="muted">${fullDate(e.date)}${e.transaction_id ? " · linked transaction" : ""}${e.transaction_id && e.note ? ` · ${esc(e.note)}` : ""}</small></div>
      <div class="ev-tx-amt ${e.amount > 0 ? "up" : ""}">${e.amount > 0 ? "+" : "−"}${usd(Math.abs(e.amount), true)}<small>${e.amount > 0 ? "in" : "paid out"}</small></div>
      <div class="ev-tx-actions"><button class="btn btn-icon" data-fdent="${e.id}" aria-label="Remove" title="Remove">✕</button></div>
    </div>`).join("") + (f.entry_count > f.entries.length ? `<p class="small muted">Showing the latest ${f.entries.length} of ${f.entry_count}.</p>` : "")
    : `<p class="empty">Nothing in or out yet. Add what you've put aside above, or link a transfer to savings.</p>`;
  $$("#fd-entries [data-fdent]").forEach((b) => b.onclick = async () => {
    await api(`/api/funds/${f.id}/entries/${b.dataset.fdent}`, { method: "DELETE" });
    fundsChanged();
  });
}

let fdCandTimer = null;
async function loadCandidates() {
  const f = fdState.data;
  if (!f) return;
  const q = $("#fd-cand-q").value.trim();
  let rows;
  try { rows = await api(`/api/funds/${f.id}/candidates?` + new URLSearchParams({ q })); } catch { return; }
  if (fdState.data !== f) return;
  $("#fd-cand").innerHTML = rows.length ? rows.map((t) => `
    <div class="ev-tx fd-cand">
      <div class="ev-tx-main"><div>${esc(t.merchant || t.name)}</div><small class="muted">${fullDate(t.date)} · ${esc(t.category)} · ${esc(t.account)}</small></div>
      <div class="ev-tx-amt ${t.amount > 0 ? "up" : ""}">${usd(t.amount, true)}</div>
      <div class="ev-tx-actions">
        <button class="btn${t.suggest === "out" ? " btn-primary" : ""}" data-fdlink="${esc(t.id)}" data-kind="out">Paid from fund</button>
        <button class="btn${t.suggest === "in" ? " btn-primary" : ""}" data-fdlink="${esc(t.id)}" data-kind="in">Money in</button>
      </div>
    </div>`).join("")
    : `<p class="empty">${q ? "No transactions match." : f.category ? `No recent ${esc(f.category)} purchases or matching transfers. Search above for any transaction.` : "Search above for the purchase or transfer."}</p>`;
  $$("#fd-cand [data-fdlink]").forEach((b) => b.onclick = async () => {
    try {
      await api(`/api/funds/${f.id}/entries`, { method: "POST", body: JSON.stringify({ kind: b.dataset.kind, transaction_id: b.dataset.fdlink }) });
    } catch (err) { return banner(esc(err.message), 5000); }
    fundsChanged();
    loadCandidates();
  });
}

function fundsChanged() {
  loadFunds();
  if (typeof loadBudgets === "function" && on("budgets")) loadBudgets();
}

/* ------------------------------------------------------------------ form */
function openFundForm(f, preset = null) {
  fdState.editing = f;
  const v = f || preset || {};
  $("#fd-form-title").textContent = f ? `Edit ${f.name}` : "New sinking fund";
  $("#fd-save").textContent = f ? "Save" : "Create";
  $("#fd-delete").hidden = !f;
  $("#fd-start-wrap").hidden = !!f;
  $("#fd-name").value = v.name || "";
  $("#fd-target").value = v.target ?? "";
  // A fresh fund defaults to a year out, the most common case (insurance, Christmas, a trip)
  const due = new Date(); due.setFullYear(due.getFullYear() + 1);
  $("#fd-due").value = v.due || new Date(due - due.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  $("#fd-repeat").innerHTML = fdState.repeats.map((r) => `<option value="${r.months}"${r.months === (v.repeat_months ?? 0) ? " selected" : ""}>${esc(r.label)}</option>`).join("");
  const spendCats = CATEGORIES.filter((c) => !EV_SKIP_CATS.includes(c) && (!CATEGORY_INFO[c] || CATEGORY_INFO[c].kind === "spending"));
  const cat = v.category && CATEGORIES.includes(v.category) ? v.category : "";
  $("#fd-category").innerHTML = `<option value="">None</option>` + catOptions(cat, { list: spendCats });
  if (!cat) $("#fd-category").value = "";
  $("#fd-start").value = "";
  const p = f?.spending || v.period || null;
  $("#fd-has-period").checked = !!p;
  $("#fd-spend-start").value = p?.start || "";
  $("#fd-spend-end").value = p?.end || "";
  $("#fd-people").value = "";
  $("#fd-people-wrap").dataset.hide = f ? "1" : "";  // once it exists, people are added on the spending period itself
  $("#fd-separate").checked = f ? !!f.separate : true;
  $("#fd-notes").value = v.notes || "";
  fdPeriodToggle();
  $("#fd-form-card").hidden = false;
  $("#fd-form-card").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#fd-name").focus({ preventScroll: true });
}

function fdPeriodToggle() {
  const on = $("#fd-has-period").checked;
  $$("#fd-form .fd-period").forEach((el) => el.hidden = !on || el.dataset.hide === "1");
  $("#fd-due-wrap").hidden = on;  // the money is needed when the spending starts
  $("#fd-due").required = !on;
  $("#fd-spend-start").required = $("#fd-spend-end").required = on;
  if (on && !$("#fd-spend-start").value) $("#fd-spend-start").value = $("#fd-due").value;
  fdHint();
}

function closeFundForm() {
  $("#fd-form-card").hidden = true;
  fdState.editing = null;
}

function fdHint() {
  const target = Number(evNum($("#fd-target").value)) || 0;
  const have = fdState.editing ? fdState.editing.balance : Number(evNum($("#fd-start").value)) || 0;
  const due = $("#fd-has-period").checked ? $("#fd-spend-start").value : $("#fd-due").value;
  if (!target || !due) { $("#fd-hint").textContent = "Set a target and when you need it. Steward shows how much to put aside each month."; return; }
  const now = new Date(), d = new Date(due + "T12:00:00");
  const months = Math.max((d.getFullYear() - now.getFullYear()) * 12 + d.getMonth() - now.getMonth(), 1);
  const per = Math.max(target - have, 0) / months;
  $("#fd-hint").textContent = d < now ? "That date has passed. Pick the next time you'll need the money."
    : `That's about ${usd(per, true)} a month for ${months} month${months === 1 ? "" : "s"}.`;
}

/* ------------------------------------------------------------------ Transactions tab */
async function decorateTxFunds(items) {
  fdState.txItems = items;
  if (!on("funds") || !items.length || !fdState.list.length) return;
  let tags;
  try { tags = await api("/api/funds/tags", { method: "POST", body: JSON.stringify({ ids: items.map((t) => t.id) }) }); } catch { return; }
  if (fdState.txItems !== items) return;  // the list was redrawn while we waited
  fdState.tags = tags;
  for (const t of items) {
    const row = document.querySelector(`#tx-list .tx[data-id="${CSS.escape(t.id)}"]`);
    if (!row) continue;
    row.querySelector(".fd-chip-row")?.remove();
    row.querySelector(".tx-fund")?.remove();
    const mine = tags[t.id] || [];
    if (mine.length) {
      const el = document.createElement("div");
      el.className = "ev-chip-row fd-chip-row";
      el.innerHTML = mine.map((g) => `<button class="ev-chip on fd-chip" data-fdid="${g.fund_id}" title="Change or take off">🏦 ${esc(g.name)} · ${g.amount < 0 ? "paid" : "in"} ${usd(Math.abs(g.amount), true)}</button>`).join("");
      row.querySelector(".tx-name").appendChild(el);
      el.querySelectorAll("[data-fdid]").forEach((b) => b.onclick = () => openFundTag(t, Number(b.dataset.fdid)));
    } else {
      // A quiet link beside Split, so any transaction can go to a fund without crowding the list
      const src = row.querySelector(".tx-src");
      if (!src) continue;
      const btn = document.createElement("button");
      btn.className = "link-btn tx-fund";
      btn.textContent = "Fund";
      btn.title = "Assign to a sinking fund (keeps its category)";
      btn.onclick = () => openFundTag(t, null);
      src.appendChild(btn);
    }
  }
}

function openFundTag(t, fundId) {
  fdState.tagTx = t;
  const mine = fdState.tags[t.id] || [];
  // Funds that pay for this category first
  const list = [...fdState.list].sort((a, b) => (b.category === t.category) - (a.category === t.category));
  const pick = fundId || mine[0]?.fund_id || list[0]?.id;
  $("#fd-tag-title").textContent = mine.length ? "Sinking fund" : "Assign to a sinking fund";
  $("#fd-tag-sub").textContent = `${t.merchant || t.name}, ${usd(Math.abs(t.amount), true)} on ${fullDate(t.date)}. Category: ${t.category}.`;
  $("#fd-tag-fund").innerHTML = list.map((f) => `<option value="${f.id}"${f.id === pick ? " selected" : ""}>${esc(f.name)}</option>`).join("");
  const sync = () => {
    const tag = mine.find((g) => g.fund_id === Number($("#fd-tag-fund").value));
    $("#fd-tag-kind").value = tag ? (tag.amount < 0 ? "out" : "in") : (t.amount < 0 && t.category !== "Transfer" ? "out" : "in");
    $("#fd-tag-amt").value = tag && Math.abs(Math.abs(tag.amount) - Math.abs(t.amount)) > 0.005 ? Math.abs(tag.amount) : "";
    $("#fd-tag-remove").hidden = !tag;
  };
  $("#fd-tag-fund").onchange = sync;
  sync();
  $("#fd-tag-error").hidden = true;
  $("#fd-dialog").showModal();
}

async function fdUntag(fundId, txId) {
  const f = fdState.list.find((x) => x.id === fundId);
  const entries = (await api("/api/funds")).funds.find((x) => x.id === fundId)?.entries || f?.entries || [];
  const e = entries.find((x) => x.transaction_id === txId);
  if (e) await api(`/api/funds/${fundId}/entries/${e.id}`, { method: "DELETE" });
}

/* ------------------------------------------------------------------ wiring */
function initFunds() {
  $("#fd-new").onclick = () => openFundForm(null);
  $("#fd-cancel").onclick = closeFundForm;
  $("#fd-edit").onclick = () => openFundForm(fdState.data);
  $("#fd-close").onclick = closeFund;
  $("#fd-target").oninput = $("#fd-due").onchange = $("#fd-start").oninput = $("#fd-spend-start").onchange = fdHint;
  $("#fd-has-period").onchange = fdPeriodToggle;
  $("#fd-christmas").onclick = () => {
    const x = fdState.christmas;
    openFundForm(null, { name: "Christmas", category: "Gifts & Donations", repeat_months: 12, period: { start: x.start, end: x.end } });
  };
  $("#fd-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { name: $("#fd-name").value, target: evNum($("#fd-target").value), due: $("#fd-due").value,
                   repeat_months: Number($("#fd-repeat").value), category: $("#fd-category").value,
                   separate: $("#fd-separate").checked, notes: $("#fd-notes").value };
    const period = $("#fd-has-period").checked;
    body.spend_start = period ? $("#fd-spend-start").value : "";
    body.spend_end = period ? $("#fd-spend-end").value : "";
    if (period) body.due = body.spend_start;
    if (!period && fdState.editing?.spending && !await ask({ title: "Remove the spending period?",
        body: "Its people, gift lists and tagged purchases go too. The fund and your transactions stay.", ok: "Remove it" })) return;
    if (!fdState.editing) body.people = $("#fd-people").value.split(",").map((s) => s.trim()).filter(Boolean).map((name) => ({ name }));
    let id;
    try {
      if (fdState.editing) {
        id = fdState.editing.id;
        await api(`/api/funds/${id}`, { method: "PATCH", body: JSON.stringify(body) });
      } else {
        body.starting_balance = evNum($("#fd-start").value);
        id = (await api("/api/funds", { method: "POST", body: JSON.stringify(body) })).id;
      }
    } catch (err) { return banner(esc(err.message), 6000); }
    closeFundForm();
    await loadFunds();
    openFund(id);
    fundsChanged();
    loadEvents();  // Transactions chips and the dashboard card
  };
  $("#fd-delete").onclick = async () => {
    const f = fdState.editing;
    if (!await ask({ title: `Delete ${f.name}?`, body: (f.spending ? "Its spending period, people and gift lists go too. " : "") + "Its history goes too. Your transactions aren't touched, and anything paid from it counts in monthly budgets again.", ok: "Delete fund" })) return;
    await api(`/api/funds/${f.id}`, { method: "DELETE" });
    closeFundForm(); closeFund(); fundsChanged(); loadEvents();
  };
  $("#fd-contribute").onclick = async () => {
    const r = await api("/api/funds/contribute", { method: "POST" });
    banner(`Recorded ${usd(r.total, true)} across ${r.funds} fund${r.funds === 1 ? "" : "s"}.`, 4000);
    fundsChanged();
  };
  $("#fd-entry-date").value = TODAY_ISO();
  $("#fd-entry-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/funds/${fdState.openId}/entries`, { method: "POST", body: JSON.stringify({
        kind: $("#fd-entry-kind").value, amount: evNum($("#fd-entry-amt").value), date: $("#fd-entry-date").value, note: $("#fd-entry-note").value }) });
    } catch (err) { return banner(esc(err.message), 5000); }
    $("#fd-entry-amt").value = $("#fd-entry-note").value = "";
    fundsChanged();
  };
  $("#fd-cand-q").oninput = () => { clearTimeout(fdCandTimer); fdCandTimer = setTimeout(loadCandidates, 250); };

  // Assign dialog (Transactions tab)
  const after = () => { $("#fd-dialog").close(); fundsChanged(); };
  $("#fd-tag-cancel").onclick = () => $("#fd-dialog").close();
  $("#fd-tag-form").onsubmit = async (e) => {
    e.preventDefault();
    const t = fdState.tagTx, fid = Number($("#fd-tag-fund").value);
    try {
      if ((fdState.tags[t.id] || []).some((g) => g.fund_id === fid)) await fdUntag(fid, t.id);  // re-save with the new amount or direction
      await api(`/api/funds/${fid}/entries`, { method: "POST",
        body: JSON.stringify({ kind: $("#fd-tag-kind").value, transaction_id: t.id, amount: evNum($("#fd-tag-amt").value) || null }) });
    } catch (err) { $("#fd-tag-error").textContent = err.message; $("#fd-tag-error").hidden = false; return; }
    after();
  };
  $("#fd-tag-remove").onclick = async () => {
    await fdUntag(Number($("#fd-tag-fund").value), fdState.tagTx.id);
    after();
  };
}
