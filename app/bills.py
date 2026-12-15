"""Recurring bills: what you owe, when, where you pay it, and whether this cycle is paid.

A bill is marked paid when a transaction whose description contains the bill's match
text lands in the current cycle, so nothing has to be ticked off by hand. Adding a bill
also adds a categorization rule for that text, so its payments land in the bill's
category (and budget).

A cycle can also be marked paid by hand: link the transaction that paid it (when the
bank words it differently), or record a payment that never went through the bank, such
as cash or a money order. Those live in bill_payments, tied to the due date they cover.
"""
import calendar
import datetime as dt
import re
import statistics
from collections import defaultdict

from . import db

FREQUENCIES = {  # name: (unit, step)
    "weekly": ("days", 7), "biweekly": ("days", 14), "monthly": ("months", 1),
    "quarterly": ("months", 3), "semiannual": ("months", 6), "yearly": ("months", 12),
}
PER_MONTH = {"weekly": 52 / 12, "biweekly": 26 / 12, "monthly": 1, "quarterly": 1 / 3, "semiannual": 1 / 6, "yearly": 1 / 12}
GRACE_DAYS = 10     # a payment this many days before the due date still counts for that cycle
# Spending that recurs but isn't a bill
NOT_BILLS = {"Groceries", "Restaurants", "Coffee", "Gas & Fuel", "Shopping", "Entertainment", "Travel",
             "Transfer", "Investments", "Income", "Paycheck", "Health & Fitness_variable"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT,
    amount REAL,                 -- typical amount; leave blank if it varies a lot
    frequency TEXT DEFAULT 'monthly',
    due_date TEXT,               -- any one due date; the schedule repeats from it
    pay_url TEXT,                -- where you pay it
    autopay INTEGER DEFAULT 0,
    account_id TEXT,             -- account it is paid from (optional)
    match TEXT,                  -- text in the bank description that identifies a payment
    notes TEXT
);
CREATE TABLE IF NOT EXISTS bill_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE,
    due TEXT NOT NULL,           -- the due date this payment covers
    date TEXT NOT NULL,
    amount REAL,
    transaction_id TEXT,         -- set when linked to a bank transaction
    method TEXT NOT NULL,        -- transaction, cash, check, money order, other
    note TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS bill_payments_bill ON bill_payments(bill_id, due);
"""
METHODS = ("cash", "check", "money order", "other")


def init(c) -> None:
    c.executescript(SCHEMA)


def _add_months(d: dt.date, n: int, day: int) -> dt.date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    m += 1
    return dt.date(y, m, min(day, calendar.monthrange(y, m)[1]))


def occurrences(bill: dict, around: dt.date) -> tuple[dt.date, dt.date]:
    """(last due date on or before `around`, next due date after it)."""
    anchor = dt.date.fromisoformat(bill["due_date"])
    unit, step = FREQUENCIES.get(bill["frequency"], FREQUENCIES["monthly"])
    if unit == "days":
        k = (around - anchor).days // step
        prev = anchor + dt.timedelta(days=k * step)
        return prev, prev + dt.timedelta(days=step)
    months = (around.year - anchor.year) * 12 + around.month - anchor.month
    k = months // step
    prev = _add_months(anchor, k * step, anchor.day)
    while prev > around:
        k -= 1
        prev = _add_months(anchor, k * step, anchor.day)
    return prev, _add_months(anchor, (k + 1) * step, anchor.day)


def _payments(bill: dict, since: dt.date) -> list[dict]:
    """Transactions that match the bill's text automatically, minus any you linked by hand
    to some bill (those count only where you put them)."""
    if not bill["match"]:
        return []
    return db.rows("""SELECT t.id, t.date, t.amount, t.name, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                      JOIN accounts a ON a.id=t.account_id
                      WHERE t.amount < 0 AND t.date >= ? AND lower(t.name || ' ' || COALESCE(t.merchant,'')) LIKE ?
                        AND t.id NOT IN (SELECT transaction_id FROM bill_payments WHERE transaction_id IS NOT NULL)
                      ORDER BY t.date DESC""", (since.isoformat(), f"%{bill['match'].lower()}%"))


def _marked(bill_id: int) -> list[dict]:
    return db.rows("""SELECT p.*, t.name tx_name, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM bill_payments p
                      LEFT JOIN transactions t ON t.id=p.transaction_id
                      LEFT JOIN accounts a ON a.id=t.account_id
                      WHERE p.bill_id=? ORDER BY p.date DESC, p.id DESC""", (bill_id,))


def _as_payment(p: dict, marked: bool) -> dict:
    if marked:
        how = p["account"] if p["method"] == "transaction" else p["method"].capitalize()
        return {"date": p["date"], "amount": None if p["amount"] is None else round(p["amount"], 2), "account": how or "",
                "source": p["method"], "payment_id": p["id"], "note": p["note"], "tx_name": p["tx_name"]}
    return {"date": p["date"], "amount": round(-p["amount"], 2), "account": p["account"], "source": "auto",
            "payment_id": None, "note": None, "tx_name": p["name"]}


def status(bill: dict, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    prev, nxt = occurrences(bill, today)
    auto = [_as_payment(p, False) for p in _payments(bill, today - dt.timedelta(days=400))]
    marked = _marked(bill["id"])
    by_due = {m["due"]: _as_payment(m, True) for m in reversed(marked)}
    pays = sorted(auto + list(by_due.values()), key=lambda p: p["date"], reverse=True)
    window_start = prev - dt.timedelta(days=GRACE_DAYS)
    paid_now = by_due.get(prev.isoformat()) or next((p for p in auto if p["date"] >= window_start.isoformat()), None)
    # Paid early for the next cycle?
    paid_next = by_due.get(nxt.isoformat()) or \
        next((p for p in auto if p["date"] >= (nxt - dt.timedelta(days=GRACE_DAYS)).isoformat()), None)
    days_to_next = (nxt - today).days
    if paid_next:  # paid ahead: the one to watch is the cycle after
        state, due, paid_now = "paid", nxt, paid_next
        nxt = occurrences(bill, nxt)[1]
    elif paid_now:
        state, due = ("paid", prev) if days_to_next > GRACE_DAYS else ("due_soon", nxt)
        if state == "due_soon":
            paid_now = None
    elif prev == today:
        state, due = "due_today", prev
    elif (today - prev).days <= 31 and dt.date.fromisoformat(bill["due_date"]) <= prev:
        state, due = ("autopay_pending" if bill["autopay"] else "overdue"), prev
    else:
        state, due = ("due_soon" if days_to_next <= 7 else "upcoming"), nxt
    last = pays[0] if pays else None
    return {
        "state": state, "due": due.isoformat(), "next_due": nxt.isoformat(),
        "days": (due - today).days,
        "paid_on": paid_now["date"] if state == "paid" and paid_now else None,
        "paid_amount": paid_now["amount"] if state == "paid" and paid_now else None,
        "paid_by": paid_now["source"] if state == "paid" and paid_now else None,
        "paid_payment_id": paid_now["payment_id"] if state == "paid" and paid_now else None,
        "last_paid": last["date"] if last else None,
        "last_amount": last["amount"] if last else None,
        "history": pays[:12],
    }


def report() -> dict:
    today = dt.date.today()
    bills = db.rows("""SELECT b.*, a.name account_name FROM bills b LEFT JOIN accounts a ON a.id=b.account_id""")
    out = []
    for b in bills:
        s = status(b, today)
        typical = b["amount"] if b["amount"] is not None else s["last_amount"]
        out.append({**b, **s, "typical": typical,
                    "monthly": round((typical or 0) * PER_MONTH.get(b["frequency"], 1), 2)})
    order = {"overdue": 0, "due_today": 1, "due_soon": 2, "autopay_pending": 3, "upcoming": 4, "paid": 5}
    out.sort(key=lambda b: (order[b["state"]], b["next_due"] if b["state"] == "paid" else b["due"]))
    month = today.strftime("%Y-%m")
    paid_this_month = sum(h["amount"] or 0 for b in out for h in b["history"] if h["date"].startswith(month))
    next30 = [b for b in out if b["state"] != "paid" and b["days"] <= 30] + \
             [b for b in out if b["state"] == "paid" and (dt.date.fromisoformat(b["next_due"]) - today).days <= 30]
    return {
        "bills": out,
        "totals": {
            "monthly": round(sum(b["monthly"] for b in out), 2),
            "due_30": round(sum(b["typical"] or 0 for b in next30), 2),
            "overdue": sum(1 for b in out if b["state"] == "overdue"),
            "paid_this_month": round(paid_this_month, 2),
        },
    }


def _clean_url(u: str | None) -> str | None:
    u = (u or "").strip()
    if not u:
        return None
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    if not re.match(r"^https?://[^\s/$.?#][^\s\"'<>`]*$", u, re.I) or "." not in u.split("/")[2]:
        raise ValueError("That website doesn't look right. Use something like https://www.xfinity.com")
    return u[:500]


def _validate(body: dict, partial: bool = False) -> dict:
    v = {}
    if not partial or "name" in body:
        name = str(body.get("name", "")).strip()
        if not name:
            raise ValueError("Give the bill a name")
        v["name"] = name[:80]
    if "category" in body:
        v["category"] = str(body["category"] or "").strip()[:60] or None
    if "amount" in body:
        v["amount"] = None if body["amount"] in (None, "") else round(float(body["amount"]), 2)
    if not partial or "frequency" in body:
        f = body.get("frequency") or "monthly"
        if f not in FREQUENCIES:
            raise ValueError("Pick how often it's due")
        v["frequency"] = f
    if not partial or "due_date" in body:
        try:
            v["due_date"] = dt.date.fromisoformat(body.get("due_date") or "").isoformat()
        except ValueError:
            raise ValueError("Pick the next (or any) due date")
    if "pay_url" in body:
        v["pay_url"] = _clean_url(body["pay_url"])
    if "autopay" in body:
        v["autopay"] = int(bool(body["autopay"]))
    if "account_id" in body:
        v["account_id"] = body["account_id"] or None
    if "match" in body:
        v["match"] = str(body["match"] or "").strip().lower()[:60] or None
    if "notes" in body:
        v["notes"] = str(body["notes"] or "").strip()[:500] or None
    return v


def _sync_rule(c, match: str | None, category: str | None) -> int:
    if not match or not category:
        return 0
    from .categorize import recategorize_all, save_simple_rule
    save_simple_rule(c, match, category)
    return recategorize_all(c)


def add(body: dict) -> int:
    v = _validate(body)
    if not v.get("match"):
        v["match"] = merchant_key(v["name"])
    with db.connect() as c:
        cols = ", ".join(v)
        cur = c.execute(f"INSERT INTO bills ({cols}) VALUES ({', '.join('?' * len(v))})", tuple(v.values()))
        _sync_rule(c, v.get("match"), v.get("category"))
        return cur.lastrowid


def update(bill_id: int, body: dict) -> None:
    v = _validate(body, partial=True)
    if not v:
        return
    with db.connect() as c:
        c.execute(f"UPDATE bills SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), bill_id))
        b = c.execute("SELECT match, category FROM bills WHERE id=?", (bill_id,)).fetchone()
        if b:
            _sync_rule(c, b["match"], b["category"])


def remove(bill_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM bill_payments WHERE bill_id=?", (bill_id,))
        c.execute("DELETE FROM bills WHERE id=?", (bill_id,))


def merchant_key(name: str) -> str:
    words = [w for w in re.split(r"[\s*#/]+", name.lower()) if w and not any(ch.isdigit() for ch in w)]
    return " ".join(words[:3]) or name.lower()


def suggestions() -> list[dict]:
    """Payments that look like bills: the same payee in at least 3 of the last 6 months
    at a steady amount, and not already a bill."""
    today = dt.date.today()
    since = (today.replace(day=1) - dt.timedelta(days=183)).replace(day=1)
    rows = db.rows("""SELECT t.date, t.name, t.amount, t.category, t.account_id FROM transactions t
                      WHERE t.amount < 0 AND t.date >= ? AND t.pending = 0""", (since.isoformat(),))
    groups: dict[str, list] = defaultdict(list)
    for r in rows:
        if r["category"] in NOT_BILLS:
            continue
        groups[merchant_key(r["name"])].append(r)
    existing = [b["match"] for b in db.rows("SELECT match FROM bills") if b["match"]]
    out = []
    for key, txs in groups.items():
        if any(e in key or key in e for e in existing):
            continue
        months = {t["date"][:7] for t in txs}
        if len(months) < 3:
            continue
        amounts = [-t["amount"] for t in txs]
        mean = statistics.mean(amounts)
        if len(txs) > len(months) * 1.5:          # several a month: shopping, not a bill
            continue
        if mean <= 0 or (len(amounts) > 1 and statistics.pstdev(amounts) / mean > 0.35):
            continue
        txs.sort(key=lambda t: t["date"])
        last = txs[-1]
        day = round(statistics.median(int(t["date"][8:]) for t in txs))
        nxt = today.replace(day=min(day, calendar.monthrange(today.year, today.month)[1]))
        if nxt <= today:
            nxt = _add_months(nxt, 1, day)
        out.append({
            "name": last["name"].title()[:60], "match": key, "category": last["category"],
            "amount": round(-last["amount"], 2), "varies": len(set(round(a) for a in amounts)) > 1,
            "frequency": "monthly", "due_date": nxt.isoformat(), "account_id": last["account_id"],
            "seen_months": len(months),
        })
    return sorted(out, key=lambda s: -s["amount"])


def _bill(bill_id: int) -> dict:
    found = db.rows("SELECT * FROM bills WHERE id=?", (bill_id,))
    if not found:
        raise ValueError("Not found")
    return found[0]


def candidates(bill_id: int, due: str, q: str = "") -> list[dict]:
    """Payments that could be the one for this bill's `due` date, best guesses first.
    With `q`, searches every payment's description instead."""
    bill = _bill(bill_id)
    due_d = dt.date.fromisoformat(due)
    linked = "t.id NOT IN (SELECT transaction_id FROM bill_payments WHERE transaction_id IS NOT NULL)"
    if q.strip():
        rows = db.rows(f"""SELECT t.id, t.date, t.name, t.amount, t.category, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                           JOIN accounts a ON a.id=t.account_id
                           WHERE t.amount < 0 AND {linked} AND lower(t.name || ' ' || COALESCE(t.merchant,'')) LIKE ?
                           ORDER BY t.date DESC LIMIT 40""", (f"%{q.strip().lower()}%",))
    else:
        rows = db.rows(f"""SELECT t.id, t.date, t.name, t.amount, t.category, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                           JOIN accounts a ON a.id=t.account_id
                           WHERE t.amount < 0 AND {linked} AND t.date BETWEEN ? AND ?
                             AND t.category NOT IN ('Transfer', 'Investments')""",
                       ((due_d - dt.timedelta(days=35)).isoformat(), (due_d + dt.timedelta(days=35)).isoformat()))
    typical = bill["amount"]
    words = [w for w in re.split(r"\W+", (bill["name"] + " " + (bill["match"] or "")).lower()) if len(w) > 2]

    def score(t):
        s = -abs((dt.date.fromisoformat(t["date"]) - due_d).days) / 10
        if typical:
            s -= min(abs(-t["amount"] - typical) / max(typical, 1) * 10, 10)
        s += 6 * sum(w in t["name"].lower() for w in words)
        if t["category"] in NOT_BILLS:
            s -= 5
        return s

    if not q.strip():
        rows = sorted(rows, key=score, reverse=True)[:25]
    return [{**t, "amount": round(-t["amount"], 2)} for t in rows]


def mark_paid(bill_id: int, body: dict) -> int:
    bill = _bill(bill_id)
    try:
        due = dt.date.fromisoformat(body.get("due") or "").isoformat()
    except ValueError:
        raise ValueError("Which due date is this payment for?")
    note = str(body.get("note") or "").strip()[:200] or None
    with db.connect() as c:
        if body.get("transaction_id"):
            t = c.execute("SELECT id, date, amount FROM transactions WHERE id=?", (body["transaction_id"],)).fetchone()
            if not t:
                raise ValueError("That transaction isn't there any more")
            vals = (bill_id, due, t["date"], round(-t["amount"], 2), t["id"], "transaction", note)
            if bill["category"]:  # the payment counts toward the bill's budget
                c.execute("UPDATE transactions SET category=?, category_source='user' WHERE id=?", (bill["category"], t["id"]))
        else:
            method = body.get("method") or "cash"
            if method not in METHODS:
                raise ValueError("Pick how you paid")
            try:
                date = dt.date.fromisoformat(body.get("date") or "").isoformat()
            except ValueError:
                raise ValueError("Pick the date you paid")
            amount = body.get("amount")
            amount = None if amount in (None, "") else round(float(amount), 2)
            if amount is not None and amount < 0:
                raise ValueError("Enter the amount you paid")
            vals = (bill_id, due, date, amount, None, method, note)
        c.execute("DELETE FROM bill_payments WHERE bill_id=? AND due=?", (bill_id, due))
        cur = c.execute("""INSERT INTO bill_payments (bill_id, due, date, amount, transaction_id, method, note)
                           VALUES (?,?,?,?,?,?,?)""", vals)
        return cur.lastrowid


def unmark(bill_id: int, payment_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM bill_payments WHERE id=? AND bill_id=?", (payment_id, bill_id))
