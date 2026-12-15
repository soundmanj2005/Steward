"""Pulls accounts + transactions from Plaid and records daily balance snapshots."""
import datetime as dt

from . import assets, categorize, db, duplicates, investments, plaid, secure

LIABILITY_TYPES = {"credit", "loan"}


def signed_balance(acct_type: str, balance: float | None) -> float:
    b = balance or 0.0
    return -abs(b) if acct_type in LIABILITY_TYPES else b


def today() -> str:
    return dt.date.today().isoformat()


def link_item(public_token: str) -> dict:
    access_token, item_id = plaid.exchange(public_token)
    inst_id = plaid.item(access_token).get("institution_id")
    name = plaid.institution_name(access_token, inst_id)
    accts = plaid.accounts(access_token)
    with db.connect() as c:
        repeats = duplicates.match_new_item(c, item_id, inst_id, name, accts)
    if accts and len(repeats) == len(accts):
        # Every account is already in Steward: drop the new connection at Plaid so it isn't billed twice
        try:
            plaid.remove_item(access_token)
        except plaid.PlaidError as e:
            print(f"could not remove duplicate connection {item_id}: {e.code}")
        existing = {r["item_id"] for r in repeats.values()}
        status = db.rows(f"SELECT status FROM items WHERE id IN ({','.join('?' * len(existing))})", tuple(existing))
        return {"duplicate": True, "institution": name, "added": 0,
                "accounts": [f"{a['name']}" + (f" ••{a['mask']}" if a.get("mask") else "") for a in accts],
                "needs_reconnect": any(s["status"] != "ok" for s in status)}
    with db.connect() as c:
        c.execute("""INSERT OR REPLACE INTO items (id, institution, institution_id, access_token_enc, status)
                     VALUES (?,?,?,?, 'ok')""", (item_id, name, inst_id, secure.encrypt(access_token)))
        for aid, hit in repeats.items():
            a = next(x for x in accts if x["account_id"] == aid)
            c.execute("INSERT OR REPLACE INTO skipped_accounts (account_id, item_id, duplicate_of, name) VALUES (?,?,?,?)",
                      (aid, item_id, hit["id"], a["name"]))
    result = sync_item(item_id)
    with db.connect() as c:
        for a in c.execute("SELECT id FROM accounts WHERE item_id=?", (item_id,)).fetchall():
            backfill(c, a["id"])
    skipped = [f"{a['name']}" + (f" ••{a['mask']}" if a.get("mask") else "") for a in accts if a["account_id"] in repeats]
    return {"item_id": item_id, "institution": name, "skipped": skipped, **result}


def sync_item(item_id: str) -> dict:
    with db.connect() as c:
        item = c.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    if not item or item["is_demo"] or not item["access_token_enc"]:
        return {"added": 0, "modified": 0, "removed": 0}
    token = secure.decrypt(item["access_token_enc"])
    try:
        counts = {"added": 0, "modified": 0, "removed": 0}
        with db.connect() as c:
            skip = duplicates.skipped_ids(c, item_id)  # accounts that are already linked through another connection
            accts = [a for a in plaid.accounts(token) if a["account_id"] not in skip]
            for a in accts:
                c.execute("""INSERT INTO accounts (id, item_id, name, official_name, mask, type, subtype, balance, currency)
                             VALUES (?,?,?,?,?,?,?,?,?)
                             ON CONFLICT(id) DO UPDATE SET name=excluded.name, official_name=excluded.official_name,
                               mask=excluded.mask, type=excluded.type, subtype=excluded.subtype,
                               balance=excluded.balance, currency=excluded.currency""",
                          (a["account_id"], item_id, a["name"], a.get("official_name"), a.get("mask"), a["type"],
                           a.get("subtype"), a["balances"].get("current"), a["balances"].get("iso_currency_code") or "USD"))
            rules = categorize.load_rules(c)
            cursor = item["cursor"]
            for page in plaid.transactions_sync(token, cursor):
                for t in page["added"] + page["modified"]:
                    if t["account_id"] not in skip:
                        _upsert_tx(c, t, rules)
                counts["added"] += len(page["added"])
                counts["modified"] += len(page["modified"])
                for t in page["removed"]:
                    c.execute("DELETE FROM transactions WHERE id=?", (t["transaction_id"],))
                counts["removed"] += len(page["removed"])
                cursor = page["next_cursor"]
            if any(a["type"] == "investment" for a in accts):
                try:
                    h = plaid.holdings(token)
                    h["holdings"] = [x for x in h.get("holdings", []) if x["account_id"] not in skip]
                    investments.save_plaid_holdings(c, h)
                except plaid.PlaidError as e:
                    # Not every institution shares holdings, and older links may lack consent for it
                    print(f"holdings unavailable for {item['institution']}: {e.code}")
            c.execute("UPDATE items SET cursor=?, status='ok', last_synced=? WHERE id=?",
                      (cursor, dt.datetime.now().isoformat(timespec="seconds"), item_id))
            snapshot(c)
        return counts
    except plaid.PlaidError as e:
        with db.connect() as c:
            c.execute("UPDATE items SET status=? WHERE id=?", (e.code, item_id))
        raise


def _upsert_tx(c, t: dict, rules: list[dict]) -> None:
    pfc = (t.get("personal_finance_category") or {}).get("detailed")
    amount = -float(t["amount"])  # Plaid: positive = money out. We store positive = money in.
    merchant = t.get("merchant_name") or None
    existing = c.execute("SELECT category, category_source, business_id, business_source FROM transactions WHERE id=?",
                         (t["transaction_id"],)).fetchone()
    # When a pending charge posts, Plaid sends it as a new transaction and removes the pending
    # one. Carry over what you did to the pending one so it isn't lost.
    was = None
    if not existing and t.get("pending_transaction_id"):
        was = c.execute("SELECT * FROM transactions WHERE id=?", (t["pending_transaction_id"],)).fetchone()
        if was:
            existing = was
    if existing and existing["category_source"] in ("user", "transfer"):
        cat, src = existing["category"], existing["category_source"]
    else:
        cat, src = categorize.categorize(t["name"], merchant, amount, pfc, rules, t["account_id"])
    if existing and existing["business_source"] == "user":
        biz, bsrc = existing["business_id"], "user"
    else:
        biz = categorize.business_for(t["name"], merchant, amount, rules, t["account_id"])
        bsrc = "rule" if biz else None
    c.execute("""INSERT INTO transactions (id, account_id, date, name, merchant, amount, plaid_category, category, category_source, pending,
                                           business_id, business_source)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                 ON CONFLICT(id) DO UPDATE SET date=excluded.date, name=excluded.name, merchant=excluded.merchant,
                   amount=excluded.amount, plaid_category=excluded.plaid_category, category=excluded.category,
                   category_source=excluded.category_source, pending=excluded.pending,
                   business_id=excluded.business_id, business_source=excluded.business_source""",
              (t["transaction_id"], t["account_id"], t["date"], t["name"], merchant, amount, pfc, cat, src,
               int(bool(t.get("pending"))), biz, bsrc))
    if was:
        _carry_over(c, was, t["transaction_id"], amount)


# Tables that point at a transaction by its id
LINKED = (("receipts", "transaction_id"), ("fund_entries", "transaction_id"), ("bill_payments", "transaction_id"),
          ("transaction_splits", "transaction_id"), ("event_tx", "transaction_id"),
          ("transfer_pairs", "out_id"), ("transfer_pairs", "in_id"))


def _carry_over(c, old: dict, new_id: str, new_amount: float) -> None:
    """Moves notes, flags, splits, receipts and other links from a pending transaction to the
    posted one that replaces it. Splits move only when the amount didn't change (a tip added
    at posting would leave the pieces adding up wrong)."""
    c.execute("UPDATE transactions SET note=COALESCE(note, ?), flagged_at=COALESCE(flagged_at, ?) WHERE id=?",
              (old["note"], old["flagged_at"], new_id))
    have = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, col in LINKED:
        if table == "transaction_splits" and abs((old["amount"] or 0) - new_amount) > 0.005:
            continue
        if table in have:
            c.execute(f"UPDATE OR IGNORE {table} SET {col}=? WHERE {col}=?", (new_id, old["id"]))


def sync_all() -> dict:
    results = {}
    for item in db.rows("SELECT id, institution FROM items WHERE is_demo=0 AND access_token_enc IS NOT NULL"):
        try:
            results[item["institution"]] = sync_item(item["id"])
        except plaid.PlaidError as e:
            results[item["institution"]] = {"error": e.code}
    with db.connect() as c:
        snapshot(c)
    from . import alerts, ledger
    try:
        ledger.find_transfers()
    except Exception as e:  # matching transfers must never break a sync
        print("transfer matching failed:", e)
    try:
        alerts.check()
    except Exception as e:  # an alert problem must never break a sync
        print("alert check failed:", e)
    return results


def snapshot(c, date: str | None = None) -> None:
    """Records today's balance for every account (overwrites today's earlier snapshot)."""
    date = date or today()
    assets.refresh(c)
    for a in c.execute("SELECT id, type, balance FROM accounts").fetchall():
        c.execute("INSERT OR REPLACE INTO snapshots (date, account_id, balance) VALUES (?,?,?)",
                  (date, a["id"], signed_balance(a["type"], a["balance"])))


def backfill(c, account_id: str, days: int = 730) -> None:
    """Rebuilds past daily balances by walking transactions backwards from today's balance,
    so charts have history the moment an account is linked. Never overwrites a real snapshot.
    Investment accounts are held flat (market moves aren't in the transaction feed)."""
    a = c.execute("SELECT type, balance FROM accounts WHERE id=?", (account_id,)).fetchone()
    bal = signed_balance(a["type"], a["balance"])
    by_day: dict[str, float] = {}
    if a["type"] != "investment":
        for t in c.execute("SELECT date, SUM(amount) s FROM transactions WHERE account_id=? AND pending=0 GROUP BY date",
                           (account_id,)):
            by_day[t["date"]] = t["s"]
    first = c.execute("SELECT MIN(date) d FROM transactions WHERE account_id=?", (account_id,)).fetchone()["d"]
    start = max(dt.date.fromisoformat(first) if first else dt.date.today(), dt.date.today() - dt.timedelta(days=days))
    d = dt.date.today()
    while d >= start:
        c.execute("INSERT OR IGNORE INTO snapshots (date, account_id, balance) VALUES (?,?,?)",
                  (d.isoformat(), account_id, round(bal, 2)))
        bal -= by_day.get(d.isoformat(), 0.0)
        d -= dt.timedelta(days=1)


def remove_item(item_id: str) -> None:
    with db.connect() as c:
        item = c.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        if item and item["access_token_enc"]:
            try:
                plaid.remove_item(secure.decrypt(item["access_token_enc"]))
            except plaid.PlaidError:
                pass
        acct_ids = [r["id"] for r in c.execute("SELECT id FROM accounts WHERE item_id=?", (item_id,))]
        c.execute("INSERT INTO ledger_unlock VALUES (1)")  # unlinking removes closed months' transactions too
        for aid in acct_ids:
            c.execute("DELETE FROM snapshots WHERE account_id=?", (aid,))
            c.execute("DELETE FROM transactions WHERE account_id=?", (aid,))
        # accounts other connections skipped as repeats of these come back on their next sync
        for aid in acct_ids:
            for r in c.execute("SELECT DISTINCT item_id FROM skipped_accounts WHERE duplicate_of=?", (aid,)).fetchall():
                c.execute("UPDATE items SET cursor=NULL WHERE id=?", (r["item_id"],))  # re-pull its full history
            c.execute("DELETE FROM skipped_accounts WHERE duplicate_of=?", (aid,))
        c.execute("DELETE FROM skipped_accounts WHERE item_id=?", (item_id,))
        c.execute("DELETE FROM accounts WHERE item_id=?", (item_id,))
        c.execute("DELETE FROM items WHERE id=?", (item_id,))
        c.execute("DELETE FROM ledger_unlock")
