/* In-browser stand-in for Steward's server, used only by the interactive demo page.
   It answers the same /api/* calls as app/main.py, from the embedded demo data, so the
   real dashboard code runs unchanged. Edits live in memory until the page reloads. */
"use strict";
(function () {
  const RAW = JSON.parse(document.getElementById("demo-data").textContent);

  /* ---------- dates (all ISO yyyy-mm-dd, computed in UTC) ---------- */
  const toD = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)); };
  const iso = (d) => d.toISOString().slice(0, 10);
  const addDays = (s, n) => { const d = toD(s); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
  const diffDays = (a, b) => Math.round((toD(b) - toD(a)) / 86400000);
  const now = new Date();
  const TODAY = iso(new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())));
  // Slide the whole dataset forward so it always ends today
  const SHIFT = diffDays(RAW.today, TODAY);
  const sh = (s) => (s ? addDays(s, SHIFT) : s);
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const r2 = (n) => Math.round(n * 100) / 100;

  // Moves every date inside a saved server answer (yyyy-mm-dd at the start of a string) forward
  function deepShift(v) {
    if (typeof v === "string") return /^\d{4}-\d{2}-\d{2}/.test(v) ? sh(v.slice(0, 10)) + v.slice(10) : v;
    if (Array.isArray(v)) return v.map(deepShift);
    if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, deepShift(x)]));
    return v;
  }

  /* ---------- state ---------- */
  const S = {
    items: [{ id: "demo-item", institution: "Demo Bank", status: "ok", last_synced: new Date().toISOString(), is_demo: 1 }],
    accounts: RAW.accounts.map((a) => ({ ...a, item_id: a.id.startsWith("manual") ? "manual" : "demo-item", acquired: sh(a.acquired), value_date: sh(a.value_date) })),
    tx: RAW.tx.map(([id, account_id, date, name, amount, category, category_source, business_id, business_source]) =>
      ({ id, account_id, date: sh(date), name, merchant: null, amount, category, category_source, pending: 0, note: null,
         business_id: business_id || null, business_source: business_source || null })),
    snaps: Object.fromEntries(Object.entries(RAW.snaps).map(([k, v]) => [k, { start: sh(v.start), v: v.v.slice() }])),
    securities: RAW.securities.map((s) => ({ ...s, price_as_of: sh(s.price_as_of) })),
    holdings: RAW.holdings.map((h) => ({ ...h })),
    rules: RAW.rules.map((r) => ({ ...r })),
    budgets: Object.fromEntries(RAW.budgets.map((b) => [b.category, b.amount])),
    bills: (RAW.bills || []).map((b) => ({ ...b, due_date: sh(b.due_date) })),
    billPays: [],
    receipts: (RAW.receipts || []).map((r) => ({ ...r, date: sh(r.date) })),
    // The demo has no server, so "Do not show this again" on the disclaimer is kept in this browser
    settings: { ...RAW.settings, disclaimer: (() => { try { return JSON.parse(localStorage.getItem("steward-demo-disclaimer")) || { agreed: null, hidden: false }; } catch { return { agreed: null, hidden: false }; } })() },
    alerts: deepShift(RAW.alerts || []),
    subs: deepShift(RAW.subscriptions || { subscriptions: [], hidden: 0, totals: {} }),
    subMarks: {},
    health: RAW.health,
    milestones: deepShift(RAW.milestones || null),
    goals: deepShift(RAW.goals || []),
    deposits: deepShift(RAW.goal_deposits || []),
    token: "stw_demo_" + Math.random().toString(36).slice(2, 14),
    nextId: 1000,
  };

  /* ---------- categorization (port of app/categorize.py) ---------- */
  const CATEGORIES = ["Income", "Paycheck", "Transfer", "Credit Card Payment", "Housing", "Utilities", "Groceries", "Restaurants",
    "Coffee", "Gas & Fuel", "Auto & Transport", "Shopping", "Entertainment", "Subscriptions", "Travel", "Health & Fitness",
    "Insurance", "Personal Care", "Education", "Kids", "Pets", "Gifts & Donations", "Fees & Charges", "Taxes", "Loan Payment",
    "Investments", "Business", "Other"];
  const NON_CASHFLOW = new Set(["Transfer", "Credit Card Payment", "Investments"]);
  const INCOME = new Set(["Income", "Paycheck"]);
  const KEYWORDS = [
    ["payroll|direct dep|salary|paycheck", "Paycheck"], ["interest paid|dividend", "Income"],
    ["(auto|car|student|personal) loan|loan payment|sallie mae|nelnet", "Loan Payment"],
    ["kroger|publix|aldi|whole foods|trader joe|safeway|heb\\b|wegmans|costco|sam'?s club|food lion", "Groceries"],
    ["starbucks|dunkin|peet'?s|dutch bros|coffee", "Coffee"],
    ["mcdonald|chick-fil-a|chipotle|taco bell|wendy|burger|pizza|doordash|uber eats|grubhub|restaurant|grill|cafe", "Restaurants"],
    ["shell|exxon|chevron|bp\\b|marathon|speedway|sunoco|wawa|racetrac|quiktrip|circle k", "Gas & Fuel"],
    ["uber|lyft|parking|toll|jiffy lube|autozone|dmv", "Auto & Transport"],
    ["netflix|spotify|hulu|disney\\+|youtube premium|apple\\.com/bill|icloud|amazon prime|max\\.com|paramount", "Subscriptions"],
    ["amazon|amzn|target|walmart|best buy|home depot|lowe'?s|ebay|etsy", "Shopping"],
    ["amc|regal|steam|playstation|xbox|ticketmaster|fandango", "Entertainment"],
    ["delta|united air|american air|southwest|airbnb|marriott|hilton|hotel|expedia", "Travel"],
    ["cvs|walgreens|pharmacy|dental|doctor|clinic|hospital|planet fitness|gym", "Health & Fitness"],
    ["geico|state farm|progressive|allstate|insurance", "Insurance"],
    ["electric|power|water|gas co|comcast|xfinity|at&t|verizon|t-mobile|spectrum|internet", "Utilities"],
    ["mortgage|rent\\b|apartments|hoa", "Housing"], ["irs|tax", "Taxes"], ["petsmart|petco|chewy|vet\\b", "Pets"],
    ["church|donation|charity|gofundme", "Gifts & Donations"], ["overdraft|atm fee|service charge|late fee", "Fees & Charges"],
    ["vanguard|fidelity|schwab|robinhood|e\\*trade", "Investments"],
    ["(credit card|card) payment|payment thank you|autopay", "Credit Card Payment"], ["transfer|zelle|venmo", "Transfer"],
  ].map(([p, c]) => [new RegExp(p, "i"), c]);

  function categorize(t) {
    const text = `${t.merchant || ""} ${t.name || ""}`.toLowerCase();
    for (const r of orderedRules()) if (r.category && ruleMatches(r, t)) return [r.category, "rule"];
    for (const [rx, c] of KEYWORDS) if (rx.test(text)) return [c, "keyword"];
    return [t.amount > 0 ? "Income" : "Other", "default"];
  }
  function recategorizeAll() {
    let n = 0;
    for (const t of S.tx) {
      let changed = false;
      if (t.business_source !== "user") {
        const r = orderedRules().find((x) => x.business_id && ruleMatches(x, t));
        const biz = r ? r.business_id : null;
        if (biz !== (t.business_id || null)) { t.business_id = biz; t.business_source = biz ? "rule" : null; changed = true; }
      }
      if (t.category_source !== "user") {
        const [c, s] = categorize(t);
        if (c !== t.category || s !== t.category_source) { t.category = c; t.category_source = s; changed = true; }
      }
      if (changed) n++;
    }
    return n;
  }

  /* ---------- balances ---------- */
  const isLiab = (t) => t === "credit" || t === "loan";
  const signed = (type, b) => (isLiab(type) ? -Math.abs(b || 0) : b || 0);
  const acct = (id) => S.accounts.find((a) => a.id === id);
  const visible = () => S.accounts.filter((a) => !a.hidden);
  const instOf = (a) => (a.item_id === "manual" ? "Added by you" : "Demo Bank");

  function valueOn(a, day) {
    const base = a.base_value || 0, rate = (a.annual_change || 0) / 100;
    if (!rate) return base;
    const years = diffDays(a.value_date || day, day) / 365.25;
    return r2(base * Math.pow(1 + rate, years));
  }
  function snapToday(a) {
    const s = S.snaps[a.id];
    const v = signed(a.type, a.balance);
    if (!s) { S.snaps[a.id] = { start: TODAY, v: [v] }; return; }
    const idx = diffDays(s.start, TODAY);
    while (s.v.length <= idx) s.v.push(s.v[s.v.length - 1]);
    s.v[idx] = v;
  }
  function balanceOn(id, day) {
    const s = S.snaps[id];
    if (!s) return null;
    const i = diffDays(s.start, day);
    if (i < 0) return null;
    return s.v[Math.min(i, s.v.length - 1)];
  }
  function daily(days) {
    const start = addDays(TODAY, -(days - 1));
    const dates = Array.from({ length: days }, (_, i) => addDays(start, i));
    const series = {};
    for (const a of visible()) series[a.id] = dates.map((d) => balanceOn(a.id, d));
    return { dates, series };
  }

  /* ---------- reports (ports of app/reports.py, budgets.py, investments.py) ---------- */
  function summary() {
    const v = visible();
    const assets = v.filter((a) => !isLiab(a.type)).reduce((s, a) => s + signed(a.type, a.balance), 0);
    const liab = -v.filter((a) => isLiab(a.type)).reduce((s, a) => s + signed(a.type, a.balance), 0);
    const { series } = daily(31);
    const vals = Object.values(series).map((x) => x[0]).filter((x) => x !== null);
    const nw = assets - liab;
    const tot = (types) => { const rows = v.filter((a) => types.includes(a.type)); return [r2(rows.reduce((s, a) => s + signed(a.type, a.balance), 0)), rows.length]; };
    const [cash, cashN] = tot(["depository", "cash"]), [inv, invN] = tot(["investment", "brokerage"]);
    const [cards, cardsN] = tot(["credit"]), [loans, loansN] = tot(["loan"]);
    return { net_worth: r2(nw), assets: r2(assets), liabilities: r2(liab), change_30d: vals.length ? r2(nw - vals.reduce((a, b) => a + b, 0)) : null, account_count: v.length,
      cash, cash_accounts: cashN, investments: inv, investment_accounts: invN, debt: r2(liab),
      credit_cards: r2(-cards), credit_card_accounts: cardsN, loans: r2(-loans), loan_accounts: loansN };
  }
  function networth(days) {
    const { dates, series } = daily(days);
    const out = { dates, net_worth: [], assets: [], liabilities: [] };
    dates.forEach((_, i) => {
      let a = 0, l = 0;
      for (const s of Object.values(series)) { const x = s[i]; if (x === null) continue; if (x > 0) a += x; else l += x; }
      out.assets.push(r2(a)); out.liabilities.push(r2(-l)); out.net_worth.push(r2(a + l));
    });
    return out;
  }
  const visibleTx = () => { const ids = new Set(visible().map((a) => a.id)); return S.tx.filter((t) => ids.has(t.account_id)); };

  function bucket(day, g) {
    const d = toD(day), y = d.getUTCFullYear(), m = d.getUTCMonth();
    if (g === "day") return [day, `${MON[m]} ${d.getUTCDate()}`];
    if (g === "week") { const mon = addDays(day, -((d.getUTCDay() + 6) % 7)); const md = toD(mon); return [mon, `Wk of ${MON[md.getUTCMonth()]} ${md.getUTCDate()}`]; }
    if (g === "month") return [day.slice(0, 7), `${MON[m]} ${String(y).slice(2)}`];
    if (g === "quarter") { const q = Math.floor(m / 3) + 1; return [`${y}-Q${q}`, `Q${q} ${y}`]; }
    return [String(y), String(y)];
  }
  function autoGroup(s, e) {
    const n = diffDays(s, e) + 1;
    return n <= 31 ? "day" : n <= 120 ? "week" : n <= 750 ? "month" : n <= 1830 ? "quarter" : "year";
  }
  const firstTx = () => S.tx.reduce((m, t) => (t.date < m ? t.date : m), TODAY);

  function cashflow(p) {
    const range = p.get("range") || "1y";
    let s, e = TODAY;
    const spans = { today: 0, "7d": 6, "30d": 29, "90d": 89 };
    if (range === "custom") {
      s = p.get("start"); e = p.get("end") || TODAY;
      if (!/^\d{4}-\d{2}-\d{2}$/.test(s || "") || !/^\d{4}-\d{2}-\d{2}$/.test(e)) throw { status: 400, message: "Dates must look like 2026-01-31" };
    } else if (range === "all") s = firstTx();
    else if (range === "mtd") s = TODAY.slice(0, 8) + "01";
    else if (["1y", "2y", "5y"].includes(range)) {
      const months = { "1y": 12, "2y": 24, "5y": 60 }[range];
      const d = toD(TODAY); const t = d.getUTCFullYear() * 12 + d.getUTCMonth() - (months - 1);
      s = `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, "0")}-01`;
    } else s = addDays(TODAY, -(spans[range] ?? 29));
    if (range !== "custom") { const f = firstTx(); if (s < f) s = f < e ? f : e; }
    if (s > e) [s, e] = [e, s];
    const g = ["day", "week", "month", "quarter", "year"].includes(p.get("group")) ? p.get("group") : autoGroup(s, e);
    const buckets = new Map();
    for (let d = s; d <= e; d = addDays(d, 1)) { const [k, l] = bucket(d, g); if (!buckets.has(k)) buckets.set(k, { key: k, label: l, income: 0, spending: 0 }); }
    for (const t of visibleTx()) {
      if (t.date < s || t.date > e || NON_CASHFLOW.has(t.category)) continue;
      const b = buckets.get(bucket(t.date, g)[0]);
      if (INCOME.has(t.category)) b.income += t.amount; else b.spending -= t.amount;
    }
    const rows = [...buckets.values()].sort((a, b) => (a.key < b.key ? -1 : 1)).map((b) => ({
      ...b, income: r2(b.income), spending: r2(b.spending), savings: r2(b.income - b.spending),
      savings_rate: b.income > 0 ? Math.round(((b.income - b.spending) / b.income) * 1000) / 10 : null,
    }));
    const ti = rows.reduce((a, r) => a + r.income, 0), ts = rows.reduce((a, r) => a + r.spending, 0);
    return { start: s, end: e, group: g, rows, totals: { income: r2(ti), spending: r2(ts), savings: r2(ti - ts), savings_rate: ti > 0 ? Math.round(((ti - ts) / ti) * 1000) / 10 : null } };
  }

  function spentByCategory(s, e) {
    const out = {};
    for (const t of txLines(visibleTx())) {
      if (t.date < s || t.date > e || NON_CASHFLOW.has(t.category) || INCOME.has(t.category)) continue;
      if (t.business_id && personalOnly()) continue;
      out[t.category] = (out[t.category] || 0) - t.amount;
    }
    return out;
  }
  const monthEnd = (m) => { const [y, mo] = m.split("-").map(Number); return iso(new Date(Date.UTC(y, mo, 0))); };

  function spending(month) {
    const counts = {};
    visibleTx().forEach((t) => { if (t.date.startsWith(month)) counts[t.category] = (counts[t.category] || 0) + 1; });
    const spent = spentByCategory(month + "-01", monthEnd(month));
    return { month, categories: Object.entries(spent).filter(([, v]) => v > 0).map(([c, v]) => ({ category: c, total: r2(v), count: counts[c] })).sort((a, b) => b.total - a.total) };
  }

  function allocation(days, includeProperty) {
    const excl = new Set(["credit", "loan", ...(includeProperty ? [] : ["property"])]);
    const accts = visible().filter((a) => !excl.has(a.type));
    const { dates, series } = daily(days);
    const hist = {};
    accts.forEach((a) => (hist[a.id] = []));
    dates.forEach((_, i) => {
      const tot = accts.reduce((s, a) => s + Math.max(series[a.id][i] || 0, 0), 0);
      accts.forEach((a) => hist[a.id].push(tot ? r2((Math.max(series[a.id][i] || 0, 0) / tot) * 100) : 0));
    });
    const total = accts.reduce((s, a) => s + Math.max(a.balance || 0, 0), 0);
    let today = accts.map((a) => ({ account_id: a.id, name: a.name, institution: instOf(a), type: a.type, subtype: a.subtype, balance: a.balance,
      percent: total ? r2((Math.max(a.balance || 0, 0) / total) * 100) : 0 })).sort((a, b) => b.percent - a.percent);
    let ser = accts.map((a) => ({ account_id: a.id, name: a.name, percent: hist[a.id] }));
    if (accts.length > 8) {
      const keep = new Set([...accts].sort((a, b) => (b.balance || 0) - (a.balance || 0)).slice(0, 7).map((a) => a.id));
      const rest = accts.filter((a) => !keep.has(a.id));
      ser = ser.filter((x) => keep.has(x.account_id));
      ser.push({ account_id: "__other__", name: "Other", percent: dates.map((_, i) => r2(rest.reduce((s, a) => s + hist[a.id][i], 0))) });
      const op = r2(today.filter((x) => !keep.has(x.account_id)).reduce((s, x) => s + x.percent, 0));
      today = today.filter((x) => keep.has(x.account_id));
      today.push({ account_id: "__other__", name: "Other accounts", institution: "", type: "other", subtype: null, balance: r2((total * op) / 100), percent: op });
    }
    return { today, total: r2(total), dates, series: ser };
  }

  function budgetsReport(month) {
    const s = month + "-01", e = monthEnd(month);
    const days = diffDays(s, e) + 1;
    const elapsed = TODAY > e ? 1 : TODAY < s ? 0 : (Number(TODAY.slice(8)) / days);
    const spent = spentByCategory(s, e);
    const rows = Object.entries(S.budgets).map(([c, amt]) => {
      const sp = r2(spent[c] || 0);
      return { category: c, budget: amt, spent: sp, remaining: r2(amt - sp), percent: amt ? Math.round((sp / amt) * 1000) / 10 : null,
        status: sp > amt ? "over" : sp >= amt * 0.9 ? "close" : "ok" };
    }).sort((a, b) => (b.percent || 0) - (a.percent || 0));
    const unb = Object.entries(spent).filter(([c, v]) => !(c in S.budgets) && v > 0.005).map(([c, v]) => ({ category: c, spent: r2(v) })).sort((a, b) => b.spent - a.spent);
    const tb = Object.values(S.budgets).reduce((a, b) => a + b, 0), tsp = rows.reduce((a, r) => a + r.spent, 0);
    return { month, elapsed: Math.round(elapsed * 1000) / 1000, rows, unbudgeted: unb,
      totals: { budget: r2(tb), spent: r2(tsp), remaining: r2(tb - tsp), unbudgeted: r2(unb.reduce((a, r) => a + r.spent, 0)) } };
  }
  function fillBudgets(months) {
    const first = TODAY.slice(0, 8) + "01";
    const end = addDays(first, -1);
    const d = toD(first); const t = d.getUTCFullYear() * 12 + d.getUTCMonth() - months;
    const start = `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, "0")}-01`;
    let n = 0;
    for (const [c, v] of Object.entries(spentByCategory(start, end))) {
      if (v / months < 5 || c in S.budgets) continue;
      S.budgets[c] = Math.ceil(v / months / 10) * 10; n++;
    }
    return n;
  }

  const TYPE_LABELS = { equity: "Stocks", etf: "ETFs", "mutual fund": "Mutual funds", "fixed income": "Bonds", cash: "Cash", cryptocurrency: "Crypto", derivative: "Options", other: "Other" };
  function holdingsRows() {
    const vis = new Set(visible().map((a) => a.id));
    return S.holdings.filter((h) => vis.has(h.account_id)).map((h) => {
      const s = S.securities.find((x) => x.id === h.security_id) || {};
      return { ...h, name: s.name, ticker: s.ticker, type: s.type, price_as_of: s.price_as_of, account_name: acct(h.account_id).name };
    }).sort((a, b) => b.value - a.value);
  }
  function investments(days) {
    const accts = visible().filter((a) => a.type === "investment").sort((a, b) => b.balance - a.balance).map((a) => ({ ...a, institution: instOf(a) }));
    const hs = holdingsRows();
    const total = accts.reduce((s, a) => s + (a.balance || 0), 0);
    const held = hs.reduce((s, h) => s + (h.value || 0), 0);
    const wb = hs.filter((h) => h.cost_basis);
    const basis = wb.reduce((s, h) => s + h.cost_basis, 0), bv = wb.reduce((s, h) => s + h.value, 0);
    hs.forEach((h) => {
      h.gain = h.cost_basis ? r2(h.value - h.cost_basis) : null;
      h.gain_pct = h.cost_basis ? Math.round((h.gain / h.cost_basis) * 1000) / 10 : null;
      h.weight = held ? r2((h.value / held) * 100) : 0;
    });
    const byType = {};
    hs.forEach((h) => { const l = TYPE_LABELS[h.type || "other"] || "Other"; byType[l] = (byType[l] || 0) + h.value; });
    if (total - held > 1) byType["Not broken down"] = total - held;
    const { dates, series } = daily(days);
    const history = dates.map((_, i) => r2(accts.reduce((s, a) => s + (series[a.id]?.[i] || 0), 0)));
    const first = history.find((v) => v) ?? null;
    return {
      total: r2(total), change: first !== null ? r2(history[history.length - 1] - first) : null,
      change_pct: first ? r2(((history[history.length - 1] - first) / first) * 100) : null,
      cost_basis: wb.length ? r2(basis) : null, unrealized_gain: wb.length ? r2(bv - basis) : null,
      unrealized_pct: basis ? r2(((bv - basis) / basis) * 100) : null,
      accounts: accts, holdings: hs,
      by_type: Object.entries(byType).map(([type, value]) => ({ type, value: r2(value), percent: total ? Math.round((value / total) * 1000) / 10 : 0 })).sort((a, b) => b.value - a.value),
      history: { dates, values: history },
    };
  }
  function rollUp() {
    for (const a of S.accounts.filter((x) => x.manual && x.type === "investment")) {
      a.balance = r2(S.holdings.filter((h) => h.account_id === a.id).reduce((s, h) => s + h.value, 0));
      snapToday(a);
    }
  }

  /* ---------- bills (port of app/bills.py) ---------- */
  const FREQ = { weekly: ["days", 7], biweekly: ["days", 14], monthly: ["months", 1], quarterly: ["months", 3], semiannual: ["months", 6], yearly: ["months", 12] };
  const PER_MONTH = { weekly: 52 / 12, biweekly: 26 / 12, monthly: 1, quarterly: 1 / 3, semiannual: 1 / 6, yearly: 1 / 12 };
  const NOT_BILLS = new Set(["Groceries", "Restaurants", "Coffee", "Gas & Fuel", "Shopping", "Entertainment", "Travel", "Transfer", "Investments", "Income", "Paycheck"]);
  const GRACE = 10;
  const addMonths = (s, n, day) => {
    const d = toD(s); const t = d.getUTCFullYear() * 12 + d.getUTCMonth() + n;
    const y = Math.floor(t / 12), m = t % 12, last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
    return iso(new Date(Date.UTC(y, m, Math.min(day, last))));
  };
  function occ(b, around) {
    const [unit, step] = FREQ[b.frequency] || FREQ.monthly;
    if (unit === "days") { const k = Math.floor(diffDays(b.due_date, around) / step); const prev = addDays(b.due_date, k * step); return [prev, addDays(prev, step)]; }
    const day = Number(b.due_date.slice(8)), a = toD(b.due_date), r = toD(around);
    let k = Math.floor(((r.getUTCFullYear() - a.getUTCFullYear()) * 12 + r.getUTCMonth() - a.getUTCMonth()) / step);
    let prev = addMonths(b.due_date, k * step, day);
    while (prev > around) { k--; prev = addMonths(b.due_date, k * step, day); }
    return [prev, addMonths(b.due_date, (k + 1) * step, day)];
  }
  const linkedIds = () => new Set(S.billPays.filter((p) => p.transaction_id).map((p) => p.transaction_id));
  function billStatus(b) {
    let [prev, nxt] = occ(b, TODAY);
    const linked = linkedIds();
    const auto = (b.match ? S.tx.filter((t) => t.amount < 0 && t.date >= addDays(TODAY, -400) && t.name.toLowerCase().includes(b.match) && !linked.has(t.id)) : [])
      .map((t) => ({ date: t.date, amount: r2(-t.amount), account: acct(t.account_id).name, source: "auto", payment_id: null, note: null }));
    const byDue = {};
    S.billPays.filter((p) => p.bill_id === b.id).forEach((p) => {
      const t = p.transaction_id && S.tx.find((x) => x.id === p.transaction_id);
      byDue[p.due] = { date: p.date, amount: p.amount, account: t ? acct(t.account_id).name : p.method[0].toUpperCase() + p.method.slice(1),
        source: p.method, payment_id: p.id, note: p.note };
    });
    const pays = [...auto, ...Object.values(byDue)].sort((x, y) => (x.date < y.date ? 1 : -1));
    let paidNow = byDue[prev] || auto.find((p) => p.date >= addDays(prev, -GRACE)) || null;
    const paidNext = byDue[nxt] || auto.find((p) => p.date >= addDays(nxt, -GRACE)) || null;
    const dn = diffDays(TODAY, nxt);
    let state, due;
    if (paidNext) { state = "paid"; due = nxt; paidNow = paidNext; nxt = occ(b, nxt)[1]; }
    else if (paidNow) { if (dn > GRACE) { state = "paid"; due = prev; } else { state = "due_soon"; due = nxt; paidNow = null; } }
    else if (prev === TODAY) { state = "due_today"; due = prev; }
    else if (diffDays(prev, TODAY) <= 31 && b.due_date <= prev) { state = b.autopay ? "autopay_pending" : "overdue"; due = prev; }
    else { state = dn <= 7 ? "due_soon" : "upcoming"; due = nxt; }
    const last = pays[0];
    return { state, due, next_due: nxt, days: diffDays(TODAY, due),
      paid_on: state === "paid" && paidNow ? paidNow.date : null, paid_amount: state === "paid" && paidNow ? paidNow.amount : null,
      paid_by: state === "paid" && paidNow ? paidNow.source : null, paid_payment_id: state === "paid" && paidNow ? paidNow.payment_id : null,
      last_paid: last ? last.date : null, last_amount: last ? last.amount : null,
      history: pays.slice(0, 12) };
  }
  function billsReport() {
    const order = { overdue: 0, due_today: 1, due_soon: 2, autopay_pending: 3, upcoming: 4, paid: 5 };
    const out = S.bills.map((b) => {
      const s = billStatus(b); const typical = b.amount ?? s.last_amount;
      return { ...b, account_name: b.account_id ? acct(b.account_id)?.name : null, ...s, typical, monthly: r2((typical || 0) * (PER_MONTH[b.frequency] || 1)) };
    }).sort((a, b) => order[a.state] - order[b.state] || ((a.state === "paid" ? a.next_due : a.due) < (b.state === "paid" ? b.next_due : b.due) ? -1 : 1));
    const month = TODAY.slice(0, 7);
    const next30 = out.filter((b) => (b.state !== "paid" && b.days <= 30) || (b.state === "paid" && diffDays(TODAY, b.next_due) <= 30));
    return { bills: out, totals: { monthly: r2(out.reduce((a, b) => a + b.monthly, 0)), due_30: r2(next30.reduce((a, b) => a + (b.typical || 0), 0)),
      overdue: out.filter((b) => b.state === "overdue").length,
      paid_this_month: r2(out.reduce((a, b) => a + b.history.filter((h) => h.date.startsWith(month)).reduce((x, h) => x + (h.amount || 0), 0), 0)) } };
  }
  const mkey = (name) => name.toLowerCase().split(/[\s*#/]+/).filter((w) => w && !/\d/.test(w)).slice(0, 3).join(" ") || name.toLowerCase();
  function billSuggestions() {
    const first = TODAY.slice(0, 8) + "01";
    const since = addMonths(first, -6, 1);
    const groups = {};
    S.tx.filter((t) => t.amount < 0 && t.date >= since && !NOT_BILLS.has(t.category)).forEach((t) => (groups[mkey(t.name)] ||= []).push(t));
    const existing = S.bills.map((b) => b.match).filter(Boolean);
    const out = [];
    for (const [key, txs] of Object.entries(groups)) {
      if (existing.some((e) => e.includes(key) || key.includes(e))) continue;
      const months = new Set(txs.map((t) => t.date.slice(0, 7)));
      if (months.size < 3 || txs.length > months.size * 1.5) continue;
      const amts = txs.map((t) => -t.amount), mean = amts.reduce((a, b) => a + b, 0) / amts.length;
      const sd = Math.sqrt(amts.reduce((a, b) => a + (b - mean) ** 2, 0) / amts.length);
      if (mean <= 0 || (amts.length > 1 && sd / mean > 0.35)) continue;
      txs.sort((a, b) => (a.date < b.date ? -1 : 1));
      const last = txs[txs.length - 1];
      const days = txs.map((t) => Number(t.date.slice(8))).sort((a, b) => a - b), day = days[Math.floor(days.length / 2)];
      let nd = addMonths(first, 0, day); if (nd <= TODAY) nd = addMonths(first, 1, day);
      out.push({ name: last.name.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase()).slice(0, 60), match: key, category: last.category, amount: r2(-last.amount),
        varies: new Set(amts.map(Math.round)).size > 1, frequency: "monthly", due_date: nd, account_id: last.account_id, seen_months: months.size });
    }
    return out.sort((a, b) => b.amount - a.amount);
  }
  function billValues(body, partial) {
    const v = {};
    if (!partial || "name" in body) { const n = String(body.name || "").trim(); if (!n) fail(400, "Give the bill a name"); v.name = n.slice(0, 80); }
    if ("category" in body) v.category = body.category || null;
    if ("amount" in body) v.amount = body.amount === "" || body.amount === null ? null : r2(Number(body.amount));
    if (!partial || "frequency" in body) { v.frequency = body.frequency || "monthly"; if (!FREQ[v.frequency]) fail(400, "Pick how often it's due"); }
    if (!partial || "due_date" in body) { if (!/^\d{4}-\d{2}-\d{2}$/.test(body.due_date || "")) fail(400, "Pick the next (or any) due date"); v.due_date = body.due_date; }
    if ("pay_url" in body) {
      let u = String(body.pay_url || "").trim();
      if (u) { if (!/^https?:\/\//i.test(u)) u = "https://" + u; if (!/^https?:\/\/[^\s\/$.?#][^\s"'<>`]*$/i.test(u) || !u.split("/")[2].includes(".")) fail(400, "That website doesn't look right. Use something like https://www.xfinity.com"); }
      v.pay_url = u || null;
    }
    if ("autopay" in body) v.autopay = body.autopay ? 1 : 0;
    if ("account_id" in body) v.account_id = body.account_id || null;
    if ("match" in body) v.match = String(body.match || "").trim().toLowerCase().slice(0, 60) || null;
    if ("notes" in body) v.notes = String(body.notes || "").trim().slice(0, 500) || null;
    return v;
  }
  function billCandidates(b, due, q) {
    const linked = linkedIds();
    let rows = S.tx.filter((t) => t.amount < 0 && !linked.has(t.id));
    if (q) {
      rows = rows.filter((t) => t.name.toLowerCase().includes(q.toLowerCase())).sort((x, y) => (x.date < y.date ? 1 : -1)).slice(0, 40);
    } else {
      const words = (b.name + " " + (b.match || "")).toLowerCase().split(/\W+/).filter((w) => w.length > 2);
      const score = (t) => -Math.abs(diffDays(due, t.date)) / 10 - (b.amount ? Math.min(Math.abs(-t.amount - b.amount) / Math.max(b.amount, 1) * 10, 10) : 0)
        + 6 * words.filter((w) => t.name.toLowerCase().includes(w)).length - (NOT_BILLS.has(t.category) ? 5 : 0);
      rows = rows.filter((t) => Math.abs(diffDays(due, t.date)) <= 35 && !["Transfer", "Investments"].includes(t.category))
        .map((t) => [score(t), t]).sort((x, y) => y[0] - x[0]).slice(0, 25).map((x) => x[1]);
    }
    return rows.map((t) => ({ id: t.id, date: t.date, name: t.name, amount: r2(-t.amount), category: t.category, account: acct(t.account_id).name }));
  }
  function markPaid(b, body) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(body.due || "")) fail(400, "Which due date is this payment for?");
    const note = String(body.note || "").trim().slice(0, 200) || null;
    let rec;
    if (body.transaction_id) {
      const t = S.tx.find((x) => x.id === body.transaction_id) || fail(400, "That transaction isn't there any more");
      rec = { date: t.date, amount: r2(-t.amount), transaction_id: t.id, method: "transaction" };
      if (b.category) { t.category = b.category; t.category_source = "user"; }
    } else {
      if (!["cash", "check", "money order", "other"].includes(body.method || "cash")) fail(400, "Pick how you paid");
      if (!/^\d{4}-\d{2}-\d{2}$/.test(body.date || "")) fail(400, "Pick the date you paid");
      const amt = body.amount === "" || body.amount == null ? null : r2(Number(body.amount));
      if (amt !== null && amt < 0) fail(400, "Enter the amount you paid");
      rec = { date: body.date, amount: amt, transaction_id: null, method: body.method || "cash" };
    }
    S.billPays = S.billPays.filter((p) => !(p.bill_id === b.id && p.due === body.due));
    const p = { id: S.nextId++, bill_id: b.id, due: body.due, note, ...rec };
    S.billPays.push(p);
    return { id: p.id };
  }
  function billRule(b) {
    if (!b.match || !b.category) return;
    const r = S.rules.find((x) => x.pattern === b.match);
    if (r) r.category = b.category; else S.rules.push({ id: S.nextId++, pattern: b.match, category: b.category });
    recategorizeAll();
  }

  /* ---------- receipts (port of app/receipts.py; the demo can't read files, so you type the details) ---------- */
  const TIP_CATS = new Set(["Restaurants", "Coffee"]);
  const takenBy = (rid) => new Set(S.receipts.filter((r) => r.transaction_id && r.id !== rid).map((r) => r.transaction_id));
  const txOut = (t, why) => ({ id: t.id, date: t.date, name: t.name, amount: r2(-t.amount), category: t.category, account: acct(t.account_id).name, why });
  function rcCandidates(r, q, limit = 20) {
    const taken = takenBy(r.id);
    let rows = S.tx.filter((t) => t.amount < 0 && !taken.has(t.id));
    if (q) return rows.filter((t) => t.name.toLowerCase().includes(q.toLowerCase())).sort((a, b) => (a.date < b.date ? 1 : -1)).slice(0, 40).map((t) => txOut(t, null));
    if (!r.date && r.total == null) return rows.sort((a, b) => (a.date < b.date ? 1 : -1)).slice(0, limit).map((t) => txOut(t, null));
    const around = r.date || TODAY, [before, after] = r.date ? [2, 7] : [60, 0];
    const words = (r.merchant || "").toLowerCase().split(/\W+/).filter((w) => w.length > 2);
    const out = [];
    rows.filter((t) => t.date >= addDays(around, -before) && t.date <= addDays(around, after) && !["Transfer", "Investments", "Credit Card Payment"].includes(t.category))
      .forEach((t) => {
        let s = 0, why = null; const paid = -t.amount;
        if (r.total != null) {
          const diff = paid - r.total;
          if (Math.abs(diff) < 0.01) { s += 20; why = "exact amount"; }
          else if (TIP_CATS.has(t.category) && diff > 0 && diff <= r.total * 0.3) { s += 12; why = `amount plus ${Math.round(diff / r.total * 100)}% tip`; }
          else s -= Math.min(Math.abs(diff) / Math.max(r.total, 1) * 20, 25);
        }
        if (r.date) s -= Math.abs(diffDays(around, t.date)) * 1.5;
        if (words.some((w) => t.name.toLowerCase().includes(w))) { s += 8; why = why ? why + ", same store" : "same store"; }
        if (why || r.total == null) out.push([s, t, why]);
      });
    return out.sort((a, b) => b[0] - a[0]).slice(0, limit).map(([, t, why]) => txOut(t, why));
  }
  function rcDetail(r) {
    const t = r.transaction_id && S.tx.find((x) => x.id === r.transaction_id);
    const d = { ...r, tx_date: t?.date ?? null, tx_name: t?.name ?? null, tx_amount: t ? r2(-t.amount) : null, tx_category: t?.category ?? null, tx_account: t ? acct(t.account_id).name : null };
    if (!r.transaction_id && r.matched_by !== "none") d.suggestions = rcCandidates(r, "", 3);
    return d;
  }
  function rcUpload(form) {
    const files = form.getAll("files").slice(0, 20), txId = form.get("transaction_id") || null;
    const added = [], errors = [];
    files.forEach((f) => {
      if (!/^image\/|^application\/pdf$/.test(f.type)) { errors.push(`${f.name} isn't a photo or PDF`); return; }
      if (f.size > 15 * 1024 * 1024) { errors.push(`${f.name} is over 15 MB`); return; }
      const r = { id: S.nextId++, original_name: f.name, content_type: f.type, file_url: URL.createObjectURL(f), uploaded: TODAY,
        merchant: null, date: null, total: null, note: null, transaction_id: txId, matched_by: txId ? "you" : null };
      S.receipts.push(r); added.push(rcDetail(r));
    });
    return { added, errors };
  }
  function rcUpdate(r, b) {
    if ("merchant" in b) r.merchant = String(b.merchant || "").trim().slice(0, 60) || null;
    if ("date" in b) { if (b.date && !/^\d{4}-\d{2}-\d{2}$/.test(b.date)) fail(400, "That date doesn't look right"); r.date = b.date || null; }
    if ("total" in b) r.total = b.total === "" || b.total == null ? null : r2(Number(b.total));
    if ("note" in b) r.note = String(b.note || "").trim().slice(0, 500) || null;
    if ("transaction_id" in b) { r.transaction_id = b.transaction_id || null; r.matched_by = r.transaction_id ? "you" : null; }
    if (b.no_match) { r.transaction_id = null; r.matched_by = "none"; }
    return rcDetail(r);
  }

  /* ---------- goals (port of app/goals.py) ---------- */
  const snapOn = (id, day) => { const s = S.snaps[id]; if (!s) return null; const i = diffDays(s.start, day); return i < 0 ? null : s.v[Math.min(i, s.v.length - 1)]; };
  function goalStatus(g) {
    let current, pace = null, source, deps = [];
    if (g.account_id) {
      const a = acct(g.account_id);
      current = a ? signed(a.type, a.balance) : 0;
      const before = a ? snapOn(a.id, addDays(TODAY, -90)) : null;
      pace = before !== null ? (current - before) / (90 / 30.44) : null;
      source = a ? a.name : "account removed";
    } else {
      deps = S.deposits.filter((d) => d.goal_id === g.id).sort((a, b) => (a.date === b.date ? b.id - a.id : a.date < b.date ? 1 : -1));
      current = deps.reduce((s, d) => s + d.amount, 0);
      pace = deps.length ? deps.filter((d) => d.date >= addDays(TODAY, -90)).reduce((s, d) => s + d.amount, 0) / (90 / 30.44) : null;
      source = "deposits you record";
    }
    current = r2(current);
    const remaining = r2(Math.max(g.target - current, 0)), pct = Math.round(Math.min(current / g.target * 100, 100) * 10) / 10;
    let need = null, monthsLeft = null, eta = null;
    if (g.target_date) { monthsLeft = Math.round(Math.max(diffDays(TODAY, g.target_date) / 30.44, 0) * 10) / 10; need = monthsLeft >= 0.5 ? r2(remaining / monthsLeft) : remaining; }
    if (pace > 0 && remaining > 0) eta = addDays(TODAY, Math.round(remaining / pace * 30.44));
    const state = remaining <= 0 ? "done" : !g.target_date ? "no_date" : need !== null && pace !== null && pace >= need * 0.95 ? "on_track" : "behind";
    if (state === "done" && !g.reached) g.reached = TODAY;
    if (state !== "done") g.reached = null;
    return { ...g, current, remaining, percent: pct, per_month_needed: need, months_left: monthsLeft, pace: pace === null ? null : r2(pace), eta, state, source, deposits: deps.slice(0, 20) };
  }
  function goalsReport() {
    const goals = S.goals.map(goalStatus).sort((a, b) => ((a.target_date || "9999") < (b.target_date || "9999") ? -1 : (a.target_date || "9999") > (b.target_date || "9999") ? 1 : a.id - b.id));
    return { goals, newly_reached: [], totals: { saved: r2(goals.reduce((s, g) => s + Math.min(g.current, g.target), 0)), target: r2(goals.reduce((s, g) => s + g.target, 0)),
      monthly_needed: r2(goals.filter((g) => g.state !== "done").reduce((s, g) => s + (g.per_month_needed || 0), 0)) } };
  }
  function goalValues(b, partial) {
    const v = {};
    if (!partial || "name" in b) { const n = String(b.name || "").trim(); if (!n) fail(400, "Give the goal a name"); v.name = n.slice(0, 80); }
    if (!partial || "target" in b) { const t = r2(Number(b.target)); if (!(t > 0)) fail(400, "Enter the amount you want to reach"); v.target = t; }
    if ("target_date" in b) v.target_date = b.target_date || null;
    if ("account_id" in b) v.account_id = b.account_id || null;
    if ("notes" in b) v.notes = String(b.notes || "").trim().slice(0, 300) || null;
    return v;
  }

  /* ---------- subscriptions: the server's list, with your marks applied ---------- */
  function subsReport() {
    const all = S.subs.subscriptions.map((s) => {
      const m = S.subMarks[s.key];
      if (!m) return s;
      if (m === "clear") return { ...s, status: s.orig_status || s.status };
      return { ...s, orig_status: s.orig_status || s.status, status: m, next_date: m === "keep" ? s.next_date : null };
    });
    const shown = all.filter((s) => s.status !== "ignore");
    const live = shown.filter((s) => ["active", "keep", "charged_after_cancel"].includes(s.status));
    const order = { charged_after_cancel: 0, active: 1, keep: 1, stopped: 2, cancelled: 3 };
    shown.sort((a, b) => (order[a.status] ?? 4) - (order[b.status] ?? 4) || b.yearly - a.yearly);
    return { subscriptions: shown, hidden: (S.subs.hidden || 0) + all.length - shown.length,
      totals: { monthly: r2(live.reduce((s, x) => s + x.monthly, 0)), yearly: r2(live.reduce((s, x) => s + x.yearly, 0)), count: live.length,
        increases: live.filter((x) => x.change && x.change.to > x.change.from).length } };
  }

  /* ---------- settings ---------- */
  function settingsUpdate(b) {
    const s = S.settings;
    if (b.features) Object.assign(s.features, b.features);
    if (b.alerts) Object.assign(s.alerts, b.alerts);
    if ("business_separate" in b) s.business_separate = !!b.business_separate;
    if ("forecast_floor" in b) { const n = r2(Number(b.forecast_floor)); if (!(n >= 0)) fail(400, "Enter a dollar amount"); s.forecast_floor = n; }
    for (const k of ["low_balance", "large_tx"]) if (k in b) { const n = r2(Number(b[k])); if (!(n >= 0)) fail(400, "Enter a dollar amount"); s[k] = n; }
    if ("ntfy_url" in b) { const u = String(b.ntfy_url || "").trim(); if (u && !/^https:\/\/[^\s\/]+\/[^\s\/]+/.test(u)) fail(400, "Include the topic, e.g. https://ntfy.sh/your-topic"); s.ntfy_url = u; }
    if ("email_to" in b) { const e = String(b.email_to || "").trim(); if (e && !/^[^\s@]+@[^\s@]+$/.test(e)) fail(400, "That email address doesn't look right"); s.email_to = e; }
    if ("digest_day" in b) { const n = Math.round(Number(b.digest_day)); if (!(n >= 1 && n <= 28)) fail(400, "Pick a day from 1 to 28"); s.digest_day = n; }
    if ("digest_to" in b) { const e = String(b.digest_to || "").trim(); if (e && !/^[^\s@]+@[^\s@]+$/.test(e)) fail(400, "That email address doesn't look right"); s.digest_to = e; }
    if ("assistant_model" in b) s.assistant_model = String(b.assistant_model);
    if ("milestones" in b) {
      const vals = [...new Set(String(b.milestones).replace(/\$/g, "").split(",").map((x) => x.trim()).filter(Boolean).map((x) => Math.round(Number(x.replace(/_/g, "")))))].sort((a, c) => a - c);
      if (vals.some((x) => !(x > 0))) fail(400, "List milestones as dollar amounts separated by commas");
      s.milestones = vals;
    }
    return s;
  }
  function milestonesNow() {
    const m = S.milestones;
    if (!m) return m;
    const reached = [], cur = m.current;
    let next = null;
    S.settings.milestones.forEach((t) => {
      const old = m.reached.find((r) => r.amount === t);
      if (cur >= t) reached.push(old || { amount: t, date: TODAY, before_history: false }); else if (next === null) next = t;
    });
    const since = reached.length ? reached[reached.length - 1].amount : 0;
    return { ...m, reached, next, since, progress: next ? Math.round(Math.max(Math.min((cur - since) / (next - since) * 100, 100), 0) * 10) / 10 : null, eta: next === m.next ? m.eta : null };
  }

  /* ---------- new features: business, splits, rules v2, forecast, debts, taxes, credit ---------- */
  S.businesses = (RAW.businesses || []).map((b) => ({ ...b }));
  S.splits = {};
  (RAW.splits || []).forEach((s) => (S.splits[s.transaction_id] ||= []).push({ ...s }));
  S.fcItems = deepShift(RAW.forecast_items || []);
  S.debts = (RAW.debts || []).map((d) => ({ ...d }));
  S.credit = deepShift(RAW.credit || null);
  const bizName = (id) => (S.businesses.find((b) => b.id === Number(id)) || {}).name || null;
  const splitsOf = (t) => (S.splits[t.id] || []).map((s) => ({ ...s, business: bizName(s.business_id) }));

  // One row per transaction, or per split piece (the server's tx_lines view)
  function txLines(list) {
    const out = [];
    for (const t of list) {
      const sp = S.splits[t.id];
      if (sp && sp.length) sp.forEach((s) => out.push({ ...t, amount: s.amount, category: s.category, business_id: s.business_id || null }));
      else out.push(t);
    }
    return out;
  }
  const personalOnly = () => S.settings.business_separate !== false && S.settings.features?.business !== false;

  function ruleMatches(r, t) {
    const p = (r.pattern || "").trim().toLowerCase();
    const name = (t.name || "").toLowerCase(), merch = (t.merchant || "").toLowerCase(), shown = (merch || name).trim();
    if (p) {
      const mt = r.match_type || "contains";
      if (mt === "contains" && !`${merch} ${name}`.includes(p)) return false;
      if (mt === "starts" && !(shown.startsWith(p) || name.startsWith(p))) return false;
      if (mt === "exact" && p !== shown && p !== name.trim()) return false;
      if (mt === "regex") { try { if (!new RegExp(r.pattern, "i").test(`${merch} ${name}`)) return false; } catch { return false; } }
    }
    if (r.account_id && r.account_id !== t.account_id) return false;
    const d = r.direction || "any";
    if ((d === "in" && t.amount <= 0) || (d === "out" && t.amount >= 0)) return false;
    const size = Math.abs(t.amount || 0);
    if (r.amount_min != null && size < r.amount_min - 0.005) return false;
    if (r.amount_max != null && size > r.amount_max + 0.005) return false;
    return true;
  }
  function orderedRules() {
    const spec = (r) => ["account_id", "amount_min", "amount_max"].filter((k) => r[k] != null && r[k] !== "").length + ((r.direction || "any") !== "any" ? 1 : 0);
    return S.rules.filter((r) => r.enabled !== 0).slice()
      .sort((a, b) => (b.priority || 0) - (a.priority || 0) || spec(b) - spec(a) || (b.pattern || "").length - (a.pattern || "").length);
  }
  function ruleValues(body) {
    const v = { pattern: String(body.pattern || "").trim().toLowerCase().slice(0, 120) || null,
      match_type: ["contains", "starts", "exact", "regex"].includes(body.match_type) ? body.match_type : "contains",
      account_id: body.account_id || null, direction: ["in", "out"].includes(body.direction) ? body.direction : "any",
      category: String(body.category || "").trim() || null, business_id: Number(body.business_id) || null,
      priority: Number(body.priority) || 0, enabled: body.enabled === false || body.enabled === 0 ? 0 : 1 };
    for (const k of ["amount_min", "amount_max"]) {
      const x = body[k];
      if (x === null || x === undefined || x === "") { v[k] = null; continue; }
      const n = Math.abs(Number(String(x).replace(/[$,]/g, "")));
      if (Number.isNaN(n)) fail(400, "Amounts should be numbers");
      v[k] = r2(n);
    }
    if (v.match_type === "regex" && v.pattern) { try { new RegExp(v.pattern); } catch (e) { fail(400, "That pattern isn't a valid regular expression: " + e.message); } }
    if (!v.category && !v.business_id) fail(400, "Pick what the rule does: a category, a business, or both");
    if (!(v.pattern || v.account_id || v.amount_min != null || v.amount_max != null || v.direction !== "any")) fail(400, "Give the rule at least one condition, such as text to match");
    if (v.amount_min != null && v.amount_max != null && v.amount_min > v.amount_max) [v.amount_min, v.amount_max] = [v.amount_max, v.amount_min];
    return v;
  }
  function rulesListing() {
    return orderedRules().concat(S.rules.filter((r) => r.enabled === 0))
      .map((r) => ({ match_type: "contains", direction: "any", priority: 0, enabled: 1, ...r, account_name: r.account_id ? acct(r.account_id)?.name : null, business: bizName(r.business_id) }));
  }

  // Forecast: the server's answer minus your one-off items, replayed here so adding or removing an item (or the cushion) updates it
  function forecastNow(days, scope) {
    days = [30, 60, 90].includes(days) ? days : 60;
    const base = RAW.forecast?.[`${days}-${scope}`] || RAW.forecast?.[`${days}-checking`];
    if (!base) fail(404, "Not available in the demo");
    const f = deepShift(base);
    const ev = f.events.filter((e) => e.kind !== "yours").map((e) => ({ ...e }));
    const end = f.dates[f.dates.length - 1];
    for (const it of S.fcItems) {
      if (scope !== "all" && it.account_scope === "all") continue;
      let d = it.date, n = 0;
      while (d <= end && n < 40) {
        if (d > TODAY || (d === TODAY && it.repeat === "once")) ev.push({ date: d > TODAY ? d : addDays(TODAY, 1), name: it.name, amount: it.amount, kind: "yours", ref: it.id, repeat: it.repeat });
        if (it.repeat !== "monthly") break;
        const [y, m, dd] = d.split("-").map(Number);
        const nx = new Date(Date.UTC(y, m, 1)); const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
        d = iso(new Date(Date.UTC(nx.getUTCFullYear(), nx.getUTCMonth(), Math.min(dd, last)))); n++;
      }
    }
    const byDay = {};
    ev.forEach((e) => (byDay[e.date] ||= []).push(e));
    const floor = Number(S.settings.forecast_floor) || 0;
    let bal = f.start_balance, low = { date: f.dates[0], balance: f.start_balance };
    const balance = [], below = [];
    f.dates.forEach((d, i) => {
      if (i) {
        bal += f.everyday_per_day;
        (byDay[d] || []).sort((a, b) => b.amount - a.amount).forEach((e) => { bal += e.amount; e.balance_after = r2(bal); });
      }
      balance.push(r2(bal));
      if (bal < low.balance) low = { date: d, balance: r2(bal) };
      if (bal < floor) below.push(d);
    });
    ev.sort((a, b) => (a.date === b.date ? b.amount - a.amount : a.date < b.date ? -1 : 1));
    const inflow = ev.filter((e) => e.amount > 0).reduce((s, e) => s + e.amount, 0), outflow = -ev.filter((e) => e.amount < 0).reduce((s, e) => s + e.amount, 0);
    return { ...f, balance, end_balance: balance[balance.length - 1], floor, low, first_below: below[0] || null, days_below: below.length,
      events: ev, totals: { ...f.totals, in: r2(inflow), out: r2(outflow) }, items: S.fcItems.slice().sort((a, b) => (a.date < b.date ? -1 : 1)) };
  }

  // Debt planner: port of app/debts.py simulate() and plan()
  function simulate(items, extra, order) {
    const ds = items.filter((d) => d.balance > 0.5).map((d) => ({ ...d, bal: d.balance, interest: 0, paid_month: null }));
    const rank = order === "avalanche" ? ds.slice().sort((a, b) => b.apr - a.apr || a.bal - b.bal)
      : order === "snowball" ? ds.slice().sort((a, b) => a.bal - b.bal || b.apr - a.apr) : ds.slice();
    const budget = ds.reduce((s, d) => s + d.min_payment, 0) + (order !== "minimum" ? extra : 0);
    const series = [r2(ds.reduce((s, d) => s + d.bal, 0))];
    let month = 0, stuck = false;
    while (ds.some((d) => d.bal > 0.005) && month < 600) {
      month++;
      ds.forEach((d) => { if (d.bal > 0.005) { const i = d.bal * d.apr / 100 / 12; d.bal += i; d.interest += i; } });
      let left = order !== "minimum" ? budget : Infinity;
      ds.forEach((d) => { if (d.bal > 0.005) { const pay = Math.min(d.min_payment, d.bal); d.bal -= pay; left -= pay; } });
      if (order !== "minimum") for (const d of rank) { if (left <= 0.005) break; if (d.bal > 0.005) { const pay = Math.min(left, d.bal); d.bal -= pay; left -= pay; } }
      ds.forEach((d) => { if (d.bal <= 0.005 && d.paid_month === null) { d.bal = 0; d.paid_month = month; } });
      series.push(r2(ds.reduce((s, d) => s + d.bal, 0)));
      if (month === 24 && series[series.length - 1] >= series[0]) { stuck = true; break; }
    }
    const t0 = toD(TODAY);
    const md = (n) => { if (n === null) return null; const k = t0.getUTCFullYear() * 12 + t0.getUTCMonth() + n; return `${Math.floor(k / 12)}-${String((k % 12) + 1).padStart(2, "0")}`; };
    const done = ds.every((d) => d.paid_month);
    return { order, months: done ? month : null, debt_free: done ? md(month) : null, stuck, total_interest: r2(ds.reduce((s, d) => s + d.interest, 0)),
      monthly_payment: r2(order !== "minimum" ? budget : ds.reduce((s, d) => s + d.min_payment, 0)), series,
      debts: (order !== "minimum" ? rank : ds).map((d) => ({ account_id: d.account_id, name: d.name, paid_off: md(d.paid_month), months: d.paid_month, interest: r2(d.interest) })) };
  }
  function debtPlan(extra) {
    const items = S.debts.map((d) => {
      const a = acct(d.account_id);
      const balance = a ? Math.abs(a.balance || 0) : d.balance;
      return { ...d, balance, monthly_interest: r2(balance * d.apr / 100 / 12) };
    });
    const active = items.filter((d) => d.include && d.balance > 0.5);
    extra = Math.max(Math.min(extra || 0, 100000), 0);
    const plans = Object.fromEntries(["minimum", "avalanche", "snowball"].map((o) => [o, simulate(active, extra, o)]));
    const base = plans.minimum;
    for (const o of ["avalanche", "snowball"]) {
      plans[o].interest_saved = base.stuck ? null : r2(base.total_interest - plans[o].total_interest);
      plans[o].months_saved = base.months && plans[o].months ? base.months - plans[o].months : null;
    }
    const best = ["avalanche", "snowball"].sort((a, b) => plans[a].total_interest - plans[b].total_interest || (plans[a].months || 600) - (plans[b].months || 600))[0];
    const same_plan = plans.avalanche.debts.map((x) => x.account_id).join("|") === plans.snowball.debts.map((x) => x.account_id).join("|");
    const cards = items.filter((d) => d.kind === "credit card"), wl = cards.filter((d) => d.credit_limit);
    return { debts: items, extra, plans, best, same_plan, total_balance: r2(active.reduce((s, d) => s + d.balance, 0)),
      total_minimum: r2(active.reduce((s, d) => s + d.min_payment, 0)), monthly_interest: r2(active.reduce((s, d) => s + d.monthly_interest, 0)),
      utilization: wl.length ? Math.round(wl.reduce((s, d) => s + d.balance, 0) / wl.reduce((s, d) => s + d.credit_limit, 0) * 1000) / 10 : null,
      cards: cards.map((d) => ({ name: d.name, balance: d.balance, limit: d.credit_limit, percent: d.credit_limit ? Math.round(d.balance / d.credit_limit * 1000) / 10 : null })) };
  }
  function businessesNow() {
    const counts = {};
    txLines(S.tx).forEach((l) => { if (l.business_id) counts[l.business_id] = (counts[l.business_id] || 0) + 1; });
    return S.businesses.map((b) => ({ ...b, transactions: counts[b.id] || 0 }));
  }
  const TAX_OFF = "In this demo the tax estimate is a saved example, so it can't be changed. In your own Steward it recalculates as soon as you save.";
  const CREDIT_OFF = "Adding scores and importing reports is turned off in this demo. In your own Steward they're saved and charted right away.";
  const PEOPLE_OFF = "Sign-in, people and backups are turned off in this demo, since it runs entirely in your browser.";

  /* Your own categories (app/categories.py), kept in memory for the demo. Removing or
     renaming moves transactions and splits; aliases for built-ins aren't modelled here. */
  function catNames() {
    const all = new Set([...CATEGORIES.filter((c) => !(S.catGone || []).includes(c)), ...(S.customCats || []).map((c) => c.name),
                         ...S.tx.map((t) => t.category), ...S.rules.map((r) => r.category)]);
    all.delete(null); all.delete(undefined); all.delete("");
    const parent = Object.fromEntries((S.customCats || []).filter((c) => c.parent && all.has(c.parent)).map((c) => [c.name, c.parent]));
    const out = [];
    [...all].filter((n) => !parent[n]).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase())).forEach((n) => {
      out.push(n, ...Object.keys(parent).filter((k) => parent[k] === n).sort());
    });
    return out;
  }
  function handleCategories(method, path, p, body) {
    if (!path.startsWith("/api/categories")) return undefined;
    S.customCats = S.customCats || []; S.catGone = S.catGone || [];
    const LOCKED = ["Income", "Paycheck", "Transfer", "Credit Card Payment", "Investments", "Taxes", "Other"];
    const find = (n) => catNames().find((c) => c.toLowerCase() === String(n || "").trim().toLowerCase());
    const custom = (n) => S.customCats.find((c) => c.name === n);
    const kindOf = (n) => custom(n)?.kind || (INCOME.has(n) ? "income" : NON_CASHFLOW.has(n) ? "transfer" : "spending");
    const sync = () => { S.customCats.forEach((c) => { if (c.kind === "income") INCOME.add(c.name); if (c.kind === "transfer") NON_CASHFLOW.add(c.name); }); };
    const move = (from, to) => {
      let n = 0;
      S.tx.forEach((t) => { if (t.category === from) { t.category = to; n++; } });
      Object.values(S.splits || {}).forEach((ps) => ps.forEach((x) => { if (x.category === from) { x.category = to; n++; } }));
      S.rules.forEach((r) => { if (r.category === from) r.category = to; });
      S.customCats.forEach((c) => { if (c.parent === from) c.parent = to; });
      if (CATEGORIES.includes(from)) S.catGone.push(from);
      return n;
    };
    if (method === "GET" && path === "/api/categories") return catNames();
    if (method === "GET" && path === "/api/categories/details") {
      const counts = {};
      S.tx.forEach((t) => { counts[t.category] = (counts[t.category] || 0) + 1; });
      return { kinds: { spending: "Spending", income: "Income", transfer: "Transfer (not counted)" },
               categories: catNames().map((n) => ({ name: n, kind: kindOf(n), parent: custom(n)?.parent || null, custom: !!custom(n),
                 builtin: CATEGORIES.includes(n), locked: LOCKED.includes(n), replaces: [], transactions: counts[n] || 0 })) };
    }
    if (path !== "/api/categories") return undefined;
    const name = String(body?.name ?? p.get("name") ?? "").trim().replace(/\s+/g, " ");
    if (method === "POST") {
      if (!name) fail(400, "Type a name for the category");
      if (find(name)) fail(400, `${find(name)} already exists`);
      S.customCats.push({ name, kind: body.kind || "spending", parent: find(body.parent) || null });
      S.catGone = S.catGone.filter((c) => c !== name);
      sync();
      return { name, kind: body.kind || "spending", parent: find(body.parent) || null };
    }
    const old = find(name) || fail(400, "That category doesn't exist");
    if (method === "DELETE") {
      if (LOCKED.includes(old)) fail(400, `${old} is used by income, transfers or taxes, so it can't be removed`);
      const to = find(p.get("move_to") || "Other");
      if (!to || to === old) fail(400, "Pick another category to move its transactions to");
      const n = move(old, to);
      S.customCats = S.customCats.filter((c) => c.name !== old);
      return { removed: old, moved_to: to, transactions: n };
    }
    if (method === "PATCH") {
      const nn = String(body.new_name || "").trim() || old;
      if (nn !== old && LOCKED.includes(old)) fail(400, `${old} is used by income, transfers or taxes, so it keeps its name`);
      const target = nn !== old ? find(nn) : null;
      if (target && target !== old) { move(old, target); S.customCats = S.customCats.filter((c) => c.name !== old); return { name: target, merged: true }; }
      const row = custom(old) || (S.customCats.push({ name: old, kind: kindOf(old), parent: null }), custom(old));
      if (nn !== old) { move(old, nn); row.name = nn; }
      if (body.kind && !LOCKED.includes(old)) row.kind = body.kind;
      if ("parent" in body) row.parent = find(body.parent) || null;
      sync();
      return { name: nn, merged: false };
    }
    return undefined;
  }

  function handleNew(method, path, p, body) {
    let m;
    const cats = handleCategories(method, path, p, body);
    if (cats !== undefined) return cats;
    if (method === "GET") {
      if (path === "/api/businesses") return businessesNow();
      if (path === "/api/business") {
        const y = Number(p.get("year")) || Number(TODAY.slice(0, 4)), id = Number(p.get("business_id")) || 0;
        return RAW.business_reports?.[`${y}-${id}`] || RAW.business_reports?.[`${y}-0`] || fail(404, "No business data for that year in the demo");
      }
      if (path === "/api/taxes") return RAW.taxes?.[Number(p.get("year")) || Number(TODAY.slice(0, 4))] || Object.values(RAW.taxes || {}).pop() || fail(404, "Not available in the demo");
      if (path === "/api/forecast") return forecastNow(Number(p.get("days")) || 60, p.get("scope") === "all" ? "all" : "checking");
      if (path === "/api/debts") return debtPlan(Number(p.get("extra")) || 0);
      if (path === "/api/credit") return S.credit;
      if (path === "/api/auth/me") return { mode: "open", user: null, roles: { owner: "Owner", full: "Full access", readonly: "Read-only" } };
      if (path === "/api/users") return [];
      if (path === "/api/backup/status") return { scheduled: false, dir: "data/backups", keep: 14, files: [] };
      if (path === "/api/rules") return rulesListing();
      if (path === "/api/mileage") {
        const y = Number(p.get("year")) || Number(TODAY.slice(0, 4)), id = Number(p.get("business_id")) || 0;
        return RAW.mileage?.[`${y}-${id}`] || RAW.mileage?.[`${y}-0`] || fail(404, "No mileage for that year in the demo");
      }
      if (path === "/api/independence") return RAW.independence || fail(404, "Not available in the demo");
      if (path === "/api/documents") {
        const all = RAW.documents, kind = p.get("kind") || "", q = (p.get("q") || "").toLowerCase();
        const docs = all.documents.filter((d) => (!kind || d.kind === kind) &&
          (!q || [d.title, d.issuer, d.notes, d.kind_label, d.original_name].some((x) => String(x || "").toLowerCase().includes(q))));
        const byId = Object.fromEntries(all.documents.map((d) => [d.id, d]));
        return { ...all, documents: docs, expiring: all.expiring.map((d) => byId[d.id] || d), total: docs.length };
      }
      if (path === "/api/imports") return { history: [], accounts: S.accounts.filter((a) => ["depository", "credit"].includes(a.type)).map((a) => ({ id: a.id, name: a.name, mask: a.mask })), pdf: true };
      if (path === "/api/digest") return { smtp: false, to: S.settings.email_to || "", last: null };
      if (path === "/api/plaid/keys") return { configured: true, client_id: "demo-client-id", secret_hint: "…demo", env: "sandbox", source: "settings", env_set: false, env_differs: false, linked: 0 };
      if (path === "/api/assistant") return { ready: true, source: "demo", hint: "demo", model: S.settings.assistant_model, models: { "claude-opus-5-5": "Claude Opus 5.5 (best answers)", "claude-sonnet-5-5": "Claude Sonnet 5.5 (faster, cheaper)" } };
      return undefined;
    }
    if (method === "POST" && path === "/api/rules/preview") {
      const v = ruleValues(body);
      const hits = S.tx.filter((t) => ruleMatches(v, t)).sort((a, b) => (a.date < b.date ? 1 : -1));
      return { count: hits.length, by_hand: hits.filter((t) => t.category_source === "user").length,
        examples: hits.slice(0, 6).map((t) => ({ date: t.date, name: t.merchant || t.name, amount: t.amount, category: t.category })) };
    }
    if (method === "POST" && path === "/api/rules") { S.rules.push({ id: S.nextId++, ...ruleValues(body) }); return { ok: true, recategorized: recategorizeAll() }; }
    if (method === "PUT" && (m = path.match(/^\/api\/rules\/(\d+)$/))) {
      const r = S.rules.find((x) => x.id === Number(m[1])) || fail(404, "Not found");
      Object.assign(r, ruleValues(body));
      return { ok: true, recategorized: recategorizeAll() };
    }
    if (method === "PUT" && (m = path.match(/^\/api\/transactions\/(.+)\/splits$/))) {
      const t = S.tx.find((x) => x.id === decodeURIComponent(m[1])) || fail(404, "Not found");
      const sign = t.amount < 0 ? -1 : 1, rows = [];
      for (const pc of body.splits || []) {
        const amt = r2(Math.abs(Number(String(pc.amount ?? "").replace(/[$,]/g, ""))));
        if (Number.isNaN(amt)) fail(400, "Each piece needs an amount");
        if (!amt) continue;
        if (!String(pc.category || "").trim()) fail(400, "Each piece needs a category");
        rows.push({ id: S.nextId++, transaction_id: t.id, category: String(pc.category).trim(), amount: sign * amt, business_id: Number(pc.business_id) || null, note: pc.note || null });
      }
      if (rows.length === 1) fail(400, "A split needs at least two pieces. To change the category, pick it on the transaction instead.");
      if (rows.length > 12) fail(400, "Up to 12 pieces");
      const sum = rows.reduce((s, r) => s + r.amount, 0);
      if (rows.length && Math.abs(sum - t.amount) > 0.009) {
        const diff = Math.abs(t.amount) - Math.abs(sum);
        fail(400, `The pieces must add up to ${fmt$(Math.abs(t.amount))}. ` + (diff > 0 ? `${fmt$(diff)} is left to assign.` : `They are ${fmt$(-diff)} over.`));
      }
      if (rows.length) S.splits[t.id] = rows; else delete S.splits[t.id];
      return { splits: splitsOf(t) };
    }
    if (method === "POST" && path === "/api/forecast/items") {
      const name = String(body.name || "").trim().slice(0, 80) || fail(400, "Give it a name, e.g. Bonus or New tires");
      const amount = r2(Number(String(body.amount ?? "").replace(/[$,]/g, "")));
      if (!amount) fail(400, "Enter an amount: positive for money in, negative for money out");
      if (!/^\d{4}-\d{2}-\d{2}$/.test(body.date || "")) fail(400, "Pick a date");
      const id = S.nextId++;
      S.fcItems.push({ id, date: body.date, name, amount, repeat: body.repeat === "monthly" ? "monthly" : "once", account_scope: body.scope === "all" ? "all" : "checking" });
      return { id };
    }
    if (method === "DELETE" && (m = path.match(/^\/api\/forecast\/items\/(\d+)$/))) { S.fcItems = S.fcItems.filter((x) => x.id !== Number(m[1])); return { ok: true }; }
    if (method === "PUT" && (m = path.match(/^\/api\/debts\/(.+)$/))) {
      const d = S.debts.find((x) => x.account_id === decodeURIComponent(m[1])) || fail(404, "Not found");
      for (const k of ["apr", "min_payment", "credit_limit"]) {
        if (!(k in body)) continue;
        const n = body[k] === "" || body[k] === null ? null : Number(String(body[k]).replace(/[$,%]/g, ""));
        if (n !== null && (Number.isNaN(n) || n < 0)) fail(400, "Use a number");
        d[k] = k === "credit_limit" ? n : n ?? 0;
      }
      if ("include" in body) d.include = body.include ? 1 : 0;
      return { ok: true };
    }
    if (method === "POST" && path === "/api/businesses") {
      const name = String(body.name || "").trim() || fail(400, "Give the business a name");
      const id = Math.max(0, ...S.businesses.map((b) => b.id)) + 1;
      S.businesses.push({ id, name, kind: body.kind || "sole_prop", kind_label: "Sole proprietor / single-member LLC", ein: null, created: TODAY });
      return { id };
    }
    if ((m = path.match(/^\/api\/businesses\/(\d+)$/))) {
      const id = Number(m[1]);
      if (method === "PATCH") { const b = S.businesses.find((x) => x.id === id) || fail(404, "Not found"); if (body.name) b.name = String(body.name).trim(); return { ok: true }; }
      if (method === "DELETE") {
        S.businesses = S.businesses.filter((b) => b.id !== id);
        S.tx.forEach((t) => { if (t.business_id === id) t.business_id = null; });
        return { ok: true };
      }
    }
    if (path.startsWith("/api/taxes")) fail(400, TAX_OFF);
    if (path.startsWith("/api/mileage")) fail(400, "Adding trips is turned off in this demo, since the deduction and tax numbers are a saved example. In your own Steward a trip shows up in the P&L and the tax estimate right away.");
    if (path.startsWith("/api/independence")) fail(400, "In this demo the plan is a saved example, so the assumptions can't be changed. In your own Steward every number recalculates as you save.");
    if (path.startsWith("/api/documents")) fail(400, "Uploading and editing documents is turned off in this demo. Open any of the sample documents to see how they're kept.");
    if (path.startsWith("/api/imports")) fail(400, "Importing statements is turned off in this demo, since it runs entirely in your browser. In your own Steward, drop in an OFX, QFX, CSV or PDF and you get a preview before anything is added.");
    if (path === "/api/digest/send") fail(400, "Your own Steward emails the digest through your mail server. This demo can't send email; use Preview to see it.");
    if (path === "/api/assistant/ask") {
      return { model: S.settings.assistant_model, used: [], answer: "This demo can't reach Claude, since it runs entirely in your browser with made-up data.\n\nIn your own Steward, with an Anthropic API key saved under **Settings > Ask Steward**, Claude would look up the answer in your transactions, budgets, mileage log and reports, and reply here with the numbers it found." };
    }
    if (path === "/api/plaid/keys/test") return { ok: true, env: "sandbox" };
    if (path === "/api/plaid/keys") fail(400, "Saving Plaid keys is turned off in this demo. In your own Steward they're checked with Plaid and stored encrypted on your server.");
    if (path.startsWith("/api/assistant")) fail(400, "Saving an API key is turned off in this demo. In your own Steward it's stored encrypted on your server.");
    if (method === "PATCH" && (m = path.match(/^\/api\/credit\/items\/(\d+)$/))) {
      const it = S.credit.items.find((x) => x.id === Number(m[1])) || fail(404, "Not found");
      if (body.status) it.status = body.status;
      S.credit.new_count = S.credit.items.filter((x) => x.status === "new").length;
      return { ok: true };
    }
    if (path.startsWith("/api/credit")) fail(400, CREDIT_OFF);
    if (method === "POST" && path === "/api/me/disclaimer") {
      const d = S.settings.disclaimer;
      S.settings.disclaimer = { agreed: d.agreed || new Date().toISOString().slice(0, 19), hidden: !!body.hide };
      try { localStorage.setItem("steward-demo-disclaimer", JSON.stringify(S.settings.disclaimer)); } catch {}
      return S.settings.disclaimer;
    }
    if (path.startsWith("/api/users") || path.startsWith("/api/me") || path.startsWith("/api/backup") || path.startsWith("/api/auth")) fail(400, PEOPLE_OFF);
    return undefined;
  }
  const fmt$ = (n) => "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  /* ---------- router ---------- */
  const DISABLED = "In this demo, linking banks, syncing and price lookups are turned off. Run Steward on your own computer or server to use them.";
  function fail(status, message) { throw { status, message }; }

  function handle(method, url, body) {
    const p = url.searchParams, path = url.pathname;
    let m;
    const fromNew = handleNew(method, path, p, body);
    if (fromNew !== undefined) return fromNew;
    if (method === "GET") {
      if (path === "/api/status") return { plaid_configured: false, plaid_env: "sandbox", items: S.items, has_demo: true, sync_hour: 6, rentcast_configured: false, today: TODAY };
      if (path === "/api/summary") return summary();
      if (path === "/api/networth") return networth(Math.min(Math.max(Number(p.get("days")) || 365, 7), 1825));
      if (path === "/api/cashflow") return cashflow(p);
      if (path === "/api/spending") return spending(p.get("month") || TODAY.slice(0, 7));
      if (path === "/api/allocation") return allocation(Math.min(Math.max(Number(p.get("days")) || 90, 7), 1825), p.get("include_property") === "true");
      if (path === "/api/accounts") return S.accounts.map((a) => ({ ...a, institution: instOf(a), status: "ok", last_synced: S.items[0].last_synced, is_demo: a.item_id === "demo-item" ? 1 : 0 }));
      if (path === "/api/categories") return [...new Set([...CATEGORIES, ...S.tx.map((t) => t.category), ...S.rules.map((r) => r.category)])].sort();
      if (path === "/api/transactions") {
        const q = (p.get("q") || "").toLowerCase(), ac = (p.get("account") || "").split("|").filter(Boolean), mo = p.get("month"), biz = p.get("business");
        const cats = new Set((p.get("category") || "").split("|").filter(Boolean));
        (S.customCats || []).forEach((c) => { if (c.parent && cats.has(c.parent)) cats.add(c.name); });
        const st = p.get("start") || "", en = p.get("end") || "", dir = p.get("direction"), status = p.get("status");
        const num = (v) => { const n = Math.abs(parseFloat(String(v || "").replace(/[$,]/g, ""))); return Number.isFinite(n) ? n : null; };
        const lo = num(p.get("min_amount")), hi = num(p.get("max_amount"));
        const pieces = (t) => S.splits[t.id] || [];
        const hasRc = (t) => S.receipts.some((r) => r.transaction_id === t.id);
        const okStatus = (t) => !status || ({
          uncategorized: !t.category || t.category === "Other" || t.category_source === "default", set_by_me: t.category_source === "user",
          pending: !!t.pending, posted: !t.pending, cleared: !!(t.cleared || t.reconciled_in), uncleared: !t.cleared && !t.reconciled_in,
          reconciled: !!t.reconciled_in, flagged: !!t.flagged_at, receipt: hasRc(t), no_receipt: !hasRc(t), split: pieces(t).length > 0, note: !!t.note,
        }[status] ?? true);
        const items = S.tx.filter((t) => (!q || t.name.toLowerCase().includes(q) || (t.note || "").toLowerCase().includes(q))
          && (!cats.size || cats.has(t.category) || pieces(t).some((x) => cats.has(x.category))) && (!ac.length || ac.includes(t.account_id)) && (!mo || t.date.startsWith(mo))
          && (!st || t.date >= st) && (!en || t.date <= en) && (lo === null || Math.abs(t.amount) >= lo) && (hi === null || Math.abs(t.amount) <= hi)
          && (!dir || (dir === "out" ? t.amount < 0 : t.amount > 0)) && okStatus(t)
          && (!biz || (biz === "personal" ? !t.business_id && !pieces(t).some((x) => x.business_id)
                       : biz === "any" ? t.business_id || pieces(t).some((x) => x.business_id)
                                         : t.business_id === Number(biz) || pieces(t).some((x) => x.business_id === Number(biz)))))
          .sort((a, b) => (a.date === b.date ? (a.id < b.id ? 1 : -1) : a.date < b.date ? 1 : -1));
        const off = Number(p.get("offset")) || 0, lim = Math.min(Number(p.get("limit")) || 100, 500);
        const sum = (f) => Math.round(items.filter(f).reduce((s, t) => s + Math.abs(t.amount), 0) * 100) / 100;
        return { total: items.length, flagged: S.tx.filter((t) => t.flagged_at).length, money_in: sum((t) => t.amount > 0), money_out: sum((t) => t.amount < 0), items: items.slice(off, off + lim).map((t) => ({ ...t, account_name: acct(t.account_id).name, account_mask: acct(t.account_id).mask, account_type: acct(t.account_id).type, institution: instOf(acct(t.account_id)),
          business: bizName(t.business_id), splits: splitsOf(t),
          receipt_ids: S.receipts.filter((r) => r.transaction_id === t.id).map((r) => r.id) })) };
      }
      if (path === "/api/rules") return S.rules.slice().sort((a, b) => (a.pattern < b.pattern ? -1 : 1));
      if (path === "/api/budgets") return budgetsReport(p.get("month") || TODAY.slice(0, 7));
      if (path === "/api/investments") return investments(Math.min(Math.max(Number(p.get("days")) || 365, 7), 1825));
      if (path === "/api/token") return { token: S.token };
      if (path === "/api/bills") return billsReport();
      if (path === "/api/bills/suggestions") return billSuggestions();
      if (path === "/api/settings") return S.settings;
      if (path === "/api/alerts") return { items: S.alerts, unread: S.alerts.filter((a) => !a.read).length };
      if (path === "/api/goals") return goalsReport();
      if (path === "/api/subscriptions") return subsReport();
      if (path === "/api/health") return S.health;
      if (path === "/api/milestones") return milestonesNow();
      if (path === "/api/receipts") {
        const st = p.get("status");
        const list = S.receipts.filter((r) => st === "unmatched" ? !r.transaction_id && r.matched_by !== "none" : st === "matched" ? !!r.transaction_id : true)
          .sort((a, b) => ((b.date || b.uploaded) > (a.date || a.uploaded) ? 1 : -1));
        return { items: list.map(rcDetail), total: S.receipts.length, unmatched: S.receipts.filter((r) => !r.transaction_id && r.matched_by !== "none").length,
          ocr: { photos: true, pdfs: true } };
      }
    }
    if (method === "PATCH" && (m = path.match(/^\/api\/transactions\/(.+)$/))) {
      const t = S.tx.find((x) => x.id === decodeURIComponent(m[1])) || fail(404, "Not found");
      let n = 0;
      if ("flagged" in body) t.flagged_at = body.flagged ? new Date().toISOString().slice(0, 19) : null;
      if ("business_id" in body) {
        const biz = Number(body.business_id) || null;
        t.business_id = biz; t.business_source = "user";
        if (body.apply_to_merchant_business && biz) {
          const words = t.name.replace(/[*#]/g, " ").split(/\s+/).filter((w) => w && !/\d/.test(w)).slice(0, 3).join(" ").toLowerCase() || t.name.toLowerCase();
          if (!S.rules.some((r) => r.pattern === words && r.business_id === biz && !r.category)) S.rules.push({ id: S.nextId++, pattern: words, match_type: "contains", direction: "any", business_id: biz, category: null, priority: 0, enabled: 1 });
          n = recategorizeAll();
        }
      }
      if ("note" in body) t.note = String(body.note).slice(0, 500);
      if (body.category) {
        t.category = body.category; t.category_source = "user";
        if (body.apply_to_merchant) {
          const words = t.name.replace(/[*#]/g, " ").split(/\s+/).filter((w) => w && !/\d/.test(w)).slice(0, 3).join(" ").toLowerCase() || t.name.toLowerCase();
          const r = S.rules.find((x) => x.pattern === words);
          if (r) r.category = body.category; else S.rules.push({ id: S.nextId++, pattern: words, category: body.category });
          n = recategorizeAll();
        }
      }
      return { ok: true, recategorized: n };
    }
    if (method === "PATCH" && (m = path.match(/^\/api\/accounts\/(.+)$/))) {
      const a = acct(decodeURIComponent(m[1])) || fail(404, "Not found");
      if ("hidden" in body) a.hidden = body.hidden ? 1 : 0;
      return { ok: true };
    }
    if (method === "POST" && path === "/api/rules") {
      const pattern = String(body.pattern || "").trim().toLowerCase();
      if (!pattern || !body.category) fail(400, "pattern and category are required");
      const r = S.rules.find((x) => x.pattern === pattern);
      if (r) r.category = body.category; else S.rules.push({ id: S.nextId++, pattern, category: body.category });
      return { ok: true, recategorized: recategorizeAll() };
    }
    if (method === "DELETE" && (m = path.match(/^\/api\/rules\/(\d+)$/))) {
      S.rules = S.rules.filter((r) => r.id !== Number(m[1]));
      return { ok: true, recategorized: recategorizeAll() };
    }
    if (method === "PUT" && (m = path.match(/^\/api\/budgets\/(.+)$/))) {
      const c = decodeURIComponent(m[1]);
      if (body.amount && body.amount > 0) S.budgets[c] = r2(body.amount); else delete S.budgets[c];
      return { ok: true };
    }
    if (method === "POST" && path === "/api/bills") {
      const v = billValues(body, false);
      if (!v.match) v.match = mkey(v.name);
      const b = { id: S.nextId++, category: null, amount: null, pay_url: null, autopay: 0, account_id: null, notes: null, ...v };
      S.bills.push(b); billRule(b);
      return { id: b.id };
    }
    if (method === "POST" && path === "/api/receipts") return rcUpload(body);
    if (method === "PATCH" && path === "/api/settings") return settingsUpdate(body);
    if (method === "POST" && path === "/api/alerts/read") { S.alerts.forEach((a) => (a.read = 1)); return { ok: true }; }
    if (method === "POST" && path === "/api/alerts/test") return S.settings.ntfy_url || S.settings.email_to
      ? { ntfy: S.settings.ntfy_url ? "is sent by your own server, not this demo" : null, email: S.settings.email_to ? "is sent by your own server, not this demo" : null } : { ntfy: null, email: null };
    if (method === "POST" && path === "/api/alerts/check") return { new: [] };
    if (method === "POST" && path === "/api/subscriptions/mark") { S.subMarks[body.key] = body.status; return { ok: true }; }
    if (method === "POST" && path === "/api/goals") {
      const g = { id: S.nextId++, reached: null, target_date: null, account_id: null, notes: null, ...goalValues(body, false) };
      S.goals.push(g);
      if (!g.account_id && Number(body.starting_amount) > 0) S.deposits.push({ id: S.nextId++, goal_id: g.id, date: TODAY, amount: r2(Number(body.starting_amount)), note: "Starting amount" });
      return { id: g.id };
    }
    if ((m = path.match(/^\/api\/goals\/(\d+)(?:\/deposits(?:\/(\d+))?)?$/))) {
      const g = S.goals.find((x) => x.id === Number(m[1])) || fail(404, "Not found");
      if (path.includes("/deposits")) {
        if (method === "POST") {
          if (g.account_id) fail(400, "This goal follows an account's balance, so deposits aren't needed");
          const amt = r2(Number(body.amount)); if (!amt) fail(400, "Enter an amount");
          const d = { id: S.nextId++, goal_id: g.id, date: body.date || TODAY, amount: amt, note: body.note || null }; S.deposits.push(d); return { id: d.id };
        }
        if (method === "DELETE") { S.deposits = S.deposits.filter((d) => d.id !== Number(m[2])); return { ok: true }; }
      }
      if (method === "PATCH") { const v = goalValues(body, true); if ("target" in v) g.reached = null; Object.assign(g, v); return { ok: true }; }
      if (method === "DELETE") { S.goals = S.goals.filter((x) => x !== g); S.deposits = S.deposits.filter((d) => d.goal_id !== g.id); return { ok: true }; }
    }
    if ((m = path.match(/^\/api\/receipts\/(\d+)(\/candidates)?$/))) {
      const r = S.receipts.find((x) => x.id === Number(m[1])) || fail(404, "Not found");
      if (m[2]) return rcCandidates(r, (url.searchParams.get("q") || "").trim());
      if (method === "GET") return rcDetail(r);
      if (method === "PATCH") return rcUpdate(r, body);
      if (method === "DELETE") { S.receipts = S.receipts.filter((x) => x !== r); return { ok: true }; }
    }
    if ((m = path.match(/^\/api\/bills\/(\d+)\/(candidates|payments)(?:\/(\d+))?$/))) {
      const b = S.bills.find((x) => x.id === Number(m[1])) || fail(404, "Not found");
      if (m[2] === "candidates") return billCandidates(b, url.searchParams.get("due"), (url.searchParams.get("q") || "").trim());
      if (method === "POST") return markPaid(b, body);
      if (method === "DELETE") { S.billPays = S.billPays.filter((p) => p.id !== Number(m[3])); return { ok: true }; }
    }
    if ((m = path.match(/^\/api\/bills\/(\d+)$/))) {
      const b = S.bills.find((x) => x.id === Number(m[1])) || fail(404, "Not found");
      if (method === "PATCH") { Object.assign(b, billValues(body, true)); billRule(b); return { ok: true }; }
      if (method === "DELETE") { S.bills = S.bills.filter((x) => x !== b); S.billPays = S.billPays.filter((p) => p.bill_id !== b.id); return { ok: true }; }
    }
    if (method === "POST" && path === "/api/budgets/fill") return { ok: true, created: fillBudgets(Number(body.months) || 3) };
    if (method === "POST" && path === "/api/assets") {
      const kinds = { home: ["property", "real estate", 3], vehicle: ["property", "vehicle", -15], other: ["property", "other", 0], debt: ["loan", "manual", 0] };
      const k = kinds[body.kind] || fail(400, "Pick a kind");
      if (body.value === "" || body.value === null || body.value === undefined) fail(400, body.kind === "home" && body.address ? "Home value lookups need a RentCast key, which the demo doesn't have. Enter the value yourself." : "Enter a value");
      const value = Number(body.value);
      const rate = body.annual_change === undefined || body.annual_change === null ? k[2] : Number(body.annual_change);
      const a = { id: `manual-${body.kind}-${S.nextId++}`, item_id: "manual", name: String(body.name || "Asset").slice(0, 80), mask: null, type: k[0], subtype: k[1],
        balance: value, hidden: 0, manual: 1, annual_change: rate, acquired: body.acquired || null, address: body.address || null,
        value_source: "manual", value_date: TODAY, base_value: value };
      S.accounts.push(a);
      const start = a.acquired && a.acquired > addDays(TODAY, -1825) ? a.acquired : Object.values(S.snaps).reduce((m2, s) => (s.start < m2 ? s.start : m2), TODAY);
      const n = diffDays(start, TODAY) + 1;
      S.snaps[a.id] = { start, v: Array.from({ length: n }, (_, i) => signed(a.type, valueOn(a, addDays(start, i)))) };
      return { id: a.id, estimate: null };
    }
    if (method === "PATCH" && (m = path.match(/^\/api\/assets\/(.+)$/))) {
      const a = acct(decodeURIComponent(m[1])) || fail(404, "Not found");
      if (body.annual_change !== undefined && body.annual_change !== null) { a.base_value = valueOn(a, TODAY); a.value_date = TODAY; a.annual_change = Number(body.annual_change); }
      if (body.value !== undefined && body.value !== null) { a.base_value = Number(body.value); a.value_date = TODAY; a.balance = Number(body.value); a.value_source = "manual"; }
      snapToday(a);
      return { ok: true };
    }
    if (method === "DELETE" && (m = path.match(/^\/api\/assets\/(.+)$/))) {
      const id = decodeURIComponent(m[1]);
      S.accounts = S.accounts.filter((a) => a.id !== id); S.holdings = S.holdings.filter((h) => h.account_id !== id); delete S.snaps[id];
      return { ok: true };
    }
    if (method === "POST" && path === "/api/investments/accounts") {
      if (!String(body.name || "").trim()) fail(400, "Give the account a name");
      const a = { id: `manual-invest-${S.nextId++}`, item_id: "manual", name: String(body.name).trim().slice(0, 80), mask: null, type: "investment", subtype: "brokerage",
        balance: 0, hidden: 0, manual: 1, annual_change: 0, value_source: "holdings" };
      S.accounts.push(a); snapToday(a);
      return { id: a.id };
    }
    if (method === "PUT" && path === "/api/investments/holdings") {
      const a = acct(body.account_id);
      if (!a || !a.manual || a.type !== "investment") fail(400, "Create an account first, then add holdings to it.");
      const ticker = String(body.ticker || "").trim().toUpperCase() || fail(400, "Ticker is required");
      const sid = "manual:" + ticker;
      let sec = S.securities.find((x) => x.id === sid);
      const price = body.price !== "" && body.price !== undefined ? Number(body.price) : sec?.price;
      if (!price) fail(400, `The demo can't look up live prices. Enter the price per share for ${ticker}.`);
      if (!sec) { sec = { id: sid, name: ticker, ticker, type: ticker.endsWith("-USD") ? "cryptocurrency" : "equity" }; S.securities.push(sec); }
      sec.price = price; sec.price_as_of = TODAY;
      const qty = Number(body.quantity) || 0;
      S.holdings = S.holdings.filter((h) => !(h.account_id === a.id && h.security_id === sid));
      if (qty > 0) S.holdings.push({ account_id: a.id, security_id: sid, quantity: qty, price, value: r2(qty * price), cost_basis: body.cost_basis ? Number(body.cost_basis) : null });
      rollUp();
      return { ok: true };
    }
    if (method === "POST" && path === "/api/investments/refresh-prices") return { updated: 0, failed: S.securities.filter((s) => s.id.startsWith("manual:")).map((s) => s.ticker) };
    if (method === "POST" && path === "/api/token/regenerate") { S.token = "stw_demo_" + Math.random().toString(36).slice(2, 14); return { token: S.token }; }
    if (method === "GET" && path === "/api/duplicates") return [];
    if (path.startsWith("/api/plaid") || path === "/api/sync" || path.startsWith("/api/items") || (path === "/api/demo")) fail(400, DISABLED);
    fail(404, "Not available in the demo");
  }

  window.demoPreview = (html) => {
    let d = document.getElementById("demo-preview");
    if (!d) {
      d = document.createElement("dialog");
      d.id = "demo-preview";
      d.innerHTML = '<form method="dialog"><strong>Monthly digest preview</strong><button class="btn">Close</button></form><iframe sandbox title="Digest preview"></iframe>';
      document.body.appendChild(d);
    }
    d.querySelector("iframe").srcdoc = html;
    d.showModal();
  };
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, opts = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, "https://demo.local");
    if (!url.pathname.startsWith("/api/")) return realFetch(input, opts);
    const method = (opts.method || "GET").toUpperCase();
    let body = {};
    try { body = opts.body instanceof FormData ? opts.body : opts.body ? JSON.parse(opts.body) : {}; } catch { body = {}; }
    try {
      if (url.pathname === "/api/digest/preview") return new Response(RAW.digest, { status: 200, headers: { "Content-Type": "text/html" } });
      const data = handle(method, url, body);
      return new Response(JSON.stringify(data), { status: 200, headers: { "Content-Type": "application/json" } });
    } catch (e) {
      if (!e || e.status === undefined) console.error(e);
      return new Response(JSON.stringify({ message: e?.message || "Something went wrong in the demo" }), { status: e?.status || 500, headers: { "Content-Type": "application/json" } });
    }
  };
})();
