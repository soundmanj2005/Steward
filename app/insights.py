"""Financial health score and net worth milestones."""
import datetime as dt

from . import bills, db, reports, settings

GRACE_LATE = 5   # a bill paid this many days after its due date still counts as on time


def _full_months(n: int, today: dt.date) -> tuple[dt.date, dt.date]:
    end = today.replace(day=1) - dt.timedelta(days=1)
    start = end.replace(day=1)
    for _ in range(n - 1):
        start = (start - dt.timedelta(days=1)).replace(day=1)
    return start, end


def _bills_on_time(today: dt.date) -> tuple[int, int]:
    on_time = total = 0
    first = db.rows("SELECT MIN(date) d FROM transactions")[0]["d"]
    first_tx = dt.date.fromisoformat(first) if first else today
    for b in db.rows("SELECT * FROM bills"):
        s = bills.status(b, today)
        paid = [dt.date.fromisoformat(h["date"]) for h in s["history"]]
        due = dt.date.fromisoformat(s["due"])
        if s["state"] == "paid":
            due = bills.occurrences(b, due - dt.timedelta(days=1))[0]  # start from the cycle before
        for _ in range(6):
            if due < first_tx or (today - due).days > 190:
                break
            if due <= today - dt.timedelta(days=GRACE_LATE):
                total += 1
                if any(due - dt.timedelta(days=bills.GRACE_DAYS) <= p <= due + dt.timedelta(days=GRACE_LATE) for p in paid):
                    on_time += 1
            due = bills.occurrences(b, due - dt.timedelta(days=1))[0]
    return on_time, total


def health(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    start, end = _full_months(3, today)
    cf = reports.cashflow(start, end, "month")
    income = cf["totals"]["income"] / 3
    spending = cf["totals"]["spending"] / 3
    parts = []

    rate = (income - spending) / income * 100 if income > 0 else None
    parts.append({
        "key": "savings", "label": "Savings rate (last 3 months)", "max": 25,
        "score": round(max(min((rate or 0) / 20, 1), 0) * 25, 1),
        "value": f"{rate:.0f}% of income" if rate is not None else "no income found",
        "detail": "Share of income left after spending, last 3 full months. 20% or more scores full marks.",
        "tip": "Move a set amount to savings right after each paycheck, even $100, and trim the biggest category that grew." if (rate or 0) < 20 else None,
    })

    ef = reports.emergency_fund(today)
    months, typical = ef["months"], ef["monthly_spending"]
    parts.append({
        "key": "emergency", "label": "Emergency fund", "max": 25,
        "score": round(max(min((months or 0) / 6, 1), 0) * 25, 1),
        "value": f"{months:.1f} months of spending" if months is not None else "no spending found",
        "detail": "Checking and savings divided by your average month of spending over the last 12 full months "
                  "(the same figure as Reports > People my age). 6 months scores full marks.",
        "tip": f"Build cash toward {6 * typical:,.0f} dollars (6 months). A savings goal on your savings account tracks it." if (months or 0) < 6 else None,
    })

    debt_pay = -sum(r["s"] for r in db.rows(
        """SELECT SUM(t.amount) s FROM tx_lines t JOIN accounts a ON a.id=t.account_id
           WHERE t.category IN ('Loan Payment', 'Housing') AND t.amount < 0 AND a.hidden=0 AND t.date BETWEEN ? AND ?""",
        (start.isoformat(), end.isoformat())) if r["s"]) / 3
    dti = debt_pay / income * 100 if income > 0 else None
    parts.append({
        "key": "debt", "label": "Debt payments", "max": 25,
        "score": round((1 - max(min(((dti or 0) - 20) / 30, 1), 0)) * 25, 1) if dti is not None else 0,
        "value": f"{dti:.0f}% of income" if dti is not None else "no income found",
        "detail": "Mortgage, rent and loan payments as a share of income. 20% or less scores full marks; 50% scores zero.",
        "tip": "Put extra toward the highest-interest loan first; once one is paid off, roll its payment into the next." if (dti or 0) > 20 else None,
    })

    on_time, total = _bills_on_time(today)
    if total:
        share = on_time / total
        parts.append({
            "key": "bills", "label": "Bills on time", "max": 25, "score": round(share * 25, 1),
            "value": f"{on_time} of {total} paid on time",
            "detail": "Bill payments in the last 6 months made by their due date (5 days' grace).",
            "tip": "Turn on autopay for the bills that slipped, or set the alert for bills due in 3 days." if share < 1 else None,
        })
    raw = sum(p["score"] for p in parts)
    best = sum(p["max"] for p in parts)
    score = round(raw / best * 100) if best else 0
    grade = "Excellent" if score >= 80 else "Good" if score >= 65 else "Fair" if score >= 50 else "Needs work"
    tips = [p["tip"] for p in sorted(parts, key=lambda p: p["score"] / p["max"]) if p["tip"]][:3]
    return {"score": score, "grade": grade, "parts": parts, "tips": tips,
            "period": reports.month_span(start, end),
            "monthly_income": round(income, 2), "monthly_spending": round(spending, 2)}


def milestones(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    first = db.rows("SELECT MIN(date) d FROM snapshots")[0]["d"]
    days = (today - dt.date.fromisoformat(first)).days + 1 if first else 1
    hist = reports.net_worth_history(max(days, 1))
    targets = settings.get("milestones")
    reached, nxt = [], None
    current = hist["net_worth"][-1] if hist["net_worth"] else 0
    for t in targets:
        when = next((d for d, v in zip(hist["dates"], hist["net_worth"]) if v >= t), None)
        if when and current >= t:
            reached.append({"amount": t, "date": when, "before_history": when == hist["dates"][0]})
        elif nxt is None:
            nxt = t
    prev = reached[-1]["amount"] if reached else 0
    progress = None
    if nxt:
        progress = round(max(min((current - prev) / (nxt - prev) * 100, 100), 0), 1)
    # Pace over the last year, to say roughly when the next one lands
    eta = None
    if nxt and len(hist["net_worth"]) > 60:
        span = min(365, len(hist["net_worth"]) - 1)
        per_day = (hist["net_worth"][-1] - hist["net_worth"][-1 - span]) / span
        if per_day > 0:
            eta = (today + dt.timedelta(days=round((nxt - current) / per_day))).isoformat()
    return {"current": round(current, 2), "reached": reached, "next": nxt, "progress": progress, "eta": eta,
            "since": prev}
