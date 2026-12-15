/* Event budgets: Christmas, trips, birthdays. One total for a stretch of dates, the people you're
   buying for with gift lists, and the purchases tagged to it.
   Loaded before app.js and only defines functions; they use app.js helpers ($, api, usd, esc, ask,
   banner, on, CATEGORIES ...) when called. app.js calls initEvents(), loadEvents() and
   decorateTxEvents(). */
"use strict";

const evState = { id: null, data: null, list: [], christmas: null, editing: null, txItems: [], tagInfo: { events: [], tags: {} }, tagTx: null };
const EV_SKIP_CATS = ["Income", "Paycheck", "Transfer", "Credit Card Payment", "Investments"];

function evStateText(e) {
  if (e.state === "upcoming") return `Starts ${fullDate(e.start)}`;
  if (e.state === "ended") return "Ended";
  return e.days_left === 0 ? "Last day" : `${e.days_left} day${e.days_left === 1 ? "" : "s"} left`;
}
const evDates = (e) => `${dayLabel(e.start)} – ${fullDate(e.end)}`;
function evBar(t, elapsed, state) {
  const pct = Math.min(t.percent || 0, 100);
  return `<div class="b-fill ${t.status}" style="width:${pct}%"></div>` +
    (state === "running" && elapsed > 0 && elapsed < 1 ? `<span class="b-pace" style="left:calc(${elapsed * 100}% - 1px)" title="Today"></span>` : "");
}
const evPeopleOptions = (people, sel) => `<option value="">Not assigned</option>` +
  people.filter((p) => p.id).map((p) => `<option value="${p.id}"${Number(sel) === p.id ? " selected" : ""}>${esc(p.name)}</option>`).join("");
const evNum = (v) => String(v ?? "").replace(/[$,\s]/g, "");

/* ------------------------------------------------------------------ list + dashboard */
async function loadEvents() {
  // Spending periods belong to sinking funds now; this keeps the Transactions chips, the
  // dashboard card and the open fund's spending period current.
  if (!on("funds")) return;
  const d = await api("/api/events");
  evState.list = d.events;
  evState.christmas = d.christmas;
  renderDashEvents(d.events);
  await loadEvent();
  if (evState.txItems.length) decorateTxEvents(evState.txItems);  // new or changed periods show up on the Transactions tab right away
  if (typeof refreshFundList === "function") refreshFundList();
}

function renderDashEvents(list) {
  const live = list.filter((e) => e.state === "running");
  $("#dash-events").hidden = !live.length;
  $("#dash-ev-list").innerHTML = live.slice(0, 3).map((e) => {
    const t = e.totals;
    return `<div class="goal">
      <div class="goal-head"><div><strong>${esc(e.name)}</strong><small>${evDates(e)}</small></div>
        <span class="state ${t.status === "over" ? "overdue" : t.status === "close" ? "due_soon" : "ok"}">${evStateText(e)}</span></div>
      <div class="b-track" role="progressbar" aria-valuenow="${Math.round(t.percent || 0)}" aria-valuemin="0" aria-valuemax="100" aria-label="${esc(e.name)} spent">${evBar(t, e.elapsed, e.state)}</div>
      <div class="goal-nums"><span><strong>${usd(t.spent)}</strong> of ${usd(t.budget)}</span>
        <span>${t.remaining >= 0 ? `${usd(t.remaining)} left` : `<span class="bad">▲ ${usd(-t.remaining)} over</span>`}${e.suggestions ? ` · ${e.suggestions} to review` : ""}</span></div>
    </div>`;
  }).join("");
}

/* ------------------------------------------------------------------ one event */
async function loadEvent() {
  if (!evState.id) { $("#ev-detail").hidden = true; return; }
  let d;
  try { d = await api(`/api/events/${evState.id}`); } catch { $("#ev-detail").hidden = true; return; }
  evState.data = d;
  $("#ev-detail").hidden = false;
  const t = d.totals;
  $("#ev-title").textContent = `Spending period: ${d.name}`;
  $("#ev-sub").textContent = `${evDates(d)} · ${evStateText(d)}${d.separate ? "" : " · also counted in monthly budgets"}`;
  $("#ev-totals").innerHTML = [
    ["Budget", usd(t.budget), css("--series-1")],
    ["Spent", usd(t.spent), css("--series-2"), t.percent !== null ? `${Math.round(t.percent)}% of the budget` : ""],
    [t.remaining >= 0 ? "Left" : "Over", usd(Math.abs(t.remaining)), t.remaining >= 0 ? css("--series-3") : css("--critical")],
    ...(t.gifts ? [["Still on gift lists", usd(t.still_to_buy), css("--border"),
      `${t.gifts_bought} of ${t.gifts} bought · ${t.after_list >= 0 ? `${usd(t.after_list)} spare after` : `${usd(-t.after_list)} short`}`]] : []),
  ].map(([k, v, c, sub]) => `<div class="cf-total" style="border-color:${c}"><div class="tile-label">${k}</div><strong>${v}</strong>${sub ? `<small class="muted">${sub}</small>` : ""}</div>`).join("");
  const bar = $("#ev-bar");
  bar.innerHTML = evBar(t, d.elapsed, d.state);
  bar.setAttribute("aria-valuenow", Math.round(t.percent || 0));
  bar.setAttribute("aria-label", `${d.name}: ${Math.round(t.percent || 0)}% of the budget spent`);
  const notes = [];
  if (d.state === "running" && t.per_day_left !== null) {
    notes.push(t.remaining > 0 ? `About ${usd(t.per_day_left)} a day left to spend through ${dayLabel(d.end)}.` : `The budget is used up with ${d.days_left} days to go.`);
  }
  if (t.allotted && Math.abs(t.unallotted) >= 1) {
    notes.push(t.unallotted > 0 ? `${usd(t.unallotted)} isn't set aside for anyone yet.` : `People's amounts add up to ${usd(-t.unallotted)} more than the budget.`);
  }
  if (d.last_time) notes.push(`${esc(d.last_time.name)}: ${usd(d.last_time.spent)} spent of ${usd(d.last_time.budget)}.`);
  if (d.notes) notes.push(esc(d.notes));
  $("#ev-note").innerHTML = notes.join(" ");
  $("#ev-sugg-banner").hidden = !d.suggestions;
  $("#ev-sugg-banner").innerHTML = d.suggestions
    ? `<span><strong>${d.suggestions} purchase${d.suggestions === 1 ? "" : "s"}</strong> since ${dayLabel(d.start)} look${d.suggestions === 1 ? "s" : ""} like gift shopping.</span><button class="btn btn-primary" id="ev-sugg-open">Review</button>` : "";
  if (d.suggestions) $("#ev-sugg-open").onclick = () => openSuggestions();
  if (!$("#ev-sugg-card").hidden) loadSuggestions();
  renderEventPeople(d);
  renderEventPurchases(d);
  renderEventRules(d);
}

function renderEventPeople(d) {
  const people = d.people;
  $("#ev-people-list").innerHTML = people.length ? people.map((p) => {
    const giftRows = p.gifts.map((g) => `<li class="${g.bought ? "bought" : ""}">
        <label><input type="checkbox" data-gift="${g.id}"${g.bought ? " checked" : ""} aria-label="Bought"><span class="idea">${esc(g.idea)}</span></label>
        <span class="muted small">${g.price !== null ? usd(g.price, true) : ""}</span>
        <button class="btn btn-icon" data-gift-del="${g.id}" aria-label="Remove ${esc(g.idea)}">×</button></li>`).join("");
    const nums = p.budget
      ? `<span><strong>${usd(p.spent)}</strong> of ${usd(p.budget)}</span><span>${p.remaining >= 0 ? `${usd(p.remaining)} left` : `<span class="bad">▲ ${usd(-p.remaining)} over</span>`}</span>`
      : `<span><strong>${usd(p.spent)}</strong> spent</span><span></span>`;
    return `<div class="goal ev-person">
      <div class="goal-head"><div><strong>${esc(p.name)}</strong>
        <small>${p.gifts.length ? `${p.gifts_bought} of ${p.gifts.length} gift${p.gifts.length === 1 ? "" : "s"} bought${p.still_to_buy ? ` · ${usd(p.still_to_buy)} still to buy` : ""}` : p.id ? "No gift ideas yet" : "Purchases not given to anyone"}</small></div>
        ${p.id ? `<div class="filters"><button class="link-btn" data-evp-edit="${p.id}">Edit</button><button class="link-btn" data-evp-del="${p.id}">Remove</button></div>` : ""}</div>
      ${p.budget ? `<div class="b-track" role="progressbar" aria-valuenow="${Math.round(p.percent || 0)}" aria-valuemin="0" aria-valuemax="100" aria-label="${esc(p.name)} spent"><div class="b-fill ${p.status}" style="width:${Math.min(p.percent || 0, 100)}%"></div></div>` : ""}
      <div class="goal-nums">${nums}</div>
      ${giftRows ? `<ul class="ev-gifts">${giftRows}</ul>` : ""}
      <form class="filters ev-add ev-gift-form" data-person="${p.id ?? ""}">
        <input class="input" name="idea" placeholder="${p.id ? `Gift idea for ${esc(p.name)}` : "Gift idea"}" maxlength="120" required>
        <input class="input" name="price" type="number" min="0" step="0.01" inputmode="decimal" placeholder="$">
        <button class="btn" type="submit">Add idea</button>
      </form>
    </div>`;
  }).join("") : `<p class="empty">Add the people you're buying for to give each one an amount and a gift list. Optional: the total works on its own.</p>`;
  $("#ev-people-sub").textContent = people.some((p) => p.id)
    ? "Tick a gift off once it's bought. To count a purchase toward someone, pick them next to it under Purchases."
    : "Give each person an amount if you like, and jot gift ideas with a price.";
  $("#ev-cash-person").innerHTML = evPeopleOptions(people);

  const eid = d.id;
  $$("#ev-people-list [data-gift]").forEach((c) => c.onchange = async () => {
    await api(`/api/events/${eid}/gifts/${c.dataset.gift}`, { method: "PATCH", body: JSON.stringify({ bought: c.checked }) });
    loadEvent();
  });
  $$("#ev-people-list [data-gift-del]").forEach((b) => b.onclick = async () => {
    await api(`/api/events/${eid}/gifts/${b.dataset.giftDel}`, { method: "DELETE" });
    loadEvent();
  });
  $$("#ev-people-list .ev-gift-form").forEach((f) => f.onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/events/${eid}/gifts`, { method: "POST", body: JSON.stringify({ person_id: f.dataset.person || null, idea: f.idea.value, price: evNum(f.price.value) }) });
    } catch (err) { return banner(esc(err.message), 5000); }
    loadEvent();
  });
  $$("#ev-people-list [data-evp-edit]").forEach((b) => b.onclick = async () => {
    const p = people.find((x) => x.id === Number(b.dataset.evpEdit));
    const v = await ask({ title: `Amount for ${p.name}`, body: "What you plan to spend on them. Leave it blank for no set amount.", ok: "Save", input: p.budget ?? "" });
    if (v === null) return;
    try { await api(`/api/events/${eid}/people/${p.id}`, { method: "PATCH", body: JSON.stringify({ budget: evNum(v) || null }) }); }
    catch (err) { return banner(esc(err.message), 5000); }
    loadEvents();
  });
  $$("#ev-people-list [data-evp-del]").forEach((b) => b.onclick = async () => {
    const p = people.find((x) => x.id === Number(b.dataset.evpDel));
    if (!await ask({ title: `Remove ${p.name}?`, body: "Their gift list goes too. Purchases you gave to them stay on the fund as not assigned.", ok: "Remove" })) return;
    await api(`/api/events/${eid}/people/${p.id}`, { method: "DELETE" });
    loadEvents();
  });
}

function renderEventPurchases(d) {
  const people = d.people;
  const n = d.transactions.length + d.cash.length;
  $("#ev-tx-sub").textContent = n
    ? `${n} purchase${n === 1 ? "" : "s"}. Pick who each one was for, count only part of a purchase, or take one off.`
    : `Nothing yet. On the Transactions tab, tap "+ ${d.name}" under a purchase, review the suggestions above, or add a rule below.`;
  const txRows = d.transactions.map((t) => `<div class="ev-tx">
      <div class="ev-tx-main"><div>${esc(t.merchant || t.name)}${t.pending ? ' <span class="pill">pending</span>' : ""}</div>
        <div class="muted small">${dayLabel(t.date)} · ${esc(t.account)}${t.source === "rule" ? " · added by a rule" : ""} · <button class="link-btn" data-ev-part="${esc(t.id)}">${t.part !== null ? "Change part" : "Only part"}</button></div></div>
      <select class="select" data-ev-person="${esc(t.id)}" aria-label="Who it was for">${evPeopleOptions(people, t.person_id)}</select>
      <div class="ev-tx-amt ${t.spent < 0 ? "up" : ""}">${usd(t.spent, true)}${t.part !== null ? `<small>of ${usd(Math.abs(t.tx_amount), true)}</small>` : ""}</div>
      <div class="ev-tx-actions"><button class="btn btn-icon" data-ev-untag="${esc(t.id)}" aria-label="Take it off" title="Take it off">×</button></div>
    </div>`).join("");
  const cashRows = d.cash.map((c) => `<div class="ev-tx">
      <div class="ev-tx-main"><div>${esc(c.note || "Cash")}</div><div class="muted small">${dayLabel(c.date)} · cash${c.person ? ` · for ${esc(c.person)}` : ""}</div></div>
      <span></span>
      <div class="ev-tx-amt">${usd(c.amount, true)}</div>
      <div class="ev-tx-actions"><button class="btn btn-icon" data-ev-cash-del="${c.id}" aria-label="Remove cash purchase">×</button></div>
    </div>`).join("");
  $("#ev-tx-list").innerHTML = txRows + cashRows;
  const eid = d.id;
  const byId = Object.fromEntries(d.transactions.map((t) => [t.id, t]));
  const save = (t, body) => api(`/api/events/${eid}/transactions/${encodeURIComponent(t.id)}`, { method: "PUT",
    body: JSON.stringify({ person_id: t.person_id, amount: t.part, ...body }) });
  $$("#ev-tx-list [data-ev-person]").forEach((s) => s.onchange = async () => {
    await save(byId[s.dataset.evPerson], { person_id: s.value || null });
    loadEvent();
  });
  $$("#ev-tx-list [data-ev-part]").forEach((b) => b.onclick = async () => {
    const t = byId[b.dataset.evPart];
    const v = await ask({ title: "How much of this counts?", body: `${t.merchant || t.name} was ${usd(Math.abs(t.tx_amount), true)}. Enter the part that was for ${d.name}, or leave it blank for all of it.`,
                          ok: "Save", input: t.part ?? "" });
    if (v === null) return;
    try { await save(t, { amount: evNum(v) || null }); } catch (err) { return banner(esc(err.message), 5000); }
    loadEvents();
  });
  $$("#ev-tx-list [data-ev-untag]").forEach((b) => b.onclick = async () => {
    await api(`/api/events/${eid}/transactions/${encodeURIComponent(b.dataset.evUntag)}`, { method: "DELETE" });
    loadEvents();
  });
  $$("#ev-tx-list [data-ev-cash-del]").forEach((b) => b.onclick = async () => {
    await api(`/api/events/${eid}/cash/${b.dataset.evCashDel}`, { method: "DELETE" });
    loadEvents();
  });
}

function renderEventRules(d) {
  $("#ev-rules").innerHTML = d.rules.length ? d.rules.map((r) => `<div class="ev-tx ev-rule">
      <div class="ev-tx-main"><div>${[r.pattern ? `Store contains <strong>${esc(r.pattern)}</strong>` : "", r.category ? `category is <strong>${esc(r.category)}</strong>` : ""].filter(Boolean).join(" and ")}</div></div>
      <div class="ev-tx-actions"><button class="btn" data-ev-rule-del="${r.id}">Remove</button></div></div>`).join("")
    : `<p class="muted small">No rules. Tip: if you shop for gifts on one card, or always at the same store, a rule saves tagging each purchase.</p>`;
  $("#ev-rule-cat").innerHTML = `<option value="">Any category</option>` + CATEGORIES.filter((c) => CATEGORY_INFO[c] ? CATEGORY_INFO[c].kind === "spending" : !EV_SKIP_CATS.includes(c))
    .map((c) => `<option value="${escAttr(c)}">${esc(c)}</option>`).join("");
  $$("#ev-rules [data-ev-rule-del]").forEach((b) => b.onclick = async () => {
    if (!await ask({ title: "Remove this rule?", body: "Purchases it added come off the fund. Ones you added or changed yourself stay.", ok: "Remove rule" })) return;
    await api(`/api/events/${d.id}/rules/${b.dataset.evRuleDel}`, { method: "DELETE" });
    loadEvents();
  });
}

/* ------------------------------------------------------------------ suggestions */
function openSuggestions() {
  $("#ev-sugg-card").hidden = false;
  loadSuggestions().then(() => $("#ev-sugg-card").scrollIntoView({ behavior: "smooth", block: "start" }));
}
async function loadSuggestions() {
  const d = evState.data;
  if (!d) return;
  $("#ev-sugg-name").textContent = d.name.replace(/\s*\d{4}$/, "");
  const list = await api(`/api/events/${d.id}/suggestions`);
  $("#ev-sugg-list").innerHTML = list.length ? list.map((t) => `<div class="ev-tx" data-sugg="${esc(t.id)}">
      <div class="ev-tx-main"><div>${esc(t.merchant || t.name)}</div><div class="muted small">${dayLabel(t.date)} · ${esc(t.account)} · ${esc(t.category)}</div></div>
      <select class="select" aria-label="Who it was for">${evPeopleOptions(d.people)}</select>
      <div class="ev-tx-amt">${usd(-t.amount, true)}</div>
      <div class="ev-tx-actions"><button class="btn btn-primary" data-sugg-add>Add</button><button class="btn" data-sugg-no>Not this</button></div>
    </div>`).join("") : `<p class="empty">All caught up. Nothing else looks like gift shopping.</p>`;
  $$("#ev-sugg-list [data-sugg]").forEach((row) => {
    const id = encodeURIComponent(row.dataset.sugg);
    row.querySelector("[data-sugg-add]").onclick = async () => {
      await api(`/api/events/${d.id}/transactions/${id}`, { method: "PUT", body: JSON.stringify({ person_id: row.querySelector("select").value || null }) });
      row.remove(); loadEvents();
    };
    row.querySelector("[data-sugg-no]").onclick = async () => {
      await api(`/api/events/${d.id}/transactions/${id}`, { method: "DELETE" });
      row.remove(); loadEvents();
    };
  });
}

async function decorateTxEvents(items) {
  evState.txItems = items;
  if (!on("funds") || !items.length) return;
  let info;
  try { info = await api("/api/events/tags", { method: "POST", body: JSON.stringify({ ids: items.map((t) => t.id) }) }); } catch { return; }
  if (evState.txItems !== items) return;  // the list was redrawn while we waited
  evState.tagInfo = info;
  if (!info.events.length) return;
  for (const t of items) {
    const row = document.querySelector(`#tx-list .tx[data-id="${CSS.escape(t.id)}"]`);
    if (!row) continue;
    row.querySelector(".ev-chip-row")?.remove();
    const tags = info.tags[t.id] || [];
    const fits = info.events.filter((e) => t.date >= e.start && t.date <= e.end);
    if (!tags.length && (!fits.length || t.amount >= 0)) continue;
    const el = document.createElement("div");
    el.className = "ev-chip-row";
    el.innerHTML = tags.length
      ? tags.map((g) => `<button class="ev-chip on" data-evtag="${esc(t.id)}" data-evid="${g.event_id}" title="Change or take off">🎁 ${esc(g.event)}${g.person ? ` · ${esc(g.person)}` : ""}${g.amount !== null ? ` · ${usd(g.amount, true)}` : ""}</button>`).join("")
      : `<button class="ev-chip" data-evtag="${esc(t.id)}" title="Count this toward a sinking fund's spending period">+ ${fits.length === 1 ? esc(fits[0].name) : "Event"}</button>`;
    row.querySelector(".tx-name").appendChild(el);
    el.querySelectorAll("[data-evtag]").forEach((b) => b.onclick = () => openTagDialog(t, Number(b.dataset.evid) || null));
  }
}

function openTagDialog(t, eventId) {
  evState.tagTx = t;
  const info = evState.tagInfo;
  const tags = info.tags[t.id] || [];
  const fits = (e) => t.date >= e.start && t.date <= e.end;
  const evs = [...info.events].sort((a, b) => fits(b) - fits(a));
  const pick = eventId || tags[0]?.event_id || evs[0]?.id;
  $("#ev-tag-title").textContent = tags.length ? "Spending period" : "Add to a spending period";
  $("#ev-tag-sub").textContent = `${t.merchant || t.name}, ${usd(Math.abs(t.amount), true)} on ${fullDate(t.date)}.`;
  $("#ev-tag-event").innerHTML = evs.map((e) => `<option value="${e.id}"${e.id === pick ? " selected" : ""}>${esc(e.name)}${fits(e) ? "" : " (outside its dates)"}</option>`).join("");
  const sync = () => {
    const eid = Number($("#ev-tag-event").value);
    const ev = evs.find((e) => e.id === eid);
    const tag = tags.find((g) => g.event_id === eid);
    $("#ev-tag-person").innerHTML = evPeopleOptions(ev?.people || [], tag?.person_id);
    $("#ev-tag-person").closest("label").hidden = !(ev?.people || []).length;
    $("#ev-tag-amt").value = tag?.amount ?? "";
    $("#ev-tag-remove").hidden = !tag;
  };
  $("#ev-tag-event").onchange = sync;
  sync();
  $("#ev-tag-error").hidden = true;
  $("#ev-dialog").showModal();
}

/* ------------------------------------------------------------------ wiring */
function initEvents() {
  $("#ev-edit").onclick = () => openFundForm(fdState.data);  // the period's dates and total are edited on its fund
  $("#ev-person-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/events/${evState.id}/people`, { method: "POST", body: JSON.stringify({ name: $("#ev-person-name").value, budget: evNum($("#ev-person-budget").value) || null }) });
    } catch (err) { return banner(esc(err.message), 5000); }
    $("#ev-person-name").value = $("#ev-person-budget").value = "";
    loadEvents();
  };
  $("#ev-rule-form").onsubmit = async (e) => {
    e.preventDefault();
    let r;
    try {
      r = await api(`/api/events/${evState.id}/rules`, { method: "POST", body: JSON.stringify({ pattern: $("#ev-rule-text").value, category: $("#ev-rule-cat").value }) });
    } catch (err) { return banner(esc(err.message), 5000); }
    $("#ev-rule-text").value = "";
    banner(`Rule added. ${r.tagged} purchase${r.tagged === 1 ? "" : "s"} added to the fund.`, 4000);
    loadEvents(); loadBudgets();
  };
  $("#ev-cash-date").value = TODAY_ISO();
  $("#ev-cash-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/events/${evState.id}/cash`, { method: "POST", body: JSON.stringify({ amount: evNum($("#ev-cash-amt").value), date: $("#ev-cash-date").value,
        person_id: $("#ev-cash-person").value || null, note: $("#ev-cash-note").value }) });
    } catch (err) { return banner(esc(err.message), 5000); }
    $("#ev-cash-amt").value = $("#ev-cash-note").value = "";
    loadEvents();
  };
  $("#ev-sugg-close").onclick = () => { $("#ev-sugg-card").hidden = true; };

  // Tag dialog (Transactions tab)
  const after = () => { $("#ev-dialog").close(); decorateTxEvents(evState.txItems); loadEvents(); loadBudgets(); };
  $("#ev-tag-cancel").onclick = () => $("#ev-dialog").close();
  $("#ev-tag-form").onsubmit = async (e) => {
    e.preventDefault();
    const t = evState.tagTx;
    try {
      await api(`/api/events/${$("#ev-tag-event").value}/transactions/${encodeURIComponent(t.id)}`, { method: "PUT",
        body: JSON.stringify({ person_id: $("#ev-tag-person").value || null, amount: evNum($("#ev-tag-amt").value) || null }) });
    } catch (err) { $("#ev-tag-error").textContent = err.message; $("#ev-tag-error").hidden = false; return; }
    after();
  };
  $("#ev-tag-remove").onclick = async () => {
    await api(`/api/events/${$("#ev-tag-event").value}/transactions/${encodeURIComponent(evState.tagTx.id)}`, { method: "DELETE" });
    after();
  };
}
