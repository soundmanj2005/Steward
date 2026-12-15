import os
import sqlite3
from contextlib import contextmanager

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,              -- Plaid item_id (or demo id)
    institution TEXT,
    access_token_enc TEXT,            -- Fernet-encrypted; NULL for demo
    cursor TEXT,                      -- transactions/sync cursor
    status TEXT DEFAULT 'ok',
    last_synced TEXT,
    is_demo INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    item_id TEXT REFERENCES items(id) ON DELETE CASCADE,
    name TEXT,
    official_name TEXT,
    mask TEXT,
    type TEXT,                        -- depository | credit | loan | investment | property | other
    subtype TEXT,
    balance REAL,                     -- current balance as reported (positive = owed for credit/loan)
    currency TEXT DEFAULT 'USD',
    hidden INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS transactions (
    id TEXT PRIMARY KEY,
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    date TEXT,
    name TEXT,
    merchant TEXT,
    amount REAL,                      -- signed: + money in, - money out
    plaid_category TEXT,              -- Plaid personal_finance_category.detailed
    category TEXT,                    -- our category
    category_source TEXT,             -- user | rule | keyword | plaid | default
    pending INTEGER DEFAULT 0,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_tx_date ON transactions(date);
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT,                     -- see RULES_V2 below for the columns added later
    match_type TEXT DEFAULT 'contains',
    account_id TEXT,
    direction TEXT DEFAULT 'any',
    amount_min REAL,
    amount_max REAL,
    category TEXT,
    business_id INTEGER,
    priority INTEGER DEFAULT 0,
    enabled INTEGER DEFAULT 1,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS budgets (
    category TEXT PRIMARY KEY,
    amount REAL                       -- per month
);
CREATE TABLE IF NOT EXISTS securities (
    id TEXT PRIMARY KEY,              -- Plaid security_id, or "manual:<TICKER>"
    name TEXT,
    ticker TEXT,
    type TEXT,                        -- equity | etf | mutual fund | fixed income | cash | cryptocurrency | derivative | other
    price REAL,
    price_as_of TEXT
);
CREATE TABLE IF NOT EXISTS holdings (
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    security_id TEXT REFERENCES securities(id),
    quantity REAL,
    price REAL,
    value REAL,
    cost_basis REAL,                  -- total paid, when known
    PRIMARY KEY (account_id, security_id)
);
CREATE TABLE IF NOT EXISTS snapshots (
    date TEXT,
    account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
    balance REAL,                     -- signed: assets +, liabilities -
    PRIMARY KEY (date, account_id)
);
"""


# Columns added after the first release; init() adds any that an older database lacks.
ACCOUNT_COLUMNS = {
    "manual": "INTEGER DEFAULT 0",       # 1 = entered by hand (house, car, ...)
    "base_value": "REAL",                # last value you entered or that was looked up
    "value_date": "TEXT",                # the date base_value applies to
    "annual_change": "REAL DEFAULT 0",   # % per year, e.g. 3 for a house, -15 for a car
    "acquired": "TEXT",                  # owned since; history starts here
    "address": "TEXT",                   # homes only, for the automatic estimate
    "value_source": "TEXT",              # manual | rentcast
}


TRANSACTION_COLUMNS = {
    "business_id": "INTEGER",            # which of your businesses this belongs to; NULL = personal
    "business_source": "TEXT",           # user | rule
    "import_batch": "INTEGER",           # the statement import it came from (imports.py), so it can be undone
    "cleared": "INTEGER DEFAULT 0",      # 1 = you ticked it off against a statement (ledger.py)
    "reconciled_in": "INTEGER",          # the finished reconciliation that covered it
    "flagged_at": "TEXT",                # set when you flag it to look at later; NULL = not flagged
}

# Rules grew conditions and actions. Older databases had pattern UNIQUE; the table is rebuilt once.
RULES_V2 = """
CREATE TABLE rules_v2 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT,                     -- text to look for (case-insensitive); empty = any
    match_type TEXT DEFAULT 'contains', -- contains | starts | exact | regex
    account_id TEXT,                  -- only this account (optional)
    direction TEXT DEFAULT 'any',     -- any | in | out
    amount_min REAL,                  -- dollar size, ignoring sign (optional)
    amount_max REAL,
    category TEXT,                    -- action: set this category (optional)
    business_id INTEGER,              -- action: tag to this business (optional)
    priority INTEGER DEFAULT 0,       -- higher runs first
    enabled INTEGER DEFAULT 1,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

# One row per spending line: a transaction, or each piece of a split transaction.
# Reports that add up categories read this view, so a split Costco run lands in
# Groceries and Household at the same time.
TX_LINES_VIEW = """
DROP VIEW IF EXISTS tx_lines;
CREATE VIEW tx_lines AS
SELECT t.id tx_id, t.id id, t.account_id, t.date, t.name, t.merchant, t.pending, t.note,
       t.amount, t.category, t.business_id, 0 is_split
  FROM transactions t
 WHERE NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id = t.id)
UNION ALL
SELECT t.id, t.id || ':' || s.id, t.account_id, t.date, t.name, t.merchant, t.pending, COALESCE(s.note, t.note),
       s.amount, s.category, s.business_id, 1
  FROM transaction_splits s JOIN transactions t ON t.id = s.transaction_id;
"""


def _migrate_rules(c) -> None:
    cols = {r["name"] for r in c.execute("PRAGMA table_info(rules)")}
    if "match_type" in cols:
        return
    c.executescript(RULES_V2)
    c.execute("INSERT INTO rules_v2 (id, pattern, category) SELECT id, pattern, category FROM rules")
    c.executescript("DROP TABLE rules; ALTER TABLE rules_v2 RENAME TO rules;")


def init() -> None:
    with connect() as c:
        c.executescript(SCHEMA)
        _migrate_rules(c)
        from . import (alerts, assistant, bills, business, categories, credit, debts, digest, documents, duplicates, events, forecast, funds, goals, imports, mileage, receipts,
                       settings, splits, subscriptions, taxes, users, w2)
        for m in (bills, receipts, settings, goals, subscriptions, alerts, business, splits, forecast, taxes, debts, credit, users,
                  mileage, documents, imports, digest, assistant, duplicates, categories, events, funds, w2):
            m.init(c)
        for table, columns in (("accounts", ACCOUNT_COLUMNS), ("transactions", TRANSACTION_COLUMNS)):
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, decl in columns.items():
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        from . import ledger  # after the columns above: its triggers read them
        ledger.init(c)
        c.executescript(TX_LINES_VIEW)
        settings.migrate(c)
    os.chmod(DB_PATH, 0o600)


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def rows(sql: str, params=()) -> list[dict]:
    with connect() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
