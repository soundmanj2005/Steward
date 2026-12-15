"""Bookkeeping: reconcile accounts against statements, match transfers, the monthly
income statement and balance sheet, and month-end close.

Reconciliation
  You type the ending balance from a statement, tick each transaction the statement shows
  (cleared), and Steward shows the difference until it reaches $0. Finishing marks those
  transactions reconciled, and the next statement starts from this one's ending balance.
  A missing or doubled import shows up as a difference that won't go away.

Transfers
  Money leaving one of your accounts and the same amount arriving in another within a few
  days is one transfer, not spending plus income. Clear pairs are marked automatically;
  pairs that could be a coincidence (a $2,000 paycheck the same week as a $2,000 card
  charge) are listed for you to confirm.

Month-end close
  A closed month is locked inside the database: its transactions can't be re-dated,
  re-categorized, re-amounted, split or deleted, by you, by rules or by a bank sync, until
  you reopen it. Notes and cleared ticks still work. Renaming or merging a category still
  relabels closed months so no transaction points at a category that no longer exists.

Yearly statements
  The same income statement and balance sheet over a rolling 12 months: from the day you pick
  back to the same date a year earlier, with the 12 months before that beside it.
"""
import datetime as dt
import json
import re
from contextlib import contextmanager

from . import db
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW, PARENTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS reconciliations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    start_date TEXT,                  -- first statement only: earlier transactions are taken as already reconciled
    statement_date TEXT,              -- the statement's closing date
    beginning_balance REAL,           -- signed: assets +, owed -
    statement_balance REAL,           -- signed ending balance
    difference REAL,                  -- left over when finished (0 unless you finished anyway)
    status TEXT DEFAULT 'open',       -- open | done
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    finished TEXT
);
CREATE TABLE IF NOT EXISTS closed_months (
    month TEXT PRIMARY KEY,           -- YYYY-MM
    closed_at TEXT DEFAULT CURRENT_TIMESTAMP,
    closed_by TEXT,
    summary TEXT                      -- JSON: the income statement and net worth when it was closed
);
CREATE TABLE IF NOT EXISTS transfer_pairs (
    out_id TEXT,                      -- the money leaving
    in_id TEXT,                       -- the money arriving
    status TEXT,                      -- matched | dismissed
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (out_id, in_id)
);
-- Holds a row only inside a transaction that may change closed months on purpose
-- (unlinking a bank, merging duplicate accounts, renaming a category). Never committed.
CREATE TABLE IF NOT EXISTS ledger_unlock (x INTEGER);
"""

# The lock lives in the database so every path (the app, rules, bank sync, imports) obeys it.
# RAISE(IGNORE) skips just that row, so a bulk re-categorize still updates the open months.
_LOCKED = "EXISTS (SELECT 1 FROM closed_months WHERE month = substr({d}, 1, 7))"
_FREE = "NOT EXISTS (SELECT 1 FROM ledger_unlock)"
TRIGGERS = f"""
DROP TRIGGER IF EXISTS ledger_lock_tx_update;
CREATE TRIGGER ledger_lock_tx_update BEFORE UPDATE OF date, amount, category, business_id, account_id ON transactions
WHEN {_FREE} AND ({_LOCKED.format(d="OLD.date")} OR {_LOCKED.format(d="NEW.date")})
BEGIN SELECT RAISE(IGNORE); END;
DROP TRIGGER IF EXISTS ledger_lock_tx_delete;
CREATE TRIGGER ledger_lock_tx_delete BEFORE DELETE ON transactions
WHEN {_FREE} AND OLD.pending = 0 AND {_LOCKED.format(d="OLD.date")}
BEGIN SELECT RAISE(IGNORE); END;
DROP TRIGGER IF EXISTS ledger_lock_split_insert;
CREATE TRIGGER ledger_lock_split_insert BEFORE INSERT ON transaction_splits
WHEN {_FREE} AND {_LOCKED.format(d="(SELECT date FROM transactions WHERE id = NEW.transaction_id)")}
BEGIN SELECT RAISE(IGNORE); END;
DROP TRIGGER IF EXISTS ledger_lock_split_update;
CREATE TRIGGER ledger_lock_split_update BEFORE UPDATE ON transaction_splits
WHEN {_FREE} AND {_LOCKED.format(d="(SELECT date FROM transactions WHERE id = OLD.transaction_id)")}
BEGIN SELECT RAISE(IGNORE); END;
DROP TRIGGER IF EXISTS ledger_lock_split_delete;
CREATE TRIGGER ledger_lock_split_delete BEFORE DELETE ON transaction_splits
WHEN {_FREE} AND {_LOCKED.format(d="(SELECT date FROM transactions WHERE id = OLD.transaction_id)")}
BEGIN SELECT RAISE(IGNORE); END;
"""


def init(c) -> None:
    c.executescript(SCHEMA)
    c.execute("DELETE FROM ledger_unlock")  # in case an old crash left one behind
    c.executescript(TRIGGERS)
    c.execute("CREATE INDEX IF NOT EXISTS ix_tx_account_date ON transactions(account_id, date)")


class LedgerError(ValueError):
    pass


@contextmanager
def unlocked(c):
    """Lets this connection change closed months until the block ends. Use only for
    changes that must reach every month (unlinking a bank, merging accounts, relabeling a
    category). The row is removed before the commit, so nothing else ever sees it."""
    c.execute("INSERT INTO ledger_unlock VALUES (1)")
    try:
        yield c
    finally:
        c.execute("DELETE FROM ledger_unlock")


# ------------------------------------------------------------------ month helpers
def _month_end(month: str) -> dt.date:
    y, m = map(int, month.split("-"))
    first_next = dt.date(y + (m == 12), m % 12 + 1, 1)
    return first_next - dt.timedelta(days=1)


def _shift(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    i = y * 12 + (m - 1) + n
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def _check_month(month: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(month or "")):
        raise LedgerError("Month should look like 2026-10")
    return month


def closed_set() -> set[str]:
    return {r["month"] for r in db.rows("SELECT month FROM closed_months")}


def is_locked(date: str | None) -> bool:
    return bool(date) and bool(db.rows("SELECT 1 FROM closed_months WHERE month=?", (str(date)[:7],)))


def locked_message(date: str) -> str:
    return (f"{dt.date.fromisoformat(date[:10]).strftime('%B %Y')} is closed. "
            "Reopen it under Reports > Statements to change its transactions.")


# ------------------------------------------------------------------ income statement
def _category_label(cat: str) -> str:
    parent = PARENTS.get(cat)
    return f"{parent} › {cat}" if parent else cat


def _month_lines(months: list[str], scope: str) -> dict[str, dict[str, float]]:
    """{month: {category: signed total}} from tx_lines (so split pieces land in their own categories)."""
    if not months:
        return {}
    biz = ""
    if scope == "personal":
        biz = " AND t.business_id IS NULL"
    elif scope == "business":
        biz = " AND t.business_id IS NOT NULL"
    out: dict[str, dict[str, float]] = {m: {} for m in months}
    for r in db.rows(f"""SELECT substr(t.date,1,7) m, t.category, SUM(t.amount) s FROM tx_lines t
                         JOIN accounts a ON a.id=t.account_id
                         WHERE a.hidden=0 AND t.date BETWEEN ? AND ?{biz}
                         GROUP BY m, t.category""",
                     (months[0] + "-01", _month_end(months[-1]).isoformat())):
        if r["m"] in out:
            out[r["m"]][r["category"] or "Other"] = r["s"]
    return out


def income_statement(month: str, scope: str = "all") -> dict:
    """A month's profit and loss: each income and expense category, the month before, and
    the average of the 12 months before it. Money moved between your own accounts is shown
    separately and not counted."""
    month = _check_month(month)
    scope = scope if scope in ("all", "personal", "business") else "all"
    prior12 = [_shift(month, -i) for i in range(12, 0, -1)]
    data = _month_lines(prior12 + [month], scope)
    cur, prev = data[month], data[prior12[-1]]
    have_history = {m for m in prior12 if data[m]}
    n_avg = max(len(have_history), 1)

    def section(kind: str) -> list[dict]:
        cats = set()
        for m in data.values():
            cats.update(m)
        lines = []
        for cat in cats:
            if cat in NON_CASHFLOW:
                continue
            is_income = cat in INCOME_CATEGORIES
            if (kind == "income") != is_income:
                continue
            sign = 1 if is_income else -1
            c, p = sign * cur.get(cat, 0.0), sign * prev.get(cat, 0.0)
            avg = sum(sign * data[m].get(cat, 0.0) for m in have_history) / n_avg
            if not (round(c, 2) or round(p, 2) or round(avg, 2)):
                continue
            lines.append({"category": cat, "label": _category_label(cat), "amount": round(c, 2) + 0.0,
                          "prev": round(p, 2) + 0.0, "avg12": round(avg, 2) + 0.0})  # + 0.0 turns -0.0 into 0.0
        return sorted(lines, key=lambda l: (-l["amount"], -l["avg12"], l["label"]))

    income, expenses = section("income"), section("expense")
    ti, te = sum(l["amount"] for l in income), sum(l["amount"] for l in expenses)
    pi, pe = sum(l["prev"] for l in income), sum(l["prev"] for l in expenses)
    ai, ae = sum(l["avg12"] for l in income), sum(l["avg12"] for l in expenses)
    moved = []
    for cat in sorted(NON_CASHFLOW):
        rows = db.rows("""SELECT SUM(CASE WHEN t.amount<0 THEN -t.amount ELSE 0 END) o,
                                  SUM(CASE WHEN t.amount>0 THEN t.amount ELSE 0 END) i, COUNT(*) n
                           FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                           WHERE a.hidden=0 AND t.category=? AND substr(t.date,1,7)=?""", (cat, month))[0]
        if rows["n"]:
            moved.append({"category": cat, "out": round(rows["o"] or 0, 2), "in": round(rows["i"] or 0, 2), "count": rows["n"]})
    rate = lambda i, e: round((i - e) / i * 100, 1) if i > 0 else None
    return {
        "month": month, "scope": scope, "prev_month": prior12[-1], "avg_months": len(have_history),
        "income": income, "expenses": expenses, "moved": moved,
        "totals": {"income": round(ti, 2), "expenses": round(te, 2), "net": round(ti - te, 2), "savings_rate": rate(ti, te),
                   "prev_income": round(pi, 2), "prev_expenses": round(pe, 2), "prev_net": round(pi - pe, 2), "prev_savings_rate": rate(pi, pe),
                   "avg_income": round(ai, 2), "avg_expenses": round(ae, 2), "avg_net": round(ai - ae, 2), "avg_savings_rate": rate(ai, ae)},
        "closed": month in closed_set(),
        "partial": month == dt.date.today().strftime("%Y-%m"),
    }


# ------------------------------------------------------------------ balance sheet
GROUPS = [  # (key, title, side, account types)
    ("cash", "Cash", "asset", ("depository",)),
    ("investments", "Investments", "asset", ("investment",)),
    ("property", "House, vehicles and other assets", "asset", ("property", "other")),
    ("credit", "Credit cards", "liability", ("credit",)),
    ("loans", "Loans and other debts", "liability", ("loan",)),
]


def _balances_on(day: dt.date) -> dict[str, float]:
    """Each account's signed balance at the end of `day`: its latest snapshot on or before it."""
    return {r["account_id"]: r["balance"] for r in db.rows(
        """SELECT s.account_id, s.balance FROM snapshots s
           JOIN (SELECT account_id, MAX(date) d FROM snapshots WHERE date <= ? GROUP BY account_id) l
             ON l.account_id = s.account_id AND l.d = s.date""", (day.isoformat(),))}


def _sheet_on(day: dt.date, accts: list[dict]) -> dict:
    bal = _balances_on(day)
    groups = []
    for key, title, side, types in GROUPS:
        lines = []
        for a in accts:
            if a["type"] not in types or a["id"] not in bal or bal[a["id"]] is None:
                continue
            v = bal[a["id"]]
            if side == "asset" and a["type"] == "other" and v < 0:
                continue  # an "other" account below zero is a debt; counted in loans
            lines.append({"account_id": a["id"], "name": a["name"], "institution": a["institution"], "mask": a["mask"],
                          "amount": round(v if side == "asset" else -v, 2)})
        if key == "loans":
            lines += [{"account_id": a["id"], "name": a["name"], "institution": a["institution"], "mask": a["mask"],
                       "amount": round(-bal[a["id"]], 2)} for a in accts
                      if a["type"] == "other" and bal.get(a["id"]) is not None and bal[a["id"]] < 0]
        groups.append({"key": key, "title": title, "side": side, "lines": lines,
                       "total": round(sum(l["amount"] for l in lines), 2)})
    assets = sum(g["total"] for g in groups if g["side"] == "asset")
    liabs = sum(g["total"] for g in groups if g["side"] == "liability")
    return {"date": day.isoformat(), "groups": groups, "assets": round(assets, 2), "liabilities": round(liabs, 2),
            "net_worth": round(assets - liabs, 2)}


def balance_sheet(month: str) -> dict:
    """What you own and owe at the end of a month (or today, for this month), with the month
    before beside it and the month-end net worth for the year before."""
    month = _check_month(month)
    today = dt.date.today()
    end = min(_month_end(month), today)
    accts = db.rows("""SELECT a.id, a.name, a.mask, a.type, i.institution FROM accounts a
                       JOIN items i ON i.id=a.item_id WHERE a.hidden=0 ORDER BY a.name""")
    now, before = _sheet_on(end, accts), _sheet_on(_month_end(_shift(month, -1)), accts)
    prev_by_id = {l["account_id"]: l["amount"] for g in before["groups"] for l in g["lines"]}
    for g, pg in zip(now["groups"], before["groups"]):
        g["prev_total"] = pg["total"]
        for l in g["lines"]:
            l["prev"] = prev_by_id.get(l["account_id"])
    trend = []
    for i in range(12, -1, -1):
        m = _shift(month, -i)
        if _month_end(m) > today and m != today.strftime("%Y-%m"):
            continue
        s = _sheet_on(min(_month_end(m), today), accts)
        if s["assets"] or s["liabilities"]:
            trend.append({"month": m, "assets": s["assets"], "liabilities": s["liabilities"], "net_worth": s["net_worth"]})
    cash = next(g["total"] for g in now["groups"] if g["key"] == "cash")
    return {**now, "month": month, "partial": end == today and _month_end(month) != today,
            "prev": {"date": before["date"], "assets": before["assets"], "liabilities": before["liabilities"], "net_worth": before["net_worth"]},
            "change": round(now["net_worth"] - before["net_worth"], 2), "trend": trend,
            "debt_to_assets": round(now["liabilities"] / now["assets"] * 100, 1) if now["assets"] > 0 else None,
            "cash": cash, "closed": month in closed_set()}


# ------------------------------------------------------------------ 12-month statements
def _check_day(day) -> dt.date:
    try:
        d = dt.date.fromisoformat(str(day or "")[:10])
    except ValueError:
        raise LedgerError("Date should look like 2026-11-28")
    if d > dt.date.today():
        raise LedgerError("Pick today or a day before it")
    if d.year < 1990:
        raise LedgerError("Pick a date after 1990")
    return d


def year_before(d: dt.date) -> dt.date:
    """The same date a year earlier (Feb 29 becomes Feb 28)."""
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d.replace(year=d.year - 1, day=28)


def year_window(end: dt.date) -> tuple[dt.date, dt.date]:
    """The 12 months ending on `end`: the day after the same date a year earlier, through `end`."""
    return year_before(end) + dt.timedelta(days=1), end


def _range_lines(start: dt.date, end: dt.date, scope: str) -> dict[str, float]:
    biz = {"personal": " AND t.business_id IS NULL", "business": " AND t.business_id IS NOT NULL"}.get(scope, "")
    return {r["category"] or "Other": r["s"] for r in db.rows(
        f"""SELECT t.category, SUM(t.amount) s FROM tx_lines t JOIN accounts a ON a.id=t.account_id
            WHERE a.hidden=0 AND t.date BETWEEN ? AND ?{biz} GROUP BY t.category""",
        (start.isoformat(), end.isoformat()))}


def income_statement_year(end: str, scope: str = "all") -> dict:
    """Profit and loss for the 12 months ending on `end`, beside the 12 months before them,
    with each month's totals. Money moved between your own accounts is listed apart."""
    end_d = _check_day(end)
    scope = scope if scope in ("all", "personal", "business") else "all"
    start, _ = year_window(end_d)
    p_start, p_end = year_window(year_before(end_d))
    cur, prev = _range_lines(start, end_d, scope), _range_lines(p_start, p_end, scope)

    def section(kind: str) -> list[dict]:
        lines = []
        for cat in set(cur) | set(prev):
            if cat in NON_CASHFLOW or (kind == "income") != (cat in INCOME_CATEGORIES):
                continue
            sign = 1 if kind == "income" else -1
            c, p = round(sign * cur.get(cat, 0.0), 2) + 0.0, round(sign * prev.get(cat, 0.0), 2) + 0.0
            if not (c or p):
                continue
            lines.append({"category": cat, "label": _category_label(cat), "amount": c, "prev": p,
                          "monthly": round(c / 12, 2) + 0.0})
        return sorted(lines, key=lambda l: (-l["amount"], -l["prev"], l["label"]))

    income, expenses = section("income"), section("expense")
    ti, te = sum(l["amount"] for l in income), sum(l["amount"] for l in expenses)
    pi, pe = sum(l["prev"] for l in income), sum(l["prev"] for l in expenses)
    rate = lambda i, e: round((i - e) / i * 100, 1) if i > 0 else None

    biz = {"personal": " AND t.business_id IS NULL", "business": " AND t.business_id IS NOT NULL"}.get(scope, "")
    by_month: dict[str, dict] = {}
    for r in db.rows(f"""SELECT substr(t.date,1,7) m, t.category, SUM(t.amount) s FROM tx_lines t
                         JOIN accounts a ON a.id=t.account_id
                         WHERE a.hidden=0 AND t.date BETWEEN ? AND ?{biz} GROUP BY m, t.category""",
                     (start.isoformat(), end_d.isoformat())):
        if r["category"] in NON_CASHFLOW:
            continue
        m = by_month.setdefault(r["m"], {"income": 0.0, "expenses": 0.0})
        if r["category"] in INCOME_CATEGORIES:
            m["income"] += r["s"]
        else:
            m["expenses"] -= r["s"]
    closed = closed_set()
    months, m = [], start.strftime("%Y-%m")
    while m <= end_d.strftime("%Y-%m"):
        v = by_month.get(m, {"income": 0.0, "expenses": 0.0})
        first = dt.date.fromisoformat(m + "-01")
        months.append({"month": m, "income": round(v["income"], 2) + 0.0, "expenses": round(v["expenses"], 2) + 0.0,
                       "net": round(v["income"] - v["expenses"], 2) + 0.0, "savings_rate": rate(v["income"], v["expenses"]),
                       "partial": first < start or _month_end(m) > end_d,  # only some of its days are in the window
                       "closed": m in closed})
        m = _shift(m, 1)

    moved = []
    for cat in sorted(NON_CASHFLOW):
        r = db.rows("""SELECT SUM(CASE WHEN t.amount<0 THEN -t.amount ELSE 0 END) o,
                              SUM(CASE WHEN t.amount>0 THEN t.amount ELSE 0 END) i, COUNT(*) n
                       FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                       WHERE a.hidden=0 AND t.category=? AND t.date BETWEEN ? AND ?""",
                    (cat, start.isoformat(), end_d.isoformat()))[0]
        if r["n"]:
            moved.append({"category": cat, "out": round(r["o"] or 0, 2), "in": round(r["i"] or 0, 2), "count": r["n"]})
    first_tx = db.rows("SELECT MIN(date) d FROM transactions")[0]["d"]
    return {
        "end": end_d.isoformat(), "start": start.isoformat(), "prev_start": p_start.isoformat(), "prev_end": p_end.isoformat(),
        "scope": scope, "income": income, "expenses": expenses, "moved": moved, "months": months,
        "totals": {"income": round(ti, 2), "expenses": round(te, 2), "net": round(ti - te, 2), "savings_rate": rate(ti, te),
                   "prev_income": round(pi, 2), "prev_expenses": round(pe, 2), "prev_net": round(pi - pe, 2), "prev_savings_rate": rate(pi, pe),
                   "monthly_income": round(ti / 12, 2), "monthly_expenses": round(te / 12, 2), "monthly_net": round((ti - te) / 12, 2)},
        # history that starts partway through either window makes the comparison lopsided
        "short_history": bool(first_tx) and first_tx > start.isoformat(),
        "prev_short_history": not first_tx or first_tx > p_start.isoformat(),
        "closed_months": sum(1 for x in months if x["closed"]),
    }


def balance_sheet_year(end: str) -> dict:
    """What you own and owe on `end`, beside the same date a year earlier, with net worth at
    each month-end in between."""
    end_d = _check_day(end)
    before_d = year_before(end_d)
    accts = db.rows("""SELECT a.id, a.name, a.mask, a.type, i.institution FROM accounts a
                       JOIN items i ON i.id=a.item_id WHERE a.hidden=0 ORDER BY a.name""")
    now, before = _sheet_on(end_d, accts), _sheet_on(before_d, accts)
    prev_by_id = {l["account_id"]: l["amount"] for g in before["groups"] for l in g["lines"]}
    for g, pg in zip(now["groups"], before["groups"]):
        g["prev_total"] = pg["total"]
        for l in g["lines"]:
            l["prev"] = prev_by_id.get(l["account_id"])
    trend = [{"date": before_d.isoformat(), "assets": before["assets"], "liabilities": before["liabilities"], "net_worth": before["net_worth"]}]
    m = _shift(before_d.strftime("%Y-%m"), 0)
    while True:
        day = _month_end(m)
        if day >= end_d:
            break
        if day > before_d:
            s = _sheet_on(day, accts)
            trend.append({"date": day.isoformat(), "assets": s["assets"], "liabilities": s["liabilities"], "net_worth": s["net_worth"]})
        m = _shift(m, 1)
    trend.append({"date": end_d.isoformat(), "assets": now["assets"], "liabilities": now["liabilities"], "net_worth": now["net_worth"]})
    trend = [t for t in trend if t["assets"] or t["liabilities"]]
    cash = next(g["total"] for g in now["groups"] if g["key"] == "cash")
    return {**now, "end": end_d.isoformat(), "today": end_d == dt.date.today(),
            "prev": {"date": before["date"], "assets": before["assets"], "liabilities": before["liabilities"], "net_worth": before["net_worth"]},
            "change": round(now["net_worth"] - before["net_worth"], 2), "trend": trend,
            "debt_to_assets": round(now["liabilities"] / now["assets"] * 100, 1) if now["assets"] > 0 else None,
            "prev_debt_to_assets": round(before["liabilities"] / before["assets"] * 100, 1) if before["assets"] > 0 else None,
            "cash": cash}


# ------------------------------------------------------------------ month-end close
def _summary(month: str) -> dict:
    s = income_statement(month)["totals"]
    b = balance_sheet(month)
    return {"income": s["income"], "expenses": s["expenses"], "net": s["net"], "net_worth": b["net_worth"],
            "transactions": db.rows("SELECT COUNT(*) n FROM transactions WHERE substr(date,1,7)=?", (month,))[0]["n"]}


def close_status(months: int = 12) -> list[dict]:
    """The last `months` finished months, newest first, with what's worth checking before you close."""
    cur = dt.date.today().strftime("%Y-%m")
    closed = {r["month"]: r for r in db.rows("SELECT * FROM closed_months")}
    accts = db.rows("""SELECT a.id, a.name, a.type FROM accounts a WHERE a.hidden=0 AND a.manual=0
                       AND a.type IN ('depository','credit')""")
    rec = {r["account_id"]: r["d"] for r in db.rows(
        "SELECT account_id, MAX(statement_date) d FROM reconciliations WHERE status='done' GROUP BY account_id")}
    out = []
    for i in range(1, months + 1):
        m = _shift(cur, -i)
        stats = db.rows("""SELECT COUNT(*) n, SUM(pending) p, SUM(CASE WHEN category='Other' THEN 1 ELSE 0 END) other
                           FROM transactions t JOIN accounts a ON a.id=t.account_id
                           WHERE a.hidden=0 AND substr(t.date,1,7)=?""", (m,))[0]
        if not stats["n"] and m not in closed:
            continue
        end = _month_end(m).isoformat()
        # A statement closing a few days into the next month still covers most of this one
        unreconciled = [a["name"] for a in accts if (rec.get(a["id"]) or "") < (_month_end(m) - dt.timedelta(days=10)).isoformat()]
        row = {"month": m, "transactions": stats["n"], "pending": stats["p"] or 0, "uncategorized": stats["other"] or 0,
               "unreconciled": unreconciled, "closed": m in closed, "end": end}
        if m in closed:
            c = closed[m]
            row.update(closed_at=c["closed_at"], closed_by=c["closed_by"])
            then = json.loads(c["summary"] or "{}")
            row["at_close"] = then
            nowsum = _summary(m) if then else {}
            row["changed"] = bool(then) and any(round(nowsum.get(k) or 0, 2) != round(then.get(k) or 0, 2)
                                                for k in ("income", "expenses", "transactions"))
        out.append(row)
    return out


def close_month(month: str, by: str | None = None) -> dict:
    month = _check_month(month)
    if month >= dt.date.today().strftime("%Y-%m"):
        raise LedgerError("Only a month that has ended can be closed")
    with db.connect() as c:
        c.execute("INSERT OR REPLACE INTO closed_months (month, closed_by, summary) VALUES (?,?,?)",
                  (month, by, json.dumps(_summary(month))))
    return {"closed": month}


def reopen_month(month: str) -> dict:
    month = _check_month(month)
    with db.connect() as c:
        c.execute("DELETE FROM closed_months WHERE month=?", (month,))
    return {"reopened": month}


# ------------------------------------------------------------------ reconciliation
def _account(account_id: str) -> dict:
    a = db.rows("""SELECT a.*, i.institution FROM accounts a JOIN items i ON i.id=a.item_id WHERE a.id=?""", (account_id,))
    if not a:
        raise KeyError(account_id)
    if a[0]["manual"]:
        raise LedgerError("Only bank and card accounts can be reconciled")
    return a[0]


def _signed(acct: dict, v: float) -> float:
    """Statements show what you owe on a card or loan as a positive number."""
    return -abs(v) if acct["type"] in ("credit", "loan") else v


def _shown(acct: dict, v: float | None) -> float | None:
    return None if v is None else (-v if acct["type"] in ("credit", "loan") else v)


def _money(v, field: str) -> float:
    try:
        return round(float(str(v).replace("$", "").replace(",", "").strip()), 2)
    except (TypeError, ValueError):
        raise LedgerError(f"{field} should be a dollar amount")


def _norm(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name or "").lower())[:10]


def reconcile_state(account_id: str) -> dict:
    acct = _account(account_id)
    recs = db.rows("SELECT * FROM reconciliations WHERE account_id=? ORDER BY id DESC", (account_id,))
    opened = next((r for r in recs if r["status"] == "open"), None)
    last = next((r for r in recs if r["status"] == "done"), None)
    out = {"account": {"id": acct["id"], "name": acct["name"], "institution": acct["institution"], "mask": acct["mask"],
                       "type": acct["type"], "balance": acct["balance"], "owed": acct["type"] in ("credit", "loan")},
           "last": None, "open": None, "transactions": [],
           "history": [{"id": r["id"], "statement_date": r["statement_date"], "statement_balance": _shown(acct, r["statement_balance"]),
                        "difference": r["difference"], "finished": r["finished"]} for r in recs if r["status"] == "done"][:12]}
    if last:
        out["last"] = {"id": last["id"], "statement_date": last["statement_date"],
                       "statement_balance": _shown(acct, last["statement_balance"])}
    if not opened:
        # What a new statement would most likely look like: the month after the last one
        if last:
            d = dt.date.fromisoformat(last["statement_date"])
            out["suggest"] = {"statement_date": _month_end(_shift(d.strftime("%Y-%m"), 1)).isoformat()
                              if d == _month_end(d.strftime("%Y-%m")) else (d + dt.timedelta(days=30)).isoformat(),
                              "first": False}
        else:
            out["suggest"] = {"first": True}
        return out
    lo = opened["start_date"] or "0000-00-00"
    hi = (dt.date.fromisoformat(opened["statement_date"]) + dt.timedelta(days=10)).isoformat()
    txs = db.rows("""SELECT id, date, name, merchant, amount, pending, cleared, category FROM transactions
                     WHERE account_id=? AND reconciled_in IS NULL AND date >= ? AND date <= ?
                     ORDER BY date, id""", (account_id, lo, hi))
    seen: dict[tuple, list[dict]] = {}
    for t in txs:
        t["after"] = t["date"] > opened["statement_date"]
        t["cleared"] = bool(t["cleared"])
        seen.setdefault((round(t["amount"], 2), _norm(t["merchant"] or t["name"])), []).append(t)
    for group in seen.values():
        for t in group:
            t["possible_duplicate"] = any(o is not t and abs((dt.date.fromisoformat(o["date"]) - dt.date.fromisoformat(t["date"])).days) <= 2
                                          for o in group)
    cleared_sum = sum(t["amount"] for t in txs if t["cleared"])
    cleared_total = opened["beginning_balance"] + cleared_sum
    diff = round(opened["statement_balance"] - cleared_total, 2)
    out["open"] = {"id": opened["id"], "statement_date": opened["statement_date"], "start_date": opened["start_date"],
                   "beginning_balance": _shown(acct, opened["beginning_balance"]),
                   "statement_balance": _shown(acct, opened["statement_balance"]),
                   "cleared_balance": round(_shown(acct, cleared_total), 2),
                   "cleared_count": sum(1 for t in txs if t["cleared"]),
                   "deposits": round(sum(t["amount"] for t in txs if t["cleared"] and t["amount"] > 0), 2),
                   "withdrawals": round(-sum(t["amount"] for t in txs if t["cleared"] and t["amount"] < 0), 2),
                   "difference": round(-diff if acct["type"] in ("credit", "loan") else diff, 2)}
    out["transactions"] = txs
    return out


def start_reconcile(account_id: str, body: dict) -> dict:
    acct = _account(account_id)
    try:
        sdate = dt.date.fromisoformat(str(body.get("statement_date") or "")).isoformat()
    except ValueError:
        raise LedgerError("Enter the statement's closing date")
    if sdate > dt.date.today().isoformat():
        raise LedgerError("The statement date can't be in the future")
    ending = _signed(acct, _money(body.get("statement_balance"), "Ending balance"))
    last = db.rows("SELECT * FROM reconciliations WHERE account_id=? AND status='done' ORDER BY statement_date DESC LIMIT 1", (account_id,))
    start = None
    if last:
        if sdate <= last[0]["statement_date"]:
            raise LedgerError(f"This account is already reconciled through {last[0]['statement_date']}")
        beginning = last[0]["statement_balance"]
    else:
        beginning = _signed(acct, _money(body.get("beginning_balance"), "Beginning balance"))
        try:
            start = dt.date.fromisoformat(str(body.get("start_date") or "")).isoformat()
        except ValueError:
            raise LedgerError("Enter the first day the statement covers")
        if start > sdate:
            raise LedgerError("The statement starts after it ends")
    with db.connect() as c:
        c.execute("DELETE FROM reconciliations WHERE account_id=? AND status='open'", (account_id,))
        c.execute("""INSERT INTO reconciliations (account_id, start_date, statement_date, beginning_balance, statement_balance)
                     VALUES (?,?,?,?,?)""", (account_id, start, sdate, beginning, ending))
    return reconcile_state(account_id)


def _open(account_id: str) -> dict:
    r = db.rows("SELECT * FROM reconciliations WHERE account_id=? AND status='open'", (account_id,))
    if not r:
        raise LedgerError("Start a reconciliation first")
    return r[0]


def set_cleared(tx_id: str, cleared: bool) -> dict:
    with db.connect() as c:
        t = c.execute("SELECT reconciled_in FROM transactions WHERE id=?", (tx_id,)).fetchone()
        if not t:
            raise KeyError(tx_id)
        if t["reconciled_in"]:
            raise LedgerError("That transaction is already reconciled. Undo the reconciliation to change it.")
        c.execute("UPDATE transactions SET cleared=? WHERE id=?", (int(bool(cleared)), tx_id))
    return {"ok": True}


def clear_through(account_id: str, cleared: bool = True) -> dict:
    """Tick (or untick) every posted transaction up to the statement date."""
    r = _open(account_id)
    with db.connect() as c:
        n = c.execute("""UPDATE transactions SET cleared=? WHERE account_id=? AND reconciled_in IS NULL AND pending=0
                         AND date >= ? AND date <= ?""",
                      (int(cleared), account_id, r["start_date"] or "0000-00-00", r["statement_date"])).rowcount
    return {"changed": n}


def finish_reconcile(account_id: str, force: bool = False) -> dict:
    state = reconcile_state(account_id)
    o = state["open"]
    if not o:
        raise LedgerError("Start a reconciliation first")
    if round(o["difference"], 2) and not force:
        raise LedgerError(f"There's still a difference of ${abs(o['difference']):,.2f}. Find it, or finish anyway to note it.")
    ids = [t["id"] for t in state["transactions"] if t["cleared"]]
    with db.connect() as c:
        c.executemany("UPDATE transactions SET cleared=1, reconciled_in=? WHERE id=?", [(o["id"], i) for i in ids])
        if o["start_date"]:  # first statement: everything before it is taken as matching
            c.execute("UPDATE transactions SET cleared=1, reconciled_in=? WHERE account_id=? AND reconciled_in IS NULL AND date < ?",
                      (o["id"], account_id, o["start_date"]))
        c.execute("UPDATE reconciliations SET status='done', difference=?, finished=CURRENT_TIMESTAMP WHERE id=?",
                  (o["difference"], o["id"]))
    return {"reconciled": len(ids), "difference": o["difference"]}


def cancel_reconcile(account_id: str) -> dict:
    with db.connect() as c:
        c.execute("DELETE FROM reconciliations WHERE account_id=? AND status='open'", (account_id,))
    return {"ok": True}


def undo_reconcile(account_id: str) -> dict:
    """Undo the most recent finished reconciliation; its transactions stay ticked."""
    with db.connect() as c:
        r = c.execute("SELECT id FROM reconciliations WHERE account_id=? AND status='done' ORDER BY statement_date DESC LIMIT 1",
                      (account_id,)).fetchone()
        if not r:
            raise LedgerError("Nothing to undo")
        c.execute("UPDATE transactions SET reconciled_in=NULL WHERE reconciled_in=?", (r["id"],))
        c.execute("DELETE FROM reconciliations WHERE id=?", (r["id"],))
    return {"undone": r["id"]}


def reconcile_overview() -> list[dict]:
    """Each bank and card account with when it was last reconciled."""
    return db.rows("""SELECT a.id, a.name, a.mask, a.type, i.institution,
                             (SELECT MAX(statement_date) FROM reconciliations r WHERE r.account_id=a.id AND r.status='done') last,
                             EXISTS (SELECT 1 FROM reconciliations r WHERE r.account_id=a.id AND r.status='open') in_progress
                      FROM accounts a JOIN items i ON i.id=a.item_id
                      WHERE a.hidden=0 AND a.manual=0 AND a.type IN ('depository','credit','loan')
                      ORDER BY a.type, a.name""")


# ------------------------------------------------------------------ transfers
TRANSFER_WORDS = re.compile(r"transfer|xfer|trnsfr|payment|pymt|autopay|online banking|to sav|from chk|to chk|from sav|"
                            r"deposit from|withdrawal to|mobile pmt|epay|e-payment|ach (credit|debit)", re.I)
WINDOW_DAYS = 4


def _target_category(out_type: str, in_type: str) -> str | None:
    types = {out_type, in_type}
    if "credit" in types:
        return "Credit Card Payment"
    if "investment" in types:
        return "Investments"
    if "loan" in types:
        return None  # a loan payment is part interest, which is a real expense; leave it to you
    return "Transfer"


def _candidates() -> list[dict]:
    txs = db.rows("""SELECT t.id, t.account_id, t.date, t.name, t.merchant, t.amount, t.category, t.category_source,
                            a.type acct_type, a.name account_name
                     FROM transactions t JOIN accounts a ON a.id=t.account_id
                     WHERE t.pending=0 AND a.hidden=0 AND a.type != 'property'
                       AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=t.id)
                       AND NOT EXISTS (SELECT 1 FROM transfer_pairs p WHERE p.out_id=t.id OR p.in_id=t.id)
                       AND NOT EXISTS (SELECT 1 FROM closed_months m WHERE m.month=substr(t.date,1,7))
                       AND t.date >= ?""", ((dt.date.today() - dt.timedelta(days=730)).isoformat(),))
    by_amt: dict[float, list[dict]] = {}
    for t in txs:
        if t["amount"] > 0:
            by_amt.setdefault(round(t["amount"], 2), []).append(t)
    pairs = []
    for o in txs:
        if o["amount"] >= 0:
            continue
        od = dt.date.fromisoformat(o["date"])
        for i in by_amt.get(round(-o["amount"], 2), []):
            if i["account_id"] == o["account_id"]:
                continue
            gap = abs((dt.date.fromisoformat(i["date"]) - od).days)
            if gap <= WINDOW_DAYS:
                pairs.append({"out": o, "in": i, "gap": gap})
    return pairs


def _is_clear(p: dict, count_out: int, count_in: int) -> bool:
    o, i = p["out"], p["in"]
    if count_out != 1 or count_in != 1:
        return False
    if "user" in (o["category_source"], i["category_source"]):
        return False  # you chose a category by hand; ask instead
    if i["category"] in INCOME_CATEGORIES and i["category_source"] in ("keyword", "rule"):
        return False  # looks like a paycheck or client payment
    return _looks_like_transfer(o) or _looks_like_transfer(i)


def _looks_like_transfer(t: dict) -> bool:
    return t["category"] in NON_CASHFLOW or bool(TRANSFER_WORDS.search(f"{t['name']} {t['merchant'] or ''}"))


def _worth_asking(o: dict, i: dict) -> bool:
    """Skip coincidences between two transactions that each already have a confident category,
    like a paycheck and a store charge of the same amount."""
    return _looks_like_transfer(o) or _looks_like_transfer(i) or "default" in (o["category_source"], i["category_source"])


def find_transfers(apply: bool = True) -> dict:
    """Marks clear transfer pairs and returns the ones that need a yes or no from you."""
    from . import settings
    if not settings.on("transfers"):
        return {"matched": 0, "suggestions": []}
    pairs = _candidates()
    n_out, n_in = {}, {}
    for p in pairs:
        n_out[p["out"]["id"]] = n_out.get(p["out"]["id"], 0) + 1
        n_in[p["in"]["id"]] = n_in.get(p["in"]["id"], 0) + 1
    matched, suggestions, used = 0, [], set()
    for p in sorted(pairs, key=lambda p: p["gap"]):
        o, i = p["out"], p["in"]
        target = _target_category(o["acct_type"], i["acct_type"])
        if not target:
            continue
        both_done = o["category"] in NON_CASHFLOW and i["category"] in NON_CASHFLOW
        if apply and (both_done or _is_clear(p, n_out[o["id"]], n_in[i["id"]])) and o["id"] not in used and i["id"] not in used:
            _link(o, i, target, "matched")
            used.update((o["id"], i["id"]))
            matched += 1
        elif o["id"] not in used and i["id"] not in used and _worth_asking(o, i):
            suggestions.append({"out_id": o["id"], "in_id": i["id"], "amount": round(-o["amount"], 2), "category": target,
                                "out": {k: o[k] for k in ("date", "name", "merchant", "category", "account_name")},
                                "in": {k: i[k] for k in ("date", "name", "merchant", "category", "account_name")},
                                "ambiguous": n_out[o["id"]] > 1 or n_in[i["id"]] > 1})
    return {"matched": matched, "suggestions": suggestions[:50]}


def _link(o: dict, i: dict, target: str, status: str) -> None:
    """Records the pair. A matched side that isn't already a transfer-type category becomes one;
    a side you already put in Transfer, Credit Card Payment or Investments is left as it is."""
    with db.connect() as c:
        if status == "matched":
            for t in (o, i):
                if t["category"] not in NON_CASHFLOW:
                    c.execute("UPDATE transactions SET category=?, category_source='transfer' WHERE id=?", (target, t["id"]))
        c.execute("INSERT OR REPLACE INTO transfer_pairs (out_id, in_id, status) VALUES (?,?,?)", (o["id"], i["id"], status))


def decide_transfer(out_id: str, in_id: str, confirm: bool) -> dict:
    rows = {r["id"]: r for r in db.rows("""SELECT t.*, a.type acct_type FROM transactions t JOIN accounts a ON a.id=t.account_id
                                            WHERE t.id IN (?,?)""", (out_id, in_id))}
    if len(rows) != 2:
        raise KeyError(out_id)
    o, i = rows[out_id], rows[in_id]
    if confirm and (is_locked(o["date"]) or is_locked(i["date"])):
        raise LedgerError(locked_message(o["date"] if is_locked(o["date"]) else i["date"]))
    target = _target_category(o["acct_type"], i["acct_type"]) or "Transfer"
    _link(o, i, target, "matched" if confirm else "dismissed")
    return {"ok": True, "category": target if confirm else None}


def unmatch_transfer(tx_id: str) -> dict:
    """Forget a pair so its two sides are treated as ordinary transactions again."""
    from . import categorize
    with db.connect() as c:
        p = c.execute("SELECT * FROM transfer_pairs WHERE out_id=? OR in_id=?", (tx_id, tx_id)).fetchone()
        if not p:
            raise KeyError(tx_id)
        c.execute("INSERT OR REPLACE INTO transfer_pairs (out_id, in_id, status) VALUES (?,?, 'dismissed')", (p["out_id"], p["in_id"]))
        rules = categorize.load_rules(c)
        for t in c.execute("SELECT * FROM transactions WHERE id IN (?,?) AND category_source='transfer'", (p["out_id"], p["in_id"])).fetchall():
            cat, src = categorize.categorize(t["name"], t["merchant"], t["amount"], t["plaid_category"], rules, t["account_id"])
            c.execute("UPDATE transactions SET category=?, category_source=? WHERE id=?", (cat, src, t["id"]))
    return {"ok": True}
