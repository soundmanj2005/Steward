"""Split transactions: one purchase spread across several categories (and businesses).

A $180 Costco run can be $120 Groceries, $40 Household and $20 Office Supplies for your side business.
The pieces must add up to the whole transaction. Reports read the tx_lines view (db.py),
which shows the pieces in place of a split transaction, so budgets, spending and the
business P&L all see each piece in its own category.
"""
from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS transaction_splits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    amount REAL NOT NULL,            -- signed like the transaction
    business_id INTEGER,             -- NULL = personal
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_splits_tx ON transaction_splits(transaction_id);
"""
MAX_PIECES = 12


def init(c) -> None:
    c.executescript(SCHEMA)


def for_transactions(ids: list[str]) -> dict[str, list[dict]]:
    if not ids:
        return {}
    out: dict[str, list[dict]] = {}
    marks = ",".join("?" * len(ids))
    for s in db.rows(f"""SELECT s.*, b.name business FROM transaction_splits s LEFT JOIN businesses b ON b.id=s.business_id
                         WHERE s.transaction_id IN ({marks}) ORDER BY s.id""", ids):
        out.setdefault(s["transaction_id"], []).append(s)
    return out


def save(tx_id: str, pieces: list[dict]) -> list[dict]:
    """Replaces a transaction's split. Amounts may be typed positive; they take the
    transaction's sign. An empty list removes the split."""
    t = db.rows("SELECT id, amount FROM transactions WHERE id=?", (tx_id,))
    if not t:
        raise KeyError(tx_id)
    total = t[0]["amount"]
    sign = -1 if total < 0 else 1
    rows = []
    for p in pieces or []:
        cat = str(p.get("category") or "").strip()[:60]
        try:
            amt = round(abs(float(str(p.get("amount", "")).replace("$", "").replace(",", ""))), 2)
        except ValueError:
            raise ValueError("Each piece needs an amount")
        if not amt:
            continue
        if not cat:
            raise ValueError("Each piece needs a category")
        biz = p.get("business_id")
        rows.append((tx_id, cat, sign * amt, int(biz) if biz not in (None, "", 0, "0") else None,
                     str(p.get("note") or "").strip()[:200] or None))
    if len(rows) == 1:
        raise ValueError("A split needs at least two pieces. To change the category, pick it on the transaction instead.")
    if len(rows) > MAX_PIECES:
        raise ValueError(f"Up to {MAX_PIECES} pieces")
    if rows and abs(sum(r[2] for r in rows) - total) > 0.009:
        diff = abs(total) - abs(sum(r[2] for r in rows))
        raise ValueError(f"The pieces must add up to ${abs(total):,.2f}. "
                         + (f"${diff:,.2f} is left to assign." if diff > 0 else f"They are ${-diff:,.2f} over."))
    with db.connect() as c:
        c.execute("DELETE FROM transaction_splits WHERE transaction_id=?", (tx_id,))
        c.executemany("INSERT INTO transaction_splits (transaction_id, category, amount, business_id, note) VALUES (?,?,?,?,?)", rows)
    return for_transactions([tx_id]).get(tx_id, [])
