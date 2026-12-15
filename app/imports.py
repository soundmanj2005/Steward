"""Statement import: bring in transactions from banks Plaid doesn't cover, or history older
than Plaid gives you.

Accepts what banks let you download:
  - OFX and QFX (Quicken / Money files): the most reliable, with the bank's own IDs
  - CSV: columns are recognized by their headers (date, description, amount, or separate
    debit and credit columns), in most US bank and card layouts
  - PDF statements, where they have a text layer: best effort, so check the preview
Nothing is saved until you look at the preview and pick the account. Rows that match an
existing transaction (same account, date and amount) are flagged as duplicates and
skipped, and importing the same file twice adds nothing. Every import can be undone.

Imported transactions are categorized by your rules like synced ones. A new account made
here lives under "Imported statements" on the Accounts tab; its balance comes from the
statement (OFX carries it) or from what you type in.
"""
import csv
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import categorize, db

ITEM = "import"
MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 20000
SCHEMA = """
CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    filename TEXT,
    format TEXT,                    -- ofx | csv | pdf
    hint TEXT,                      -- JSON: what the file says about the account
    rows TEXT,                      -- JSON list of parsed rows (kept until committed)
    status TEXT DEFAULT 'preview',  -- preview | done | undone
    account_id TEXT,
    added INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0,
    balance_delta REAL DEFAULT 0,
    first_date TEXT,
    last_date TEXT
);
"""


def init(c) -> None:
    c.executescript(SCHEMA)


# ------------------------------------------------------------------ helpers
def money(s) -> float | None:
    """'$1,234.56' '(12.00)' '-12.00' '12.00 CR' '12.00-' -> float, or None."""
    if s is None:
        return None
    t = str(s).strip().replace("−", "-")
    if not t:
        return None
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    up = t.upper()
    if up.endswith("CR"):
        t = t[:-2]
    elif up.endswith("DR"):
        neg, t = True, t[:-2]
    t = t.strip()
    if t.endswith("-"):
        neg, t = True, t[:-1]
    t = t.replace("$", "").replace(",", "").replace(" ", "")
    if t.startswith("-"):
        neg, t = not neg, t[1:]
    elif t.startswith("+"):
        t = t[1:]
    if not re.fullmatch(r"\d+(\.\d+)?|\.\d+", t):
        return None
    v = float(t)
    return -v if neg else v


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(s: str, year_hint: int | None = None) -> str | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})", s)
        if m:
            return dt.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        m = re.match(r"^(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?$", s)
        if m:
            mo, d, y = int(m[1]), int(m[2]), m[3]
            if mo > 12 and d <= 12:  # 31/01/2026: day first
                mo, d = d, mo
            year = (2000 + int(y) if len(y) == 2 else int(y)) if y else (year_hint or dt.date.today().year)
            return dt.date(year, mo, d).isoformat()
        m = re.match(r"^([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})$", s)
        if m and m[1].lower() in MONTHS:
            return dt.date(int(m[3]), MONTHS[m[1].lower()], int(m[2])).isoformat()
        m = re.match(r"^(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})$", s)
        if m and m[2].lower() in MONTHS:
            return dt.date(int(m[3]), MONTHS[m[2].lower()], int(m[1])).isoformat()
    except ValueError:
        return None
    return None


def _clean_name(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())[:200] or "Unknown"


# ------------------------------------------------------------------ OFX / QFX
def parse_ofx(text: str) -> dict:
    """Works on both the old SGML form (no closing tags) and OFX 2 XML."""
    def field(block: str, tag: str) -> str | None:
        m = re.search(rf"<{tag}>\s*([^<\r\n]*)", block, re.I)
        return m[1].strip() if m else None
    hint = {"institution": field(text, "ORG"), "mask": None, "type": "depository", "subtype": "checking"}
    acct = field(text, "ACCTID")
    if acct:
        hint["mask"] = re.sub(r"\D", "", acct)[-4:] or acct[-4:]
    if re.search(r"<CCACCTFROM>|<CCSTMTRS>", text, re.I):
        hint["type"], hint["subtype"] = "credit", "credit card"
    else:
        t = (field(text, "ACCTTYPE") or "").upper()
        hint["subtype"] = {"SAVINGS": "savings", "MONEYMRKT": "money market", "CREDITLINE": "line of credit"}.get(t, "checking")
        if t == "CREDITLINE":
            hint["type"] = "credit"
    led = re.search(r"<LEDGERBAL>(.*?)(</LEDGERBAL>|<AVAILBAL>|</STMTRS>|</CCSTMTRS>|$)", text, re.I | re.S)
    if led:
        b = money(field(led[1], "BALAMT"))
        if b is not None:
            # OFX gives a card balance as negative (you owe it); Steward keeps owed amounts positive
            hint["balance"] = abs(b) if hint["type"] == "credit" else b
            hint["balance_date"] = parse_date((field(led[1], "DTASOF") or "")[:8])
    rows = []
    for block in re.split(r"<STMTTRN>", text, flags=re.I)[1:]:
        block = re.split(r"</STMTTRN>", block, flags=re.I)[0]
        amt = money(field(block, "TRNAMT"))
        d = parse_date((field(block, "DTPOSTED") or "")[:8])
        if amt is None or not d:
            continue
        name = field(block, "NAME") or field(block, "PAYEE") or ""
        memo = field(block, "MEMO") or ""
        if not name or (memo and len(name) < 4):
            name = (name + " " + memo).strip()
        rows.append({"date": d, "name": _clean_name(name.replace("&amp;", "&")), "amount": round(amt, 2), "fitid": field(block, "FITID")})
    return {"format": "ofx", "hint": hint, "rows": rows, "signs_known": True}


# ------------------------------------------------------------------ CSV
HEADERS = {
    "date": ("transaction date", "trans. date", "trans date", "posted date", "posting date", "post date", "date posted", "date"),
    "name": ("description", "payee", "merchant", "name", "transaction description", "details", "memo", "transaction"),
    "amount": ("amount", "transaction amount", "amount (usd)", "net amount"),
    "debit": ("debit", "debits", "withdrawal", "withdrawals", "money out", "withdrawal amount", "debit amount", "charges"),
    "credit": ("credit", "credits", "deposit", "deposits", "money in", "deposit amount", "credit amount", "payments"),
    "type": ("transaction type", "type", "credit/debit", "debit/credit", "dr/cr"),
    "balance": ("balance", "running balance", "running bal.", "ending balance"),
    "memo": ("memo", "notes", "extended description"),
}


def _match_columns(header: list[str]) -> dict:
    low = [h.strip().lower().replace("﻿", "") for h in header]
    cols = {}
    for key, names in HEADERS.items():
        for n in names:  # earlier names in the list win
            if n in low and low.index(n) not in cols.values():
                cols[key] = low.index(n)
                break
    if "memo" in cols and cols.get("name") == cols["memo"]:
        del cols["memo"]
    return cols


def parse_csv(text: str) -> dict:
    text = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    lines = list(csv.reader(io.StringIO(text), dialect))
    start, cols = None, {}
    for i, row in enumerate(lines[:30]):  # some banks put an account summary above the header
        c = _match_columns(row)
        if "date" in c and ("amount" in c or "debit" in c or "credit" in c):
            start, cols = i, c
            break
    if start is None:
        raise ValueError("Couldn't find the date and amount columns. The first row should be headers like Date, Description, Amount.")
    rows, balances = [], []
    signs_known = "debit" in cols or "credit" in cols or "type" in cols
    for row in lines[start + 1:]:
        if not any(x.strip() for x in row):
            continue
        get = lambda k: row[cols[k]].strip() if k in cols and cols[k] < len(row) else ""
        d = parse_date(get("date"))
        if not d:
            continue
        if "amount" in cols and get("amount"):
            amt = money(get("amount"))
            kind = get("type").lower()
            if amt is not None and kind in ("debit", "dr", "withdrawal", "sale", "purchase") and amt > 0:
                amt = -amt
            elif amt is not None and kind in ("credit", "cr", "deposit") and amt < 0:
                amt = -amt
        else:
            deb, cre = money(get("debit")), money(get("credit"))
            amt = (abs(cre) if cre else 0.0) - (abs(deb) if deb else 0.0) if (deb or cre) else None
        if amt is None:
            continue
        name = get("name")
        memo = get("memo")
        if memo and memo.lower() not in name.lower() and len(name) < 6:
            name = f"{name} {memo}"
        rows.append({"date": d, "name": _clean_name(name), "amount": round(amt, 2), "fitid": None})
        b = money(get("balance"))
        if b is not None:
            balances.append((d, b))
        if len(rows) > MAX_ROWS:
            raise ValueError(f"That file has more than {MAX_ROWS:,} rows; split it into smaller ones")
    hint = {"institution": None, "mask": None, "type": None, "subtype": None}
    if balances:
        newest = max(d for d, _ in balances)
        same = [b for d, b in balances if d == newest]
        descending = rows and rows[0]["date"] > rows[-1]["date"]
        hint["balance"], hint["balance_date"] = (same[0] if descending else same[-1]), newest
    return {"format": "csv", "hint": hint, "rows": rows, "signs_known": signs_known}


# ------------------------------------------------------------------ PDF (best effort)
PDF_LINE = re.compile(r"^\s*(\d{1,2}/\d{1,2}(?:/\d{2,4})?)\s+(.+?)\s{2,}(\(?-?\$?[\d,]+\.\d{2}\)?(?:\s?CR|-)?)(?:\s+(-?\$?[\d,]+\.\d{2}))?\s*$")
IN_WORDS = ("deposit", "credit", "addition", "payments and credits", "money in", "interest paid")
OUT_WORDS = ("withdrawal", "debit", "check", "purchase", "fee", "subtraction", "charges", "money out", "payment")


def parse_pdf(data: bytes) -> dict:
    if not shutil.which("pdftotext"):
        raise ValueError("Reading PDF statements needs pdftotext (poppler). The Docker image has it; on Windows use OFX or CSV instead.")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "s.pdf"
        p.write_bytes(data)
        try:
            text = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, timeout=60).stdout.decode(errors="ignore")
        except subprocess.TimeoutExpired:
            raise ValueError("That PDF took too long to read")
    if not text.strip():
        raise ValueError("That PDF has no text in it (it's a scan). Download the OFX or CSV version from your bank instead.")
    years = [int(y) for y in re.findall(r"\b(20\d{2})\b", text[:3000])]
    year = max(years) if years else dt.date.today().year
    period = re.search(r"(\w{3,9}\.? \d{1,2},? (20\d{2}))\s*(?:-|to|through|–)\s*(\w{3,9}\.? \d{1,2},? (20\d{2}))", text[:4000])
    rows, section, card = [], None, bool(re.search(r"credit card|card ?member|minimum payment due", text[:5000], re.I))
    for line in text.splitlines():
        low = line.strip().lower()
        m = PDF_LINE.match(line)
        if not m:
            if 0 < len(low) < 60:
                if any(w in low for w in IN_WORDS):
                    section = "in"
                elif any(w in low for w in OUT_WORDS):
                    section = "out"
            continue
        mmdd = m[1]
        y = year
        if period and len(mmdd.split("/")) == 2:  # a statement spanning New Year
            start_year = int(period[2])
            if start_year != int(period[4]) and int(mmdd.split("/")[0]) >= 11:
                y = start_year
        d = parse_date(mmdd, y)
        amt = money(m[3])
        if not d or amt is None or amt == 0:
            continue
        name = m[2].strip()
        if re.search(r"(beginning|ending|previous|new) balance|total", name, re.I):
            continue
        if m[3].strip().startswith("-") or m[3].strip().startswith("(") or m[3].strip().upper().endswith("CR") or m[3].strip().endswith("-"):
            pass  # sign was written on the amount
        elif card:
            amt = -abs(amt) if not re.search(r"payment|credit|refund|return", name, re.I) else abs(amt)
        else:
            amt = abs(amt) if section == "in" else -abs(amt)
        rows.append({"date": d, "name": _clean_name(name), "amount": round(amt, 2), "fitid": None})
    if not rows:
        raise ValueError("Couldn't find transactions in that PDF. Download the OFX, QFX or CSV version from your bank instead.")
    hint = {"institution": None, "mask": None, "type": "credit" if card else None, "subtype": "credit card" if card else None}
    m = re.search(r"(?:account|card)(?: number| ending in| #)?[:\s]*[x*•\-\s]*(\d{4})\b", text[:4000], re.I)
    if m:
        hint["mask"] = m[1]
    m = re.search(r"(?:ending|new) balance[^\n$\d-]*(-?\$?[\d,]+\.\d{2})", text, re.I)
    if m and money(m[1]) is not None:
        hint["balance"] = money(m[1])
        hint["balance_date"] = max(r["date"] for r in rows)
    return {"format": "pdf", "hint": hint, "rows": rows, "signs_known": True}


def parse(data: bytes, filename: str) -> dict:
    name = (filename or "").lower()
    if data[:5] == b"%PDF-":
        return parse_pdf(data)
    text = data.decode("utf-8", errors="ignore") if not data.startswith(b"\xff\xfe") else data.decode("utf-16", errors="ignore")
    head = text[:2000].upper()
    if name.endswith((".ofx", ".qfx", ".qbo")) or "<OFX>" in head or "OFXHEADER" in head:
        return parse_ofx(text)
    if name.endswith((".csv", ".txt", ".tsv")) or "," in text[:500]:
        return parse_csv(text)
    raise ValueError(f"{filename} isn't an OFX, QFX, CSV or PDF statement")


# ------------------------------------------------------------------ preview and commit
def _suggest_flip(parsed: dict) -> bool:
    """A CSV with one amount column and mostly positive numbers is usually a card export that
    lists charges as positive."""
    if parsed["signs_known"] or not parsed["rows"]:
        return False
    pos = sum(1 for r in parsed["rows"] if r["amount"] > 0)
    return pos / len(parsed["rows"]) > 0.7


def upload(data: bytes, filename: str) -> dict:
    if not data:
        raise ValueError("That file is empty")
    if len(data) > MAX_BYTES:
        raise ValueError("That file is over 10 MB")
    parsed = parse(data, filename)
    if not parsed["rows"]:
        raise ValueError("No transactions found in that file")
    parsed["hint"]["flip"] = _suggest_flip(parsed)
    dates = sorted(r["date"] for r in parsed["rows"])
    with db.connect() as c:
        c.execute("DELETE FROM import_batches WHERE status='preview' AND created < datetime('now', '-2 days')")
        bid = c.execute("INSERT INTO import_batches (filename, format, hint, rows, first_date, last_date) VALUES (?,?,?,?,?,?)",
                        ((filename or "statement")[:200], parsed["format"], json.dumps(parsed["hint"]), json.dumps(parsed["rows"]),
                         dates[0], dates[-1])).lastrowid
    return preview(bid)


def _batch(bid: int) -> dict:
    r = db.rows("SELECT * FROM import_batches WHERE id=?", (bid,))
    if not r:
        raise KeyError(bid)
    b = r[0]
    b["hint"] = json.loads(b["hint"] or "{}")
    b["rows"] = json.loads(b["rows"] or "[]")
    return b


def _tx_id(account_id: str, r: dict, n: int) -> str:
    key = f"{account_id}|{r['fitid']}" if r.get("fitid") else f"{account_id}|{r['date']}|{r['amount']:.2f}|{r['name'].lower()}|{n}"
    return "imp-" + hashlib.sha1(key.encode()).hexdigest()[:20]


def _with_ids(account_id: str, rows: list[dict]) -> list[dict]:
    seen: dict[tuple, int] = {}
    out = []
    for i, r in enumerate(rows):
        k = (r["date"], r["amount"], r["name"].lower())
        seen[k] = seen.get(k, 0) + 1
        out.append({**r, "idx": i, "id": _tx_id(account_id, r, seen[k])})
    return out


def _duplicates(account_id: str, rows: list[dict], flip: bool) -> dict[int, str]:
    """Rows already in the account: the same import ID, or the same date and amount on a
    transaction that came from elsewhere (Plaid, an earlier file). One existing transaction
    matches one row at most."""
    if not account_id:
        return {}
    lo, hi = min(r["date"] for r in rows), max(r["date"] for r in rows)
    existing = db.rows("SELECT id, date, amount, name FROM transactions WHERE account_id=? AND date BETWEEN ? AND ?",
                       (account_id, (dt.date.fromisoformat(lo) - dt.timedelta(days=3)).isoformat(),
                        (dt.date.fromisoformat(hi) + dt.timedelta(days=3)).isoformat()))
    ids = {e["id"] for e in existing}
    pool: dict[tuple, list] = {}
    for e in existing:
        pool.setdefault((round(e["amount"], 2)), []).append(e)
    dup = {}
    for r in rows:
        if r["id"] in ids:
            dup[r["idx"]] = "already imported"
            continue
        amt = round(-r["amount"] if flip else r["amount"], 2)
        for e in pool.get(amt, []):
            if e["id"] in ids and abs((dt.date.fromisoformat(e["date"]) - dt.date.fromisoformat(r["date"])).days) <= 2:
                dup[r["idx"]] = f"matches {e['name'][:40]} on {e['date']}"
                ids.discard(e["id"])
                break
    return dup


def _accounts() -> list[dict]:
    return db.rows("""SELECT a.id, a.name, a.mask, a.type, a.subtype, a.balance, i.institution, a.item_id FROM accounts a
                      JOIN items i ON i.id=a.item_id WHERE a.manual=0 AND a.type IN ('depository','credit','loan') ORDER BY i.institution, a.name""")


def preview(bid: int, account_id: str = "", flip: bool | None = None) -> dict:
    b = _batch(bid)
    accts = _accounts()
    if not account_id and b["hint"].get("mask"):
        account_id = next((a["id"] for a in accts if a["mask"] == b["hint"]["mask"]), "")
    flip = b["hint"].get("flip", False) if flip is None else flip
    rows = _with_ids(account_id or "new", b["rows"])
    dups = _duplicates(account_id, rows, flip) if account_id and b["status"] == "preview" else {}
    out_rows = [{"idx": r["idx"], "date": r["date"], "name": r["name"], "amount": -r["amount"] if flip else r["amount"],
                 "duplicate": dups.get(r["idx"])} for r in rows]
    inflow = sum(r["amount"] for r in out_rows if r["amount"] > 0 and not r["duplicate"])
    outflow = -sum(r["amount"] for r in out_rows if r["amount"] < 0 and not r["duplicate"])
    return {"id": bid, "filename": b["filename"], "format": b["format"], "status": b["status"], "hint": b["hint"],
            "account_id": account_id, "flip": flip, "rows": out_rows[:2000], "count": len(out_rows),
            "duplicates": len(dups), "first_date": b["first_date"], "last_date": b["last_date"],
            "money_in": round(inflow, 2), "money_out": round(outflow, 2), "accounts": accts,
            "truncated": len(out_rows) > 2000}


def commit(bid: int, body: dict) -> dict:
    b = _batch(bid)
    if b["status"] != "preview":
        raise ValueError("That file was already imported")
    flip = bool(body.get("flip", b["hint"].get("flip", False)))
    skip = {int(i) for i in body.get("skip") or []}
    account_id = str(body.get("account_id") or "")
    new = body.get("new_account")
    with db.connect() as c:
        if new:
            name = str(new.get("name") or "").strip()
            if not name:
                raise ValueError("Name the new account, e.g. Credit union checking")
            typ = new.get("type") if new.get("type") in ("depository", "credit", "loan") else "depository"
            sub = {"depository": new.get("subtype") if new.get("subtype") in ("checking", "savings", "money market") else "checking",
                   "credit": "credit card", "loan": "loan"}[typ]
            bal = money(new.get("balance"))
            if bal is None:
                bal = b["hint"].get("balance")
            c.execute("INSERT OR IGNORE INTO items (id, institution, status, is_demo) VALUES (?, 'Imported statements', 'ok', 0)", (ITEM,))
            account_id = "imp-acct-" + hashlib.sha1(f"{name}{dt.datetime.now().isoformat()}".encode()).hexdigest()[:12]
            c.execute("INSERT INTO accounts (id, item_id, name, mask, type, subtype, balance, manual) VALUES (?,?,?,?,?,?,?,0)",
                      (account_id, ITEM, name[:80], (str(new.get("mask") or b["hint"].get("mask") or "")[-4:]) or None, typ, sub,
                       abs(bal) if bal is not None and typ != "depository" else (bal or 0.0)))
        acct = c.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if not acct:
            raise ValueError("Pick the account these transactions belong to")
    rows = _with_ids(account_id, b["rows"])
    from . import ledger
    closed = ledger.closed_set()
    in_closed = {r["idx"] for r in rows if r["date"][:7] in closed} - skip  # a closed month takes no new transactions
    skip |= in_closed
    dups = _duplicates(account_id, rows, flip) if not body.get("include_duplicates") else {}
    rules = None
    added = skipped = 0
    net_new = 0.0
    latest_existing = db.rows("SELECT MAX(date) d FROM transactions WHERE account_id=?", (account_id,))[0]["d"]
    with db.connect() as c:
        rules = categorize.load_rules(c)
        for r in rows:
            if r["idx"] in skip or r["idx"] in dups:
                skipped += 1
                continue
            amt = -r["amount"] if flip else r["amount"]
            cat, src = categorize.categorize(r["name"], None, amt, None, rules, account_id)
            biz = categorize.business_for(r["name"], None, amt, rules, account_id)
            cur = c.execute("""INSERT OR IGNORE INTO transactions (id, account_id, date, name, merchant, amount, category, category_source,
                                   pending, business_id, business_source, import_batch) VALUES (?,?,?,?,NULL,?,?,?,0,?,?,?)""",
                            (r["id"], account_id, r["date"], r["name"], amt, cat, src, biz, "rule" if biz else None, bid))
            if cur.rowcount:
                added += 1
                if not latest_existing or r["date"] > latest_existing:
                    net_new += amt
            else:
                skipped += 1
        # Balance: the statement's own figure when it's the newest thing we know about, else
        # move an imported account's balance by what's newer than its previous transactions
        delta = 0.0
        if acct["item_id"] == ITEM and not new:
            hint_bal = b["hint"].get("balance")
            stated = money(body.get("balance")) if body.get("balance") not in (None, "") else hint_bal
            if stated is not None and (not latest_existing or b["last_date"] >= latest_existing):
                newbal = abs(stated) if acct["type"] != "depository" else stated
                delta = newbal - (acct["balance"] or 0)
            elif net_new:
                delta = -net_new if acct["type"] in ("credit", "loan") else net_new
            if delta:
                c.execute("UPDATE accounts SET balance=balance+? WHERE id=?", (delta, account_id))
        c.execute("""UPDATE import_batches SET status='done', account_id=?, added=?, skipped=?, balance_delta=?, rows=? WHERE id=?""",
                  (account_id, added, skipped, delta, json.dumps(b["rows"]), bid))
        if acct["item_id"] == ITEM:
            _rebuild_history(c, account_id)
    return {"added": added, "skipped": skipped, "account_id": account_id, "duplicates": len(dups), "closed_month": len(in_closed)}


def _rebuild_history(c, account_id: str) -> None:
    """Past balances for an imported account are worked backwards from its balance, so they're
    redone after each import; days the app recorded itself are kept."""
    from . import sync
    first = c.execute("SELECT MIN(created) d FROM import_batches WHERE account_id=? AND status='done'", (account_id,)).fetchone()["d"]
    if first:
        c.execute("DELETE FROM snapshots WHERE account_id=? AND date < ?", (account_id, first[:10]))
    sync.snapshot(c)
    sync.backfill(c, account_id, days=3650)


def undo(bid: int) -> dict:
    b = _batch(bid)
    if b["status"] != "done":
        raise ValueError("Only finished imports can be undone")
    from . import ledger
    hit = db.rows("""SELECT MIN(t.date) d FROM transactions t JOIN closed_months m ON m.month=substr(t.date,1,7)
                     WHERE t.import_batch=?""", (bid,))[0]["d"]
    if hit:
        raise ValueError(ledger.locked_message(hit))
    with db.connect() as c:
        n = c.execute("DELETE FROM transactions WHERE import_batch=?", (bid,)).rowcount
        acct = c.execute("SELECT * FROM accounts WHERE id=?", (b["account_id"],)).fetchone()
        if acct and b["balance_delta"]:
            c.execute("UPDATE accounts SET balance=balance-? WHERE id=?", (b["balance_delta"], b["account_id"]))
        c.execute("UPDATE import_batches SET status='undone' WHERE id=?", (bid,))
        if acct and acct["item_id"] == ITEM:
            left = c.execute("SELECT COUNT(*) n FROM transactions WHERE account_id=?", (b["account_id"],)).fetchone()["n"]
            if left:
                _rebuild_history(c, b["account_id"])
            elif not c.execute("SELECT 1 FROM import_batches WHERE account_id=? AND status='done' AND id != ?", (b["account_id"], bid)).fetchone():
                # The account only existed for this file: remove it too
                c.execute("DELETE FROM snapshots WHERE account_id=?", (b["account_id"],))
                c.execute("DELETE FROM accounts WHERE id=?", (b["account_id"],))
    return {"removed": n}


def history() -> list[dict]:
    rows = db.rows("""SELECT b.id, b.created, b.filename, b.format, b.status, b.added, b.skipped, b.first_date, b.last_date, b.account_id,
                             a.name account FROM import_batches b LEFT JOIN accounts a ON a.id=b.account_id
                      WHERE b.status != 'preview' ORDER BY b.id DESC LIMIT 50""")
    return rows
