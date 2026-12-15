/* Bookkeeping: Statements tab (income statement, balance sheet, month-end close), the
   Reconcile card on Accounts, and Possible transfers on Transactions.
   Loaded before app.js and only defines functions; they use app.js helpers ($, $$, api, usd,
   esc, ask, banner, on, monthLabel, dayLabel, fullDate) when called. app.js calls
   initLedger(), loadLedger() and openReconcile(). */
"use strict";

const lsState = { view: "income", month: null, scope: "all", months: [], period: "month", end: null };
const lsToday = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
/* The same date a year earlier or later (Feb 29 becomes Feb 28), capped at today */
const lsShiftYear = (day, n) => {
  const [y, m, d] = day.split("-").map(Number), last = new Date(y + n, m, 0).getDate();
  const out = `${y + n}-${String(m).padStart(2, "0")}-${String(Math.min(d, last)).padStart(2, "0")}`;
  return out > lsToday() ? lsToday() : out;
};
const lsSub = {
  month: "Your month as an accountant would show it. Money moved between your own accounts is listed apart and never counted as income or spending.",
  year: "The same statements over 12 months: from the day you pick back to the same date a year earlier, beside the 12 months before that. Money moved between your own accounts is listed apart.",
};
const lsMonthNow = () => new Date().toISOString().slice(0, 7);
const lsShift = (m, n) => { const [y, mo] = m.split("-").map(Number); const d = new Date(y, mo - 1 + n, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };
const lsPct = (v) => (v === null || v === undefined ? "—" : `${v}%`);
function lsDelta(now, before, goodUp = true) {
  if (before === null || before === undefined) return "";
  const d = Math.round((now - before) * 100) / 100;
  if (!d) return `<small class="muted">no change</small>`;
  const good = goodUp ? d > 0 : d < 0;
  return `<small class="${good ? "up" : "down"}">${d > 0 ? "+" : "−"}${usd(Math.abs(d))}</small>`;
}

/* ------------------------------------------------------------------ Statements tab */
function lsShow(view) {
  lsState.view = view;
  $$("[data-lsview]").forEach((b) => { b.classList.toggle("is-active", b.dataset.lsview === view); b.setAttribute("aria-selected", b.dataset.lsview === view); });
  ["income", "balance", "close"].forEach((v) => ($(`#ls-${v}`).hidden = v !== view));
  $("#ls-scope").hidden = view !== "income" || !on("business");
  $("#ls-month").parentElement.hidden = view === "close";  // the close list covers every month
  loadStatements();
}

function lsLockNote(closed, partial) {
  const el = $("#ls-lock");
  if (closed) {
    const m = lsState.months.find((x) => x.month === lsState.month);
    el.innerHTML = `🔒 <strong>${monthLabel(lsState.month)} is closed</strong>${m?.closed_at ? ` since ${fullDate(m.closed_at.slice(0, 10))}` : ""}. Its transactions can't change until you reopen it.` +
      (m?.changed ? ` <span class="down">Its totals differ from when it was closed (a category was renamed or merged, or an account was unlinked).</span>` : "");
    el.hidden = false;
  } else if (partial) {
    el.innerHTML = `${monthLabel(lsState.month)} isn't over yet, so these are the numbers so far.`;
    el.hidden = false;
  } else el.hidden = true;
}

async function loadStatements() {
  if (!on("statements") || !$("#ls-month")) return;
  if (!lsState.month) lsState.month = lsShift(lsMonthNow(), -1);
  if (!lsState.end) lsState.end = lsToday();
  const yearly = lsState.period === "year";
  if (yearly && lsState.view === "close") lsState.view = "income";  // closing works a month at a time
  $$("[data-lsview]").forEach((b) => { b.classList.toggle("is-active", b.dataset.lsview === lsState.view); b.setAttribute("aria-selected", b.dataset.lsview === lsState.view); });
  ["income", "balance", "close"].forEach((v) => ($(`#ls-${v}`).hidden = v !== lsState.view));
  $("#ls-close-chip").hidden = yearly;
  $("#ls-sub").textContent = lsSub[lsState.period];
  $("#ls-month").hidden = yearly;
  $("#ls-end").hidden = !yearly;
  $("#ls-end").max = lsToday();
  $("#ls-end").value = lsState.end;
  $("#ls-prev").setAttribute("aria-label", yearly ? "A year earlier" : "Previous month");
  $("#ls-next").setAttribute("aria-label", yearly ? "A year later" : "Next month");
  $("#ls-inc-months-wrap").hidden = !yearly;
  $("#ls-bs-trend-title").textContent = yearly ? "Net worth through the 12 months" : "Net worth at each month-end";
  const opts = Array.from({ length: 36 }, (_, i) => lsShift(lsMonthNow(), -i));
  $("#ls-month").innerHTML = opts.map((m) => `<option value="${m}"${m === lsState.month ? " selected" : ""}>${monthLabel(m)}</option>`).join("");
  $("#ls-next").disabled = lsState.view === "close" || (yearly ? lsState.end >= lsToday() : lsState.month >= lsMonthNow());
  try {
    const st = await api("/api/ledger/months");
    lsState.months = st.months;
    if (yearly && lsState.view === "income") await lsYearIncome();
    else if (yearly) await lsYearBalance();
    else if (lsState.view === "income") await lsIncome();
    else if (lsState.view === "balance") await lsBalance();
    else { $("#ls-lock").hidden = true; lsClose(); }
  } catch (e) { banner(esc(e.message), 6000); }
}

async function lsIncome() {
  const d = await api(`/api/ledger/income?month=${lsState.month}&scope=${lsState.scope}`);
  const t = d.totals;
  $("#ls-title").textContent = `Income statement · ${monthLabel(d.month)}`;
  lsLockNote(d.closed, d.partial);
  $("#ls-inc-totals").innerHTML = [
    ["Income", usd(t.income), lsDelta(t.income, t.prev_income)],
    ["Expenses", usd(t.expenses), lsDelta(t.expenses, t.prev_expenses, false)],
    [t.net >= 0 ? "Saved" : "Overspent", usd(Math.abs(t.net)), lsDelta(t.net, t.prev_net)],
    ["Savings rate", lsPct(t.savings_rate), `<small class="muted">${lsPct(t.avg_savings_rate)} average</small>`],
  ].map(([k, v, s]) => `<div class="cf-total"><div class="tile-label">${k}</div><strong>${v}</strong>${s}</div>`).join("");
  const avgHead = d.avg_months ? `${d.avg_months}-mo avg` : "Average";
  const row = (l) => `<tr><td>${esc(l.label)}</td><td class="num">${usd(l.amount, true)}</td><td class="num muted">${usd(l.prev, true)}</td><td class="num muted">${usd(l.avg12, true)}</td></tr>`;
  const sum = (label, a, p, v, cls = "") => `<tr class="ls-sum ${cls}"><td>${label}</td><td class="num">${usd(a, true)}</td><td class="num">${usd(p, true)}</td><td class="num">${usd(v, true)}</td></tr>`;
  $("#ls-inc-table").innerHTML = `<thead><tr><th></th><th class="num">${monthLabel(d.month)}</th><th class="num">${monthLabel(d.prev_month)}</th><th class="num">${avgHead}</th></tr></thead><tbody>` +
    `<tr class="ls-head"><td colspan="4">Income</td></tr>` + (d.income.map(row).join("") || `<tr class="dim"><td colspan="4">No income</td></tr>`) +
    sum("Total income", t.income, t.prev_income, t.avg_income) +
    `<tr class="ls-head"><td colspan="4">Expenses</td></tr>` + (d.expenses.map(row).join("") || `<tr class="dim"><td colspan="4">No spending</td></tr>`) +
    sum("Total expenses", t.expenses, t.prev_expenses, t.avg_expenses) +
    sum(t.net >= 0 ? "Net income (saved)" : "Net loss", t.net, t.prev_net, t.avg_net, "ls-net") +
    `<tr class="ls-sum"><td>Savings rate</td><td class="num">${lsPct(t.savings_rate)}</td><td class="num">${lsPct(t.prev_savings_rate)}</td><td class="num">${lsPct(t.avg_savings_rate)}</td></tr></tbody>`;
  $("#ls-moved").innerHTML = d.moved.length
    ? `<thead><tr><th></th><th class="num">Out</th><th class="num">In</th><th class="num">Count</th></tr></thead><tbody>` +
      d.moved.map((m) => `<tr><td>${esc(m.category)}</td><td class="num">${usd(m.out, true)}</td><td class="num">${usd(m.in, true)}</td><td class="num">${m.count}</td></tr>`).join("") + "</tbody>"
    : `<tbody><tr class="dim"><td>Nothing moved between accounts this month.</td></tr></tbody>`;
}

/* ------------------------------------------------------------------ 12-month statements */
const lsRange = (a, b) => `${fullDate(a)} – ${fullDate(b)}`;
function lsChange(now, before, goodUp = true) {
  const d = Math.round((now - before) * 100) / 100;
  if (!d) return `<span class="muted">—</span>`;
  const pct = before ? ` <small class="ls-pct">${d > 0 ? "+" : "−"}${Math.abs(Math.round(d / Math.abs(before) * 100))}%</small>` : "";
  return `<span class="${(goodUp ? d > 0 : d < 0) ? "up" : "down"}">${d > 0 ? "+" : "−"}${usd(Math.abs(d), true)}${pct}</span>`;
}

async function lsYearIncome() {
  const d = await api(`/api/ledger/year/income?end=${lsState.end}&scope=${lsState.scope}`);
  const t = d.totals;
  $("#ls-title").textContent = `Income statement · 12 months to ${fullDate(d.end)}`;
  const notes = [`${lsRange(d.start, d.end)}, beside ${lsRange(d.prev_start, d.prev_end)}.`];
  if (d.short_history) notes.push("Your transactions start partway through these 12 months, so the totals cover less than a full year.");
  else if (d.prev_short_history) notes.push("Your transactions don't reach back far enough for a full year before, so that column is short.");
  if (d.closed_months) notes.push(`🔒 ${d.closed_months} of these months ${d.closed_months > 1 ? "are" : "is"} closed.`);
  $("#ls-lock").innerHTML = notes.join(" ");
  $("#ls-lock").hidden = false;
  $("#ls-inc-totals").innerHTML = [
    ["Income", usd(t.income), lsDelta(t.income, t.prev_income)],
    ["Expenses", usd(t.expenses), lsDelta(t.expenses, t.prev_expenses, false)],
    [t.net >= 0 ? "Saved" : "Overspent", usd(Math.abs(t.net)), lsDelta(t.net, t.prev_net)],
    ["Savings rate", lsPct(t.savings_rate), `<small class="muted">${lsPct(t.prev_savings_rate)} the year before</small>`],
  ].map(([k, v, s]) => `<div class="cf-total"><div class="tile-label">${k}</div><strong>${v}</strong>${s}</div>`).join("");
  const row = (goodUp) => (l) => `<tr><td>${esc(l.label)}</td><td class="num">${usd(l.amount, true)}</td><td class="num muted">${usd(l.prev, true)}</td><td class="num">${lsChange(l.amount, l.prev, goodUp)}</td><td class="num muted">${usd(l.monthly, true)}</td></tr>`;
  const sum = (label, a, p, mo, goodUp = true, cls = "") => `<tr class="ls-sum ${cls}"><td>${label}</td><td class="num">${usd(a, true)}</td><td class="num">${usd(p, true)}</td><td class="num">${lsChange(a, p, goodUp)}</td><td class="num">${mo === null ? "" : usd(mo, true)}</td></tr>`;
  $("#ls-inc-table").innerHTML = `<thead><tr><th></th><th class="num">12 months to ${dayLabel(d.end)}</th><th class="num">Year before</th><th class="num">Change</th><th class="num">Per month</th></tr></thead><tbody>` +
    `<tr class="ls-head"><td colspan="5">Income</td></tr>` + (d.income.map(row(true)).join("") || `<tr class="dim"><td colspan="5">No income</td></tr>`) +
    sum("Total income", t.income, t.prev_income, t.monthly_income) +
    `<tr class="ls-head"><td colspan="5">Expenses</td></tr>` + (d.expenses.map(row(false)).join("") || `<tr class="dim"><td colspan="5">No spending</td></tr>`) +
    sum("Total expenses", t.expenses, t.prev_expenses, t.monthly_expenses, false) +
    sum(t.net >= 0 ? "Net income (saved)" : "Net loss", t.net, t.prev_net, t.monthly_net, true, "ls-net") +
    `<tr class="ls-sum"><td>Savings rate</td><td class="num">${lsPct(t.savings_rate)}</td><td class="num">${lsPct(t.prev_savings_rate)}</td><td></td><td></td></tr></tbody>`;
  $("#ls-inc-months").innerHTML = `<thead><tr><th>Month</th><th class="num">Income</th><th class="num">Expenses</th><th class="num">Saved</th><th class="num">Savings rate</th></tr></thead><tbody>` +
    d.months.slice().reverse().map((m) => `<tr><td>${m.closed ? "🔒 " : ""}${monthLabel(m.month)}${m.partial ? ' <span class="muted small">part</span>' : ""}</td>
      <td class="num">${usd(m.income, true)}</td><td class="num">${usd(m.expenses, true)}</td>
      <td class="num ${m.net < 0 ? "down" : ""}">${usd(m.net, true)}</td><td class="num">${lsPct(m.savings_rate)}</td></tr>`).join("") + "</tbody>";
  $("#ls-moved").innerHTML = d.moved.length
    ? `<thead><tr><th></th><th class="num">Out</th><th class="num">In</th><th class="num">Count</th></tr></thead><tbody>` +
      d.moved.map((m) => `<tr><td>${esc(m.category)}</td><td class="num">${usd(m.out, true)}</td><td class="num">${usd(m.in, true)}</td><td class="num">${m.count}</td></tr>`).join("") + "</tbody>"
    : `<tbody><tr class="dim"><td>Nothing moved between accounts in these 12 months.</td></tr></tbody>`;
}

async function lsYearBalance() {
  const d = await api(`/api/ledger/year/balance?end=${lsState.end}`);
  $("#ls-title").textContent = `Balance sheet · ${d.today ? "today" : fullDate(d.end)} vs a year earlier`;
  $("#ls-lock").innerHTML = `What you own and owe on ${fullDate(d.end)}, beside ${fullDate(d.prev.date)}.`;
  $("#ls-lock").hidden = false;
  $("#ls-bs-totals").innerHTML = [
    ["What you own", usd(d.assets), lsDelta(d.assets, d.prev.assets)],
    ["What you owe", usd(d.liabilities), lsDelta(d.liabilities, d.prev.liabilities, false)],
    ["Net worth", usd(d.net_worth), lsDelta(d.net_worth, d.prev.net_worth)],
    ["Debt to assets", lsPct(d.debt_to_assets), `<small class="muted">${lsPct(d.prev_debt_to_assets)} a year earlier</small>`],
  ].map(([k, v, s]) => `<div class="cf-total"><div class="tile-label">${k}</div><strong>${v}</strong>${s}</div>`).join("");
  const side = (s, title) => {
    const gs = d.groups.filter((g) => g.side === s && (g.lines.length || g.prev_total));
    const goodUp = s === "asset";
    return `<tr class="ls-head"><td colspan="4">${title}</td></tr>` + (gs.map((g) =>
      `<tr class="ls-group"><td>${esc(g.title)}</td><td class="num">${usd(g.total, true)}</td><td class="num muted">${usd(g.prev_total, true)}</td><td class="num">${lsChange(g.total, g.prev_total, goodUp)}</td></tr>` +
      g.lines.map((l) => `<tr><td class="ls-indent">${esc(l.name)}${l.mask ? ` <span class="muted">••${esc(l.mask)}</span>` : ""}</td><td class="num">${usd(l.amount, true)}</td>
        <td class="num muted">${l.prev === null || l.prev === undefined ? "—" : usd(l.prev, true)}</td>
        <td class="num">${l.prev === null || l.prev === undefined ? "" : lsChange(l.amount, l.prev, goodUp)}</td></tr>`).join("")
    ).join("") || `<tr class="dim"><td colspan="4">None</td></tr>`);
  };
  const tot = (label, a, p, goodUp, cls = "") => `<tr class="ls-sum ${cls}"><td>${label}</td><td class="num">${usd(a, true)}</td><td class="num">${usd(p, true)}</td><td class="num">${lsChange(a, p, goodUp)}</td></tr>`;
  $("#ls-bs-table").innerHTML = `<thead><tr><th></th><th class="num">${d.today ? "Today" : fullDate(d.end)}</th><th class="num">${fullDate(d.prev.date)}</th><th class="num">Change</th></tr></thead><tbody>` +
    side("asset", "Assets") + tot("Total assets", d.assets, d.prev.assets, true) +
    side("liability", "Liabilities") + tot("Total liabilities", d.liabilities, d.prev.liabilities, false) +
    tot("Net worth", d.net_worth, d.prev.net_worth, true, "ls-net") + "</tbody>";
  const tr = d.trend.slice().reverse();
  $("#ls-bs-trend").innerHTML = `<thead><tr><th>Date</th><th class="num">Assets</th><th class="num">Liabilities</th><th class="num">Net worth</th><th class="num">Change</th></tr></thead><tbody>` +
    tr.map((r, i) => `<tr><td>${fullDate(r.date)}</td><td class="num">${usd(r.assets)}</td><td class="num">${usd(r.liabilities)}</td><td class="num">${usd(r.net_worth)}</td><td class="num">${tr[i + 1] ? lsDelta(r.net_worth, tr[i + 1].net_worth).replace(/<\/?small[^>]*>/g, "") : "—"}</td></tr>`).join("") + "</tbody>";
}

async function lsBalance() {
  const d = await api(`/api/ledger/balance?month=${lsState.month}`);
  $("#ls-title").textContent = `Balance sheet · ${d.partial ? "today" : fullDate(d.date)}`;
  lsLockNote(d.closed, d.partial);
  $("#ls-bs-totals").innerHTML = [
    ["What you own", usd(d.assets), lsDelta(d.assets, d.prev.assets)],
    ["What you owe", usd(d.liabilities), lsDelta(d.liabilities, d.prev.liabilities, false)],
    ["Net worth", usd(d.net_worth), lsDelta(d.net_worth, d.prev.net_worth)],
    ["Debt to assets", lsPct(d.debt_to_assets), `<small class="muted">lower is safer</small>`],
  ].map(([k, v, s]) => `<div class="cf-total"><div class="tile-label">${k}</div><strong>${v}</strong>${s}</div>`).join("");
  const side = (s, title) => {
    const gs = d.groups.filter((g) => g.side === s && g.lines.length);
    return `<tr class="ls-head"><td colspan="3">${title}</td></tr>` + (gs.map((g) =>
      `<tr class="ls-group"><td>${esc(g.title)}</td><td class="num">${usd(g.total, true)}</td><td class="num muted">${usd(g.prev_total, true)}</td></tr>` +
      g.lines.map((l) => `<tr><td class="ls-indent">${esc(l.name)}${l.mask ? ` <span class="muted">••${esc(l.mask)}</span>` : ""}</td><td class="num">${usd(l.amount, true)}</td><td class="num muted">${l.prev === null || l.prev === undefined ? "—" : usd(l.prev, true)}</td></tr>`).join("")
    ).join("") || `<tr class="dim"><td colspan="3">None</td></tr>`);
  };
  $("#ls-bs-table").innerHTML = `<thead><tr><th></th><th class="num">${d.partial ? "Today" : dayLabel(d.date)}</th><th class="num">${dayLabel(d.prev.date)}</th></tr></thead><tbody>` +
    side("asset", "Assets") + `<tr class="ls-sum"><td>Total assets</td><td class="num">${usd(d.assets, true)}</td><td class="num">${usd(d.prev.assets, true)}</td></tr>` +
    side("liability", "Liabilities") + `<tr class="ls-sum"><td>Total liabilities</td><td class="num">${usd(d.liabilities, true)}</td><td class="num">${usd(d.prev.liabilities, true)}</td></tr>` +
    `<tr class="ls-sum ls-net"><td>Net worth</td><td class="num">${usd(d.net_worth, true)}</td><td class="num">${usd(d.prev.net_worth, true)}</td></tr></tbody>`;
  const tr = d.trend.slice().reverse();
  $("#ls-bs-trend").innerHTML = `<thead><tr><th>Month</th><th class="num">Assets</th><th class="num">Liabilities</th><th class="num">Net worth</th><th class="num">Change</th></tr></thead><tbody>` +
    tr.map((r, i) => `<tr><td>${monthLabel(r.month)}</td><td class="num">${usd(r.assets)}</td><td class="num">${usd(r.liabilities)}</td><td class="num">${usd(r.net_worth)}</td><td class="num">${tr[i + 1] ? lsDelta(r.net_worth, tr[i + 1].net_worth).replace(/<\/?small[^>]*>/g, "") : "—"}</td></tr>`).join("") + "</tbody>";
}

function lsClose() {
  $("#ls-title").textContent = "Month-end close";
  $("#ls-months").innerHTML = lsState.months.length ? lsState.months.map((m) => {
    const checks = [];
    if (m.unreconciled.length && on("reconcile")) checks.push(`Not reconciled: ${m.unreconciled.map(esc).join(", ")}`);
    if (m.uncategorized) checks.push(`${m.uncategorized} in Other`);
    if (m.pending) checks.push(`${m.pending} still pending`);
    return `<div class="ls-month ${m.closed ? "is-closed" : ""}">
      <div><strong>${m.closed ? "🔒 " : ""}${monthLabel(m.month)}</strong>
        <small class="muted">${m.transactions} transactions${m.closed ? ` · closed ${fullDate(m.closed_at.slice(0, 10))}${m.closed_by ? " by " + esc(m.closed_by) : ""}` : ""}</small>
        ${m.closed && m.changed ? `<small class="down">Totals changed since closing: income was ${usd(m.at_close.income)}, expenses ${usd(m.at_close.expenses)}.</small>` : ""}
        ${!m.closed && checks.length ? `<small class="muted">Worth checking: ${checks.join(" · ")}</small>` : ""}
        ${!m.closed && !checks.length ? `<small class="up">Ready to close</small>` : ""}</div>
      <div class="filters">
        <button class="btn" data-ls-open="${m.month}">View</button>
        ${m.closed ? `<button class="btn" data-ls-reopen="${m.month}">Reopen</button>` : `<button class="btn btn-primary" data-ls-close="${m.month}">Close month</button>`}
      </div></div>`;
  }).join("") : `<p class="empty">No finished months with transactions yet.</p>`;
  $$("[data-ls-open]").forEach((b) => b.onclick = () => { lsState.month = b.dataset.lsOpen; lsShow("income"); });
  $$("[data-ls-close]").forEach((b) => b.onclick = async () => {
    const m = b.dataset.lsClose;
    const earlier = lsState.months.filter((x) => x.month < m && !x.closed).length;
    if (!await ask({ title: `Close ${monthLabel(m)}?`, ok: "Close month",
      body: "Its transactions are locked until you reopen it. Bank syncs and rules won't change them either." + (earlier ? ` ${earlier} earlier month${earlier > 1 ? "s are" : " is"} still open.` : "") })) return;
    try { await api(`/api/ledger/close/${m}`, { method: "POST" }); banner(`${monthLabel(m)} closed.`, 4000); } catch (e) { banner(esc(e.message), 6000); }
    loadStatements(); if (typeof loadTransactions === "function") loadTransactions();
  });
  $$("[data-ls-reopen]").forEach((b) => b.onclick = async () => {
    const m = b.dataset.lsReopen;
    if (!await ask({ title: `Reopen ${monthLabel(m)}?`, ok: "Reopen", body: "Its transactions can be changed again, including by rules and bank syncs. You can close it again any time." })) return;
    try { await api(`/api/ledger/close/${m}`, { method: "DELETE" }); banner(`${monthLabel(m)} reopened.`, 4000); } catch (e) { banner(esc(e.message), 6000); }
    loadStatements(); if (typeof loadTransactions === "function") loadTransactions();
  });
}

/* ------------------------------------------------------------------ Reconcile (Accounts tab) */
const rcnState = { id: null, data: null };

async function openReconcile(accountId) {
  rcnState.id = accountId;
  $("#rcn-card").hidden = false;
  await loadReconcile();
  $("#rcn-card").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadReconcile() {
  if (!rcnState.id) return;
  let d;
  try { d = await api(`/api/reconcile/${encodeURIComponent(rcnState.id)}`); }
  catch (e) { $("#rcn-card").hidden = true; rcnState.id = null; return; }
  rcnState.data = d;
  const a = d.account, owed = a.owed;
  $("#rcn-title").textContent = `Reconcile ${a.name}${a.mask ? " ••" + a.mask : ""}`;
  $("#rcn-begin-label").textContent = owed ? "Previous balance (owed)" : "Beginning balance";
  $("#rcn-end-label").textContent = owed ? "New balance (owed)" : "Ending balance";
  const o = d.open;
  $("#rcn-form").hidden = !!o;
  $("#rcn-work").hidden = !o;
  if (!o) {
    const first = d.suggest?.first;
    $("#rcn-start-wrap").hidden = $("#rcn-begin-wrap").hidden = !first;
    $("#rcn-start").required = $("#rcn-begin").required = !!first;
    $("#rcn-date").value = d.suggest?.statement_date && d.suggest.statement_date <= new Date().toISOString().slice(0, 10) ? d.suggest.statement_date : "";
    $("#rcn-end").value = "";
    $("#rcn-note").textContent = first
      ? "First time: enter the dates and both balances from your latest statement. Transactions before it are taken as already matching."
      : `Starts from ${usd(d.last.statement_balance, true)}, the ending balance of the ${fullDate(d.last.statement_date)} statement.`;
  } else {
    const diff = o.difference;
    $("#rcn-sub").textContent = `Statement ending ${fullDate(o.statement_date)}. Tick each transaction it lists. Ones dated after the statement are shown in case they posted late.`;
    $("#rcn-totals").innerHTML = [
      [owed ? "Previous balance" : "Beginning", usd(o.beginning_balance, true), ""],
      [owed ? "Payments and credits" : "Deposits", usd(o.deposits, true), ""],
      [owed ? "Charges" : "Withdrawals", usd(o.withdrawals, true), ""],
      ["Cleared balance", usd(o.cleared_balance, true), `<small class="muted">${o.cleared_count} ticked</small>`],
      ["Statement says", usd(o.statement_balance, true), ""],
      ["Difference", usd(Math.abs(diff), true), diff ? `<small class="down">keep looking</small>` : `<small class="up">✓ balanced</small>`],
    ].map(([k, v, s]) => `<div class="cf-total"><div class="tile-label">${k}</div><strong>${v}</strong>${s}</div>`).join("");
    $("#rcn-finish").textContent = diff ? "Finish anyway" : "Finish";
    $("#rcn-finish").classList.toggle("btn-primary", !diff);
    $("#rcn-list").innerHTML = d.transactions.length ? d.transactions.map((t) => `
      <label class="rcn-tx ${t.after ? "is-after" : ""} ${t.cleared ? "is-cleared" : ""}">
        <input type="checkbox" data-rcn-tx="${esc(t.id)}"${t.cleared ? " checked" : ""}>
        <span class="muted small">${dayLabel(t.date)}</span>
        <span class="rcn-name">${esc(t.merchant || t.name)}
          ${t.pending ? '<span class="pill">pending</span>' : ""}${t.after ? '<span class="pill">after statement</span>' : ""}${t.possible_duplicate ? '<span class="pill down">possible duplicate</span>' : ""}</span>
        <span class="tx-amount ${t.amount > 0 ? "up" : ""}">${usd(t.amount, true)}</span>
      </label>`).join("") : `<p class="empty">No transactions in this statement's dates. If the statement shows some, they may be missing: import the statement or sync the bank.</p>`;
    $$("[data-rcn-tx]").forEach((cb) => cb.onchange = async () => {
      try { await api(`/api/transactions/${encodeURIComponent(cb.dataset.rcnTx)}/cleared`, { method: "PUT", body: JSON.stringify({ cleared: cb.checked }) }); }
      catch (e) { banner(esc(e.message), 5000); }
      loadReconcile();
    });
  }
  $("#rcn-history").innerHTML = d.history.length
    ? `<h3 class="sub-h">Past reconciliations</h3><div class="table-scroll"><table class="data"><tbody>` +
      d.history.map((h, i) => `<tr><td>${fullDate(h.statement_date)}</td><td class="num">${usd(h.statement_balance, true)}</td>
        <td>${h.difference ? `<span class="down">off by ${usd(Math.abs(h.difference), true)}</span>` : `<span class="up">✓ balanced</span>`}</td>
        <td class="num">${i === 0 ? `<button class="link-btn" id="rcn-undo">Undo</button>` : ""}</td></tr>`).join("") + "</tbody></table></div>"
    : "";
  const undo = $("#rcn-undo");
  if (undo) undo.onclick = async () => {
    if (!await ask({ title: "Undo the last reconciliation?", body: "Its transactions stay ticked, so you can fix one and finish again.", ok: "Undo" })) return;
    await api(`/api/reconcile/${encodeURIComponent(rcnState.id)}/undo`, { method: "POST" });
    loadReconcile(); loadAccounts();
  };
}

/* ------------------------------------------------------------------ Possible transfers */
async function loadTransfers() {
  if (!on("transfers") || !$("#tf-card")) return;
  let d;
  try { d = await api("/api/transfers"); } catch { return; }
  $("#tf-card").hidden = !d.suggestions.length;
  if (d.matched) banner(`Matched ${d.matched} transfer${d.matched > 1 ? "s" : ""} between your accounts.`, 4000);
  const side = (s) => `<div><div>${esc(s.merchant || s.name)}</div><div class="muted small">${dayLabel(s.date)} · ${esc(s.account_name)} · now ${esc(s.category)}</div></div>`;
  $("#tf-list").innerHTML = d.suggestions.map((s) => `
    <div class="tf-row">
      <div class="tf-amt">${usd(s.amount, true)}${s.ambiguous ? '<small class="muted">more than one match</small>' : ""}</div>
      <div class="tf-sides">${side(s.out)}<span class="muted" aria-hidden="true">→</span>${side(s.in)}</div>
      <div class="filters"><button class="btn btn-primary" data-tf-yes="${esc(s.out_id)}|${esc(s.in_id)}">Yes, ${esc(s.category === "Transfer" ? "a transfer" : s.category.toLowerCase())}</button>
        <button class="btn" data-tf-no="${esc(s.out_id)}|${esc(s.in_id)}">No</button></div>
    </div>`).join("");
  const decide = (val, confirm) => async () => {
    const [out_id, in_id] = val.split("|");
    try { await api("/api/transfers", { method: "POST", body: JSON.stringify({ out_id, in_id, confirm }) }); }
    catch (e) { banner(esc(e.message), 5000); }
    loadTransfers();
    if (confirm) { loadTransactions(); loadCashflow(); loadSpending(); loadThisMonth(); if (on("budgets")) loadBudgets(); }
  };
  $$("[data-tf-yes]").forEach((b) => b.onclick = decide(b.dataset.tfYes, true));
  $$("[data-tf-no]").forEach((b) => b.onclick = decide(b.dataset.tfNo, false));
}

async function loadLedger() {
  await Promise.all([loadTransfers(), loadStatements(), rcnState.id ? loadReconcile() : null]);
}

function initLedger() {
  $$("[data-lsview]").forEach((b) => b.onclick = () => lsShow(b.dataset.lsview));
  $("#ls-month").onchange = () => { lsState.month = $("#ls-month").value; loadStatements(); };
  $("#ls-prev").onclick = () => {
    if (lsState.period === "year") lsState.end = lsShiftYear(lsState.end, -1); else lsState.month = lsShift(lsState.month, -1);
    loadStatements();
  };
  $("#ls-next").onclick = () => {
    if (lsState.period === "year") { if (lsState.end < lsToday()) lsState.end = lsShiftYear(lsState.end, 1); }
    else if (lsState.month < lsMonthNow()) lsState.month = lsShift(lsState.month, 1);
    loadStatements();
  };
  $("#ls-period").onchange = () => {
    lsState.period = $("#ls-period").value;
    try { localStorage.setItem("steward-ls-period", lsState.period); } catch {}
    loadStatements();
  };
  try { if (localStorage.getItem("steward-ls-period") === "year") lsState.period = $("#ls-period").value = "year"; } catch {}
  $("#ls-end").onchange = () => {
    const v = $("#ls-end").value;
    if (!v) return;
    lsState.end = v > lsToday() ? lsToday() : v;
    loadStatements();
  };
  $("#ls-scope").onchange = () => { lsState.scope = $("#ls-scope").value; loadStatements(); };
  $("#ls-scope").hidden = !on("business");
  $("#rcn-close").onclick = () => { $("#rcn-card").hidden = true; rcnState.id = null; };
  $("#rcn-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { statement_date: $("#rcn-date").value, statement_balance: $("#rcn-end").value };
    if (!$("#rcn-begin-wrap").hidden) { body.beginning_balance = $("#rcn-begin").value; body.start_date = $("#rcn-start").value; }
    try { await api(`/api/reconcile/${encodeURIComponent(rcnState.id)}`, { method: "POST", body: JSON.stringify(body) }); }
    catch (err) { return banner(esc(err.message), 6000); }
    loadReconcile();
  };
  $("#rcn-all").onclick = async () => { await api(`/api/reconcile/${encodeURIComponent(rcnState.id)}/clear-all`, { method: "POST", body: JSON.stringify({ cleared: true }) }); loadReconcile(); };
  $("#rcn-none").onclick = async () => { await api(`/api/reconcile/${encodeURIComponent(rcnState.id)}/clear-all`, { method: "POST", body: JSON.stringify({ cleared: false }) }); loadReconcile(); };
  $("#rcn-cancel").onclick = async () => { await api(`/api/reconcile/${encodeURIComponent(rcnState.id)}`, { method: "DELETE" }); loadReconcile(); };
  $("#rcn-finish").onclick = async () => {
    const diff = rcnState.data?.open?.difference || 0;
    if (diff && !await ask({ title: `Finish with ${usd(Math.abs(diff), true)} unexplained?`, ok: "Finish anyway",
      body: "The difference is noted on this reconciliation. Common causes: a transaction missing from Steward (sync or import it), a duplicate, or a typo in the statement balance." })) return;
    try {
      const r = await api(`/api/reconcile/${encodeURIComponent(rcnState.id)}/finish`, { method: "POST", body: JSON.stringify({ force: !!diff }) });
      banner(`Reconciled ${r.reconciled} transactions.`, 4000);
    } catch (e) { banner(esc(e.message), 6000); }
    loadReconcile(); loadAccounts();
    if (on("statements")) loadStatements();
  };
}
