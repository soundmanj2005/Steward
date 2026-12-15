"""W-2s: your real pay, withholding and benefits from the form your employer sends each January.

Upload a PDF or photo and Steward reads it on your own server (pdftotext for PDFs, Tesseract
for photos and scans, the same tools that read receipts). Nothing is sent anywhere. The
numbers come back for you to check and correct before anything is saved, and you can type
them in instead.

What is never kept: your Social Security number, name and address. The text read from the
form is used once, in memory, with any SSN blanked out first, and the uploaded file is
deleted as soon as it's read (unless you choose to keep a copy in the Document vault).

Saved W-2s feed the rest of Steward when you say so:
  - Tax helper: W-2 wages (box 1), Social Security and Medicare wages (boxes 3 and 5) and a
    state rate from boxes 16 and 17.
  - Go independent planner: gross pay, what you put in the 401(k) (box 12 D, E, G, S, AA, BB
    and EE), and what your employer pays toward health insurance (box 12 DD less your share).
  - A "where your pay went" breakdown compared with the paychecks Steward found.
"""
import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import db, receipts

SCHEMA = """
CREATE TABLE IF NOT EXISTS w2s (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    year INTEGER NOT NULL,
    employer TEXT,
    ein TEXT,                         -- the employer's ID, not yours
    wages REAL DEFAULT 0,             -- box 1
    federal_withheld REAL DEFAULT 0,  -- box 2
    ss_wages REAL DEFAULT 0,          -- box 3
    ss_withheld REAL DEFAULT 0,       -- box 4
    medicare_wages REAL DEFAULT 0,    -- box 5
    medicare_withheld REAL DEFAULT 0, -- box 6
    ss_tips REAL DEFAULT 0,           -- box 7
    allocated_tips REAL DEFAULT 0,    -- box 8
    dependent_care REAL DEFAULT 0,    -- box 10
    nonqualified REAL DEFAULT 0,      -- box 11
    box12 TEXT DEFAULT '[]',          -- [{"code": "D", "amount": 24000}]
    retirement_plan INTEGER DEFAULT 0, -- box 13
    states TEXT DEFAULT '[]',         -- [{"state": "NJ", "wages": 0, "tax": 0, "local_wages": 0, "local_tax": 0, "locality": ""}]
    source TEXT DEFAULT 'manual',     -- scan | manual
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

BOXES = {  # field: (box, label)
    "wages": ("1", "Wages, tips, other compensation"),
    "federal_withheld": ("2", "Federal income tax withheld"),
    "ss_wages": ("3", "Social Security wages"),
    "ss_withheld": ("4", "Social Security tax withheld"),
    "medicare_wages": ("5", "Medicare wages and tips"),
    "medicare_withheld": ("6", "Medicare tax withheld"),
    "ss_tips": ("7", "Social Security tips"),
    "allocated_tips": ("8", "Allocated tips"),
    "dependent_care": ("10", "Dependent care benefits"),
    "nonqualified": ("11", "Nonqualified plans"),
}
CODES = {
    "A": "Uncollected Social Security tax on tips", "B": "Uncollected Medicare tax on tips",
    "C": "Group-term life insurance over $50,000 (taxable)", "D": "401(k) contributions you made",
    "E": "403(b) contributions you made", "F": "408(k)(6) SEP contributions", "G": "457(b) contributions you made",
    "H": "501(c)(18)(D) plan contributions", "J": "Nontaxable sick pay", "K": "Excise tax on golden parachute",
    "L": "Employee business expense reimbursements", "M": "Uncollected Social Security tax on group-term life",
    "N": "Uncollected Medicare tax on group-term life", "P": "Moving expense reimbursements (military)",
    "Q": "Nontaxable combat pay", "R": "Employer contributions to an Archer MSA", "S": "SIMPLE plan contributions you made",
    "T": "Adoption benefits", "V": "Income from nonstatutory stock options", "W": "HSA contributions (yours through payroll and your employer's)",
    "Y": "409A deferrals", "Z": "409A income", "AA": "Roth 401(k) contributions", "BB": "Roth 403(b) contributions",
    "DD": "Cost of employer health coverage (yours and your employer's share)", "EE": "Roth 457(b) contributions",
    "FF": "QSEHRA benefits", "GG": "Qualified equity grants (83(i))", "HH": "83(i) deferrals", "II": "Medicaid waiver payments",
}
RETIREMENT_CODES = ("D", "E", "G", "S", "AA", "BB", "EE")  # what you put in from your own pay
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
             "RI SC SD TN TX UT VT VA WA WV WI WY PR".split())
SSN = re.compile(r"(?<!\d)\d{3}[- ]?\d{2}[- ]?\d{4}(?!\d)")
EIN = re.compile(r"(?<![\d-])(\d{2})\s?-\s?(\d{7})(?![\d-])")
AMOUNT = re.compile(r"(?<![\w.,-])\$?\s?(\d{1,3}(?:[,.]\d{3})+(?:[.,]\d{2})?|\d+[.,]\d{2})(?![\d,])")
MAX_BYTES = 15 * 1024 * 1024


def init(c) -> None:
    c.executescript(SCHEMA)


# ------------------------------------------------------------------ reading the form
def redact(text: str) -> str:
    """Blank out anything shaped like a Social Security number before the text is looked at."""
    return SSN.sub("XXX-XX-XXXX", text)


def read_upload(data: bytes, name: str) -> dict:
    """Reads an uploaded W-2 and returns what it found. Nothing is stored."""
    if not data:
        raise ValueError(f"{name} is empty")
    if len(data) > MAX_BYTES:
        raise ValueError(f"{name} is over 15 MB")
    kind = receipts._kind(data[:16])
    if not kind:
        raise ValueError(f"{name} isn't a photo or PDF")
    if kind == "image/heic":
        jpeg = receipts._normalize_photo(data)
        if not jpeg:
            raise ValueError("Steward can't read HEIC photos on this server. Take the photo as JPEG, or save the W-2 as a PDF.")
        data, kind = jpeg, "image/jpeg"
    ocr = receipts.ocr_available()
    if (kind == "application/pdf" and not ocr["pdfs"]) or (kind != "application/pdf" and not ocr["photos"]):
        raise ValueError("This server can't read files yet (pdftotext and tesseract are missing). Type the numbers in instead.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ("w2.pdf" if kind == "application/pdf" else "w2.img")
        path.write_bytes(data)
        path.chmod(0o600)
        if kind == "application/pdf":
            try:
                text = subprocess.run(["pdftotext", "-layout", "-l", "2", str(path), "-"], capture_output=True,
                                      timeout=30).stdout.decode(errors="ignore")
            except (subprocess.TimeoutExpired, OSError):
                text = ""
            if not text.strip() and shutil.which("pdftoppm"):
                # a scanned PDF has no text layer: read the first page like a photo
                subprocess.run(["pdftoppm", "-r", "300", "-f", "1", "-l", "1", "-png", str(path), f"{tmp}/p"], capture_output=True, timeout=60)
                pages = sorted(Path(tmp).glob("p*.png"))
                text = _photo_layout(pages[0]) if pages else ""
        else:
            # rebuild the columns from where Tesseract saw each word; fall back to plain reading
            text = _photo_layout(path)
            plain = receipts.read_text(path, kind) if len(_found(parse(text))) < 4 else ""
            if len(_found(parse(plain))) > len(_found(parse(text))):
                text = plain
    # the temporary copy is gone here
    out = parse(text)
    out["read"] = bool(text.strip())
    del text
    return out


def _photo_layout(path: Path) -> str:
    """Tesseract's words placed back at their columns, like pdftotext -layout, so the amounts
    under each box line up with the box's label."""
    if not shutil.which("tesseract"):
        return ""
    try:
        tsv = subprocess.run(["tesseract", str(path), "-", "--psm", "11", "tsv"], capture_output=True, timeout=90).stdout.decode(errors="ignore")
    except (subprocess.TimeoutExpired, OSError):
        return ""
    words = []
    for row in tsv.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        try:
            left, top, width, height, conf = int(f[6]), int(f[7]), int(f[8]), int(f[9]), float(f[10])
        except ValueError:
            continue
        if conf < 0:
            continue
        words.append((top + height / 2, left, width, height, f[11].strip()))
    if not words:
        return ""
    hs = sorted(w[3] for w in words)
    h = hs[len(hs) // 2] or 10
    cws = sorted(w[2] / max(len(w[4]), 1) for w in words)
    cw = cws[len(cws) // 2] or 8
    rows: list[list] = []
    for w in sorted(words):
        if rows and abs(w[0] - rows[-1][0][0]) <= h * 0.6:
            rows[-1].append(w)
        else:
            rows.append([w])
    out = []
    for r in rows:
        line = ""
        for _, left, _, _, txt in sorted(r, key=lambda w: w[1]):
            col = int(left / cw)
            line += " " * max(col - len(line), 1 if line else 0) + txt
        out.append(line)
    return "\n".join(out)


def _found(p: dict) -> list[str]:
    return [k for k in BOXES if p.get(k)]


def _num(s: str) -> float:
    s = s.replace("$", "").replace(" ", "").strip()
    if re.search(r"[.,]\d{2}$", s):  # cents after the last mark; OCR reads commas as periods
        s = re.sub(r"[.,]", "", s[:-3]) + "." + s[-2:]
    else:
        s = re.sub(r"[.,](?=\d{3}(?:\D|$))", "", s)
    return round(float(s.replace(",", "")), 2)


def _amounts(line: str, start: int = 0) -> list[tuple[int, float]]:
    return [(m.start(1), _num(m.group(1))) for m in AMOUNT.finditer(line, start)]


LABELS = {
    "wages": r"\b1\s+wages,?\s+tips",
    "federal_withheld": r"\b2\s+federal\s+income",
    "ss_wages": r"\b3\s+social\s+security\s+wages",
    "ss_withheld": r"\b4\s+social\s+security\s+tax",
    "medicare_wages": r"\b5\s+medicare\s+wages",
    "medicare_withheld": r"\b6\s+medicare\s+tax",
    "ss_tips": r"\b7\s+social\s+security\s+tips",
    "allocated_tips": r"\b8\s+allocated\s+tips",
    "dependent_care": r"\b10\s+dependent\s+care",
    "nonqualified": r"\b11\s+nonqualified",
    "state_wages": r"\b16\s+state\s+wages",
    "state_tax": r"\b17\s+state(?:\s+income)?\b",
    "local_wages": r"\b18\s+local(?:\s+wages)?\b",
    "local_tax": r"\b19\s+local(?:\s+income)?\b",
}
ANY_LABEL = re.compile(r"\b(?:1[0-9]|20|[1-9])\s+(?:wages|federal|social|medicare|allocated|dependent|nonqualified|statutory|other|state|local|locality)\b", re.I)


def _value_under(lines: list[str], i: int, col: int, end: int, used: set) -> float | None:
    """The amount for a box whose label starts at (line i, column col).

    Printed W-2s put the amount under the label, lined up with it; some put it after the label
    on the same line. Photos lose the columns, so the last try is the next amount below."""
    # same line, after the label and before the next box's label
    line = lines[i]
    nxt = ANY_LABEL.search(line, end)
    stop = nxt.start() if nxt else len(line)
    for s, v in _amounts(line[:stop], end):
        if (i, s) not in used:
            used.add((i, s))
            return v
    # lined up underneath
    for j in range(i + 1, min(i + 6, len(lines))):
        for s, v in _amounts(lines[j]):
            if abs(s - col) <= 6 and (j, s) not in used:
                used.add((j, s))
                return v
    return None


FALLBACK = ("wages", "federal_withheld", "ss_wages", "ss_withheld", "medicare_wages", "medicare_withheld", "state_wages", "state_tax")
BOX12_BEFORE = re.compile(r"(?:^|[^A-Za-z0-9])[A-Z]{1,2}\s*[|:.\-]?\s*\$?\s?$")


def _value_next(lines: list[str], i: int, end: int, used: set) -> float | None:
    for j in range(i, min(i + 3, len(lines))):
        for s, v in _amounts(lines[j], end if j == i else 0):
            if BOX12_BEFORE.search(lines[j][max(s - 6, 0):s]):
                continue  # a box 12 code and its amount
            if (j, s) not in used:
                used.add((j, s))
                return v
    return None


def parse(text: str) -> dict:
    text = redact(text or "")
    lines = [l.replace("\t", "    ") for l in text.splitlines()]
    used: set = set()
    hits = {}
    for key, pat in LABELS.items():
        for i, line in enumerate(lines):
            m = re.search(pat, line, re.I)
            if m:
                hits[key] = (i, m.start(), m.end())
                break
    out: dict = {k: None for k in BOXES}
    vals: dict = {}
    for key, (i, col, end) in sorted(hits.items(), key=lambda kv: kv[1][:2]):  # top to bottom, left to right
        vals[key] = _value_under(lines, i, col, end, used)
    for key, (i, col, end) in hits.items():
        # photos lose the columns: take the next amount, but only for boxes nearly every W-2 fills in
        if vals.get(key) is None and key in FALLBACK:
            vals[key] = _value_next(lines, i, end, used)
    for k in BOXES:
        out[k] = vals.get(k)

    # box 12: a code and an amount near each 12a-12d label
    box12, seen = [], set()
    code_re = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(sorted(CODES, key=len, reverse=True)) + r")\s*[|:.\-]?\s*\$?\s?(\d{1,3}(?:[,.]\d{3})+(?:[.,]\d{2})?|\d+[.,]\d{2})(?![\d,])")
    for i, line in enumerate(lines):
        for m in re.finditer(r"\b12\s?([a-d])\b", line, re.I):
            col = m.start()
            for j in range(i, min(i + 6, len(lines))):
                seg = lines[j][max(col - 4, 0):] if j > i else lines[j][m.end():]
                if j > i and re.match(r"\s*12\s?[a-d]\b", seg, re.I):
                    break  # the next box 12 line, so this one is empty
                cm = code_re.search(seg)
                if cm and (j == i or cm.start() <= 14):
                    key = (m.group(1).lower())
                    if key not in seen:
                        seen.add(key)
                        box12.append({"code": cm.group(1), "amount": _num(cm.group(2))})
                    break
    out["box12"] = box12

    # box 13: the retirement plan box is ticked
    out["retirement_plan"] = bool(re.search(r"retirement\s+plan\s*[\[\(]?\s*[xX✓✔]", text)) or any(b["code"] in RETIREMENT_CODES for b in box12)

    # employer ID and name
    em = EIN.search(text)
    out["ein"] = f"{em.group(1)}-{em.group(2)}" if em else None
    out["employer"] = None
    for i, line in enumerate(lines):
        m = re.search(r"\bc\s+employer'?s\s+name", line, re.I)
        if not m:
            continue
        col = m.start()
        for j in range(i + 1, min(i + 6, len(lines))):
            seg = lines[j][max(col - 2, 0):]
            seg = re.sub(r"\s+", " ", re.split(r"\s{5,}", seg.strip())[0]) if seg.strip() else ""
            if not seg or re.fullmatch(r"(?i)(code|address,?|and zip code|zip code|.*zip code)", seg) or not re.search(r"[A-Za-z]{2}", seg):
                continue
            if re.match(r"(?i)\d|[a-f]\s+(control|employee)|xxx", seg):
                continue
            out["employer"] = seg[:80]
            break
        break

    # tax year: the year printed with the form name, else the latest plausible year
    this_year = dt.date.today().year
    ym = re.search(r"(?:w-?2|wage\s+and\s+tax\s+statement)\D{0,40}(20\d\d)|(20\d\d)\s*(?:form\s+)?w-?2", text, re.I)
    year = int(ym.group(1) or ym.group(2)) if ym else None
    if not year or not 2000 <= year <= this_year:
        years = [int(y) for y in re.findall(r"\b(20\d\d)\b", text) if 2000 <= int(y) <= this_year]
        year = max(years) if years else None
    out["year"] = year or (this_year - 1 if dt.date.today().month <= 10 else this_year)

    # state line (boxes 15-20): the first state code under box 15
    state = None
    if "state_wages" in hits or "state_tax" in hits:
        i0 = min(h[0] for k, h in hits.items() if k in ("state_wages", "state_tax"))
        for j in range(max(i0 - 1, 0), min(i0 + 6, len(lines))):
            for m in re.finditer(r"\b([A-Z]{2})\b(?=\s+(?:[|/]\s*)?(?:XXX|[\dA-Z-]*\d)|\s*$|\s{3,})", lines[j]):
                if m.group(1) in STATES and m.start() < 30:
                    state = m.group(1)
                    break
            if state:
                break
    locality = None
    out["states"] = []
    if state or vals.get("state_wages") or vals.get("state_tax"):
        out["states"].append({"state": state or "", "wages": vals.get("state_wages") or 0, "tax": vals.get("state_tax") or 0,
                              "local_wages": vals.get("local_wages") or 0, "local_tax": vals.get("local_tax") or 0, "locality": locality or ""})
    out["checks"] = checks(out)
    return out


def checks(w: dict) -> list[str]:
    """Things that look off, so you know which numbers to look at twice."""
    warn = []
    g = lambda k: float(w.get(k) or 0)
    if g("ss_wages") and g("ss_withheld") and abs(g("ss_withheld") - g("ss_wages") * 0.062) > max(5, g("ss_wages") * 0.0015):
        warn.append("Box 4 is usually 6.2% of box 3. Check both.")
    if g("medicare_wages") and g("medicare_withheld"):
        expect = g("medicare_wages") * 0.0145 + max(g("medicare_wages") - 200000, 0) * 0.009
        if abs(g("medicare_withheld") - expect) > max(5, g("medicare_wages") * 0.001):
            warn.append("Box 6 is usually 1.45% of box 5 (plus 0.9% above $200,000). Check both.")
    if g("wages") and g("medicare_wages") and g("wages") > g("medicare_wages") * 1.2:
        warn.append("Box 1 is rarely much more than box 5. Check both.")
    if g("federal_withheld") and g("wages") and g("federal_withheld") > g("wages") * 0.5:
        warn.append("Box 2 looks high for the wages in box 1.")
    for b in w.get("box12") or []:
        if b.get("code") in ("D", "AA") and float(b.get("amount") or 0) > 40000:
            warn.append(f"Box 12 {b['code']} is above the 401(k) limit. Check it.")
    return warn


# ------------------------------------------------------------------ saving
def _money(v, label: str) -> float:
    if v in (None, ""):
        return 0.0
    try:
        n = _num(str(v))
    except ValueError:
        raise ValueError(f"{label}: enter a number")
    if n < 0 or n > 50_000_000:
        raise ValueError(f"{label}: that number doesn't look right")
    return n


def _clean(body: dict) -> dict:
    try:
        year = int(body.get("year") or 0)
    except (TypeError, ValueError):
        year = 0
    if not 2000 <= year <= dt.date.today().year + 1:
        raise ValueError("Enter the tax year printed on the W-2")
    v = {"year": year, "employer": str(body.get("employer") or "").strip()[:80] or None}
    ein = str(body.get("ein") or "").strip()
    if ein:
        m = EIN.fullmatch(ein) or re.fullmatch(r"(\d{2})(\d{7})", ein)
        if not m:
            raise ValueError("The employer ID (box b) looks like 12-3456789")
        ein = f"{m.group(1)}-{m.group(2)}"
    v["ein"] = ein or None
    for k, (box, label) in BOXES.items():
        v[k] = _money(body.get(k), f"Box {box}")
    b12 = []
    for b in (body.get("box12") or [])[:8]:
        code = str(b.get("code") or "").strip().upper()
        if not code and not b.get("amount"):
            continue
        if code not in CODES:
            raise ValueError(f"Box 12 code {code or '(blank)'} isn't one the IRS uses")
        b12.append({"code": code, "amount": _money(b.get("amount"), f"Box 12 {code}")})
    v["box12"] = json.dumps(b12)
    v["retirement_plan"] = 1 if body.get("retirement_plan") else 0
    states = []
    for s in (body.get("states") or [])[:4]:
        st = str(s.get("state") or "").strip().upper()
        if st and st not in STATES:
            raise ValueError(f"{st} isn't a state code")
        row = {"state": st, "wages": _money(s.get("wages"), "Box 16"), "tax": _money(s.get("tax"), "Box 17"),
               "local_wages": _money(s.get("local_wages"), "Box 18"), "local_tax": _money(s.get("local_tax"), "Box 19"),
               "locality": str(s.get("locality") or "").strip()[:40]}
        if any(row[k] for k in ("state", "wages", "tax", "local_wages", "local_tax")):
            states.append(row)
    v["states"] = json.dumps(states)
    v["source"] = "scan" if body.get("source") == "scan" else "manual"
    if not v["wages"] and not v["medicare_wages"]:
        raise ValueError("Enter at least box 1 (wages)")
    return v


def _out(r: dict) -> dict:
    d = dict(r)
    d["box12"] = json.loads(d.get("box12") or "[]")
    d["states"] = json.loads(d.get("states") or "[]")
    d["retirement_plan"] = bool(d["retirement_plan"])
    for b in d["box12"]:
        b["label"] = CODES.get(b["code"], "")
    return d


def get(wid: int) -> dict:
    r = db.rows("SELECT * FROM w2s WHERE id=?", (wid,))
    if not r:
        raise KeyError("No such W-2")
    return _out(r[0])


def add(body: dict) -> dict:
    v = _clean(body)
    with db.connect() as c:
        wid = c.execute(f"INSERT INTO w2s ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values())).lastrowid
    return get(wid)


def update(wid: int, body: dict) -> dict:
    get(wid)
    v = _clean(body)
    with db.connect() as c:
        c.execute(f"UPDATE w2s SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), wid))
    return get(wid)


def remove(wid: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM w2s WHERE id=?", (wid,))


# ------------------------------------------------------------------ what it means
def year_totals(year: int) -> dict | None:
    """Every W-2 for a year added together (a job change means two)."""
    forms = [_out(r) for r in db.rows("SELECT * FROM w2s WHERE year=? ORDER BY id", (year,))]
    if not forms:
        return None
    t = {k: round(sum(f[k] or 0 for f in forms), 2) for k in BOXES}
    codes: dict = {}
    for f in forms:
        for b in f["box12"]:
            codes[b["code"]] = round(codes.get(b["code"], 0) + b["amount"], 2)
    st_w = sum(s["wages"] for f in forms for s in f["states"])
    st_t = sum(s["tax"] for f in forms for s in f["states"])
    loc_t = sum(s["local_tax"] for f in forms for s in f["states"])
    retirement = round(sum(v for c, v in codes.items() if c in RETIREMENT_CODES), 2)
    # Medicare wages leave out only pre-tax benefits (health, dental, FSA, transit), so they are
    # the closest box to gross pay. 401(k) deferrals are still in them.
    t.update({"year": year, "forms": forms, "employers": [f["employer"] or "Employer" for f in forms], "codes": codes,
              "state_wages": round(st_w, 2), "state_tax": round(st_t, 2), "local_tax": round(loc_t, 2),
              "state_rate": round(st_t / st_w * 100, 2) if st_w else None,
              "retirement": retirement, "health_cost": codes.get("DD", 0), "hsa": codes.get("W", 0)})
    t["withheld"] = round(t["federal_withheld"] + t["ss_withheld"] + t["medicare_withheld"] + st_t + loc_t, 2)
    return t


def latest_year() -> int | None:
    r = db.rows("SELECT MAX(year) y FROM w2s")
    return r[0]["y"] if r and r[0]["y"] else None


def pay_breakdown(t: dict, health_now_monthly: float) -> dict:
    """Where the year's pay went, from gross to what reached your bank."""
    pretax_health = round(health_now_monthly * 12, 2)
    gross = round(t["medicare_wages"] + pretax_health, 2)
    roth = sum(t["codes"].get(c, 0) for c in ("AA", "BB", "EE"))
    expected = round(gross - pretax_health - t["retirement"] - t["withheld"], 2)
    deposits = db.rows("""SELECT COALESCE(SUM(t.amount), 0) s, COUNT(*) n FROM transactions t JOIN accounts a ON a.id=t.account_id
                          WHERE t.category='Paycheck' AND t.business_id IS NULL AND t.amount > 0 AND substr(t.date,1,4)=?""", (str(t["year"]),))[0]
    found = round(deposits["s"] or 0, 2)
    first = db.rows("SELECT MIN(date) d FROM transactions")[0]["d"]
    partial = bool(first and first > f"{t['year']}-01-15")  # Steward's history starts partway through the year
    lines = [["Gross pay (box 5 plus your health premium)", gross],
             ["Health premium taken out before tax", -pretax_health],
             ["401(k) and other retirement you put in" + (" (Roth included)" if roth else ""), -t["retirement"]],
             ["Federal income tax withheld", -t["federal_withheld"]],
             ["Social Security", -t["ss_withheld"]], ["Medicare", -t["medicare_withheld"]]]
    if t["state_tax"]:
        lines.append(["State income tax", -t["state_tax"]])
    if t["local_tax"]:
        lines.append(["Local income tax", -t["local_tax"]])
    return {"gross": gross, "lines": lines, "expected_take_home": expected, "deposits": found, "paychecks": deposits["n"],
            "difference": round(expected - found, 2), "history_from": first if partial else None, "effective_federal": round(t["federal_withheld"] / t["wages"] * 100, 1) if t["wages"] else None}


def suggestions(year: int | None = None) -> dict | None:
    """What a year's W-2s would change in the Tax helper and the planner, current value next to new."""
    from . import independence, taxes
    year = year or latest_year()
    t = year_totals(year) if year else None
    if not t:
        return None
    tp, ip = taxes.get_profile(), independence.get_profile()
    health_now = ip["health_now_monthly"] or 0
    gross = round(t["medicare_wages"] + health_now * 12, 2)
    out = []
    out.append({"key": "tax_wages", "label": "Tax helper: W-2 wages", "from": tp["w2_wages"], "to": t["wages"], "how": "box 1"})
    if t["ss_wages"]:
        out.append({"key": "tax_ss_wages", "label": "Tax helper: Social Security wages", "from": tp.get("w2_ss_wages") or None, "to": t["ss_wages"],
                    "how": "box 3, sets how much Social Security tax your business still owes"})
    if t["state_rate"] is not None:
        out.append({"key": "tax_state_rate", "label": "Tax helper: state tax %", "from": tp["state_rate"], "to": t["state_rate"], "how": "box 17 ÷ box 16",
                    "unchecked": bool(tp["state_rate"])})
    out.append({"key": "ind_salary", "label": "Planner: salary", "from": ip["salary"], "to": gross,
                "how": f"box 5 plus your health premium of ${health_now:,.0f} a month" if health_now else "box 5"})
    if gross:
        pct = round(t["retirement"] / gross * 100, 1)
        out.append({"key": "ind_401k", "label": "Planner: you put in 401(k) %", "from": ip["employee_401k_pct"], "to": pct,
                    "how": "box 12 " + (", ".join(c for c in RETIREMENT_CODES if c in t["codes"]) or "D") + " ÷ gross pay"})
    if t["health_cost"]:
        emp = round(max(t["health_cost"] / 12 - health_now, 0), 2)
        out.append({"key": "ind_employer_health", "label": "Planner: employer pays toward health, per month", "from": ip["employer_health_monthly"], "to": emp,
                    "how": f"box 12 DD ÷ 12, less your ${health_now:,.0f} share"})
    return {"year": year, "items": out}


def apply(year: int, keys: list[str]) -> dict:
    from . import independence, taxes
    s = suggestions(year)
    if not s:
        raise ValueError("Add a W-2 for that year first")
    pick = {i["key"]: i["to"] for i in s["items"] if i["key"] in set(keys)}
    tax = {k2: pick[k1] for k1, k2 in (("tax_wages", "w2_wages"), ("tax_ss_wages", "w2_ss_wages"), ("tax_state_rate", "state_rate")) if k1 in pick}
    if "tax_wages" in pick and "tax_ss_wages" not in pick:
        tax["w2_ss_wages"] = 0  # don't keep an old year's box 3 with a new box 1
    if tax:
        taxes.set_profile(tax)
    ind = {k2: pick[k1] for k1, k2 in (("ind_salary", "salary"), ("ind_401k", "employee_401k_pct"), ("ind_employer_health", "employer_health_monthly")) if k1 in pick}
    if ind:
        independence.set_profile(ind)
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('w2_applied', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (json.dumps({"year": year, "keys": sorted(pick), "on": dt.date.today().isoformat()}),))
    return {"applied": sorted(pick)}


def applied() -> dict | None:
    r = db.rows("SELECT value FROM settings WHERE key='w2_applied'")
    return json.loads(r[0]["value"]) if r else None


def overview() -> dict:
    from . import independence
    years = [r["year"] for r in db.rows("SELECT DISTINCT year FROM w2s ORDER BY year DESC")]
    health_now = independence.get_profile()["health_now_monthly"] or 0
    out = []
    for y in years:
        t = year_totals(y)
        out.append({**t, "pay": pay_breakdown(t, health_now)})
    return {"years": out, "suggestions": suggestions(years[0]) if years else None, "applied": applied(),
            "ocr": receipts.ocr_available(), "codes": CODES, "states": sorted(STATES), "boxes": BOXES}
