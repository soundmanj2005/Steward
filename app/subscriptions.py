"""Subscriptions and other recurring charges, found in your transactions.

A merchant counts as recurring when its charges come at a steady rhythm (weekly, monthly,
quarterly or yearly). Each one shows what it costs a year, when it last charged, when it
should charge next, and whether the price changed. You can mark one as cancelled (so a
new charge raises an alert) or as not a subscription (hidden).
"""
import datetime as dt
import re
import statistics
from collections import defaultdict

from . import db
from .bills import merchant_key

# Spending that repeats but isn't a subscription, or that Bills already covers as a loan
SKIP = {"Groceries", "Restaurants", "Coffee", "Gas & Fuel", "Shopping", "Transfer", "Investments", "Income",
        "Paycheck", "Credit Card Payment", "Loan Payment", "Housing", "Travel", "Taxes"}
CADENCES = [  # name, typical days, allowed range, per year
    ("weekly", 7, (5, 9), 52), ("monthly", 30.4, (26, 35), 12),
    ("quarterly", 91, (82, 100), 4), ("yearly", 365, (340, 390), 1),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS subscription_marks (
    key TEXT PRIMARY KEY,         -- the merchant key the charges were grouped by
    status TEXT NOT NULL,         -- cancelled | ignore | keep
    note TEXT,
    marked TEXT DEFAULT (date('now'))
);
"""


def init(c) -> None:
    c.executescript(SCHEMA)


def _cadence(dates: list[dt.date]):
    if len(dates) < 2:
        return None
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    med = statistics.median(gaps)
    for name, days, (lo, hi), per_year in CADENCES:
        if lo <= med <= hi:
            steady = sum(lo <= g <= hi for g in gaps) / len(gaps)
            return (name, days, per_year) if steady >= 0.6 else None
    return None


def nice_name(raw: str) -> str:
    """NETFLIX.COM -> Netflix, HULU 877-8244858 -> Hulu, SPOTIFY USA -> Spotify Usa."""
    words = [w for w in re.split(r"[\s*#]+", raw) if w and not any(ch.isdigit() for ch in w)]
    words = [re.sub(r"\.(com|net|org|tv)$", "", w, flags=re.I) for w in words]
    return " ".join(w if len(w) <= 3 and w.isupper() and w not in ("USA",) else w.title() for w in words)[:60] or raw.title()[:60]


def detect(today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    since = today - dt.timedelta(days=400)
    rows = db.rows("""SELECT t.id, t.date, t.name, t.amount, t.category, t.account_id, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                      JOIN accounts a ON a.id=t.account_id
                      WHERE t.amount < 0 AND t.date >= ? AND t.pending = 0 AND a.hidden = 0 ORDER BY t.date""",
                   (since.isoformat(),))
    groups = defaultdict(list)
    for r in rows:
        if r["category"] not in SKIP:
            groups[merchant_key(r["name"])].append(r)
    marks = {m["key"]: m for m in db.rows("SELECT * FROM subscription_marks")}
    bills = db.rows("SELECT id, name, match FROM bills WHERE match IS NOT NULL")
    out = []
    for key, txs in groups.items():
        # one charge per day at most (a refund and recharge on the same day would skew the rhythm)
        by_day = {}
        for t in txs:
            by_day.setdefault(t["date"], t)
        txs = list(by_day.values())
        dates = [dt.date.fromisoformat(t["date"]) for t in txs]
        cad = _cadence(dates)
        if not cad:
            continue
        name, days, per_year = cad
        if len(txs) < (2 if name == "yearly" else 3):
            continue
        amounts = [-t["amount"] for t in txs]
        recent = amounts[-3:]
        if statistics.mean(recent) and statistics.pstdev(recent) / statistics.mean(recent) > 0.25:
            continue  # amount jumps around: a store you shop at often, not a subscription
        last = txs[-1]
        last_d = dates[-1]
        expected = last_d + dt.timedelta(days=round(days))
        late = (today - expected).days
        mark = marks.get(key)
        active = late <= max(days * 0.5, 7)
        # A price change: the amount held steady, then moved to a new steady (or latest) amount.
        # Bills that vary every month (electric, water) never count.
        cents = [round(a, 2) for a in amounts]
        varies = len(set(cents[-6:])) > 2
        change = None
        if not varies:
            i = len(cents) - 1
            while i > 0 and cents[i - 1] == cents[-1]:
                i -= 1
            if i > 0 and len(set(cents[max(0, i - 2):i])) == 1 and abs(cents[-1] / cents[i - 1] - 1) >= 0.01:
                change = {"from": cents[i - 1], "to": cents[-1], "date": txs[i]["date"],
                          "percent": round((cents[-1] / cents[i - 1] - 1) * 100, 1)}
        bill = next((b for b in bills if b["match"] in key or key in b["match"]), None)
        status = mark["status"] if mark else ("active" if active else "stopped")
        if mark and mark["status"] == "cancelled" and last_d.isoformat() > mark["marked"]:
            status = "charged_after_cancel"
        out.append({
            "key": key, "name": nice_name(last["name"]), "category": last["category"], "cadence": name,
            "amount": round(-last["amount"], 2), "yearly": round(-last["amount"] * per_year, 2),
            "monthly": round(-last["amount"] * per_year / 12, 2),
            "last_date": last["date"], "next_date": expected.isoformat() if status in ("active", "keep") else None,
            "first_date": txs[0]["date"], "count": len(txs), "account": last["account"],
            "change": change, "varies": varies, "status": status, "note": mark["note"] if mark else None,
            "bill_id": bill["id"] if bill else None,
            "history": [{"date": t["date"], "amount": round(-t["amount"], 2)} for t in reversed(txs[-12:])],
        })
    return out


def report() -> dict:
    subs = detect()
    shown = [s for s in subs if s["status"] != "ignore"]
    live = [s for s in shown if s["status"] in ("active", "keep", "charged_after_cancel")]
    order = {"charged_after_cancel": 0, "active": 1, "keep": 1, "stopped": 2, "cancelled": 3}
    shown.sort(key=lambda s: (order.get(s["status"], 4), -s["yearly"]))
    return {
        "subscriptions": shown,
        "hidden": len(subs) - len(shown),
        "totals": {
            "monthly": round(sum(s["monthly"] for s in live), 2),
            "yearly": round(sum(s["yearly"] for s in live), 2),
            "count": len(live),
            "increases": sum(1 for s in live if s["change"] and s["change"]["to"] > s["change"]["from"]),
        },
    }


def mark(key: str, status: str, note: str | None = None) -> None:
    if status not in ("cancelled", "ignore", "keep", "clear"):
        raise ValueError("Unknown choice")
    with db.connect() as c:
        if status == "clear":
            c.execute("DELETE FROM subscription_marks WHERE key=?", (key,))
        else:
            c.execute("""INSERT INTO subscription_marks (key, status, note, marked) VALUES (?,?,?, date('now'))
                         ON CONFLICT(key) DO UPDATE SET status=excluded.status, note=excluded.note, marked=excluded.marked""",
                      (key[:80], status, (note or "").strip()[:200] or None))
