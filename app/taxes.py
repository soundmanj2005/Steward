"""Tax helper: quarterly estimated taxes on your business profit, and a year-end package for
your accountant.

The estimate covers only the tax your business income adds on top of your W-2 job, since
your employer already withholds for that:
  - self-employment tax (Social Security and Medicare) on 92.35% of profit, with Social
    Security capped at the wage base minus your W-2 wages,
  - the extra federal income tax that profit causes at your bracket, after half the SE tax
    and the 20% qualified business income deduction,
  - a flat state rate you set.
Profit so far this year is projected to a full year, split into four payments (Apr 15,
Jun 15, Sep 15, Jan 15), and compared with the payments Steward finds in your transactions
(IRS USATAXPYMT / EFTPS / 1040-ES) plus any you record.

This is a planning estimate, not tax advice. Figures are for 2026 and live in TABLES.
"""
import csv
import datetime as dt
import io
import json
import zipfile
from html import escape

from . import business, db
from .dates import fmt_date

SCHEMA = """
CREATE TABLE IF NOT EXISTS tax_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    year INTEGER NOT NULL,            -- the tax year it counts toward
    date TEXT NOT NULL,
    amount REAL NOT NULL,
    jurisdiction TEXT DEFAULT 'federal',  -- federal | state
    note TEXT
);
"""
# 2026 tax year (IRS Rev. Proc. 2025-32 and SSA's 2026 wage base). Check these each year.
TABLES = {
    2026: {
        "standard": {"single": 16100, "mfj": 32200, "hoh": 24150, "mfs": 16100},
        "brackets": {
            "single": [(12400, .10), (50400, .12), (105700, .22), (201775, .24), (256225, .32), (640600, .35), (None, .37)],
            "mfj": [(24800, .10), (100800, .12), (211400, .22), (403550, .24), (512450, .32), (768700, .35), (None, .37)],
            "hoh": [(17700, .10), (67450, .12), (105700, .22), (201750, .24), (256200, .32), (640600, .35), (None, .37)],
            "mfs": [(12400, .10), (50400, .12), (105700, .22), (201775, .24), (256225, .32), (384350, .35), (None, .37)],
        },
        "ss_wage_base": 184500,
        "addl_medicare": {"single": 200000, "mfj": 250000, "hoh": 200000, "mfs": 125000},
        # QBI deduction phases out for service businesses (consulting) above these taxable incomes
        "qbi_threshold": {"single": 201750, "mfj": 403500, "hoh": 201750, "mfs": 201750},
        "qbi_range": {"single": 75000, "mfj": 150000, "hoh": 75000, "mfs": 75000},
    },
}
STATUSES = {"single": "Single", "mfj": "Married filing jointly", "hoh": "Head of household", "mfs": "Married filing separately"}
DEFAULT_PROFILE = {
    "filing_status": "single",
    "w2_wages": 0,          # yearly gross pay from your job (box 1 of your W-2)
    "w2_ss_wages": 0,       # box 3, when it differs from box 1 (0 = use W-2 wages)
    "other_income": 0,      # interest, a spouse's wages, ...
    "state_rate": 0,        # % of business profit, e.g. 4.5 for a flat-rate state, 0 for none
    "qbi": True,            # take the 20% qualified business income deduction
    "service_business": True,  # consulting counts as a specified service business for QBI limits
    "projection": "annualize",  # annualize | ytd (use only what's happened so far)
}
PAYMENT_WORDS = ("usataxpymt", "eftps", "1040es", "1040-es", "est tax", "estimated tax", "irs direct pay", "irs tax pymt")


def init(c) -> None:
    c.executescript(SCHEMA)


def tables(year: int) -> dict:
    return TABLES.get(year) or TABLES[max(k for k in TABLES if k <= year) if any(k <= year for k in TABLES) else min(TABLES)]


def get_profile() -> dict:
    r = db.rows("SELECT value FROM settings WHERE key='tax_profile'")
    return {**DEFAULT_PROFILE, **(json.loads(r[0]["value"]) if r else {})}


def set_profile(body: dict) -> dict:
    p = get_profile()
    for k, v in body.items():
        if k == "filing_status":
            if v not in STATUSES:
                raise ValueError("Pick a filing status")
            p[k] = v
        elif k in ("w2_wages", "w2_ss_wages", "other_income", "state_rate"):
            try:
                n = round(float(str(v or 0).replace("$", "").replace(",", "").replace("%", "")), 2)
            except ValueError:
                raise ValueError("Enter a number")
            if n < 0 or (k == "state_rate" and n > 15):
                raise ValueError("That number doesn't look right")
            p[k] = n
        elif k in ("qbi", "service_business"):
            p[k] = bool(v)
        elif k == "projection":
            p[k] = "ytd" if v == "ytd" else "annualize"
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('tax_profile', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (json.dumps(p),))
    return p


def income_tax(taxable: float, status: str, year: int) -> float:
    tax, lo = 0.0, 0.0
    for hi, rate in tables(year)["brackets"][status]:
        top = taxable if hi is None else min(taxable, hi)
        if top > lo:
            tax += (top - lo) * rate
        if hi is None or taxable <= hi:
            break
        lo = hi
    return max(tax, 0.0)


def marginal_rate(taxable: float, status: str, year: int) -> float:
    for hi, rate in tables(year)["brackets"][status]:
        if hi is None or taxable <= hi:
            return rate
    return 0.37


def due_dates(year: int) -> list[tuple[str, dt.date]]:
    def roll(d):  # a weekend due date moves to Monday
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        return d
    return [("Q1", roll(dt.date(year, 4, 15))), ("Q2", roll(dt.date(year, 6, 15))),
            ("Q3", roll(dt.date(year, 9, 15))), ("Q4", roll(dt.date(year + 1, 1, 15)))]


def payments(year: int) -> list[dict]:
    """Estimated payments for a tax year: found in transactions between Jan 16 of the year and
    Jan 15 of the next, plus ones you recorded."""
    start, end = dt.date(year, 1, 16), dt.date(year + 1, 1, 31)
    found = []
    for t in db.rows("""SELECT t.id, t.date, t.name, t.amount, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t JOIN accounts a ON a.id=t.account_id
                        WHERE t.amount < 0 AND t.date BETWEEN ? AND ? AND t.category='Taxes'""", (start.isoformat(), end.isoformat())):
        low = t["name"].lower()
        if any(w in low for w in PAYMENT_WORDS):
            found.append({"date": t["date"], "amount": round(-t["amount"], 2), "jurisdiction": "state" if "dept of rev" in low or "state" in low else "federal",
                          "note": t["name"], "transaction_id": t["id"], "source": "transaction", "account": t["account"]})
    for p in db.rows("SELECT * FROM tax_payments WHERE year=? ORDER BY date", (year,)):
        found.append({**p, "source": "recorded", "transaction_id": None})
    return sorted(found, key=lambda p: p["date"])


def estimate(year: int | None = None, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    year = year or today.year
    prof = get_profile()
    T = tables(year)
    st = prof["filing_status"]
    ytd = business.pnl(year, None, through=today if year == today.year else None)
    profit_ytd = ytd["profit"]
    if year == today.year and prof["projection"] == "annualize":
        frac = max((today - dt.date(year, 1, 1)).days + 1, 30) / (366 if year % 4 == 0 else 365)
        projected = profit_ytd / frac
    else:
        frac, projected = 1.0, profit_ytd
    projected = max(projected, 0.0)
    wages, other = prof["w2_wages"], prof["other_income"]

    se_base = projected * 0.9235
    ss_room = max(T["ss_wage_base"] - (prof.get("w2_ss_wages") or wages), 0)  # box 3 counts toward the wage base
    se_tax = min(se_base, ss_room) * 0.124 + se_base * 0.029
    addl = max(wages + se_base - T["addl_medicare"][st], 0) - max(wages - T["addl_medicare"][st], 0)
    addl_medicare = max(addl, 0) * 0.009
    half_se = se_tax / 2

    std = T["standard"][st]
    base_taxable = max(wages + other - std, 0)
    pre_qbi = max(wages + other + projected - half_se - std, 0)
    qbi = 0.0
    if prof["qbi"] and projected > 0:
        qbi = min(0.2 * (projected - half_se), 0.2 * pre_qbi)
        if prof["service_business"]:
            over = pre_qbi - T["qbi_threshold"][st]
            if over > 0:
                qbi *= max(1 - over / T["qbi_range"][st], 0)
    with_biz = max(pre_qbi - qbi, 0)
    fed = income_tax(with_biz, st, year) - income_tax(base_taxable, st, year)
    state = max(projected - half_se, 0) * prof["state_rate"] / 100
    total = se_tax + addl_medicare + fed + state

    pays = payments(year)
    fed_paid = sum(p["amount"] for p in pays if p["jurisdiction"] == "federal")
    state_paid = sum(p["amount"] for p in pays if p["jurisdiction"] == "state")
    paid = fed_paid + state_paid
    quarters = []
    for i, (label, due) in enumerate(due_dates(year)):
        target = total * (i + 1) / 4
        paid_by = sum(p["amount"] for p in pays if dt.date.fromisoformat(p["date"]) <= due + dt.timedelta(days=3))
        owed_now = max(target - paid_by, 0)
        if due < today - dt.timedelta(days=3):
            # The projection moves as the year goes on, so within 10% counts as on track
            status = "paid" if paid_by >= target * 0.9 - 1 else "short"
        elif (due - today).days <= 30:
            status = "due_soon"
        else:
            status = "upcoming"
        quarters.append({"label": label, "due": due.isoformat(), "cumulative_target": round(target, 2),
                         "amount": round(total / 4, 2), "paid_by_due": round(paid_by, 2),
                         "owed_now": round(owed_now, 2), "status": status, "days": (due - today).days})
    nxt = next((q for q in quarters if q["status"] in ("due_soon", "upcoming") and q["owed_now"] > 0.5), None)
    return {
        "year": year, "profile": prof, "statuses": STATUSES,
        "profit_ytd": round(profit_ytd, 2), "projected_profit": round(projected, 2), "fraction_of_year": round(frac, 3),
        "income_ytd": ytd["income"], "deductible_ytd": ytd["deductible"],
        "se_tax": round(se_tax + addl_medicare, 2), "federal_income_tax": round(fed, 2), "state_tax": round(state, 2),
        "qbi_deduction": round(qbi, 2), "half_se_deduction": round(half_se, 2),
        "marginal_rate": marginal_rate(with_biz, st, year),
        "total": round(total, 2), "effective_rate": round(total / projected * 100, 1) if projected else None,
        "set_aside_rate": round(total / projected * 100) if projected else None,
        "paid": round(paid, 2), "federal_paid": round(fed_paid, 2), "state_paid": round(state_paid, 2),
        "remaining": round(max(total - paid, 0), 2),
        "quarters": quarters, "next": nxt, "payments": pays,
        "has_business": bool(db.rows("SELECT 1 FROM businesses LIMIT 1")),
    }


def record_payment(body: dict) -> int:
    try:
        amount = round(float(str(body.get("amount", "")).replace("$", "").replace(",", "")), 2)
        d = dt.date.fromisoformat(body.get("date") or "")
        year = int(body.get("year") or (d.year if d.month > 1 or d.day > 15 else d.year - 1))
    except (ValueError, TypeError):
        raise ValueError("Enter the date and amount you paid")
    if amount <= 0:
        raise ValueError("Enter the amount you paid")
    j = "state" if body.get("jurisdiction") == "state" else "federal"
    with db.connect() as c:
        return c.execute("INSERT INTO tax_payments (year, date, amount, jurisdiction, note) VALUES (?,?,?,?,?)",
                         (year, d.isoformat(), amount, j, str(body.get("note") or "").strip()[:200] or None)).lastrowid


def remove_payment(pid: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM tax_payments WHERE id=?", (pid,))


def alert_candidates(today: dt.date) -> list[dict]:
    est = estimate(today.year if today >= dt.date(today.year, 1, 16) else today.year - 1, today)
    q = est["next"]
    if not q or not est["has_business"] or q["days"] > 7 or q["days"] < 0:
        return []
    return [{"kind": "tax", "key": f"tax:{est['year']}:{q['label']}", "level": "warn",
             "title": f"Estimated tax {q['label']} is due {fmt_date(dt.date.fromisoformat(q['due']), '%b %-d')}",
             "body": f"About ${q['owed_now']:,.0f} to stay on track. Pay at irs.gov/payments (Direct Pay is free).",
             "view": "business"}]


# ------------------------------- year-end package -------------------------------
DEDUCTION_CATEGORIES = {
    "Gifts & Donations": "Charitable donations (Schedule A, or the new non-itemizer deduction)",
    "Health & Fitness": "Medical and pharmacy (only the part that is medical; deductible above 7.5% of AGI)",
    "Education": "Education (may qualify for a credit)",
    "Taxes": "Taxes paid (property tax, state tax; estimated payments are listed separately)",
}


def _rows_csv(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def _w2_html(year: int, money) -> str:
    from . import w2
    t = w2.year_totals(year)
    if not t:
        return ""
    rows = [("Wages, box 1", t["wages"]), ("Federal income tax withheld, box 2", t["federal_withheld"]),
            ("Social Security wages / tax, boxes 3-4", None), ("Medicare wages, box 5", t["medicare_wages"]),
            ("State income tax withheld, box 17", t["state_tax"])]
    body = "".join(f"<tr><th>{escape(k)}</th><td class=n>{money(v)}</td></tr>" if v is not None else
                   f"<tr><th>{escape(k)}</th><td class=n>{money(t['ss_wages'])} / {money(t['ss_withheld'])}</td></tr>" for k, v in rows)
    body += "".join(f"<tr><th>Box 12 {escape(c)}</th><td class=n>{money(v)}</td></tr>" for c, v in sorted(t["codes"].items()))
    return (f"<h2>W-2 totals <small>{escape(', '.join(t['employers']))}</small></h2><table>{body}</table>"
            "<p class=note>From the W-2s entered in Steward. Your accountant still needs the forms themselves.</p>")


def year_end_package(year: int) -> bytes:
    """A zip with a printable summary and the CSVs behind it."""
    est = estimate(year)
    biz = business.listing()
    pnls = [(b, business.pnl(year, b["id"])) for b in biz]
    ded_rows = []
    for t in db.rows(f"""SELECT t.date, t.name, t.merchant, t.amount, t.category, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM tx_lines t
                         JOIN accounts a ON a.id=t.account_id WHERE t.date BETWEEN ? AND ? AND t.amount < 0
                         AND t.business_id IS NULL AND t.category IN ({','.join('?' * len(DEDUCTION_CATEGORIES))}) ORDER BY t.date""",
                     (f"{year}-01-01", f"{year}-12-31", *DEDUCTION_CATEGORIES)):
        low = t["name"].lower()
        if t["category"] == "Taxes" and any(w in low for w in PAYMENT_WORDS):
            continue
        ded_rows.append([t["date"], t["merchant"] or t["name"], t["account"], t["category"], round(-t["amount"], 2)])
    income_rows = db.rows("""SELECT substr(t.date,1,7) m, SUM(t.amount) s FROM transactions t JOIN accounts a ON a.id=t.account_id
                             WHERE t.category='Paycheck' AND t.date BETWEEN ? AND ? GROUP BY m ORDER BY m""",
                          (f"{year}-01-01", f"{year}-12-31"))
    interest = db.rows("""SELECT SUM(amount) s FROM transactions WHERE category='Income' AND business_id IS NULL
                          AND lower(name) LIKE '%interest%' AND date BETWEEN ? AND ?""", (f"{year}-01-01", f"{year}-12-31"))[0]["s"] or 0

    money = lambda v: f"${v:,.2f}"
    parts = []
    for b, p in pnls:
        lines = "".join(f"<tr><td>{escape(r['line'])}</td><td class=n>{money(r['amount'])}</td><td class=n>{money(r['deductible'])}</td></tr>" for r in p["by_line"])
        payers = "".join(f"<tr><td>{escape(x['name'])}</td><td class=n>{money(x['amount'])}</td></tr>" for x in p["payers"])
        parts.append(f"""<h2>{escape(b['name'])} <small>{escape(b['kind_label'])}{(' · EIN ' + escape(b['ein'])) if b['ein'] else ''}</small></h2>
<table><tr><th>Gross receipts (line 1)</th><td class=n>{money(p['income'])}</td></tr>
<tr><th>Total expenses</th><td class=n>{money(p['expenses'])}</td></tr>
<tr><th>Deductible expenses (meals at 50%)</th><td class=n>{money(p['deductible'])}</td></tr>
<tr><th>Net profit, roughly line 31</th><td class=n><strong>{money(p['profit'])}</strong></td></tr></table>
<h3>Expenses by Schedule C line</h3><table><tr><th>Line</th><th class=n>Spent</th><th class=n>Deductible</th></tr>{lines or '<tr><td colspan=3>None</td></tr>'}</table>
<h3>Who paid you</h3><table>{payers or '<tr><td>None</td></tr>'}</table>
<p class=note>Clients who paid you $600 or more should send a 1099-NEC (or 1099-K through a payment app). Match these totals to them.</p>""")
    pay_rows = "".join(f"<tr><td>{p['date']}</td><td>{escape(p['jurisdiction'])}</td><td>{escape(p.get('note') or '')}</td><td class=n>{money(p['amount'])}</td></tr>" for p in est["payments"])
    ded_total = {}
    for r in ded_rows:
        ded_total[r[3]] = ded_total.get(r[3], 0) + r[4]
    ded_html = "".join(f"<tr><td>{escape(DEDUCTION_CATEGORIES[k])}</td><td class=n>{money(v)}</td></tr>" for k, v in ded_total.items())
    html = f"""<!doctype html><html><head><meta charset=utf-8><title>Steward tax summary {year}</title>
<style>body{{font:14px/1.5 -apple-system,Segoe UI,Roboto,Arial,sans-serif;max-width:800px;margin:32px auto;padding:0 16px;color:#111}}
h1{{font-size:22px}}h2{{font-size:18px;margin-top:32px;border-bottom:1px solid #ccc;padding-bottom:4px}}h2 small{{font-weight:400;color:#666;font-size:13px}}
h3{{font-size:14px;margin:18px 0 6px}}table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:4px 8px;border-bottom:1px solid #eee}}
.n{{text-align:right;font-variant-numeric:tabular-nums}}.note{{color:#555;font-size:12px}}@media print{{body{{margin:0}}}}</style></head><body>
<h1>Tax summary for {year}</h1>
<p class=note>Prepared by Steward on {fmt_date(dt.date.today(), '%B %-d, %Y')} from your bank and card transactions. Filing status on file: {escape(STATUSES[est['profile']['filing_status']])}. Use it as a starting point with your W-2s, 1099s and 1098s; it is not a tax return.</p>
<h2>Personal income</h2><table><tr><th>Take-home pay deposited (net of withholding; use your W-2 for gross)</th><td class=n>{money(sum(r['s'] for r in income_rows))}</td></tr>
<tr><th>Interest deposited (check your 1099-INT)</th><td class=n>{money(interest)}</td></tr></table>
{_w2_html(year, money)}
{''.join(parts) or '<p>No business set up in Steward.</p>'}
<h2>Estimated tax payments</h2><table><tr><th>Date</th><th>To</th><th>Description</th><th class=n>Amount</th></tr>{pay_rows or '<tr><td colspan=4>None found</td></tr>'}
<tr><th colspan=3>Total</th><td class=n><strong>{money(est['paid'])}</strong></td></tr></table>
<h2>Possible personal deductions</h2><table>{ded_html or '<tr><td>None found</td></tr>'}</table>
<p class=note>From transactions in these categories; see deductions.csv for each one. Mortgage interest and property tax paid through escrow come from your lender's Form 1098.</p>
<h2>Steward's estimate of tax on business income</h2><table>
<tr><th>Self-employment tax</th><td class=n>{money(est['se_tax'])}</td></tr><tr><th>Federal income tax added by business profit</th><td class=n>{money(est['federal_income_tax'])}</td></tr>
<tr><th>State (at {est['profile']['state_rate']}%)</th><td class=n>{money(est['state_tax'])}</td></tr><tr><th>Total</th><td class=n><strong>{money(est['total'])}</strong></td></tr>
<tr><th>Already paid in estimates</th><td class=n>{money(est['paid'])}</td></tr></table>
</body></html>"""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("summary.html", html)
        for b, p in pnls:
            slug = "".join(ch if ch.isalnum() else "-" for ch in b["name"].lower()).strip("-") or f"business-{b['id']}"
            z.writestr(f"schedule-c-{slug}.csv", _rows_csv(["line", "category", "spent", "deductible"],
                       [[r["line"], c["category"], c["amount"], round(c["amount"] * (0.5 if r["line"] == business.MEALS_LINE else 1), 2)]
                        for r in p["by_line"] for c in r["categories"]] + [["Gross receipts", "", p["income"], ""], ["Net profit", "", p["profit"], ""]]))
        z.writestr("business-transactions.csv", business.csv_export(year))
        z.writestr("estimated-payments.csv", _rows_csv(["date", "jurisdiction", "description", "amount", "source"],
                   [[p["date"], p["jurisdiction"], p.get("note") or "", p["amount"], p["source"]] for p in est["payments"]]))
        z.writestr("deductions.csv", _rows_csv(["date", "description", "account", "category", "amount"], ded_rows))
        from . import settings
        if settings.on("mileage"):
            from . import mileage
            if mileage.deductions(year)["trips"]:
                z.writestr("mileage-log.csv", mileage.csv_export(year))
            if mileage.deductions(year)["per_diem_trips"]:
                z.writestr("per-diem.csv", mileage.per_diem_csv(year))
        if settings.on("documents"):
            from . import documents
            for arc, path in documents.for_tax_year(year):
                z.write(path, arc)
        z.writestr("README.txt", f"Steward tax package for {year}\n\nOpen summary.html in a browser (and print it to PDF if you like).\n"
                                 "The CSV files open in Excel or Google Sheets. mileage-log.csv is the trip log the IRS asks for;\n"
                                 "documents/ holds the tax forms saved in Steward's document vault for this year.\n")
    return out.getvalue()
