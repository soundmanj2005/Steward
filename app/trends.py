"""Trends: everything that repeats in your money, and how your spending moves over time.

Recurring transactions are found the same way Subscriptions finds them (grouped by
merchant, at a steady rhythm), but this looks wider: paychecks and other money coming in,
bills whose amount changes every month (electric, water), loan payments and rent, as well
as subscriptions. Money moved between your own accounts is left out so nothing counts twice.

The spending trend is the last 12 months of spending, split into the part that repeats
and the part that doesn't, with each category compared with its own normal.
"""
import datetime as dt
import statistics
from collections import defaultdict

from . import db
from .bills import merchant_key
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW
from .subscriptions import nice_name

# name, label, typical days, allowed range of the middle gap, times per year
CADENCES = [
    ("weekly", "Every week", 7, (5, 9), 52),
    ("biweekly", "Every 2 weeks", 14, (12, 17), 26),
    ("monthly", "Every month", 30.4, (26, 35), 12),
    ("quarterly", "Every 3 months", 91, (82, 100), 4),
    ("yearly", "Every year", 365, (340, 390), 1),
]
# Places you shop often but not on a schedule. They only count as recurring when the
# amount is nearly the same each time (a meal plan, a weekly class paid at the same shop).
EVERYDAY = {"Groceries", "Restaurants", "Coffee", "Gas & Fuel", "Shopping", "Travel", "Entertainment"}


def _cadence(dates: list[dt.date]):
    if len(dates) < 2:
        return None
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    med = statistics.median(gaps)
    for c in CADENCES:
        lo, hi = c[3]
        if lo <= med <= hi:
            steady = sum(lo <= g <= hi for g in gaps) / len(gaps)
            return c if steady >= 0.6 else None
    return None


def _add_days(d: dt.date, cad) -> dt.date:
    if cad[0] in ("monthly", "quarterly", "yearly"):  # keep the same day of the month
        step = {"monthly": 1, "quarterly": 3, "yearly": 12}[cad[0]]
        y, m = divmod(d.year * 12 + d.month - 1 + step, 12)
        day = d.day
        while True:
            try:
                return dt.date(y, m + 1, day)
            except ValueError:
                day -= 1
    return d + dt.timedelta(days=cad[2])


def recurring(today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    since = today - dt.timedelta(days=400)
    rows = db.rows("""SELECT t.date, t.name, t.amount, t.category, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account, a.type acct_type FROM transactions t
                      JOIN accounts a ON a.id=t.account_id
                      WHERE t.date >= ? AND t.pending = 0 AND a.hidden = 0 AND t.amount != 0 ORDER BY t.date""",
                   (since.isoformat(),))
    groups = defaultdict(list)
    for r in rows:
        if r["category"] in NON_CASHFLOW:
            continue
        if r["amount"] > 0 and r["acct_type"] in ("credit", "loan"):
            continue  # a payment arriving on a card or loan is money moving, not income
        groups[(merchant_key(r["name"]), "in" if r["amount"] > 0 else "out")].append(r)
    ignored = {m["key"] for m in db.rows("SELECT key FROM subscription_marks WHERE status='ignore'")}
    out = []
    for (key, direction), txs in groups.items():
        if direction == "out" and key in ignored:
            continue
        by_day = {}
        for t in txs:  # one per day; two paychecks the same day add up
            if t["date"] in by_day:
                by_day[t["date"]] = {**by_day[t["date"]], "amount": by_day[t["date"]]["amount"] + t["amount"]}
            else:
                by_day[t["date"]] = dict(t)
        txs = list(by_day.values())
        dates = [dt.date.fromisoformat(t["date"]) for t in txs]
        cad = _cadence(dates)
        if not cad or len(txs) < (2 if cad[0] == "yearly" else 3):
            continue
        amounts = [abs(t["amount"]) for t in txs]
        recent = amounts[-6:]
        avg = statistics.mean(recent)
        spread = statistics.pstdev(recent) / avg if avg else 1
        last = txs[-1]
        category = last["category"]
        if direction == "out" and category in EVERYDAY and spread > 0.1:
            continue
        if spread > 0.5:
            continue  # amounts all over the place: not a pattern worth predicting
        expected = _add_days(dates[-1], cad)
        late = (today - expected).days
        active = late <= max(cad[2] * 0.5, 7)
        # Is the amount creeping up or down? Compare the first few charges with the last few.
        early = statistics.mean(amounts[:3])
        change = round((statistics.mean(amounts[-3:]) / early - 1) * 100, 1) if early and len(amounts) >= 4 else None
        typical = round(statistics.median(recent), 2)
        out.append({
            "key": key, "name": nice_name(last["name"]), "direction": direction, "category": category,
            "cadence": cad[0], "cadence_label": cad[1],
            "amount": typical, "last_amount": round(amounts[-1], 2),
            "low": round(min(recent), 2), "high": round(max(recent), 2), "varies": spread > 0.03,
            "monthly": round(typical * cad[4] / 12, 2), "yearly": round(typical * cad[4], 2),
            "first_date": txs[0]["date"], "last_date": last["date"],
            "next_date": expected.isoformat() if active else None,
            "status": ("late" if late > 2 else "active") if active else "stopped",
            "count": len(txs), "account": last["account"], "change": change,
            "history": [{"date": t["date"], "amount": round(abs(t["amount"]), 2)} for t in txs[-12:]],
        })
    out.sort(key=lambda r: (r["status"] == "stopped", r["direction"] != "in", -r["monthly"]))
    return out


def _months(today: dt.date, n: int) -> list[str]:
    out = []
    for i in range(n - 1, -1, -1):
        y, m = divmod(today.year * 12 + today.month - 1 - i, 12)
        out.append(f"{y:04d}-{m + 1:02d}")
    return out


def spending_trend(items: list[dict], today: dt.date | None = None, months: int = 12) -> dict:
    """Spending per month for the last `months` months (this month so far is the last one),
    split into recurring and everything else, plus each category against its normal."""
    from .business import personal_only_sql
    today = today or dt.date.today()
    keys = _months(today, months)
    rec_keys = {r["key"] for r in items if r["direction"] == "out"}
    per = {k: {"month": k, "recurring": 0.0, "other": 0.0, "income": 0.0} for k in keys}
    cats = defaultdict(lambda: defaultdict(float))
    rows = db.rows(f"""SELECT substr(t.date,1,7) month, t.name, t.category, t.amount FROM tx_lines t
                       JOIN accounts a ON a.id=t.account_id
                       WHERE t.date >= ? AND t.pending = 0 AND a.hidden = 0{personal_only_sql()}""", (keys[0] + "-01",))
    for r in rows:
        if r["month"] not in per or r["category"] in NON_CASHFLOW:
            continue
        if r["category"] in INCOME_CATEGORIES:
            per[r["month"]]["income"] += r["amount"]
            continue
        spend = -r["amount"]  # refunds come off
        per[r["month"]]["recurring" if merchant_key(r["name"]) in rec_keys else "other"] += spend
        cats[r["category"]][r["month"]] += spend
    series = []
    for k in keys:
        p = per[k]
        series.append({"month": k, "recurring": round(p["recurring"], 2), "other": round(p["other"], 2),
                       "total": round(p["recurring"] + p["other"], 2), "income": round(p["income"], 2)})
    full = series[:-1]  # finished months only, so a half month doesn't drag the average down
    this_m, last_m = keys[-1], keys[-2] if len(keys) > 1 else None
    days_in = today.day
    y, m = divmod(today.year * 12 + today.month, 12)
    month_len = (dt.date(y, m + 1, 1) - dt.timedelta(days=1)).day
    categories = []
    for cat, by_m in cats.items():
        done = [by_m.get(k, 0.0) for k in keys[:-1]]
        avg12 = statistics.mean(done) if done else 0
        avg3 = statistics.mean(done[-3:]) if done else 0
        if avg12 < 5 and by_m.get(this_m, 0) < 5:
            continue
        last = by_m.get(last_m, 0.0) if last_m else 0.0
        categories.append({
            "category": cat, "this_month": round(by_m.get(this_m, 0.0), 2), "last_month": round(last, 2),
            "avg_3": round(avg3, 2), "avg_12": round(avg12, 2),
            "change": round((avg3 / avg12 - 1) * 100, 1) if avg12 >= 5 else None,
            "pace": round(by_m.get(this_m, 0.0) / days_in * month_len, 2),
            "series": [round(by_m.get(k, 0.0), 2) for k in keys],
        })
    categories.sort(key=lambda c: -c["avg_12"])
    avg_total = statistics.mean([s["total"] for s in full]) if full else 0
    avg_rec = statistics.mean([s["recurring"] for s in full]) if full else 0
    return {
        "months": series, "categories": categories,
        "average": round(avg_total, 2), "average_recurring": round(avg_rec, 2),
        "recurring_share": round(avg_rec / avg_total * 100, 1) if avg_total > 0 else None,
        "this_month_pace": round(series[-1]["total"] / days_in * month_len, 2) if series else 0,
        "rising": [c["category"] for c in categories if c["change"] is not None and c["change"] >= 15][:5],
        "falling": [c["category"] for c in categories if c["change"] is not None and c["change"] <= -15][:5],
    }


def report(months: int = 12) -> dict:
    today = dt.date.today()
    items = recurring(today)
    live = [r for r in items if r["status"] != "stopped"]
    income = sum(r["monthly"] for r in live if r["direction"] == "in")
    bills = sum(r["monthly"] for r in live if r["direction"] == "out")
    soon = today + dt.timedelta(days=30)
    upcoming = []
    for r in live:  # every expected date in the next 30 days, so a weekly charge shows four times
        if not r["next_date"]:
            continue
        cad = next(c for c in CADENCES if c[0] == r["cadence"])
        d = dt.date.fromisoformat(r["next_date"])
        while d < today:
            d = _add_days(d, cad)
        while d <= soon:
            upcoming.append({"date": d.isoformat(), "name": r["name"], "direction": r["direction"],
                             "amount": r["amount"], "varies": r["varies"], "category": r["category"]})
            d = _add_days(d, cad)
    upcoming.sort(key=lambda u: u["date"])
    return {
        "recurring": items,
        "totals": {"income_monthly": round(income, 2), "expenses_monthly": round(bills, 2),
                   "left_monthly": round(income - bills, 2),
                   "count_in": sum(1 for r in live if r["direction"] == "in"),
                   "count_out": sum(1 for r in live if r["direction"] == "out"),
                   "next_30_in": round(sum(u["amount"] for u in upcoming if u["direction"] == "in"), 2),
                   "next_30_out": round(sum(u["amount"] for u in upcoming if u["direction"] == "out"), 2)},
        "upcoming": upcoming,
        "spending": spending_trend(items, today, max(3, min(months, 36))),
    }
