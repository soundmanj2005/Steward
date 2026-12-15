"""Numbers behind the dashboard charts."""
import datetime as dt
from collections import defaultdict

from . import db
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW
from .dates import fmt_date


def _visible_accounts() -> list[dict]:
    return db.rows("""SELECT a.*, i.institution FROM accounts a JOIN items i ON i.id=a.item_id
                      WHERE a.hidden=0 ORDER BY a.type, a.name""")


def daily_balances(days: int) -> tuple[list[str], dict[str, list[float]]]:
    """Per-account signed balance for each day, forward-filling days with no snapshot
    (e.g. the computer was off)."""
    accts = _visible_accounts()
    start = dt.date.today() - dt.timedelta(days=days - 1)
    snaps = defaultdict(dict)
    for s in db.rows("SELECT date, account_id, balance FROM snapshots WHERE date >= ? ORDER BY date",
                     ((start - dt.timedelta(days=60)).isoformat(),)):
        snaps[s["account_id"]][s["date"]] = s["balance"]
    dates = [(start + dt.timedelta(days=i)).isoformat() for i in range(days)]
    series = {}
    for a in accts:
        s = snaps.get(a["id"], {})
        before = [d for d in s if d < dates[0]]
        last = s[max(before)] if before else None
        vals = []
        for d in dates:
            if d in s:
                last = s[d]
            vals.append(last)
        series[a["id"]] = vals
    return dates, series


CASH_TYPES = {"depository", "cash"}
INVEST_TYPES = {"investment", "brokerage"}


def summary() -> dict:
    accts = _visible_accounts()
    from .sync import signed_balance
    assets = sum(signed_balance(a["type"], a["balance"]) for a in accts if a["type"] not in ("credit", "loan"))
    liabilities = -sum(signed_balance(a["type"], a["balance"]) for a in accts if a["type"] in ("credit", "loan"))
    dates, series = daily_balances(31)
    def nw_on(i):
        vals = [v[i] for v in series.values() if v[i] is not None]
        return sum(vals) if vals else None
    month_ago = nw_on(0)
    nw = assets - liabilities
    # The three numbers people ask for first: spendable cash, invested money, and what's owed.
    # Same signed balances as net worth, so these always add up with property to the tiles above.
    def total(types):
        rows = [a for a in accts if a["type"] in types]
        return round(sum(signed_balance(a["type"], a["balance"]) for a in rows), 2), len(rows)
    cash, cash_n = total(CASH_TYPES)
    invest, invest_n = total(INVEST_TYPES)
    cards, cards_n = total({"credit"})
    loans, loans_n = total({"loan"})
    return {
        "net_worth": round(nw, 2),
        "assets": round(assets, 2),
        "liabilities": round(liabilities, 2),
        "change_30d": round(nw - month_ago, 2) if month_ago is not None else None,
        "account_count": len(accts),
        "cash": cash, "cash_accounts": cash_n,
        "investments": invest, "investment_accounts": invest_n,
        "debt": round(liabilities, 2), "credit_cards": round(-cards, 2), "credit_card_accounts": cards_n,
        "loans": round(-loans, 2), "loan_accounts": loans_n,
    }


def net_worth_history(days: int) -> dict:
    dates, series = daily_balances(days)
    assets, liabs, nw = [], [], []
    for i in range(len(dates)):
        a = sum(v[i] for v in series.values() if v[i] is not None and v[i] > 0)
        l = sum(v[i] for v in series.values() if v[i] is not None and v[i] < 0)
        assets.append(round(a, 2)); liabs.append(round(-l, 2)); nw.append(round(a + l, 2))
    return {"dates": dates, "net_worth": nw, "assets": assets, "liabilities": liabs}


GROUPS = ("day", "week", "month", "quarter", "year")


def _bucket(d: dt.date, group: str) -> tuple[str, str]:
    """(sort key, label) for the bar a given day falls in."""
    if group == "day":
        return d.isoformat(), fmt_date(d, "%b %-d")
    if group == "week":
        monday = d - dt.timedelta(days=d.weekday())
        return monday.isoformat(), "Wk of " + fmt_date(monday, "%b %-d")
    if group == "month":
        return d.strftime("%Y-%m"), d.strftime("%b %y")
    if group == "quarter":
        q = (d.month - 1) // 3 + 1
        return f"{d.year}-Q{q}", f"Q{q} {d.year}"
    return str(d.year), str(d.year)


def auto_group(start: dt.date, end: dt.date) -> str:
    days = (end - start).days + 1
    if days <= 31:
        return "day"
    if days <= 120:
        return "week"
    if days <= 750:
        return "month"
    if days <= 1830:
        return "quarter"
    return "year"


def month_span(start: dt.date, end: dt.date) -> str:
    """"Aug to Oct 2026", or "Nov 2026 to Jan 2027" when the months straddle a new year."""
    first = start.strftime("%b") if start.year == end.year else start.strftime("%b %Y")
    return f"{first} to {end.strftime('%b %Y')}"


def first_transaction_date() -> dt.date:
    d = db.rows("SELECT MIN(date) d FROM transactions")[0]["d"]
    return dt.date.fromisoformat(d) if d else dt.date.today()


EMERGENCY_WINDOW = 6  # months of spending averaged for the emergency fund


def emergency_fund(today: dt.date | None = None) -> dict:
    """Checking and savings measured in months of spending. One definition for the Dashboard health
    score and Reports > People my age, so both show the same number: the average month over the
    last 6 full months (fewer if the history is shorter). Long enough to take in a lumpy month or
    two, recent enough to follow a change in how you spend."""
    today = today or dt.date.today()
    end = today.replace(day=1) - dt.timedelta(days=1)
    start = end.replace(day=1)
    for _ in range(EMERGENCY_WINDOW - 1):
        start = (start - dt.timedelta(days=1)).replace(day=1)
    first = first_transaction_date()
    months = 0
    if first <= end:
        s = max(first, start)
        months = max(1, min(EMERGENCY_WINDOW, (end.year - s.year) * 12 + end.month - s.month + 1))
    spending = cashflow(start, end, "month")["totals"]["spending"]
    monthly = spending / months if months else 0
    cash = sum(r["balance"] or 0 for r in db.rows("SELECT balance FROM accounts WHERE type='depository' AND hidden=0"))
    return {"cash": cash, "monthly_spending": monthly, "window": months,
            "months": cash / monthly if monthly > 0 else None,
            "period": month_span(max(first, start), end) if months else None}


def cashflow(start: dt.date, end: dt.date, group: str | None = None) -> dict:
    """Income, spending and savings between two dates (inclusive), one bar per day/week/month/quarter/year."""
    group = group if group in GROUPS else auto_group(start, end)
    buckets: dict[str, dict] = {}
    d = start
    while d <= end:  # every bucket in range, so quiet periods show as zero instead of vanishing
        key, label = _bucket(d, group)
        buckets.setdefault(key, {"key": key, "label": label, "income": 0.0, "spending": 0.0})
        d += dt.timedelta(days=1)
    for t in db.rows("""SELECT t.date, t.category, SUM(t.amount) s FROM tx_lines t
                        JOIN accounts a ON a.id=t.account_id
                        WHERE t.date BETWEEN ? AND ? AND a.hidden=0 GROUP BY t.date, t.category""",
                     (start.isoformat(), end.isoformat())):
        if t["category"] in NON_CASHFLOW:
            continue
        b = buckets[_bucket(dt.date.fromisoformat(t["date"]), group)[0]]
        if t["category"] in INCOME_CATEGORIES:
            b["income"] += t["s"]
        else:
            b["spending"] -= t["s"]
    rows = []
    for b in sorted(buckets.values(), key=lambda b: b["key"]):
        inc, sp = b["income"], b["spending"]
        rows.append({**b, "income": round(inc, 2), "spending": round(sp, 2), "savings": round(inc - sp, 2),
                     "savings_rate": round((inc - sp) / inc * 100, 1) if inc > 0 else None})
    ti, ts = sum(r["income"] for r in rows), sum(r["spending"] for r in rows)
    return {"start": start.isoformat(), "end": end.isoformat(), "group": group, "rows": rows,
            "totals": {"income": round(ti, 2), "spending": round(ts, 2), "savings": round(ti - ts, 2),
                       "savings_rate": round((ti - ts) / ti * 100, 1) if ti > 0 else None}}


def spending_by_category(month: str) -> list[dict]:
    from .business import personal_only_sql
    rows = db.rows(f"""SELECT t.category, -SUM(t.amount) total, COUNT(*) n FROM tx_lines t
                      JOIN accounts a ON a.id=t.account_id
                      WHERE substr(t.date,1,7)=? AND a.hidden=0{personal_only_sql()} GROUP BY t.category""", (month,))
    rows = [r for r in rows if r["category"] not in NON_CASHFLOW | INCOME_CATEGORIES and r["total"] > 0]
    return sorted(({"category": r["category"], "total": round(r["total"], 2), "count": r["n"]} for r in rows),
                  key=lambda r: -r["total"])


def allocation(days: int, include_property: bool = False) -> dict:
    """What % of your money (assets only) sits in each account, today and per day.
    A house and car are left out unless asked for, since they would swamp the cash accounts."""
    excluded = {"credit", "loan"} | (set() if include_property else {"property"})
    accts = {a["id"]: a for a in _visible_accounts() if a["type"] not in excluded}
    dates, series = daily_balances(days)
    history = {aid: [] for aid in accts}
    for i in range(len(dates)):
        total = sum(max(series[aid][i] or 0, 0) for aid in accts)
        for aid in accts:
            v = max(series[aid][i] or 0, 0)
            history[aid].append(round(v / total * 100, 2) if total else 0)
    # Eight colors is the honest limit for a stacked chart; the rest fold into "Other".
    if len(accts) > 8:
        keep = sorted(accts, key=lambda aid: -(accts[aid]["balance"] or 0))[:7]
        rest = [aid for aid in accts if aid not in keep]
        history["__other__"] = [round(sum(history[aid][i] for aid in rest), 2) for i in range(len(dates))]
        for aid in rest:
            history.pop(aid)
    total_now = sum(max(a["balance"] or 0, 0) for a in accts.values())
    today = sorted(({"account_id": aid, "name": a["name"], "institution": a["institution"], "type": a["type"],
                     "subtype": a["subtype"], "balance": a["balance"],
                     "percent": round(max(a["balance"] or 0, 0) / total_now * 100, 2) if total_now else 0}
                    for aid, a in accts.items()), key=lambda r: -r["percent"])
    series = [{"account_id": aid, "name": accts[aid]["name"] if aid in accts else "Other",
               "percent": history[aid]} for aid in history]
    if "__other__" in history:
        kept = {s["account_id"] for s in series}
        other_pct = round(sum(a["percent"] for a in today if a["account_id"] not in kept), 2)
        today = [a for a in today if a["account_id"] in kept]
        today.append({"account_id": "__other__", "name": "Other accounts", "institution": "", "type": "other",
                      "subtype": None, "balance": round(total_now * other_pct / 100, 2), "percent": other_pct})
    return {"today": today, "total": round(total_now, 2), "dates": dates, "series": series}
