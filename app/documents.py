"""Document vault: W-2s, 1099s, insurance policies, contracts and anything else worth keeping
next to your money, with reminders before something expires.

Files live in data/documents under random names (chmod 600), so they go into encrypted
backups with everything else. Photos are re-saved as JPEG like receipts, which applies the
phone's rotation and drops the metadata. Each document has a kind, an optional tax year,
an optional expiry date and how many days ahead to warn; expiring documents raise alerts
through the usual bell, ntfy and email.

At tax time the vault also checks what's missing: a W-2 for the year, and a 1099 from
every payer that sent one of your businesses $600 or more.
"""
import datetime as dt
import secrets
from pathlib import Path

from . import config, db
from .dates import fmt_date

DIR = config.DATA_DIR / "documents"
MAX_BYTES = 25 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other',
    year INTEGER,                   -- tax year, for tax forms
    issuer TEXT,                    -- employer, client, insurer, ...
    expires TEXT,                   -- yyyy-mm-dd, optional
    remind_days INTEGER DEFAULT 30,
    business_id INTEGER,
    notes TEXT,
    file TEXT,                      -- name inside data/documents; NULL = a record with no file yet
    original_name TEXT,
    content_type TEXT,
    size INTEGER,
    uploaded TEXT DEFAULT CURRENT_TIMESTAMP
);
"""
KINDS = {
    "w2": "W-2", "1099": "1099", "1098": "1098 (mortgage interest)", "tax_return": "Tax return", "tax_other": "Other tax form",
    "insurance": "Insurance policy", "contract": "Contract or agreement", "certification": "License or certification",
    "warranty": "Warranty or manual", "id": "ID or passport", "property": "House or car paperwork",
    "statement": "Statement", "medical": "Medical", "estate": "Will or estate", "other": "Other",
}
TAX_KINDS = ("w2", "1099", "1098", "tax_return", "tax_other")
TYPES = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic",
         "text/plain": ".txt", "text/csv": ".csv",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx"}
INLINE = ("application/pdf", "image/jpeg", "image/png", "image/webp", "text/plain", "text/csv")


def init(c) -> None:
    c.executescript(SCHEMA)
    DIR.mkdir(parents=True, exist_ok=True)


def _kind(data: bytes, name: str) -> str | None:
    from .receipts import _kind as photo_or_pdf
    k = photo_or_pdf(data[:16])
    if k:
        return k
    ext = Path(name).suffix.lower()
    if data[:4] == b"PK\x03\x04" and ext in (".docx", ".xlsx"):
        return next(t for t, e in TYPES.items() if e == ext)
    if ext in (".txt", ".csv"):
        try:
            data[:4096].decode("utf-8")
            return "text/csv" if ext == ".csv" else "text/plain"
        except UnicodeDecodeError:
            return None
    return None


def save_file(data: bytes, name: str) -> tuple[str, str]:
    if not data:
        raise ValueError(f"{name} is empty")
    if len(data) > MAX_BYTES:
        raise ValueError(f"{name} is over 25 MB")
    kind = _kind(data, name)
    if not kind:
        raise ValueError(f"{name} isn't a PDF, photo, Word, Excel or text file")
    if kind.startswith("image/") and kind != "image/heic":
        from .receipts import _normalize_photo
        jpeg = _normalize_photo(data)
        if jpeg:
            data, kind = jpeg, "image/jpeg"
    fname = secrets.token_hex(12) + TYPES[kind]
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / fname).write_bytes(data)
    (DIR / fname).chmod(0o600)
    return fname, kind


def path_of(d: dict) -> Path:
    if not d.get("file"):
        raise ValueError("no file")
    p = (DIR / d["file"]).resolve()
    if p.parent != DIR.resolve():
        raise ValueError("bad path")
    return p


def _values(body: dict, partial: bool) -> dict:
    v = {}
    if not partial or "title" in body:
        t = str(body.get("title") or "").strip()
        if not t:
            raise ValueError("Give the document a name, e.g. 2026 W-2 Acme Corp")
        v["title"] = t[:120]
    if not partial or "kind" in body:
        v["kind"] = body.get("kind") if body.get("kind") in KINDS else "other"
    if "year" in body:
        y = str(body.get("year") or "").strip()
        if y and not (y.isdigit() and 1950 <= int(y) <= 2100):
            raise ValueError("Enter the tax year, e.g. 2026")
        v["year"] = int(y) if y else None
    if "expires" in body:
        e = str(body.get("expires") or "").strip()
        if e:
            try:
                e = dt.date.fromisoformat(e).isoformat()
            except ValueError:
                raise ValueError("Pick the expiry date")
        v["expires"] = e or None
    if "remind_days" in body:
        try:
            n = int(body.get("remind_days") or 30)
        except (TypeError, ValueError):
            raise ValueError("Enter how many days ahead to remind you")
        v["remind_days"] = min(max(n, 0), 365)
    if "business_id" in body:
        b = body.get("business_id")
        v["business_id"] = int(b) if b not in (None, "", "0", 0) else None
    for k, n in (("issuer", 120), ("notes", 1000)):
        if k in body:
            v[k] = str(body.get(k) or "").strip()[:n] or None
    return v


def add(data: bytes | None, original_name: str, body: dict) -> dict:
    body = dict(body)
    if not str(body.get("title") or "").strip():
        body["title"] = Path(original_name or "Document").stem.replace("_", " ").replace("-", " ").strip()[:120] or "Document"
    v = _values(body, False)
    if data:
        f, kind = save_file(data, original_name or "document")
        v.update(file=f, original_name=(original_name or "")[:200] or None, content_type=kind, size=len(data))
    with db.connect() as c:
        did = c.execute(f"INSERT INTO documents ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values())).lastrowid
    return get(did)


def replace_file(did: int, data: bytes, original_name: str) -> dict:
    d = get(did)
    f, kind = save_file(data, original_name)
    with db.connect() as c:
        c.execute("UPDATE documents SET file=?, original_name=?, content_type=?, size=?, uploaded=CURRENT_TIMESTAMP WHERE id=?",
                  (f, original_name[:200], kind, len(data), did))
    if d.get("file"):
        try:
            path_of(d).unlink(missing_ok=True)
        except ValueError:
            pass
    return get(did)


def get(did: int) -> dict:
    r = db.rows("SELECT * FROM documents WHERE id=?", (did,))
    if not r:
        raise KeyError(did)
    return _out(r[0])


def update(did: int, body: dict) -> dict:
    get(did)
    v = _values(body, True)
    if v:
        with db.connect() as c:
            c.execute(f"UPDATE documents SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), did))
    return get(did)


def remove(did: int) -> None:
    d = get(did)
    with db.connect() as c:
        c.execute("DELETE FROM documents WHERE id=?", (did,))
        c.execute("DELETE FROM alerts WHERE key LIKE ?", (f"doc:{did}:%",))
    if d.get("file"):
        try:
            path_of(d).unlink(missing_ok=True)
        except ValueError:
            pass


def _out(d: dict, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    d = dict(d)
    d["kind_label"] = KINDS.get(d["kind"], d["kind"])
    d["inline"] = d.get("content_type") in INLINE
    if d.get("expires"):
        days = (dt.date.fromisoformat(d["expires"]) - today).days
        d["days_left"] = days
        d["state"] = "expired" if days < 0 else "soon" if days <= (d["remind_days"] or 0) else "ok"
    else:
        d["days_left"], d["state"] = None, None
    return d


def listing(kind: str = "", q: str = "", year: int = 0) -> dict:
    where, params = ["1=1"], []
    if kind == "tax":
        where.append(f"kind IN ({','.join('?' * len(TAX_KINDS))})")
        params += TAX_KINDS
    elif kind in KINDS:
        where.append("kind=?")
        params.append(kind)
    if year:
        where.append("year=?")
        params.append(year)
    if q:
        where.append("(lower(title) LIKE ? OR lower(COALESCE(issuer,'')) LIKE ? OR lower(COALESCE(notes,'')) LIKE ?)")
        params += [f"%{q.lower()}%"] * 3
    docs = [_out(d) for d in db.rows(f"SELECT * FROM documents WHERE {' AND '.join(where)} ORDER BY COALESCE(year, 0) DESC, uploaded DESC, id DESC", params)]
    all_docs = [_out(d) for d in db.rows("SELECT * FROM documents")]
    expiring = sorted((d for d in all_docs if d["state"] in ("soon", "expired")), key=lambda d: d["expires"])
    counts = {}
    for d in all_docs:
        counts[d["kind"]] = counts.get(d["kind"], 0) + 1
    return {"documents": docs, "expiring": expiring, "kinds": KINDS, "kind_list": list(KINDS.items()), "counts": counts, "total": len(all_docs),
            "checklist": tax_checklist(), "years": sorted({d["year"] for d in all_docs if d["year"]}, reverse=True)}


def tax_checklist(today: dt.date | None = None) -> dict:
    """Forms you should have for last year's return (this year's once December is over)."""
    today = today or dt.date.today()
    year = today.year - 1 if today.month <= 10 else today.year
    have = [d for d in db.rows("SELECT * FROM documents WHERE year=?", (year,))]
    text = lambda d: f"{d['title']} {d['issuer'] or ''} {d['notes'] or ''}".lower()
    items = []
    from . import taxes
    if taxes.get_profile()["w2_wages"] or db.rows("SELECT 1 FROM transactions WHERE category='Paycheck' AND substr(date,1,4)=? LIMIT 1", (str(year),)):
        items.append({"form": "W-2", "from": "your employer", "why": "Paychecks deposited in " + str(year),
                      "have": any(d["kind"] == "w2" for d in have) or bool(db.rows("SELECT 1 FROM w2s WHERE year=? LIMIT 1", (year,)))})
    from . import business, settings
    if settings.on("business"):
        for b in business.listing():
            for p in business.pnl(year, b["id"])["payers"]:
                if p["amount"] < 600:
                    continue
                words = [w for w in p["name"].lower().replace(",", " ").split() if len(w) > 2 and w not in ("llc", "inc", "the", "client", "deposit")]
                items.append({"form": "1099-NEC or 1099-K", "from": p["name"], "why": f"Paid {b['name']} ${p['amount']:,.0f}",
                              "have": any(d["kind"] == "1099" and (not words or any(w in text(d) for w in words)) for d in have)})
    if db.rows("SELECT 1 FROM accounts WHERE subtype='mortgage' LIMIT 1"):
        items.append({"form": "1098", "from": "your mortgage lender", "why": "Mortgage interest", "have": any(d["kind"] == "1098" for d in have)})
    return {"year": year, "items": items, "missing": sum(1 for i in items if not i["have"])}


def alert_candidates(today: dt.date) -> list[dict]:
    out = []
    for d in db.rows("SELECT * FROM documents WHERE expires IS NOT NULL"):
        x = _out(d, today)
        when = fmt_date(dt.date.fromisoformat(x["expires"]), "%b %-d, %Y")
        if x["state"] == "expired" and x["days_left"] >= -30:
            out.append({"kind": "document", "key": f"doc:{x['id']}:{x['expires']}:expired", "level": "bad",
                        "title": f"{x['title']} expired", "body": f"It expired {when}. Upload the new one on the Documents tab.", "view": "documents"})
        elif x["state"] == "soon":
            out.append({"kind": "document", "key": f"doc:{x['id']}:{x['expires']}:soon", "level": "warn",
                        "title": f"{x['title']} expires in {x['days_left']} day{'s' if x['days_left'] != 1 else ''}",
                        "body": f"On {when}." + (f" {x['issuer']}." if x["issuer"] else ""), "view": "documents"})
    return out


def for_tax_year(year: int) -> list[tuple[str, Path]]:
    """(name inside the zip, file) for the year-end tax package."""
    out = []
    for d in db.rows(f"SELECT * FROM documents WHERE year=? AND file IS NOT NULL AND kind IN ({','.join('?' * len(TAX_KINDS))})", (year, *TAX_KINDS)):
        try:
            p = path_of(d)
        except ValueError:
            continue
        if p.exists():
            safe = "".join(ch if ch.isalnum() or ch in " -_." else "-" for ch in d["title"]).strip() or f"document-{d['id']}"
            out.append((f"documents/{d['id']}-{safe}{p.suffix}", p))
    return out
