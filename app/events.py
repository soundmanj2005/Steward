"""Event budgets: one total for a stretch of time, like Christmas, a vacation or a birthday.

An event has a date range, a total, and optionally the people you're buying for, each with
their own amount and a gift list. Spending is tracked from transactions you tag to the event:

* by hand on the Transactions tab (all of a purchase, or just part of it, e.g. $40 of a
  $120 Target run), optionally saying who it was for;
* by the event's own rules: any purchase in the date range whose merchant contains some
  text and/or has a category, e.g. everything at Amazon or everything in Gifts & Donations;
* from the suggestions list, which shows likely purchases in the range to add or dismiss;
* cash you record by hand.

A tag you remove from a rule match is remembered, so the rule never adds it back.
Refunds tagged to the event count against its spending.

When "keep out of monthly budgets" is on (the default), whatever is tagged to the event is
taken out of the monthly category budgets, so Christmas shopping doesn't blow the monthly
Shopping budget.
"""
import datetime as dt
import re

from . import db
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    start TEXT NOT NULL,              -- first day purchases count
    end TEXT NOT NULL,                -- last day purchases count
    budget REAL NOT NULL,             -- total for the whole event
    separate INTEGER DEFAULT 1,       -- 1 = leave tagged spending out of monthly budgets
    notes TEXT,
    created TEXT DEFAULT (date('now'))
);
CREATE TABLE IF NOT EXISTS event_people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    budget REAL                       -- optional amount for this person
);
CREATE TABLE IF NOT EXISTS event_gifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    person_id INTEGER REFERENCES event_people(id) ON DELETE CASCADE,
    idea TEXT NOT NULL,
    price REAL,                       -- what you plan to spend
    bought INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS event_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    pattern TEXT,                     -- merchant or description contains this (case-insensitive)
    category TEXT                     -- and/or has this category
);
CREATE TABLE IF NOT EXISTS event_tx (
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    transaction_id TEXT NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    person_id INTEGER REFERENCES event_people(id) ON DELETE SET NULL,
    amount REAL,                      -- part of the purchase that counts (positive); NULL = all of it
    source TEXT DEFAULT 'user',       -- user | rule
    excluded INTEGER DEFAULT 0,       -- 1 = you said it isn't part of the event (rules skip it, suggestions hide it)
    PRIMARY KEY (event_id, transaction_id)
);
CREATE INDEX IF NOT EXISTS ix_event_tx_tx ON event_tx(transaction_id);
CREATE TABLE IF NOT EXISTS event_cash (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    person_id INTEGER REFERENCES event_people(id) ON DELETE SET NULL,
    date TEXT NOT NULL,
    amount REAL NOT NULL,             -- positive = spent
    note TEXT
);
"""



def _skip() -> set[str]:
    """Income and transfer categories, including ones you added (categories.py updates these sets)."""
    return NON_CASHFLOW | INCOME_CATEGORIES


# Where gift shopping usually shows up, for the suggestions list
GIFTY_CATEGORIES = ("Shopping", "Gifts & Donations", "Kids", "Entertainment", "Other")
GIFTY_MERCHANTS = re.compile(r"amazon|amzn|\btarget\b|walmart|best buy|etsy|\bebay\b|\bkohl'?s|\bmacy'?s\b|toys|game ?stop|"
                             r"\bapple ?store|\blego\b|hobby lobby|michaels|bath & body|\bulta\b|sephora|old navy|nordstrom|"
                             r"\bdick'?s sporting|barnes|\bgift|hallmark|\bups store", re.I)
MAX_PEOPLE = 60
MAX_GIFTS = 400


def init(c) -> None:
    c.executescript(SCHEMA)


# ------------------------------------------------------------------ helpers
def _money(v, field: str = "Amount", allow_none: bool = False) -> float | None:
    if v in (None, "") and allow_none:
        return None
    try:
        n = round(float(str(v).replace("$", "").replace(",", "")), 2)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a dollar amount")
    if n < 0:
        raise ValueError(f"{field} can't be negative")
    return n


def _date(v, field: str) -> str:
    try:
        return dt.date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise ValueError(f"{field} must be a date")


def _text(v, n: int = 120) -> str:
    return str(v or "").strip()[:n]


def _event(event_id: int) -> dict:
    r = db.rows("SELECT * FROM events WHERE id=?", (event_id,))
    if not r:
        raise KeyError(event_id)
    return r[0]


def christmas_defaults(today: dt.date | None = None) -> dict:
    """This year's Christmas season, Nov 1 to Dec 31 (in January that's the next one)."""
    year = (today or dt.date.today()).year
    return {"name": f"Christmas {year}", "start": f"{year}-11-01", "end": f"{year}-12-31"}


# ------------------------------------------------------------------ events
def add(body: dict) -> int:
    name = _text(body.get("name"), 80)
    if not name:
        raise ValueError("Give the event a name")
    start, end = _date(body.get("start"), "Start"), _date(body.get("end"), "End")
    if end < start:
        raise ValueError("The end date is before the start date")
    budget = _money(body.get("budget"), "Budget")
    if not budget:
        raise ValueError("Set a total budget above $0")
    with db.connect() as c:
        cur = c.execute("INSERT INTO events (name, start, end, budget, separate, notes) VALUES (?,?,?,?,?,?)",
                        (name, start, end, budget, 0 if body.get("separate") is False else 1, _text(body.get("notes"), 500) or None))
        eid = cur.lastrowid
        for p in (body.get("people") or [])[:MAX_PEOPLE]:
            pname = _text(p.get("name") if isinstance(p, dict) else p, 60)
            if pname:
                c.execute("INSERT INTO event_people (event_id, name, budget) VALUES (?,?,?)",
                          (eid, pname, _money(p.get("budget"), "Budget", True) if isinstance(p, dict) else None))
        for r in body.get("rules") or []:
            pat, cat = _text(r.get("pattern"), 80), _text(r.get("category"), 60)
            if pat or cat:
                c.execute("INSERT INTO event_rules (event_id, pattern, category) VALUES (?,?,?)", (eid, pat or None, cat or None))
    return eid


def update(event_id: int, body: dict) -> None:
    e = _event(event_id)
    vals = {}
    if "name" in body:
        vals["name"] = _text(body["name"], 80)
        if not vals["name"]:
            raise ValueError("Give the event a name")
    if "start" in body:
        vals["start"] = _date(body["start"], "Start")
    if "end" in body:
        vals["end"] = _date(body["end"], "End")
    if vals.get("end", e["end"]) < vals.get("start", e["start"]):
        raise ValueError("The end date is before the start date")
    if "budget" in body:
        vals["budget"] = _money(body["budget"], "Budget")
        if not vals["budget"]:
            raise ValueError("Set a total budget above $0")
    if "separate" in body:
        vals["separate"] = 1 if body["separate"] else 0
    if "notes" in body:
        vals["notes"] = _text(body["notes"], 500) or None
    if vals:
        with db.connect() as c:
            c.execute(f"UPDATE events SET {', '.join(k + '=?' for k in vals)} WHERE id=?", (*vals.values(), event_id))


def remove(event_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM events WHERE id=?", (event_id,))


def copy_to_next_year(event_id: int, months: int = 12) -> int:
    """Same people, budgets, rules and not-yet-bought gift ideas, a year (or `months`) later."""
    e = _event(event_id)

    def shift(d: str) -> str:
        import calendar
        x = dt.date.fromisoformat(d)
        y, m = divmod(x.year * 12 + x.month - 1 + months, 12)
        return dt.date(y, m + 1, min(x.day, calendar.monthrange(y, m + 1)[1])).isoformat()
    old_year = e["start"][:4]
    name = e["name"].replace(old_year, str(int(old_year) + 1)) if old_year in e["name"] else f"{e['name']} {int(old_year) + 1}"
    people = db.rows("SELECT * FROM event_people WHERE event_id=? ORDER BY id", (event_id,))
    new_id = add({"name": name, "start": shift(e["start"]), "end": shift(e["end"]), "budget": e["budget"],
                  "separate": bool(e["separate"]), "notes": e["notes"],
                  "rules": db.rows("SELECT pattern, category FROM event_rules WHERE event_id=?", (event_id,))})
    with db.connect() as c:
        for p in people:
            pid = c.execute("INSERT INTO event_people (event_id, name, budget) VALUES (?,?,?)",
                            (new_id, p["name"], p["budget"])).lastrowid
            c.execute("""INSERT INTO event_gifts (event_id, person_id, idea, price)
                         SELECT ?, ?, idea, price FROM event_gifts WHERE person_id=? AND bought=0""", (new_id, pid, p["id"]))
    return new_id


# ------------------------------------------------------------------ people and gifts
def add_person(event_id: int, body: dict) -> int:
    _event(event_id)
    name = _text(body.get("name"), 60)
    if not name:
        raise ValueError("Enter a name")
    if db.rows("SELECT COUNT(*) n FROM event_people WHERE event_id=?", (event_id,))[0]["n"] >= MAX_PEOPLE:
        raise ValueError(f"Up to {MAX_PEOPLE} people")
    with db.connect() as c:
        return c.execute("INSERT INTO event_people (event_id, name, budget) VALUES (?,?,?)",
                         (event_id, name, _money(body.get("budget"), "Budget", True))).lastrowid


def update_person(event_id: int, person_id: int, body: dict) -> None:
    vals = {}
    if "name" in body:
        vals["name"] = _text(body["name"], 60)
        if not vals["name"]:
            raise ValueError("Enter a name")
    if "budget" in body:
        vals["budget"] = _money(body["budget"], "Budget", True) or None
    if vals:
        with db.connect() as c:
            c.execute(f"UPDATE event_people SET {', '.join(k + '=?' for k in vals)} WHERE id=? AND event_id=?",
                      (*vals.values(), person_id, event_id))


def remove_person(event_id: int, person_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM event_people WHERE id=? AND event_id=?", (person_id, event_id))


def add_gift(event_id: int, body: dict) -> int:
    _event(event_id)
    idea = _text(body.get("idea"), 120)
    if not idea:
        raise ValueError("Describe the gift")
    pid = body.get("person_id")
    pid = int(pid) if pid not in (None, "", 0, "0") else None
    if pid and not db.rows("SELECT 1 FROM event_people WHERE id=? AND event_id=?", (pid, event_id)):
        raise ValueError("That person isn't on this event")
    if db.rows("SELECT COUNT(*) n FROM event_gifts WHERE event_id=?", (event_id,))[0]["n"] >= MAX_GIFTS:
        raise ValueError(f"Up to {MAX_GIFTS} gifts")
    with db.connect() as c:
        return c.execute("INSERT INTO event_gifts (event_id, person_id, idea, price, bought) VALUES (?,?,?,?,?)",
                         (event_id, pid, idea, _money(body.get("price"), "Price", True), 1 if body.get("bought") else 0)).lastrowid


def update_gift(event_id: int, gift_id: int, body: dict) -> None:
    vals = {}
    if "idea" in body:
        vals["idea"] = _text(body["idea"], 120)
        if not vals["idea"]:
            raise ValueError("Describe the gift")
    if "price" in body:
        vals["price"] = _money(body["price"], "Price", True)
    if "bought" in body:
        vals["bought"] = 1 if body["bought"] else 0
    if vals:
        with db.connect() as c:
            c.execute(f"UPDATE event_gifts SET {', '.join(k + '=?' for k in vals)} WHERE id=? AND event_id=?",
                      (*vals.values(), gift_id, event_id))


def remove_gift(event_id: int, gift_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM event_gifts WHERE id=? AND event_id=?", (gift_id, event_id))


# ------------------------------------------------------------------ rules
def add_rule(event_id: int, body: dict) -> int:
    _event(event_id)
    pat, cat = _text(body.get("pattern"), 80), _text(body.get("category"), 60)
    if not (pat or cat):
        raise ValueError("Give the rule some text to look for, a category, or both")
    with db.connect() as c:
        rid = c.execute("INSERT INTO event_rules (event_id, pattern, category) VALUES (?,?,?)",
                        (event_id, pat or None, cat or None)).lastrowid
    return rid


def remove_rule(event_id: int, rule_id: int) -> None:
    """Takes away the rule and the tags it added (your own tags stay)."""
    with db.connect() as c:
        c.execute("DELETE FROM event_rules WHERE id=? AND event_id=?", (rule_id, event_id))
        c.execute("DELETE FROM event_tx WHERE event_id=? AND source='rule' AND excluded=0", (event_id,))
    apply_rules(event_id)


def _rule_hits(rule: dict, t: dict) -> bool:
    if rule["category"] and t["category"] != rule["category"]:
        return False
    if rule["pattern"]:
        hay = f"{t['name'] or ''} {t['merchant'] or ''}".lower()
        if rule["pattern"].lower() not in hay:
            return False
    return True


def apply_rules(event_id: int | None = None) -> int:
    """Tags purchases in each event's dates that its rules match. Cheap enough to run on every read,
    so new transactions from a sync are picked up without hooking the sync."""
    events = db.rows("SELECT * FROM events" + (" WHERE id=?" if event_id else ""), (event_id,) if event_id else ())
    added = 0
    for e in events:
        rules = db.rows("SELECT * FROM event_rules WHERE event_id=?", (e["id"],))
        if not rules:
            continue
        skip = _skip()
        marks = ",".join("?" * len(skip))
        txs = db.rows(f"""SELECT t.id, t.name, t.merchant, t.category FROM transactions t JOIN accounts a ON a.id=t.account_id
                          WHERE t.date BETWEEN ? AND ? AND a.hidden=0 AND t.category NOT IN ({marks}) AND t.business_id IS NULL
                            AND NOT EXISTS (SELECT 1 FROM event_tx x WHERE x.event_id=? AND x.transaction_id=t.id)""",
                      (e["start"], e["end"], *skip, e["id"]))
        hits = [t["id"] for t in txs if any(_rule_hits(r, t) for r in rules)]
        if hits:
            with db.connect() as c:
                c.executemany("INSERT OR IGNORE INTO event_tx (event_id, transaction_id, source) VALUES (?,?,'rule')",
                              [(e["id"], h) for h in hits])
            added += len(hits)
    return added


# ------------------------------------------------------------------ tagging transactions
def tag(event_id: int, tx_id: str, body: dict) -> None:
    """Puts a transaction (all or part of it) on the event, optionally for one person."""
    _event(event_id)
    t = db.rows("SELECT amount FROM transactions WHERE id=?", (tx_id,))
    if not t:
        raise KeyError(tx_id)
    amount = _money(body.get("amount"), "Amount", True)
    if amount is not None and amount >= abs(t[0]["amount"]) - 0.005:
        amount = None  # all of it
    if amount == 0:
        raise ValueError("Enter how much of this purchase was for the event")
    pid = body.get("person_id")
    pid = int(pid) if pid not in (None, "", 0, "0") else None
    if pid and not db.rows("SELECT 1 FROM event_people WHERE id=? AND event_id=?", (pid, event_id)):
        raise ValueError("That person isn't on this event")
    with db.connect() as c:
        c.execute("""INSERT INTO event_tx (event_id, transaction_id, person_id, amount, source, excluded) VALUES (?,?,?,?, 'user', 0)
                     ON CONFLICT(event_id, transaction_id) DO UPDATE SET person_id=excluded.person_id, amount=excluded.amount,
                       source='user', excluded=0""", (event_id, tx_id, pid, amount))


def untag(event_id: int, tx_id: str) -> None:
    """Takes a transaction off the event and remembers that, so rules and suggestions leave it alone."""
    with db.connect() as c:
        c.execute("""INSERT INTO event_tx (event_id, transaction_id, source, excluded) VALUES (?,?, 'user', 1)
                     ON CONFLICT(event_id, transaction_id) DO UPDATE SET excluded=1, person_id=NULL, amount=NULL""",
                  (event_id, tx_id))


def tags_for(tx_ids: list[str]) -> dict:
    """For the Transactions tab: which event each transaction is on, and which events it could go on."""
    apply_rules()
    events = db.rows("SELECT id, name, start, end FROM events ORDER BY start DESC")
    if not tx_ids or not events:
        return {"events": [], "tags": {}}
    marks = ",".join("?" * len(tx_ids))
    tags: dict[str, list] = {}
    for r in db.rows(f"""SELECT x.transaction_id, x.event_id, x.amount, x.person_id, x.source, e.name event, p.name person
                         FROM event_tx x JOIN events e ON e.id=x.event_id LEFT JOIN event_people p ON p.id=x.person_id
                         WHERE x.excluded=0 AND x.transaction_id IN ({marks})""", tx_ids):
        tags.setdefault(r["transaction_id"], []).append(r)
    today = dt.date.today().isoformat()
    # Events still worth offering: running, upcoming, or ended in the last 60 days (late returns, card statements)
    recent = (dt.date.today() - dt.timedelta(days=60)).isoformat()
    people = db.rows("SELECT id, event_id, name FROM event_people ORDER BY name COLLATE NOCASE")
    return {"events": [{**e, "people": [p for p in people if p["event_id"] == e["id"]], "current": e["start"] <= today <= e["end"]}
                       for e in events if e["end"] >= recent],
            "tags": tags}


def add_cash(event_id: int, body: dict) -> int:
    _event(event_id)
    amount = _money(body.get("amount"), "Amount")
    if not amount:
        raise ValueError("Enter the amount")
    pid = body.get("person_id")
    pid = int(pid) if pid not in (None, "", 0, "0") else None
    with db.connect() as c:
        return c.execute("INSERT INTO event_cash (event_id, person_id, date, amount, note) VALUES (?,?,?,?,?)",
                         (event_id, pid, _date(body.get("date") or dt.date.today(), "Date"), amount,
                          _text(body.get("note"), 200) or None)).lastrowid


def remove_cash(event_id: int, cash_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM event_cash WHERE id=? AND event_id=?", (cash_id, event_id))


# ------------------------------------------------------------------ reports
def _lines(event_id: int) -> list[dict]:
    """Every tagged purchase with the part that counts (positive = spent, negative = refund)."""
    rows = db.rows("""SELECT t.id, t.date, t.name, t.merchant, t.amount tx_amount, t.category, t.pending, a.name account,
                             x.amount part, x.person_id, x.source, p.name person
                      FROM event_tx x JOIN transactions t ON t.id=x.transaction_id JOIN accounts a ON a.id=t.account_id
                      LEFT JOIN event_people p ON p.id=x.person_id
                      WHERE x.event_id=? AND x.excluded=0 ORDER BY t.date DESC, t.id""", (event_id,))
    for r in rows:
        whole = -r["tx_amount"]
        r["spent"] = round(whole if r["part"] is None else (r["part"] if whole >= 0 else -r["part"]), 2)
    return rows


def report(event_id: int, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    apply_rules(event_id)
    e = _event(event_id)
    lines = _lines(event_id)
    cash = db.rows("""SELECT c.*, p.name person FROM event_cash c LEFT JOIN event_people p ON p.id=c.person_id
                      WHERE c.event_id=? ORDER BY c.date DESC, c.id DESC""", (event_id,))
    people = db.rows("SELECT * FROM event_people WHERE event_id=? ORDER BY name COLLATE NOCASE", (event_id,))
    gifts = db.rows("SELECT * FROM event_gifts WHERE event_id=? ORDER BY bought, id", (event_id,))
    spent = round(sum(x["spent"] for x in lines) + sum(c["amount"] for c in cash), 2)

    start, end = dt.date.fromisoformat(e["start"]), dt.date.fromisoformat(e["end"])
    total_days = (end - start).days + 1
    elapsed = 1.0 if today > end else 0.0 if today < start else ((today - start).days + 1) / total_days
    pct = round(spent / e["budget"] * 100, 1) if e["budget"] else None
    status = "over" if spent > e["budget"] + 0.005 else "close" if spent >= e["budget"] * 0.9 else "ok"

    by_person = []
    for p in people + [{"id": None, "name": "Not assigned", "budget": None}]:
        s = round(sum(x["spent"] for x in lines if x["person_id"] == p["id"]) +
                  sum(c["amount"] for c in cash if c["person_id"] == p["id"]), 2)
        g = [x for x in gifts if x["person_id"] == p["id"]]
        if p["id"] is None and not s and not g:
            continue
        open_cost = round(sum(x["price"] or 0 for x in g if not x["bought"]), 2)
        by_person.append({**p, "spent": s, "gifts": g, "gifts_bought": sum(1 for x in g if x["bought"]),
                          "still_to_buy": open_cost,
                          "remaining": round(p["budget"] - s, 2) if p["budget"] else None,
                          "percent": round(s / p["budget"] * 100, 1) if p["budget"] else None,
                          "status": None if not p["budget"] else "over" if s > p["budget"] + 0.005 else "close" if s >= p["budget"] * 0.9 else "ok"})

    by_cat: dict[str, float] = {}
    by_merchant: dict[str, float] = {}
    for x in lines:
        by_cat[x["category"]] = by_cat.get(x["category"], 0) + x["spent"]
        m = (x["merchant"] or x["name"] or "").strip() or "Unknown"
        by_merchant[m] = by_merchant.get(m, 0) + x["spent"]
    if cash:
        by_merchant["Cash"] = sum(c["amount"] for c in cash)

    still_to_buy = round(sum(x["price"] or 0 for x in gifts if not x["bought"]), 2)
    allotted = round(sum(p["budget"] or 0 for p in people), 2)
    return {
        **e, "separate": bool(e["separate"]),
        "elapsed": round(elapsed, 3), "days_left": max((end - today).days, 0) if today <= end else 0,
        "state": "upcoming" if today < start else "ended" if today > end else "running",
        "totals": {"budget": e["budget"], "spent": spent, "remaining": round(e["budget"] - spent, 2), "percent": pct,
                   "status": status, "still_to_buy": still_to_buy,
                   "after_list": round(e["budget"] - spent - still_to_buy, 2),
                   "allotted": allotted, "unallotted": round(e["budget"] - allotted, 2),
                   "gifts": len(gifts), "gifts_bought": sum(1 for x in gifts if x["bought"]),
                   "per_day_left": round((e["budget"] - spent) / max((end - today).days + 1, 1), 2) if today <= end else None},
        "people": by_person,
        "by_category": sorted(({"category": k, "spent": round(v, 2)} for k, v in by_cat.items()), key=lambda r: -r["spent"]),
        "by_merchant": sorted(({"merchant": k, "spent": round(v, 2)} for k, v in by_merchant.items()), key=lambda r: -r["spent"])[:8],
        "transactions": lines,
        "cash": cash,
        "rules": db.rows("SELECT id, pattern, category FROM event_rules WHERE event_id=? ORDER BY id", (event_id,)),
        "suggestions": len(suggestions(event_id, limit=200)),
        "last_time": _last_time(e),
    }


def _last_time(e: dict) -> dict | None:
    """The same event a year earlier, if you tracked one, for comparison."""
    year = e["start"][:4]
    prev_name = e["name"].replace(year, str(int(year) - 1)) if year in e["name"] else None
    prev = db.rows("SELECT id, name, budget FROM events WHERE id<>? AND (name=? OR substr(start,1,4)=? AND name LIKE ?) ORDER BY start DESC LIMIT 1",
                   (e["id"], prev_name or "", str(int(year) - 1), re.sub(r"\d{4}", "%", e["name"]).strip() or e["name"]))
    if not prev:
        return None
    p = prev[0]
    spent = round(sum(x["spent"] for x in _lines(p["id"])) +
                  sum(c["amount"] for c in db.rows("SELECT amount FROM event_cash WHERE event_id=?", (p["id"],))), 2)
    return {"id": p["id"], "name": p["name"], "budget": p["budget"], "spent": spent}


def overview(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    apply_rules()
    out = []
    for e in db.rows("SELECT * FROM events ORDER BY start DESC"):
        r = report(e["id"], today)
        out.append({k: r[k] for k in ("id", "name", "start", "end", "budget", "state", "days_left", "elapsed", "totals", "suggestions")}
                   | {"people": len([p for p in r["people"] if p["id"]])})
    # Running first (ending soonest), then upcoming (starting soonest), then past ones (most recent first)
    def key(x):
        if x["state"] == "running":
            return (0, x["end"])
        if x["state"] == "upcoming":
            return (1, x["start"])
        return (2, "".join(chr(0x10FFFF - ord(ch)) for ch in x["end"]))
    out.sort(key=key)
    return {"events": out, "christmas": christmas_defaults(today)}


def suggestions(event_id: int, limit: int = 60) -> list[dict]:
    """Purchases in the event's dates that look like gift shopping and aren't on any event yet."""
    e = _event(event_id)
    rows = db.rows("""SELECT t.id, t.date, t.name, t.merchant, t.amount, t.category, a.name account FROM transactions t
                       JOIN accounts a ON a.id=t.account_id
                       WHERE t.date BETWEEN ? AND ? AND a.hidden=0 AND t.amount < 0 AND t.business_id IS NULL
                         AND NOT EXISTS (SELECT 1 FROM event_tx x WHERE x.transaction_id=t.id AND (x.event_id=? OR x.excluded=0))
                       ORDER BY t.date DESC""", (e["start"], e["end"], event_id))
    skip = _skip()
    out = [r for r in rows if r["category"] in GIFTY_CATEGORIES and (r["category"] != "Other" or GIFTY_MERCHANTS.search(f"{r['name']} {r['merchant'] or ''}"))
           or r["category"] not in skip and GIFTY_MERCHANTS.search(f"{r['name']} {r['merchant'] or ''}")]
    return out[:limit]


def history(start: str, end: str) -> dict:
    """What the same dates cost a year earlier in gift-type categories, to help pick a budget."""
    s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    try:
        s, e = s.replace(year=s.year - 1), e.replace(year=e.year - 1)
    except ValueError:
        s, e = s - dt.timedelta(days=365), e - dt.timedelta(days=365)
    marks = ",".join("?" * len(GIFTY_CATEGORIES))
    rows = db.rows(f"""SELECT t.category, -SUM(t.amount) spent FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                       WHERE t.date BETWEEN ? AND ? AND a.hidden=0 AND t.category IN ({marks}) GROUP BY t.category""",
                   (s.isoformat(), e.isoformat(), *GIFTY_CATEGORIES))
    cats = sorted(({"category": r["category"], "spent": round(r["spent"], 2)} for r in rows if r["spent"] > 0.005), key=lambda r: -r["spent"])
    have = db.rows("SELECT MIN(date) d FROM transactions")[0]["d"]
    return {"start": s.isoformat(), "end": e.isoformat(), "categories": cats, "total": round(sum(c["spent"] for c in cats), 2),
            "complete": bool(have and have <= s.isoformat())}


# ------------------------------------------------------------------ monthly budgets
def carve_out(start: dt.date, end: dt.date, extra_sql: str = "") -> dict[str, float]:
    """Spending tagged to events that keep their spending separate, by category, for purchases
    dated in [start, end]. budgets.py subtracts this so the event isn't counted twice.
    Split transactions are left alone: the split already decides where each piece goes."""
    out: dict[str, float] = {}
    for r in db.rows(f"""SELECT t.category, t.amount, x.amount part FROM event_tx x
                         JOIN events e ON e.id=x.event_id AND e.separate=1
                         JOIN transactions t ON t.id=x.transaction_id JOIN accounts a ON a.id=t.account_id
                         WHERE x.excluded=0 AND t.date BETWEEN ? AND ? AND a.hidden=0{extra_sql}
                           AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id)""",
                     (start.isoformat(), end.isoformat())):
        whole = -r["amount"]
        part = whole if r["part"] is None else (r["part"] if whole >= 0 else -r["part"])
        out[r["category"]] = out.get(r["category"], 0) + part
    return out
