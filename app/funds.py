"""Sinking funds: money set aside a little each month for a known future expense.

Car insurance due next June, new tires, a vacation, Christmas. Each fund has a target, a due
date and optionally the spending category it pays for. Steward works out how much to set aside
each month to be ready in time, and keeps a running balance from:

* money you put in (typed by hand, or a transfer to savings picked from your transactions), and
* money you take out, usually by linking the purchase it paid for (the insurance payment).

When "keep out of monthly budgets" is on (the default), a purchase paid from a fund is taken out
of the monthly category budgets, so the $1,200 insurance bill doesn't blow the monthly
Insurance budget the month it's paid.

A repeating fund (yearly, every 6 months ...) rolls its due date forward once the date passes,
and whatever is left over carries into the next round.

A fund can also have a spending period (what used to be a separate "event budget"): Christmas
saves all year, then from Nov 1 to Dec 31 you tag purchases to it, track who each gift was for
and keep gift lists. The spending period is stored in events.py (people, gifts, rules, tagged
purchases) and linked by funds.event_id; whatever is tagged there comes out of the fund's
balance. A repeating fund rolls over only after its spending period ends, and the period is
copied to next year with the same people, rules and unbought gift ideas.
"""
import datetime as dt
import re

from . import db
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW

SCHEMA = """
CREATE TABLE IF NOT EXISTS funds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    target REAL NOT NULL,             -- what you need by the due date
    due TEXT NOT NULL,                -- when the money is needed
    category TEXT,                    -- spending category it pays for (optional)
    repeat_months INTEGER DEFAULT 0,  -- 0 = one time, 12 = yearly, 6 = twice a year ...
    cycle_start TEXT,                 -- when the current round of saving began
    separate INTEGER DEFAULT 1,       -- 1 = purchases paid from the fund leave monthly budgets
    notes TEXT,
    created TEXT DEFAULT (date('now'))
);
CREATE TABLE IF NOT EXISTS fund_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_id INTEGER NOT NULL REFERENCES funds(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    amount REAL NOT NULL,             -- positive = money in, negative = money out
    transaction_id TEXT,              -- the transaction it came from, if any
    note TEXT,
    starting INTEGER DEFAULT 0        -- 1 = what was already saved when the fund was made
);
CREATE INDEX IF NOT EXISTS ix_fund_entries_fund ON fund_entries(fund_id);
CREATE INDEX IF NOT EXISTS ix_fund_entries_tx ON fund_entries(transaction_id);
"""

REPEATS = {0: "One time", 1: "Every month", 3: "Every 3 months", 6: "Every 6 months", 12: "Every year", 24: "Every 2 years"}
TEMPLATES = [  # quick starts on the empty screen
    {"name": "Car insurance", "category": "Insurance", "repeat_months": 6},
    {"name": "Christmas", "category": "Gifts & Donations", "repeat_months": 12, "christmas": True},
    {"name": "Vacation", "category": "Travel", "repeat_months": 12},
    {"name": "Car repairs and tires", "category": "Auto & Transport", "repeat_months": 0},
    {"name": "Property taxes", "category": "Taxes", "repeat_months": 12},
    {"name": "Annual subscriptions", "category": "Subscriptions", "repeat_months": 12},
]


def init(c) -> None:
    c.executescript(SCHEMA)
    if "event_id" not in {r["name"] for r in c.execute("PRAGMA table_info(funds)")}:
        c.execute("ALTER TABLE funds ADD COLUMN event_id INTEGER")  # its spending period, if any (events.py)
    _adopt_events(c)


def _is_yearly(name: str) -> bool:
    return bool(re.search(r"christmas|xmas|holiday|birthday|anniversary|\b(19|20)\d\d\b", name, re.I))


def _adopt_events(c) -> None:
    """Event budgets became sinking funds: give every event that has no fund one, already
    funded with its budget (that was the money set aside for it), due when its spending starts."""
    for e in c.execute("""SELECT * FROM events WHERE id NOT IN (SELECT event_id FROM funds WHERE event_id IS NOT NULL)
                          ORDER BY start""").fetchall():
        made = (e["created"] or e["start"])[:10]
        fid = c.execute("""INSERT INTO funds (name, target, due, repeat_months, cycle_start, separate, notes, created, event_id)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (re.sub(r"\s*\b(19|20)\d\d\b", "", e["name"]).strip() or e["name"], e["budget"], e["start"],
                         12 if _is_yearly(e["name"]) else 0, min(made, e["start"]), e["separate"], e["notes"], min(made, e["start"]), e["id"])).lastrowid
        c.execute("INSERT INTO fund_entries (fund_id, date, amount, note, starting) VALUES (?,?,?,?,1)",
                  (fid, min(made, e["start"]), e["budget"], "Set aside (from the event budget)"))


# ------------------------------------------------------------------ helpers
def _money(v, field: str = "Amount") -> float:
    try:
        n = round(float(str(v).replace("$", "").replace(",", "")), 2)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a dollar amount")
    return n


def _date(v, field: str) -> str:
    try:
        return dt.date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise ValueError(f"{field} must be a date")


def _text(v, n: int = 120) -> str:
    return str(v or "").strip()[:n]


def _add_months(d: dt.date, n: int) -> dt.date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    m += 1
    import calendar
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _month_diff(a: dt.date, b: dt.date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def _fund(fund_id: int) -> dict:
    r = db.rows("SELECT * FROM funds WHERE id=?", (fund_id,))
    if not r:
        raise KeyError(fund_id)
    return r[0]


def _roll(f: dict, today: dt.date, ev: dict | None) -> tuple[dict, dict | None]:
    """Move a repeating fund's due date past today; the old due date starts the new round.
    With a spending period, wait until it ends, then copy it to the next round's dates."""
    if ev:
        if not f["repeat_months"] or ev["end"] >= today.isoformat():
            return f, ev
        from . import events
        spent, tx = _event_spent(ev["id"])
        with db.connect() as c:
            # What the period spent becomes one line in the fund's history, so the next round
            # starts from what's left over. Fund links to those same purchases were already counted.
            if tx:
                c.execute(f"DELETE FROM fund_entries WHERE fund_id=? AND amount<0 AND transaction_id IN ({','.join('?' * len(tx))})", (f["id"], *tx))
            if spent:
                c.execute("INSERT INTO fund_entries (fund_id, date, amount, note) VALUES (?,?,?,?)",
                          (f["id"], ev["end"], -spent, f"Spent during {ev['name']}"))
        while ev["end"] < today.isoformat():
            new_id = events.copy_to_next_year(ev["id"], f["repeat_months"])
            old_end, ev = ev["end"], events._event(new_id)
        with db.connect() as c:
            c.execute("UPDATE funds SET event_id=?, due=?, cycle_start=? WHERE id=?", (ev["id"], ev["start"], old_end, f["id"]))
        return {**f, "event_id": ev["id"], "due": ev["start"], "cycle_start": old_end}, ev
    if not f["repeat_months"] or f["due"] >= today.isoformat():
        return f, ev
    due = dt.date.fromisoformat(f["due"])
    start = due
    while due < today:
        start, due = due, _add_months(due, f["repeat_months"])
    with db.connect() as c:
        c.execute("UPDATE funds SET due=?, cycle_start=? WHERE id=?", (due.isoformat(), start.isoformat(), f["id"]))
    return {**f, "due": due.isoformat(), "cycle_start": start.isoformat()}, ev


def _linked_event(f: dict) -> dict | None:
    if not f.get("event_id"):
        return None
    r = db.rows("SELECT * FROM events WHERE id=?", (f["event_id"],))
    return r[0] if r else None


def _event_spent(event_id: int) -> tuple[float, set[str]]:
    """What's been spent in the spending period, and which transactions those are."""
    from . import events
    events.apply_rules(event_id)
    lines = events._lines(event_id)
    cash = db.rows("SELECT amount FROM event_cash WHERE event_id=?", (event_id,))
    return round(sum(x["spent"] for x in lines) + sum(c["amount"] for c in cash), 2), {x["id"] for x in lines}


# ------------------------------------------------------------------ status
def status(f: dict, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    ev = _linked_event(f)
    f, ev = _roll(f, today, ev)
    if ev and f["due"] != ev["start"]:  # the fund is needed when the spending starts
        f = {**f, "due": ev["start"]}
        with db.connect() as c:
            c.execute("UPDATE funds SET due=? WHERE id=?", (ev["start"], f["id"]))
    due = dt.date.fromisoformat(f["due"])
    start = dt.date.fromisoformat(f["cycle_start"] or f["created"] or today.isoformat())
    entries = db.rows("""SELECT e.id, e.date, e.amount, e.note, e.transaction_id, e.starting, t.name tx_name, t.merchant tx_merchant
                         FROM fund_entries e LEFT JOIN transactions t ON t.id=e.transaction_id
                         WHERE e.fund_id=? ORDER BY e.date DESC, e.id DESC""", (f["id"],))
    ev_spent, ev_tx = _event_spent(ev["id"]) if ev else (0.0, set())
    # A purchase tagged to the spending period counts there, not twice
    balance = round(sum(e["amount"] for e in entries if not (e["amount"] < 0 and e["transaction_id"] in ev_tx)) - ev_spent, 2)
    month_start = today.replace(day=1).isoformat()
    in_this_month = round(sum(e["amount"] for e in entries if e["amount"] > 0 and e["date"] >= month_start and not e["starting"]), 2)
    # Paid out in this round: since the last due date for a fund that has rolled over, else ever
    rolled = f["cycle_start"] and f["cycle_start"] > (f["created"] or "")
    paid_out = round(-sum(e["amount"] for e in entries if e["amount"] < 0 and e["transaction_id"] not in ev_tx
                          and (not rolled or e["date"] >= f["cycle_start"])) + ev_spent, 2)
    target = f["target"]
    remaining = round(max(target - balance, 0), 2)
    days_left = (due - today).days

    # Monthly amount: what's still needed (counting this month's deposits as not yet made) spread
    # over the months from now until the due month. Due later this month = all of it now.
    months = max(_month_diff(today, due), 1)
    still_needed = max(target - (balance - in_this_month), 0)
    per_month = round(still_needed / months, 2) if days_left >= 0 else 0.0
    left_this_month = round(max(per_month - in_this_month, 0), 2) if remaining > 0 else 0.0

    span = max((due - start).days, 1)
    elapsed = min(max((today - start).days / span, 0), 1)
    expected = round(target * elapsed, 2)
    spending = None
    if ev:
        s, e = dt.date.fromisoformat(ev["start"]), dt.date.fromisoformat(ev["end"])
        spending = {"event_id": ev["id"], "start": ev["start"], "end": ev["end"], "spent": ev_spent,
                    "state": "running" if s <= today <= e else "upcoming" if today < s else "ended",
                    "days_left": (e - today).days if today <= e else 0,
                    "elapsed": round(min(max(((today - s).days + 1) / ((e - s).days + 1), 0), 1), 3)}
    if spending and spending["state"] == "running":
        state = "spending"
    elif spending and spending["state"] == "ended":
        state = "done"
    elif days_left < 0:
        state = "past_due"
    elif balance >= target - 0.005:
        state = "funded"
    elif balance + max(1.0, target * 0.05) < expected:
        state = "behind"
    else:
        state = "on_track"
    return {**f, "balance": balance, "remaining": remaining, "percent": round(min(balance / target * 100, 100), 1) if target else 0,
            "per_month": per_month, "in_this_month": in_this_month, "left_this_month": left_this_month,
            "months_left": months, "days_left": days_left, "elapsed": round(elapsed, 3), "expected": expected,
            "paid_out": paid_out, "state": state, "repeat_label": REPEATS.get(f["repeat_months"] or 0, f"Every {f['repeat_months']} months"),
            "entries": entries[:50], "entry_count": len(entries), "spending": spending}


def report(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    funds = [status(f, today) for f in db.rows("SELECT * FROM funds ORDER BY due, id")]
    live = [f for f in funds if f["state"] not in ("past_due", "done", "spending")]
    from .events import christmas_defaults
    xmas = christmas_defaults(today)
    if xmas["end"] < today.isoformat():
        xmas = christmas_defaults(today.replace(year=today.year + 1))
    return {"funds": funds,
            "totals": {"balance": round(sum(f["balance"] for f in funds), 2),
                       "target": round(sum(f["target"] for f in live), 2),
                       "per_month": round(sum(f["per_month"] for f in live), 2),
                       "left_this_month": round(sum(f["left_this_month"] for f in live), 2),
                       "in_this_month": round(sum(f["in_this_month"] for f in funds), 2),
                       "behind": sum(1 for f in funds if f["state"] == "behind")},
            "repeats": [{"months": k, "label": v} for k, v in REPEATS.items()],
            "templates": TEMPLATES, "christmas": xmas,
            "has_christmas": any(f["spending"] and re.search(r"christmas|xmas|holiday", f["name"], re.I) for f in funds)}


# ------------------------------------------------------------------ funds
def _validate(body: dict, partial: bool) -> dict:
    v = {}
    if not partial or "name" in body:
        v["name"] = _text(body.get("name"), 80)
        if not v["name"]:
            raise ValueError("Give the fund a name")
    if not partial or "target" in body:
        v["target"] = _money(body.get("target"), "Target")
        if v["target"] <= 0:
            raise ValueError("Set a target above $0")
    if not partial or "due" in body:
        v["due"] = _date(body.get("due"), "Due date")
    if "category" in body:
        v["category"] = _text(body["category"], 60) or None
    if "repeat_months" in body:
        try:
            v["repeat_months"] = max(0, min(int(body["repeat_months"] or 0), 120))
        except (TypeError, ValueError):
            raise ValueError("Pick how often it repeats")
    if "separate" in body:
        v["separate"] = 1 if body["separate"] else 0
    if "notes" in body:
        v["notes"] = _text(body["notes"], 500) or None
    return v


def _period(body: dict) -> tuple[str, str] | None:
    """The spending period from the form, or None when the fund doesn't have one."""
    s, e = body.get("spend_start"), body.get("spend_end")
    if not s and not e:
        return None
    s, e = _date(s, "Spending starts"), _date(e, "Spending ends")
    if e < s:
        raise ValueError("The spending period ends before it starts")
    return s, e


def add(body: dict) -> int:
    from . import events
    period = _period(body)
    if period:
        body = {**body, "due": period[0]}
    v = _validate(body, False)
    v["cycle_start"] = dt.date.today().isoformat()
    if (period[1] if period else v["due"]) < v["cycle_start"] and not v.get("repeat_months"):
        raise ValueError("The due date has already passed")
    if period:
        v["event_id"] = events.add({"name": v["name"], "start": period[0], "end": period[1], "budget": v["target"],
                                    "separate": bool(v.get("separate", 1)), "people": body.get("people") or []})
    start = body.get("starting_balance")
    with db.connect() as c:
        fid = c.execute(f"INSERT INTO funds ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values())).lastrowid
        if start not in (None, "") and _money(start, "Starting balance") > 0:
            c.execute("INSERT INTO fund_entries (fund_id, date, amount, note, starting) VALUES (?,?,?,?,1)",
                      (fid, v["cycle_start"], _money(start), "Already saved"))
    return fid


def update(fund_id: int, body: dict) -> None:
    from . import events
    f = _fund(fund_id)
    v = _validate(body, True)
    if "spend_start" in body or "spend_end" in body:
        period = _period(body)
        ev = _linked_event(f)
        if period and ev:
            events.update(ev["id"], {"start": period[0], "end": period[1]})
        elif period:
            v["event_id"] = events.add({"name": v.get("name", f["name"]), "start": period[0], "end": period[1],
                                        "budget": v.get("target", f["target"]), "separate": bool(v.get("separate", f["separate"])),
                                        "people": body.get("people") or []})
        elif ev:  # spending period turned off: its people, gift lists and tags go with it
            events.remove(ev["id"])
            v["event_id"] = None
        if period:
            v["due"] = period[0]
    ev = _linked_event({**f, **v})
    if ev:  # keep the spending period's name, total and budget setting in step with the fund
        events.update(ev["id"], {k2: v[k] for k, k2 in (("name", "name"), ("target", "budget"), ("separate", "separate")) if k in v})
    if v:
        with db.connect() as c:
            c.execute(f"UPDATE funds SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), fund_id))


def remove(fund_id: int) -> None:
    f = db.rows("SELECT event_id FROM funds WHERE id=?", (fund_id,))
    if f and f[0]["event_id"]:
        from . import events
        events.remove(f[0]["event_id"])
    with db.connect() as c:
        c.execute("DELETE FROM fund_entries WHERE fund_id=?", (fund_id,))
        c.execute("DELETE FROM funds WHERE id=?", (fund_id,))


# ------------------------------------------------------------------ money in and out
def add_entry(fund_id: int, body: dict) -> int:
    """{kind: in|out, amount, date, note} or {kind, transaction_id[, amount]} to link a transaction."""
    _fund(fund_id)
    kind = body.get("kind") or "in"
    if kind not in ("in", "out"):
        raise ValueError("Pick money in or money out")
    tx_id = _text(body.get("transaction_id"), 200) or None
    note = _text(body.get("note"), 200) or None
    if tx_id:
        t = db.rows("SELECT date, amount, name FROM transactions WHERE id=?", (tx_id,))
        if not t:
            raise KeyError(tx_id)
        if db.rows("SELECT 1 FROM fund_entries WHERE fund_id=? AND transaction_id=?", (fund_id, tx_id)):
            raise ValueError("That transaction is already on this fund")
        whole = abs(t[0]["amount"])
        amount = _money(body["amount"]) if body.get("amount") not in (None, "") else whole
        if amount <= 0 or amount > whole + 0.005:
            raise ValueError(f"Use an amount between $0.01 and ${whole:,.2f}")
        day = t[0]["date"]
    else:
        amount = _money(body.get("amount"))
        if amount <= 0:
            raise ValueError("Enter an amount above $0")
        day = _date(body.get("date") or dt.date.today().isoformat(), "Date")
    signed = amount if kind == "in" else -amount
    with db.connect() as c:
        return c.execute("INSERT INTO fund_entries (fund_id, date, amount, transaction_id, note) VALUES (?,?,?,?,?)",
                         (fund_id, day, signed, tx_id, note)).lastrowid


def remove_entry(fund_id: int, entry_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM fund_entries WHERE id=? AND fund_id=?", (entry_id, fund_id))


def contribute_all(today: dt.date | None = None) -> dict:
    """Record this month's set-aside for every fund that still needs some, in one go."""
    today = today or dt.date.today()
    n, total = 0, 0.0
    with db.connect() as c:
        for f in report(today)["funds"]:
            amt = f["left_this_month"]
            if amt >= 0.01 and f["state"] not in ("past_due", "done", "spending"):
                c.execute("INSERT INTO fund_entries (fund_id, date, amount, note) VALUES (?,?,?,?)",
                          (f["id"], today.isoformat(), amt, "Monthly set-aside"))
                n, total = n + 1, total + amt
    return {"funds": n, "total": round(total, 2)}


def candidates(fund_id: int, q: str = "", limit: int | None = None) -> list[dict]:
    """Recent transactions to link: the fund's category (what it pays for), transfers (money
    you moved into savings for it), or anything matching what you typed."""
    f = _fund(fund_id)
    since = (dt.date.today() - dt.timedelta(days=200)).isoformat()
    q = _text(q, 60)
    limit = limit or (25 if q else 8)  # a short list on a phone; searching shows more
    base = """SELECT t.id, t.date, t.name, t.merchant, t.amount, t.category, a.name account FROM transactions t
              JOIN accounts a ON a.id=t.account_id
              WHERE t.date >= ? AND a.hidden=0
                AND NOT EXISTS (SELECT 1 FROM fund_entries e WHERE e.fund_id=? AND e.transaction_id=t.id)"""
    if q:
        rows = db.rows(base + " AND (t.name LIKE ? OR t.merchant LIKE ? OR t.category LIKE ?) ORDER BY t.date DESC LIMIT ?",
                       (since, fund_id, f"%{q}%", f"%{q}%", f"%{q}%", limit))
    else:
        words = [w for w in f["name"].lower().split() if len(w) > 3]
        rows = [r for r in db.rows(base + " ORDER BY t.date DESC LIMIT 1500", (since, fund_id))
                if (f["category"] and r["category"] == f["category"] and r["amount"] < 0)
                or (r["category"] == "Transfer" and any(w in f"{r['name']} {r['merchant'] or ''}".lower() for w in words))][:limit]
    for r in rows:
        r["suggest"] = "out" if r["amount"] < 0 and r["category"] not in NON_CASHFLOW | INCOME_CATEGORIES else "in"
    return rows


def carve_out(start: dt.date, end: dt.date, extra_sql: str = "") -> dict[str, float]:
    """Purchases paid from funds that keep their spending separate, by category, dated in
    [start, end]. budgets.py subtracts this so the purchase isn't counted twice. Split
    transactions and ones already carved out by an event budget are left alone."""
    out: dict[str, float] = {}
    for r in db.rows(f"""SELECT t.category, -SUM(e.amount) amt FROM fund_entries e
                         JOIN funds f ON f.id=e.fund_id AND f.separate=1
                         JOIN transactions t ON t.id=e.transaction_id JOIN accounts a ON a.id=t.account_id
                         WHERE e.amount < 0 AND t.amount < 0 AND t.date BETWEEN ? AND ? AND a.hidden=0{extra_sql}
                           AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id)
                           AND NOT EXISTS (SELECT 1 FROM event_tx x JOIN events ev ON ev.id=x.event_id AND ev.separate=1
                                           WHERE x.transaction_id=t.id AND x.excluded=0)
                         GROUP BY t.id""", (start.isoformat(), end.isoformat())):
        out[r["category"]] = out.get(r["category"], 0) + r["amt"]
    return out


def tags_for(ids: list[str]) -> dict:
    """Which funds each transaction is linked to, for the Transactions tab."""
    if not ids:
        return {}
    out: dict[str, list] = {}
    for r in db.rows(f"""SELECT e.transaction_id, e.amount, f.id fund_id, f.name FROM fund_entries e JOIN funds f ON f.id=e.fund_id
                         WHERE e.transaction_id IN ({','.join('?' * len(ids))})""", tuple(ids)):
        out.setdefault(r["transaction_id"], []).append({"fund_id": r["fund_id"], "name": r["name"], "amount": r["amount"]})
    return out
