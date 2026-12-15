"""Monthly budgets per category, tracked live against categorized spending.

Because spending is read straight from the transactions table, changing a transaction's
category (or adding a rule) moves it between budgets immediately.
"""
import calendar
import datetime as dt
from collections import defaultdict

from . import db
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW


def _spent_by_category(start: dt.date, end: dt.date) -> dict[str, float]:
    from .business import personal_only_sql
    out: dict[str, float] = defaultdict(float)
    for r in db.rows(f"""SELECT t.category, -SUM(t.amount) s FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                        WHERE t.date BETWEEN ? AND ? AND a.hidden=0{personal_only_sql()} GROUP BY t.category""",
                     (start.isoformat(), end.isoformat())):
        if r["category"] not in NON_CASHFLOW | INCOME_CATEGORIES:
            out[r["category"]] += r["s"]
    # Purchases tagged to an event budget (Christmas...) that keeps its spending separate
    from .events import carve_out
    for cat, amt in carve_out(start, end, personal_only_sql()).items():
        if cat in out:
            out[cat] -= amt
    # Purchases paid from a sinking fund (the yearly insurance bill...) that keeps its spending separate
    from . import funds, settings
    if settings.on("funds"):
        for cat, amt in funds.carve_out(start, end, personal_only_sql()).items():
            if cat in out:
                out[cat] -= amt
    return out


def _month_bounds(month: str) -> tuple[dt.date, dt.date]:
    y, m = map(int, month.split("-"))
    return dt.date(y, m, 1), dt.date(y, m, calendar.monthrange(y, m)[1])


def report(month: str) -> dict:
    start, end = _month_bounds(month)
    today = dt.date.today()
    days = (end - start).days + 1
    # How far through the month we are: 1.0 for past months, 0 for future ones
    elapsed = 1.0 if today > end else 0.0 if today < start else today.day / days
    spent = _spent_by_category(start, end)
    budgets = {r["category"]: r["amount"] for r in db.rows("SELECT * FROM budgets")}
    rows = []
    for cat, amount in budgets.items():
        s = round(spent.get(cat, 0.0), 2)
        if s > amount:
            status = "over"
        elif s >= amount * 0.9:
            status = "close"
        else:
            status = "ok"
        rows.append({"category": cat, "budget": amount, "spent": s, "remaining": round(amount - s, 2),
                     "percent": round(s / amount * 100, 1) if amount else None, "status": status})
    rows.sort(key=lambda r: (-(r["percent"] or 0)))
    unbudgeted = sorted(({"category": c, "spent": round(v, 2)} for c, v in spent.items()
                         if c not in budgets and v > 0.005), key=lambda r: -r["spent"])
    total_budget = sum(budgets.values())
    total_spent = sum(r["spent"] for r in rows)
    return {"month": month, "elapsed": round(elapsed, 3), "rows": rows, "unbudgeted": unbudgeted,
            "totals": {"budget": round(total_budget, 2), "spent": round(total_spent, 2),
                       "remaining": round(total_budget - total_spent, 2),
                       "unbudgeted": round(sum(r["spent"] for r in unbudgeted), 2)}}


def set_budget(category: str, amount: float | None) -> None:
    with db.connect() as c:
        if amount is None or amount <= 0:
            c.execute("DELETE FROM budgets WHERE category=?", (category,))
        else:
            c.execute("INSERT INTO budgets (category, amount) VALUES (?,?) "
                      "ON CONFLICT(category) DO UPDATE SET amount=excluded.amount", (category, round(amount, 2)))


def suggest(months: int = 3) -> dict[str, float]:
    """Average monthly spend per category over the last N full months, rounded up to $10."""
    first_this = dt.date.today().replace(day=1)
    end = first_this - dt.timedelta(days=1)
    y, m = divmod(first_this.year * 12 + first_this.month - 1 - months, 12)
    start = dt.date(y, m + 1, 1)
    spent = _spent_by_category(start, end)
    return {c: float(-(-v / months // 10) * 10) for c, v in spent.items() if v / months >= 5}


def fill_from_history(months: int = 3, overwrite: bool = False) -> int:
    existing = {r["category"] for r in db.rows("SELECT category FROM budgets")}
    n = 0
    for cat, amount in suggest(months).items():
        if overwrite or cat not in existing:
            set_budget(cat, amount)
            n += 1
    return n
