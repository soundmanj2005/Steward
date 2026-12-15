"""Business vs personal: tag transactions to a business (a consulting LLC, photography, ...) and get a
profit and loss statement for each one, with expenses grouped the way Schedule C groups them.

A transaction is tagged by hand on the Transactions tab, by a rule ("anything from
NORTHWIND CONSULTING is Northwind"), or piece by piece in a split. Everything untagged is personal.
With "keep business out of personal budgets" on (the default), business spending no longer
counts toward your personal budgets or spending-by-category chart.
"""
import csv
import datetime as dt
import io
from collections import defaultdict

from . import db
from .categorize import INCOME_CATEGORIES, NON_CASHFLOW

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT DEFAULT 'sole_prop',   -- sole_prop | llc | s_corp | side_gig
    ein TEXT,                        -- optional, printed on the year-end summary
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
"""
KINDS = {"sole_prop": "Sole proprietor", "llc": "Single-member LLC", "s_corp": "S corporation", "side_gig": "Side income"}

# Where each category goes on Schedule C (Form 1040), Part II. Meals are 50% deductible.
SCHEDULE_C = {
    "Advertising": "8 Advertising",
    "Gas & Fuel": "9 Car and truck expenses",
    "Auto & Transport": "9 Car and truck expenses",
    "Insurance": "15 Insurance (other than health)",
    "Loan Payment": "16 Interest",
    "Professional Fees": "17 Legal and professional services",
    "Office Supplies": "18 Office expense",
    "Equipment": "13 Depreciation and section 179",
    "Housing": "20 Rent or lease",
    "Shopping": "22 Supplies",
    "Taxes": "23 Taxes and licenses",
    "Travel": "24a Travel",
    "Restaurants": "24b Meals (50%)",
    "Coffee": "24b Meals (50%)",
    "Utilities": "25 Utilities",
}
OTHER_LINE = "27a Other expenses"
MEALS_LINE = "24b Meals (50%)"


def init(c) -> None:
    c.executescript(SCHEMA)


def listing() -> list[dict]:
    rows = db.rows("SELECT * FROM businesses ORDER BY id")
    counts = {r["business_id"]: r["n"] for r in db.rows("SELECT business_id, COUNT(*) n FROM tx_lines WHERE business_id IS NOT NULL GROUP BY business_id")}
    for r in rows:
        r["kind_label"] = KINDS.get(r["kind"], r["kind"])
        r["transactions"] = counts.get(r["id"], 0)
    return rows


def _clean(body: dict, partial: bool) -> dict:
    v = {}
    if not partial or "name" in body:
        n = str(body.get("name") or "").strip()
        if not n:
            raise ValueError("Give the business a name")
        v["name"] = n[:80]
    if "kind" in body:
        v["kind"] = body["kind"] if body["kind"] in KINDS else "sole_prop"
    if "ein" in body:
        v["ein"] = str(body["ein"] or "").strip()[:20] or None
    return v


def add(body: dict) -> int:
    v = _clean(body, False)
    with db.connect() as c:
        return c.execute(f"INSERT INTO businesses ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values())).lastrowid


def update(bid: int, body: dict) -> None:
    v = _clean(body, True)
    if v:
        with db.connect() as c:
            c.execute(f"UPDATE businesses SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), bid))


def remove(bid: int) -> None:
    """Deletes the business; its transactions become personal again and its rules lose the tag."""
    with db.connect() as c:
        c.execute("UPDATE transactions SET business_id=NULL, business_source=NULL WHERE business_id=?", (bid,))
        c.execute("UPDATE transaction_splits SET business_id=NULL WHERE business_id=?", (bid,))
        c.execute("DELETE FROM rules WHERE business_id=? AND category IS NULL", (bid,))
        c.execute("UPDATE rules SET business_id=NULL WHERE business_id=?", (bid,))
        c.execute("DELETE FROM businesses WHERE id=?", (bid,))


def tag(tx_id: str, business_id: int | None, apply_to_merchant: bool = False) -> int:
    """Tags one transaction (business_id None = personal). Optionally adds a rule so the
    same merchant is tagged from now on. Returns how many others changed."""
    from . import categorize
    with db.connect() as c:
        t = c.execute("SELECT * FROM transactions WHERE id=?", (tx_id,)).fetchone()
        if not t:
            raise KeyError(tx_id)
        if business_id and not c.execute("SELECT 1 FROM businesses WHERE id=?", (business_id,)).fetchone():
            raise ValueError("That business doesn't exist")
        c.execute("UPDATE transactions SET business_id=?, business_source='user' WHERE id=?", (business_id or None, tx_id))
        if not apply_to_merchant:
            return 0
        pattern = (t["merchant"] or categorize.merchant_pattern(t["name"])).lower()
        row = c.execute("""SELECT id FROM rules WHERE pattern=? AND category IS NULL AND account_id IS NULL
                           AND COALESCE(direction,'any')='any' AND amount_min IS NULL AND amount_max IS NULL""", (pattern,)).fetchone()
        if business_id:
            if row:
                c.execute("UPDATE rules SET business_id=? WHERE id=?", (business_id, row["id"]))
            else:
                c.execute("INSERT INTO rules (pattern, business_id) VALUES (?,?)", (pattern, business_id))
        elif row:
            c.execute("DELETE FROM rules WHERE id=?", (row["id"],))
        # Same-merchant transactions you haven't tagged by hand follow the new rule
        return categorize.recategorize_all(c)


def line_for(category: str) -> str:
    """Schedule C line for a category. One of your own categories uses the line of the
    built-in it replaced, or of the group it sits under (e.g. "Camera gear" under Equipment)."""
    from .categorize import ALIASES, PARENTS
    origin = {new: old for old, new in ALIASES.items()}
    for _ in range(6):
        if category in SCHEDULE_C:
            return SCHEDULE_C[category]
        category = origin.get(category) or PARENTS.get(category)
        if not category:
            break
    return OTHER_LINE


def _lines(year: int, business_id: int | None, through: dt.date | None = None) -> list[dict]:
    end = min(dt.date(year, 12, 31), through) if through else dt.date(year, 12, 31)
    where, params = ["t.business_id IS NOT NULL", "t.date BETWEEN ? AND ?"], [f"{year}-01-01", end.isoformat()]
    if business_id:
        where.append("t.business_id=?")
        params.append(business_id)
    return db.rows(f"""SELECT t.*, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM tx_lines t JOIN accounts a ON a.id=t.account_id
                       WHERE {' AND '.join(where)} ORDER BY t.date""", params)


def pnl(year: int, business_id: int | None = None, through: dt.date | None = None) -> dict:
    """Income, expenses by category and Schedule C line, and profit for one business (or all)."""
    lines = _lines(year, business_id, through)
    income = 0.0
    by_cat: dict[str, float] = defaultdict(float)
    payers: dict[str, float] = defaultdict(float)
    months = {f"{year}-{m:02d}": {"month": f"{year}-{m:02d}", "income": 0.0, "expenses": 0.0} for m in range(1, 13)}
    from .subscriptions import nice_name
    for t in lines:
        if t["category"] in NON_CASHFLOW:
            continue
        m = months[t["date"][:7]]
        if t["category"] in INCOME_CATEGORIES:
            income += t["amount"]
            m["income"] += t["amount"]
            payers[nice_name(t["merchant"] or t["name"])] += t["amount"]
        else:
            by_cat[t["category"]] -= t["amount"]
            m["expenses"] -= t["amount"]
    by_line: dict[str, dict] = {}
    for cat, amt in by_cat.items():
        ln = line_for(cat)
        row = by_line.setdefault(ln, {"line": ln, "amount": 0.0, "deductible": 0.0, "categories": []})
        row["amount"] += amt
        row["deductible"] += amt * (0.5 if ln == MEALS_LINE else 1)
        row["categories"].append({"category": cat, "amount": round(amt, 2)})
    expenses = sum(by_cat.values())
    # Mileage and per diem: deductions that aren't money spent, so they lower profit but not "expenses"
    from . import settings
    trips = None
    if settings.on("mileage"):
        from . import mileage
        trips = mileage.deductions(year, business_id, through)
        for ln, label, amt, ded in ((mileage.LINE_CAR, f"Standard mileage ({trips['miles']:,.0f} mi at {trips['rate']}¢)", trips["mileage"], trips["mileage"]),
                                    (mileage.LINE_CAR, "Parking and tolls on trips", trips["parking_tolls"], trips["parking_tolls"]),
                                    (mileage.LINE_MEALS, "Per diem meals (M&IE)", trips["per_diem"], trips["per_diem_deductible"])):
            if amt > 0:
                row = by_line.setdefault(ln, {"line": ln, "amount": 0.0, "deductible": 0.0, "categories": []})
                row["amount"] += amt
                row["deductible"] += ded
                row["categories"].append({"category": label, "amount": round(amt, 2), "log": True})
    deductible = sum(r["deductible"] for r in by_line.values())
    for r in by_line.values():
        r["amount"], r["deductible"] = round(r["amount"], 2), round(r["deductible"], 2)
        r["categories"].sort(key=lambda x: -x["amount"])
    rows = []
    for m in months.values():
        future = m["month"] > dt.date.today().strftime("%Y-%m")
        rows.append({**m, "income": round(m["income"], 2), "expenses": round(m["expenses"], 2),
                     "net": None if future else round(m["income"] - m["expenses"], 2)})
    return {
        "year": year, "business_id": business_id,
        "income": round(income, 2), "expenses": round(expenses, 2), "net": round(income - expenses, 2),
        "deductible": round(deductible, 2), "profit": round(income - deductible, 2),  # Schedule C line 31, roughly
        "margin": round((income - expenses) / income * 100, 1) if income > 0 else None,
        "by_line": sorted(by_line.values(), key=lambda r: r["line"].split(" ")[0].rjust(4, "0")),
        "by_category": sorted(({"category": k, "amount": round(v, 2), "line": line_for(k)} for k, v in by_cat.items()), key=lambda r: -r["amount"]),
        "payers": sorted(({"name": k, "amount": round(v, 2)} for k, v in payers.items()), key=lambda r: -r["amount"])[:10],
        "months": rows, "count": len(lines),
        "trips": trips,  # None when the mileage log is off
    }


def report(year: int, business_id: int | None = None) -> dict:
    biz = listing()
    today = dt.date.today()
    out = pnl(year, business_id)
    # Feb 29 has no match a year earlier; Feb 28 stands in for it
    same_day = today.replace(year=year - 1, day=min(today.day, 28 if today.month == 2 else today.day)) if year == today.year else None
    prev = pnl(year - 1, business_id, through=same_day)
    out["last_year_same_period"] = {"income": prev["income"], "net": prev["net"]}
    out["businesses"] = biz
    out["recent"] = [{"id": t["tx_id"], "date": t["date"], "name": t["merchant"] or t["name"], "amount": t["amount"],
                      "category": t["category"], "account": t["account"], "split": bool(t["is_split"])}
                     for t in sorted(_lines(year, business_id), key=lambda t: t["date"], reverse=True)[:25]]
    years = db.rows("SELECT DISTINCT substr(date,1,4) y FROM tx_lines WHERE business_id IS NOT NULL ORDER BY y DESC")
    out["years"] = sorted({int(y["y"]) for y in years} | {today.year}, reverse=True)
    from . import settings
    out["separate"] = settings.get("business_separate")
    return out


def csv_export(year: int, business_id: int | None = None) -> str:
    names = {b["id"]: b["name"] for b in db.rows("SELECT id, name FROM businesses")}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "business", "description", "account", "category", "schedule_c_line", "amount", "deductible", "split", "note"])
    for t in _lines(year, business_id):
        if t["category"] in NON_CASHFLOW:
            continue
        ln = "Income" if t["category"] in INCOME_CATEGORIES else line_for(t["category"])
        ded = "" if ln == "Income" else round(-t["amount"] * (0.5 if ln == MEALS_LINE else 1), 2)
        w.writerow([t["date"], names.get(t["business_id"], ""), t["merchant"] or t["name"], t["account"], t["category"], ln,
                    round(t["amount"], 2), ded, "yes" if t["is_split"] else "", t["note"] or ""])
    return buf.getvalue()


def personal_only_sql(alias: str = "t") -> str:
    """SQL condition that leaves business lines out when you keep business and personal apart."""
    from . import settings
    return f" AND {alias}.business_id IS NULL" if settings.get("business_separate") and settings.on("business") else ""

