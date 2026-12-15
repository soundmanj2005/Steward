"""Receipts: photos or PDFs attached to transactions.

On upload a receipt is read (Tesseract for photos, pdftotext for PDFs, when installed) for
the store, date and total, and matched to the transaction it belongs to. A receipt is
attached automatically only when exactly one payment has that exact total within a few
days; otherwise the best guesses are offered and you pick.

Files live in data/receipts under random names. Photos are re-saved as JPEG, which
applies the phone's rotation and drops the metadata (including GPS location).
"""
import datetime as dt
import io
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import config, db

DIR = config.DATA_DIR / "receipts"
MAX_BYTES = 15 * 1024 * 1024
MAX_SIDE = 2400           # photos are scaled down to this on their long side
MATCH_DAYS = 5            # card charges can post a few days after the receipt date
TIP_ROOM = 0.30           # a restaurant charge can be up to 30% over the receipt (tip)
TIP_CATEGORIES = {"Restaurants", "Coffee"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file TEXT NOT NULL,          -- name inside data/receipts
    original_name TEXT,
    content_type TEXT NOT NULL,
    size INTEGER,
    uploaded TEXT DEFAULT CURRENT_TIMESTAMP,
    merchant TEXT,
    date TEXT,
    total REAL,
    ocr_text TEXT,
    transaction_id TEXT,
    matched_by TEXT,             -- auto or you; "none" when kept with no transaction (paid cash)
    note TEXT
);
CREATE INDEX IF NOT EXISTS receipts_tx ON receipts(transaction_id);
"""


def init(c) -> None:
    c.executescript(SCHEMA)
    DIR.mkdir(parents=True, exist_ok=True)


# ------------------------------------------------------------------ storing files
def _kind(head: bytes) -> str | None:
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
        return "image/heic"
    return None


def _normalize_photo(data: bytes) -> bytes | None:
    """Upright, metadata-free JPEG, or None if Pillow can't read it (e.g. HEIC without a plugin)."""
    try:
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((MAX_SIDE, MAX_SIDE))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85, optimize=True)
        return out.getvalue()
    except Exception:
        return None


def save_file(data: bytes, original_name: str) -> tuple[str, str]:
    """Checks and stores an upload; returns (stored file name, content type)."""
    if not data:
        raise ValueError(f"{original_name} is empty")
    if len(data) > MAX_BYTES:
        raise ValueError(f"{original_name} is over 15 MB")
    kind = _kind(data[:16])
    if not kind:
        raise ValueError(f"{original_name} isn't a photo or PDF")
    if kind != "application/pdf":
        jpeg = _normalize_photo(data)
        if jpeg:
            data, kind = jpeg, "image/jpeg"
    ext = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png",
           "image/webp": ".webp", "image/heic": ".heic"}[kind]
    name = secrets.token_hex(12) + ext
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / name).write_bytes(data)
    (DIR / name).chmod(0o600)
    return name, kind


def path_of(receipt: dict) -> Path:
    p = (DIR / receipt["file"]).resolve()
    if p.parent != DIR.resolve():
        raise ValueError("bad path")
    return p


# ------------------------------------------------------------------ reading them
def ocr_available() -> dict:
    return {"photos": bool(shutil.which("tesseract")), "pdfs": bool(shutil.which("pdftotext"))}


def read_text(path: Path, kind: str) -> str:
    try:
        if kind == "application/pdf":
            if not shutil.which("pdftotext"):
                return ""
            text = subprocess.run(["pdftotext", "-layout", "-l", "3", str(path), "-"],
                                  capture_output=True, timeout=30).stdout.decode(errors="ignore")
            if text.strip() or not shutil.which("pdftoppm") or not shutil.which("tesseract"):
                return text
            # A scanned PDF has no text layer: render the first page and read that
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run(["pdftoppm", "-r", "200", "-f", "1", "-l", "1", "-png", str(path), f"{tmp}/p"],
                               capture_output=True, timeout=60)
                pages = sorted(Path(tmp).glob("p*.png"))
                return _tesseract(pages[0]) if pages else ""
        if kind.startswith("image/") and kind != "image/heic":
            return _tesseract(path)
    except (subprocess.TimeoutExpired, OSError):
        pass
    return ""


def _tesseract(path: Path) -> str:
    if not shutil.which("tesseract"):
        return ""
    # psm 4 suits a receipt's single column; when it finds no total, a uniform block (psm 6) often does
    text = ""
    for psm in ("4", "6"):
        text = subprocess.run(["tesseract", str(path), "-", "--psm", psm],
                              capture_output=True, timeout=60).stdout.decode(errors="ignore")
        if parse(text)["total"] is not None and re.search(r"total|due", text, re.I):
            break
    return text


AMOUNT = r"\$?\s?(\d{1,3}(?:,\d{3})*|\d+)[.,](\d{2})(?!\d)"
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _amounts(line: str) -> list[float]:
    return [float(a.replace(",", "") + "." + c) for a, c in re.findall(AMOUNT, line)]


def parse(text: str, today: dt.date | None = None) -> dict:
    """Best guess at store, date and total from a receipt's text."""
    today = today or dt.date.today()
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    total = None
    # The last line that says total (not subtotal), or amount/balance due
    for l in lines:
        low = l.lower()
        if re.search(r"\b(grand\s*total|total|amount\s*due|balance\s*due|amount\s*paid|total\s*due)\b", low) \
                and not re.search(r"sub\s*-?\s*total|total\s*(savings|saved|items|tax|discount)|tax\s*total", low):
            found = _amounts(l)
            if found:
                total = found[-1]
    if total is None:
        everything = [a for l in lines for a in _amounts(l)]
        total = max(everything) if everything else None

    date = None
    for l in lines:
        for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})\b", l):
            mo, d, y = int(m[1]), int(m[2]), int(m[3])
            y = y + 2000 if y < 100 else y
            date = _date(y, mo, d)
            if date:
                break
        if not date:
            m = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", l)
            if m:
                date = _date(int(m[1]), int(m[2]), int(m[3]))
        if not date:
            m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+(20\d{2})\b", l.lower())
            if m:
                date = _date(int(m[3]), MONTHS[m[1]], int(m[2]))
        if date:
            break
    if date and not (today - dt.timedelta(days=3 * 365) <= date <= today + dt.timedelta(days=1)):
        date = None

    merchant = None
    for l in lines[:6]:
        letters = re.sub(r"[^A-Za-z&' ]", "", l).strip()
        if len(letters) >= 3 and not re.search(r"receipt|welcome|thank|invoice|order", letters.lower()):
            merchant = re.sub(r"\s+", " ", letters)[:60].title()
            break
    return {"merchant": merchant, "date": date.isoformat() if date else None, "total": total}


def _date(y: int, m: int, d: int) -> dt.date | None:
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


# ------------------------------------------------------------------ matching
def candidates(receipt: dict, q: str = "", limit: int = 20) -> list[dict]:
    """Payments this receipt could belong to, best first. With `q`, searches all payments."""
    taken = "t.id NOT IN (SELECT transaction_id FROM receipts WHERE transaction_id IS NOT NULL AND id != ?)"
    if q.strip():
        rows = db.rows(f"""SELECT t.id, t.date, t.name, t.merchant, t.amount, t.category, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                           JOIN accounts a ON a.id=t.account_id WHERE t.amount < 0 AND {taken}
                             AND lower(t.name || ' ' || COALESCE(t.merchant,'')) LIKE ?
                           ORDER BY t.date DESC LIMIT 40""", (receipt["id"], f"%{q.strip().lower()}%"))
        return [_out(t, None) for t in rows]
    if not receipt["date"] and receipt["total"] is None:
        rows = db.rows(f"""SELECT t.id, t.date, t.name, t.merchant, t.amount, t.category, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                           JOIN accounts a ON a.id=t.account_id WHERE t.amount < 0 AND {taken}
                           ORDER BY t.date DESC LIMIT ?""", (receipt["id"], limit))
        return [_out(t, None) for t in rows]
    around = dt.date.fromisoformat(receipt["date"]) if receipt["date"] else dt.date.today()
    before, after = (2, MATCH_DAYS + 2) if receipt["date"] else (60, 0)  # no date: look back two months
    rows = db.rows(f"""SELECT t.id, t.date, t.name, t.merchant, t.amount, t.category, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                       JOIN accounts a ON a.id=t.account_id WHERE t.amount < 0 AND {taken} AND t.date BETWEEN ? AND ?
                         AND t.category NOT IN ('Transfer', 'Investments', 'Credit Card Payment')""",
                   (receipt["id"], (around - dt.timedelta(days=before)).isoformat(), (around + dt.timedelta(days=after)).isoformat()))
    words = [w for w in re.split(r"\W+", (receipt["merchant"] or "").lower()) if len(w) > 2]
    scored = []
    for t in rows:
        s, why = _score(receipt, t, around, words)
        if why or receipt["total"] is None:  # otherwise it's only a guess by date; leave it out
            scored.append((s, why, t))
    scored.sort(key=lambda x: -x[0])
    return [_out(t, why) for s, why, t in scored[:limit]]


def _score(r: dict, t: dict, around: dt.date, words: list[str]) -> tuple[float, str | None]:
    s, why = 0.0, None
    paid = -t["amount"]
    if r["total"] is not None:
        diff = paid - r["total"]
        if abs(diff) < 0.01:
            s, why = s + 20, "exact amount"
        elif t["category"] in TIP_CATEGORIES and 0 < diff <= r["total"] * TIP_ROOM:
            s, why = s + 12, f"amount plus {diff / r['total']:.0%} tip"
        else:
            s -= min(abs(diff) / max(r["total"], 1) * 20, 25)
    if r["date"]:
        s -= abs((dt.date.fromisoformat(t["date"]) - around).days) * 1.5
    name = (t["name"] + " " + (t["merchant"] or "")).lower()
    if any(w in name for w in words):
        s += 8
        why = (why + ", same store") if why else "same store"
    return s, why


def _out(t: dict, why: str | None) -> dict:
    return {"id": t["id"], "date": t["date"], "name": t["merchant"] or t["name"], "amount": round(-t["amount"], 2),
            "category": t["category"], "account": t["account"], "why": why}


def auto_match(receipt: dict) -> str | None:
    """The one payment with exactly this total within MATCH_DAYS of the date, if there is exactly one."""
    if receipt["total"] is None or not receipt["date"]:
        return None
    d = dt.date.fromisoformat(receipt["date"])
    rows = db.rows("""SELECT id FROM transactions WHERE amount < 0 AND abs(-amount - ?) < 0.005
                        AND date BETWEEN ? AND ?
                        AND id NOT IN (SELECT transaction_id FROM receipts WHERE transaction_id IS NOT NULL)""",
                   (receipt["total"], (d - dt.timedelta(days=1)).isoformat(), (d + dt.timedelta(days=MATCH_DAYS)).isoformat()))
    return rows[0]["id"] if len(rows) == 1 else None


# ------------------------------------------------------------------ records
def get(receipt_id: int) -> dict:
    found = db.rows("SELECT * FROM receipts WHERE id=?", (receipt_id,))
    if not found:
        raise ValueError("Not found")
    return found[0]


def add(data: bytes, original_name: str, transaction_id: str | None = None) -> dict:
    name, kind = save_file(data, original_name)
    text = read_text(DIR / name, kind)
    guess = parse(text) if text else {"merchant": None, "date": None, "total": None}
    with db.connect() as c:
        if transaction_id and not c.execute("SELECT 1 FROM transactions WHERE id=?", (transaction_id,)).fetchone():
            transaction_id = None
        cur = c.execute("""INSERT INTO receipts (file, original_name, content_type, size, merchant, date, total, ocr_text,
                           transaction_id, matched_by) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (name, original_name[:120], kind, (DIR / name).stat().st_size, guess["merchant"], guess["date"],
                         guess["total"], text[:20000] or None, transaction_id, "you" if transaction_id else None))
        rid = cur.lastrowid
    r = get(rid)
    if not transaction_id:
        tx = auto_match(r)
        if tx:
            with db.connect() as c:
                c.execute("UPDATE receipts SET transaction_id=?, matched_by='auto' WHERE id=?", (tx, rid))
    return detail(rid)


def update(receipt_id: int, body: dict) -> dict:
    get(receipt_id)
    v = {}
    if "merchant" in body:
        v["merchant"] = str(body["merchant"] or "").strip()[:60] or None
    if "date" in body:
        if body["date"]:
            try:
                v["date"] = dt.date.fromisoformat(body["date"]).isoformat()
            except ValueError:
                raise ValueError("That date doesn't look right")
        else:
            v["date"] = None
    if "total" in body:
        v["total"] = None if body["total"] in (None, "") else round(float(body["total"]), 2)
    if "note" in body:
        v["note"] = str(body["note"] or "").strip()[:500] or None
    if "transaction_id" in body:
        tx = body["transaction_id"] or None
        if tx and not db.rows("SELECT 1 FROM transactions WHERE id=?", (tx,)):
            raise ValueError("That transaction isn't there any more")
        v["transaction_id"], v["matched_by"] = tx, ("you" if tx else None)
    if body.get("no_match"):
        v["transaction_id"], v["matched_by"] = None, "none"
    if v:
        with db.connect() as c:
            c.execute(f"UPDATE receipts SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), receipt_id))
    return detail(receipt_id)


def remove(receipt_id: int) -> None:
    r = get(receipt_id)
    with db.connect() as c:
        c.execute("DELETE FROM receipts WHERE id=?", (receipt_id,))
    try:
        path_of(r).unlink(missing_ok=True)
    except ValueError:
        pass


def detail(receipt_id: int) -> dict:
    r = db.rows("""SELECT r.id, r.original_name, r.content_type, r.size, r.uploaded, r.merchant, r.date, r.total,
                          r.transaction_id, r.matched_by, r.note,
                          t.date tx_date, COALESCE(t.merchant, t.name) tx_name, -t.amount tx_amount, t.category tx_category,
                          a.name tx_account
                   FROM receipts r LEFT JOIN transactions t ON t.id=r.transaction_id
                   LEFT JOIN accounts a ON a.id=t.account_id WHERE r.id=?""", (receipt_id,))[0]
    if r["transaction_id"] and r["tx_date"] is None:  # the bank dropped that transaction
        r["transaction_id"] = r["matched_by"] = None
    if not r["transaction_id"] and r["matched_by"] != "none":
        r["suggestions"] = candidates(get(receipt_id), limit=3)
    return r


def listing(status: str = "all") -> dict:
    where = {"unmatched": "WHERE transaction_id IS NULL AND COALESCE(matched_by, '') != 'none'",
             "matched": "WHERE transaction_id IS NOT NULL"}.get(status, "")
    ids = [x["id"] for x in db.rows(f"SELECT id FROM receipts {where} ORDER BY COALESCE(date, uploaded) DESC, id DESC LIMIT 200")]
    counts = db.rows("""SELECT COUNT(*) n, SUM(transaction_id IS NULL AND COALESCE(matched_by, '') != 'none') unmatched
                        FROM receipts""")[0]
    return {"items": [detail(i) for i in ids], "total": counts["n"], "unmatched": counts["unmatched"] or 0,
            "ocr": ocr_available()}
