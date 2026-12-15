"""Cash flow forecast: your checking balance projected 30 to 90 days out.

The projection starts from today's balance and adds, day by day:
  - paychecks and other income that arrive on a schedule (found in your transactions),
  - bills from the Bills tab that are paid from these accounts (or from no account in particular),
  - the next estimated tax payment, when the tax helper is on,
  - anything you add yourself (a bonus, a big purchase, a tax refund),
  - "everyday" money: everything else that moved in or out over the last 90 days, spread evenly
    (cash spending, transfers to savings or investing, Zelle, ...).

Card purchases show up through the card's bill (the payment from checking), not one by one.
The lowest day is compared with your cushion (Settings), and an alert is raised when the
next 30 days dip below it.
"""
import datetime as dt
import statistics
from collections import defaultdict

from . import bills, db, settings
from .bills import merchant_key
from .categorize import INCOME_CATEGORIES
from .dates import fmt_date

SCHEMA = """
CREATE TABLE IF NOT EXISTS forecast_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    name TEXT NOT NULL,
    amount REAL NOT NULL,          -- + money in, - money out
    repeat TEXT DEFAULT 'once',    -- once | monthly
    account_scope TEXT DEFAULT 'checking'
);
"""
LOOKBACK = 90


def init(c) -> None:
    c.executescript(SCHEMA)


def cash_accounts(scope: str = "checking") -> list[dict]:
    accts = db.rows("SELECT id, name, subtype, balance FROM accounts WHERE type='depository' AND hidden=0 ORDER BY name")
    if scope == "checking":
        chk = [a for a in accts if (a["subtype"] or "").lower() in ("checking", "paypal", "cash management", "prepaid")]
        return chk or accts
    return accts


def _income_sources(acct_ids: list[str], today: dt.date) -> tuple[list[dict], list[dict]]:
    """Regular income into these accounts: (sources with a schedule, irregular ones left out)."""
    if not acct_ids:
        return [], []
    marks = ",".join("?" * len(acct_ids))
    cats = ",".join("?" * len(INCOME_CATEGORIES))
    rows = db.rows(f"""SELECT id, date, name, merchant, amount FROM transactions
                       WHERE account_id IN ({marks}) AND amount > 0 AND pending=0 AND category IN ({cats}) AND date > ?
                       ORDER BY date""", (*acct_ids, *INCOME_CATEGORIES, (today - dt.timedelta(days=120)).isoformat()))
    groups = defaultdict(list)
    for r in rows:
        groups[merchant_key(r["merchant"] or r["name"])].append(r)
    found, irregular = [], []
    from .subscriptions import nice_name
    for key, txs in groups.items():
        dates = [dt.date.fromisoformat(t["date"]) for t in txs]
        amounts = [t["amount"] for t in txs]
        base = {"key": key, "name": nice_name(txs[-1]["merchant"] or txs[-1]["name"]), "count": len(txs),
                "amount": round(statistics.median(amounts[-4:]), 2), "last": txs[-1]["date"],
                "varies": len(amounts) > 1 and statistics.pstdev(amounts[-4:]) / max(statistics.mean(amounts[-4:]), 1) > 0.15,
                "ids": {t["id"] for t in txs}}
        sched = _schedule(dates, today)
        if sched and len(txs) >= 3:
            found.append({**base, **sched})
        else:
            irregular.append({**base, "per_month": round(sum(amounts) / 4, 2)})
    return found, irregular


def _schedule(dates: list[dt.date], today: dt.date) -> dict | None:
    """Monthly on fixed days (1st and 15th), or every 7 or 14 days."""
    if len(dates) < 3:
        return None
    months = {(d.year, d.month) for d in dates}
    recent_months = {((today.replace(day=1) - dt.timedelta(days=31 * i)).year, (today.replace(day=1) - dt.timedelta(days=31 * i)).month) for i in range(1, 4)}
    # Cluster days of the month that are within 3 days of each other (weekends shift paydays)
    doms = sorted(d.day for d in dates)
    clusters: list[list[int]] = []
    for x in doms:
        if clusters and x - clusters[-1][-1] <= 3:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    if len(clusters) <= 2:
        days = [round(statistics.median(c)) for c in clusters]
        hits = sum(1 for m in recent_months if m in months)
        per_month = len(dates) / max(len(months), 1)
        if hits >= 2 and per_month <= len(days) + 0.5:
            return {"cadence": "monthly", "days": days, "label": " and ".join(_ordinal(d) for d in days) + " of the month"}
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    med = statistics.median(gaps)
    span = max((today - dates[0]).days, 1)
    for step, label in ((7, "weekly"), (14, "every 2 weeks")):
        steady = sum(abs(g - step) <= 2 for g in gaps) / len(gaps) >= 0.7
        if abs(med - step) <= 1 and steady and len(dates) >= 0.75 * span / step:
            return {"cadence": "days", "step": step, "label": label, "anchor": dates[-1].isoformat()}
    return None


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _income_dates(src: dict, start: dt.date, end: dt.date) -> list[dt.date]:
    out = []
    if src["cadence"] == "monthly":
        d = start.replace(day=1)
        while d <= end:
            for day in src["days"]:
                last = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
                x = d.replace(day=min(day, last.day))
                if start < x <= end and x.isoformat() > src["last"]:
                    out.append(x)
            d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    else:
        x = dt.date.fromisoformat(src["anchor"]) + dt.timedelta(days=src["step"])
        while x <= end:
            if x > start:
                out.append(x)
            x += dt.timedelta(days=src["step"])
    return sorted(out)


def _bill_events(acct_ids: set[str], all_cash: set[str], start: dt.date, end: dt.date) -> tuple[list[dict], set[str], list[str]]:
    events, matched_ids, skipped = [], set(), []
    rep = bills.report()["bills"]
    for b in rep:
        if b["account_id"] and b["account_id"] not in acct_ids:
            continue  # paid by card or from another account: it reaches checking through that account
        amount = b["typical"]
        if not amount:
            skipped.append(b["name"])
            continue
        due = dt.date.fromisoformat(b["next_due"] if b["state"] == "paid" else b["due"])
        if due <= start:  # overdue or due today and not paid yet: expect it tomorrow
            due = start + dt.timedelta(days=1)
        n = 0
        while due <= end and n < 60:
            events.append({"date": due.isoformat(), "name": b["name"], "amount": -round(amount, 2), "kind": "bill",
                           "autopay": bool(b["autopay"]), "ref": b["id"]})
            due = bills.occurrences(b, due)[1]
            n += 1
        if b["match"]:
            for t in bills._payments(b, start - dt.timedelta(days=LOOKBACK)):
                matched_ids.add(t["id"])
    return events, matched_ids, skipped


def _tax_events(start: dt.date, end: dt.date) -> tuple[list[dict], set[str]]:
    if not (settings.on("taxes") and settings.on("business")):
        return [], set()
    from . import taxes
    try:
        est = taxes.estimate(start.year if start.month > 1 or start.day > 15 else start.year - 1)
    except Exception as e:  # a tax problem must never break the forecast
        print("tax estimate failed:", e)
        return [], set()
    out = []
    for q in est["quarters"]:
        due = dt.date.fromisoformat(q["due"])
        if start < due <= end and q["owed_now"] > 0.5:
            out.append({"date": q["due"], "name": f"Estimated tax, {q['label']}", "amount": -q["owed_now"], "kind": "tax", "ref": q["label"]})
    return out, {p["transaction_id"] for p in est["payments"] if p.get("transaction_id")}


def _manual_events(scope: str, start: dt.date, end: dt.date) -> list[dict]:
    out = []
    for it in db.rows("SELECT * FROM forecast_items WHERE account_scope=? OR ?='all'", (scope, scope)):
        d = dt.date.fromisoformat(it["date"])
        n = 0
        while d <= end and n < 40:
            if d > start or (d == start and it["repeat"] == "once"):
                out.append({"date": max(d, start + dt.timedelta(days=1)).isoformat(), "name": it["name"], "amount": it["amount"],
                            "kind": "yours", "ref": it["id"], "repeat": it["repeat"]})
            if it["repeat"] != "monthly":
                break
            y, m = divmod(d.year * 12 + d.month, 12)
            first = dt.date(y, m + 1, 1)
            last = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
            d = first.replace(day=min(dt.date.fromisoformat(it["date"]).day, last.day))
            n += 1
    return out


def forecast(days: int = 60, scope: str = "checking", today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    days = min(max(days, 7), 180)
    end = today + dt.timedelta(days=days)
    accts = cash_accounts(scope)
    ids = [a["id"] for a in accts]
    all_cash = {a["id"] for a in cash_accounts("all")}
    start_balance = round(sum(a["balance"] or 0 for a in accts), 2)

    sources, irregular = _income_sources(ids, today)
    events = []
    income_ids = set()
    for s in sources:
        income_ids |= s["ids"]
        for d in _income_dates(s, today, end):
            events.append({"date": d.isoformat(), "name": s["name"], "amount": s["amount"], "kind": "income", "varies": s["varies"]})
    bill_ev, bill_ids, skipped = _bill_events(set(ids), all_cash, today, end)
    tax_ev, tax_ids = _tax_events(today, end)
    events += bill_ev + tax_ev + _manual_events(scope, today, end)

    # Everyday money: what moved in these accounts over the last 90 days that the events above don't cover
    since = today - dt.timedelta(days=LOOKBACK)
    drift = 0.0
    if ids:
        marks = ",".join("?" * len(ids))
        for t in db.rows(f"SELECT id, amount FROM transactions WHERE account_id IN ({marks}) AND pending=0 AND date > ? AND date <= ?",
                         (*ids, since.isoformat(), today.isoformat())):
            if t["id"] not in income_ids and t["id"] not in bill_ids and t["id"] not in tax_ids:
                drift += t["amount"]
    first = db.rows("SELECT MIN(date) d FROM transactions")[0]["d"]
    span = min(LOOKBACK, max((today - dt.date.fromisoformat(first)).days, 1)) if first else LOOKBACK
    per_day = round(drift / span, 2)

    by_day = defaultdict(list)
    for e in events:
        by_day[e["date"]].append(e)
    dates, balance, lows = [], [], []
    bal = start_balance
    floor = float(settings.get("forecast_floor") or 0)
    low = {"date": today.isoformat(), "balance": start_balance}
    for i in range(days + 1):
        d = today + dt.timedelta(days=i)
        if i:
            bal += per_day
            for e in sorted(by_day.get(d.isoformat(), []), key=lambda e: -e["amount"]):
                bal += e["amount"]
                e["balance_after"] = round(bal, 2)
        dates.append(d.isoformat())
        balance.append(round(bal, 2))
        if bal < low["balance"]:
            low = {"date": d.isoformat(), "balance": round(bal, 2)}
        if bal < floor:
            lows.append(d.isoformat())
    events.sort(key=lambda e: (e["date"], -e["amount"]))
    inflow = sum(e["amount"] for e in events if e["amount"] > 0)
    outflow = -sum(e["amount"] for e in events if e["amount"] < 0)
    return {
        "today": today.isoformat(), "days": days, "scope": scope,
        "accounts": [{"id": a["id"], "name": a["name"], "balance": a["balance"]} for a in accts],
        "start_balance": start_balance, "end_balance": balance[-1],
        "dates": dates, "balance": balance, "floor": floor,
        "low": low, "first_below": lows[0] if lows else None, "days_below": len(lows),
        "events": events, "everyday_per_day": per_day,
        "totals": {"in": round(inflow, 2), "out": round(outflow, 2), "everyday": round(per_day * days, 2)},
        "income_sources": [{k: v for k, v in s.items() if k != "ids"} for s in sources],
        "irregular_income": [{k: v for k, v in s.items() if k != "ids"} for s in irregular],
        "bills_without_amount": skipped,
        "items": db.rows("SELECT * FROM forecast_items ORDER BY date"),
    }


def add_item(body: dict) -> int:
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Give it a name, e.g. Bonus or New tires")
    try:
        amount = round(float(str(body.get("amount", "")).replace("$", "").replace(",", "")), 2)
    except ValueError:
        raise ValueError("Enter an amount: positive for money in, negative for money out")
    if not amount:
        raise ValueError("Enter an amount: positive for money in, negative for money out")
    try:
        d = dt.date.fromisoformat(body.get("date") or "").isoformat()
    except ValueError:
        raise ValueError("Pick a date")
    repeat = "monthly" if body.get("repeat") == "monthly" else "once"
    scope = "all" if body.get("scope") == "all" else "checking"
    with db.connect() as c:
        return c.execute("INSERT INTO forecast_items (date, name, amount, repeat, account_scope) VALUES (?,?,?,?,?)",
                         (d, name, amount, repeat, scope)).lastrowid


def remove_item(item_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM forecast_items WHERE id=?", (item_id,))


def alert_candidates(today: dt.date) -> list[dict]:
    f = forecast(30, "checking", today)
    if not f["first_below"] or not f["accounts"]:
        return []
    d = dt.date.fromisoformat(f["low"]["date"])
    first = dt.date.fromisoformat(f["first_below"])
    names = ", ".join(a["name"] for a in f["accounts"])
    return [{"kind": "forecast", "key": f"forecast:{first.isocalendar()[0]}-{first.isocalendar()[1]}", "level": "bad" if f["low"]["balance"] < 0 else "warn",
             "title": f"{names} could drop to ${f['low']['balance']:,.0f} on {fmt_date(d, '%b %-d')}",
             "body": f"Forecast goes below your ${f['floor']:,.0f} cushion on {fmt_date(first, '%b %-d')}. Move money or shift a bill before then.",
             "view": "plan"}]
