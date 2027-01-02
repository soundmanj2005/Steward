/* Steward dashboard. Talks to the local FastAPI server; no data leaves the machine. */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const SERIES = () => [1, 2, 3, 4, 5, 6, 7, 8].map((i) => css(`--series-${i}`));

/* In-page dialogs: browser confirm()/prompt() are blocked in some embedded viewers */
function ask({ title, body = "", ok = "OK", cancel = "Cancel", input = null }) {
  return new Promise((resolve) => {
    const dlg = $("#ask");
    $("#ask-title").textContent = title;
    $("#ask-body").textContent = body;
    const inp = $("#ask-input");
    inp.hidden = input === null;
    inp.value = input ?? "";
    $("#ask-ok").textContent = ok;
    $("#ask-cancel").textContent = cancel;
    const done = (v) => { dlg.close(); resolve(v); };
    $("#ask-ok").onclick = () => done(input === null ? true : inp.value);
    $("#ask-cancel").onclick = () => done(input === null ? false : null);
    dlg.oncancel = (e) => { e.preventDefault(); done(input === null ? false : null); };
    inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); done(inp.value); } };
    dlg.showModal();
    (input === null ? $("#ask-ok") : inp).focus();
  });
}

const usd = (n, cents = false) =>
  n === null || n === undefined
    ? "—"
    : (Math.abs(n) < (cents ? 0.005 : 0.5) ? 0 : n).toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: cents ? 2 : 0, minimumFractionDigits: cents ? 2 : 0 });
const signed = (n) => (n > 0 ? "+" : "") + usd(n);
const monthLabel = (m) =>
  new Date(m + "-01T12:00:00").toLocaleDateString("en-US", { month: "short", year: "2-digit" });
const dayLabel = (d) => new Date(d + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" });

async function api(path, opts) {
  const r = await fetch(path, {
    ...opts,
    headers: opts?.body ? { "Content-Type": "application/json" } : undefined,
  });
  const body = await r.json().catch(() => ({}));
  if (r.status === 401 && body.error === "signin") { try { sessionStorage.setItem("steward-next", location.hash); } catch {} location.href = "/login"; throw new Error("Please sign in"); }
  if (!r.ok) throw new Error(body.message || body.detail || `Request failed (${r.status})`);
  return body;
}

/* ------------------------------- chart setup ------------------------------ */
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
Chart.defaults.animation.duration = 300;
Chart.defaults.maintainAspectRatio = false;

const charts = {};
function render(id, config) {
  charts[id]?.destroy();
  charts[id] = new Chart($("#" + id), config);
}

function baseOptions({ money = true, stackedPercent = false } = {}) {
  const ink = css("--text-secondary"), muted = css("--text-muted"), grid = css("--grid");
  return {
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: {
        position: "top",
        align: "end",
        labels: { boxWidth: 10, boxHeight: 10, usePointStyle: true, pointStyle: "rectRounded", color: ink, padding: 14 },
      },
      tooltip: {
        backgroundColor: css("--surface-1"),
        titleColor: css("--text-primary"),
        bodyColor: ink,
        borderColor: css("--border"),
        borderWidth: 1,
        padding: 10,
        boxPadding: 4,
        usePointStyle: true,
        callbacks: {
          label: (c) => {
            // Read the value axis: on a horizontal bar chart parsed.y is the bar's position (0, 1, 2...),
            // not its amount, and a null point on a line must not fall back to its x position.
            const p = c.parsed, horizontal = c.chart.options.indexAxis === "y";
            const v = typeof p === "number" ? p : horizontal ? p.x : p.y;
            if (v === null || v === undefined) return ` ${c.dataset.label}: —`;
            return ` ${c.dataset.label}: ${stackedPercent ? v.toFixed(1) + "%" : usd(v, true)}`;
          },
        },
      },
    },
    scales: {
      x: { grid: { display: false }, border: { color: css("--axis") }, ticks: { color: muted, maxRotation: 0, autoSkipPadding: 18 } },
      y: {
        stacked: stackedPercent,
        beginAtZero: stackedPercent,
        max: stackedPercent ? 100 : undefined,
        grid: { color: grid, drawTicks: false },
        border: { display: false },
        ticks: { color: muted, padding: 8, callback: (v) => (stackedPercent ? v + "%" : money ? usd(v) : v) },
      },
    },
  };
}

/* -------------------------------- dashboard ------------------------------- */
const state = { nwDays: 365, cfRange: "1y", cfGroup: "", cfStart: "", cfEnd: "", allocDays: 90, allocProperty: false, spendMonth: null };
let STATUS = {};

document.addEventListener("click", (e) => {
  const t = e.target.closest(".tile-link[data-go]");
  if (!t) return;
  const tab = $(`.tab[data-view="${t.dataset.go}"]`);
  showView(tab && !tab.classList.contains("feature-off") ? t.dataset.go : "accounts");  // fall back if that tab is turned off
  window.scrollTo(0, 0);
});

async function loadSummary() {
  const s = await api("/api/summary");
  $("#t-networth").textContent = usd(s.net_worth);
  $("#t-assets").textContent = usd(s.assets);
  $("#t-liabilities").textContent = s.liabilities > 0 ? "-" + usd(s.liabilities) : usd(s.liabilities);  // owed money reads as a negative
  $("#t-liabilities").className = "tile-value" + (s.liabilities > 0 ? " down" : "");
  const n = (k, word) => `${k} ${word}${k === 1 ? "" : "s"}`;
  $("#t-cash").textContent = usd(s.cash ?? 0);
  $("#t-cash-sub").textContent = s.cash_accounts ? n(s.cash_accounts, "bank account") : "No bank accounts yet";
  $("#t-invest").textContent = usd(s.investments ?? 0);
  $("#t-invest-sub").textContent = s.investment_accounts ? n(s.investment_accounts, "account") : "No investment accounts yet";
  const parts = [];
  if (s.credit_card_accounts) parts.push(`Cards ${usd(s.credit_cards)}`);
  if (s.loan_accounts) parts.push(`Loans ${usd(s.loans)}`);
  $("#t-debt-sub").textContent = parts.length ? parts.join(" · ") : "Nothing owed";
  if (on("bills")) loadDashBills();
  const d = $("#t-change");
  if (s.change_30d === null) {
    d.textContent = "";
  } else {
    d.textContent = `${signed(s.change_30d)} in 30 days`;
    d.className = "tile-delta " + (s.change_30d >= 0 ? "up" : "down");
  }
}

// Dashboard "Upcoming bills" tile: what's due in the next 30 days (same set as the Bills tab's "Due in next 30 days").
async function loadDashBills() {
  const d = await api("/api/bills");
  const today = new Date().toISOString().slice(0, 10);
  const daysTo = (iso) => Math.round((new Date(iso) - new Date(today)) / 86400000);
  const soon = d.bills
    .map((b) => ({ ...b, when: b.state === "paid" ? b.next_due : b.due }))
    .filter((b) => (b.state === "paid" ? daysTo(b.next_due) : b.days) <= 30)
    .sort((a, b) => (a.when < b.when ? -1 : 1));
  const v = $("#t-bills"), sub = $("#t-bills-sub");
  v.textContent = usd(d.totals.due_30);
  v.className = "tile-value" + (d.totals.overdue ? " down" : "");
  if (!d.bills.length) { sub.textContent = "No bills yet"; return; }
  if (!soon.length) { sub.textContent = "Nothing due in 30 days"; return; }
  const next = soon.find((b) => b.state !== "paid" && b.state !== "overdue") || soon.find((b) => b.state !== "overdue");
  const parts = [];
  if (d.totals.overdue) parts.push(`${d.totals.overdue} overdue`);
  parts.push(`${soon.length} due in 30 days`);
  if (next) parts.push(`next ${next.name} ${next.state === "due_today" ? "today" : dayLabel(next.when)}`);
  sub.textContent = parts.join(" · ");
}

async function loadNetWorth() {
  const d = await api(`/api/networth?days=${state.nwDays}`);
  const [c1, c2, c3] = SERIES();
  const line = (label, data, color, fill) => ({
    label, data, borderColor: color, backgroundColor: fill ? color + "22" : color,
    borderWidth: 2, fill, pointRadius: 0, pointHoverRadius: 4, pointHoverBorderColor: css("--surface-1"),
    pointHoverBorderWidth: 2, tension: 0.15,
  });
  render("chart-networth", {
    type: "line",
    data: {
      labels: d.dates.map(dayLabel),
      datasets: [line("Net worth", d.net_worth, c1, true), line("Assets", d.assets, c2, false), line("Owed", d.liabilities, c3, false)],
    },
    options: baseOptions(),
  });
}

async function loadCashflow() {
  const p = new URLSearchParams({ range: state.cfRange, group: state.cfGroup });
  if (state.cfRange === "custom") {
    if (!state.cfStart) return;
    p.set("start", state.cfStart);
    p.set("end", state.cfEnd);
  }
  const d = await api("/api/cashflow?" + p);
  const rows = d.rows;
  const [c1, c2, c3] = SERIES();
  const bar = (label, key, color) => ({
    label, data: rows.map((r) => r[key]), backgroundColor: color,
    borderRadius: 4, borderSkipped: "bottom", borderColor: css("--surface-1"), borderWidth: { top: 0, left: 1, right: 1, bottom: 0 },
    maxBarThickness: 26,
  });
  render("chart-cashflow", {
    type: "bar",
    data: {
      labels: rows.map((r) => r.label),
      datasets: [bar("Income", "income", c1), bar("Spending", "spending", c2), bar("Saved", "savings", c3)],
    },
    options: (() => { const o = baseOptions(); o.scales.y.beginAtZero = true; return o; })(),
  });
  const t = d.totals;
  const span = d.start === d.end ? dayLabel(d.start) : `${dayLabel(d.start)}, ${d.start.slice(0, 4)} – ${dayLabel(d.end)}, ${d.end.slice(0, 4)}`;
  $("#cf-sub").textContent = `${span}, by ${d.group}. Transfers between your own accounts, card payments and investment contributions are left out.`;
  $("#cf-totals").innerHTML = [
    ["Income", usd(t.income), c1],
    ["Spending", usd(t.spending), c2],
    ["Saved", usd(t.savings), c3],
    ["Savings rate", t.savings_rate === null ? "—" : t.savings_rate + "%", css("--border")],
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  $("#table-cashflow").innerHTML = `<table><thead><tr><th>Period</th><th>Income</th><th>Spending</th><th>Saved</th><th>Rate</th></tr></thead><tbody>` +
    rows.slice().reverse().map((r) => `<tr><td>${r.label}</td><td>${usd(r.income)}</td><td>${usd(r.spending)}</td><td>${usd(r.savings)}</td><td>${r.savings_rate === null ? "—" : r.savings_rate + "%"}</td></tr>`).join("") +
    `</tbody></table>`;
}

async function loadThisMonth() {
  const d = await api("/api/cashflow?range=mtd&group=month");
  const t = d.totals;
  $("#t-month").textContent = signed(t.savings);
  $("#t-month").className = "tile-value " + (t.savings >= 0 ? "up" : "down");
  $("#t-month-sub").textContent =
    `saved so far · ${usd(t.income)} in, ${usd(t.spending)} out` + (t.savings_rate !== null ? ` · ${t.savings_rate}% rate` : "");
}

async function loadSpending() {
  const d = await api("/api/spending" + (state.spendMonth ? `?month=${state.spendMonth}` : ""));
  state.spendMonth = d.month;
  const total = d.categories.reduce((a, c) => a + c.total, 0);
  $("#spend-sub").textContent = d.categories.length
    ? `${usd(total)} across ${d.categories.length} categories. Click a bar to see those transactions.`
    : "No spending recorded for this month yet.";
  render("chart-category", {
    type: "bar",
    data: {
      labels: d.categories.map((c) => c.category),
      datasets: [{
        label: "Spent", data: d.categories.map((c) => c.total),
        backgroundColor: css("--seq-500"), borderRadius: 4, borderSkipped: "start", maxBarThickness: 18,
      }],
    },
    options: {
      ...baseOptions(),
      indexAxis: "y",
      plugins: { ...baseOptions().plugins, legend: { display: false } },
      scales: {
        x: { grid: { color: css("--grid"), drawTicks: false }, border: { display: false }, ticks: { color: css("--text-muted"), callback: (v) => usd(v) } },
        y: { grid: { display: false }, border: { color: css("--axis") }, ticks: { color: css("--text-secondary") } },
      },
      onClick: (_e, els) => {
        if (els.length) showCategoryTransactions(d.categories[els[0].index].category, d.month);
      },
    },
  });
}

async function loadAllocation() {
  const d = await api(`/api/allocation?days=${state.allocDays}&include_property=${state.allocProperty}`);
  const colors = SERIES();
  // Color follows the account, not its rank, so the list and the chart agree.
  const colorOf = {};
  d.series.forEach((s, i) => (colorOf[s.account_id] = colors[i % 8]));
  $("#alloc-today").innerHTML = d.today.length
    ? d.today.map((a) => `
        <div class="alloc-row">
          <span class="swatch" style="background:${colorOf[a.account_id]}"></span>
          <span class="alloc-name">${esc(a.name)}<small>${esc(a.institution)}${a.subtype ? " · " + esc(a.subtype) : ""}</small></span>
          <span class="alloc-pct">${a.percent}%<small>${usd(a.balance)}</small></span>
        </div>`).join("") + `<div class="alloc-row"><span></span><span class="alloc-name"><strong>Total assets</strong></span><span class="alloc-pct">${usd(d.total)}</span></div>`
    : `<p class="empty">Link an account to see your allocation.</p>`;
  render("chart-alloc", {
    type: "line",
    data: {
      labels: d.dates.map(dayLabel),
      datasets: d.series.map((s, i) => ({
        label: s.name, data: s.percent, backgroundColor: colorOf[s.account_id] || colors[i % 8], borderColor: css("--surface-1"),
        borderWidth: 1.5, fill: true, pointRadius: 0, pointHoverRadius: 0, tension: 0.1,
      })),
    },
    options: baseOptions({ stackedPercent: true }),
  });
}

/* --------------------------------- budgets -------------------------------- */
const budgetState = { month: new Date().toISOString().slice(0, 7) };

function shiftMonth(m, n) {
  const [y, mo] = m.split("-").map(Number);
  const d = new Date(y, mo - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/* Jump to Transactions showing one category, for one month when given (Budgets, Trends).
   Other filters are reset so the list matches the number that was clicked. */
function showCategoryTransactions(category, month) {
  showView("transactions");
  resetTxFilters({ keepAccount: true });
  txState.cats = category ? [category] : [];
  if (month) {
    const [y, m] = month.split("-").map(Number);
    $("#tx-start").value = `${month}-01`;
    $("#tx-end").value = ymd(new Date(y, m, 0));
    $("#tx-range").value = "custom";
  }
  syncTxCats();
  txState.offset = 0;
  loadTransactions();
}

async function loadBudgets() {
  const d = await api(`/api/budgets?month=${budgetState.month}`);
  $("#b-month-label").textContent = new Date(d.month + "-01T12:00:00").toLocaleDateString("en-US", { month: "long", year: "numeric" });
  const t = d.totals;
  $("#b-totals").innerHTML = [
    ["Budgeted", usd(t.budget), css("--series-1")],
    ["Spent", usd(t.spent), css("--series-2")],
    [t.remaining >= 0 ? "Left" : "Over", usd(Math.abs(t.remaining)), t.remaining >= 0 ? css("--series-3") : css("--critical")],
    ["Spent with no budget", usd(t.unbudgeted), css("--border")],
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  const pace = Math.min(d.elapsed * 100, 100);
  $("#b-rows").innerHTML = d.rows.length
    ? d.rows.map((r) => `
      <div class="b-row">
        <button class="b-cat" data-cat="${esc(r.category)}" title="See these transactions">${esc(r.category)}</button>
        <div class="b-track" role="img" aria-label="${esc(r.category)}: ${r.percent}% of budget used">
          <div class="b-fill ${r.status}" style="width:${Math.min(r.percent || 0, 100)}%"></div>
          ${d.elapsed > 0 && d.elapsed < 1 ? `<span class="b-pace" style="left:calc(${pace}% - 1px)" title="Today"></span>` : ""}
        </div>
        <div class="b-nums">${usd(r.spent)} of ${usd(r.budget)}
          <small>${r.status === "over" ? `<span class="over">▲ Over by ${usd(-r.remaining)}</span>`
            : r.status === "close" ? `● ${usd(r.remaining)} left` : `${usd(r.remaining)} left`}</small></div>
        <input class="input b-edit" type="number" min="0" step="1" value="${r.budget}" data-cat="${esc(r.category)}" aria-label="Monthly budget for ${esc(r.category)}" title="Change the monthly amount. 0 removes the budget.">
      </div>`).join("")
    : `<p class="empty">No budgets yet. Press "Fill from last 3 months" to start from what you actually spend, then adjust.</p>`;
  $("#b-unbudgeted").innerHTML = d.unbudgeted.length
    ? d.unbudgeted.map((u) => `<div class="b-un"><button class="b-cat" data-cat="${esc(u.category)}">${esc(u.category)}</button><span class="b-nums">${usd(u.spent)}</span><button class="btn" data-mkbudget="${esc(u.category)}" data-amt="${Math.ceil(u.spent / 10) * 10}">Set budget</button></div>`).join("")
    : `<p class="empty">Everything you spent on this month has a budget.</p>`;
  const budgeted = new Set(d.rows.map((r) => r.category));
  $("#b-add-cat").innerHTML = catOptions(null, { list: budgetableCategories(budgeted) });
  $$("#view-budgets .b-cat").forEach((b) => b.onclick = () => showCategoryTransactions(b.dataset.cat, d.month));
  $$(".b-edit").forEach((inp) => inp.onchange = async () => {
    await api(`/api/budgets/${encodeURIComponent(inp.dataset.cat)}`, { method: "PUT", body: JSON.stringify({ amount: Number(inp.value) || null }) });
    loadBudgets();
  });
  $$("[data-mkbudget]").forEach((b) => b.onclick = async () => {
    const v = await ask({ title: `Monthly budget for ${b.dataset.mkbudget}`, ok: "Set budget", input: b.dataset.amt });
    if (!v || !(Number(v) > 0)) return;
    await api(`/api/budgets/${encodeURIComponent(b.dataset.mkbudget)}`, { method: "PUT", body: JSON.stringify({ amount: Number(v) }) });
    loadBudgets();
  });
}

/* ---------------------------------- bills --------------------------------- */
const FREQ_LABEL = { weekly: "weekly", biweekly: "every 2 weeks", monthly: "monthly", quarterly: "every 3 months", semiannual: "every 6 months", yearly: "yearly" };
let BILLS = [];
let editingBill = null;

function billState(b) {
  const d = b.days;
  switch (b.state) {
    case "overdue": return `▲ Overdue ${-d} day${d === -1 ? "" : "s"}`;
    case "due_today": return "● Due today";
    case "due_soon": return `● Due in ${d} day${d === 1 ? "" : "s"}`;
    case "autopay_pending": return "Autopay pending";
    case "paid": return `✓ Paid ${dayLabel(b.paid_on)}${b.paid_by && !["auto", "transaction"].includes(b.paid_by) ? " · " + b.paid_by : ""}`;
    default: return `Due in ${d} days`;
  }
}

async function loadBills() {
  const d = await api("/api/bills");
  BILLS = d.bills;
  const t = d.totals;
  $("#bill-totals").innerHTML = [
    ["Bills per month", usd(t.monthly), css("--series-1")],
    ["Due in next 30 days", usd(t.due_30), css("--series-2")],
    ["Paid this month", usd(t.paid_this_month), css("--series-3")],
    ["Overdue", String(t.overdue), t.overdue ? css("--critical") : css("--border")],
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  $("#bill-list").innerHTML = BILLS.length ? BILLS.map((b) => `
    <div class="bill">
      <span class="state ${b.state}">${billState(b)}</span>
      <div class="bill-name"><strong>${esc(b.name)}</strong>
        <small>${esc(b.category || "No category")}${b.account_name ? " · from " + esc(b.account_name) : ""}${b.autopay ? " · autopay" : ""}${b.notes ? " · " + esc(b.notes) : ""}</small></div>
      <div class="bill-amt">${b.typical === null ? "varies" : usd(b.typical, true)}${b.paid_amount !== null && b.typical !== null && Math.abs(b.paid_amount - b.typical) > 0.5 ? `<small>paid ${usd(b.paid_amount, true)}</small>` : ""}</div>
      <div class="bill-due">${b.state === "paid" ? `Next ${dayLabel(b.next_due)}` : dayLabel(b.due)}<small>${FREQ_LABEL[b.frequency] || b.frequency}</small></div>
      <div class="filters">
        ${b.pay_url ? `<a class="btn btn-primary" href="${esc(b.pay_url)}" target="_blank" rel="noopener noreferrer" title="${esc(b.pay_url)}">Pay ↗</a>` : ""}
        ${b.state === "paid" && b.paid_payment_id ? `<button class="btn" data-pay-undo="${b.id}:${b.paid_payment_id}">Undo paid</button>`
          : b.state === "paid" ? "" : `<button class="btn" data-pay-mark="${b.id}">Mark paid</button>`}
        <button class="btn" data-bill-edit="${b.id}">Edit</button>
      </div>
      ${b.history.length ? `<details class="bill-hist"><summary>${b.history.length} payment${b.history.length === 1 ? "" : "s"}${b.match ? ` (matching "${esc(b.match)}" or marked by you)` : ""}</summary>
        <table><tbody>${b.history.map((h) => `<tr><td>${dayLabel(h.date)}, ${h.date.slice(0, 4)}</td>
          <td>${esc(h.account)}${h.source !== "auto" ? ` <span class="pill">${h.source === "transaction" ? "linked" : "marked"}</span>` : ""}${h.note ? `<small class="muted"> ${esc(h.note)}</small>` : ""}</td>
          <td>${h.amount === null ? "" : usd(h.amount, true)}</td>
          <td>${h.payment_id ? `<button class="link-btn" data-pay-undo="${b.id}:${h.payment_id}">Remove</button>` : ""}</td></tr>`).join("")}</tbody></table></details>`
        : `<div class="bill-hist muted">No payments found yet${b.match ? ` containing "${esc(b.match)}". Edit the match text if your bank words it differently, or use Mark paid.` : "."}</div>`}
    </div>`).join("")
    : `<p class="empty">No bills yet. Add one, or add the ones found in your transactions below.</p>`;
  $$("[data-bill-edit]").forEach((x) => x.onclick = () => openBillForm(BILLS.find((b) => b.id === Number(x.dataset.billEdit))));
  $$("[data-pay-mark]").forEach((x) => x.onclick = () => openPayDialog(BILLS.find((b) => b.id === Number(x.dataset.payMark))));
  $$("[data-pay-undo]").forEach((x) => x.onclick = async () => {
    const [bid, pid] = x.dataset.payUndo.split(":");
    const b = BILLS.find((y) => y.id === Number(bid));
    if (!await ask({ title: `Remove this payment from ${b.name}?`, body: "The bill goes back to unpaid for that due date unless a matching payment shows up. Your transactions don't change.", ok: "Remove" })) return;
    await api(`/api/bills/${bid}/payments/${pid}`, { method: "DELETE" });
    loadBills();
  });
}

/* ------------------------- settings and feature switches ------------------------- */
let SETTINGS = null;
// a switch that sits under another (taxes and mileage under Business) is off when its parent is
const on = (f) => {
  if (!SETTINGS) return true;
  const needs = SETTINGS.feature_info?.find((x) => x.key === f)?.needs;
  return SETTINGS.features[f] !== false && (!needs || on(needs));
};
const fullDate = (d) => new Date(d + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

const BROWSER_TZ = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; } })();
async function loadSettings() {
  SETTINGS = await api("/api/settings");
  await reportBrowserTimezone();
  applyFeatures();
  renderSettings();
  showDisclaimerOnce();
  loadLicense();
}

// License (Settings > License). Everyone can get a free key. Tracking your own business is fine; selling or hosting Steward isn't.
async function loadLicense() {
  const box = $("#license-box");
  let L;
  try { L = await api("/api/license"); } catch (e) { box.innerHTML = `<p class="card-sub">${esc(e.message)}</p>`; return; }
  if (!L.configured) { box.innerHTML = `<p>Using Steward for noncommercial purposes. License keys aren't available in this build yet.</p>`; return; }
  if (L.licensed) {
    const until = L.valid_until ? new Date(L.valid_until * 1000).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "";
    box.innerHTML = `<p><strong>${L.commercial ? "Commercial license" : esc(L.tier) + " license"}</strong>${L.customer ? ` for ${esc(L.customer)}` : ""}. Noncommercial use only.</p>
      <p class="card-sub">Checked with FlexTek ${until ? `· works offline until ${until}, renews automatically when online` : ""}</p>
      <div class="filters"><button class="btn" id="license-remove" type="button">Remove license from this server</button></div>`;
    $("#license-remove").onclick = async () => {
      if (!confirm("Remove the license from this server? This frees its slot so you can use the key on another server.")) return;
      try { await api("/api/license/deactivate", { method: "POST" }); } catch (e) { banner(esc(e.message), 6000); }
      loadLicense();
    };
    return;
  }
  const LS = "https://licensing.soundmanj.xyz";
  const note = L.message && L.message !== "No license entered" ? ` <span class="card-sub">(${esc(L.message)})</span>` : "";
  const req = L.request;
  const ask = req
    ? `<div id="license-wait" role="status">
        <p><strong>Check your email.</strong> We sent a link to <strong>${esc(req.email)}</strong>. Open it and press Confirm, and Steward turns your key on by itself. If that email already has a key, the message says so instead; paste that key below.</p>
        <p class="card-sub" id="license-wait-note">Waiting for you to confirm… The link works for 48 hours. Not there? Check your spam folder.</p>
        <div class="filters"><button class="btn btn-primary" id="license-check" type="button">I confirmed it, check now</button>
          <button class="btn" id="license-cancel" type="button">Use a different email</button></div>
      </div>`
    : `<h3 class="license-h">Get a free key</h3>
      <p class="card-sub">Enter your email and FlexTek sends you a link. Press Confirm in that email and your key turns on here by itself.</p>
      <form id="license-ask" class="asset-form">
        <label>Your name <input id="license-name" class="input" autocomplete="name" maxlength="200" required></label>
        <label>Email <input id="license-email" class="input" type="email" autocomplete="email" maxlength="200" required></label>
        <button class="btn btn-primary" type="submit">Email me a key</button>
      </form>
      <label class="license-agree"><input type="checkbox" id="license-agree"><span>I agree to the FlexTek <a href="${LS}/terms" target="_blank" rel="noopener">Terms of Service</a> and <a href="${LS}/privacy" target="_blank" rel="noopener">Privacy Policy</a>.</span></label>`;
  box.innerHTML = `<p>Using Steward for noncommercial purposes.${note}</p>
    ${ask}
    <p id="license-error" class="card-sub" style="color:var(--critical)" role="alert" hidden></p>
    <h3 class="license-h">Already have a key?</h3>
    <form id="license-form" class="asset-form">
      <label>License key <input id="license-key" class="input" placeholder="FLX-XXXXX-XXXXX-XXXXX-XXXXX" autocomplete="off" spellcheck="false" required></label>
      <button class="btn" type="submit">Activate</button>
    </form>
    <p class="card-sub">You can also get or manage your key at <a href="${LS}/account" target="_blank" rel="noopener">licensing.soundmanj.xyz</a>.</p>`;
  // Keep the reason on the card: the top banner is out of view down here on Settings.
  const showErr = (msg) => { $("#license-error").textContent = msg; $("#license-error").hidden = !msg; };
  $("#license-form").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/license/activate", { method: "POST", body: JSON.stringify({ license_key: $("#license-key").value }) });
      banner("License activated. Thank you!", 4000);
      loadLicense();
    } catch (e) { showErr(e.message); }
  };
  if (!req) {
    if (ME.user && ME.user.display_name && ME.user.display_name !== ME.user.username) $("#license-name").value = ME.user.display_name;
    $("#license-ask").onsubmit = async (ev) => {
      ev.preventDefault();
      if (!$("#license-agree").checked) { showErr("Please agree to the Terms of Service and Privacy Policy first."); return; }
      const btn = ev.submitter; if (btn) btn.disabled = true;
      try {
        await api("/api/license/request", { method: "POST", body: JSON.stringify({ name: $("#license-name").value, email: $("#license-email").value, agree: true }) });
        loadLicense();
      } catch (e) { showErr(e.message); if (btn) btn.disabled = false; }
    };
    return;
  }
  const check = async (byHand) => {
    let S;
    try { S = await api("/api/license/request/check", { method: "POST" }); }
    catch (e) { clearInterval(licenseTimer); showErr(e.message); loadLicense(); return; }
    if (S.licensed) { clearInterval(licenseTimer); banner("Your free license is on. Thank you!", 5000); loadLicense(); }
    else if (!S.request) { clearInterval(licenseTimer); loadLicense(); }
    else if (byHand) $("#license-wait-note").textContent = "Not confirmed yet. Open the link in the email and press Confirm, then try again.";
  };
  $("#license-check").onclick = () => check(true);
  $("#license-cancel").onclick = async () => { clearInterval(licenseTimer); await api("/api/license/request", { method: "DELETE" }).catch(() => {}); loadLicense(); };
  // Check by itself every 5 seconds for 15 minutes while the License card is on screen.
  const startedAt = Date.now();
  clearInterval(licenseTimer);
  licenseTimer = setInterval(() => {
    if (!document.body.contains($("#license-wait")) || Date.now() - startedAt > 15 * 60 * 1000) { clearInterval(licenseTimer); return; }
    if (!document.hidden) check(false);
  }, 5000);
}
let licenseTimer = null;
// The use-at-your-own-risk notice. Each person agrees at least once; after that it comes back each
// time they open Steward unless they ticked "Do not show this again". That choice is saved on the
// server for their sign-in (or for the install without personal sign-ins), so it follows them
// across browsers and devices. Without the tick it stays away for the rest of this browser tab.
let disclaimerShown = false;
function disclaimerAbout() {
  const d = SETTINGS.disclaimer || {};
  const when = d.agreed || SETTINGS.disclaimer_accepted;
  $("#disclaimer-when").textContent = when ? `Agreed on ${fullDate(when.slice(0, 10))}.${d.hidden ? " You chose not to see the notice again." : ""}` : "";
  const again = $("#disclaimer-again");
  again.hidden = !d.hidden;
  again.onclick = async () => {
    try { SETTINGS.disclaimer = await api("/api/me/disclaimer", { method: "POST", body: JSON.stringify({ hide: false }) }); }
    catch (e) { return banner(esc(e.message), 6000); }
    disclaimerAbout();
    banner("The notice will show again the next time you open Steward.", 4000);
  };
}
function showDisclaimerOnce() {
  disclaimerAbout();
  let agreedThisTab = false;
  try { agreedThisTab = sessionStorage.getItem("steward-disclaimer") === "1"; } catch {}
  if (SETTINGS.disclaimer?.hidden || agreedThisTab || disclaimerShown) return;
  disclaimerShown = true;
  const dlg = $("#disclaimer-dialog");
  dlg.oncancel = (e) => e.preventDefault();  // Esc doesn't skip it
  $("#disclaimer-hide").checked = false;
  $("#disclaimer-ok").onclick = async () => {
    const hide = $("#disclaimer-hide").checked;
    try { sessionStorage.setItem("steward-disclaimer", "1"); } catch {}
    try { SETTINGS.disclaimer = await api("/api/me/disclaimer", { method: "POST", body: JSON.stringify({ hide }) }); }
    catch (e) { banner(`Couldn't save your answer, so the notice may show again: ${esc(e.message)}`, 7000); }
    disclaimerAbout();
  };
  if (!dlg.open) dlg.showModal();
}
function applyFeatures() {
  $$("[data-feature]").forEach((el) => el.classList.toggle("feature-off", !el.dataset.feature.split(" ").some(on)));
  const active = $(".tab.is-active");
  if (active && active.classList.contains("feature-off")) showView("dashboard");
  else if (active && SUBVIEWS[active.dataset.view]) showSubView(active.dataset.view);  // a switched-off sub-view falls back to the next one
}
function renderSettings() {
  const s = SETTINGS;
  $("#feature-list").innerHTML = s.feature_info.filter((f) => !f.needs || on(f.needs)).map((f) => `
    <label class="switch-row${f.needs ? " is-child" : ""}"><span><strong>${esc(f.label)}</strong><small>${esc(f.about)}</small></span>
      <input type="checkbox" class="switch" data-feature-key="${f.key}"${s.features[f.key] ? " checked" : ""}></label>`).join("");
  $("#alert-switches").innerHTML = s.alert_info.map((a) => `
    <label class="switch-row"><span>${esc(a.label)}${a.key === "low_balance" ? ` ${usd(s.low_balance)}` : a.key === "large_tx" ? ` ${usd(s.large_tx)}` : ""}</span>
      <input type="checkbox" class="switch" data-alert-key="${a.key}"${s.alerts[a.key] ? " checked" : ""}></label>`).join("");
  $("#set-low").value = s.low_balance;
  $("#set-large").value = s.large_tx;
  $("#set-ntfy").value = s.ntfy_url;
  $("#set-email").value = s.email_to;
  $("#email-hint").textContent = s.email_ready ? "Sent through the mail server in your .env." : "Needs STEWARD_SMTP_HOST, STEWARD_SMTP_USER and STEWARD_SMTP_PASSWORD in your .env (a Gmail app password works).";
  $("#set-milestones").value = s.milestones.join(", ");
  renderTimezone(s);
  $$("[data-feature-key]").forEach((x) => x.onchange = () => saveSettings({ features: { [x.dataset.featureKey]: x.checked } }, true));
  $$("[data-alert-key]").forEach((x) => x.onchange = () => saveSettings({ alerts: { [x.dataset.alertKey]: x.checked } }));
}
// Time zone follows this browser unless someone pins one in Settings. Each browser that opens
// Steward reports its zone; the server only hears about it when it changes. Read-only sign-ins
// can't change settings, so their report is quietly ignored.
async function reportBrowserTimezone() {
  const s = SETTINGS;
  if (s.timezone !== "auto" || !s.can_set_timezone || !BROWSER_TZ) return;
  if (BROWSER_TZ === s.browser_timezone || !(s.timezone_options || []).includes(BROWSER_TZ)) return;
  try { SETTINGS = await api("/api/settings", { method: "PATCH", body: JSON.stringify({ browser_timezone: BROWSER_TZ }) }); } catch { /* read-only */ }
}
function renderTimezone(s) {
  const sel = $("#tz-select");
  if (!sel || !s.timezone_options) return;
  const nice = (z) => z.replace(/_/g, " ");
  const autoZone = s.browser_timezone || BROWSER_TZ;
  const autoLabel = autoZone ? `Automatic, from this browser (${nice(autoZone)})` : "Automatic, from this browser";
  const serverLabel = s.server_timezone ? `From the host (${nice(s.server_timezone)})` : "From the host (the computer's own setting)";
  sel.innerHTML = `<option value="auto">${esc(autoLabel)}</option><option value="">${esc(serverLabel)}</option>` +
    `<optgroup label="Pick a time zone">` +
    s.timezone_options.map((z) => `<option value="${esc(z)}">${esc(nice(z))}</option>`).join("") + `</optgroup>`;
  sel.value = s.timezone ?? "auto";
  sel.disabled = !s.can_set_timezone;
  $("#tz-form button[type=submit]").disabled = !s.can_set_timezone;
  const using = s.effective_timezone ? `Steward is using ${nice(s.effective_timezone)}.` : "";
  $("#tz-hint").textContent = !s.can_set_timezone
    ? "On Windows Steward follows the computer's own time zone. Change it in Windows settings."
    : s.timezone === "auto" ? `${using} It updates when you open Steward from a browser in another time zone.`
    : (BROWSER_TZ && BROWSER_TZ !== s.effective_timezone && s.timezone_options.includes(BROWSER_TZ) ? `${using} This device is on ${nice(BROWSER_TZ)}.` : using);
}
async function saveSettings(body, reload) {
  try {
    SETTINGS = await api("/api/settings", { method: "PATCH", body: JSON.stringify(body) });
  } catch (e) { banner(esc(e.message), 6000); return false; }
  applyFeatures();
  renderSettings();
  if (reload) refreshAll();
  return true;
}

/* -------------------------------------- alerts ------------------------------------- */
const ALERT_ICON = { bad: "▲", warn: "●", good: "✓", info: "i" };
async function loadAlerts() {
  if (!on("alerts")) return;
  const d = await api("/api/alerts");
  $("#bell-count").hidden = !d.unread;
  $("#bell-count").textContent = d.unread > 99 ? "99+" : d.unread;
  $("#bell-btn").setAttribute("aria-label", d.unread ? `Alerts, ${d.unread} unread` : "Alerts");
  $("#alerts-list").innerHTML = d.items.length ? d.items.map((a) => `
    <button class="alert-row lvl-${a.level}${a.read ? "" : " unread"}" data-alert-view="${esc(a.view || "")}">
      <span class="alert-icon" aria-hidden="true">${ALERT_ICON[a.level] || "•"}</span>
      <span><strong>${esc(a.title)}</strong><small>${esc(a.body || "")}</small></span>
      <span class="muted small">${dayLabel(a.created.slice(0, 10))}</span></button>`).join("")
    : `<p class="empty">No alerts. Steward checks after every sync.</p>`;
  $$("[data-alert-view]").forEach((b) => b.onclick = () => { $("#alerts-dialog").close(); if (b.dataset.alertView) showView(b.dataset.alertView); });
}

/* -------------------------------------- goals -------------------------------------- */
let GOALS = [], editingGoal = null;
const GOAL_STATE = { done: "✓ Reached", on_track: "On track", behind: "Behind", no_date: "No date" };
async function loadGoals() {
  if (!on("goals")) return;
  const d = await api("/api/goals");
  GOALS = d.goals;
  $("#goal-totals").innerHTML = [
    ["Saved toward goals", usd(d.totals.saved), css("--series-1")],
    ["Total of all goals", usd(d.totals.target), css("--series-2")],
    ["Needed per month", usd(d.totals.monthly_needed), css("--series-3")],
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  $("#goal-list").innerHTML = GOALS.length ? GOALS.map((g) => `
    <div class="goal">
      <div class="goal-head">
        <div><strong>${esc(g.name)}</strong><small>${esc(g.source)}${g.target_date ? ` · by ${fullDate(g.target_date)}` : ""}${g.notes ? ` · ${esc(g.notes)}` : ""}</small></div>
        <span class="state ${g.state === "done" ? "paid" : g.state === "behind" ? "overdue" : g.state === "on_track" ? "ok" : ""}">${GOAL_STATE[g.state]}</span>
      </div>
      <div class="b-track" role="progressbar" aria-valuenow="${g.percent}" aria-valuemin="0" aria-valuemax="100" aria-label="${esc(g.name)} progress">
        <div class="b-fill${g.state === "behind" ? " close" : ""}" style="width:${g.percent}%"></div></div>
      <div class="goal-nums">
        <span><strong>${usd(g.current)}</strong> of ${usd(g.target)} (${Math.round(g.percent)}%)</span>
        <span>${g.state === "done" ? (g.reached ? `Reached ${fullDate(g.reached)}` : "") :
          [g.per_month_needed !== null ? `${usd(g.per_month_needed)}/month needed` : null,
           g.pace !== null ? `saving ${usd(g.pace)}/month lately` : null,
           g.eta ? `at this pace: ${fullDate(g.eta)}` : null].filter(Boolean).join(" · ")}</span>
      </div>
      <div class="filters">
        ${g.account_id ? "" : `<button class="btn" data-goal-dep="${g.id}">Add deposit</button>`}
        <button class="btn" data-goal-edit="${g.id}">Edit</button>
      </div>
      ${g.deposits.length ? `<details class="bill-hist"><summary>${g.deposits.length} deposit${g.deposits.length === 1 ? "" : "s"}</summary><table><tbody>
        ${g.deposits.map((x) => `<tr><td>${fullDate(x.date)}</td><td>${esc(x.note || "")}</td><td>${usd(x.amount, true)}</td><td><button class="link-btn" data-dep-del="${g.id}:${x.id}">Remove</button></td></tr>`).join("")}
        </tbody></table></details>` : ""}
    </div>`).join("")
    : `<p class="empty">No goals yet. An emergency fund of 3 to 6 months of spending is a good first one.</p>`;
  $$("[data-goal-edit]").forEach((b) => b.onclick = () => openGoalForm(GOALS.find((g) => g.id === Number(b.dataset.goalEdit))));
  $$("[data-goal-dep]").forEach((b) => b.onclick = async () => {
    const g = GOALS.find((x) => x.id === Number(b.dataset.goalDep));
    const amt = await ask({ title: `Add to ${g.name}`, body: "Amount you set aside (use a minus sign for a withdrawal).", ok: "Add", input: "" });
    if (amt === null || amt === false || String(amt).trim() === "") return;
    try { await api(`/api/goals/${g.id}/deposits`, { method: "POST", body: JSON.stringify({ amount: String(amt).replace(/[$,]/g, "") }) }); }
    catch (e) { banner(esc(e.message), 5000); return; }
    loadGoals();
  });
  $$("[data-dep-del]").forEach((b) => b.onclick = async () => {
    const [gid, did] = b.dataset.depDel.split(":");
    await api(`/api/goals/${gid}/deposits/${did}`, { method: "DELETE" });
    loadGoals();
  });
}
async function openGoalForm(g) {
  editingGoal = g || null;
  const accts = (await api("/api/accounts")).filter((a) => ["depository", "investment"].includes(a.type));
  $("#goal-account").innerHTML = `<option value="">Deposits I record here</option>` +
    accts.map((a) => `<option value="${esc(a.id)}"${g && g.account_id === a.id ? " selected" : ""}>Balance of ${esc(a.name)}</option>`).join("");
  $("#goal-name").value = g?.name || "";
  $("#goal-target").value = g?.target ?? "";
  $("#goal-date").value = g?.target_date || "";
  $("#goal-notes").value = g?.notes || "";
  $("#goal-start").value = "";
  $("#goal-start-wrap").hidden = !!g;
  $("#goal-form-title").textContent = g ? `Edit ${g.name}` : "Add a goal";
  $("#goal-save").textContent = g ? "Save changes" : "Add goal";
  $("#goal-delete").hidden = !g;
  $("#goal-form-card").hidden = false;
  $("#goal-form-card").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#goal-name").focus({ preventScroll: true });
}

/* ---------------------------------- subscriptions ---------------------------------- */
const SUB_STATE = { active: "", keep: "Keeping", stopped: "No recent charge", cancelled: "Cancelled", charged_after_cancel: "▲ Charged after cancel" };
const CADENCE = { weekly: "weekly", monthly: "monthly", quarterly: "every 3 months", yearly: "yearly" };
async function loadSubscriptions() {
  if (!on("subscriptions")) return;
  const d = await api("/api/subscriptions");
  const t = d.totals;
  $("#sub-totals").innerHTML = [
    ["Per month", usd(t.monthly), css("--series-1")],
    ["Per year", usd(t.yearly), css("--series-2")],
    ["Active", String(t.count), css("--series-3")],
    ["Price increases", String(t.increases), t.increases ? "#fab219" : css("--border")],
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  $("#sub-list").innerHTML = d.subscriptions.length ? d.subscriptions.map((s, i) => `
    <div class="sub${["stopped", "cancelled"].includes(s.status) ? " dim" : ""}">
      <div class="bill-name"><strong>${esc(s.name)}</strong>
        <small>${esc(s.category)} · ${CADENCE[s.cadence]} · ${esc(s.account)}${s.bill_id ? " · also a bill" : ""}${SUB_STATE[s.status] ? ` · <span class="${s.status === "charged_after_cancel" ? "bad" : ""}">${SUB_STATE[s.status]}</span>` : ""}</small>
        ${s.change ? `<small class="${s.change.to > s.change.from ? "warn" : "good"}">${s.change.to > s.change.from ? "▲ Went up" : "▼ Went down"} from ${usd(s.change.from, true)} to ${usd(s.change.to, true)} on ${dayLabel(s.change.date)}</small>` : ""}</div>
      <div class="bill-amt">${usd(s.amount, true)}${s.varies ? "<small>varies</small>" : ""}</div>
      <div class="bill-due">${usd(s.yearly)}<small>a year</small></div>
      <div class="bill-due">${s.next_date ? dayLabel(s.next_date) : dayLabel(s.last_date)}<small>${s.next_date ? "next charge" : "last charge"}</small></div>
      <div class="filters">
        <select class="select sub-act" data-sub="${i}" aria-label="Change ${esc(s.name)}">
          <option value="">Options</option>
          ${["active", "stopped", "keep"].includes(s.status) ? `<option value="cancelled">I cancelled it</option>` : ""}
          ${s.status !== "keep" ? `<option value="keep">Keep, I use it</option>` : ""}
          ${["cancelled", "keep", "charged_after_cancel"].includes(s.status) ? `<option value="clear">Clear my mark</option>` : ""}
          <option value="ignore">Not a subscription</option>
        </select>
      </div>
    </div>`).join("")
    : `<p class="empty">No recurring charges found yet. They show up after two or three charges.</p>`;
  $("#sub-hidden").textContent = d.hidden ? `${d.hidden} hidden as not a subscription.` : "";
  $$(".sub-act").forEach((sel) => sel.onchange = async () => {
    const s = d.subscriptions[Number(sel.dataset.sub)];
    if (!sel.value) return;
    await api("/api/subscriptions/mark", { method: "POST", body: JSON.stringify({ key: s.key, status: sel.value }) });
    banner({ cancelled: `Marked ${esc(s.name)} cancelled. You'll get an alert if it charges again.`, keep: "Marked as one you keep.", ignore: `${esc(s.name)} hidden.`, clear: "Mark cleared." }[sel.value], 4000);
    loadSubscriptions();
  });
}

/* ------------------------------- health and milestones ------------------------------ */
async function loadHealth() {
  if (!on("health")) return;
  const h = await api("/api/health");
  $("#health-sub").textContent = `Based on ${h.period}.`;
  const color = h.score >= 80 ? css("--good") : h.score >= 50 ? "#fab219" : css("--critical");
  $("#health").innerHTML = `
    <div class="health">
      <div class="score" style="--pct:${h.score};--ring:${color}" role="img" aria-label="Score ${h.score} out of 100, ${h.grade}">
        <strong>${h.score}</strong><small>${h.grade}</small></div>
      <div class="health-parts">${h.parts.map((p) => `
        <div class="hp"><div class="hp-top"><span>${esc(p.label)}</span><span class="muted small">${esc(p.value)}</span></div>
          <div class="b-track" title="${esc(p.detail)}"><div class="b-fill" style="width:${p.score / p.max * 100}%"></div></div></div>`).join("")}</div>
    </div>
    <p class="health-rank small" id="health-rank" hidden></p>
    ${h.tips.length ? `<ul class="tips">${h.tips.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}`;
  if (typeof loadHealthRank === "function") loadHealthRank();  // peers.js
}
async function loadMilestones() {
  if (!on("milestones")) return;
  const m = await api("/api/milestones");
  $("#ms-sub").textContent = `Net worth today: ${usd(m.current)}.`;
  $("#milestones").innerHTML = `
    ${m.next ? `<div class="ms-next"><div class="hp-top"><span>Next: <strong>${usd(m.next)}</strong></span><span class="muted small">${m.progress}% of the way from ${usd(m.since)}</span></div>
      <div class="b-track"><div class="b-fill" style="width:${m.progress}%"></div></div>
      <p class="muted small">${m.eta ? `At your pace over the last year, around ${new Date(m.eta + "T12:00:00").toLocaleDateString("en-US", { month: "long", year: "numeric" })}.` : "Net worth hasn't grown over the last year, so there's no estimate yet."}</p></div>`
      : `<p>Every milestone reached. Add bigger ones in Settings.</p>`}
    <ul class="ms-list">${m.reached.slice().reverse().map((r) => `<li><span class="good">✓</span> ${usd(r.amount)} <span class="muted small">${r.before_history ? "before your history starts" : fullDate(r.date)}</span></li>`).join("")}</ul>`;
}

/* --------------------------------- receipts -------------------------------- */
let rcFilter = "unmatched", rcCurrent = null, rcPicked = undefined, rcCands = [], rcSearchTimer = null;
const rcFile = (r) => r.file_url || `/api/receipts/${r.id}/file`;
const rcThumb = (r) => r.content_type.startsWith("image/") && r.content_type !== "image/heic"
  ? `<img src="${rcFile(r)}" alt="" loading="lazy">` : `<span class="rc-doc">${r.content_type === "application/pdf" ? "PDF" : "Photo"}</span>`;
const rcWhat = (r) => [r.merchant || "Receipt", r.date ? dayLabel(r.date) : null, r.total !== null ? usd(r.total, true) : null].filter(Boolean).join(" · ");

async function loadReceipts() {
  const d = await api(`/api/receipts?status=${rcFilter}`);
  $$("[data-rc-filter]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.rcFilter === rcFilter)));
  $('[data-rc-filter="unmatched"]').textContent = `Needs a match (${d.unmatched})`;
  $('[data-rc-filter="all"]').textContent = `All receipts (${d.total})`;
  if (!d.ocr.photos) $("#rc-sub").textContent = "Upload photos or PDFs of receipts and attach each to its transaction. Install Tesseract to have Steward read the store, date and total for you.";
  $("#rc-list").innerHTML = d.items.length ? d.items.map((r) => `
    <div class="rc">
      <button class="rc-thumb" data-rc-open="${r.id}" aria-label="Open receipt">${rcThumb(r)}</button>
      <div class="rc-info">
        <strong>${esc(rcWhat(r))}</strong>
        ${r.transaction_id ? `<small class="good">✓ Matched to ${esc(r.tx_name)}, ${dayLabel(r.tx_date)}, ${usd(r.tx_amount, true)}${r.matched_by === "auto" ? " (automatically)" : ""}</small>`
          : r.matched_by === "none" ? `<small>Kept without a transaction</small>`
          : r.suggestions?.length ? `<div class="rc-sugg">${r.suggestions.map((s) => `
              <button class="btn rc-s" data-rc-match="${r.id}" data-tx="${esc(s.id)}">Match ${esc(s.name)} · ${dayLabel(s.date)} · ${usd(s.amount, true)}${s.why ? `<small>${esc(s.why)}</small>` : ""}</button>`).join("")}</div>`
          : `<small class="muted">No likely transaction yet. It may not have posted, or it was paid in cash.</small>`}
      </div>
      <button class="btn" data-rc-open="${r.id}">${r.transaction_id || r.matched_by === "none" ? "Open" : "Find match"}</button>
    </div>`).join("")
    : `<p class="empty">${rcFilter === "unmatched" ? "Every receipt is matched." : "No receipts yet."}</p>`;
  $$("#rc-list [data-rc-open]").forEach((b) => b.onclick = () => openReceipt(Number(b.dataset.rcOpen)));
  $$("#rc-list [data-rc-match]").forEach((b) => b.onclick = async () => {
    await api(`/api/receipts/${b.dataset.rcMatch}`, { method: "PATCH", body: JSON.stringify({ transaction_id: b.dataset.tx }) });
    banner("Receipt matched.", 3000);
    loadReceipts(); loadTransactions();
  });
}

async function uploadReceipts(files, txId) {
  files = [...files].slice(0, 20);
  if (!files.length) return;
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f, f.name));
  if (txId) fd.append("transaction_id", txId);
  banner(`Reading ${files.length} receipt${files.length === 1 ? "" : "s"}…`);
  const r = await fetch("/api/receipts", { method: "POST", body: fd });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { banner(esc(d.detail || d.message || "Upload failed"), 6000); return; }
  const auto = d.added.filter((x) => x.transaction_id && x.matched_by === "auto").length;
  const msg = txId ? "Receipt attached." : `${d.added.length} receipt${d.added.length === 1 ? "" : "s"} added${auto ? `, ${auto} matched automatically` : ""}.`;
  banner(esc(msg + (d.errors.length ? " Skipped: " + d.errors.join("; ") : "")), 6000);
  loadReceipts(); loadTransactions();
  if (d.added.length === 1 && !d.added[0].transaction_id && !txId) openReceipt(d.added[0].id);
}

function pickReceiptFor(txId) {
  const inp = document.createElement("input");
  inp.type = "file"; inp.accept = "image/*,application/pdf";
  inp.onchange = () => uploadReceipts(inp.files, txId);
  inp.click();
}

function renderRcMatch() {
  const r = rcCurrent;
  const picked = rcPicked === undefined ? null : rcPicked;
  if (rcPicked !== undefined) {
    const t = rcCands.find((c) => c.id === picked);
    $("#rc-match").innerHTML = picked ? `<p class="rc-cur">Will match <strong>${esc(t.name)}</strong>, ${dayLabel(t.date)}, ${usd(t.amount, true)}</p>`
      : `<p class="rc-cur muted">Will be kept without a transaction.</p>`;
  } else if (r.transaction_id) {
    $("#rc-match").innerHTML = `<p class="rc-cur">✓ <strong>${esc(r.tx_name)}</strong>, ${dayLabel(r.tx_date)}, ${usd(r.tx_amount, true)} <small class="muted">${esc(r.tx_account || "")}</small></p>
      <div class="filters"><button class="btn" type="button" id="rc-change">Change</button><button class="btn" type="button" id="rc-unmatch">Unmatch</button></div>`;
    $("#rc-change").onclick = () => showRcPicker();
    $("#rc-unmatch").onclick = () => { rcPicked = null; rcCands = []; renderRcMatch(); };
  } else {
    $("#rc-match").innerHTML = `<p class="rc-cur muted">${r.matched_by === "none" ? "Kept without a transaction." : "Not matched yet. Pick the transaction below."}</p>
      <div class="filters"><button class="btn" type="button" id="rc-nomatch">${r.matched_by === "none" ? "Look for a match" : "No transaction (paid cash)"}</button></div>`;
    $("#rc-nomatch").onclick = () => { if (r.matched_by === "none") showRcPicker(); else { rcPicked = null; renderRcMatch(); $("#rc-pick").hidden = true; } };
    if (r.matched_by !== "none") showRcPicker();
  }
}
async function loadRcCands() {
  const q = $("#rc-search").value.trim();
  rcCands = await api(`/api/receipts/${rcCurrent.id}/candidates?q=${encodeURIComponent(q)}`);
  $("#rc-cands").innerHTML = rcCands.length ? rcCands.map((t, i) => `
    <label class="pay-row${rcPicked === t.id ? " picked" : ""}"><input type="radio" name="rc-pick" value="${i}"${rcPicked === t.id ? " checked" : ""}>
      <span class="pay-when">${dayLabel(t.date)}</span>
      <span class="pay-what"><strong>${esc(t.name)}</strong><small>${esc(t.account)} · ${esc(t.category)}${t.why ? " · " + esc(t.why) : ""}</small></span>
      <span class="pay-amt">${usd(t.amount, true)}</span></label>`).join("")
    : `<p class="empty">No close matches. Search by name, or save the details and check back after it posts.</p>`;
  $$('input[name="rc-pick"]').forEach((x) => x.onchange = () => { rcPicked = rcCands[Number(x.value)].id; loadRcCands(); renderRcMatch(); });
}
function showRcPicker() { $("#rc-pick").hidden = false; loadRcCands(); }

async function openReceipt(id) {
  rcCurrent = await api(`/api/receipts/${id}`);
  rcPicked = undefined;
  const r = rcCurrent;
  $("#rc-title").textContent = r.merchant || "Receipt";
  $("#rc-image").innerHTML = r.content_type.startsWith("image/") && r.content_type !== "image/heic"
    ? `<a href="${rcFile(r)}" target="_blank" rel="noopener"><img src="${rcFile(r)}" alt="Receipt image"></a>`
    : `<div class="rc-doc big">${r.content_type === "application/pdf" ? "PDF" : "Photo"}</div><a class="btn" href="${rcFile(r)}" target="_blank" rel="noopener">Open ${esc(r.original_name || "file")} ↗</a>`;
  $("#rc-merchant").value = r.merchant || "";
  $("#rc-date").value = r.date || "";
  $("#rc-total").value = r.total ?? "";
  $("#rc-note").value = r.note || "";
  $("#rc-search").value = "";
  $("#rc-pick").hidden = true;
  $("#rc-error").hidden = true;
  renderRcMatch();
  if (!$("#rc-dialog").open) $("#rc-dialog").showModal();
}

/* Mark a bill paid: link one of your transactions, or record cash/check/etc. */
let payBill = null, payPick = null, payCands = [], paySearchTimer = null;
function payMode() { return document.querySelector('input[name="pay-mode"]:checked').value; }
function renderPayList() {
  $("#pay-list").innerHTML = payCands.length ? payCands.map((t, i) => `
    <label class="pay-row${payPick === t.id ? " picked" : ""}"><input type="radio" name="pay-pick" value="${i}"${payPick === t.id ? " checked" : ""}>
      <span class="pay-when">${dayLabel(t.date)}</span>
      <span class="pay-what"><strong>${esc(t.name)}</strong><small>${esc(t.account)} · ${esc(t.category)}</small></span>
      <span class="pay-amt">${usd(t.amount, true)}</span></label>`).join("")
    : `<p class="empty">No payments found. Try another search, or choose "Not in my transactions".</p>`;
  $$('input[name="pay-pick"]').forEach((r) => r.onchange = () => { payPick = payCands[Number(r.value)].id; renderPayList(); });
}
async function loadPayCands() {
  const q = $("#pay-search").value.trim();
  payCands = await api(`/api/bills/${payBill.id}/candidates?due=${payBill.due}&q=${encodeURIComponent(q)}`);
  renderPayList();
}
function setPayMode(m) {
  $("#pay-tx").hidden = m !== "tx";
  $("#pay-manual").hidden = m !== "manual";
  $("#pay-error").hidden = true;
}
async function openPayDialog(b) {
  payBill = b; payPick = null;
  $("#pay-title").textContent = `Mark ${b.name} paid`;
  $("#pay-sub").textContent = `For the payment due ${dayLabel(b.due)}. Pick the transaction that paid it, or record a payment your bank won't show.`;
  document.querySelector('input[name="pay-mode"][value="tx"]').checked = true;
  setPayMode("tx");
  $("#pay-search").value = "";
  $("#pay-method").value = "cash";
  $("#pay-date").value = TODAY_ISO();
  $("#pay-amount").value = b.typical ?? "";
  $("#pay-note").value = "";
  $("#pay-list").innerHTML = `<p class="empty">Looking for payments…</p>`;
  $("#pay-dialog").showModal();
  await loadPayCands();
}
const TODAY_ISO = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };

async function loadBillSuggestions() {
  const s = await api("/api/bills/suggestions");
  $("#bill-suggest-card").hidden = !s.length;
  $("#bill-suggest").innerHTML = s.map((x, i) => `
    <div class="sugg"><div><strong>${esc(x.name)}</strong><small>${esc(x.category)} · seen in ${x.seen_months} months${x.varies ? " · amount varies a little" : ""}</small></div>
      <span class="b-nums">${usd(x.amount, true)}</span><button class="btn" data-sugg="${i}">Add</button></div>`).join("");
  $$("[data-sugg]").forEach((x) => x.onclick = () => openBillForm(null, s[Number(x.dataset.sugg)]));
}

async function openBillForm(bill, preset) {
  editingBill = bill || null;
  const v = bill || preset || {};
  $("#bill-category").innerHTML = `<option value="">No category</option>` + catOptions(v.category || "");
  const accts = await api("/api/accounts");
  $("#bill-account").innerHTML = `<option value="">Not set</option>` + accts.filter((a) => ["depository", "credit"].includes(a.type))
    .map((a) => `<option value="${a.id}"${a.id === v.account_id ? " selected" : ""}>${esc(a.name)}</option>`).join("");
  $("#bill-name").value = v.name || "";
  $("#bill-amount").value = v.amount ?? "";
  $("#bill-frequency").value = v.frequency || "monthly";
  $("#bill-due").value = bill ? bill.next_due : v.due_date || "";
  $("#bill-url").value = v.pay_url || "";
  $("#bill-match").value = v.match || "";
  $("#bill-autopay").checked = !!v.autopay;
  $("#bill-notes").value = v.notes || "";
  $("#bill-form-title").textContent = bill ? `Edit ${bill.name}` : "Add a bill";
  $("#bill-save").textContent = bill ? "Save changes" : "Add bill";
  $("#bill-delete").hidden = !bill;
  $("#bill-form-card").hidden = false;
  $("#bill-form-card").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#bill-name").focus({ preventScroll: true });
}

/* ------------------------------- investments ------------------------------ */
const investState = { days: 365 };

async function loadInvestments() {
  const d = await api(`/api/investments?days=${investState.days}`);
  $("#i-total").textContent = usd(d.total);
  $("#i-accts").textContent = `${d.accounts.length} account${d.accounts.length === 1 ? "" : "s"}`;
  const ch = $("#i-change");
  ch.textContent = d.change === null ? "—" : `${signed(d.change)}${d.change_pct !== null ? ` (${d.change_pct > 0 ? "+" : ""}${d.change_pct}%)` : ""}`;
  ch.className = "tile-value " + (d.change >= 0 ? "up" : "down");
  const g = $("#i-gain");
  g.textContent = d.unrealized_gain === null ? "—" : signed(d.unrealized_gain);
  g.className = "tile-value " + (d.unrealized_gain >= 0 ? "up" : "down");
  $("#i-gain-sub").textContent = d.unrealized_gain === null ? "no cost basis reported yet"
    : `${d.unrealized_pct > 0 ? "+" : ""}${d.unrealized_pct}% on ${usd(d.cost_basis)} paid, for holdings with a cost basis`;

  render("chart-invest", {
    type: "line",
    data: { labels: d.history.dates.map(dayLabel), datasets: [{
      label: "Investments", data: d.history.values, borderColor: css("--series-1"), backgroundColor: css("--series-1") + "22",
      fill: true, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.15,
    }] },
    options: (() => { const o = baseOptions(); o.plugins.legend.display = false; return o; })(),
  });

  $("#i-type-sub").textContent = d.by_type.map((t) => `${t.type} ${t.percent}%`).join(" · ");
  render("chart-invest-type", {
    type: "bar",
    data: { labels: d.by_type.map((t) => t.type), datasets: [{
      label: "Value", data: d.by_type.map((t) => t.value), backgroundColor: css("--seq-500"), borderRadius: 4, borderSkipped: "start", maxBarThickness: 18,
    }] },
    options: {
      ...baseOptions(), indexAxis: "y",
      plugins: { ...baseOptions().plugins, legend: { display: false } },
      scales: {
        x: { grid: { color: css("--grid"), drawTicks: false }, border: { display: false }, ticks: { color: css("--text-muted"), callback: (v) => usd(v) } },
        y: { grid: { display: false }, border: { color: css("--axis") }, ticks: { color: css("--text-secondary") } },
      },
    },
  });

  const num = (n, dp = 2) => n === null || n === undefined ? "—" : Number(n).toLocaleString("en-US", { maximumFractionDigits: dp });
  $("#i-holdings").innerHTML = d.holdings.length
    ? `<thead><tr><th>Holding</th><th>Account</th><th>Shares</th><th>Price</th><th>Value</th><th>Gain</th><th>Share of portfolio</th></tr></thead><tbody>` +
      d.holdings.map((h) => `<tr>
        <td><strong>${esc(h.ticker || "—")}</strong><small>${esc(h.name)}</small></td>
        <td>${esc(h.account_name)}</td>
        <td>${num(h.quantity, 4)}</td>
        <td>${usd(h.price, true)}<small>${h.price_as_of ? dayLabel(h.price_as_of) : ""}</small></td>
        <td>${usd(h.value)}</td>
        <td class="${h.gain === null ? "" : h.gain >= 0 ? "up" : "down"}">${h.gain === null ? "—" : `${signed(h.gain)}<small>${h.gain_pct > 0 ? "+" : ""}${h.gain_pct}%</small>`}</td>
        <td>${h.weight}%</td></tr>`).join("") + `</tbody>`
    : `<tbody><tr><td class="empty">No holdings yet. Link a brokerage or 401(k), or add an account below.</td></tr></tbody>`;

  const manual = (await api("/api/accounts")).filter((a) => a.manual && a.type === "investment");
  $("#i-hold-acct").innerHTML = manual.length
    ? manual.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("")
    : `<option value="">Create an account first</option>`;
}

async function loadApiToken(regenerate = false) {
  // The token is the owner's to hand out; others don't see the card
  const ownerOnly = !!(ME.user && ME.user.role !== "owner");
  $("#api-card").hidden = !!ownerOnly;
  if (ownerOnly) return;
  const { token } = await api(regenerate ? "/api/token/regenerate" : "/api/token", regenerate ? { method: "POST" } : undefined);
  const inp = $("#api-token");
  inp.dataset.token = token;
  inp.value = inp.type === "text" && inp.dataset.shown ? token : "stw_" + "•".repeat(24);
  $("#api-example").textContent =
`curl -H "Authorization: Bearer <token>" ${location.origin}/api/v1/positions?group=ticker

GET /api/v1/positions?group=account|ticker   JSON: total_value, positions[ticker, name, type, quantity,
                                             price, value, cost_basis, gain, gain_pct, weight, account]
GET /api/v1/positions.csv                    same, as CSV
GET /api/v1/accounts                         balances for every account`;
}

/* ------------------------------ transactions ------------------------------ */
const txState = { offset: 0, limit: 50, cats: [] };
const MULTI_CAT = "__several__";
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/* The From/To dates for a quick range, in your own time zone */
function txRangeDates(key) {
  const now = new Date(), y = now.getFullYear(), m = now.getMonth();
  const back = (n) => { const d = new Date(now); d.setDate(d.getDate() - n); return d; };
  return {
    "this-month": [new Date(y, m, 1), now],
    "last-month": [new Date(y, m - 1, 1), new Date(y, m, 0)],
    "30d": [back(29), now],
    "90d": [back(89), now],
    "this-year": [new Date(y, 0, 1), now],
    "last-year": [new Date(y - 1, 0, 1), new Date(y - 1, 11, 31)],
  }[key]?.map(ymd) || null;
}

/* Every filter on the Transactions tab, as the query the server reads */
function txFilters() {
  let start = $("#tx-start").value, end = $("#tx-end").value;
  if (start && end && start > end) [start, end] = [end, start];
  const f = {
    q: $("#tx-q").value.trim(), category: txState.cats.join("|"), account: $("#tx-account").value,
    business: $("#tx-business").value, start, end,
    min_amount: $("#tx-min").value.trim(), max_amount: $("#tx-max").value.trim(),
    direction: $("#tx-direction").value, status: $("#tx-status").value,
  };
  return Object.fromEntries(Object.entries(f).filter(([, v]) => v));
}

function resetTxFilters({ keepAccount = false } = {}) {
  $("#tx-q").value = "";
  txState.cats = [];
  ["#tx-range", "#tx-start", "#tx-end", "#tx-min", "#tx-max", "#tx-direction", "#tx-status", "#tx-cat-find"].forEach((id) => { $(id).value = ""; });
  if (!keepAccount) { $("#tx-account").value = ""; $("#tx-business").value = ""; }
  syncTxCats();
}

/* Keep the quick category menu and the checkbox list in step with txState.cats */
function syncTxCats() {
  const sel = $("#tx-category");
  sel.querySelector(`option[value="${MULTI_CAT}"]`)?.remove();
  if (txState.cats.length > 1) {
    sel.insertAdjacentHTML("beforeend", `<option value="${MULTI_CAT}">${txState.cats.length} categories</option>`);
    sel.value = MULTI_CAT;
  } else {
    sel.value = txState.cats[0] || "";
    if (sel.value !== (txState.cats[0] || "")) {  // a category that isn't in the list (yet)
      sel.insertAdjacentHTML("beforeend", `<option value="${escAttr(txState.cats[0])}">${esc(txState.cats[0])}</option>`);
      sel.value = txState.cats[0];
    }
  }
  renderTxCatChecks();
}

function renderTxCatChecks() {
  const find = ($("#tx-cat-find").value || "").toLowerCase();
  const picked = new Set(txState.cats);
  const list = CATEGORIES.filter((c) => !find || c.toLowerCase().includes(find) || picked.has(c));
  $("#tx-cats").innerHTML = list.length ? list.map((c) => {
    const child = CATEGORY_INFO[c]?.parent && CATEGORIES.includes(CATEGORY_INFO[c].parent);
    return `<label class="tx-cat-check${child ? " is-child" : ""}"><input type="checkbox" value="${escAttr(c)}"${picked.has(c) ? " checked" : ""}> ${esc(c)}</label>`;
  }).join("") : `<p class="muted small">No category matches.</p>`;
  $$("#tx-cats input").forEach((box) => box.onchange = () => {
    const set = new Set(txState.cats);
    box.checked ? set.add(box.value) : set.delete(box.value);
    txState.cats = CATEGORIES.filter((c) => set.has(c)).concat([...set].filter((c) => !CATEGORIES.includes(c)));
    syncTxCats();
    txState.offset = 0; loadTransactions();
  });
}

/* Chips under the header for each filter in use, each with its own ✕ */
function renderTxActive() {
  const chips = [];
  const label = (id) => $(id).selectedOptions[0]?.textContent || "";
  const fmtDay = (v) => new Date(v + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  const start = $("#tx-start").value, end = $("#tx-end").value, range = $("#tx-range").value;
  if (start || end) {
    const text = range && range !== "custom" ? label("#tx-range")
      : start && end ? `${fmtDay(start)} – ${fmtDay(end)}` : start ? `From ${fmtDay(start)}` : `Through ${fmtDay(end)}`;
    chips.push([text, () => { ["#tx-range", "#tx-start", "#tx-end"].forEach((id) => { $(id).value = ""; }); }]);
  }
  const min = $("#tx-min").value.trim(), max = $("#tx-max").value.trim();
  const money = (v) => "$" + v.replace(/^\$/, "");
  if (min || max) chips.push([min && max ? `${money(min)} to ${money(max)}` : min ? `${money(min)} or more` : `Up to ${money(max)}`,
    () => { $("#tx-min").value = ""; $("#tx-max").value = ""; }]);
  if ($("#tx-direction").value) chips.push([label("#tx-direction"), () => { $("#tx-direction").value = ""; }]);
  if ($("#tx-status").value) chips.push([label("#tx-status"), () => { $("#tx-status").value = ""; }]);
  txState.cats.forEach((c) => chips.push([c, () => { txState.cats = txState.cats.filter((x) => x !== c); syncTxCats(); }]));
  if ($("#tx-account").value) chips.push([label("#tx-account"), () => { $("#tx-account").value = ""; }]);
  if ($("#tx-business").value) chips.push([label("#tx-business"), () => { $("#tx-business").value = ""; }]);
  if ($("#tx-q").value.trim()) chips.push([`“${$("#tx-q").value.trim()}”`, () => { $("#tx-q").value = ""; }]);
  const box = $("#tx-active");
  box.hidden = !chips.length;
  box.innerHTML = chips.map(([t], i) => `<button class="chip tx-chip" type="button" data-i="${i}" aria-label="Remove filter: ${escAttr(t)}">${esc(t)} <span aria-hidden="true">✕</span></button>`).join("")
    + (chips.length > 1 ? `<button class="link-btn" type="button" id="tx-chip-clear">Clear all</button>` : "");
  $$("#tx-active .tx-chip").forEach((b) => b.onclick = () => { chips[Number(b.dataset.i)][1](); txState.offset = 0; loadTransactions(); });
  if ($("#tx-chip-clear")) $("#tx-chip-clear").onclick = () => { resetTxFilters(); txState.offset = 0; loadTransactions(); };
  // The badge counts what's set inside the Filters panel
  const inPanel = (start || end ? 1 : 0) + (min || max ? 1 : 0) + ($("#tx-direction").value ? 1 : 0) + ($("#tx-status").value ? 1 : 0) + (txState.cats.length > 1 ? 1 : 0);
  $("#tx-more-n").hidden = !inPanel;
  $("#tx-more-n").textContent = inPanel;
}

function openTxPanel(open) {
  $("#tx-panel").hidden = !open;
  $("#tx-more").setAttribute("aria-expanded", String(open));
  if (open) renderTxCatChecks();
}

function wireTxFilters() {
  const refresh = () => { txState.offset = 0; loadTransactions(); };
  let t;
  const later = () => { clearTimeout(t); t = setTimeout(refresh, 350); };
  $("#tx-more").onclick = () => openTxPanel($("#tx-panel").hidden);
  $("#tx-done").onclick = () => openTxPanel(false);
  $("#tx-clear").onclick = () => { resetTxFilters(); refresh(); };
  $("#tx-panel").addEventListener("keydown", (e) => { if (e.key === "Escape") { openTxPanel(false); $("#tx-more").focus(); } });
  $("#tx-range").onchange = () => {
    const d = txRangeDates($("#tx-range").value);
    if (d) [$("#tx-start").value, $("#tx-end").value] = d;
    else if (!$("#tx-range").value) { $("#tx-start").value = ""; $("#tx-end").value = ""; }
    else $("#tx-start").focus();
    refresh();
  };
  // Typing a date yourself turns the quick range into "Custom dates"
  ["#tx-start", "#tx-end"].forEach((id) => $(id).onchange = () => {
    $("#tx-range").value = $("#tx-start").value || $("#tx-end").value ? "custom" : "";
    refresh();
  });
  ["#tx-min", "#tx-max"].forEach((id) => $(id).oninput = later);
  $("#tx-direction").onchange = refresh;
  $("#tx-status").onchange = refresh;
  $("#tx-flagged").onclick = () => { $("#tx-status").value = $("#tx-status").value === "flagged" ? "" : "flagged"; refresh(); };
  $("#tx-cat-find").oninput = renderTxCatChecks;
  $("#tx-category").onchange = () => {
    const v = $("#tx-category").value;
    if (v === MULTI_CAT) { openTxPanel(true); return; }
    txState.cats = v ? [v] : [];
    syncTxCats(); refresh();
  };
}
let CATEGORIES = [];
let CATEGORY_INFO = {};   // name -> { kind, parent, builtin, custom, locked, replaces, transactions }
let CATEGORY_KINDS = { spending: "Spending", income: "Income", transfer: "Transfer (not counted)" };
const NEW_CAT = "__new__";
const escAttr = (s) => esc(s).replace(/"/g, "&quot;");

async function loadCategories() {
  try {
    const d = await api("/api/categories/details");
    CATEGORIES = d.categories.map((c) => c.name);
    CATEGORY_INFO = Object.fromEntries(d.categories.map((c) => [c.name, c]));
    CATEGORY_KINDS = d.kinds || CATEGORY_KINDS;
  } catch {
    CATEGORIES = await api("/api/categories");
    CATEGORY_INFO = {};
  }
  $("#tx-category").innerHTML = `<option value="">All categories</option>` + catOptions("", { addNew: false });
  syncTxCats();
  const keepRule = $("#rule-category").value;
  $("#rule-category").innerHTML = `<option value="">No change</option>` + catOptions(keepRule);
  renderCategoryList();
}

/* Category <option>s, subcategories indented under their group, ending with "Add new category…". */
function catOptions(selected, { addNew = true, list = CATEGORIES } = {}) {
  let html = list.map((c) => {
    const child = CATEGORY_INFO[c]?.parent && list.includes(CATEGORY_INFO[c].parent);
    return `<option value="${escAttr(c)}"${c === selected ? " selected" : ""}>${child ? "\u00a0\u00a0\u00a0↳ " : ""}${esc(c)}</option>`;
  }).join("");
  if (selected && !list.includes(selected)) html = `<option value="${escAttr(selected)}" selected>${esc(selected)}</option>` + html;
  return html + (addNew ? `<option value="${NEW_CAT}">+ Add new category…</option>` : "");
}

/* Any category dropdown: picking "Add new category…" opens the form, then selects the new one
   and lets the dropdown's own change handler run as if it had been picked. Cancel puts it back. */
document.addEventListener("focusin", (e) => {
  const t = e.target;
  if (t.tagName === "SELECT" && t.value !== NEW_CAT) t.dataset.prev = t.value;
}, true);
document.addEventListener("change", async (e) => {
  const sel = e.target;
  if (sel.tagName !== "SELECT") return;
  if (sel.value !== NEW_CAT) { sel.dataset.prev = sel.value; return; }
  e.stopImmediatePropagation();
  const amount = Number(sel.closest(".tx")?.querySelector(".tx-amount")?.textContent.replace(/[^0-9.-]/g, ""));
  const name = await openCategoryForm(null, { kind: amount > 0 ? "income" : "spending" });
  if (!name) {
    sel.value = sel.dataset.prev ?? "";
    if (sel.value === NEW_CAT || sel.selectedIndex < 0) sel.selectedIndex = 0;
    return;
  }
  const lead = sel.options[0]?.value === "" ? sel.options[0].outerHTML : "";   // "No change", "No category"
  sel.innerHTML = lead + catOptions(name, { list: sel.id === "b-add-cat" ? budgetableCategories() : CATEGORIES });
  sel.value = name;
  sel.dataset.prev = name;
  sel.dispatchEvent(new Event("change", { bubbles: true }));
}, true);

/* ----------------------------- your categories ----------------------------- */
let catEditing = null;
const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
function openCategoryForm(existing, preset = {}) {
  catEditing = existing || null;
  const info = existing ? CATEGORY_INFO[existing] || {} : {};
  const groups = CATEGORIES.filter((c) => !CATEGORY_INFO[c]?.parent && c !== existing && !["Transfer", "Credit Card Payment"].includes(c));
  $("#cat-title").textContent = existing ? `Edit ${existing}` : "New category";
  $("#cat-name").value = existing || "";
  $("#cat-name").disabled = !!info.locked;
  $("#cat-kind").innerHTML = Object.entries(CATEGORY_KINDS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  $("#cat-kind").value = info.kind || preset.kind || "spending";
  $("#cat-kind").disabled = !!(info.builtin && !info.custom) || !!info.locked;
  const hasKids = existing && CATEGORIES.some((c) => CATEGORY_INFO[c]?.parent === existing);
  $("#cat-parent").innerHTML = `<option value="">None (top level)</option>` + groups.map((c) => `<option value="${escAttr(c)}">${esc(c)}</option>`).join("");
  $("#cat-parent").value = info.parent || "";
  $("#cat-parent").disabled = !!hasKids;
  $("#cat-hint").textContent = info.locked ? `${existing} is used for income, transfers or taxes, so its name and kind stay as they are.`
    : hasKids ? `${existing} is a group with its own subcategories.`
    : info.builtin && !info.custom ? "Renaming moves every transaction, rule, budget and bill to the new name, and future syncs use it too."
    : "Spending counts toward budgets and spending charts. Income counts as money in. Transfers between your own accounts aren't counted either way.";
  $("#cat-error").hidden = true;
  $("#cat-remove").hidden = !existing || !!info.locked;
  $("#cat-move-wrap").hidden = true;
  $$("#cat-name, #cat-kind, #cat-parent").forEach((el) => el.closest("label").hidden = false);
  $("#cat-save").textContent = existing ? "Save" : "Add category";
  $("#cat-save").className = "btn btn-primary";
  const dlg = $("#cat-dialog");
  dlg.showModal();
  if (!info.locked) $("#cat-name").focus();
  return new Promise((resolve) => { catResolve = resolve; });
}
let catResolve = null;
function closeCategoryForm(result) {
  $("#cat-dialog").close();
  const r = catResolve; catResolve = null;
  r?.(result);
}
async function saveCategoryForm(e) {
  e.preventDefault();
  const err = $("#cat-error");
  err.hidden = true;
  const name = $("#cat-name").value.trim();
  const body = { kind: $("#cat-kind").value, parent: $("#cat-parent").value || null };
  try {
    let r;
    if (!$("#cat-move-wrap").hidden) {
      r = await api(`/api/categories?name=${encodeURIComponent(catEditing)}&move_to=${encodeURIComponent($("#cat-move").value)}`, { method: "DELETE" });
      banner(`Removed ${esc(r.removed)}. ${plural(r.transactions, "transaction")} moved to ${esc(r.moved_to)}.`, 4000);
      await refreshAfterCategories();
      return closeCategoryForm(r.moved_to);
    }
    if (catEditing) {
      const other = name.toLowerCase() !== catEditing.toLowerCase() && CATEGORIES.find((c) => c.toLowerCase() === name.toLowerCase());
      if (other && !(await ask({ title: `Merge into ${other}?`, body: `${other} already exists. Everything in ${catEditing} moves to ${other} and ${catEditing} goes away.`, ok: "Merge" }))) return;
      r = await api("/api/categories", { method: "PATCH", body: JSON.stringify({ name: catEditing, new_name: name, ...body }) });
    } else {
      r = await api("/api/categories", { method: "POST", body: JSON.stringify({ name, ...body }) });
    }
    await refreshAfterCategories();
    closeCategoryForm(r.name);
  } catch (ex) { err.textContent = ex.message; err.hidden = false; }
}
function startRemoveCategory() {
  const others = CATEGORIES.filter((c) => c !== catEditing);
  $("#cat-move").innerHTML = catOptions(others.includes("Other") ? "Other" : others[0], { addNew: false, list: others });
  const n = CATEGORY_INFO[catEditing]?.transactions || 0;
  $("#cat-move-label").textContent = `Move its ${plural(n, "transaction")}, rules, budget and bills to `;
  $("#cat-move-wrap").hidden = false;
  $$("#cat-name, #cat-kind, #cat-parent").forEach((el) => el.closest("label").hidden = true);
  const kids = CATEGORIES.filter((c) => CATEGORY_INFO[c]?.parent === catEditing);
  $("#cat-hint").textContent = kids.length ? `Its subcategories (${kids.join(", ")}) stay, as top-level categories.` : "";
  $("#cat-title").textContent = `Remove ${catEditing}`;
  $("#cat-remove").hidden = true;
  $("#cat-save").textContent = `Remove ${catEditing}`;
  $("#cat-save").className = "btn btn-danger";
}
async function refreshAfterCategories() {
  await loadCategories();
  await Promise.all([loadTransactions(), loadSpending(), loadCashflow(), loadThisMonth(), loadRules(), loadBudgets()].map((p) => p.catch(() => {})));
}
function renderCategoryList() {
  const box = $("#cat-list");
  if (!box) return;
  box.innerHTML = CATEGORIES.map((c) => {
    const i = CATEGORY_INFO[c] || {};
    const bits = [CATEGORY_KINDS[i.kind] || "Spending"];
    if (i.replaces?.length) bits.push(`was ${i.replaces.join(", ")}`);
    if (i.transactions) bits.push(plural(i.transactions, "transaction"));
    if (i.builtin && !i.custom) bits.push("built-in");
    return `<div class="cat-row${i.parent ? " cat-child" : ""}"><div><strong>${i.parent ? "↳ " : ""}${esc(c)}</strong><small class="muted">${esc(bits.join(" · "))}</small></div>
      <button class="btn" type="button" data-cat-edit="${escAttr(c)}">Edit</button></div>`;
  }).join("");
  $$("[data-cat-edit]").forEach((b) => b.onclick = () => openCategoryForm(b.dataset.catEdit));
}
function budgetableCategories(budgeted = new Set()) {
  return CATEGORIES.filter((c) => !budgeted.has(c) && (CATEGORY_INFO[c] ? CATEGORY_INFO[c].kind === "spending"
    : !["Income", "Paycheck", "Transfer", "Credit Card Payment", "Investments"].includes(c)));
}

let txSeq = 0;
async function loadTransactions() {
  const seq = ++txSeq;
  const f = txFilters();
  const p = new URLSearchParams({ ...f, limit: txState.limit, offset: txState.offset });
  $("#tx-csv").href = "/api/export.csv" + (Object.keys(f).length ? "?" + new URLSearchParams(f) : "");
  renderTxActive();
  let d;
  try { d = await api("/api/transactions?" + p); }
  catch (e) {
    if (seq === txSeq) { $("#tx-count").textContent = "Couldn't load transactions"; banner("Transactions didn't load: " + e.message, 10000); }
    return;
  }
  // A slower, older request (e.g. the unfiltered list from page load) must not overwrite a newer filter
  if (seq !== txSeq) return;
  $("#tx-count").textContent = `${d.total.toLocaleString()} transaction${d.total === 1 ? "" : "s"}`
    + (d.total && d.money_out ? ` · ${usd(d.money_out)} out` : "") + (d.total && d.money_in ? ` · ${usd(d.money_in)} in` : "");
  $("#tx-list").innerHTML = d.items.length
    ? d.items.map((t) => `
      <div class="tx${t.flagged_at ? " is-flagged" : ""}" data-id="${t.id}">
        <div class="tx-date muted small">${dayLabel(t.date)}</div>
        <div class="tx-name">
          <div>${esc(t.merchant || t.name)}${t.pending ? ' <span class="pill">pending</span>' : ""}${t.locked ? ' <span class="pill" title="This month is closed">🔒 closed</span>' : ""}${t.reconciled_in ? ' <span class="pill" title="Matched to a statement">✓ reconciled</span>' : t.cleared ? ' <span class="pill" title="Ticked against a statement">cleared</span>' : ""}</div>
          <div class="tx-acct muted small"><span class="tx-date-m">${dayLabel(t.date)} · </span><button class="link-btn tx-acct-btn" data-acct="${esc(t.account_id)}" title="Show only this account"><span class="acct-n">${ACCT_ICON[t.account_type] || "🏦"} ${t.institution && !(t.account_name || "").toLowerCase().startsWith(t.institution.toLowerCase()) ? `<span class="acct-i">${esc(t.institution)} · </span>` : ""}${esc(t.account_name)}</span>${t.account_mask ? `<span class="acct-m">&nbsp;••${esc(t.account_mask)}</span>` : ""}</button></div>
        </div>
        <div class="tx-cat-col">
          ${t.splits.length ? `<div class="tx-splits">${t.splits.map((p) => `<span>${esc(p.category)} ${usd(Math.abs(p.amount), true)}${p.business ? ` · ${esc(p.business)}` : ""}</span>`).join("")}</div>`
            : `<select class="select tx-cat" aria-label="Category" data-prev="${escAttr(t.category)}"${t.locked ? " disabled" : ""}>${catOptions(t.category)}</select>`}
          <div class="tx-src">${t.splits.length ? "split" : t.category_source === "user" ? "set by you" : t.category_source === "transfer" ? "matched transfer" : "auto: " + t.category_source}
            ${BUSINESSES.length && !t.splits.length ? `<select class="tx-biz" aria-label="Business or personal"${t.locked ? " disabled" : ""}><option value="">Personal</option>${BUSINESSES.map((b) => `<option value="${b.id}"${b.id === t.business_id ? " selected" : ""}>${esc(b.name)}</option>`).join("")}</select>` : ""}
            ${t.locked ? "" : `<button class="link-btn tx-split" data-split="${t.id}">${t.splits.length ? "Edit split" : "Split"}</button>`}</div>
        </div>
        <div class="tx-amount ${t.amount > 0 ? "up" : ""}">${usd(t.amount, true)}
          <button class="tx-flag${t.flagged_at ? " on" : ""}" data-flag="${t.id}" aria-pressed="${!!t.flagged_at}"
            title="${t.flagged_at ? `Flagged ${dayLabel(t.flagged_at.slice(0, 10))}. Tap when you've reviewed it.` : "Flag to review later"}">${t.flagged_at ? "⚑ Flagged" : "⚐ Flag"}</button>
          ${t.receipt_ids?.length ? `<button class="rc-btn has" data-rc-open="${t.receipt_ids[0]}" title="View receipt" aria-label="View receipt">🧾 Receipt</button>`
            : t.amount < 0 ? `<button class="rc-btn" data-rc-attach="${t.id}" title="Attach a receipt" aria-label="Attach a receipt">+ Receipt</button>` : ""}</div>
      </div>`).join("")
    : `<p class="empty">No transactions match.</p>`;
  $("#tx-page").textContent = d.total ? `${txState.offset + 1}–${Math.min(txState.offset + txState.limit, d.total)}` : "";
  const fl = d.flagged || 0, onlyFlagged = $("#tx-status").value === "flagged";
  $("#tx-flagged").hidden = !fl && !onlyFlagged;
  $("#tx-flagged-n").textContent = fl ? `(${fl})` : "";
  $("#tx-flagged").setAttribute("aria-pressed", String(onlyFlagged));
  $$("#tx-list [data-flag]").forEach((b) => b.onclick = async () => {
    const on = b.getAttribute("aria-pressed") !== "true";
    try {
      await api(`/api/transactions/${b.dataset.flag}`, { method: "PATCH", body: JSON.stringify({ flagged: on }) });
      if (!on && onlyFlagged) banner("Marked reviewed.", 2500);
    } catch (e) { banner(esc(e.message), 5000); }
    loadTransactions();
  });
  $$("#tx-list [data-rc-open]").forEach((b) => b.onclick = () => openReceipt(Number(b.dataset.rcOpen)));
  $$("#tx-list [data-rc-attach]").forEach((b) => b.onclick = () => pickReceiptFor(b.dataset.rcAttach));
  $$("#tx-list [data-acct]").forEach((b) => b.onclick = () => {
    const sel = $("#tx-account");
    sel.value = sel.value === b.dataset.acct ? "" : b.dataset.acct;
    txState.offset = 0; loadTransactions();
  });
  $$("#tx-list [data-split]").forEach((b) => b.onclick = () => openSplit(d.items.find((t) => t.id === b.dataset.split)));
  $$("#tx-list .tx-biz").forEach((sel) => sel.onchange = async () => {
    const row = sel.closest(".tx");
    const name = row.querySelector(".tx-name div").textContent.trim();
    const label = sel.value ? sel.selectedOptions[0].textContent : "personal";
    const all = await ask({ title: `Mark as ${label}`, body: `Also tag everything from "${name}", now and in future syncs?`,
                            ok: `All from ${name.length > 24 ? "this merchant" : name}`, cancel: "Just this one" });
    try {
      const r = await api(`/api/transactions/${row.dataset.id}`, { method: "PATCH", body: JSON.stringify({ business_id: sel.value || null, apply_to_merchant_business: all }) });
      if (all) banner(`Rule saved. ${r.recategorized} transactions updated.`, 4000);
    } catch (e) { banner(esc(e.message), 5000); }
    loadTransactions(); loadBusiness(); loadTaxes(); loadBudgets(); loadSpending(); loadRules();
  });
  $("#tx-prev").disabled = txState.offset === 0;
  $("#tx-next").disabled = txState.offset + txState.limit >= d.total;
  decorateTxEvents(d.items);  // event budget chips (events.js)
  decorateTxFunds(d.items);   // sinking fund chips (funds.js)
  $$(".tx-cat").forEach((sel) => {
    sel.onchange = async () => {
      const row = sel.closest(".tx");
      const name = row.querySelector(".tx-name div").textContent.trim();
      const all = await ask({ title: `Change to ${sel.value}`, body: `Also change everything from "${name}", now and in future syncs?`,
                              ok: `All from ${name.length > 24 ? "this merchant" : name}`, cancel: "Just this one" });
      const r = await api(`/api/transactions/${row.dataset.id}`, {
        method: "PATCH", body: JSON.stringify({ category: sel.value, apply_to_merchant: all }),
      });
      if (all) banner(`Rule saved. ${r.recategorized} transactions recategorized.`, 4000);
      await Promise.all([loadTransactions(), loadSpending(), loadCashflow(), loadThisMonth(), loadCategories(), loadRules(), loadBudgets()]);
    };
  });
}

// "Chase · Sapphire ••1234": institution, account name and last 4, so two cards from one bank are told apart
const ACCT_ICON = { depository: "🏦", credit: "💳", loan: "📄", investment: "📈", property: "🏠" };
const acctLabel = (a) => {
  const name = a.account_name ?? a.name ?? "", inst = a.institution || "", mask = a.account_mask ?? a.mask;
  const head = inst && !name.toLowerCase().startsWith(inst.toLowerCase()) ? `${inst} · ${name}` : name;
  return mask ? `${head} ••${mask}` : head;
};

// Makes text safe to put in HTML, inside tags and inside quoted attributes alike
const esc = (s) => String(s || "").replace(/[<>&"']/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" }[c]));

/* -------------------------------- accounts -------------------------------- */
async function loadAccounts() {
  const accts = await api("/api/accounts");
  const keep = $("#tx-account").value;
  $("#tx-account").innerHTML = `<option value="">All accounts</option>` + accts.filter((a) => a.type !== "property").map((a) => `<option value="${a.id}">${esc(acctLabel(a))}</option>`).join("");
  $("#tx-account").value = keep;
  $("#rule-account").innerHTML = `<option value="">Any account</option>` + accts.filter((a) => !a.manual).map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("");
  const groups = { depository: "Cash", investment: "Investments", property: "House, vehicles & other assets", credit: "Credit cards", loan: "Loans", other: "Other" };
  $("#acct-sub").textContent = accts.length ? `${accts.length} accounts` : "Nothing linked yet.";
  $("#acct-list").innerHTML = accts.length
    ? Object.entries(groups).map(([type, title]) => {
        const rows = accts.filter((a) => a.type === type);
        if (!rows.length) return "";
        return `<div class="acct-group"><h3>${title}</h3>` + rows.map((a) => `
          <div class="acct">
            <div>${esc(a.name)} <small>${a.manual ? assetNote(a) : esc(a.institution) + (a.mask ? " ••" + a.mask : "")}</small>
              ${a.is_demo ? '<span class="pill">demo</span>' : ""}
              ${a.status !== "ok" ? `<span class="pill">needs attention: ${esc(a.status)}</span>` : ""}
            </div>
            <div class="tx-amount">${usd(a.balance, a.type !== "property")}</div>
            <div class="filters">
              <button class="btn" data-hide="${a.id}" data-val="${a.hidden ? 0 : 1}">${a.hidden ? "Include" : "Exclude"}</button>
              ${a.manual ? `
                ${a.type === "investment" ? "" : `<button class="btn" data-value="${a.id}" data-name="${esc(a.name)}" data-bal="${a.balance}" data-rate="${a.annual_change ?? 0}">Update value</button>`}
                ${a.address ? `<button class="btn" data-estimate="${a.id}">Get estimate</button>` : ""}
                <button class="btn" data-remove="${a.id}" data-name="${esc(a.name)}">Remove</button>` : `
                ${a.status !== "ok" && !a.is_demo ? `<button class="btn" data-relink="${a.item_id}">Reconnect</button>` : ""}
                ${["depository", "credit", "loan"].includes(a.type) && on("reconcile") ? `<button class="btn" data-reconcile="${a.id}">Reconcile</button>` : ""}
                <button class="btn" data-unlink="${a.item_id}" data-name="${esc(a.institution)}">Unlink</button>`}
            </div>
          </div>`).join("") + `</div>`;
      }).join("")
    : `<p class="empty">Link a bank, or load demo data to look around first.</p>`;
  loadDuplicates();
  $$("[data-hide]").forEach((b) => b.onclick = async () => {
    await api(`/api/accounts/${b.dataset.hide}`, { method: "PATCH", body: JSON.stringify({ hidden: Number(b.dataset.val) }) });
    refreshAll();
  });
  $$("[data-unlink]").forEach((b) => b.onclick = async () => {
    if (!await ask({ title: `Unlink ${b.dataset.name}?`, body: "Its accounts, transactions and balance history are deleted from Steward.", ok: "Unlink" })) return;
    await api(`/api/items/${b.dataset.unlink}`, { method: "DELETE" });
    refreshAll();
  });
  $$("[data-relink]").forEach((b) => b.onclick = () => openLink(b.dataset.relink));
  $$("[data-reconcile]").forEach((b) => b.onclick = () => openReconcile(b.dataset.reconcile));  // ledger.js
  $$("[data-value]").forEach((b) => b.onclick = async () => {
    const v = await ask({ title: `What is ${b.dataset.name} worth today?`, ok: "Next", input: String(Math.round(Number(b.dataset.bal))) });
    if (v === null) return;
    const value = Number(String(v).replace(/[$,\s]/g, ""));
    if (!isFinite(value) || value < 0) return banner("That doesn't look like a dollar amount.", 5000);
    const r = await ask({ title: "Yearly change %", body: "For example 3 for a house, -15 for a car.", ok: "Save", input: b.dataset.rate });
    const body = { value };
    if (r !== null && r.trim() !== "" && isFinite(Number(r))) body.annual_change = Number(r);
    try {
      await api(`/api/assets/${b.dataset.value}`, { method: "PATCH", body: JSON.stringify(body) });
      banner("Value updated.", 4000);
      refreshAll();
    } catch (e) { banner(e.message, 8000); }
  });
  $$("[data-estimate]").forEach((b) => b.onclick = async () => {
    banner("Looking up an estimate…");
    try {
      const e = await api(`/api/assets/${b.dataset.estimate}/estimate`, { method: "POST" });
      banner(`Estimated at ${usd(e.price)}` + (e.low ? ` (range ${usd(e.low)}–${usd(e.high)})` : "") + ". It will refresh monthly until you type in your own value.", 8000);
      refreshAll();
    } catch (e) { banner(e.message, 10000); }
  });
  $$("[data-remove]").forEach((b) => b.onclick = async () => {
    if (!await ask({ title: `Remove ${b.dataset.name}?`, body: "Its value history is deleted too.", ok: "Remove" })) return;
    await api(`/api/assets/${b.dataset.remove}`, { method: "DELETE" });
    refreshAll();
  });
}

function assetNote(a) {
  const rate = a.annual_change ? `${a.annual_change > 0 ? "+" : ""}${a.annual_change}%/yr` : "";
  const src = a.value_source === "rentcast" ? "estimate from RentCast" : a.value_date ? `value set ${dayLabel(a.value_date)}` : "";
  return [esc(a.subtype), src, rate].filter(Boolean).join(" · ");
}

const ASSET_DEFAULTS = { home: ["Home", 3], vehicle: ["", -15], other: ["", 0], debt: ["", 0] };
function syncAssetForm() {
  const kind = $("#asset-kind").value;
  $("#asset-rate").value = ASSET_DEFAULTS[kind][1];
  $("#asset-name").placeholder = { home: "e.g. Home", vehicle: "e.g. 2022 Ford F-150", other: "e.g. Boat", debt: "e.g. Loan from family" }[kind];
  $("#asset-address-wrap").hidden = kind !== "home";
  $("#asset-hint").textContent = kind === "home"
    ? (STATUS.rentcast_configured
        ? "Leave the value blank and give the address to have RentCast estimate it. The estimate refreshes monthly; typing a value yourself turns that off."
        : "Add a free RENTCAST_API_KEY to .env to have home values estimated from the address and refreshed monthly. Until then, enter the value yourself.")
    : kind === "vehicle" ? "Kelley Blue Book or Edmunds give a good private-party value to start from." : "";
}

/* ---------------------------------- rules --------------------------------- */
async function loadRules() {
  RULES = await api("/api/rules");
  $("#rule-list").innerHTML = RULES.length
    ? RULES.map((r) => `<div class="rule${r.enabled ? "" : " dim"}"><div>${ruleText(r) || "any transaction"}${r.priority ? ` <span class="pill">priority ${r.priority}</span>` : ""}</div>
        <div>${[r.category ? esc(r.category) : null, r.business ? `→ ${esc(r.business)}` : null].filter(Boolean).join(" ")}</div>
        <div class="filters"><button class="btn" data-rule-edit="${r.id}">Edit</button><button class="btn" data-rule="${r.id}">Delete</button></div></div>`).join("")
    : `<p class="empty">No rules yet. Change a category on a transaction and choose "also make a rule", or add one above.</p>`;
  $$("[data-rule]").forEach((b) => b.onclick = async () => {
    const r = await api(`/api/rules/${b.dataset.rule}`, { method: "DELETE" });
    banner(`Rule deleted. ${r.recategorized} transactions recategorized.`, 4000);
    if (editingRule && editingRule.id === Number(b.dataset.rule)) fillRuleForm(null);
    refreshAll();
  });
  $$("[data-rule-edit]").forEach((b) => b.onclick = () => { fillRuleForm(RULES.find((r) => r.id === Number(b.dataset.ruleEdit))); $("#rules-card").scrollIntoView({ behavior: "smooth" }); });
}

async function loadDuplicates() {
  const box = $("#dup-note");
  let groups = [];
  try { groups = await api("/api/duplicates"); } catch { /* not fatal */ }
  box.hidden = !groups.length;
  if (!groups.length) return;
  const n = groups.reduce((s, g) => s + g.duplicates.length, 0);
  box.innerHTML = `<div><strong>${n} account${n === 1 ? " is" : "s are"} linked more than once,</strong> so ${n === 1 ? "its" : "their"} balances and transactions are counted twice.</div>
    <ul>${groups.map((g) => `<li>${esc(g.keep.name)}${g.keep.mask ? " ••" + esc(g.keep.mask) : ""} at ${esc(g.keep.institution)}: ${g.duplicates.length + 1} copies</li>`).join("")}</ul>
    <button class="btn btn-primary" id="dup-merge">Merge duplicates</button>
    <small class="muted">Keeps the first connection. Transactions only an extra copy has are moved over, your categories, notes, splits and receipts are kept, and connections left empty are removed at Plaid.</small>`;
  $("#dup-merge").onclick = async () => {
    if (!await ask({ title: `Merge ${n} duplicate account${n === 1 ? "" : "s"}?`, body: "Each account is kept once with all of its transactions. This can't be undone.", ok: "Merge" })) return;
    banner("Merging duplicates…");
    try {
      const r = await api("/api/duplicates/merge", { method: "POST", body: "{}" });
      banner(`Merged ${r.accounts} duplicate account${r.accounts === 1 ? "" : "s"}. ${r.moved} transactions moved over, ${r.merged} double-counted copies removed` +
        (r.connections_removed ? `, ${r.connections_removed} extra connection${r.connections_removed === 1 ? "" : "s"} removed.` : "."), 10000);
      refreshAll();
    } catch (e) { banner("Merge failed: " + e.message, 10000); }
  };
}

/* --------------------------------- Plaid ---------------------------------- */
function loadPlaidScript() {
  if (window.Plaid) return Promise.resolve();
  return new Promise((res, rej) => {
    const s = document.createElement("script");
    s.src = "https://cdn.plaid.com/link/v2/stable/link-initialize.js";
    s.onload = res;
    s.onerror = () => rej(new Error("Could not load Plaid Link. Check your internet connection."));
    document.head.appendChild(s);
  });
}

async function openLink(itemId) {
  try {
    await loadPlaidScript();
    const { link_token } = await api("/api/plaid/link-token", { method: "POST", body: JSON.stringify(itemId ? { item_id: itemId } : {}) });
    window.Plaid.create({
      token: link_token,
      onSuccess: async (public_token) => {
        banner("Linking and pulling transactions…");
        try {
          const r = itemId ? await api("/api/sync", { method: "POST" }) : await api("/api/plaid/exchange", { method: "POST", body: JSON.stringify({ public_token }) });
          if (r.duplicate) {
            $("#banner").hidden = true;
            await ask({
              title: `${r.institution} is already linked`,
              body: `${r.accounts.join(", ")} ${r.accounts.length === 1 ? "is" : "are"} already in Steward, so nothing was added and the extra connection was removed.` +
                (r.needs_reconnect ? " If it stopped updating, use Reconnect on the Accounts tab instead of linking it again." : ""),
              ok: "OK", cancel: "Close",
            });
          } else if (r.skipped?.length) {
            banner(`Linked ${esc(r.institution)}. ${r.added ?? 0} transactions imported. Skipped ${r.skipped.map(esc).join(", ")}: already linked.`, 10000);
          } else {
            banner(`Linked. ${r.added ?? ""} transactions imported.`.replace("  ", " "), 6000);
          }
          refreshAll();
        } catch (e) { banner("Link failed: " + e.message, 8000); }
      },
      onExit: (err) => { if (err) banner("Link cancelled: " + (err.display_message || err.error_message || ""), 6000); },
    }).open();
  } catch (e) {
    banner(e.message, 8000);
  }
}

/* ------------------------------ shared helpers for the new tabs ------------------------------ */
const totalsRow = (items) => items.map(([k, v, c, sub]) =>
  `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong>${sub ? `<small class="muted">${sub}</small>` : ""}</div>`).join("");
const lineDs = (label, data, color, extra = {}) => ({
  label, data, borderColor: color, backgroundColor: color + "22", borderWidth: 2, pointRadius: 0, pointHoverRadius: 4,
  pointHoverBorderColor: css("--surface-1"), pointHoverBorderWidth: 2, tension: 0.15, ...extra,
});
async function download(path, body, fallbackName) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  if (!r.ok) { const e = await r.json().catch(() => ({})); throw new Error(e.detail || e.message || `Download failed (${r.status})`); }
  const name = (r.headers.get("content-disposition") || "").match(/filename=([^;]+)/)?.[1] || fallbackName;
  const url = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
const KIND_LABEL = { income: "Income", bill: "Bill", tax: "Estimated tax", yours: "Added by you" };
let BUSINESSES = [];
async function loadBusinesses() {
  BUSINESSES = on("business") ? await api("/api/businesses") : [];
  const opts = BUSINESSES.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("");
  $("#tx-business").hidden = !BUSINESSES.length;
  const keepBiz = $("#tx-business").value;
  $("#tx-business").innerHTML = `<option value="">Business and personal</option><option value="personal">Personal only</option>`
    + (BUSINESSES.length > 1 ? `<option value="any">Any business</option>` : "") + opts;
  $("#tx-business").value = keepBiz;
  $("#rule-business").innerHTML = `<option value="">No change</option>` + opts;
}

/* ------------------------------------ cash flow forecast ------------------------------------ */
const fcState = { days: 60, scope: "checking" };
async function loadForecast() {
  if (!on("forecast")) return;
  const f = await api(`/api/forecast?days=${fcState.days}&scope=${fcState.scope}`);
  const [c1, c2, c3] = SERIES();
  const names = f.accounts.map((a) => a.name).join(" + ") || "No checking account";
  const warn = $("#fc-warn");
  warn.hidden = !f.first_below;
  if (f.first_below) {
    warn.className = "fc-warn" + (f.low.balance < 0 ? " bad" : "");
    warn.innerHTML = `<strong>Heads up:</strong> ${esc(names)} is forecast to go below your ${usd(f.floor)} cushion on ${fullDate(f.first_below)}, ` +
      `bottoming out at <strong>${usd(f.low.balance)}</strong> on ${fullDate(f.low.date)}. Move money over, or shift a bill, before then.`;
  }
  $("#fc-totals").innerHTML = totalsRow([
    ["Today", usd(f.start_balance), c1, esc(names)],
    ["Lowest point", usd(f.low.balance), f.low.balance < f.floor ? css("--critical") : c2, f.low.date === f.today ? "today" : dayLabel(f.low.date)],
    [`In ${f.days} days`, usd(f.end_balance), c3, `${signed(f.end_balance - f.start_balance)}`],
    ["Coming in", usd(f.totals.in), css("--good")],
    ["Going out", usd(f.totals.out + Math.max(-f.totals.everyday, 0)), css("--border"), `incl. ${usd(Math.abs(f.everyday_per_day))}/day everyday`],
  ]);
  const opts = baseOptions();
  opts.plugins.tooltip.callbacks.afterBody = (items) => {
    const d = f.dates[items[0].dataIndex];
    return f.events.filter((e) => e.date === d).map((e) => `${e.amount > 0 ? "+" : "−"}${usd(Math.abs(e.amount))} ${e.name}`);
  };
  render("chart-forecast", {
    type: "line",
    data: { labels: f.dates.map(dayLabel), datasets: [
      lineDs("Projected balance", f.balance, c1, { fill: true, stepped: false }),
      lineDs("Your cushion", f.dates.map(() => f.floor), css("--critical"), { borderDash: [5, 4], borderWidth: 1.5, fill: false, backgroundColor: "transparent" }),
    ] },
    options: opts,
  });
  $("#fc-events").innerHTML = f.events.length ? `<table class="data"><tbody>` + f.events.map((e) => `
      <tr><td>${dayLabel(e.date)}</td><td>${esc(e.name)}<small>${KIND_LABEL[e.kind] || ""}${e.autopay ? " · autopay" : ""}${e.varies ? " · amount varies" : ""}</small></td>
      <td class="num ${e.amount > 0 ? "up" : ""}">${e.amount > 0 ? "+" : ""}${usd(e.amount, true)}</td><td class="num muted">${usd(e.balance_after)}</td></tr>`).join("") + `</tbody></table>`
    : `<p class="empty">Nothing scheduled. Add bills on the Bills tab.</p>`;
  const li = (x) => `<li>${x}</li>`;
  $("#fc-assume").innerHTML = `<ul class="tips">` +
    (f.income_sources.length ? f.income_sources.map((s) => li(`<strong>${esc(s.name)}</strong>: ${usd(s.amount)} ${esc(s.label)}${s.varies ? " (varies; using the typical amount)" : ""}`)).join("") : li("No regular paycheck found in these accounts yet.")) +
    li(`<strong>Everyday money</strong>: ${f.everyday_per_day < 0 ? "−" : "+"}${usd(Math.abs(f.everyday_per_day), true)} a day, from everything else that moved in the last 90 days (cash spending, transfers, Zelle).`) +
    (f.irregular_income.length ? li(`Left out as irregular: ${f.irregular_income.map((s) => esc(s.name)).join(", ")}.`) : "") +
    (f.bills_without_amount.length ? li(`Bills with no amount yet, so not counted: ${f.bills_without_amount.map(esc).join(", ")}.`) : "") + `</ul>`;
  $("#fc-items").innerHTML = f.items.length ? `<table class="data"><tbody>` + f.items.map((i) => `
      <tr><td>${fullDate(i.date)}${i.repeat === "monthly" ? "<small>monthly</small>" : ""}</td><td>${esc(i.name)}</td><td class="num">${usd(i.amount, true)}</td>
      <td><button class="link-btn" data-fc-del="${i.id}">Remove</button></td></tr>`).join("") + `</tbody></table>` : "";
  $$("[data-fc-del]").forEach((b) => b.onclick = async () => { await api(`/api/forecast/items/${b.dataset.fcDel}`, { method: "DELETE" }); loadForecast(); loadDashForecast(); });
  $("#fc-floor").value = f.floor;
}
async function loadDashForecast() {
  if (!on("forecast")) return;
  const f = await api("/api/forecast?days=30&scope=checking");
  $("#df-sub").textContent = f.first_below
    ? `Could drop below your ${usd(f.floor)} cushion on ${fullDate(f.first_below)}; lowest ${usd(f.low.balance)} on ${dayLabel(f.low.date)}.`
    : `Lowest point ${usd(f.low.balance)} on ${dayLabel(f.low.date)}, ending at ${usd(f.end_balance)}. Stays above your ${usd(f.floor)} cushion.`;
  $("#df-sub").className = "card-sub" + (f.first_below ? " bad" : "");
  const o = baseOptions(); o.plugins.legend.display = false;
  render("chart-dash-forecast", { type: "line", data: { labels: f.dates.map(dayLabel), datasets: [
    lineDs("Projected", f.balance, css("--series-1"), { fill: true }),
    lineDs("Cushion", f.dates.map(() => f.floor), css("--critical"), { borderDash: [5, 4], borderWidth: 1.5, backgroundColor: "transparent" }),
  ] }, options: o });
}

/* ------------------------------------- debt overview ------------------------------------- */
const dhState = { days: 365, mortgage: (() => { try { return localStorage.getItem("dh-mortgage") !== "0"; } catch { return true; } })() };
async function loadDebtHistory() {
  if (!on("debts")) return;
  const [h, d] = await Promise.all([api(`/api/debts/history?days=${dhState.days}`), api("/api/debts?extra=0")]);
  const byId = Object.fromEntries(d.debts.map((x) => [x.account_id, x]));
  const hasMortgage = d.debts.some((x) => x.kind === "mortgage");
  $("#dh-mortgage").closest("label").hidden = !hasMortgage;
  $("#dh-mortgage").checked = dhState.mortgage;
  const keep = (x) => dhState.mortgage || byId[x.account_id]?.kind !== "mortgage";
  const shown = d.debts.filter(keep);
  const owed = shown.reduce((a, x) => a + x.balance, 0);
  const mins = shown.reduce((a, x) => a + x.min_payment, 0);
  const interest = shown.reduce((a, x) => a + x.monthly_interest, 0);
  const per = h.debts.filter(keep);
  const n = h.dates.length;
  const total = h.dates.map((_, i) => per.reduce((a, x) => a + (x.series[i] ?? 0), 0));
  const moved = (days) => {  // change in the debts shown, from the chart point nearest `days` ago
    if (!n) return null;
    const since = new Date(Date.now() - days * 864e5).toISOString().slice(0, 10);
    const j = Math.max(0, h.dates.findIndex((x) => x >= since));
    return total[n - 1] - total[j];
  };
  const m30 = moved(30), mAll = moved(dhState.days);
  const chg = (v) => v === null ? "—" : (v > 0 ? "▲ " : v < 0 ? "▼ " : "") + usd(Math.abs(v));
  $("#dh-totals").innerHTML = [
    ["Total owed", usd(owed), css("--series-8")],
    ["Minimum payments", usd(mins) + "/mo", css("--series-1")],
    ["Interest at today's balances", usd(interest) + "/mo", css("--series-4")],
    ["Last 30 days", chg(m30), m30 > 0 ? css("--critical") : css("--series-3")],
    [`Last ${dhState.days >= 365 ? dhState.days / 365 + (dhState.days > 365 ? " years" : " year") : dhState.days + " days"}`, chg(mAll), mAll > 0 ? css("--critical") : css("--series-3")],
    ...(d.utilization !== null ? [["Card utilization", d.utilization + "%", d.utilization > 30 ? "#fab219" : css("--series-3")]] : []),
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  $("#dh-sub").textContent = `Every credit card and loan from your linked and imported accounts${hasMortgage && !dhState.mortgage ? ", leaving out the mortgage" : ""}. ` +
    (h.interest_paid_12m ? `You were charged ${usd(h.interest_paid_12m)} in interest in the last 12 months.` : "Balances update with each sync.");
  const colors = SERIES();
  render("chart-debt-history", { type: "line", data: { labels: h.dates.map(dayLabel), datasets: [
      lineDs("Total owed", total, css("--series-8"), { fill: true }),
      ...(per.length > 1 ? per.map((x, i) => lineDs(x.name, x.series, colors[i % colors.length], { fill: false, borderWidth: 1.5, backgroundColor: colors[i % colors.length] })) : []),
    ] }, options: (() => {
      const o = baseOptions();  // money owed never goes below zero, so don't draw -$1 when everything is paid off
      o.scales.y.min = 0; o.scales.y.suggestedMax = 100;
      return o;
    })() });
  const monthYear = (m) => m ? new Date(m + "-01T12:00:00").toLocaleDateString("en-US", { month: "short", year: "numeric" }) : "—";
  $("#dh-table").innerHTML = shown.length ? `<thead><tr><th>Debt</th><th class="num">Owed</th><th class="num">Rate</th><th class="num">Minimum</th><th class="num">Last 30 days</th><th class="num">Used of limit</th><th>Paid off paying minimums</th></tr></thead><tbody>` +
    shown.map((x) => {
      const hx = per.find((p) => p.account_id === x.account_id) || {};
      const c30 = hx.change_30;
      return `<tr><td><strong>${esc(x.name)}</strong><small>${esc(x.kind)}</small></td><td class="num">${usd(x.balance, true)}</td>
        <td class="num${x.apr_source === "yours" ? "" : " muted"}">${x.apr}%</td><td class="num${x.min_source === "yours" ? "" : " muted"}">${usd(x.min_payment)}</td>
        <td class="num ${c30 > 0 ? "down" : c30 < 0 ? "up" : ""}">${c30 === null || c30 === undefined ? "—" : chg(c30)}</td>
        <td class="num">${x.credit_limit ? Math.round(x.balance / x.credit_limit * 100) + "%" : "—"}</td>
        <td>${x.balance < 0.5 ? "Paid off" : hx.payoff ? monthYear(hx.payoff) + `<small>${usd(hx.payoff_interest)} more interest</small>` : "not at this payment"}</td></tr>`;
    }).join("") + `</tbody>`
    : `<tbody><tr><td class="empty">No credit cards or loans. Nice.</td></tr></tbody>`;
  $("#dh-note").textContent = shown.some((x) => x.apr_source !== "yours" || x.min_source !== "yours")
    ? "Gray rates and payments are typical values because the bank didn't share them. Correct them in the planner below and every number here updates." : "";
}

/* ---------------------------------------- trends ---------------------------------------- */
const trState = { dir: "all", months: 12 };
let TRENDS = null;
async function loadTrends() {
  if (!on("trends")) return;
  TRENDS = await api(`/api/trends?months=${trState.months}`);
  drawRecurring();
  drawSpendTrend();
}

function drawRecurring() {
  const d = TRENDS, t = d.totals;
  $("#rec-totals").innerHTML = [
    ["Recurring in", usd(t.income_monthly) + "/mo", css("--series-3")],
    ["Recurring out", usd(t.expenses_monthly) + "/mo", css("--series-2")],
    ["Left after recurring", usd(t.left_monthly) + "/mo", t.left_monthly >= 0 ? css("--series-1") : css("--critical")],
    ["Next 30 days", `<span class="up">+${usd(t.next_30_in)}</span> <span class="nowrap">−${usd(t.next_30_out)}</span>`, css("--border")],
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  const pick = d.recurring.filter((r) => trState.dir === "all" || r.direction === trState.dir);
  const live = pick.filter((r) => r.status !== "stopped"), stopped = pick.filter((r) => r.status === "stopped");
  const spark = (hist) => {
    const vals = hist.map((x) => x.amount), max = Math.max(...vals), min = Math.min(...vals);
    if (max - min < 0.01) return "";
    const w = 64, ht = 18, step = w / Math.max(vals.length - 1, 1);
    const pts = vals.map((v, i) => `${(i * step).toFixed(1)},${(ht - 2 - (v - min) / (max - min) * (ht - 4)).toFixed(1)}`).join(" ");
    return `<svg class="spark" width="${w}" height="${ht}" viewBox="0 0 ${w} ${ht}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>`;
  };
  const row = (r) => `<tr class="${r.status === "stopped" ? "dim" : ""}">
      <td><strong>${esc(r.name)}</strong><small>${esc(r.category)} · ${esc(r.account)} · ${r.count} times since ${dayLabel(r.first_date)}</small></td>
      <td>${esc(r.cadence_label)}</td>
      <td class="num ${r.direction === "in" ? "up" : ""}">${r.direction === "in" ? "+" : ""}${usd(r.amount, true)}${r.varies ? `<small>${usd(r.low)} to ${usd(r.high)}</small>` : ""}</td>
      <td class="num">${usd(r.monthly)}</td>
      <td>${r.next_date ? dayLabel(r.next_date) + (r.status === "late" ? ' <span class="pill warn">late</span>' : "") : `<span class="muted">last ${dayLabel(r.last_date)}</span>`}</td>
      <td class="num">${spark(r.history)}${r.change !== null && Math.abs(r.change) >= 3 ? `<small class="${(r.change > 0) === (r.direction === "out") ? "warn" : "good"}">${r.change > 0 ? "▲" : "▼"} ${Math.abs(r.change)}%</small>` : ""}</td></tr>`;
  const head = `<thead><tr><th>What</th><th>How often</th><th class="num">Usually</th><th class="num">Per month</th><th>Next</th><th class="num">Amount trend</th></tr></thead>`;
  $("#rec-table").innerHTML = live.length ? head + `<tbody>${live.map(row).join("")}</tbody>`
    : `<tbody><tr><td class="empty">Nothing recurring found yet. Things show up here after they repeat two or three times.</td></tr></tbody>`;
  $("#rec-stopped-wrap").hidden = !stopped.length;
  $("#rec-stopped-sum").textContent = `${stopped.length} that stopped`;
  $("#rec-stopped").innerHTML = head + `<tbody>${stopped.map(row).join("")}</tbody>`;
  const up = d.upcoming.filter((u) => trState.dir === "all" || u.direction === trState.dir);
  $("#rec-upcoming").innerHTML = up.length ? `<table class="data"><tbody>` + up.map((u) => `
      <tr><td>${dayLabel(u.date)}</td><td>${esc(u.name)}<small>${esc(u.category)}${u.varies ? " · amount varies" : ""}</small></td>
      <td class="num ${u.direction === "in" ? "up" : ""}">${u.direction === "in" ? "+" : "−"}${usd(u.amount, true)}</td></tr>`).join("") + `</tbody></table>`
    : `<p class="empty">Nothing expected in the next 30 days.</p>`;
}

function drawSpendTrend() {
  const s = TRENDS.spending, c1 = css("--series-2"), c2 = css("--series-1");
  $("#st-totals").innerHTML = [
    ["Average month", usd(s.average), css("--border")],
    ["Of that, recurring", usd(s.average_recurring) + (s.recurring_share !== null ? ` (${s.recurring_share}%)` : ""), c1],
    ["This month's pace", usd(s.this_month_pace), s.this_month_pace > s.average * 1.1 ? css("--critical") : css("--series-3")],
  ].map(([k, v, c]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong></div>`).join("");
  const parts = [];
  if (s.rising.length) parts.push(`Going up lately: ${s.rising.join(", ")}.`);
  if (s.falling.length) parts.push(`Coming down: ${s.falling.join(", ")}.`);
  $("#st-sub").textContent = "Spending each month, split into the recurring part and everything else. This month is so far. " + parts.join(" ");
  const o = baseOptions();
  o.scales.x.stacked = true; o.scales.y.stacked = true; o.scales.y.beginAtZero = true;
  const bar = (label, key, color) => ({ label, data: s.months.map((m) => m[key]), backgroundColor: color, borderRadius: 3, maxBarThickness: 36 });
  render("chart-spend-trend", { type: "bar", data: { labels: s.months.map((m) => monthLabel(m.month)), datasets: [
    bar("Recurring", "recurring", c1), bar("Everything else", "other", c2),
    { type: "line", label: "Income", data: s.months.map((m) => m.income), borderColor: css("--series-3"), backgroundColor: css("--series-3"), borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.15 },
  ] }, options: o });
  const spark = (vals) => {
    const max = Math.max(...vals, 1), w = 90, ht = 20, bw = w / vals.length;
    return `<svg class="spark" width="${w}" height="${ht}" viewBox="0 0 ${w} ${ht}" aria-hidden="true">${vals.map((v, i) =>
      `<rect x="${(i * bw + 0.5).toFixed(1)}" y="${(ht - Math.max(v, 0) / max * ht).toFixed(1)}" width="${(bw - 1).toFixed(1)}" height="${(Math.max(v, 0) / max * ht).toFixed(1)}" rx="1" fill="currentColor" opacity="${i === vals.length - 1 ? 0.45 : 0.85}"/>`).join("")}</svg>`;
  };
  $("#st-cats").innerHTML = s.categories.length ? `<thead><tr><th>Category</th><th class="num">This month</th><th class="num">Pace</th><th class="num">Last month</th><th class="num">3-month avg</th><th class="num">12-month avg</th><th class="num">Trend</th><th>Each month</th></tr></thead><tbody>` +
    s.categories.map((c) => `<tr><td><button class="link-btn" data-st-cat="${esc(c.category)}">${esc(c.category)}</button></td><td class="num">${usd(c.this_month)}</td>
      <td class="num muted">${usd(c.pace)}</td><td class="num">${usd(c.last_month)}</td><td class="num">${usd(c.avg_3)}</td><td class="num">${usd(c.avg_12)}</td>
      <td class="num ${c.change >= 15 ? "down" : c.change <= -15 ? "up" : "muted"}">${c.change === null ? "—" : (c.change > 0 ? "▲ " : c.change < 0 ? "▼ " : "") + Math.abs(c.change) + "%"}</td>
      <td class="spark-cell">${spark(c.series)}</td></tr>`).join("") + `</tbody>`
    : `<tbody><tr><td class="empty">No spending yet.</td></tr></tbody>`;
  $$("[data-st-cat]").forEach((b) => b.onclick = () => showCategoryTransactions(b.dataset.stCat));
}

/* -------------------------------------- debt payoff -------------------------------------- */
// Plans switched off on the payoff chart (by clicking a plan card or its legend entry). Kept
// for the session so pressing Compare with a new extra amount doesn't bring them back.
const debtHidden = new Set();
const DEBT_PLANS = ["avalanche", "snowball", "minimum"];
function toggleDebtPlan(k) {
  if (debtHidden.has(k)) debtHidden.delete(k); else debtHidden.add(k);
  const ch = charts["chart-debt"];
  if (ch) { ch.setDatasetVisibility(DEBT_PLANS.indexOf(k), !debtHidden.has(k)); ch.update(); }
  const card = $(`.debt-plan[data-plan="${k}"]`);
  if (card) { card.classList.toggle("off", debtHidden.has(k)); card.setAttribute("aria-pressed", String(!debtHidden.has(k))); }
}
async function loadDebts() {
  if (!on("debts")) return;
  const extra = Number($("#debt-extra").value) || 0;
  const d = await api(`/api/debts?extra=${extra}`);
  const P = d.plans;
  const colors = { minimum: css("--text-muted"), avalanche: css("--series-1"), snowball: css("--series-2") };
  const label = { minimum: "Minimums only", avalanche: "Avalanche", snowball: "Snowball" };
  const monthYear = (m) => new Date(m + "-01T12:00:00").toLocaleDateString("en-US", { month: "short", year: "numeric" });
  const when = (p) => p.debt_free ? monthYear(p.debt_free) : p.stuck ? "never (payments don't cover interest)" : "over 50 years";
  $("#debt-plans").innerHTML = ["avalanche", "snowball", "minimum"].map((k) => {
    const p = P[k];
    return `<div class="debt-plan${k === d.best ? " best" : ""}${debtHidden.has(k) ? " off" : ""}" data-plan="${k}" role="button" tabindex="0"
      aria-pressed="${!debtHidden.has(k)}" title="Click to show or hide this plan on the chart" style="border-color:${colors[k]}">
      <div class="tile-label">${label[k]}${k === d.best ? ' <span class="pill">cheapest</span>' : k !== "minimum" && d.same_plan ? ' <span class="pill">same plan</span>' : ""}</div>
      <strong>Debt-free ${when(p)}</strong>
      <div class="small">${usd(p.monthly_payment)}/month · ${usd(p.total_interest)} interest</div>
      ${p.interest_saved ? `<div class="small good">Saves ${usd(p.interest_saved)}${p.months_saved ? ` and ${p.months_saved} months` : ""}</div>` : k === "minimum" ? `<div class="small muted">No extra, no rollover</div>` : ""}
    </div>`;
  }).join("") + `<div class="debt-plan" style="border-color:${css("--border")}"><div class="tile-label">In the plan</div><strong>${usd(d.total_balance)}</strong>
      <div class="small">${usd(d.monthly_interest)} interest a month at today's balances</div></div>`;
  const len = Math.max(...Object.values(P).map((p) => p.series.length));
  const pad = (s) => s.concat(Array(Math.max(len - s.length, 0)).fill(0)).slice(0, Math.min(len, 361));
  const now = new Date();
  const labels = Array.from({ length: Math.min(len, 361) }, (_, i) => new Date(now.getFullYear(), now.getMonth() + i, 1).toLocaleDateString("en-US", { month: "short", year: "numeric" }));
  // Avalanche and Snowball often land on (or within a few dollars of) the same line, so draw
  // Snowball dashed on top of a wider Avalanche line: both stay visible where they overlap.
  const style = { avalanche: { borderWidth: 4, order: 1 }, snowball: { borderDash: [7, 5], order: 0 }, minimum: { borderDash: [3, 4], order: 2 } };
  const opts = baseOptions();
  opts.plugins.legend.labels.sort = (a, b) => a.datasetIndex - b.datasetIndex;
  opts.plugins.legend.onClick = (e, item) => toggleDebtPlan(DEBT_PLANS[item.datasetIndex]);
  render("chart-debt", { type: "line", data: { labels, datasets: DEBT_PLANS.map((k) =>
    lineDs(label[k], pad(P[k].series), colors[k], { fill: false, backgroundColor: colors[k], hidden: debtHidden.has(k), ...style[k] })) }, options: opts });
  $$(".debt-plan[data-plan]").forEach((c) => {
    c.onclick = () => toggleDebtPlan(c.dataset.plan);
    c.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleDebtPlan(c.dataset.plan); } };
  });
  const gap = Math.max(...P.avalanche.series.map((v, i) => Math.abs(v - (P.snowball.series[i] ?? 0))), 0);
  const close = !d.same_plan && P.avalanche.series.length && gap <= Math.max(P.avalanche.series[0] * 0.02, 50);
  const firstNames = P.avalanche.debts.slice(0, 3).map((x) => esc(x.name));
  $("#debt-same").hidden = !(d.same_plan || close);
  $("#debt-same").innerHTML = d.same_plan && P.avalanche.debts.length < 2
    ? `With one debt in the plan, Avalanche and Snowball are the same plan, so their lines sit on top of each other. Snowball is the dashed orange line.`
    : d.same_plan
    ? `Avalanche and Snowball pay off your debts in the same order${firstNames.length > 1 ? ` (${firstNames.join(", then ")}${P.avalanche.debts.length > 3 ? ", …" : ""})` : ""}, because your smaller balances also carry the higher rates. They're the same plan, so their lines sit on top of each other: Snowball is the dashed orange line over the blue one.`
    : close ? `Avalanche and Snowball pay off in a different order, but the totals stay within ${usd(gap)} of each other, so the lines nearly overlap. Snowball is the dashed orange line. Avalanche ${P.avalanche.total_interest < P.snowball.total_interest ? `saves ${usd(P.snowball.total_interest - P.avalanche.total_interest)} more in interest` : "costs the same"}.` : "";
  const cell = (dbt, key, val, src, fmt) => `<button class="cell-btn${src && src !== "yours" ? " typical" : ""}" data-debt="${esc(dbt.account_id)}" data-key="${key}" data-val="${val ?? ""}" title="Click to change">${fmt}</button>`;
  $("#debt-table").innerHTML = d.debts.length ? `<thead><tr><th>Debt</th><th>Balance</th><th>Rate</th><th>Minimum</th><th>Limit</th><th>Interest/mo</th><th>In plan</th></tr></thead><tbody>` +
    d.debts.map((x) => `<tr class="${x.include ? "" : "dim"}"><td><strong>${esc(x.name)}</strong><small>${esc(x.kind)}</small></td><td>${usd(x.balance)}</td>
      <td>${cell(x, "apr", x.apr, x.apr_source, x.apr + "%")}</td><td>${cell(x, "min_payment", x.min_payment, x.min_source, usd(x.min_payment))}</td>
      <td>${x.kind === "credit card" ? cell(x, "credit_limit", x.credit_limit, "yours", x.credit_limit ? usd(x.credit_limit) : "set") : "—"}</td>
      <td>${usd(x.monthly_interest)}</td><td><input type="checkbox" class="switch" data-debt-inc="${esc(x.account_id)}"${x.include ? " checked" : ""} aria-label="Include ${esc(x.name)}"></td></tr>`).join("") + `</tbody>`
    : `<tbody><tr><td class="empty">No credit cards or loans. Nice.</td></tr></tbody>`;
  const best = P[d.best];
  $("#debt-order").innerHTML = best.debts.length ? `<h3 class="sub-h">${d.same_plan ? "Payoff order (Avalanche and Snowball)" : `${label[d.best]} order`}</h3><ol class="debt-order">` +
    best.debts.map((x) => `<li><strong>${esc(x.name)}</strong> paid off ${x.paid_off ? monthYear(x.paid_off) : "—"} <span class="muted small">${usd(x.interest)} interest</span></li>`).join("") + `</ol>` : "";
  $$("[data-debt]").forEach((b) => b.onclick = async () => {
    const names = { apr: "Interest rate (APR %)", min_payment: "Minimum payment per month", credit_limit: "Credit limit" };
    const v = await ask({ title: names[b.dataset.key], body: "Leave it empty to go back to the typical value.", ok: "Save", input: b.dataset.val });
    if (v === null) return;
    try { await api(`/api/debts/${encodeURIComponent(b.dataset.debt)}`, { method: "PUT", body: JSON.stringify({ [b.dataset.key]: String(v).replace(/[$,%\s]/g, "") }) }); }
    catch (e) { return banner(esc(e.message), 5000); }
    loadDebts(); loadDebtHistory(); if (on("credit")) loadCredit();
  });
  $$("[data-debt-inc]").forEach((x) => x.onchange = async () => {
    await api(`/api/debts/${encodeURIComponent(x.dataset.debtInc)}`, { method: "PUT", body: JSON.stringify({ include: x.checked }) });
    loadDebts(); loadDebtHistory();
  });
}

/* ------------------------------------ business and taxes ------------------------------------ */
const bizState = { id: 0, year: new Date().getFullYear() };
async function loadBusiness() {
  if (!on("business")) return;
  const d = await api(`/api/business?year=${bizState.year}&business_id=${bizState.id}`);
  const [c1, c2, c3] = SERIES();
  $("#biz-pick").innerHTML = (d.businesses.length > 1 ? `<button class="chip${!bizState.id ? " is-active" : ""}" data-biz="0">All</button>` : "") +
    d.businesses.map((b) => `<button class="chip${bizState.id === b.id || (d.businesses.length === 1) ? " is-active" : ""}" data-biz="${b.id}">${esc(b.name)}</button>`).join("");
  $$("[data-biz]").forEach((b) => b.onclick = () => { bizState.id = Number(b.dataset.biz); loadBusiness(); });
  $("#biz-year").innerHTML = d.years.map((y) => `<option${y === bizState.year ? " selected" : ""}>${y}</option>`).join("");
  $("#biz-csv").href = `/api/business/export.csv?year=${bizState.year}&business_id=${bizState.id}`;
  const ly = d.last_year_same_period;
  $("#biz-totals").innerHTML = d.businesses.length ? totalsRow([
    ["Income", usd(d.income), c1, ly.income ? `${signed(d.income - ly.income)} vs last year` : ""],
    ["Expenses", usd(d.expenses), c2],
    ["Profit", usd(d.net), c3, d.margin !== null ? `${d.margin}% margin` : ""],
    ["Deductible", usd(d.deductible), css("--border"), "meals at 50%"],
  ]) : `<p class="empty">Add a business below, then tag its transactions.</p>`;
  const rows = d.months;
  const bar = (label, key, color) => ({ label, data: rows.map((r) => r[key]), backgroundColor: color, borderRadius: 4, maxBarThickness: 22, order: 2 });
  const o = baseOptions(); o.scales.y.beginAtZero = true;
  render("chart-biz", { type: "bar", data: { labels: rows.map((r) => monthLabel(r.month)), datasets: [
    bar("Income", "income", c1), bar("Expenses", "expenses", c2),
    { ...lineDs("Profit", rows.map((r) => r.net), c3), type: "line", order: 1, pointRadius: 2 }] }, options: o });
  $("#biz-lines").innerHTML = d.by_line.length ? `<table class="data"><tbody>` + d.by_line.map((l) => `
      <tr><td>${esc(l.line)}<small>${l.categories.map((c) => esc(c.category)).join(", ")}</small></td><td class="num">${usd(l.amount, true)}</td>
      <td class="num muted">${l.deductible !== l.amount ? usd(l.deductible, true) + " deductible" : ""}</td></tr>`).join("") + `</tbody></table>`
    : `<p class="empty">No expenses tagged yet.</p>`;
  $("#biz-payers").innerHTML = d.payers.length ? `<table class="data"><tbody>` + d.payers.map((p) => `<tr><td>${esc(p.name)}</td><td class="num">${usd(p.amount, true)}</td>
      <td class="muted small">${p.amount >= 600 ? "expect a 1099" : ""}</td></tr>`).join("") + `</tbody></table>` : `<p class="empty">No income tagged yet.</p>`;
  $("#biz-recent").innerHTML = d.recent.length ? `<table class="data"><tbody>` + d.recent.slice(0, 8).map((t) => `<tr><td>${dayLabel(t.date)}</td>
      <td>${esc(t.name)}<small>${esc(t.category)} · ${esc(t.account)}${t.split ? " · part of a split" : ""}</small></td><td class="num ${t.amount > 0 ? "up" : ""}">${usd(t.amount, true)}</td></tr>`).join("") + `</tbody></table>` : "";
  $("#biz-separate").checked = !!d.separate;
  $("#biz-list").innerHTML = d.businesses.length ? d.businesses.map((b) => `
    <div class="acct"><div>${esc(b.name)} <small>${esc(b.kind_label)}${b.ein ? " · EIN " + esc(b.ein) : ""} · ${b.transactions} transactions</small></div><div></div>
      <div class="filters"><button class="btn" data-biz-rename="${b.id}" data-name="${esc(b.name)}">Rename</button><button class="btn" data-biz-del="${b.id}" data-name="${esc(b.name)}">Delete</button></div></div>`).join("")
    : `<p class="empty">No businesses yet.</p>`;
  $$("[data-biz-rename]").forEach((b) => b.onclick = async () => {
    const v = await ask({ title: "Rename business", ok: "Save", input: b.dataset.name });
    if (!v) return;
    await api(`/api/businesses/${b.dataset.bizRename}`, { method: "PATCH", body: JSON.stringify({ name: v }) });
    loadBusinesses(); loadBusiness();
  });
  $$("[data-biz-del]").forEach((b) => b.onclick = async () => {
    if (!await ask({ title: `Delete ${b.dataset.name}?`, body: "Its transactions become personal again. Nothing else changes.", ok: "Delete" })) return;
    await api(`/api/businesses/${b.dataset.bizDel}`, { method: "DELETE" });
    bizState.id = 0; await loadBusinesses(); loadBusiness(); loadTaxes(); loadTransactions(); loadRules();
  });
}

async function loadTaxes() {
  if (!on("taxes") || !on("business")) return;
  const t = await api(`/api/taxes?year=${bizState.year}`);
  const [c1, c2, c3] = SERIES();
  $("#tax-year-label").textContent = `for ${t.year}`;
  $("#tax-export").href = `/api/taxes/export?year=${t.year}`;
  $("#tax-totals").innerHTML = totalsRow([
    ["Projected profit", usd(t.projected_profit), c1, t.fraction_of_year < 1 ? `${usd(t.profit_ytd)} so far` : "full year"],
    ["Tax on it", usd(t.total), c2, t.set_aside_rate !== null ? `set aside about ${t.set_aside_rate}% of profit` : ""],
    ["Paid so far", usd(t.paid), c3],
    ["Still to pay", usd(t.remaining), t.remaining > 0 ? "#fab219" : css("--good"), t.next ? `next: ${usd(t.next.owed_now)} by ${dayLabel(t.next.due)}` : ""],
  ]);
  const QS = { paid: "✓ On track", short: "▲ Short", due_soon: "Due soon", upcoming: "Upcoming" };
  $("#tax-quarters").innerHTML = t.quarters.map((q) => `
    <div class="tax-q st-${q.status}"><div class="tile-label">${q.label} · due ${fullDate(q.due)}</div>
      <strong>${q.status === "paid" ? usd(q.amount) : usd(q.owed_now)}</strong>
      <small>${QS[q.status]}${q.status === "short" ? `: ${usd(q.owed_now)} behind` : ""} · ${usd(q.paid_by_due)} paid of ${usd(q.cumulative_target)} by then</small></div>`).join("");
  const p = t.profile;
  $("#tax-math").innerHTML = !t.has_business ? `<p class="empty">Add a business on this tab and tag its income to see an estimate.</p>` : `<table class="data"><tbody>
    <tr><td>Business profit for ${t.year}${t.fraction_of_year < 1 ? ` (${Math.round(t.fraction_of_year * 100)}% of the year so far, projected)` : ""}</td><td class="num">${usd(t.projected_profit)}</td></tr>
    <tr><td>Self-employment tax<small>15.3% on 92.35% of profit; Social Security part capped once W-2 wages pass the wage base</small></td><td class="num">${usd(t.se_tax)}</td></tr>
    <tr><td>Extra federal income tax<small>at your ${Math.round(t.marginal_rate * 100)}% bracket, after deducting half the SE tax (${usd(t.half_se_deduction)})${t.qbi_deduction ? ` and the QBI deduction (${usd(t.qbi_deduction)})` : ""}</small></td><td class="num">${usd(t.federal_income_tax)}</td></tr>
    <tr><td>State at ${p.state_rate}%</td><td class="num">${usd(t.state_tax)}</td></tr>
    <tr><th>Total for the year</th><th class="num">${usd(t.total)}</th></tr></tbody></table>
    <p class="muted small">Paying at least 100% of last year's total tax (110% if your income was over $150,000) in four equal parts also avoids the underpayment penalty, even if this year turns out higher.</p>`;
  $("#tax-status").innerHTML = Object.entries(t.statuses).map(([k, v]) => `<option value="${k}"${k === p.filing_status ? " selected" : ""}>${v}</option>`).join("");
  $("#tax-w2").value = p.w2_wages || ""; $("#tax-other").value = p.other_income || ""; $("#tax-state").value = p.state_rate || "";
  $("#tax-qbi").checked = !!p.qbi; $("#tax-proj").value = p.projection;
  $("#tax-pays").innerHTML = t.payments.length ? `<table class="data"><tbody>` + t.payments.map((x) => `<tr><td>${fullDate(x.date)}</td>
      <td>${x.jurisdiction === "state" ? "State" : "IRS"}<small>${esc(x.note || "")}${x.source === "transaction" ? " · from " + esc(x.account) : ""}</small></td><td class="num">${usd(x.amount, true)}</td>
      <td>${x.source === "recorded" ? `<button class="link-btn" data-taxpay-del="${x.id}">Remove</button>` : ""}</td></tr>`).join("") + `</tbody></table>`
    : `<p class="empty">No estimated payments found for ${t.year} yet.</p>`;
  $$("[data-taxpay-del]").forEach((b) => b.onclick = async () => { await api(`/api/taxes/payments/${b.dataset.taxpayDel}`, { method: "DELETE" }); loadTaxes(); });
}

/* ------------------------------------------ credit ------------------------------------------ */
async function loadCredit() {
  if (!on("credit")) return;
  const d = await api("/api/credit");
  const colors = { Experian: css("--series-1"), TransUnion: css("--series-2"), Equifax: css("--series-3"), "All three": css("--series-7") };
  $("#cr-tiles").innerHTML = d.latest.length ? d.latest.map((s) => `<div class="tile"><div class="tile-label">${esc(s.bureau)}${s.model ? ` · ${esc(s.model)}` : ""}</div>
      <div class="tile-value">${s.score} <small class="band">${s.band}</small></div>
      <div class="tile-delta ${s.change > 0 ? "up" : s.change < 0 ? "down" : ""}">${s.change === null ? `as of ${fullDate(s.date)}` : `${s.change > 0 ? "+" : ""}${s.change} since ${dayLabel(s.prev_date)}`}${s.year_change !== null ? ` · ${s.year_change > 0 ? "+" : ""}${s.year_change} in a year` : ""}</div></div>`).join("") +
    `<div class="tile"><div class="tile-label">Hard inquiries</div><div class="tile-value">${d.inquiries_1y}</div><div class="tile-delta">in the last 12 months · ${d.inquiries_2y} in 2 years</div></div>`
    : `<div class="tile"><div class="tile-label">No scores yet</div><div class="tile-value">—</div><div class="tile-delta">Add your first one below</div></div>`;
  const dates = [...new Set(Object.values(d.series).flat().map((p) => p.date))].sort();
  const o = baseOptions({ money: false });
  o.plugins.tooltip.callbacks.label = (c) => ` ${c.dataset.label}: ${c.parsed.y}`;
  render("chart-credit", { type: "line", data: { labels: dates.map((x) => fullDate(x)), datasets: Object.entries(d.series).map(([b, pts]) => {
    const by = Object.fromEntries(pts.map((p) => [p.date, p.score]));
    return lineDs(b, dates.map((x) => by[x] ?? null), colors[b] || css("--series-4"), { fill: false, spanGaps: true, pointRadius: 3, backgroundColor: colors[b] });
  }) }, options: o });
  const opts = (sel) => d.bureaus.map((b) => `<option${b === sel ? " selected" : ""}>${b}</option>`).join("");
  $("#cr-bureau").innerHTML = opts("Experian");
  $("#cr-ibureau").innerHTML = `<option value="">Not sure</option>` + opts("");
  $("#cr-kind").innerHTML = Object.entries(d.kinds).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  if (!$("#cr-date").value) $("#cr-date").value = TODAY_ISO();
  const ST = { new: "New", known: "Recognized", disputed: "Disputing" };
  $("#cr-items").innerHTML = d.items.length ? `<table class="data"><tbody>` + d.items.map((i) => `<tr class="${i.status === "new" ? "cr-new" : ""}">
      <td><span class="state ${i.status === "new" ? "overdue" : i.status === "disputed" ? "" : "paid"}">${ST[i.status]}</span></td>
      <td><strong>${esc(i.name)}</strong><small>${esc(d.kinds[i.kind])}${i.bureau ? " · " + esc(i.bureau) : ""}${i.detail ? " · " + esc(i.detail) : ""}</small></td>
      <td>${i.date ? fullDate(i.date) : ""}</td>
      <td><select class="select cr-act" data-cr="${i.id}" aria-label="Change ${esc(i.name)}"><option value="">Options</option>
        ${i.status !== "known" ? `<option value="known">I recognize this</option>` : ""}${i.status !== "disputed" ? `<option value="disputed">I'm disputing it</option>` : ""}
        ${i.status !== "new" ? `<option value="new">Mark new</option>` : ""}<option value="delete">Delete</option></select></td></tr>`).join("") + `</tbody></table>`
    : `<p class="empty">Nothing recorded yet.</p>`;
  $$(".cr-act").forEach((sel) => sel.onchange = async () => {
    if (!sel.value) return;
    if (sel.value === "delete") await api(`/api/credit/items/${sel.dataset.cr}`, { method: "DELETE" });
    else await api(`/api/credit/items/${sel.dataset.cr}`, { method: "PATCH", body: JSON.stringify({ status: sel.value }) });
    if (sel.value === "disputed") banner("Dispute it with that bureau online (equifax.com, experian.com, transunion.com). If it's fraud, freeze your credit at all three, which is free.", 9000);
    loadCredit(); loadAlerts();
  });
  $("#cr-util").innerHTML = d.cards.length ? `<div class="util-total">${d.utilization !== null ? `<strong>${d.utilization}%</strong> overall` : "Set your card limits on the Plan tab"}</div>` +
    d.cards.map((c) => `<div class="hp"><div class="hp-top"><span>${esc(c.name)}</span><span class="muted small">${usd(c.balance)}${c.limit ? ` of ${usd(c.limit)} · ${c.percent}%` : ""}</span></div>
      ${c.limit ? `<div class="b-track"><div class="b-fill${c.percent > 30 ? " over" : c.percent > 10 ? " close" : ""}" style="width:${Math.min(c.percent, 100)}%"></div></div>` : ""}</div>`).join("")
    : `<p class="empty">No credit cards linked.</p>`;
  $("#cr-provider").textContent = d.provider ? `Also fetched daily from ${d.provider}.` : "There's no free service that hands people their own scores by API, so scores and reports come in by hand or by CSV for now. A provider can be plugged in later (see the README).";
}

/* ------------------------------------- split transactions ------------------------------------- */
let splitTx = null;
function splitRow(p = {}) {
  const biz = BUSINESSES.length ? `<select class="select sp-biz" aria-label="Business"><option value="">Personal</option>${BUSINESSES.map((b) => `<option value="${b.id}"${Number(p.business_id) === b.id ? " selected" : ""}>${esc(b.name)}</option>`).join("")}</select>` : "";
  return `<div class="split-row"><select class="select sp-cat" aria-label="Category">${catOptions(p.category)}</select>
    <input class="input sp-amt" type="number" step="0.01" min="0" placeholder="$" value="${p.amount ? Math.abs(p.amount).toFixed(2) : ""}" aria-label="Amount">${biz}
    <button class="btn btn-icon sp-del" type="button" aria-label="Remove piece">×</button></div>`;
}
function splitWire() {
  const total = Math.abs(splitTx.amount);
  const upd = () => {
    const sum = $$(".sp-amt").reduce((a, x) => a + (Number(x.value) || 0), 0);
    const left = Math.round((total - sum) * 100) / 100;
    $("#split-left").textContent = left === 0 ? "Adds up exactly." : left > 0 ? `${usd(left, true)} left to assign` : `${usd(-left, true)} over`;
    $("#split-left").className = "small " + (left === 0 ? "good" : "muted");
  };
  $$(".sp-amt").forEach((x) => x.oninput = upd);
  $$(".sp-del").forEach((b) => b.onclick = () => { b.closest(".split-row").remove(); splitWire(); });
  upd();
}
function openSplit(t) {
  splitTx = t;
  $("#split-title").textContent = `Split ${t.merchant || t.name}`;
  $("#split-sub").textContent = `${usd(Math.abs(t.amount), true)} on ${fullDate(t.date)}. Give each piece a category${BUSINESSES.length ? " and, if it was for work, a business" : ""}. The pieces must add up to the total.`;
  const pieces = t.splits?.length ? t.splits : [{ category: t.category, amount: Math.abs(t.amount), business_id: t.business_id }, { category: "Other", amount: 0 }];
  $("#split-rows").innerHTML = pieces.map(splitRow).join("");
  $("#split-remove").hidden = !t.splits?.length;
  $("#split-error").hidden = true;
  splitWire();
  $("#split-dialog").showModal();
}

/* ------------------------------------------- rules ------------------------------------------- */
let RULES = [], editingRule = null;
const MATCH_LABEL = { contains: "contains", starts: "starts with", exact: "is", regex: "matches" };
function ruleBody() {
  return { match_type: $("#rule-match").value, pattern: $("#rule-pattern").value, account_id: $("#rule-account").value, direction: $("#rule-direction").value,
           amount_min: $("#rule-min").value, amount_max: $("#rule-max").value, category: $("#rule-category").value, business_id: $("#rule-business").value,
           priority: $("#rule-priority").value };
}
function ruleText(r) {
  const c = [];
  if (r.pattern) c.push(`description ${MATCH_LABEL[r.match_type] || "contains"} <code>${esc(r.pattern)}</code>`);
  if (r.account_id) c.push(`in ${esc(r.account_name || "an account")}`);
  if (r.direction === "in") c.push("money in"); else if (r.direction === "out") c.push("money out");
  if (r.amount_min !== null && r.amount_max !== null) c.push(`${usd(r.amount_min, true)}–${usd(r.amount_max, true)}`);
  else if (r.amount_min !== null) c.push(`${usd(r.amount_min, true)} or more`);
  else if (r.amount_max !== null) c.push(`up to ${usd(r.amount_max, true)}`);
  return c.join(", ");
}
function fillRuleForm(r) {
  editingRule = r;
  $("#rule-match").value = r?.match_type || "contains"; $("#rule-pattern").value = r?.pattern || "";
  $("#rule-account").value = r?.account_id || ""; $("#rule-direction").value = r?.direction || "any";
  $("#rule-min").value = r?.amount_min ?? ""; $("#rule-max").value = r?.amount_max ?? "";
  $("#rule-category").value = r?.category || ""; $("#rule-business").value = r?.business_id || ""; $("#rule-priority").value = r?.priority || 0;
  $("#rule-save").textContent = r ? "Save rule" : "Add rule";
  $("#rule-cancel").hidden = !r;
  $("#rule-preview").hidden = true;
}

/* ------------------------------------ people, sign-in, 2FA ------------------------------------ */
let ME = { mode: "open", user: null };
async function loadMe() {
  ME = await api("/api/auth/me");
  const u = ME.user;
  document.body.dataset.role = u ? u.role : "owner";
  renderProfile(u);
  $("#me-card").hidden = !u;
  const owner = !u || u.role === "owner";
  $("#people-card").hidden = !owner && ME.mode === "users";
  $("#backup-card").hidden = !owner;
  if (u) {
    $("#me-sub").textContent = `Signed in as ${u.username} (${u.role_label}).`;
  }
  if (owner) loadPeople();
  loadDevices();
}
// Profile > Signed-in devices: every phone, browser and the Steward app has its own sign-in
async function loadDevices() {
  $("#dev-card").hidden = ME.mode === "open";
  if (ME.mode === "open") return;
  let list;
  try { list = await api("/api/me/devices"); } catch { return; }
  const when = (t) => t ? dayLabel(t.slice(0, 10)) : "never";
  $("#dev-list").innerHTML = list.map((d) => `<div class="acct">
      <div>${esc(d.name)} <small>last used ${when(d.last_seen)} · signed in ${when(d.created)}</small></div><div></div>
      <div>${d.current ? '<span class="pill">this device</span>' : `<button class="btn dev-end" data-dev="${esc(d.id)}" data-name="${esc(d.name)}">Sign out</button>`}</div></div>`).join("")
    || '<p class="card-sub">No other devices.</p>';
  $$(".dev-end").forEach((b) => b.onclick = async () => {
    if (!await ask({ title: `Sign out ${b.dataset.name}?`, body: "It will need the password (and code, if two-step sign-in is on) to get back in.", ok: "Sign out" })) return;
    try { await api(`/api/me/devices/${b.dataset.dev}`, { method: "DELETE" }); banner("Signed out that device.", 4000); }
    catch (err) { banner(esc(err.message), 5000); }
    loadDevices();
  });
}
// Running inside the Steward phone app (it adds "StewardApp" to its user agent)
const IN_APP = /StewardApp/.test(navigator.userAgent);
async function loadPeople() {
  const first = ME.mode !== "users";
  $("#people-sub").textContent = first
    ? (ME.mode === "password" ? "Right now everyone uses the one STEWARD_PASSWORD. " : "Right now anyone who can reach this computer can open Steward. ") +
      "Add yourself as the owner to give each person their own sign-in. After that, everyone signs in with a name and password, and each person can turn on their own two-step sign-in."
    : "Owner: everything. Full access: everything except people, backups and the API token (a spouse). Read-only: can look and download reports but change nothing (an accountant).";
  $("#pp-role-wrap").hidden = first;
  $("#pp-save").textContent = first ? "Create owner sign-in" : "Add person";
  if (first) { $("#people-list").innerHTML = ""; return; }
  const list = await api("/api/users");
  $("#people-list").innerHTML = list.map((p) => `<div class="acct${p.disabled ? " dim" : ""}">
      <div>${esc(p.display_name)} <small>${esc(p.username)} · ${p.role_label}${p.totp_enabled ? " · 2FA on" : ""}${p.last_login ? " · last in " + dayLabel(p.last_login.slice(0, 10)) : " · never signed in"}${p.disabled ? " · turned off" : ""}</small></div><div></div>
      <div class="filters">${ME.user && p.id === ME.user.id ? '<span class="pill">you</span>' : `
        <select class="select pp-act" data-pp="${p.id}" aria-label="Change ${esc(p.username)}"><option value="">Options</option>
          ${Object.entries(ME.roles).filter(([k]) => k !== p.role).map(([k, v]) => `<option value="role:${k}">Make ${v.toLowerCase()}</option>`).join("")}
          <option value="password">Set a new password</option>${p.totp_enabled ? '<option value="reset_2fa">Reset two-step sign-in</option>' : ""}
          <option value="${p.disabled ? "enable" : "disable"}">${p.disabled ? "Turn sign-in back on" : "Turn sign-in off"}</option><option value="delete">Remove</option></select>`}</div></div>`).join("");
  $$(".pp-act").forEach((sel) => sel.onchange = async () => {
    const id = sel.dataset.pp, v = sel.value;
    if (!v) return;
    let body = null;
    if (v.startsWith("role:")) body = { role: v.slice(5) };
    else if (v === "password") { const pw = await ask({ title: "New password", body: "At least 10 characters. They'll be signed out everywhere.", ok: "Set", input: "" }); if (!pw) return loadPeople(); body = { password: pw }; }
    else if (v === "reset_2fa") body = { reset_2fa: true };
    else if (v === "disable" || v === "enable") body = { disabled: v === "disable" };
    try {
      if (v === "delete") { if (!await ask({ title: "Remove this person?", ok: "Remove" })) return loadPeople(); await api(`/api/users/${id}`, { method: "DELETE" }); }
      else await api(`/api/users/${id}`, { method: "PATCH", body: JSON.stringify(body) });
      banner("Saved.", 3000);
    } catch (e) { banner(esc(e.message), 6000); }
    loadPeople();
  });
}
async function loadBackupStatus() {
  if (ME.user && ME.user.role !== "owner") return;
  const s = await api("/api/backup/status").catch(() => null);
  if (!s) return;
  $("#backup-status").innerHTML = s.scheduled
    ? `<p class="good">✓ Nightly backups are on, kept in <code>${esc(s.dir)}</code> (newest ${s.keep}).</p>` +
      (s.files.length ? `<table class="data"><tbody>${s.files.slice(0, 5).map((f) => `<tr><td>${esc(f.name)}</td><td class="num muted">${(f.size / 1048576).toFixed(1)} MB</td></tr>`).join("")}</tbody></table>` : "<p class=muted>The first one runs tonight after the sync.</p>")
    : `<p class="muted">For automatic nightly backups, set <code>STEWARD_BACKUP_PASSPHRASE</code> in <code>.env</code> (and optionally <code>STEWARD_BACKUP_DIR</code> to a folder that gets copied off this machine). Restore with <code>python -m app.backup restore FILE</code>.</p>`;
}

/* ---------------------------------------- install (PWA) ---------------------------------------- */
let installPrompt = null;
function setupPwa() {
  const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
  $("#install-sub").textContent = standalone || IN_APP ? "You're using the installed app." :
    !window.isSecureContext ? "To install Steward as an app on your phone, it has to be opened over HTTPS (or on this computer at 127.0.0.1). On a home server, Tailscale or a reverse proxy with a certificate does it; see the README. The page works in a phone browser either way."
    : ios ? "On iPhone: tap the Share button in Safari, then Add to Home Screen." : "Install Steward from your browser's menu (Install app or Add to Home screen) to get it on your home screen like any other app.";
  if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installPrompt = e; $("#install-btn").hidden = false; });
  $("#install-btn").onclick = async () => { if (!installPrompt) return; installPrompt.prompt(); await installPrompt.userChoice; installPrompt = null; $("#install-btn").hidden = true; };
  window.addEventListener("offline", () => banner("You're offline. Steward shows your data again when the connection is back.", 0));
  window.addEventListener("online", () => { $("#banner").hidden = true; refreshAll(); });
}

/* ----------------------------------- wiring for the new tabs ----------------------------------- */
function initNewFeatures() {
  $$("[data-goto]").forEach((b) => b.onclick = () => showView(b.dataset.goto));
  $$("#fc-range .chip").forEach((c) => c.onclick = () => {
    $$("#fc-range .chip").forEach((x) => x.classList.remove("is-active")); c.classList.add("is-active");
    fcState.days = Number(c.dataset.days); loadForecast();
  });
  $("#fc-scope").onchange = (e) => { fcState.scope = e.target.value; loadForecast(); };
  $("#fc-date").value = TODAY_ISO();
  $("#fc-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/forecast/items", { method: "POST", body: JSON.stringify({ name: $("#fc-name").value, amount: $("#fc-amount").value, date: $("#fc-date").value, repeat: $("#fc-repeat").value, scope: fcState.scope }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    $("#fc-name").value = ""; $("#fc-amount").value = "";
    loadForecast(); loadDashForecast();
  };
  $("#fc-floor-form").onsubmit = async (e) => {
    e.preventDefault();
    if (await saveSettings({ forecast_floor: $("#fc-floor").value })) { banner("Cushion saved.", 3000); loadForecast(); loadDashForecast(); }
  };
  $("#debt-extra-form").onsubmit = (e) => { e.preventDefault(); loadDebts(); };
  $$("#dh-range .chip").forEach((c) => c.onclick = () => {
    $$("#dh-range .chip").forEach((x) => x.classList.toggle("is-active", x === c));
    dhState.days = Number(c.dataset.days); loadDebtHistory();
  });
  $("#dh-mortgage").onchange = (e) => {
    dhState.mortgage = e.target.checked;
    try { localStorage.setItem("dh-mortgage", e.target.checked ? "1" : "0"); } catch {}
    loadDebtHistory();
  };
  $$("#rec-filter .chip").forEach((c) => c.onclick = () => {
    $$("#rec-filter .chip").forEach((x) => x.classList.toggle("is-active", x === c));
    trState.dir = c.dataset.dir; if (TRENDS) drawRecurring();
  });
  $$("#st-range .chip").forEach((c) => c.onclick = () => {
    $$("#st-range .chip").forEach((x) => x.classList.toggle("is-active", x === c));
    trState.months = Number(c.dataset.months); loadTrends();
  });
  $("#biz-year").onchange = (e) => { bizState.year = Number(e.target.value); loadBusiness(); loadTaxes(); loadMileage(); };
  $("#biz-separate").onchange = async (e) => { await saveSettings({ business_separate: e.target.checked }); loadBudgets(); loadSpending(); };
  $("#biz-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/businesses", { method: "POST", body: JSON.stringify({ name: $("#biz-name").value, kind: $("#biz-kind").value, ein: $("#biz-ein").value }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    banner(`${esc($("#biz-name").value)} added. Tag its transactions on the Transactions tab, or add a rule in Settings.`, 6000);
    e.target.reset(); await loadBusinesses(); loadBusiness(); loadTaxes(); loadTransactions();
  };
  $("#tax-export").onclick = async (e) => {
    e.preventDefault();
    banner("Putting the package together…");
    try { await download($("#tax-export").getAttribute("href"), null, "steward-taxes.zip"); banner("Downloaded. Open summary.html inside the zip; the CSVs are for your accountant.", 7000); }
    catch (err) { banner(esc(err.message), 6000); }
  };
  $("#tax-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/taxes/profile", { method: "PATCH", body: JSON.stringify({ filing_status: $("#tax-status").value, w2_wages: $("#tax-w2").value, other_income: $("#tax-other").value,
      state_rate: $("#tax-state").value, qbi: $("#tax-qbi").checked, projection: $("#tax-proj").value }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    banner("Saved.", 2500); loadTaxes(); loadForecast();
  };
  $("#tax-pay-date").value = TODAY_ISO();
  $("#tax-pay-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/taxes/payments", { method: "POST", body: JSON.stringify({ date: $("#tax-pay-date").value, amount: $("#tax-pay-amt").value, jurisdiction: $("#tax-pay-to").value, note: $("#tax-pay-note").value, year: bizState.year }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    $("#tax-pay-amt").value = ""; $("#tax-pay-note").value = ""; loadTaxes();
  };
  $("#cr-score-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/credit/scores", { method: "POST", body: JSON.stringify({ score: $("#cr-score").value, bureau: $("#cr-bureau").value, model: $("#cr-model").value, date: $("#cr-date").value }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    $("#cr-score").value = ""; loadCredit(); loadAlerts();
  };
  $("#cr-item-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/credit/items", { method: "POST", body: JSON.stringify({ kind: $("#cr-kind").value, name: $("#cr-name").value, bureau: $("#cr-ibureau").value,
      date: $("#cr-idate").value, detail: $("#cr-detail").value, status: $("#cr-unknown").checked ? "new" : "known" }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    e.target.reset(); await api("/api/alerts/check", { method: "POST" }); loadCredit(); loadAlerts();
  };
  $("#cr-file").onchange = async (e) => { const f = e.target.files[0]; if (f) $("#cr-csv").value = await f.text(); e.target.value = ""; };
  $("#cr-import-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/credit/import", { method: "POST", body: JSON.stringify({ csv: $("#cr-csv").value }) });
      banner(`Imported ${r.scores} score${r.scores === 1 ? "" : "s"} and ${r.items} new report item${r.items === 1 ? "" : "s"}.` + (r.errors.length ? ` Skipped: ${esc(r.errors.join("; "))}` : ""), 8000);
      $("#cr-csv").value = ""; loadCredit(); loadAlerts();
    } catch (err) { banner(esc(err.message), 6000); }
  };
  $("#tx-business").onchange = () => { txState.offset = 0; loadTransactions(); };
  $("#split-add").onclick = () => { $("#split-rows").insertAdjacentHTML("beforeend", splitRow({ category: "Other" })); splitWire(); };
  $("#split-cancel").onclick = () => $("#split-dialog").close();
  const saveSplit = async (pieces) => {
    try { await api(`/api/transactions/${encodeURIComponent(splitTx.id)}/splits`, { method: "PUT", body: JSON.stringify({ splits: pieces }) }); }
    catch (err) { $("#split-error").textContent = err.message; $("#split-error").hidden = false; return; }
    $("#split-dialog").close();
    banner(pieces.length ? "Split saved. Each piece now counts in its own category." : "Split removed.", 4000);
    loadTransactions(); loadBudgets(); loadSpending(); loadBusiness(); loadTaxes();
  };
  $("#split-remove").onclick = () => saveSplit([]);
  $("#split-form").onsubmit = (e) => {
    e.preventDefault();
    saveSplit($$(".split-row").map((r) => ({ category: r.querySelector(".sp-cat").value, amount: r.querySelector(".sp-amt").value, business_id: r.querySelector(".sp-biz")?.value || null }))
      .filter((p) => Number(p.amount) > 0));
  };
  $("#rule-test").onclick = async () => {
    try {
      const r = await api("/api/rules/preview", { method: "POST", body: JSON.stringify(ruleBody()) });
      $("#rule-preview").hidden = false;
      $("#rule-preview").innerHTML = `<strong>Matches ${r.count.toLocaleString()} transaction${r.count === 1 ? "" : "s"}</strong>${r.by_hand ? ` (${r.by_hand} you set by hand keep their category)` : ""}` +
        (r.examples.length ? `<table class="data"><tbody>${r.examples.map((t) => `<tr><td>${dayLabel(t.date)}</td><td>${esc(t.name)}<small>now ${esc(t.category)}</small></td><td class="num">${usd(t.amount, true)}</td></tr>`).join("")}</tbody></table>` : "");
    } catch (err) { banner(esc(err.message), 5000); }
  };
  $("#rule-cancel").onclick = () => fillRuleForm(null);
  $("#people-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/users", { method: "POST", body: JSON.stringify({ username: $("#pp-user").value, display_name: $("#pp-name").value, password: $("#pp-pass").value, role: $("#pp-role").value }) });
      banner(r.first ? "You're the owner now. From here on Steward asks everyone to sign in. Next, consider turning on two-step sign-in below." : "Added. Give them their sign-in name and password.", 8000);
      e.target.reset(); loadMe();
    } catch (err) { banner(esc(err.message), 6000); }
  };
  initRecovery();
  const logout = async () => { await api("/api/auth/logout", { method: "POST", body: "{}" }); location.href = "/login"; };
  $("#me-logout").onclick = logout;
  $("#backup-form").onsubmit = async (e) => {
    e.preventDefault();
    if ($("#bk-pass").value !== $("#bk-pass2").value) return banner("The two passphrases don't match.", 5000);
    banner("Encrypting a backup…");
    try { await download("/api/backup", { passphrase: $("#bk-pass").value }, "steward.stwbak"); banner("Backup downloaded. Keep the passphrase somewhere safe; it can't be recovered.", 8000); e.target.reset(); }
    catch (err) { banner(esc(err.message), 6000); }
  };
  setupPwa();
  initMoreFeatures();
}

/* ------------------------------------------ go independent ------------------------------------------ */
let IND = null;
async function loadIndependence() {
  if (!on("independence")) return;
  const d = IND = await api("/api/independence");
  const [c1, c2, c3, c4] = SERIES();
  const u = d.used;
  $$(".ind-biz").forEach((x) => x.textContent = d.business_name || "your business");
  $("#ind-biz").hidden = d.businesses.length < 2;
  $("#ind-biz").innerHTML = d.businesses.map((b) => `<option value="${b.id}"${b.id === d.business_id ? " selected" : ""}>${esc(b.name)}</option>`).join("");
  if (!d.has_salary) {
    $("#ind-totals").innerHTML = `<p class="empty">Enter your salary under "Your numbers" below (or W-2 wages in the Tax helper) to see what it takes.</p>`;
    $("#ind-progress").innerHTML = "";
  } else {
    $("#ind-totals").innerHTML = totalsRow([
      ["Revenue to replace your job", usd(d.needed_revenue), c1, `${usd(d.monthly_revenue)} a month · ${d.multiple}× your pay`],
      ["Hourly rate", usd(d.hourly, true), c2, `${d.billable_hours.toLocaleString()} billable hours a year · ${usd(d.day_rate)} a day`],
      ["Runway, no clients", d.runway_none === null ? "—" : `${d.runway_none} months`, c3, `${usd(u.cash)} cash, ${usd(d.burn)} a month`],
      [`Runway at ${esc(d.business_name || "the business")}'s pace`, d.runway_pace === null ? "Covered" : `${d.runway_pace} months`, c4,
        d.runway_pace === null ? "the business already pays your costs" : `${usd(d.burn_with_business)} a month short`],
    ]);
    const pct = Math.min(d.progress || 0, 100);
    $("#ind-progress").innerHTML = `<div class="b-track"><div class="b-fill" style="width:${pct}%"></div></div>
      <p><strong>${d.progress ?? 0}% of the way:</strong> ${esc(d.business_name || "The business")} brought in ${usd(d.last_12.income)} over the last 12 months (${usd(d.last_12.profit)} after expenses). The gap is ${usd(Math.max(d.needed_revenue - d.last_12.income, 0))} a year.</p>`;
  }
  $("#ind-gap").innerHTML = `<table class="data"><tbody>${d.gap.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${signed(v).replace("+", "")}</td></tr>`).join("")}
    <tr><th>Revenue needed</th><th class="num">${usd(d.needed_revenue)}</th></tr></tbody></table>`;
  const e = d.employee, i = d.independent;
  const row = (k, a, b, sub = "") => `<tr><td>${k}${sub ? `<small>${sub}</small>` : ""}</td><td class="num">${a}</td><td class="num">${b}</td></tr>`;
  $("#ind-compare").innerHTML = `<table class="data"><thead><tr><th></th><th class="num">Job</th><th class="num">On your own</th></tr></thead><tbody>
    ${row("Pay or revenue", usd(e.wages), usd(i.revenue))}
    ${row("Business overhead", "—", usd(-i.overhead))}
    ${row("Social Security and Medicare", usd(-e.fica), usd(-i.se_tax), "you pay both halves on your own")}
    ${row("Federal income tax", usd(-e.federal), usd(-i.federal), i.qbi ? `after the QBI deduction of ${usd(i.qbi)}` : "")}
    ${e.state || i.state ? row("State tax", usd(-e.state), usd(-i.state)) : ""}
    ${row("Health insurance", usd(-e.health), usd(-i.health), "self-employed premiums are deductible")}
    ${row("Life and disability", "—", usd(-i.other_benefits))}
    ${row("Retirement savings", usd(e.retirement), usd(i.retirement), "job: yours plus the match; own: a solo 401(k)")}
    <tr><th>Kept</th><th class="num">${usd(e.kept)}</th><th class="num">${usd(i.kept)}</th></tr>
    </tbody></table><p class="muted small">Your employer spends about ${usd(e.employer_cost)} a year on you, counting pay, match, health and their half of payroll tax.</p>`;
  const o = baseOptions(); o.scales.y.beginAtZero = true;
  render("chart-runway", { type: "line", data: { labels: d.labels.map(monthLabel), datasets: [
    lineDs("No client income", d.series.none, c3),
    lineDs(`At ${d.business_name || "the business"}'s pace`, d.series.pace, c4),
    lineDs("At the replacement revenue", d.series.target, c1, { borderDash: [5, 4] })] }, options: o });
  $("#ind-runway").innerHTML = `<p class="muted">Monthly costs once the paycheck stops: spending ${usd(u.monthly_spending)}, your own health plan ${usd(u.health_new_monthly)}, insurance ${usd(u.other_benefits_yearly / 12)} and overhead ${usd(u.overhead_yearly / 12)}.</p>`;
  $("#ind-checks").innerHTML = d.checks.map((c) => `<div class="ind-check${c.ok ? " ok" : ""}"><span class="mark">${c.ok ? "✓" : "○"}</span><span><b>${esc(c.text)}</b><small>${esc(c.detail)}</small></span></div>`).join("");
  $$("[data-ind]").forEach((x) => {
    const k = x.dataset.ind, v = d.profile[k];
    x.value = v ?? "";
    x.placeholder = v === null && d.found[k] != null
      ? `${Math.round(d.found[k]).toLocaleString()} ${k === "salary" && d.salary_source === "w2" ? `from your ${d.w2_year} W-2` : "found"}` : x.placeholder;
  });
  $("#ind-brokerage").checked = !!d.profile.include_brokerage;
}

/* ------------------------------------------ mileage ------------------------------------------ */
let MILEAGE = null, miShowAll = false;
const bizOptions = (sel) => BUSINESSES.map((b) => `<option value="${b.id}"${String(b.id) === String(sel) ? " selected" : ""}>${esc(b.name)}</option>`).join("");
function miPreview() {
  if (!MILEAGE) return;
  const miles = Number($("#mi-miles").value) * ($("#mi-round").checked ? 2 : 1);
  $("#mi-preview").textContent = miles ? `${miles.toLocaleString()} mi · ${usd(miles * MILEAGE.rate / 100 + Number($("#mi-tolls").value || 0), true)} deduction` : "";
}
async function loadMileage() {
  if (!on("mileage") || !on("business")) return;
  const d = MILEAGE = await api(`/api/mileage?year=${bizState.year}`);
  const [c1, c2, c3] = SERIES();
  $("#mi-year-label").textContent = `for ${d.year}`;
  $("#mi-csv").href = `/api/mileage/export.csv?year=${d.year}`;
  const t = d.totals;
  $("#mi-totals").innerHTML = d.has_business ? totalsRow([
    ["Business miles", Math.round(t.miles).toLocaleString(), c1, `${t.trips} trip${t.trips === 1 ? "" : "s"} at ${d.rate}¢ a mile`],
    ["Mileage deduction", usd(t.mileage + t.parking_tolls), c2, t.parking_tolls ? `incl. ${usd(t.parking_tolls)} parking and tolls` : ""],
    ["Per diem meals", usd(t.per_diem_deductible), c3, t.per_diem_trips ? `50% of ${usd(t.per_diem)} over ${t.per_diem_trips} trip${t.per_diem_trips === 1 ? "" : "s"}` : "no overnight trips"],
    ["Total deduction", usd(t.deduction), css("--border"), d.by_business.map((b) => `${esc(b.business)} ${usd(b.mileage + b.per_diem_deductible)}`).join(" · ")],
  ]) : `<p class="empty">Add a business at the bottom of this tab (Consulting, Photography) to start a mileage log.</p>`;
  $("#mi-warn").hidden = !(d.car_expenses_tagged > 0 && t.trips);
  $("#mi-warn").innerHTML = `<strong>${usd(d.car_expenses_tagged)} of gas or car costs are tagged to a business</strong> as well. With the standard mileage rate those are already covered, so they'd be counted twice: tag them personal, or keep actual costs and stop logging miles for that vehicle.`;
  const opts = bizOptions($("#mi-biz").value || (BUSINESSES.find((b) => /ref/i.test(b.name)) || BUSINESSES[0] || {}).id);
  $("#mi-biz").innerHTML = opts; $("#pd-biz").innerHTML = opts;
  $("#mi-places").innerHTML = d.places.map((p) => `<option value="${esc(p)}">`).join("");
  if (!$("#mi-from").value && d.prefs.home) $("#mi-from").value = d.prefs.home;
  $("#mi-rate").value = d.prefs.rate_override ?? ""; $("#mi-rate").placeholder = d.rates[new Date().getFullYear()] ?? d.rate;
  $("#mi-mie").value = d.prefs.default_mie; if (!$("#pd-rate").value) $("#pd-rate").value = d.prefs.default_mie;
  $("#mi-repeat").innerHTML = d.repeat.length ? `<span class="muted small">Again:</span>` + d.repeat.map((r, i) => `<button class="chip" type="button" data-mi-repeat="${i}">${esc(r.destination || r.purpose)} · ${r.miles} mi</button>`).join("") : "";
  $$("[data-mi-repeat]").forEach((b) => b.onclick = () => {
    const r = d.repeat[Number(b.dataset.miRepeat)];
    $("#mi-purpose").value = r.purpose; $("#mi-from").value = r.start || ""; $("#mi-to").value = r.destination || "";
    $("#mi-miles").value = r.miles; $("#mi-round").checked = !!r.round_trip; $("#mi-biz").value = r.business_id; $("#mi-date").value = TODAY_ISO();
    miPreview(); $("#mi-date").focus();
  });
  const o = baseOptions({ money: false }); o.scales.y.beginAtZero = true;
  render("chart-miles", { type: "bar", data: { labels: d.by_month.map((m) => monthLabel(m.month)), datasets: [
    { label: "Miles", data: d.by_month.map((m) => m.miles), backgroundColor: c1, borderRadius: 4, maxBarThickness: 22 }] }, options: o });
  $("#mi-table").innerHTML = d.trips.length ? `<thead><tr><th>Date</th><th>Purpose</th><th>Route</th><th class="num">Miles</th><th class="num">Deduction</th><th></th></tr></thead><tbody>` +
    d.trips.slice(0, miShowAll ? undefined : 12).map((x) => `<tr><td>${dayLabel(x.date)}</td><td>${esc(x.purpose)}<small>${esc(x.business || "")}</small></td>
      <td>${esc([x.start, x.destination].filter(Boolean).join(" → "))}${x.round_trip ? "<small>round trip</small>" : ""}</td>
      <td class="num">${x.total_miles.toLocaleString()}</td><td class="num">${usd(x.deduction, true)}${x.parking_tolls ? `<small>incl. ${usd(x.parking_tolls, true)} parking/tolls</small>` : ""}</td>
      <td><button class="link-btn" data-mi-del="${x.id}">Remove</button></td></tr>`).join("") + `</tbody>` +
    (d.trips.length > 12 ? `<tfoot><tr><td colspan="6"><button class="link-btn" id="mi-more">${miShowAll ? "Show the latest 12" : `Show all ${d.trips.length} trips`}</button></td></tr></tfoot>` : "")
    : `<tbody><tr><td class="empty">No trips logged for ${d.year} yet.</td></tr></tbody>`;
  if ($("#mi-more")) $("#mi-more").onclick = () => { miShowAll = !miShowAll; loadMileage(); };
  $$("[data-mi-del]").forEach((b) => b.onclick = async () => { await api(`/api/mileage/trips/${b.dataset.miDel}`, { method: "DELETE" }); loadMileage(); loadBusiness(); loadTaxes(); });
  $("#pd-list").innerHTML = d.per_diem.length ? `<table class="data"><tbody>` + d.per_diem.map((p) => `<tr><td>${dayLabel(p.start_date)} to ${dayLabel(p.end_date)}<small>${esc(p.location)} · ${esc(p.business || "")}</small></td>
      <td class="num">${usd(p.deductible, true)}<small>${p.days} days × ${usd(p.mie_rate)} ÷ 2</small></td><td><button class="link-btn" data-pd-del="${p.id}">Remove</button></td></tr>`).join("") + `</tbody></table>` : "";
  $$("[data-pd-del]").forEach((b) => b.onclick = async () => { await api(`/api/mileage/perdiem/${b.dataset.pdDel}`, { method: "DELETE" }); loadMileage(); loadBusiness(); loadTaxes(); });
  miPreview();
}

/* ------------------------------------------ documents ------------------------------------------ */
let DOCS = null, docEditing = null, docSearchTimer = null;
const DOC_EXT = (d) => !d.file ? "NOTE" : d.content_type === "application/pdf" ? "PDF" : d.content_type.startsWith("image/") ? "IMG"
  : /word/.test(d.content_type) ? "DOC" : /sheet/.test(d.content_type) ? "XLS" : "TXT";
const docFile = (d, dl) => d.file_url || `/api/documents/${d.id}/file${dl ? "?download=true" : ""}`;
function docExpiry(d) {
  if (!d.expires) return "<span></span>";
  const when = fullDate(d.expires);
  if (d.state === "expired") return `<span class="doc-exp expired">Expired ${when}</span>`;
  if (d.state === "soon") return `<span class="doc-exp soon">Expires in ${d.days_left} day${d.days_left === 1 ? "" : "s"}</span>`;
  return `<span class="doc-exp muted">Expires ${when}</span>`;
}
async function loadDocuments() {
  if (!on("documents")) return;
  const kind = $("#doc-kind").value || "";
  const d = DOCS = await api(`/api/documents?kind=${encodeURIComponent(kind)}&q=${encodeURIComponent($("#doc-q").value)}`);
  const kinds = d.kind_list;  // a list, since an object would put "1098" and "1099" ahead of W-2
  if (!$("#doc-kind").options.length || $("#doc-kind").dataset.total !== String(d.total)) {
    $("#doc-kind").innerHTML = `<option value="">All (${d.total})</option><option value="tax">Tax forms</option>` +
      kinds.filter(([k]) => d.counts[k]).map(([k, v]) => `<option value="${k}">${esc(v)} (${d.counts[k]})</option>`).join("");
    $("#doc-kind").value = kind; $("#doc-kind").dataset.total = d.total;
  }
  const opts = kinds.map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  if (!$("#doc-kind-new").options.length) { $("#doc-kind-new").innerHTML = opts; $("#dd-kind").innerHTML = opts; $("#doc-kind-new").value = "other"; }
  $("#doc-expiring").innerHTML = d.expiring.length ? `<div class="fc-warn${d.expiring.some((x) => x.state === "expired") ? " bad" : ""}"><strong>Coming up for renewal:</strong> ` +
    d.expiring.map((x) => `${esc(x.title)} (${x.state === "expired" ? "expired " + dayLabel(x.expires) : "in " + x.days_left + " days"})`).join(", ") + `</div>` : "";
  $("#doc-list").innerHTML = d.documents.length ? d.documents.map((x) => `
    <div class="doc"><div class="doc-icon">${DOC_EXT(x)}</div>
      <div class="doc-main">${x.file ? `<a href="${docFile(x)}" target="_blank" rel="noopener">${esc(x.title)}</a>` : `<strong>${esc(x.title)}</strong>`}
        <small>${esc(x.kind_label)}${x.year ? " · " + x.year : ""}${x.issuer ? " · " + esc(x.issuer) : ""}${x.notes ? " · " + esc(x.notes) : ""}</small></div>
      ${docExpiry(x)}
      <div class="filters">${x.file ? `<a class="btn" href="${docFile(x, true)}" download>Download</a>` : ""}<button class="btn doc-edit" data-doc-edit="${x.id}">Edit</button></div></div>`).join("")
    : `<p class="empty">${d.total ? "Nothing matches." : "No documents yet. Start with last year's W-2 and your insurance policies."}</p>`;
  $$("[data-doc-edit]").forEach((b) => b.onclick = () => openDocument(d.documents.find((x) => x.id === Number(b.dataset.docEdit))));
  const c = d.checklist;
  $("#doc-chk-year").textContent = c.year;
  $("#doc-checklist").innerHTML = c.items.length ? c.items.map((i) => `<div class="doc-chk${i.have ? " ok" : ""}"><span class="mark">${i.have ? "✓" : "○"}</span>
      <span><strong>${esc(i.form)}</strong> from ${esc(i.from)}<small>${esc(i.why)}${i.have ? "" : " · not in the vault yet"}</small></span></div>`).join("") +
      (c.year === new Date().getFullYear() ? `<p class="muted small">Employers and clients send these by January 31.</p>` : "")
    : `<p class="empty">Nothing expected yet.</p>`;
}
async function uploadDocuments(files) {
  files = [...(files || [])].slice(0, 20);
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f, f.name));
  for (const [k, sel] of [["title", "#doc-title"], ["kind", "#doc-kind-new"], ["issuer", "#doc-issuer"], ["year", "#doc-year"], ["expires", "#doc-expires"], ["remind_days", "#doc-remind"], ["notes", "#doc-notes"]])
    fd.append(k, $(sel).value);
  if (!files.length && !$("#doc-title").value.trim()) return banner("Pick a file, or give the document a name to just record it.", 5000);
  banner(files.length ? `Saving ${files.length} file${files.length === 1 ? "" : "s"}…` : "Saving…");
  const r = await fetch("/api/documents", { method: "POST", body: fd });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) return banner(esc(d.detail || d.message || "Upload failed"), 6000);
  banner(esc(`${d.added.length} saved to the vault.` + (d.errors.length ? " Skipped: " + d.errors.join("; ") : "")), 6000);
  $("#doc-form").reset(); $("#doc-remind").value = 30;
  loadDocuments(); loadAlerts();
}
function openDocument(d) {
  docEditing = d;
  $("#doc-d-title").textContent = d.title;
  $("#dd-title").value = d.title; $("#dd-kind").value = d.kind; $("#dd-issuer").value = d.issuer || ""; $("#dd-year").value = d.year || "";
  $("#dd-expires").value = d.expires || ""; $("#dd-remind").value = d.remind_days ?? 30; $("#dd-notes").value = d.notes || ""; $("#dd-file").value = "";
  $("#dd-error").hidden = true;
  $("#doc-dialog").showModal();
}

/* ------------------------------------------ statement import ------------------------------------------ */
let IMP = null;
async function loadImports() {
  if (!on("imports")) return;
  const d = await api("/api/imports");
  $("#imp-history").innerHTML = d.history.length ? `<table class="data"><tbody>` + d.history.map((h) => `<tr><td>${esc(h.filename)}<small>${h.format.toUpperCase()} · ${dayLabel(h.first_date)} to ${fullDate(h.last_date)}</small></td>
      <td>${esc(h.account || "(account removed)")}</td><td class="num">${h.status === "undone" ? "undone" : `${h.added} added${h.skipped ? `<small>${h.skipped} skipped</small>` : ""}`}</td>
      <td>${h.status === "done" ? `<button class="link-btn" data-imp-undo="${h.id}">Undo</button>` : ""}</td></tr>`).join("") + `</tbody></table>`
    : `<p class="empty">Nothing imported yet.</p>`;
  $$("[data-imp-undo]").forEach((b) => b.onclick = async () => {
    if (!await ask({ title: "Undo this import?", body: "The transactions it added are deleted. An account made by this import is removed if nothing else is in it.", ok: "Undo import" })) return;
    try { const r = await api(`/api/imports/${b.dataset.impUndo}/undo`, { method: "POST", body: "{}" }); banner(`Removed ${r.removed} transactions.`, 4000); }
    catch (err) { return banner(esc(err.message), 5000); }
    loadImports(); loadAccounts(); loadTransactions(); loadSummary(); loadNetWorth();
  });
}
function renderImport(p) {
  IMP = p;
  $("#imp-preview").hidden = false;
  const h = p.hint;
  $("#imp-totals").innerHTML = totalsRow([
    [esc(p.filename), `${p.count.toLocaleString()} rows`, SERIES()[0], `${p.format.toUpperCase()} · ${dayLabel(p.first_date)} to ${fullDate(p.last_date)}`],
    ["Money in", usd(p.money_in, true), SERIES()[1]], ["Money out", usd(p.money_out, true), SERIES()[2]],
    ["Duplicates", String(p.duplicates), css("--border"), p.duplicates ? "already in Steward; skipped" : p.account_id ? "none found" : "checked once you pick an account"],
  ]);
  $("#imp-account").innerHTML = `<option value="">A new account…</option>` + p.accounts.map((a) => `<option value="${a.id}"${a.id === p.account_id ? " selected" : ""}>${esc(a.institution)} · ${esc(a.name)}${a.mask ? " ··" + esc(a.mask) : ""}</option>`).join("");
  $("#imp-form").classList.toggle("new", !p.account_id);
  if (!p.account_id) {
    if (!$("#imp-name").value) $("#imp-name").value = [h.institution, h.subtype ? h.subtype[0].toUpperCase() + h.subtype.slice(1) : ""].filter(Boolean).join(" ");
    $("#imp-mask").value = h.mask || "";
    $("#imp-type").value = h.type === "credit" ? "credit|credit card" : h.subtype === "savings" ? "depository|savings" : "depository|checking";
  }
  const acct = p.accounts.find((a) => a.id === p.account_id);
  const canBal = !acct || acct.item_id === "import";
  $("#imp-balance").closest("label").hidden = !canBal;
  if (h.balance != null && !$("#imp-balance").value) $("#imp-balance").value = h.balance;
  $("#imp-flip").checked = p.flip;
  $("#imp-note").textContent = acct && !canBal ? "Balances of linked accounts come from the bank, so only the transactions are added." : "";
  $("#imp-go").textContent = `Import ${(p.count - p.duplicates).toLocaleString()} transaction${p.count - p.duplicates === 1 ? "" : "s"}`;
  $("#imp-table").innerHTML = `<thead><tr><th><input type="checkbox" id="imp-all" checked aria-label="All"></th><th>Date</th><th>Description</th><th class="num">Amount</th><th></th></tr></thead><tbody>` +
    p.rows.map((r) => `<tr class="${r.duplicate ? "dup" : ""}"><td><input type="checkbox" data-imp-row="${r.idx}"${r.duplicate ? " disabled" : " checked"}></td>
      <td>${fullDate(r.date)}</td><td>${esc(r.name)}</td><td class="num ${r.amount > 0 ? "up" : ""}">${usd(r.amount, true)}</td><td class="muted small">${r.duplicate ? esc(r.duplicate) : ""}</td></tr>`).join("") +
    `</tbody>` + (p.truncated ? `<tfoot><tr><td colspan="5" class="muted small">Showing the first 2,000 rows; all ${p.count.toLocaleString()} are imported.</td></tr></tfoot>` : "");
  $("#imp-all").onchange = (e) => $$("[data-imp-row]:not(:disabled)").forEach((x) => x.checked = e.target.checked);
}
async function refreshImportPreview() {
  if (!IMP) return;
  try { renderImport(await api(`/api/imports/${IMP.id}?account_id=${encodeURIComponent($("#imp-account").value)}&flip=${$("#imp-flip").checked}`)); }
  catch (err) { banner(esc(err.message), 5000); }
}

/* ------------------------------------------ digest and Ask Steward settings ------------------------------------------ */
async function loadDigestSettings() {
  if (!on("digest") || !SETTINGS) return;
  const st = await api("/api/digest");
  $("#dg-day").value = SETTINGS.digest_day;
  $("#dg-to").value = SETTINGS.digest_to;
  $("#dg-hint").textContent = !st.smtp ? "Needs the STEWARD_SMTP_* mail settings in your .env, like email alerts."
    : (st.to ? `Goes to ${st.to}.` : "Add an address here or in the alert email above.") + (st.last ? ` Last sent for ${monthLabel(st.last)}.` : "");
}
async function loadPlaidSettings() {
  const k = await api("/api/plaid/keys");
  $("#pl-id").value = k.client_id || "";
  $("#pl-env").value = k.env;
  $("#pl-secret").value = "";
  plaidResult("", "");
  $("#pl-secret").placeholder = k.configured ? `saved (${k.secret_hint}), leave blank to keep it` : "the secret for the environment above";
  const from = k.source === "environment" ? "Copied from your Docker / Unraid settings (or .env) and saved here." : k.source === "settings" ? "Saved here in Settings." : "";
  const note = !k.configured ? "Not set yet. Until it is, you can load demo data on the Accounts tab."
    : `${from} Stored encrypted on this server.` + (k.source === "settings" && k.env_set ? " These win over the keys in your Docker settings until those are changed." : "");
  $("#pl-hint").textContent = note;
  $("#pl-test").hidden = !k.configured;
  $("#pl-remove").hidden = !(k.configured && (k.source === "settings" || !k.env_set));
  $("#pl-remove").textContent = k.env_set ? "Go back to the Docker keys" : "Remove saved keys";
  PLAID_KEYS = k;
}
let PLAID_KEYS = null;
// Results show in the card itself: the page banner sits at the top, out of sight this far down Settings
function plaidResult(text, kind) {
  const el = $("#pl-result");
  el.textContent = text; el.className = "wide pl-result" + (kind ? " " + kind : ""); el.hidden = !text;
}

async function loadAssistantSettings() {
  if (!on("assistant")) return;
  const st = await api("/api/assistant");
  $("#as-model").innerHTML = Object.entries(st.models).map(([k, v]) => `<option value="${k}"${k === st.model ? " selected" : ""}>${esc(v)}</option>`).join("");
  $("#as-key").value = "";
  $("#as-key").placeholder = st.ready ? `saved (${st.hint})` : "sk-ant-...";
  $("#as-key").disabled = st.source === "env";
  $("#as-hint").textContent = st.source === "env" ? "Set by ANTHROPIC_API_KEY in your .env." : st.ready ? "Stored encrypted on this server." : "Ask Steward stays off until a key is saved.";
  $("#as-remove").hidden = st.source !== "settings";
  $("#ask-tab").classList.toggle("no-key", !st.ready);
}

/* ------------------------------------------ Ask Steward ------------------------------------------ */
let ASK_LOG = [];
const ASK_IDEAS = ["How much did I spend eating out last month?", "How many business miles have I logged this year?",
  "What's my business profit so far this year?", "Could I leave my job next spring?", "Which subscriptions went up in price?", "What bills are due this week?"];
try { ASK_LOG = JSON.parse(sessionStorage.getItem("steward-ask") || "[]"); } catch { ASK_LOG = []; }
function md(text) {
  // Small, safe markdown: escape first, then bold, code, lists, tables and paragraphs
  const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>");
  const lines = String(text).split("\n"), out = [];
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      let t = `<table><thead><tr>${cells(l).map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>`;
      i += 2;
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { t += `<tr>${cells(lines[i]).map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`; i++; }
      out.push(t + "</tbody></table>"); i--; continue;
    }
    const li = l.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)$/);
    if (li) {
      const ordered = /^\s*\d+\./.test(l), items = [];
      while (i < lines.length && /^\s*(?:[-*•]|\d+\.)\s+/.test(lines[i])) { items.push(`<li>${inline(lines[i].replace(/^\s*(?:[-*•]|\d+\.)\s+/, ""))}</li>`); i++; }
      out.push(`<${ordered ? "ol" : "ul"}>${items.join("")}</${ordered ? "ol" : "ul"}>`); i--; continue;
    }
    const hd = l.match(/^#{1,4}\s+(.*)$/);
    if (hd) { out.push(`<p><strong>${inline(hd[1])}</strong></p>`); continue; }
    if (l.trim()) out.push(`<p>${inline(l)}</p>`);
  }
  return out.join("");
}
function renderAsk(pending) {
  $("#ask-log").innerHTML = ASK_LOG.map((m) => m.role === "user" ? `<div class="msg me">${esc(m.content).replace(/\n/g, "<br>")}</div>`
    : `<div class="msg bot${m.error ? " err" : ""}">${m.error ? esc(m.content) : md(m.content)}${m.used?.length ? `<span class="used">Looked at ${esc(m.used.join(", "))}</span>` : ""}</div>`).join("") +
    (pending ? `<div class="msg bot thinking">Looking through your numbers…</div>` : "");
  $("#ask-ideas").innerHTML = ASK_LOG.length ? "" : ASK_IDEAS.map((q) => `<button class="chip" type="button" data-idea="${esc(q)}">${esc(q)}</button>`).join("");
  $$("[data-idea]").forEach((b) => b.onclick = () => { $("#ask-q").value = b.dataset.idea; $("#ask-form").requestSubmit(); });
  $("#ask-log").scrollTop = $("#ask-log").scrollHeight;
  try { sessionStorage.setItem("steward-ask", JSON.stringify(ASK_LOG.slice(-30))); } catch {}
}
async function sendAsk(q) {
  ASK_LOG.push({ role: "user", content: q });
  renderAsk(true);
  $("#ask-send").disabled = true;
  try {
    const r = await api("/api/assistant/ask", { method: "POST", body: JSON.stringify({ messages: ASK_LOG.filter((m) => !m.error).map(({ role, content }) => ({ role, content })) }) });
    ASK_LOG.push({ role: "assistant", content: r.answer, used: r.used });
  } catch (err) {
    ASK_LOG.push({ role: "assistant", content: err.message, error: true });
  }
  $("#ask-send").disabled = false;
  renderAsk(false);
}

function initMoreFeatures() {
  $("#ind-biz").onchange = async (e) => { await api("/api/independence", { method: "PATCH", body: JSON.stringify({ business_id: e.target.value }) }); loadIndependence(); };
  $("#ind-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { include_brokerage: $("#ind-brokerage").checked };
    $$("[data-ind]").forEach((x) => body[x.dataset.ind] = x.value);
    try { await api("/api/independence", { method: "PATCH", body: JSON.stringify(body) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    banner("Recalculated.", 2500); loadIndependence();
  };
  $("#mi-date").value = TODAY_ISO();
  ["#mi-miles", "#mi-round", "#mi-tolls"].forEach((s) => $(s).addEventListener("input", miPreview));
  $("#mi-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/mileage/trips", { method: "POST", body: JSON.stringify({ date: $("#mi-date").value, business_id: $("#mi-biz").value, purpose: $("#mi-purpose").value,
      start: $("#mi-from").value, destination: $("#mi-to").value, miles: $("#mi-miles").value, round_trip: $("#mi-round").checked, parking_tolls: $("#mi-tolls").value }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    banner("Trip logged.", 2500);
    $("#mi-purpose").value = ""; $("#mi-to").value = ""; $("#mi-miles").value = ""; $("#mi-tolls").value = "";
    loadMileage(); loadBusiness(); loadTaxes();
  };
  $("#pd-form").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/mileage/perdiem", { method: "POST", body: JSON.stringify({ start_date: $("#pd-start").value, end_date: $("#pd-end").value,
      business_id: $("#pd-biz").value, location: $("#pd-loc").value, mie_rate: $("#pd-rate").value }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    $("#pd-loc").value = ""; loadMileage(); loadBusiness(); loadTaxes();
  };
  $("#pd-start").onchange = () => { if (!$("#pd-end").value || $("#pd-end").value < $("#pd-start").value) $("#pd-end").value = $("#pd-start").value; };
  $("#mi-prefs").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/mileage/prefs", { method: "PATCH", body: JSON.stringify({ rate_override: $("#mi-rate").value, default_mie: $("#mi-mie").value }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    banner("Saved.", 2500); loadMileage(); loadBusiness(); loadTaxes();
  };
  $("#mi-csv").onclick = async (e) => { e.preventDefault(); try { await download($("#mi-csv").getAttribute("href"), null, "steward-mileage.csv"); } catch (err) { banner(esc(err.message), 5000); } };

  $("#doc-kind").onchange = loadDocuments;
  $("#doc-q").oninput = () => { clearTimeout(docSearchTimer); docSearchTimer = setTimeout(loadDocuments, 250); };
  $("#doc-form").onsubmit = (e) => { e.preventDefault(); uploadDocuments($("#doc-files").files); };
  const dcard = $("#doc-form").closest(".card");
  ["dragenter", "dragover"].forEach((ev) => dcard.addEventListener(ev, (e) => { e.preventDefault(); dcard.classList.add("dragging"); }));
  ["dragleave", "drop"].forEach((ev) => dcard.addEventListener(ev, (e) => { e.preventDefault(); if (ev === "drop" || !dcard.contains(e.relatedTarget)) dcard.classList.remove("dragging"); }));
  dcard.addEventListener("drop", (e) => uploadDocuments(e.dataTransfer.files));
  $("#dd-cancel").onclick = () => $("#doc-dialog").close();
  $("#dd-delete").onclick = async () => {
    const d = docEditing;
    $("#doc-dialog").close();
    if (!d || !await ask({ title: `Delete ${d.title}?`, body: "The file is deleted from the server. Backups made before now still have it.", ok: "Delete" })) return;
    await api(`/api/documents/${d.id}`, { method: "DELETE" });
    loadDocuments(); loadAlerts();
  };
  $("#doc-edit").onsubmit = async (e) => {
    e.preventDefault();
    const d = docEditing;
    try {
      await api(`/api/documents/${d.id}`, { method: "PATCH", body: JSON.stringify({ title: $("#dd-title").value, kind: $("#dd-kind").value, issuer: $("#dd-issuer").value,
        year: $("#dd-year").value, expires: $("#dd-expires").value, remind_days: $("#dd-remind").value, notes: $("#dd-notes").value }) });
      const f = $("#dd-file").files[0];
      if (f) {
        const fd = new FormData(); fd.append("file", f, f.name);
        const r = await fetch(`/api/documents/${d.id}/file`, { method: "POST", body: fd });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Upload failed");
      }
    } catch (err) { $("#dd-error").textContent = err.message; $("#dd-error").hidden = false; return; }
    $("#doc-dialog").close(); loadDocuments(); loadAlerts();
  };

  $("#imp-file").onchange = async (e) => {
    const f = e.target.files[0]; e.target.value = "";
    if (!f) return;
    banner(`Reading ${esc(f.name)}…`);
    const fd = new FormData(); fd.append("file", f, f.name);
    const r = await fetch("/api/imports", { method: "POST", body: fd });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) return banner(esc(d.detail || d.message || "That file couldn't be read"), 8000);
    $("#banner").hidden = true;
    $("#imp-name").value = ""; $("#imp-balance").value = "";
    renderImport(d);
    $("#imp-card").scrollIntoView({ behavior: "smooth", block: "start" });
  };
  $("#imp-account").onchange = () => { $("#imp-balance").value = ""; refreshImportPreview(); };
  $("#imp-flip").onchange = refreshImportPreview;
  $("#imp-cancel").onclick = () => { $("#imp-preview").hidden = true; IMP = null; };
  $("#imp-form").onsubmit = async (e) => {
    e.preventDefault();
    const skip = $$("[data-imp-row]").filter((x) => !x.checked && !x.disabled).map((x) => Number(x.dataset.impRow));
    const body = { flip: $("#imp-flip").checked, skip, balance: $("#imp-balance").closest("label").hidden ? "" : $("#imp-balance").value };
    if ($("#imp-account").value) body.account_id = $("#imp-account").value;
    else { const [type, subtype] = $("#imp-type").value.split("|"); body.new_account = { name: $("#imp-name").value, type, subtype, mask: $("#imp-mask").value, balance: $("#imp-balance").value }; }
    try {
      const r = await api(`/api/imports/${IMP.id}/commit`, { method: "POST", body: JSON.stringify(body) });
      banner(`Imported ${r.added.toLocaleString()} transaction${r.added === 1 ? "" : "s"}` + (r.skipped ? `, skipped ${r.skipped}` : "") + ". They're categorized by your rules; check them on the Transactions tab.", 7000);
    } catch (err) { return banner(esc(err.message), 6000); }
    $("#imp-preview").hidden = true; IMP = null;
    loadImports(); loadAccounts(); loadTransactions(); loadSummary(); loadNetWorth(); loadCashflow(); loadSpending();
  };

  $("#tz-form").onsubmit = async (e) => {
    e.preventDefault();
    const tz = $("#tz-select").value;
    const body = tz === "auto" && BROWSER_TZ ? { timezone: tz, browser_timezone: BROWSER_TZ } : { timezone: tz };
    if (await saveSettings(body, true)) banner("Time zone saved.", 3000);
  };
  $("#digest-form").onsubmit = async (e) => {
    e.preventDefault();
    if (await saveSettings({ digest_day: $("#dg-day").value, digest_to: $("#dg-to").value })) { banner("Digest settings saved.", 3000); loadDigestSettings(); }
  };
  $("#dg-preview").onclick = async () => {
    const w = window.open("", "_blank");
    try {
      const r = await fetch("/api/digest/preview");
      const html = await r.text();
      if (w) { w.document.open(); w.document.write(html); w.document.close(); }
      else banner("Allow pop-ups to see the preview.", 5000);
    } catch (err) { if (w) w.close(); banner(esc(err.message), 5000); }
  };
  $("#dg-send").onclick = async () => {
    banner("Sending…");
    try { const r = await api("/api/digest/send", { method: "POST", body: "{}" }); banner(`Sent ${esc(monthLabel(r.month))} to ${esc(r.to)}.`, 6000); loadDigestSettings(); }
    catch (err) { banner(esc(err.message), 7000); }
  };

  $("#plaid-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { client_id: $("#pl-id").value.trim(), secret: $("#pl-secret").value.trim(), env: $("#pl-env").value };
    if (PLAID_KEYS && PLAID_KEYS.linked && PLAID_KEYS.configured && body.env !== PLAID_KEYS.env &&
        !await ask({ title: `Switch to ${body.env}?`, body: "Banks you linked belong to the old environment. They'll show as needing reconnecting, and you'll link them again under the new one.", ok: "Switch" })) return;
    plaidResult("Checking the keys with Plaid…", "");
    try { await api("/api/plaid/keys", { method: "PUT", body: JSON.stringify(body) }); }
    catch (err) { return plaidResult("✗ " + err.message, "bad"); }
    await loadPlaidSettings(); loadStatus();
    plaidResult("✓ Plaid accepted the keys and they're saved. You can link a bank on the Accounts tab now.", "ok");
  };
  $("#pl-test").onclick = async () => {
    const btn = $("#pl-test");
    btn.disabled = true; btn.textContent = "Testing…";
    plaidResult("Asking Plaid whether the saved keys work…", "");
    try {
      const r = await api("/api/plaid/keys/test", { method: "POST", body: "{}" });
      plaidResult(`✓ Plaid accepted the saved keys for ${r.env === "production" ? "Production (your real banks)" : "Sandbox (test banks)"}. You're ready to link a bank.`, "ok");
    } catch (err) { plaidResult("✗ " + err.message, "bad"); }
    finally { btn.disabled = false; btn.textContent = "Test connection"; }
  };
  $("#pl-remove").onclick = async () => {
    const back = PLAID_KEYS && PLAID_KEYS.env_set;
    if (!await ask({ title: back ? "Go back to the Docker keys?" : "Remove the Plaid keys?", body: back ? "Steward uses the Plaid keys from your Docker / Unraid settings again." : "Syncing and linking banks stop until you add keys again. Linked banks and their transactions stay.", ok: back ? "Go back" : "Remove" })) return;
    await api("/api/plaid/keys", { method: "DELETE" });
    loadPlaidSettings(); loadStatus();
  };
  $("#as-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      if ($("#as-key").value.trim()) await api("/api/assistant/key", { method: "PUT", body: JSON.stringify({ key: $("#as-key").value.trim() }) });
      await saveSettings({ assistant_model: $("#as-model").value });
    } catch (err) { return banner(esc(err.message), 6000); }
    banner("Saved. The Ask tab is ready.", 4000); loadAssistantSettings();
  };
  $("#as-remove").onclick = async () => {
    if (!await ask({ title: "Remove the API key?", body: "Ask Steward turns off until you add one again.", ok: "Remove" })) return;
    await api("/api/assistant/key", { method: "PUT", body: JSON.stringify({ key: "" }) });
    loadAssistantSettings();
  };
  $("#ask-form").onsubmit = (e) => { e.preventDefault(); const q = $("#ask-q").value.trim(); if (!q) return; $("#ask-q").value = ""; sendAsk(q); };
  $("#ask-q").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#ask-form").requestSubmit(); } };
  $("#ask-clear").onclick = () => { ASK_LOG = []; renderAsk(false); };
  renderAsk(false);
}

/* ---------------------------------- shell --------------------------------- */
let bannerTimer;
function banner(text, ms) {
  const b = $("#banner");
  b.innerHTML = text;
  b.hidden = false;
  clearTimeout(bannerTimer);
  if (ms) bannerTimer = setTimeout(() => (b.hidden = true), ms);
}

/* Tabs that hold more than one view switch between them with chips (Budgets > Monthly |
   Sinking funds | Goals). The first sub-view is the default and uses the tab's own address;
   the others get their own (#goals, #credit, #trends), which still work from old links. */
const SUBVIEWS = {
  budgets: { el: "b", views: { monthly: "budgets", funds: "funds", goals: "goals" } },
  debt: { el: "debt", views: { payoff: "debts", credit: "credit" } },
  reports: { el: "reports", views: { statements: "statements", trends: "trends", compare: "peers" } },
};
const SUB_ALIASES = { events: "funds" };  // event budgets became sinking funds
const subState = {};

function showSubView(tab, which) {
  const g = SUBVIEWS[tab], keys = Object.keys(g.views);
  let cur = SUB_ALIASES[which] || which || subState[tab] || keys[0];
  // fall back to whichever sub-view is switched on in Settings
  if (!g.views[cur] || !on(g.views[cur])) cur = keys.find((k) => on(g.views[k])) || keys[0];
  subState[tab] = cur;
  for (const k of keys) $(`#${g.el}-${k}`).hidden = k !== cur;
  $$(`#view-${tab} [data-sub]`).forEach((b) => {
    b.classList.toggle("is-active", b.dataset.sub === cur);
    b.setAttribute("aria-selected", b.dataset.sub === cur);
  });
  // with only one of them switched on there is nothing to switch between
  $(`#view-${tab} .sub-switch`).hidden = keys.filter((k) => on(g.views[k])).length < 2;
  if (!$(`#view-${tab}`).hidden) history.replaceState(null, "", "#" + (cur === keys[0] ? tab : cur));
  if (cur === "statements") loadStatements();  // ledger.js
  if (cur === "compare") loadPeers();  // peers.js
}

/* Profile menu at the top left: who's signed in, Settings, and sign-in options */
function renderProfile(u) {
  const P = typeof PROFILE === "object" && PROFILE ? PROFILE : {};
  const name = u ? u.display_name : P.display_name || "";
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
  const photo = P.photo || "";
  $("#avatar-img").hidden = !photo;
  if (photo) $("#avatar-img").src = photo; else $("#avatar-img").removeAttribute("src");
  $("#avatar-initials").textContent = initials;
  $("#avatar-initials").hidden = !initials || !!photo;
  $("#avatar-icon").style.display = initials || photo ? "none" : "";
  $("#profile-btn").title = u ? `${name}: profile and settings` : "Profile and settings";
  $("#pm-name").textContent = name || "Steward";
  $("#pm-sub").textContent = u ? `${u.username} · ${u.role_label}` : ME.mode === "password" ? "Signed in with the shared password" : "Your money, on your server";
  $("#pm-signin").hidden = ME.mode === "open";
  $("#pm-logout").hidden = ME.mode === "open";
  $("#pm-server").hidden = !IN_APP;
}
function wireProfileMenu() {
  const btn = $("#profile-btn"), menu = $("#profile-menu");
  const items = () => $$("#profile-menu .menu-item").filter((x) => !x.hidden);
  const close = (focus) => { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); if (focus) btn.focus(); };
  const open = () => { menu.hidden = false; btn.setAttribute("aria-expanded", "true"); items()[0]?.focus(); };
  btn.onclick = (e) => { e.stopPropagation(); menu.hidden ? open() : close(); };
  document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target)) close(); });
  menu.addEventListener("keydown", (e) => {
    const list = items(), i = list.indexOf(document.activeElement);
    if (e.key === "Escape") close(true);
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); list[(i + (e.key === "ArrowDown" ? 1 : list.length - 1)) % list.length]?.focus(); }
    else if (e.key === "Tab") close();
  });
  $("#pm-profile").onclick = () => { close(); showView("profile"); window.scrollTo(0, 0); };
  $("#pm-settings").onclick = () => { close(); showView("settings"); window.scrollTo(0, 0); };
  $("#pm-signin").onclick = () => { close(); showView("profile"); ($("#me-card").hidden ? $("#pw-card") : $("#me-card")).scrollIntoView({ block: "start" }); };
  // The app's own start page (where you type the server address) lives at http://localhost inside the app
  $("#pm-server").onclick = () => { close(); location.href = "http://localhost/?change=1"; };
  $("#pm-logout").onclick = async () => { close(); await api("/api/auth/logout", { method: "POST", body: "{}" }); location.href = "/login"; };
}

function showView(name) {
  if (name === "rules") name = "settings";
  let sub = null;
  const parent = Object.keys(SUBVIEWS).find((t) => (SUB_ALIASES[name] || name) in SUBVIEWS[t].views);
  if (parent) { sub = name; name = parent; }
  if (!$(`#view-${name}`)) name = "dashboard";
  $$(".view").forEach((v) => (v.hidden = v.id !== "view-" + name));
  $$(".tab").forEach((t) => t.classList.toggle("is-active", t.dataset.view === name));
  $(".tab.is-active")?.scrollIntoView({ block: "nearest", inline: "nearest" });  // phones scroll the tab row
  $("#profile-btn").classList.toggle("is-active", name === "settings" || name === "profile");
  $("#pm-settings").classList.toggle("is-active", name === "settings");
  $("#pm-profile").classList.toggle("is-active", name === "profile");
  location.hash = name;
  if (SUBVIEWS[name]) showSubView(name, sub);
}

async function loadStatus() {
  const s = await api("/api/status");
  STATUS = s;
  syncAssetForm();
  const broken = s.items.filter((i) => i.status !== "ok");
  const synced = s.items.filter((i) => i.last_synced).map((i) => i.last_synced).sort().pop();
  $("#sync-state").textContent = synced ? "Synced " + new Date(synced).toLocaleString() : "Never synced";
  $("#demo-btn").textContent = s.has_demo ? "Remove demo data" : "Load demo data";
  $("#demo-btn").dataset.has = s.has_demo ? "1" : "";
  if (!s.items.length) {
    banner(s.plaid_configured
      ? `<strong>Nothing linked yet.</strong> Go to Accounts to link a bank, or load demo data to look around.`
      : `<strong>Plaid keys not set.</strong> Add them under Settings &gt; Bank connections to link real banks. Until then, load demo data from the Accounts tab.`);
  } else if (broken.length) {
    banner(`<strong>${esc(broken[0].institution)} needs reconnecting</strong> (${esc(broken[0].status)}). Fix it on the Accounts tab.`);
  } else {
    $("#banner").hidden = true;
  }
  const months = new Set();
  const now = new Date();
  for (let i = 0; i < 24; i++) months.add(new Date(now.getFullYear(), now.getMonth() - i, 1).toISOString().slice(0, 7));
  $("#spend-month").innerHTML = Array.from(months).map((m) => `<option value="${m}"${m === state.spendMonth ? " selected" : ""}>${monthLabel(m)}</option>`).join("");
}

async function refreshAll() {
  try {
    await Promise.all([loadCategories(), loadSettings(), loadMe()]);
    await loadBusinesses();
    const when = (f, fn) => (on(f) ? fn() : null);
    await Promise.all([loadStatus(), loadSummary(), loadThisMonth(), loadNetWorth(), loadCashflow(), loadSpending(), loadAllocation(), loadAccounts(), loadRules(),
      when("budgets", loadBudgets), when("investments", loadInvestments), when("investments", loadApiToken), when("bills", loadBills), when("bills", loadBillSuggestions),
      when("receipts", loadReceipts), loadAlerts(), loadGoals(), loadSubscriptions(), loadHealth(), loadMilestones(),
      loadForecast(), loadDashForecast(), loadDebts(), loadDebtHistory(), loadTrends(), loadBusiness(), loadTaxes(), loadCredit(), loadBackupStatus(),
      loadIndependence(), loadMileage(), loadDocuments(), loadImports(), loadDigestSettings(), loadAssistantSettings(), loadPlaidSettings(), loadEvents(), loadFunds(), loadW2(), loadProfile(), loadDashRetire()]);
    await loadTransactions();
    await loadLedger();  // ledger.js
  } catch (e) {
    banner("Error: " + e.message, 10000);
  }
}

function wireChips(id, key, attr, reload) {
  $$(`#${id} .chip`).forEach((c) => c.onclick = () => {
    $$(`#${id} .chip`).forEach((x) => x.classList.remove("is-active"));
    c.classList.add("is-active");
    state[key] = Number(c.dataset[attr]);
    reload();
  });
}

function init() {
  $$(".tab").forEach((t) => t.onclick = () => showView(t.dataset.view));
  $(".brand").onclick = (e) => { e.preventDefault(); showView("dashboard"); };  // Steward icon goes home
  $$("[data-sub]").forEach((b) => b.onclick = () => showSubView(b.closest(".view").id.slice(5), b.dataset.sub));
  wireProfileMenu();
  if (location.hash.slice(1)) showView(location.hash.slice(1));
  wireChips("nw-range", "nwDays", "days", loadNetWorth);
  $$("#cf-range .chip").forEach((c) => c.onclick = () => {
    $$("#cf-range .chip").forEach((x) => x.classList.remove("is-active"));
    c.classList.add("is-active");
    state.cfRange = c.dataset.range;
    $("#cf-custom").hidden = state.cfRange !== "custom";
    if (state.cfRange === "custom") {
      const today = new Date().toISOString().slice(0, 10);
      if (!$("#cf-end").value) $("#cf-end").value = today;
      if (!$("#cf-start").value) $("#cf-start").value = today.slice(0, 4) + "-01-01";
      $("#cf-start").focus();
      return;
    }
    loadCashflow();
  });
  $("#cf-apply").onclick = () => {
    state.cfStart = $("#cf-start").value;
    state.cfEnd = $("#cf-end").value;
    if (!state.cfStart) return banner("Pick a start date.", 4000);
    loadCashflow().catch((e) => banner(e.message, 8000));
  };
  $("#cf-group").onchange = (e) => { state.cfGroup = e.target.value; loadCashflow(); };
  wireChips("alloc-range", "allocDays", "days", loadAllocation);
  $("#spend-month").onchange = (e) => { state.spendMonth = e.target.value; loadSpending(); };
  $("#sync-btn").onclick = async () => {
    $("#sync-btn").disabled = true;
    banner("Syncing…");
    try {
      const r = await api("/api/sync", { method: "POST" });
      const errs = Object.entries(r).filter(([, v]) => v.error);
      banner(errs.length ? `Sync finished with problems: ${errs.map(([k, v]) => k + " (" + v.error + ")").join(", ")}` : "Sync complete.", 6000);
      refreshAll();
    } catch (e) { banner("Sync failed: " + e.message, 8000); }
    $("#sync-btn").disabled = false;
  };
  $("#link-btn").onclick = () => openLink(null);
  $("#bill-new").onclick = () => openBillForm(null);
  $("#bell-btn").onclick = () => { $("#alerts-dialog").showModal(); };
  $("#alerts-close").onclick = () => $("#alerts-dialog").close();
  $("#alerts-settings").onclick = (e) => { e.preventDefault(); $("#alerts-dialog").close(); showView("settings"); };
  $("#alerts-read").onclick = async () => { await api("/api/alerts/read", { method: "POST", body: "{}" }); loadAlerts(); };
  $("#notify-form").onsubmit = async (e) => {
    e.preventDefault();
    if (await saveSettings({ low_balance: $("#set-low").value, large_tx: $("#set-large").value, ntfy_url: $("#set-ntfy").value, email_to: $("#set-email").value }))
      banner("Alert settings saved.", 3000);
  };
  $("#notify-test").onclick = async () => {
    const r = await api("/api/alerts/test", { method: "POST", body: "{}" });
    const parts = [r.ntfy && `phone: ${r.ntfy}`, r.email && `email: ${r.email}`].filter(Boolean);
    banner(esc(parts.length ? `Test alert ${parts.join(", ")}.` : "Add an ntfy address or email first, then save."), 6000);
  };
  $("#milestone-form").onsubmit = async (e) => {
    e.preventDefault();
    if (await saveSettings({ milestones: $("#set-milestones").value })) { banner("Milestones saved.", 3000); loadMilestones(); }
  };
  $("#goal-new").onclick = () => openGoalForm(null);
  $("#goal-cancel").onclick = () => { $("#goal-form-card").hidden = true; };
  $("#goal-account").onchange = () => { $("#goal-start-wrap").hidden = !!editingGoal || !!$("#goal-account").value; };
  $("#goal-delete").onclick = async () => {
    const g = editingGoal;
    if (!g || !await ask({ title: `Delete ${g.name}?`, body: "Its recorded deposits are deleted too. Your accounts don't change.", ok: "Delete" })) return;
    await api(`/api/goals/${g.id}`, { method: "DELETE" });
    $("#goal-form-card").hidden = true;
    loadGoals();
  };
  $("#goal-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { name: $("#goal-name").value, target: $("#goal-target").value, target_date: $("#goal-date").value,
                   account_id: $("#goal-account").value, notes: $("#goal-notes").value };
    if (!editingGoal) body.starting_amount = $("#goal-start").value;
    try {
      if (editingGoal) await api(`/api/goals/${editingGoal.id}`, { method: "PATCH", body: JSON.stringify(body) });
      else await api("/api/goals", { method: "POST", body: JSON.stringify(body) });
    } catch (err) { banner(esc(err.message), 5000); return; }
    $("#goal-form-card").hidden = true;
    banner(editingGoal ? "Goal saved." : `${esc(body.name)} added.`, 3000);
    loadGoals();
  };
  $("#bill-delete").onclick = async () => {
    const b = editingBill;
    if (!b || !await ask({ title: `Delete ${b.name}?`, body: "Its payments stay in your transactions.", ok: "Delete" })) return;
    await api(`/api/bills/${b.id}`, { method: "DELETE" });
    $("#bill-form-card").hidden = true;
    loadBills(); loadBillSuggestions();
  };
  $("#rc-file").onchange = (e) => { uploadReceipts(e.target.files); e.target.value = ""; };
  const card = $("#rc-card");
  ["dragenter", "dragover"].forEach((ev) => card.addEventListener(ev, (e) => { e.preventDefault(); card.classList.add("dragging"); }));
  ["dragleave", "drop"].forEach((ev) => card.addEventListener(ev, (e) => { e.preventDefault(); if (ev === "drop" || !card.contains(e.relatedTarget)) card.classList.remove("dragging"); }));
  card.addEventListener("drop", (e) => uploadReceipts(e.dataTransfer.files));
  $$("[data-rc-filter]").forEach((b) => b.onclick = () => { rcFilter = b.dataset.rcFilter; loadReceipts(); });
  $("#rc-close").onclick = () => $("#rc-dialog").close();
  ["#rc-merchant", "#rc-date", "#rc-total"].forEach((sel) => $(sel).addEventListener("change", async () => {
    // Save the details as you type them so the suggested transactions follow
    try {
      await api(`/api/receipts/${rcCurrent.id}`, { method: "PATCH", body: JSON.stringify({ merchant: $("#rc-merchant").value, date: $("#rc-date").value, total: $("#rc-total").value }) });
      $("#rc-error").hidden = true;
      if (!$("#rc-pick").hidden) loadRcCands();
      loadReceipts();
    } catch (err) { $("#rc-error").textContent = err.message; $("#rc-error").hidden = false; }
  }));
  $("#rc-search").oninput = () => { clearTimeout(rcSearchTimer); rcSearchTimer = setTimeout(loadRcCands, 250); };
  $("#rc-delete").onclick = async () => {
    const r = rcCurrent;
    $("#rc-dialog").close();
    if (!await ask({ title: "Delete this receipt?", body: "The file is removed from Steward. The transaction stays.", ok: "Delete" })) return openReceipt(r.id);
    await api(`/api/receipts/${r.id}`, { method: "DELETE" });
    loadReceipts(); loadTransactions();
  };
  $("#rc-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { merchant: $("#rc-merchant").value, date: $("#rc-date").value, total: $("#rc-total").value, note: $("#rc-note").value };
    if (rcPicked !== undefined) { if (rcPicked) body.transaction_id = rcPicked; else if (rcCurrent.transaction_id) body.transaction_id = null; else body.no_match = true; }
    try { await api(`/api/receipts/${rcCurrent.id}`, { method: "PATCH", body: JSON.stringify(body) }); }
    catch (err) { $("#rc-error").textContent = err.message; $("#rc-error").hidden = false; return; }
    $("#rc-dialog").close();
    banner("Receipt saved.", 3000);
    loadReceipts(); loadTransactions();
  };
  $$('input[name="pay-mode"]').forEach((r) => r.onchange = () => setPayMode(payMode()));
  $("#pay-search").oninput = () => { clearTimeout(paySearchTimer); paySearchTimer = setTimeout(loadPayCands, 250); };
  $("#pay-cancel").onclick = () => $("#pay-dialog").close();
  $("#pay-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { due: payBill.due };
    if (payMode() === "tx") {
      if (!payPick) { $("#pay-error").textContent = "Pick the payment for this bill."; $("#pay-error").hidden = false; return; }
      body.transaction_id = payPick;
    } else {
      Object.assign(body, { method: $("#pay-method").value, date: $("#pay-date").value, amount: $("#pay-amount").value, note: $("#pay-note").value });
    }
    try {
      await api(`/api/bills/${payBill.id}/payments`, { method: "POST", body: JSON.stringify(body) });
    } catch (err) { $("#pay-error").textContent = err.message; $("#pay-error").hidden = false; return; }
    $("#pay-dialog").close();
    banner(`${esc(payBill.name)} marked paid.`, 4000);
    loadBills(); loadBudgets(); loadTransactions();
  };
  $("#bill-cancel").onclick = () => { $("#bill-form-card").hidden = true; };
  $("#bill-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = {
      name: $("#bill-name").value, category: $("#bill-category").value, amount: $("#bill-amount").value,
      frequency: $("#bill-frequency").value, due_date: $("#bill-due").value, pay_url: $("#bill-url").value,
      account_id: $("#bill-account").value, match: $("#bill-match").value, autopay: $("#bill-autopay").checked, notes: $("#bill-notes").value,
    };
    try {
      if (editingBill) await api(`/api/bills/${editingBill.id}`, { method: "PATCH", body: JSON.stringify(body) });
      else await api("/api/bills", { method: "POST", body: JSON.stringify(body) });
      banner(editingBill ? "Bill saved." : `${esc(body.name)} added.`, 4000);
      $("#bill-form-card").hidden = true;
      loadBills(); loadBillSuggestions(); loadBudgets(); loadRules();
    } catch (err) { banner(err.message, 8000); }
  };
  $("#b-prev").onclick = () => { budgetState.month = shiftMonth(budgetState.month, -1); loadBudgets(); };
  $("#b-next").onclick = () => { budgetState.month = shiftMonth(budgetState.month, 1); loadBudgets(); };
  $("#b-fill").onclick = async () => {
    const r = await api("/api/budgets/fill", { method: "POST", body: JSON.stringify({ months: 3 }) });
    banner(r.created ? `Added ${r.created} budgets from your last 3 months. Adjust any of them on the right.` : "Every category you spend in already has a budget.", 6000);
    loadBudgets();
  };
  $("#b-add").onsubmit = async (e) => {
    e.preventDefault();
    await api(`/api/budgets/${encodeURIComponent($("#b-add-cat").value)}`, { method: "PUT", body: JSON.stringify({ amount: Number($("#b-add-amt").value) }) });
    $("#b-add-amt").value = "";
    loadBudgets();
  };
  $$("#i-range .chip").forEach((c) => c.onclick = () => {
    $$("#i-range .chip").forEach((x) => x.classList.remove("is-active"));
    c.classList.add("is-active");
    investState.days = Number(c.dataset.days);
    loadInvestments();
  });
  $("#api-show").onclick = () => {
    const inp = $("#api-token");
    inp.dataset.shown = inp.dataset.shown ? "" : "1";
    inp.value = inp.dataset.shown ? inp.dataset.token : "stw_" + "•".repeat(24);
    $("#api-show").textContent = inp.dataset.shown ? "Hide" : "Show";
  };
  $("#api-copy").onclick = async () => {
    try { await navigator.clipboard.writeText($("#api-token").dataset.token); banner("Token copied.", 3000); }
    catch { banner("Couldn't copy; press Show and copy it by hand.", 5000); }
  };
  $("#api-regen").onclick = async () => {
    if (!await ask({ title: "Make a new token?", body: "Apps using the old one stop working until you give them the new one.", ok: "Make new token" })) return;
    await loadApiToken(true);
    banner("New token made.", 4000);
  };
  $("#i-refresh").onclick = async () => {
    banner("Refreshing prices…");
    const r = await api("/api/investments/refresh-prices", { method: "POST" });
    banner(`Updated ${r.updated} price${r.updated === 1 ? "" : "s"}.` + (r.failed.length ? ` No quote for ${esc(r.failed.join(", "))}; enter those prices by hand.` : "") +
      " Linked accounts update on Sync.", 8000);
    refreshAll();
  };
  $("#i-acct-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/investments/accounts", { method: "POST", body: JSON.stringify({ name: $("#i-acct-name").value }) });
    $("#i-acct-name").value = "";
    banner("Account created. Add its holdings below.", 5000);
    refreshAll();
  };
  $("#i-hold-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/investments/holdings", { method: "PUT", body: JSON.stringify({
        account_id: $("#i-hold-acct").value, ticker: $("#i-hold-ticker").value, quantity: $("#i-hold-qty").value,
        cost_basis: $("#i-hold-basis").value, price: $("#i-hold-price").value,
      }) });
      e.target.reset();
      banner("Holding saved.", 4000);
      refreshAll();
    } catch (err) { banner(err.message, 10000); }
  };
  $("#asset-kind").onchange = syncAssetForm;
  $("#alloc-property").onclick = (e) => {
    state.allocProperty = !state.allocProperty;
    e.currentTarget.setAttribute("aria-pressed", String(state.allocProperty));
    loadAllocation();
  };
  $("#asset-form").onsubmit = async (e) => {
    e.preventDefault();
    const kind = $("#asset-kind").value;
    const body = {
      kind, name: $("#asset-name").value, value: $("#asset-value").value,
      acquired: $("#asset-acquired").value, annual_change: Number($("#asset-rate").value || 0),
      address: kind === "home" ? $("#asset-address").value : "",
    };
    banner(body.value === "" && body.address ? "Looking up an estimate…" : "Adding…");
    try {
      const r = await api("/api/assets", { method: "POST", body: JSON.stringify(body) });
      banner(r.estimate ? `Added at RentCast's estimate of ${usd(r.estimate.price)}.` : "Added.", 5000);
      e.target.reset();
      syncAssetForm();
      refreshAll();
    } catch (err) { banner(err.message, 10000); }
  };
  $("#demo-btn").onclick = async () => {
    const has = $("#demo-btn").dataset.has;
    if (has && !await ask({ title: "Remove demo data?", body: "The demo accounts and their transactions are deleted.", ok: "Remove" })) return;
    banner(has ? "Removing demo data…" : "Generating 13 months of demo data…");
    await api("/api/demo", { method: has ? "DELETE" : "POST" });
    banner(has ? "Demo data removed." : "Demo data loaded.", 4000);
    refreshAll();
  };
  $("#theme-btn").onclick = () => {
    const cur = document.documentElement.dataset.themePref || "auto";
    const next = cur === "auto" ? "dark" : cur === "dark" ? "light" : "auto";
    document.documentElement.dataset.themePref = next;
    try { localStorage.setItem("steward-theme", next); } catch {}
    Object.values(charts).forEach((c) => c.destroy());
    loadNetWorth(); loadCashflow(); loadSpending(); loadAllocation(); loadInvestments();
    loadForecast(); loadDashForecast(); loadDebts(); loadDebtHistory(); loadTrends(); loadBusiness(); loadCredit();
  };
  try {
    const saved = localStorage.getItem("steward-theme");
    if (saved) document.documentElement.dataset.themePref = saved;
  } catch {}
  let t;
  const debounce = () => { clearTimeout(t); t = setTimeout(() => { txState.offset = 0; loadTransactions(); }, 250); };
  $("#tx-q").oninput = debounce;
  wireTxFilters();
  $("#tx-account").onchange = () => { txState.offset = 0; loadTransactions(); };
  $("#tx-prev").onclick = () => { txState.offset = Math.max(0, txState.offset - txState.limit); loadTransactions(); };
  $("#tx-next").onclick = () => { txState.offset += txState.limit; loadTransactions(); };
  $("#cat-form").onsubmit = saveCategoryForm;
  $("#cat-cancel").onclick = () => closeCategoryForm(null);
  $("#cat-dialog").oncancel = (e) => { e.preventDefault(); closeCategoryForm(null); };
  $("#cat-remove").onclick = startRemoveCategory;
  $("#cat-add").onclick = () => openCategoryForm(null);
  $("#rule-form").onsubmit = async (e) => {
    e.preventDefault();
    let r;
    try {
      r = editingRule ? await api(`/api/rules/${editingRule.id}`, { method: "PUT", body: JSON.stringify(ruleBody()) })
                      : await api("/api/rules", { method: "POST", body: JSON.stringify(ruleBody()) });
    } catch (err) { return banner(esc(err.message), 6000); }
    banner(`Rule ${editingRule ? "saved" : "added"}. ${r.recategorized} transactions updated.`, 4000);
    fillRuleForm(null);
    refreshAll();
  };
  // Chart colors are read from CSS when drawn, so redraw when the theme changes
  const redraw = () => { loadNetWorth(); loadCashflow(); loadSpending(); loadAllocation(); loadInvestments();
    loadForecast(); loadDashForecast(); loadDebts(); loadDebtHistory(); loadTrends(); loadBusiness(); loadCredit(); };
  try { matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw); } catch {}
  new MutationObserver(redraw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-theme-pref"] });
  initNewFeatures();
  initEvents();
  initLedger();
  initFunds();
  initW2();
  initPeers();
  refreshAll();
}

init();
