"""Mileage and per diem: a trip log for client visits and side-gig drives, at the IRS
standard mileage rate, plus meal per diem for overnight travel.

Each trip belongs to one of your businesses (a consulting LLC, Photography, ...). The deduction it
earns is added to that business's profit and loss on Schedule C line 9 (car and truck
expenses) and so lowers the estimated tax, without being counted as money spent.

Per diem covers meals and incidentals (M&IE) on days you travel overnight for work. The
self-employed may use the federal M&IE rate instead of keeping meal receipts (lodging must
be the actual cost). The first and last day of a trip count 75%, and meals are 50%
deductible, so the deduction is half the per diem total.

Rules worth knowing (IRS Publication 463):
  - The standard rate replaces gas, repairs, insurance and depreciation for that vehicle.
    Parking and tolls for business trips are deductible on top of it.
  - Driving from home to your regular workplace is commuting and doesn't count. Driving
    from home to a match venue or a client site (a temporary work location) does.
  - Keep the log as you go: date, where, why and miles. That's what an auditor asks for.
"""
import csv
import datetime as dt
import io
import json
from collections import defaultdict

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    business_id INTEGER NOT NULL,
    purpose TEXT NOT NULL,           -- "Center ref, U17 match", "Client on-site, Acme"
    start TEXT,                      -- where you left from
    destination TEXT,
    miles REAL NOT NULL,             -- one way as typed; doubled when round_trip
    round_trip INTEGER DEFAULT 1,
    parking_tolls REAL DEFAULT 0,
    notes TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_trips_date ON trips(date);
CREATE TABLE IF NOT EXISTS per_diem (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    business_id INTEGER NOT NULL,
    location TEXT NOT NULL,
    mie_rate REAL NOT NULL,          -- federal M&IE per full day for that city
    notes TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
"""
# IRS business standard mileage rates, cents per mile. Check each December (IRS newsroom).
RATES = {2024: 67.0, 2025: 70.0, 2026: 72.5}
# GSA standard CONUS M&IE for places without their own rate (gsa.gov/perdiem). Big cities run $74 to $92.
DEFAULT_MIE = 68.0
TRAVEL_DAY = 0.75     # first and last day of a trip
MEALS_SHARE = 0.5     # meals are 50% deductible
LINE_CAR = "9 Car and truck expenses"
LINE_MEALS = "24b Meals (50%)"
CAR_CATEGORIES = ("Gas & Fuel", "Auto & Transport")
DEFAULT_PREFS = {"rate_override": None, "default_mie": DEFAULT_MIE, "home": ""}


def init(c) -> None:
    c.executescript(SCHEMA)


def prefs() -> dict:
    r = db.rows("SELECT value FROM settings WHERE key='mileage_prefs'")
    return {**DEFAULT_PREFS, **(json.loads(r[0]["value"]) if r else {})}


def set_prefs(body: dict) -> dict:
    p = prefs()
    if "rate_override" in body:
        v = body["rate_override"]
        if v in (None, ""):
            p["rate_override"] = None
        else:
            try:
                n = round(float(v), 2)
            except (TypeError, ValueError):
                raise ValueError("Enter the rate in cents per mile, e.g. 72.5")
            if not 1 <= n <= 200:
                raise ValueError("Enter the rate in cents per mile, e.g. 72.5")
            p["rate_override"] = n
    if "default_mie" in body:
        try:
            n = round(float(body["default_mie"]), 2)
        except (TypeError, ValueError):
            raise ValueError("Enter the daily meal rate in dollars")
        if not 1 <= n <= 500:
            raise ValueError("Enter the daily meal rate in dollars")
        p["default_mie"] = n
    if "home" in body:
        p["home"] = str(body["home"] or "").strip()[:120]
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('mileage_prefs', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (json.dumps(p),))
    return p


def rate(year: int) -> float:
    """Cents per mile for a year: your override for the current year, else the IRS table."""
    p = prefs()
    if p["rate_override"] and year == dt.date.today().year:
        return p["rate_override"]
    if year in RATES:
        return RATES[year]
    return RATES[max(RATES)] if year > max(RATES) else RATES[min(RATES)]


# ------------------------------------------------------------------ trips
def _money(v, what: str) -> float:
    try:
        n = round(float(str(v if v not in (None, "") else 0).replace("$", "").replace(",", "")), 2)
    except ValueError:
        raise ValueError(f"Enter {what} as a number")
    if n < 0:
        raise ValueError(f"Enter {what} as a number")
    return n


def _business(c, bid) -> int:
    try:
        bid = int(bid)
    except (TypeError, ValueError):
        raise ValueError("Pick which business the trip was for")
    if not c.execute("SELECT 1 FROM businesses WHERE id=?", (bid,)).fetchone():
        raise ValueError("Pick which business the trip was for")
    return bid


def _date(v, what="the date") -> str:
    try:
        return dt.date.fromisoformat(str(v or "")).isoformat()
    except ValueError:
        raise ValueError(f"Pick {what}")


def _trip_values(c, body: dict, partial: bool) -> dict:
    v = {}
    if not partial or "date" in body:
        v["date"] = _date(body.get("date"))
    if not partial or "business_id" in body:
        v["business_id"] = _business(c, body.get("business_id"))
    if not partial or "purpose" in body:
        p = str(body.get("purpose") or "").strip()
        if not p:
            raise ValueError("Say what the trip was for, e.g. Center ref, U17 match")
        v["purpose"] = p[:160]
    for k in ("start", "destination", "notes"):
        if k in body:
            v[k] = str(body[k] or "").strip()[:160 if k != "notes" else 500] or None
    if not partial or "miles" in body:
        m = _money(body.get("miles"), "the miles")
        if m <= 0 or m > 5000:
            raise ValueError("Enter the miles driven")
        v["miles"] = round(m, 1)
    if "round_trip" in body or not partial:
        v["round_trip"] = 1 if body.get("round_trip", True) else 0
    if "parking_tolls" in body:
        v["parking_tolls"] = _money(body.get("parking_tolls"), "parking and tolls")
    return v


def add_trip(body: dict) -> int:
    with db.connect() as c:
        v = _trip_values(c, body, False)
        return c.execute(f"INSERT INTO trips ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values())).lastrowid


def update_trip(tid: int, body: dict) -> None:
    with db.connect() as c:
        if not c.execute("SELECT 1 FROM trips WHERE id=?", (tid,)).fetchone():
            raise KeyError(tid)
        v = _trip_values(c, body, True)
        if v:
            c.execute(f"UPDATE trips SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), tid))


def remove_trip(tid: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM trips WHERE id=?", (tid,))


def add_per_diem(body: dict) -> int:
    with db.connect() as c:
        s, e = _date(body.get("start_date"), "the day you left"), _date(body.get("end_date") or body.get("start_date"), "the day you got back")
        if e < s:
            s, e = e, s
        if (dt.date.fromisoformat(e) - dt.date.fromisoformat(s)).days > 60:
            raise ValueError("Split trips longer than 60 days into parts")
        loc = str(body.get("location") or "").strip()
        if not loc:
            raise ValueError("Where did you travel to?")
        mie = _money(body.get("mie_rate") or prefs()["default_mie"], "the daily meal rate")
        if not 1 <= mie <= 500:
            raise ValueError("Enter the daily meal rate in dollars")
        return c.execute("INSERT INTO per_diem (start_date, end_date, business_id, location, mie_rate, notes) VALUES (?,?,?,?,?,?)",
                         (s, e, _business(c, body.get("business_id")), loc[:120], mie,
                          str(body.get("notes") or "").strip()[:500] or None)).lastrowid


def remove_per_diem(pid: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM per_diem WHERE id=?", (pid,))


def per_diem_amount(p: dict) -> tuple[float, float]:
    """(days counted, full M&IE) for one trip: travel days at 75%. A same-day trip earns none."""
    days = (dt.date.fromisoformat(p["end_date"]) - dt.date.fromisoformat(p["start_date"])).days + 1
    if days < 2:
        return 0.0, 0.0
    counted = (days - 2) + 2 * TRAVEL_DAY
    return counted, round(counted * p["mie_rate"], 2)


# ------------------------------------------------------------------ totals
def _trip_rows(year: int, business_id: int | None, through: dt.date | None = None) -> list[dict]:
    end = min(dt.date(year, 12, 31), through) if through else dt.date(year, 12, 31)
    where, params = ["t.date BETWEEN ? AND ?"], [f"{year}-01-01", end.isoformat()]
    if business_id:
        where.append("t.business_id=?")
        params.append(business_id)
    rows = db.rows(f"""SELECT t.*, b.name business FROM trips t LEFT JOIN businesses b ON b.id=t.business_id
                       WHERE {' AND '.join(where)} ORDER BY t.date DESC, t.id DESC""", params)
    r = rate(year)
    for t in rows:
        t["total_miles"] = round(t["miles"] * (2 if t["round_trip"] else 1), 1)
        t["deduction"] = round(t["total_miles"] * r / 100 + (t["parking_tolls"] or 0), 2)
    return rows


def _per_diem_rows(year: int, business_id: int | None, through: dt.date | None = None) -> list[dict]:
    end = min(dt.date(year, 12, 31), through) if through else dt.date(year, 12, 31)
    where, params = ["p.start_date BETWEEN ? AND ?"], [f"{year}-01-01", end.isoformat()]
    if business_id:
        where.append("p.business_id=?")
        params.append(business_id)
    rows = db.rows(f"""SELECT p.*, b.name business FROM per_diem p LEFT JOIN businesses b ON b.id=p.business_id
                       WHERE {' AND '.join(where)} ORDER BY p.start_date DESC, p.id DESC""", params)
    for p in rows:
        p["days"], p["amount"] = per_diem_amount(p)
        p["deductible"] = round(p["amount"] * MEALS_SHARE, 2)
    return rows


def deductions(year: int, business_id: int | None = None, through: dt.date | None = None) -> dict:
    """What business.pnl() adds: mileage on line 9 and per diem on line 24b, per business."""
    trips = _trip_rows(year, business_id, through)
    pds = _per_diem_rows(year, business_id, through)
    miles = sum(t["total_miles"] for t in trips)
    pt = sum(t["parking_tolls"] or 0 for t in trips)
    return {
        "miles": round(miles, 1), "rate": rate(year),
        "mileage": round(miles * rate(year) / 100, 2), "parking_tolls": round(pt, 2),
        "per_diem": round(sum(p["amount"] for p in pds), 2),
        "per_diem_deductible": round(sum(p["deductible"] for p in pds), 2),
        "trips": len(trips), "per_diem_trips": len(pds),
    }


def report(year: int | None = None, business_id: int | None = None) -> dict:
    today = dt.date.today()
    year = year or today.year
    trips = _trip_rows(year, business_id)
    pds = _per_diem_rows(year, business_id)
    d = deductions(year, business_id)
    by_month = {f"{year}-{m:02d}": {"month": f"{year}-{m:02d}", "miles": 0.0, "deduction": 0.0} for m in range(1, 13)}
    by_biz: dict[str, dict] = defaultdict(lambda: {"miles": 0.0, "mileage": 0.0, "per_diem_deductible": 0.0, "trips": 0})
    for t in trips:
        m = by_month[t["date"][:7]]
        m["miles"] += t["total_miles"]
        m["deduction"] += t["deduction"]
        b = by_biz[t["business"] or "?"]
        b["miles"] += t["total_miles"]
        b["mileage"] += t["deduction"]
        b["trips"] += 1
    for p in pds:
        by_biz[p["business"] or "?"]["per_diem_deductible"] += p["deductible"]
    # Gas and repairs tagged to a business while also taking the standard rate would be counted twice
    car = db.rows(f"""SELECT -SUM(amount) s FROM tx_lines WHERE business_id IS NOT NULL AND date BETWEEN ? AND ?
                      AND category IN ({','.join('?' * len(CAR_CATEGORIES))}){' AND business_id=?' if business_id else ''}""",
                  (f"{year}-01-01", f"{year}-12-31", *CAR_CATEGORIES, *([business_id] if business_id else [])))[0]["s"] or 0
    places = sorted({x for r in db.rows("SELECT start, destination FROM trips ORDER BY id DESC LIMIT 300") for x in (r["start"], r["destination"]) if x})
    recent = db.rows("""SELECT purpose, start, destination, miles, round_trip, business_id, MAX(date) last FROM trips
                        GROUP BY lower(purpose), lower(COALESCE(destination,'')) ORDER BY last DESC LIMIT 8""")
    years = db.rows("SELECT DISTINCT substr(date,1,4) y FROM trips UNION SELECT DISTINCT substr(start_date,1,4) FROM per_diem")
    return {
        "year": year, "business_id": business_id, "rate": rate(year), "rates": RATES, "prefs": prefs(),
        "totals": {**d, "deduction": round(d["mileage"] + d["parking_tolls"] + d["per_diem_deductible"], 2)},
        "trips": trips, "per_diem": pds,
        "by_month": [{**m, "miles": round(m["miles"], 1), "deduction": round(m["deduction"], 2)} for m in by_month.values()],
        "by_business": sorted(({"business": k, **{x: round(y, 2) for x, y in v.items()}} for k, v in by_biz.items()), key=lambda r: -r["mileage"]),
        "car_expenses_tagged": round(car, 2),
        "places": places[:60], "repeat": recent,
        "years": sorted({int(y["y"]) for y in years if y["y"]} | {today.year}, reverse=True),
        "has_business": bool(db.rows("SELECT 1 FROM businesses LIMIT 1")),
    }


def csv_export(year: int) -> str:
    """The log in the shape an auditor expects: date, business, purpose, from, to, miles."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "business", "purpose", "from", "to", "round_trip", "miles", "rate_cents", "parking_tolls", "deduction", "notes"])
    for t in sorted(_trip_rows(year, None), key=lambda t: t["date"]):
        w.writerow([t["date"], t["business"], t["purpose"], t["start"] or "", t["destination"] or "", "yes" if t["round_trip"] else "no",
                    t["total_miles"], rate(year), t["parking_tolls"] or 0, t["deduction"], t["notes"] or ""])
    return buf.getvalue()


def per_diem_csv(year: int) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["left", "returned", "business", "location", "mie_rate", "days_counted", "per_diem", "deductible_50pct", "notes"])
    for p in sorted(_per_diem_rows(year, None), key=lambda p: p["start_date"]):
        w.writerow([p["start_date"], p["end_date"], p["business"], p["location"], p["mie_rate"], p["days"], p["amount"], p["deductible"], p["notes"] or ""])
    return buf.getvalue()
