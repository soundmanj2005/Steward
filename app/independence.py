"""Go independent: what your business must earn to replace your job, and how long your cash
lasts while it gets there.

Replacing a salary takes more than the salary. As an employee your employer pays half of
Social Security and Medicare, most of your health insurance and a 401(k) match, and you
get paid days off. On your own you pay all of it: self-employment tax, your own health
plan, your own retirement savings, business overhead, and only billable hours earn money.

The planner compares the two the way your bank account sees them. "Kept" means take-home
pay plus what goes into retirement (yours and the match). It finds the yearly revenue at
which the business leaves you the same, using the same tax math as the Tax helper:
  - self-employment tax on 92.35% of profit,
  - the self-employed health insurance deduction and solo 401(k) contributions,
  - the 20% QBI deduction (phased out for consulting above the threshold),
  - federal brackets and your state rate from the Tax helper's profile.

Runway is how many months your cash covers your spending plus the costs your job pays
for today, with no income, and with the business at its pace over the last 12 months.

A planning estimate, not tax or financial advice.
"""
import datetime as dt
import json

from . import db, taxes
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW

LIMITS = {2026: {"deferral": 24500, "total": 72000}}  # 401(k) employee deferral and total (415(c)) limits
DEFAULT_PROFILE = {
    "salary": None,                 # None = the W-2 wages on the Tax helper
    "bonus": 0,
    "employee_401k_pct": 6,         # what you put in now, % of pay
    "match_pct": 4,                 # employer match, % of pay
    "health_now_monthly": 200,      # your share of the premium, taken out of your paycheck
    "employer_health_monthly": 650, # what your employer pays toward it (the benefits portal shows this)
    "health_new_monthly": 950,      # a marketplace (healthcare.gov) plan for your household
    "other_benefits_yearly": 1200,  # life and disability insurance you'd buy yourself
    "overhead_yearly": None,        # None = the business's last 12 months of expenses
    "billable_hours_week": 32,      # hours a client pays for; admin and sales don't count
    "weeks_off": 6,                 # vacation, holidays, sick days and gaps between contracts
    "monthly_spending": None,       # None = your personal spending, average of the last 6 months
    "cash": None,                   # None = checking and savings today
    "include_brokerage": False,     # also count taxable brokerage accounts as runway
    "business_id": None,            # None = the first business
    "target_runway_months": 6,
}


def _limits(year: int) -> dict:
    return LIMITS.get(year) or LIMITS[max(LIMITS)]


def get_profile() -> dict:
    r = db.rows("SELECT value FROM settings WHERE key='independence_profile'")
    return {**DEFAULT_PROFILE, **(json.loads(r[0]["value"]) if r else {})}


NUMBERS = {"salary": 2_000_000, "bonus": 1_000_000, "employee_401k_pct": 100, "match_pct": 25, "health_now_monthly": 10_000,
           "employer_health_monthly": 10_000, "health_new_monthly": 10_000, "other_benefits_yearly": 100_000,
           "overhead_yearly": 1_000_000, "billable_hours_week": 80, "weeks_off": 40, "monthly_spending": 200_000,
           "cash": 100_000_000, "target_runway_months": 60}
AUTO = ("salary", "overhead_yearly", "monthly_spending", "cash", "business_id")


def set_profile(body: dict) -> dict:
    p = get_profile()
    for k, v in body.items():
        if k in NUMBERS:
            if v in (None, "") and k in AUTO:
                p[k] = None
                continue
            try:
                n = round(float(str(v if v not in (None, "") else 0).replace("$", "").replace(",", "").replace("%", "")), 2)
            except ValueError:
                raise ValueError("Enter a number")
            if n < 0 or n > NUMBERS[k]:
                raise ValueError("That number doesn't look right")
            if k == "billable_hours_week" and n < 1:
                raise ValueError("Enter the hours a week a client would pay for")
            p[k] = n
        elif k == "include_brokerage":
            p[k] = bool(v)
        elif k == "business_id":
            p[k] = int(v) if v not in (None, "", 0, "0") else None
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('independence_profile', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (json.dumps(p),))
    return p


# ------------------------------------------------------------------ what your data says
def _full_months(n: int, today: dt.date) -> tuple[dt.date, dt.date]:
    end = today.replace(day=1) - dt.timedelta(days=1)
    y, m = divmod(end.year * 12 + end.month - 1 - (n - 1), 12)
    return dt.date(y, m + 1, 1), end


def personal_spending(today: dt.date, months: int = 6) -> float:
    """Average month of personal spending: no business lines, transfers or estimated tax payments."""
    s, e = _full_months(months, today)
    total = 0.0
    for t in db.rows("""SELECT t.category, t.name, t.amount FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                        WHERE a.hidden=0 AND t.business_id IS NULL AND t.date BETWEEN ? AND ?""", (s.isoformat(), e.isoformat())):
        if t["category"] in NON_CASHFLOW | INCOME_CATEGORIES:
            continue
        if t["category"] == "Taxes" and any(w in t["name"].lower() for w in taxes.PAYMENT_WORDS):
            continue
        total -= t["amount"]
    return max(total / months, 0.0)


def business_last_12(business_id: int | None, today: dt.date) -> dict:
    start = (today - dt.timedelta(days=365)).isoformat()
    where = "t.business_id IS NOT NULL" if not business_id else "t.business_id=?"
    inc = exp = 0.0
    for t in db.rows(f"SELECT t.category, t.amount FROM tx_lines t WHERE {where} AND t.date > ?",
                     ((business_id, start) if business_id else (start,))):
        if t["category"] in NON_CASHFLOW:
            continue
        if t["category"] in INCOME_CATEGORIES:
            inc += t["amount"]
        else:
            exp -= t["amount"]
    return {"income": round(inc, 2), "expenses": round(max(exp, 0), 2), "profit": round(inc - exp, 2)}


def cash_on_hand(include_brokerage: bool) -> float:
    total = sum(a["balance"] or 0 for a in db.rows("SELECT balance FROM accounts WHERE type='depository' AND hidden=0"))
    if include_brokerage:
        total += sum(a["balance"] or 0 for a in db.rows(
            """SELECT balance, subtype FROM accounts WHERE type='investment' AND hidden=0 AND manual=0""")
            if not any(w in (a["subtype"] or "").lower() for w in ("401", "ira", "roth", "403", "457", "pension", "hsa", "529")))
    return total


# ------------------------------------------------------------------ the math
def _fica_employee(w: float, T: dict, st: str) -> float:
    return min(w, T["ss_wage_base"]) * 0.062 + w * 0.0145 + max(w - T["addl_medicare"][st], 0) * 0.009


def employee_side(p: dict, prof: dict, year: int) -> dict:
    T = taxes.tables(year)
    st = prof["filing_status"]
    w = p["salary"] + p["bonus"]
    deferral = min(w * p["employee_401k_pct"] / 100, _limits(year)["deferral"])
    match = w * p["match_pct"] / 100
    health = p["health_now_monthly"] * 12
    fica = _fica_employee(w, T, st)
    taxable = max(w - deferral - health + prof["other_income"] - T["standard"][st], 0)
    base = max(prof["other_income"] - T["standard"][st], 0)
    fed = taxes.income_tax(taxable, st, year) - taxes.income_tax(base, st, year)
    state = (w - deferral - health) * prof["state_rate"] / 100
    take_home = w - deferral - health - fica - fed - state
    employer_fica = min(w, T["ss_wage_base"]) * 0.062 + w * 0.0145
    return {
        "wages": round(w, 2), "deferral": round(deferral, 2), "match": round(match, 2), "health": round(health, 2),
        "fica": round(fica, 2), "federal": round(fed, 2), "state": round(state, 2), "take_home": round(take_home, 2),
        "retirement": round(deferral + match, 2), "kept": round(take_home + deferral + match, 2),
        "employer_cost": round(w + match + p["employer_health_monthly"] * 12 + employer_fica + p["other_benefits_yearly"], 2),
        "employer_fica": round(employer_fica, 2),
    }


def independent_side(revenue: float, p: dict, prof: dict, year: int, overhead: float, save: float) -> dict:
    """What you keep at a yearly revenue, saving `save` into a solo 401(k)."""
    T = taxes.tables(year)
    st = prof["filing_status"]
    profit = revenue - overhead
    se_base = max(profit, 0) * 0.9235
    se = min(se_base, T["ss_wage_base"]) * 0.124 + se_base * 0.029 + max(se_base - T["addl_medicare"][st], 0) * 0.009
    half = (se - max(se_base - T["addl_medicare"][st], 0) * 0.009) / 2
    health = p["health_new_monthly"] * 12
    health_ded = min(health, max(profit - half, 0))
    room = max(profit - half, 0)
    lim = _limits(year)
    save_ded = min(save, lim["deferral"] + 0.2 * room, lim["total"], room)  # solo 401(k): deferral plus 20% of net earnings
    qbi_base = max(profit - half - health_ded - save_ded, 0)
    pre = max(profit - half - health_ded - save_ded + prof["other_income"] - T["standard"][st], 0)
    qbi = min(0.2 * qbi_base, 0.2 * pre) if prof["qbi"] else 0.0
    if prof["qbi"] and prof["service_business"]:
        over = pre - T["qbi_threshold"][st]
        if over > 0:
            qbi *= max(1 - over / T["qbi_range"][st], 0)
    taxable = max(pre - qbi, 0)
    base = max(prof["other_income"] - T["standard"][st], 0)
    fed = taxes.income_tax(taxable, st, year) - taxes.income_tax(base, st, year)
    state = qbi_base * prof["state_rate"] / 100
    take_home = profit - se - fed - state - health - save - p["other_benefits_yearly"]
    return {"revenue": round(revenue, 2), "profit": round(profit, 2), "se_tax": round(se, 2), "federal": round(fed, 2),
            "state": round(state, 2), "health": round(health, 2), "retirement": round(save, 2),
            "retirement_deductible": round(save_ded, 2), "qbi": round(qbi, 2), "other_benefits": p["other_benefits_yearly"],
            "overhead": round(overhead, 2), "take_home": round(take_home, 2), "kept": round(take_home + save, 2)}


def needed_revenue(p: dict, prof: dict, year: int, overhead: float, target_kept: float, save: float) -> float:
    lo, hi = 0.0, 5_000_000.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if independent_side(mid, p, prof, year, overhead, save)["kept"] < target_kept:
            lo = mid
        else:
            hi = mid
    return hi


def report(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    year = today.year
    stored = get_profile()
    prof = taxes.get_profile()
    biz = db.rows("SELECT id, name, kind FROM businesses ORDER BY (kind='side_gig'), id")
    bid = stored["business_id"] if any(b["id"] == stored["business_id"] for b in biz) else (biz[0]["id"] if biz else None)
    last12 = business_last_12(bid, today) if bid else {"income": 0.0, "expenses": 0.0, "profit": 0.0}
    from . import w2
    wy = w2.latest_year()
    wt = w2.year_totals(wy) if wy else None
    # Gross pay from a saved W-2 (box 5 plus the pre-tax health premium) beats box 1 in the Tax helper,
    # which already has the 401(k) and health premiums taken out
    w2_gross = round(wt["medicare_wages"] + (stored["health_now_monthly"] or 0) * 12, 2) if wt and wt["medicare_wages"] else None
    found = {
        "salary": w2_gross or prof["w2_wages"] or None,
        "overhead_yearly": last12["expenses"],
        "monthly_spending": round(personal_spending(today), 2),
        "cash": round(cash_on_hand(stored["include_brokerage"]), 2),
    }
    p = dict(stored)
    for k in ("salary", "overhead_yearly", "monthly_spending", "cash"):
        if p[k] is None:
            p[k] = found[k] or 0
    p["business_id"] = bid

    emp = employee_side(p, prof, year)
    save = emp["retirement"]
    needed = needed_revenue(p, prof, year, p["overhead_yearly"], emp["kept"], save) if p["salary"] else 0.0
    ind = independent_side(needed, p, prof, year, p["overhead_yearly"], save)
    billable = max(p["billable_hours_week"] * (52 - p["weeks_off"]), 1)
    pace = independent_side(last12["income"], p, prof, year, p["overhead_yearly"], 0)  # the business as it is, saving nothing extra

    # Runway: monthly costs once the paycheck stops
    health_m = p["health_new_monthly"]
    burn = p["monthly_spending"] + health_m + p["other_benefits_yearly"] / 12 + p["overhead_yearly"] / 12
    after_tax_pace = (pace["take_home"] + health_m * 12 + p["other_benefits_yearly"]) / 12  # what the business adds before those costs
    ovh_m = p["overhead_yearly"] / 12  # the business pays its own overhead out of revenue
    burn_with = burn - ovh_m - after_tax_pace
    cash = p["cash"]
    months_none = cash / burn if burn > 0 else None
    months_pace = cash / burn_with if burn_with > 0 else None  # None = the business already covers it
    series = {"none": [], "pace": [], "target": []}
    target_monthly = (ind["take_home"] + health_m * 12 + p["other_benefits_yearly"]) / 12
    bal = {k: cash for k in series}
    for m in range(37):
        for k in series:
            series[k].append(round(max(bal[k], 0), 2))  # the line stops at zero: that's when the cash runs out
        bal["none"] -= burn
        bal["pace"] -= burn - ovh_m - after_tax_pace
        bal["target"] -= burn - ovh_m - target_monthly
    labels = []
    d = today.replace(day=1)
    for m in range(37):
        y, mo = divmod(d.year * 12 + d.month - 1 + m, 12)
        labels.append(f"{y}-{mo + 1:02d}")

    gap = [
        ["Your pay", emp["wages"]],
        ["Employer 401(k) match you'd fund yourself", emp["match"]],
        ["Employer half of Social Security and Medicare", emp["employer_fica"]],
        ["Health insurance: your own plan minus what you pay now", round((p["health_new_monthly"] - p["health_now_monthly"]) * 12, 2)],
        ["Life and disability insurance", p["other_benefits_yearly"]],
        ["Business overhead", p["overhead_yearly"]],
    ]
    gap.append(["Tax differences (deductions, brackets)", round(needed - sum(v for _, v in gap), 2)])
    target = p["target_runway_months"]
    checks = [
        {"ok": months_none is not None and months_none >= target, "text": f"Cash covers {target} months with no client income",
         "detail": f"{months_none:.1f} months today" if months_none is not None else "no spending found"},
        {"ok": needed > 0 and last12["income"] >= needed, "text": "The business already earns the replacement revenue",
         "detail": f"{last12['income'] / needed * 100:.0f}% of the way over the last 12 months" if needed else "add your salary first"},
        {"ok": stored["health_new_monthly"] != DEFAULT_PROFILE["health_new_monthly"], "text": "A real health insurance quote is in the plan",
         "detail": "Price a plan at healthcare.gov (or COBRA) and enter it below"},
        {"ok": not db.rows("SELECT 1 FROM accounts WHERE type='credit' AND hidden=0 AND balance > 500 LIMIT 1"),
         "text": "No card balances carried", "detail": "Pay cards off while you still have a paycheck"},
    ]
    return {
        "year": year, "profile": stored, "used": p, "found": found, "businesses": biz, "business_id": bid,
        "business_name": next((b["name"] for b in biz if b["id"] == bid), None),
        "employee": emp, "independent": ind, "needed_revenue": round(needed, 2),
        "monthly_revenue": round(needed / 12, 2), "billable_hours": round(billable), "hourly": round(needed / billable, 2),
        "day_rate": round(needed / billable * 8, 2),
        "multiple": round(needed / emp["wages"], 2) if emp["wages"] else None,
        "last_12": last12, "progress": round(last12["income"] / needed * 100, 1) if needed else None,
        "burn": round(burn, 2), "burn_with_business": round(burn_with, 2),
        "runway_none": round(months_none, 1) if months_none is not None else None,
        "runway_pace": round(months_pace, 1) if months_pace is not None else None,
        "series": series, "labels": labels, "gap": gap, "checks": checks, "has_salary": bool(p["salary"]),
        "w2_year": wy, "salary_source": ("w2" if w2_gross else "tax") if stored["salary"] is None and found["salary"] else "typed",
    }
