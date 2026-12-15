"""Stops the same bank account being linked twice, and merges duplicates that already exist.

Plaid gives every new connection (item) brand-new account and transaction IDs, so the only way
to spot a repeat is to compare what the account *is*: the institution plus the account's type,
subtype and last 4 digits (or its name when the bank shares no digits).
"""
import datetime as dt
import re

from . import db, plaid, secure

SCHEMA = """
CREATE TABLE IF NOT EXISTS skipped_accounts (
    account_id TEXT PRIMARY KEY,      -- Plaid account_id that sync must ignore
    item_id TEXT,                     -- the connection it arrived on
    duplicate_of TEXT,                -- the Steward account that already holds this account
    name TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def init(c) -> None:
    c.executescript(SCHEMA)
    have = {r["name"] for r in c.execute("PRAGMA table_info(items)")}
    if "institution_id" not in have:
        c.execute("ALTER TABLE items ADD COLUMN institution_id TEXT")


def skipped_ids(c, item_id: str) -> set[str]:
    return {r["account_id"] for r in c.execute("SELECT account_id FROM skipped_accounts WHERE item_id=?", (item_id,))}


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def fingerprint(institution: str, a: dict) -> tuple:
    """`a` is a Plaid account or an accounts row (both have name/mask/type/subtype)."""
    ident = ("mask", a["mask"]) if a.get("mask") else ("name", _norm(a.get("name")))
    return (institution, a.get("type"), a.get("subtype"), *ident)


def _inst_key(item: dict) -> str:
    return item.get("institution_id") or "name:" + _norm(item.get("institution"))


def _fill_institution_ids(c) -> None:
    """Older links didn't store Plaid's institution_id. Look it up once per item."""
    for it in c.execute("""SELECT id, access_token_enc FROM items WHERE is_demo=0 AND access_token_enc IS NOT NULL
                            AND institution_id IS NULL""").fetchall():
        try:
            inst = plaid.item(secure.decrypt(it["access_token_enc"])).get("institution_id")
        except plaid.PlaidError:
            continue
        if inst:
            c.execute("UPDATE items SET institution_id=? WHERE id=?", (inst, it["id"]))


def linked_accounts(c, exclude_item: str | None = None) -> dict[tuple, dict]:
    """Fingerprint -> the existing account, for every Plaid account already in Steward."""
    out: dict[tuple, dict] = {}
    for r in c.execute("""SELECT a.id, a.name, a.mask, a.type, a.subtype, a.item_id, i.institution, i.institution_id
                            FROM accounts a JOIN items i ON i.id=a.item_id
                           WHERE i.is_demo=0 AND a.manual=0 AND i.access_token_enc IS NOT NULL AND a.item_id IS NOT ?
                           ORDER BY i.rowid, a.rowid""", (exclude_item,)).fetchall():
        r = dict(r)
        out.setdefault(fingerprint(_inst_key(r), r), r)
        # also match on the institution name, for items whose institution_id isn't known
        out.setdefault(fingerprint("name:" + _norm(r["institution"]), r), r)
    return out


def match_new_item(c, item_id: str, institution_id: str | None, institution: str, accts: list[dict]) -> dict[str, dict]:
    """Plaid account_id -> the existing Steward account it repeats, for a connection just made."""
    _fill_institution_ids(c)
    known = linked_accounts(c, exclude_item=item_id)
    keys = [k for k in (institution_id, "name:" + _norm(institution)) if k]
    found = {}
    for a in accts:
        for k in keys:
            hit = known.get(fingerprint(k, a))
            if hit:
                found[a["account_id"]] = hit
                break
    return found


# ----------------------------- cleaning up existing duplicates -----------------------------
def find() -> list[dict]:
    """Groups of accounts that are the same real account linked more than once.
    The first account in each group (from the oldest connection) is the one that's kept."""
    with db.connect() as c:
        _fill_institution_ids(c)
        rows = [dict(r) for r in c.execute(
            """SELECT a.id, a.name, a.mask, a.type, a.subtype, a.balance, a.item_id, i.institution, i.institution_id,
                      (SELECT COUNT(*) FROM transactions t WHERE t.account_id=a.id) tx_count
                 FROM accounts a JOIN items i ON i.id=a.item_id
                WHERE i.is_demo=0 AND a.manual=0 AND i.access_token_enc IS NOT NULL
                ORDER BY i.rowid, a.rowid""").fetchall()]
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault(fingerprint(_inst_key(r), r), []).append(r)
    out = []
    for g in groups.values():
        if len({a["item_id"] for a in g}) < 2:
            continue
        keep, dups = g[0], [a for a in g[1:] if a["item_id"] != g[0]["item_id"]]
        out.append({"keep": keep, "duplicates": dups})
    return out


def _tx_match(keep_by_amount: dict[float, list[dict]], t: dict) -> dict | None:
    """The kept account's copy of transaction `t`: same amount, within 3 days, closest date first."""
    d = dt.date.fromisoformat(t["date"])
    best, gap = None, 99
    for k in keep_by_amount.get(round(t["amount"], 2), []):
        if k["_used"]:
            continue
        g = abs((dt.date.fromisoformat(k["date"]) - d).days)
        if g <= 3 and (g < gap or (g == gap and _norm(k["name"]) == _norm(t["name"]))):
            best, gap = k, g
    return best


def _columns(c, column: str) -> list[str]:
    tables = [r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return [t for t in tables if column in {r["name"] for r in c.execute(f"PRAGMA table_info({t})")}]


def merge_account(c, keep_id: str, dup_id: str) -> dict:
    """Folds `dup_id` into `keep_id`. Transactions both accounts have are kept once (your edits on
    either copy survive); transactions only the duplicate has move over; then the duplicate goes."""
    from .ledger import unlocked
    with unlocked(c):  # one account's history, closed months included, becomes the other's
        return _merge_account(c, keep_id, dup_id)


def _merge_account(c, keep_id: str, dup_id: str) -> dict:
    keep_by_amount: dict[float, list[dict]] = {}
    for r in c.execute("SELECT * FROM transactions WHERE account_id=?", (keep_id,)):
        keep_by_amount.setdefault(round(r["amount"], 2), []).append(dict(r, _used=False))
    dup_txs = [dict(r) for r in c.execute("SELECT * FROM transactions WHERE account_id=? ORDER BY date", (dup_id,))]
    tx_ref_tables = [t for t in _columns(c, "transaction_id") if t != "transaction_splits"]
    moved = merged = dropped = 0
    for t in dup_txs:
        k = _tx_match(keep_by_amount, t)
        if k is None:
            if t["pending"]:  # the kept connection will deliver it once it posts
                c.execute("DELETE FROM transactions WHERE id=?", (t["id"],))
                dropped += 1
            else:
                c.execute("UPDATE transactions SET account_id=? WHERE id=?", (keep_id, t["id"]))
                moved += 1
            continue
        k["_used"] = True
        # carry over anything you changed by hand on the duplicate copy
        if t["category_source"] == "user" and k["category_source"] != "user":
            c.execute("UPDATE transactions SET category=?, category_source='user' WHERE id=?", (t["category"], k["id"]))
        if t["business_source"] == "user" and k["business_source"] != "user":
            c.execute("UPDATE transactions SET business_id=?, business_source='user' WHERE id=?", (t["business_id"], k["id"]))
        if t["note"] and not k["note"]:
            c.execute("UPDATE transactions SET note=? WHERE id=?", (t["note"], k["id"]))
        if not c.execute("SELECT 1 FROM transaction_splits WHERE transaction_id=?", (k["id"],)).fetchone():
            c.execute("UPDATE transaction_splits SET transaction_id=? WHERE transaction_id=?", (k["id"], t["id"]))
        for table in tx_ref_tables:  # receipts, bill payments, ...
            c.execute(f"UPDATE {table} SET transaction_id=? WHERE transaction_id=?", (k["id"], t["id"]))
        c.execute("DELETE FROM transactions WHERE id=?", (t["id"],))
        merged += 1

    # point bills, goals, rules, imports and anything else at the kept account
    if c.execute("SELECT 1 FROM debt_terms WHERE account_id=?", (keep_id,)).fetchone():
        c.execute("DELETE FROM debt_terms WHERE account_id=?", (dup_id,))
    for table in _columns(c, "account_id"):
        if table in ("transactions", "snapshots", "holdings", "skipped_accounts"):
            continue
        c.execute(f"UPDATE OR IGNORE {table} SET account_id=? WHERE account_id=?", (keep_id, dup_id))
        c.execute(f"DELETE FROM {table} WHERE account_id=?", (dup_id,))
    if c.execute("SELECT hidden FROM accounts WHERE id=?", (dup_id,)).fetchone()["hidden"] == 0:
        c.execute("UPDATE accounts SET hidden=0 WHERE id=?", (keep_id,))
    c.execute("UPDATE skipped_accounts SET duplicate_of=? WHERE duplicate_of=?", (keep_id, dup_id))
    c.execute("DELETE FROM snapshots WHERE account_id=?", (dup_id,))
    c.execute("DELETE FROM holdings WHERE account_id=?", (dup_id,))
    item_id = c.execute("SELECT item_id FROM accounts WHERE id=?", (dup_id,)).fetchone()["item_id"]
    name = c.execute("SELECT name FROM accounts WHERE id=?", (dup_id,)).fetchone()["name"]
    c.execute("DELETE FROM accounts WHERE id=?", (dup_id,))
    # the connection may still carry other accounts; make sure its next sync doesn't re-add this one
    c.execute("INSERT OR REPLACE INTO skipped_accounts (account_id, item_id, duplicate_of, name) VALUES (?,?,?,?)",
              (dup_id, item_id, keep_id, name))
    return {"merged": merged, "moved": moved, "dropped_pending": dropped, "item_id": item_id}


def merge_all() -> dict:
    from . import sync
    groups = find()
    if not groups:
        return {"accounts": 0, "connections_removed": 0, "merged": 0, "moved": 0}
    # bring the kept connections up to date first, so the newest transactions match instead of moving
    for item_id in {g["keep"]["item_id"] for g in groups}:
        try:
            sync.sync_item(item_id)
        except plaid.PlaidError as e:
            print(f"sync before merge failed for {item_id}: {e.code}")
    totals = {"accounts": 0, "connections_removed": 0, "merged": 0, "moved": 0}
    touched_items, kept = set(), set()
    with db.connect() as c:
        for g in groups:
            for d in g["duplicates"]:
                r = merge_account(c, g["keep"]["id"], d["id"])
                totals["accounts"] += 1
                totals["merged"] += r["merged"]
                totals["moved"] += r["moved"]
                touched_items.add(r["item_id"])
            kept.add(g["keep"]["id"])
        for aid in kept:
            sync.backfill(c, aid)
    # a connection with nothing left in it only costs money: remove it at Plaid too
    for item_id in touched_items:
        if not db.rows("SELECT 1 FROM accounts WHERE item_id=?", (item_id,)):
            sync.remove_item(item_id)
            totals["connections_removed"] += 1
    return totals
