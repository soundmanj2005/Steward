"""How your money compares with households your age.

Everything here is published survey data bundled with the app. Nothing about you is sent
anywhere: your numbers are computed on your server and lined up against the tables below.

The age is the signed-in person's own (Profile > Birth year), so each person in a household
sees the comparison for their age. The money is the household's, which is also how the
Survey of Consumer Finances counts it: one family, grouped by the age of its reference person.
"""
import datetime as dt

from . import db, reports, settings, states

# Survey dollars are 2022 dollars. CPI-U annual averages (BLS series CUUR0000SA0):
# 2022 = 292.655, 2024 = 313.689. Benchmarks are shown in 2024 dollars so they line up
# better with today's balances.
CPI_2022, CPI_2024 = 292.655, 313.689
INFLATE = CPI_2024 / CPI_2022

BANDS = [(0, 34, "Under 35"), (35, 44, "35 to 44"), (45, 54, "45 to 54"),
         (55, 64, "55 to 64"), (65, 74, "65 to 74"), (75, 200, "75 and older")]

# Federal Reserve Board, "Changes in U.S. Family Finances from 2019 to 2022: Evidence from the
# Survey of Consumer Finances" (October 2023). Thousands of 2022 dollars.
# Table 1: before-tax family income (for 2021), median and mean.
INCOME = {"Under 35": (60.5, 82.7), "35 to 44": (85.9, 169.9), "45 to 54": (91.9, 171.4),
          "55 to 64": (81.9, 175.9), "65 to 74": (60.9, 142.5), "75 and older": (49.1, 107.9)}
# Table 2: family net worth, median and mean.
NET_WORTH = {"Under 35": (39.0, 183.5), "35 to 44": (135.6, 549.6), "45 to 54": (247.2, 975.8),
             "55 to 64": (364.5, 1566.9), "65 to 74": (409.9, 1794.6), "75 and older": (335.6, 1624.1)}
# Net worth percentiles by age (10th, 25th, 75th, 90th, 99th), dollars of 2022, computed from the
# Fed's public 2022 SCF file with its survey weights (coastfirecalculator.io/net-worth-by-age).
# The Fed does not publish percentiles by age; the median above comes straight from Table 2.
NW_PCT = {
    "Under 35": (-12_800, 3_900, 152_600, 372_200, 2_375_100),
    "35 to 44": (100, 19_100, 415_000, 1_049_600, 7_009_500),
    "45 to 54": (4_200, 51_300, 800_000, 1_973_600, 12_525_000),
    "55 to 64": (5_500, 81_800, 1_122_200, 2_960_900, 17_627_000),
    "65 to 74": (4_900, 87_000, 1_176_100, 2_997_400, 19_908_000),
    "75 and older": (10_000, 93_600, 975_200, 2_699_000, 17_726_200),
}
# Retirement accounts (401(k), 403(b), IRAs and similar), SCF 2022: share of families with one
# (CRS In Focus IF12928, Feb 2025, for under 65; Fed SCF tables for 65+), and the median and
# mean balance among families that have one (Fed SCF 2022 tables), thousands of 2022 dollars.
RETIREMENT = {"Under 35": (49.6, 18.6, 49.2), "35 to 44": (61.5, 45.0, 141.5), "45 to 54": (62.2, 115.0, 313.2),
              "55 to 64": (57.0, 185.0, 537.7), "65 to 74": (51.0, 199.6, 609.4), "75 and older": (41.8, 129.5, 462.4)}
# The Fed report gives these for all ages only (Table 3 and Table 4, footnote 21).
CASH_ALL = (98.6, 8.0)            # % with checking/savings etc., median among them
DEBT_ALL = (77.4, 80.2)           # % with any debt, median among them
SAVED_ALL = 56                    # % of families who saved in the year before the survey

SOURCES = [
    {"name": "Federal Reserve Board, Survey of Consumer Finances 2022",
     "detail": "Changes in U.S. Family Finances from 2019 to 2022 (October 2023), Tables 1 to 4. Median and mean income and net worth by age.",
     "url": "https://www.federalreserve.gov/publications/files/scf23.pdf"},
    {"name": "Congressional Research Service, IF12928 (February 2025)",
     "detail": "Distribution of Retirement Account Balances: Analysis of the 2022 Survey of Consumer Finances. Share of households with retirement accounts by age.",
     "url": "https://www.congress.gov/crs-product/IF12928"},
    {"name": "Net worth percentiles by age",
     "detail": "Computed from the Fed's public 2022 SCF data file with its survey weights, by coastfirecalculator.io. The Fed publishes medians by age, not percentiles.",
     "url": "https://coastfirecalculator.io/net-worth-by-age/"},
    {"name": "BLS Consumer Price Index (CPI-U)",
     "detail": "Survey dollars from 2022 are raised by 7.2% to 2024 dollars (annual average 292.655 to 313.689).",
     "url": "https://www.bls.gov/cpi/"},
]

# Fidelity's savings guideline: retirement savings as a multiple of salary by age, to retire around 67.
# A rule of thumb, not survey data. https://www.fidelity.com/viewpoints/retirement/how-much-do-i-need-to-retire
FIDELITY_MULTIPLE = [(30, 1), (35, 2), (40, 3), (45, 4), (50, 6), (55, 7), (60, 8), (67, 10)]
FIDELITY_SAVE_PCT = 15   # of pay each year, counting the employer match

RETIREMENT_WORDS = ("401", "403", "457", "ira", "roth", "pension", "tsp", "retirement", "keogh", "sep", "simple")


def band(age: int) -> str:
    return next(label for lo, hi, label in BANDS if lo <= age <= hi)


def age_from(birth_year: int | None, today: dt.date) -> int | None:
    # The year alone is enough for an age band; someone born in 1985 counts as 41 for all of 2026.
    return today.year - birth_year if birth_year else None


def _k(v: float) -> float:
    return round(v * 1000 * INFLATE)


def percentile(value: float, group: str) -> float:
    """Where a net worth falls among families in the age group, 0 to 100, by straight lines
    between the known percentiles."""
    p10, p25, p75, p90, p99 = (x * INFLATE for x in NW_PCT[group])
    pts = [(10, p10), (25, p25), (50, NET_WORTH[group][0] * 1000 * INFLATE), (75, p75), (90, p90), (99, p99)]
    if value <= pts[0][1]:
        return 5.0 if value < pts[0][1] else 10.0
    if value >= pts[-1][1]:
        return 99.5
    for (pa, va), (pb, vb) in zip(pts, pts[1:]):
        if va <= value <= vb:
            return round(pa + (value - va) / (vb - va) * (pb - pa), 1) if vb > va else float(pa)
    return 50.0


def _verdict(value: float, median: float) -> str:
    if median <= 0:
        return "even"
    r = value / median
    return "well_above" if r >= 1.5 else "above" if r >= 1.05 else "even" if r >= 0.95 else "below" if r >= 0.5 else "well_below"


def _mine(today: dt.date) -> dict:
    s = reports.summary()
    start = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
    for _ in range(11):
        start = (start - dt.timedelta(days=1)).replace(day=1)
    end = today.replace(day=1) - dt.timedelta(days=1)
    cf = reports.cashflow(start, end, "month")
    first = reports.first_transaction_date()
    months = max(1, min(12, (end.year - max(first, start).year) * 12 + end.month - max(first, start).month + 1)) if first <= end else 0
    income = cf["totals"]["income"] / months * 12 if months else 0
    spending = cf["totals"]["spending"] / months * 12 if months else 0
    accts = db.rows("SELECT name, type, subtype, balance FROM accounts WHERE hidden=0")
    ret_accts = [a for a in accts if a["type"] == "investment" and _is_retirement(a)]
    retirement = sum(a["balance"] or 0 for a in ret_accts)
    cash = sum(a["balance"] or 0 for a in accts if a["type"] == "depository")
    w2 = None
    try:
        y = db.rows("SELECT MAX(year) y FROM w2s")[0]["y"]
        if y:
            w2 = {"year": y, "wages": sum(max(r["wages"] or 0, r["medicare_wages"] or 0)
                                         for r in db.rows("SELECT wages, medicare_wages FROM w2s WHERE year=?", (y,)))}
            from . import w2 as w2mod
            t = w2mod.year_totals(y)
            w2["retirement"] = t["retirement"] if t else 0
    except Exception:  # the W-2 table may not exist on a very old database
        w2 = None
    # the Dashboard health score's window: the last 3 full months
    s3 = (end.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
    s3 = (s3 - dt.timedelta(days=1)).replace(day=1)
    t3 = reports.cashflow(s3, end, "month")["totals"]
    rate3 = round(t3["savings_rate"], 1) if t3["savings_rate"] is not None else None
    period12 = reports.month_span(max(first, start), end) if months else None
    period3 = reports.month_span(s3, end)
    return {"net_worth": s["net_worth"], "debt": s["liabilities"], "income": income, "spending": spending,
            "rate3": rate3, "period12": period12, "period3": period3,
            "months": months, "retirement": retirement, "cash": cash, "w2": w2,
            "retirement_accounts": [{"name": a["name"], "subtype": a["subtype"], "balance": round(a["balance"] or 0)}
                                    for a in sorted(ret_accts, key=lambda a: -(a["balance"] or 0))]}


def _is_retirement(a: dict) -> bool:
    """A 401(k), IRA and the like, by the account type the bank reports or, failing that, its name."""
    sub = (a["subtype"] or "").lower()
    if any(w in sub for w in RETIREMENT_WORDS):
        return True
    if sub in ("529", "hsa", "brokerage", "education savings account"):
        return False
    import re
    name = (a["name"] or "").lower()
    return bool(re.search(r"401|403|457|\bira\b|roth|pension|\btsp\b|retire|\bsep\b", name))


def fidelity_multiple(age: int) -> float:
    """Fidelity's target multiple of salary at an age, by straight lines between its checkpoints."""
    pts = FIDELITY_MULTIPLE
    if age <= pts[0][0]:
        return max(pts[0][1] * (age - 22) / (pts[0][0] - 22), 0) if age > 22 else 0.0
    for (a1, m1), (a2, m2) in zip(pts, pts[1:]):
        if a1 <= age <= a2:
            return round(m1 + (age - a1) / (a2 - a1) * (m2 - m1), 2)
    return float(pts[-1][1])


def compare(birth_year: int | None, today: dt.date | None = None, zip_code: str | None = None) -> dict:
    today = today or dt.date.today()
    age = age_from(birth_year, today)
    st = states.from_zip(zip_code)
    out = {"birth_year": birth_year, "age": age, "sources": SOURCES + ([states.SOURCE] if st else []), "dollars": "2024 dollars",
           "zip": zip_code, "state": {"code": st, "name": states.NAMES[st]} if st else None,
           "survey_year": 2022, "bands": [b[2] for b in BANDS]}
    if age is None:
        return {**out, "ready": False}
    g = band(age)
    m = _mine(today)
    metrics = []

    med, mean = NET_WORTH[g]
    pct = percentile(m["net_worth"], g)
    metrics.append({
        "key": "net_worth", "label": "Net worth", "you": round(m["net_worth"]), "median": _k(med), "mean": _k(mean),
        "percentile": pct, "verdict": _verdict(m["net_worth"], _k(med)), "scope": "age",
        "points": [{"p": p, "value": round(v * INFLATE)} for p, v in zip((10, 25, 75, 90, 99), NW_PCT[g])],
        "note": "Everything you own (accounts, home, car and other assets you added) minus everything you owe. "
                "The average is pulled up by the very richest families, so the median is the fairer yardstick.",
    })

    med, mean = INCOME[g]
    income, basis = m["income"], "cash"
    if m["w2"] and m["w2"]["wages"] > income:
        income, basis = m["w2"]["wages"], "w2"
    metrics.append({
        "key": "income", "label": "Household income", "you": round(income), "median": _k(med), "mean": _k(mean),
        "verdict": _verdict(income, _k(med)), "scope": "age", "basis": basis, "state": _state_income(st, income, _k(med)),
        "note": (f"Your {m['w2']['year']} W-2 wages, before taxes and 401(k)." if basis == "w2" else
                 f"Income that reached your accounts over the last {m['months']} full months, scaled to a year. That's after taxes "
                 "and 401(k), so it reads low next to the survey's before-tax income. Read your W-2 on the Documents tab for a fairer match.")
                if m["months"] or basis == "w2" else "No income found yet.",
    })

    have, med, mean = RETIREMENT[g]
    metrics.append({
        "key": "retirement", "label": "Retirement savings", "you": round(m["retirement"]), "median": _k(med), "mean": _k(mean),
        "verdict": _verdict(m["retirement"], _k(med)), "scope": "age", "share_with": have,
        "note": f"401(k), 403(b), IRA and similar accounts. {have:.0f}% of families your age have one; the median is among those who do.",
        "accounts": m["retirement_accounts"], "guide": _retirement_guide(age, m["retirement"], income, basis, m["w2"]),
    })

    have, med = CASH_ALL
    months_cash = reports.emergency_fund(today)["months"]  # same figure as the Dashboard health score
    metrics.append({
        "key": "cash", "label": "Emergency fund", "you": round(m["cash"]), "median": _k(med), "scope": "all",
        "verdict": _verdict(m["cash"], _k(med)), "months": round(months_cash, 1) if months_cash is not None else None,
        "note": "Checking and savings. The survey's median for families of every age is the comparison here, since it isn't "
                "published by age. " + (f"Yours covers {months_cash:.1f} months of your spending; 3 to 6 months is the usual guideline."
                                        if months_cash is not None else "Add transactions to see how many months it covers."),
    })

    have, med = DEBT_ALL
    metrics.append({
        "key": "debt", "label": "Debt", "you": round(m["debt"]), "median": _k(med), "scope": "all", "share_with": have,
        "verdict": _verdict(m["debt"], _k(med)), "lower_is_better": True,
        "note": f"Mortgage, loans and card balances. {have:.0f}% of families carry some debt; the median is among them, for every age "
                "(the Fed doesn't publish it by age).",
    })

    rate = (m["income"] - m["spending"]) / m["income"] * 100 if m["income"] > 0 else None
    metrics.append({
        "key": "savings_rate", "label": "Savings rate", "you": round(rate, 1) if rate is not None else None, "scope": "guide",
        "period": m["period12"], "recent": {"value": m["rate3"], "period": m["period3"]},
        "percent": True, "verdict": None if rate is None else "above" if rate >= 20 else "even" if rate >= 10 else "below",
        "note": f"Share of take-home income you kept over the last {m['months']} full months ({m['period12']}). The Dashboard's health "
                f"score uses only the last 3 full months, so the two can differ a lot after a big expense or a bonus. No survey publishes this by age; "
                f"{SAVED_ALL}% of families saved anything at all in the year before the 2022 Fed survey, and 20% is a common target." if m["months"]
                else "No income found yet.",
    })
    return {**out, "ready": True, "group": g, "metrics": metrics}


def _retirement_guide(age: int, balance: float, income: float, basis: str, w2: dict | None) -> dict | None:
    """Fidelity's salary-multiple rule of thumb for your age, and what your W-2 says you put in."""
    if income <= 0:
        return None
    target_x = fidelity_multiple(age)
    out = {"multiple": round(balance / income, 2), "target_multiple": target_x, "target": round(target_x * income),
           "salary": round(income), "salary_basis": basis, "save_pct": FIDELITY_SAVE_PCT}
    out["verdict"] = _verdict(balance, out["target"]) if out["target"] else None
    if w2 and w2.get("retirement") and w2.get("wages"):
        out["contrib"] = {"year": w2["year"], "amount": round(w2["retirement"]),
                          "pct": round(w2["retirement"] / w2["wages"] * 100, 1)}
    return out


def _state_income(st: str | None, income: float, age_median: float) -> dict | None:
    """Your income next to your state's median household income (Census ACS, all ages), and an
    estimate for your age group: the national median for your age scaled by how your state's
    median compares with the nation's. Census doesn't publish state medians by age in S1901."""
    if not st:
        return None
    ratio = states.MEDIAN_INCOME[st] / states.US_MEDIAN_INCOME
    state_median = round(states.MEDIAN_INCOME[st] * states.INFLATE_2023)
    est = round(age_median * ratio)
    return {"code": st, "name": states.NAMES[st], "median": state_median, "ratio": round(ratio, 3),
            "age_estimate": est, "verdict": _verdict(income, state_median), "age_verdict": _verdict(income, est)}


def profile_for(user: dict | None) -> tuple[int | None, str | None]:
    """(birth year, ZIP code) of the signed-in person, or of the household without sign-ins."""
    if user:
        r = db.rows("SELECT birth_year, zip FROM users WHERE id=?", (user["id"],))
        return (r[0]["birth_year"], r[0]["zip"]) if r else (None, None)
    return settings.get("birth_year"), settings.get("zip")


def clean_birth_year(v) -> int | None:
    if v in (None, ""):
        return None
    try:
        y = int(str(v).strip())
    except ValueError:
        raise ValueError("Enter the year you were born, e.g. 1985")
    this = dt.date.today().year
    if not this - 110 <= y <= this - 14:
        raise ValueError(f"Enter a birth year between {this - 110} and {this - 14}")
    return y
