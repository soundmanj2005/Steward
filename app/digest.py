"""Monthly email digest: last month on one page, in your inbox.

Sent once a month on the day you pick (the 1st by default), at the daily sync hour, through
the SMTP server in .env. It covers income vs spending, net worth, where the money went,
budgets that went over, the biggest purchases, your businesses, the next estimated tax
payment, bills coming up, documents about to expire, and how the go-independent plan is
tracking. Sections for features you've turned off are left out.

Preview it any time under Settings > Monthly digest, or send one now to check it arrives.
"""
import datetime as dt
import smtplib
from html import escape

from . import config, db, reports, settings
from .dates import fmt_date

SCHEMA = ""  # uses the settings table (digest_last)


def init(c) -> None:
    pass


def _money(v: float, cents: bool = False) -> str:
    if v is None:
        return "—"
    s = f"${abs(v):,.2f}" if cents else f"${abs(v):,.0f}"
    return ("-" if v < 0 else "") + s


def _month_bounds(month: str) -> tuple[dt.date, dt.date]:
    y, m = map(int, month.split("-"))
    start = dt.date(y, m, 1)
    end = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    return start, end


def previous_month(today: dt.date) -> str:
    return (today.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")


def _nw_on(day: dt.date) -> float | None:
    rows = db.rows("""SELECT s.account_id, s.balance FROM snapshots s JOIN accounts a ON a.id=s.account_id
                      WHERE a.hidden=0 AND s.date = (SELECT MAX(date) FROM snapshots x WHERE x.account_id=s.account_id AND x.date <= ?)""",
                   (day.isoformat(),))
    return round(sum(r["balance"] for r in rows), 2) if rows else None


def build(month: str | None = None, today: dt.date | None = None) -> dict:
    """Everything in the digest, as data; html() and text() lay it out."""
    today = today or dt.date.today()
    month = month or previous_month(today)
    start, end = _month_bounds(month)
    prev_start, prev_end = _month_bounds((start - dt.timedelta(days=1)).strftime("%Y-%m"))
    on = settings.on
    cf = reports.cashflow(start, end, "month")["totals"]
    prev = reports.cashflow(prev_start, prev_end, "month")["totals"]
    nw_end, nw_start = _nw_on(end), _nw_on(start - dt.timedelta(days=1))
    out = {"month": month, "label": start.strftime("%B %Y"), "sections": []}
    out["headline"] = {"income": cf["income"], "spending": cf["spending"], "savings": cf["savings"], "savings_rate": cf["savings_rate"],
                       "prev_spending": prev["spending"], "net_worth": nw_end,
                       "net_worth_change": round(nw_end - nw_start, 2) if nw_end is not None and nw_start is not None else None}

    from .business import personal_only_sql
    cats = db.rows(f"""SELECT t.category, -SUM(t.amount) total FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                       WHERE t.date BETWEEN ? AND ? AND a.hidden=0{personal_only_sql()} GROUP BY t.category""", (start.isoformat(), end.isoformat()))
    pcats = {r["category"]: r["total"] for r in db.rows(f"""SELECT t.category, -SUM(t.amount) total FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                       WHERE t.date BETWEEN ? AND ? AND a.hidden=0{personal_only_sql()} GROUP BY t.category""", (prev_start.isoformat(), prev_end.isoformat()))}
    from .categorize import INCOME_CATEGORIES, NON_CASHFLOW
    top = sorted((r for r in cats if r["category"] not in NON_CASHFLOW | INCOME_CATEGORIES and r["total"] > 0), key=lambda r: -r["total"])[:6]
    out["sections"].append({"title": "Where the money went", "rows": [
        [r["category"], _money(r["total"]), _change(r["total"], pcats.get(r["category"]))] for r in top]})

    big = db.rows("""SELECT t.date, t.name, t.amount, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                      WHERE t.date BETWEEN ? AND ? AND t.amount < 0 AND a.hidden=0 AND t.category NOT IN ('Transfer','Credit Card Payment','Investments')
                      ORDER BY t.amount LIMIT 5""", (start.isoformat(), end.isoformat()))
    if big:
        out["sections"].append({"title": "Biggest purchases", "rows": [
            [f"{fmt_date(dt.date.fromisoformat(t['date']), '%b %-d')} · {t['name'].title()[:40]}", _money(-t["amount"], True), t["account"]] for t in big]})

    if on("budgets"):
        from . import budgets
        b = budgets.report(month)
        over = [r for r in b["rows"] if r["status"] == "over"]
        if b["rows"]:
            out["sections"].append({"title": "Budgets", "note": f"{_money(b['totals']['spent'])} of {_money(b['totals']['budget'])} budgeted." +
                                    ("" if over else " Every budget stayed on track."),
                                    "rows": [[r["category"], f"{_money(r['spent'])} of {_money(r['budget'])}", f"{_money(-r['remaining'])} over"] for r in over]})

    if on("business"):
        from . import business
        biz = business.listing()
        rows = []
        for x in biz:
            p = business.pnl(start.year, x["id"], through=end)
            mrow = next((m for m in p["months"] if m["month"] == month), None)
            if mrow and (mrow["income"] or mrow["expenses"]):
                rows.append([x["name"], f"{_money(mrow['income'])} in, {_money(mrow['expenses'])} out", f"{_money(p['profit'])} profit so far in {start.year}"])
        note = None
        if on("mileage"):
            from . import mileage
            d = mileage.deductions(start.year, None, through=end)
            month_miles = sum(t["total_miles"] for t in mileage._trip_rows(start.year, None, through=end) if t["date"].startswith(month))
            if d["trips"]:
                note = f"{month_miles:,.0f} business miles logged in {start.strftime('%B')}; {d['miles']:,.0f} this year, worth {_money(d['mileage'])} in deductions."
        if rows or note:
            out["sections"].append({"title": "Your businesses", "rows": rows, "note": note})

    if on("taxes") and on("business"):
        from . import taxes
        try:
            est = taxes.estimate(None, today)
            if est["has_business"] and est["next"]:
                q = est["next"]
                out["sections"].append({"title": "Estimated taxes", "note":
                    f"{q['label']} is due {fmt_date(dt.date.fromisoformat(q['due']), '%b %-d')}: about {_money(q['owed_now'])} to stay on track. "
                    f"{_money(est['paid'])} paid of about {_money(est['total'])} for {est['year']}.", "rows": []})
        except Exception as e:  # a tax problem shouldn't stop the digest
            print("digest taxes failed:", e)

    if on("bills"):
        from . import bills
        soon = [b for b in bills.report()["bills"] if b["state"] != "paid" and 0 <= b["days"] <= 14 or b["state"] == "overdue"]
        if soon:
            out["sections"].append({"title": "Bills in the next two weeks", "rows": [
                [b["name"], _money(b["typical"]) if b["typical"] else "", ("overdue" if b["state"] == "overdue" else fmt_date(dt.date.fromisoformat(b["due"]), "%b %-d")) +
                 (" · autopay" if b["autopay"] else "")] for b in soon[:10]]})

    if on("subscriptions"):
        from . import subscriptions
        s = subscriptions.report()
        if s["totals"]["count"]:
            ups = [x for x in s["subscriptions"] if x["status"] == "active" and x["change"] and x["change"]["to"] > x["change"]["from"]
                   and x["change"]["date"][:7] == month]
            out["sections"].append({"title": "Subscriptions", "note": f"{s['totals']['count']} active, {_money(s['totals']['monthly'])} a month ({_money(s['totals']['yearly'])} a year).",
                                    "rows": [[x["name"], f"{_money(x['change']['from'], True)} → {_money(x['change']['to'], True)}", "went up"] for x in ups]})

    if on("goals"):
        from . import goals
        g = goals.report()["goals"]
        if g:
            out["sections"].append({"title": "Savings goals", "rows": [
                [x["name"], f"{_money(x['current'])} of {_money(x['target'])}", {"done": "reached", "on_track": "on track", "behind": "behind", "no_date": ""}.get(x["state"], "")]
                for x in g[:6]]})

    if on("documents"):
        from . import documents
        lst = documents.listing()
        soon = [d for d in lst["expiring"] if d["days_left"] is not None and d["days_left"] <= 60]
        chk = lst["checklist"]
        note = f"{chk['missing']} tax form{'s' if chk['missing'] != 1 else ''} for {chk['year']} not in the vault yet." if chk["missing"] and today.month <= 4 else None
        if soon or note:
            out["sections"].append({"title": "Documents", "note": note, "rows": [
                [d["title"], "expired" if d["days_left"] < 0 else f"expires in {d['days_left']} days", fmt_date(dt.date.fromisoformat(d["expires"]), "%b %-d, %Y")] for d in soon]})

    if on("credit"):
        from . import credit
        r = credit.report()
        if r["latest"]:
            x = r["latest"][0]
            out["sections"].append({"title": "Credit", "note": f"{x['bureau']} {x['score']} ({x['band']})" +
                                    (f", {'+' if x['change'] > 0 else ''}{x['change']} since {fmt_date(dt.date.fromisoformat(x['prev_date']), '%b %-d')}" if x["change"] else "") +
                                    (f". {r['new_count']} new item{'s' if r['new_count'] != 1 else ''} on your reports to check." if r["new_count"] else "."), "rows": []})

    if on("independence"):
        from . import independence
        try:
            ind = independence.report(today)
            if ind["has_salary"] and ind["needed_revenue"]:
                out["sections"].append({"title": "Going independent", "note":
                    f"{ind['business_name'] or 'Your business'} earned {_money(ind['last_12']['income'])} over the last 12 months, "
                    f"{ind['progress']:.0f}% of the {_money(ind['needed_revenue'])} a year that replaces your job. "
                    f"Cash covers {ind['runway_none']:.1f} months with no client income.", "rows": []})
        except Exception as e:
            print("digest independence failed:", e)

    if on("health"):
        from . import insights
        h = insights.health(today)
        out["sections"].append({"title": "Financial health", "note": f"{h['score']} out of 100 ({h['grade']})." + (f" Next step: {h['tips'][0]}" if h["tips"] else ""), "rows": []})
    return out


def _change(now: float, before: float | None) -> str:
    if not before:
        return "new"
    pct = (now - before) / before * 100
    if abs(pct) < 5:
        return "about the same"
    return f"{'up' if pct > 0 else 'down'} {abs(pct):.0f}%"


def html(d: dict) -> str:
    h = d["headline"]
    tile = lambda label, val, sub="": (f'<td style="padding:12px;border:1px solid #e4e7ec;border-radius:8px;width:25%;vertical-align:top">'
                                      f'<div style="font-size:12px;color:#667085">{label}</div><div style="font-size:20px;font-weight:600;margin-top:2px">{val}</div>'
                                      f'<div style="font-size:12px;color:#667085">{sub}</div></td>')
    nwc = h["net_worth_change"]
    tiles = (tile("Income", _money(h["income"])) + tile("Spending", _money(h["spending"]), _change(h["spending"], h["prev_spending"]) + " vs the month before") +
             tile("Saved", _money(h["savings"]), f"{h['savings_rate']:.0f}% of income" if h["savings_rate"] is not None else "") +
             tile("Net worth", _money(h["net_worth"]) if h["net_worth"] is not None else "—",
                  (("+" if nwc >= 0 else "") + _money(nwc) + " this month") if nwc is not None else ""))
    parts = []
    for s in d["sections"]:
        rows = "".join("<tr>" + "".join(f'<td style="padding:6px 8px;border-bottom:1px solid #f0f1f3;{"text-align:right;white-space:nowrap" if i else ""}">{escape(str(c))}</td>'
                                        for i, c in enumerate(r)) + "</tr>" for r in s["rows"])
        parts.append(f'<h2 style="font-size:16px;margin:24px 0 6px">{escape(s["title"])}</h2>' +
                     (f'<p style="margin:0 0 6px;color:#344054">{escape(s["note"])}</p>' if s.get("note") else "") +
                     (f'<table style="border-collapse:collapse;width:100%;font-size:14px">{rows}</table>' if rows else ""))
    return f"""<!doctype html><html><body style="margin:0;background:#f6f7f9">
<div style="max-width:640px;margin:0 auto;padding:24px 16px;font:14px/1.5 -apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#101828;background:#fff">
<div style="font-size:13px;color:#256abf;font-weight:600">Steward</div>
<h1 style="font-size:22px;margin:4px 0 16px">Your {escape(d['label'])}</h1>
<table style="border-collapse:separate;border-spacing:6px;width:100%;margin:0 -6px"><tr>{tiles}</tr></table>
{''.join(parts)}
<p style="margin-top:28px;font-size:12px;color:#667085">From Steward on your own server. Change or stop this under Settings &gt; Monthly digest.</p>
</div></body></html>"""


def text(d: dict) -> str:
    h = d["headline"]
    lines = [f"Steward: your {d['label']}", "",
             f"Income {_money(h['income'])} · Spending {_money(h['spending'])} · Saved {_money(h['savings'])}" +
             (f" ({h['savings_rate']:.0f}%)" if h["savings_rate"] is not None else ""),
             f"Net worth {_money(h['net_worth'])}" + (f" ({'+' if h['net_worth_change'] >= 0 else ''}{_money(h['net_worth_change'])} this month)" if h["net_worth_change"] is not None else "")
             if h["net_worth"] is not None else ""]
    for s in d["sections"]:
        lines += ["", s["title"].upper()]
        if s.get("note"):
            lines.append(s["note"])
        lines += ["  " + " · ".join(str(c) for c in r if c) for r in s["rows"]]
    lines += ["", "Change or stop this under Settings > Monthly digest."]
    return "\n".join(lines)


def recipient() -> str:
    s = settings.get_all()
    return s["digest_to"] or s["email_to"]


def send(month: str | None = None, today: dt.date | None = None) -> dict:
    to = recipient()
    if not config.SMTP_HOST:
        raise ValueError("Email needs STEWARD_SMTP_HOST, STEWARD_SMTP_USER and STEWARD_SMTP_PASSWORD in .env")
    if not to:
        raise ValueError("Add the address to send it to")
    d = build(month, today)
    from . import alerts
    try:
        alerts.email(f"Steward: your {d['label']}", text(d), html(d), to=to)
    except (OSError, smtplib.SMTPException) as e:
        raise ValueError(f"Sending failed: {e}")
    return {"sent": True, "to": to, "month": d["month"]}


def run_scheduled(today: dt.date | None = None) -> dict | None:
    """Called by the daily loop: sends last month's digest once, on or after the chosen day."""
    today = today or dt.date.today()
    if not settings.on("digest") or not config.SMTP_HOST or not recipient():
        return None
    if today.day < settings.get("digest_day"):
        return None
    month = previous_month(today)
    last = db.rows("SELECT value FROM settings WHERE key='digest_last'")
    if last and last[0]["value"].strip('"') >= month:
        return None
    from .alerts import _demo_only
    if _demo_only():
        return None
    r = send(month, today)
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('digest_last', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (f'"{month}"',))
    return r


def status() -> dict:
    last = db.rows("SELECT value FROM settings WHERE key='digest_last'")
    return {"smtp": bool(config.SMTP_HOST), "to": recipient(), "last": last[0]["value"].strip('"') if last else None}
