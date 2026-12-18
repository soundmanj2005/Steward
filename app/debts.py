"""Debt payoff planner: compares paying minimums only with the avalanche (highest rate
first) and snowball (smallest balance first) plans, given an extra amount each month.

Debts are your credit cards and loans. Banks rarely report the interest rate or minimum
payment through Plaid's basic products, so Steward starts from typical values for each
kind of debt and you correct them. When a debt is paid off, its minimum rolls into the
next one in line, which is what makes both plans faster than minimums alone.
"""
import datetime as dt

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS debt_terms (
    account_id TEXT PRIMARY KEY,
    apr REAL,                 -- yearly interest rate, %
    min_payment REAL,         -- per month
    credit_limit REAL,        -- cards only, for utilization
    include INTEGER DEFAULT 1 -- 0 = leave out of the plan (e.g. a mortgage)
);
"""
# Typical rates when the bank doesn't say: (apr %, months left, used for a loan's payment)
DEFAULTS = {"credit card": (22.0, None), "auto": (7.0, 60), "mortgage": (6.5, 300), "student": (6.0, 120),
            "personal": (12.0, 48), "home equity": (8.5, 120), "manual": (5.0, 60)}
MAX_MONTHS = 600


def init(c) -> None:
    c.executescript(SCHEMA)


NAME_HINTS = (("mortgage", ("mortgage", "home loan")), ("home equity", ("heloc", "home equity")),
              ("auto", ("auto loan", "car loan", "vehicle loan")), ("student", ("student",)))


def _kind(a: dict) -> str:
    sub = (a["subtype"] or "").lower()
    if a["type"] == "credit":
        return "credit card"
    for k in ("mortgage", "auto", "student", "home equity", "personal"):
        if k in sub:
            return k
    # Some lenders report a mortgage as a generic loan ("loan", "other"), so fall back to the name
    name = f"{a.get('name') or ''} {a.get('official_name') or ''}".lower()
    for k, words in NAME_HINTS:
        if any(w in name for w in words):
            return k
    return "manual" if a.get("manual") else "personal"


def _amortized(balance: float, apr: float, months: int) -> float:
    r = apr / 100 / 12
    return balance / months if r == 0 else balance * r / (1 - (1 + r) ** -months)


def debts() -> list[dict]:
    terms = {t["account_id"]: t for t in db.rows("SELECT * FROM debt_terms")}
    out = []
    for a in db.rows("SELECT id, name, official_name, type, subtype, balance, manual FROM accounts WHERE type IN ('credit','loan') AND hidden=0 ORDER BY name"):
        bal = abs(a["balance"] or 0)
        t = terms.get(a["id"], {})
        kind = _kind(a)
        apr_default, months = DEFAULTS.get(kind, (10.0, 60))
        apr = t.get("apr") if t.get("apr") is not None else apr_default
        if t.get("min_payment") is not None:
            minimum, min_src = t["min_payment"], "yours"
        elif kind == "credit card":
            minimum, min_src = max(25.0, bal * 0.01 + bal * apr / 100 / 12), "estimate"
        else:
            minimum, min_src = _amortized(bal, apr, months or 60), "estimate"
        out.append({"account_id": a["id"], "name": a["name"], "kind": kind, "balance": round(bal, 2),
                    "apr": round(apr, 2), "apr_source": "yours" if t.get("apr") is not None else "typical",
                    "min_payment": round(min(minimum, bal * (1 + apr / 1200)) if bal else 0, 2), "min_source": min_src,
                    "credit_limit": t.get("credit_limit"),
                    "include": bool(t.get("include", 0 if kind == "mortgage" else 1)) if t else kind != "mortgage",
                    "monthly_interest": round(bal * apr / 100 / 12, 2)})
    return out


def save_terms(account_id: str, body: dict) -> None:
    if not db.rows("SELECT 1 FROM accounts WHERE id=? AND type IN ('credit','loan')", (account_id,)):
        raise KeyError(account_id)
    cur = (db.rows("SELECT * FROM debt_terms WHERE account_id=?", (account_id,)) or [{}])[0]
    vals = {k: cur.get(k) for k in ("apr", "min_payment", "credit_limit", "include")}
    if not cur:
        vals["include"] = None
    for k in ("apr", "min_payment", "credit_limit"):
        if k in body:
            v = body[k]
            if v in (None, ""):
                vals[k] = None
                continue
            try:
                n = round(float(str(v).replace("$", "").replace(",", "").replace("%", "")), 2)
            except ValueError:
                raise ValueError("Enter a number")
            if n < 0 or (k == "apr" and n > 60):
                raise ValueError("That number doesn't look right")
            vals[k] = n
    if "include" in body:
        vals["include"] = int(bool(body["include"]))
    if vals["include"] is None:
        acct = db.rows("SELECT name, official_name, type, subtype, manual FROM accounts WHERE id=?", (account_id,))[0]
        vals["include"] = 0 if _kind(acct) == "mortgage" else 1
    with db.connect() as c:
        c.execute("""INSERT INTO debt_terms (account_id, apr, min_payment, credit_limit, include) VALUES (?,?,?,?,?)
                     ON CONFLICT(account_id) DO UPDATE SET apr=excluded.apr, min_payment=excluded.min_payment,
                     credit_limit=excluded.credit_limit, include=excluded.include""",
                  (account_id, vals["apr"], vals["min_payment"], vals["credit_limit"], vals["include"]))


def simulate(items: list[dict], extra: float, order: str) -> dict:
    """Month-by-month payoff. order: minimum | avalanche | snowball."""
    ds = [{**d, "bal": d["balance"], "interest": 0.0, "paid_month": None} for d in items if d["balance"] > 0.5]
    if order == "avalanche":
        rank = sorted(ds, key=lambda d: (-d["apr"], d["bal"]))
    elif order == "snowball":
        rank = sorted(ds, key=lambda d: (d["bal"], -d["apr"]))
    else:
        rank = list(ds)
    budget = sum(d["min_payment"] for d in ds) + (extra if order != "minimum" else 0)
    series, month, stuck = [round(sum(d["bal"] for d in ds), 2)], 0, False
    while any(d["bal"] > 0.005 for d in ds) and month < MAX_MONTHS:
        month += 1
        for d in ds:
            if d["bal"] > 0.005:
                i = d["bal"] * d["apr"] / 100 / 12
                d["bal"] += i
                d["interest"] += i
        left = budget if order != "minimum" else float("inf")
        for d in ds:  # everyone gets their minimum first
            if d["bal"] > 0.005:
                pay = min(d["min_payment"], d["bal"])
                d["bal"] -= pay
                left -= pay
        if order != "minimum":
            for d in rank:  # whatever is left (extra + freed-up minimums) goes down the line
                if left <= 0.005:
                    break
                if d["bal"] > 0.005:
                    pay = min(left, d["bal"])
                    d["bal"] -= pay
                    left -= pay
        for d in ds:
            if d["bal"] <= 0.005 and d["paid_month"] is None:
                d["bal"], d["paid_month"] = 0.0, month
        series.append(round(sum(d["bal"] for d in ds), 2))
        if month == 24 and series[-1] >= series[0]:
            stuck = True  # payments don't even cover interest
            break
    today = dt.date.today().replace(day=1)
    def month_date(n):
        if n is None:
            return None
        y, m = divmod(today.year * 12 + today.month - 1 + n, 12)
        return dt.date(y, m + 1, 1).isoformat()[:7]
    done = all(d["paid_month"] for d in ds)
    return {
        "order": order, "months": month if done else None, "debt_free": month_date(month) if done else None, "stuck": stuck,
        "total_interest": round(sum(d["interest"] for d in ds), 2),
        "monthly_payment": round(budget, 2) if order != "minimum" else round(sum(d["min_payment"] for d in ds), 2),
        "series": series,
        "debts": [{"account_id": d["account_id"], "name": d["name"], "paid_off": month_date(d["paid_month"]),
                   "months": d["paid_month"], "interest": round(d["interest"], 2)} for d in (rank if order != "minimum" else ds)],
    }


def plan(extra: float = 0.0) -> dict:
    items = debts()
    active = [d for d in items if d["include"] and d["balance"] > 0.5]
    extra = max(min(extra, 100000), 0)
    plans = {o: simulate(active, extra, o) for o in ("minimum", "avalanche", "snowball")}
    base = plans["minimum"]
    for o in ("avalanche", "snowball"):
        p = plans[o]
        p["interest_saved"] = round(base["total_interest"] - p["total_interest"], 2) if not base["stuck"] else None
        p["months_saved"] = (base["months"] - p["months"]) if base["months"] and p["months"] else None
    best = min(("avalanche", "snowball"), key=lambda o: (plans[o]["total_interest"], plans[o]["months"] or MAX_MONTHS))
    # When the smallest balance also has the highest rate (common), both plans pay debts off in
    # the same order and are the same plan: same numbers and the same line on the chart.
    same_plan = [x["account_id"] for x in plans["avalanche"]["debts"]] == [x["account_id"] for x in plans["snowball"]["debts"]]
    cards = [d for d in items if d["kind"] == "credit card"]
    with_limit = [d for d in cards if d["credit_limit"]]
    util = round(sum(d["balance"] for d in with_limit) / sum(d["credit_limit"] for d in with_limit) * 100, 1) if with_limit else None
    return {
        "debts": items, "extra": extra, "plans": plans, "best": best, "same_plan": same_plan,
        "total_balance": round(sum(d["balance"] for d in active), 2),
        "total_minimum": round(sum(d["min_payment"] for d in active), 2),
        "monthly_interest": round(sum(d["monthly_interest"] for d in active), 2),
        "utilization": util, "cards": [{"name": d["name"], "balance": d["balance"], "limit": d["credit_limit"],
                                        "percent": round(d["balance"] / d["credit_limit"] * 100, 1) if d["credit_limit"] else None} for d in cards],
    }


def history(days: int = 365) -> dict:
    """Total debt over time from the daily balance snapshots, plus how much each debt moved.

    Balances before an account was linked are rebuilt from its transactions (see sync), so
    a newly linked card still shows a year of history."""
    from .reports import daily_balances
    days = max(30, min(days, 1825))
    accts = {a["id"]: a for a in db.rows("SELECT id, name, type FROM accounts WHERE type IN ('credit','loan') AND hidden=0")}
    if not accts:
        return {"dates": [], "total": [], "debts": [], "change_30": None, "change_90": None, "change_365": None}
    dates, series = daily_balances(days)
    owed = {aid: [abs(v) if v is not None else None for v in series.get(aid, [])] for aid in accts}
    total = [round(sum(v[i] for v in owed.values() if v and v[i] is not None), 2) for i in range(len(dates))]

    def change(n):
        if len(total) < n:
            return None
        return round(total[-1] - total[max(0, len(total) - 1 - n)], 2)

    def first_known(vals):
        return next((v for v in vals if v is not None), None)

    step = 1 if days <= 120 else 7  # a point a week keeps the chart light
    idx = list(range(0, len(dates), step))
    if idx[-1] != len(dates) - 1:
        idx.append(len(dates) - 1)
    per = []
    for aid, vals in owed.items():
        if not vals:
            continue
        start, now = first_known(vals), vals[-1]
        month_ago = vals[-31] if len(vals) > 30 else None
        per.append({"account_id": aid, "name": accts[aid]["name"], "start": start, "now": now,
                    "change": round(now - start, 2) if start is not None and now is not None else None,
                    "change_30": round(now - month_ago, 2) if now is not None and month_ago is not None else None,
                    "series": [vals[i] for i in idx]})
    # When each debt is paid off on its own minimum, whether or not it's in the planner
    for d in debts():
        if d["balance"] > 0.5:
            p = simulate([d], 0, "minimum")
            for x in per:
                if x["account_id"] == d["account_id"]:
                    x["payoff"] = p["debt_free"]
                    x["payoff_interest"] = p["total_interest"] if p["debt_free"] else None
    return {"dates": [dates[i] for i in idx], "total": [total[i] for i in idx], "debts": per,
            "change_30": change(30), "change_90": change(90), "change_365": change(365)}


def interest_paid(days: int = 365) -> float:
    """Interest and finance charges you were billed, from transactions that say so."""
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    r = db.rows("""SELECT -SUM(t.amount) s FROM transactions t JOIN accounts a ON a.id=t.account_id
                   WHERE a.type IN ('credit','loan') AND t.amount < 0 AND t.date >= ?
                     AND (lower(t.name) LIKE '%interest%' OR lower(t.name) LIKE '%finance charge%')""", (since,))
    return round(r[0]["s"] or 0, 2)
