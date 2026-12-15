"""Credit watch: your credit scores over time, and what appears on your credit reports.

There is no free API that hands a person their own scores and reports, so Steward starts
with what you can get for free and type in or import:
  - scores from your card issuer, Credit Karma, Experian's free app, myFICO, ...
  - report items (open accounts, hard inquiries, late payments or collections) from the
    free weekly reports at annualcreditreport.com.
Anything imported or fetched that you haven't seen before is marked new and raises an
alert, as does a score drop of 20 points or more. Mark an item "I recognize this" once
you've checked it.

Provider hook: set STEWARD_CREDIT_PROVIDER to the name of a class registered in PROVIDERS
and it runs with the daily sync. A provider returns scores and report items in the same
shape as the CSV import, so adding one (Array, SavvyMoney, Bloom Credit, ...) is a single
class with a fetch() method.
"""
import csv
import datetime as dt
import io
import os

from . import db
from .dates import fmt_date

SCHEMA = """
CREATE TABLE IF NOT EXISTS credit_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    score INTEGER NOT NULL,
    bureau TEXT NOT NULL,          -- Equifax | Experian | TransUnion | All three
    model TEXT,                    -- FICO 8, VantageScore 3.0, ...
    source TEXT DEFAULT 'manual',  -- manual | import | <provider>
    note TEXT,
    UNIQUE (date, bureau, model)
);
CREATE TABLE IF NOT EXISTS credit_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,            -- account | inquiry | negative | other
    bureau TEXT,
    name TEXT NOT NULL,            -- lender or creditor
    date TEXT,                     -- opened, inquiry or reported date
    detail TEXT,
    status TEXT DEFAULT 'new',     -- new | known | disputed
    source TEXT DEFAULT 'manual',
    first_seen TEXT DEFAULT (date('now')),
    UNIQUE (kind, bureau, name, date)
);
"""
BUREAUS = ("Equifax", "Experian", "TransUnion", "All three")
KINDS = {"account": "New account", "inquiry": "Hard inquiry", "negative": "Late payment or collection", "other": "Other change"}
DROP_ALERT = 20


def init(c) -> None:
    c.executescript(SCHEMA)


# ----------------------------------- providers -----------------------------------
class CreditProvider:
    """Subclass this to pull scores and reports from a service. fetch() returns
    {"scores": [{"date", "score", "bureau", "model"}], "items": [{"kind", "bureau", "name", "date", "detail"}]}."""
    name = "base"

    def fetch(self) -> dict:
        raise NotImplementedError


PROVIDERS: dict[str, type[CreditProvider]] = {}


def provider() -> CreditProvider | None:
    key = os.environ.get("STEWARD_CREDIT_PROVIDER", "").strip()
    cls = PROVIDERS.get(key)
    return cls() if cls else None


def refresh() -> dict:
    p = provider()
    if not p:
        return {"provider": None}
    data = p.fetch()
    return {"provider": p.name, **merge(data.get("scores", []), data.get("items", []), source=p.name)}


# -------------------------------------- data -------------------------------------
def _score(v) -> int:
    try:
        n = int(float(str(v).strip()))
    except ValueError:
        raise ValueError("A score is a number from 300 to 850")
    if not 250 <= n <= 900:
        raise ValueError("A score is a number from 300 to 850")
    return n


BUREAU_NAMES = {"equifax": "Equifax", "eq": "Equifax", "efx": "Equifax", "experian": "Experian", "ex": "Experian",
                "exp": "Experian", "transunion": "TransUnion", "tu": "TransUnion", "allthree": "All three", "all": "All three",
                "tri": "All three", "3": "All three"}


def _bureau(v) -> str:
    key = str(v or "").strip().lower().replace(" ", "").replace("-", "")
    if key not in BUREAU_NAMES:
        raise ValueError("Bureau should be Equifax, Experian or TransUnion")
    return BUREAU_NAMES[key]


def _date(v) -> str:
    v = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(v, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Couldn't read the date {v!r}; use 2026-11-01 or 11/01/2026")


def add_score(body: dict, source: str = "manual") -> int:
    with db.connect() as c:
        cur = c.execute("""INSERT INTO credit_scores (date, score, bureau, model, source, note) VALUES (?,?,?,?,?,?)
                           ON CONFLICT(date, bureau, model) DO UPDATE SET score=excluded.score, note=excluded.note""",
                        (_date(body.get("date") or dt.date.today().isoformat()), _score(body.get("score")), _bureau(body.get("bureau")),
                         str(body.get("model") or "").strip()[:40] or None, source, str(body.get("note") or "").strip()[:200] or None))
        return cur.lastrowid


def add_item(body: dict, source: str = "manual") -> int | None:
    kind = body.get("kind") if body.get("kind") in KINDS else "other"
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Who is the lender or company?")
    d = _date(body["date"]) if body.get("date") else None
    bureau = _bureau(body["bureau"]) if body.get("bureau") else None
    # Things you type in yourself you already know about; imports and providers start as new
    status = body.get("status") if body.get("status") in ("new", "known", "disputed") else ("known" if source == "manual" else "new")
    with db.connect() as c:
        cur = c.execute("""INSERT OR IGNORE INTO credit_items (kind, bureau, name, date, detail, status, source) VALUES (?,?,?,?,?,?,?)""",
                        (kind, bureau, name, d, str(body.get("detail") or "").strip()[:200] or None, status, source))
        return cur.lastrowid if cur.rowcount else None


def merge(scores: list[dict], items: list[dict], source: str) -> dict:
    added_s = added_i = 0
    errors = []
    for s in scores:
        try:
            add_score(s, source)
            added_s += 1
        except ValueError as e:
            errors.append(str(e))
    for it in items:
        try:
            if add_item(it, source):
                added_i += 1
        except ValueError as e:
            errors.append(str(e))
    return {"scores": added_s, "items": added_i, "errors": errors[:10]}


def import_csv(text: str) -> dict:
    """Scores: date,score,bureau[,model]. Report items: kind,bureau,name,date[,detail].
    A file can hold either kind; the header decides."""
    rows = list(csv.DictReader(io.StringIO(text.strip())))
    if not rows:
        raise ValueError("The file is empty")
    cols = {k.strip().lower() for k in rows[0].keys() if k}
    norm = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]
    if "score" in cols:
        return merge(norm, [], "import")
    if {"kind", "name"} <= cols:
        return merge([], norm, "import")
    raise ValueError("Use a header row of date,score,bureau,model for scores or kind,bureau,name,date,detail for report items")


def update_item(item_id: int, body: dict) -> None:
    if body.get("status") not in ("new", "known", "disputed"):
        raise ValueError("Status is new, known or disputed")
    with db.connect() as c:
        c.execute("UPDATE credit_items SET status=? WHERE id=?", (body["status"], item_id))


def remove_score(sid: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM credit_scores WHERE id=?", (sid,))


def remove_item(iid: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM credit_items WHERE id=?", (iid,))


def report() -> dict:
    scores = db.rows("SELECT * FROM credit_scores ORDER BY date, id")
    latest, series = {}, {}
    for s in scores:
        series.setdefault(s["bureau"], []).append({"date": s["date"], "score": s["score"], "model": s["model"]})
    for b, pts in series.items():
        cur = pts[-1]
        prev = pts[-2] if len(pts) > 1 else None
        year_ago = next((p for p in reversed(pts) if p["date"] <= (dt.date.fromisoformat(cur["date"]) - dt.timedelta(days=330)).isoformat()), None)
        latest[b] = {**cur, "change": cur["score"] - prev["score"] if prev else None, "prev_date": prev["date"] if prev else None,
                     "year_change": cur["score"] - year_ago["score"] if year_ago else None, "band": band(cur["score"])}
    items = db.rows("SELECT * FROM credit_items ORDER BY CASE status WHEN 'new' THEN 0 WHEN 'disputed' THEN 1 ELSE 2 END, COALESCE(date, first_seen) DESC")
    cutoff = (dt.date.today() - dt.timedelta(days=730)).isoformat()
    inquiries = [i for i in items if i["kind"] == "inquiry" and (i["date"] or i["first_seen"]) >= cutoff]
    from . import debts
    p = debts.plan(0)
    p_ = provider()
    return {
        "latest": [latest[b] | {"bureau": b} for b in BUREAUS if b in latest],
        "series": series, "scores": list(reversed(scores))[:50],
        "items": items, "new_count": sum(1 for i in items if i["status"] == "new"),
        "inquiries_2y": len(inquiries), "inquiries_1y": sum(1 for i in inquiries if (i["date"] or i["first_seen"]) >= (dt.date.today() - dt.timedelta(days=365)).isoformat()),
        "utilization": p["utilization"], "cards": p["cards"],
        "bureaus": BUREAUS, "kinds": KINDS,
        "provider": p_.name if p_ else None,
    }


def band(score: int) -> str:
    return "Exceptional" if score >= 800 else "Very good" if score >= 740 else "Good" if score >= 670 else "Fair" if score >= 580 else "Poor"


def alert_candidates(today: dt.date) -> list[dict]:
    out = []
    for i in db.rows("SELECT * FROM credit_items WHERE status='new'"):
        out.append({"kind": "credit", "key": f"credit-item:{i['id']}", "level": "bad" if i["kind"] in ("negative", "inquiry") else "warn",
                    "title": f"{KINDS[i['kind']]} on your {i['bureau'] or 'credit'} report: {i['name']}",
                    "body": (f"Dated {fmt_date(dt.date.fromisoformat(i['date']), '%b %-d, %Y')}. " if i["date"] else "")
                            + "If you don't recognize it, freeze your credit and dispute it with the bureau.", "view": "credit"})
    for b, pts in report()["series"].items():
        if len(pts) > 1 and pts[-2]["score"] - pts[-1]["score"] >= DROP_ALERT:
            out.append({"kind": "credit", "key": f"credit-drop:{b}:{pts[-1]['date']}", "level": "warn",
                        "title": f"Your {b} score dropped {pts[-2]['score'] - pts[-1]['score']} points",
                        "body": f"{pts[-2]['score']} to {pts[-1]['score']}. A new card, a high balance or a missed payment usually explains it.", "view": "credit"})
    return out
