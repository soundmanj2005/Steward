"""Investment holdings: pulled from Plaid where the brokerage supports it, or entered by hand.

Plaid's Investments product returns each position (ticker, shares, price, value, cost
basis). For an account Plaid can't reach, add holdings yourself; their prices refresh
daily from Yahoo Finance's public quote feed, or you can type a price in.
"""
import datetime as dt

import httpx

from . import db

TYPE_LABELS = {
    "equity": "Stocks", "etf": "ETFs", "mutual fund": "Mutual funds", "fixed income": "Bonds",
    "cash": "Cash", "cryptocurrency": "Crypto", "derivative": "Options", "other": "Other",
}


# ------------------------------- Plaid sync --------------------------------
def save_plaid_holdings(c, data: dict) -> int:
    """Stores the response of /investments/holdings/get."""
    today = dt.date.today().isoformat()
    for s in data.get("securities", []):
        c.execute("""INSERT INTO securities (id, name, ticker, type, price, price_as_of) VALUES (?,?,?,?,?,?)
                     ON CONFLICT(id) DO UPDATE SET name=excluded.name, ticker=excluded.ticker, type=excluded.type,
                       price=excluded.price, price_as_of=excluded.price_as_of""",
                  (s["security_id"], s.get("name"), s.get("ticker_symbol"), s.get("type") or "other",
                   s.get("close_price"), s.get("close_price_as_of") or today))
    accounts = {h["account_id"] for h in data.get("holdings", [])}
    for aid in accounts:  # replace, so positions you sold disappear
        c.execute("DELETE FROM holdings WHERE account_id=?", (aid,))
    for h in data.get("holdings", []):
        c.execute("""INSERT OR REPLACE INTO holdings (account_id, security_id, quantity, price, value, cost_basis)
                     VALUES (?,?,?,?,?,?)""",
                  (h["account_id"], h["security_id"], h.get("quantity"), h.get("institution_price"),
                   h.get("institution_value"), h.get("cost_basis")))
    return len(data.get("holdings", []))


# ----------------------------- manual holdings -----------------------------
def add_manual_account(name: str) -> str:
    from .assets import MANUAL_ITEM, _ensure_item
    aid = f"manual-invest-{int(dt.datetime.now().timestamp() * 1000)}"
    with db.connect() as c:
        _ensure_item(c)
        c.execute("""INSERT INTO accounts (id, item_id, name, type, subtype, balance, manual, value_source)
                     VALUES (?,?,?, 'investment', 'brokerage', 0, 1, 'holdings')""", (aid, MANUAL_ITEM, name.strip()[:80]))
    return aid


def set_manual_holding(account_id: str, ticker: str, quantity: float, cost_basis: float | None = None,
                       price: float | None = None, name: str | None = None, sec_type: str | None = None) -> None:
    ticker = ticker.strip().upper()
    if not ticker:
        raise ValueError("Ticker is required")
    sid = f"manual:{ticker}"
    with db.connect() as c:
        acct = c.execute("SELECT manual, type FROM accounts WHERE id=?", (account_id,)).fetchone()
        if not acct or not acct["manual"] or acct["type"] != "investment":
            raise ValueError("Holdings can only be added to an investment account you created here")
        existing = c.execute("SELECT * FROM securities WHERE id=?", (sid,)).fetchone()
        if price is None and not existing:
            try:
                price = quote(ticker)
            except QuoteError:
                price = None
        if price is None and existing:
            price = existing["price"]
        if price is None:
            raise ValueError(f"Couldn't find a price for {ticker}. Enter the price per share yourself.")
        c.execute("""INSERT INTO securities (id, name, ticker, type, price, price_as_of) VALUES (?,?,?,?,?,?)
                     ON CONFLICT(id) DO UPDATE SET price=excluded.price, price_as_of=excluded.price_as_of,
                       name=COALESCE(excluded.name, securities.name), type=COALESCE(excluded.type, securities.type)""",
                  (sid, name or (existing["name"] if existing else ticker), ticker, sec_type or (existing["type"] if existing else _guess_type(ticker)),
                   float(price), dt.date.today().isoformat()))
        if quantity <= 0:
            c.execute("DELETE FROM holdings WHERE account_id=? AND security_id=?", (account_id, sid))
        else:
            c.execute("""INSERT OR REPLACE INTO holdings (account_id, security_id, quantity, price, value, cost_basis)
                         VALUES (?,?,?,?,?,?)""",
                      (account_id, sid, quantity, float(price), round(quantity * float(price), 2), cost_basis))
        roll_up(c)
        from .sync import snapshot
        snapshot(c)


def _guess_type(ticker: str) -> str:
    if ticker.endswith("-USD"):
        return "cryptocurrency"
    if len(ticker) == 5 and ticker.endswith("X"):
        return "mutual fund"
    return "equity"


def roll_up(c) -> None:
    """A hand-made investment account is worth the sum of its holdings."""
    for a in c.execute("SELECT id FROM accounts WHERE manual=1 AND type='investment'").fetchall():
        v = c.execute("SELECT COALESCE(SUM(value),0) v FROM holdings WHERE account_id=?", (a["id"],)).fetchone()["v"]
        c.execute("UPDATE accounts SET balance=? WHERE id=?", (round(v, 2), a["id"]))


class QuoteError(Exception):
    pass


def quote(ticker: str) -> float:
    """Latest price from Yahoo Finance's public chart endpoint. Crypto uses tickers like BTC-USD."""
    try:
        r = httpx.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
                      params={"range": "1d", "interval": "1d"},
                      headers={"User-Agent": "Mozilla/5.0 (Steward personal finance)"}, timeout=20)
        price = r.json()["chart"]["result"][0]["meta"]["regularMarketPrice"]
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise QuoteError(f"No quote for {ticker}")
    if not price:
        raise QuoteError(f"No quote for {ticker}")
    return float(price)


def refresh_manual_prices() -> dict:
    """Once a day: re-price every hand-entered holding."""
    updated, failed = 0, []
    for s in db.rows("SELECT id, ticker FROM securities WHERE id LIKE 'manual:%'"):
        try:
            p = quote(s["ticker"])
        except QuoteError:
            failed.append(s["ticker"])
            continue
        with db.connect() as c:
            c.execute("UPDATE securities SET price=?, price_as_of=? WHERE id=?", (p, dt.date.today().isoformat(), s["id"]))
            c.execute("UPDATE holdings SET price=?, value=ROUND(quantity*?, 2) WHERE security_id=?", (p, p, s["id"]))
        updated += 1
    with db.connect() as c:
        roll_up(c)
        from .sync import snapshot
        snapshot(c)
    return {"updated": updated, "failed": failed}


# --------------------------------- reports ---------------------------------
def summary(days: int = 365) -> dict:
    from .reports import daily_balances
    accts = db.rows("""SELECT a.id, a.name, a.subtype, a.balance, a.manual, i.institution FROM accounts a
                       JOIN items i ON i.id=a.item_id WHERE a.type='investment' AND a.hidden=0 ORDER BY a.balance DESC""")
    holdings = db.rows("""SELECT h.*, s.name, s.ticker, s.type, s.price_as_of, a.name account_name FROM holdings h
                          JOIN securities s ON s.id=h.security_id JOIN accounts a ON a.id=h.account_id
                          WHERE a.hidden=0 ORDER BY h.value DESC""")
    total = sum(a["balance"] or 0 for a in accts)
    held = sum(h["value"] or 0 for h in holdings)
    with_basis = [h for h in holdings if h["cost_basis"]]
    basis = sum(h["cost_basis"] for h in with_basis)
    basis_value = sum(h["value"] or 0 for h in with_basis)
    for h in holdings:
        h["gain"] = round((h["value"] or 0) - h["cost_basis"], 2) if h["cost_basis"] else None
        h["gain_pct"] = round(h["gain"] / h["cost_basis"] * 100, 1) if h["cost_basis"] else None
        h["weight"] = round((h["value"] or 0) / held * 100, 2) if held else 0
    by_type: dict[str, float] = {}
    for h in holdings:
        label = TYPE_LABELS.get(h["type"] or "other", "Other")
        by_type[label] = by_type.get(label, 0) + (h["value"] or 0)
    unexplained = total - held  # accounts with no holdings detail
    if unexplained > 1:
        by_type["Not broken down"] = unexplained
    dates, series = daily_balances(days)
    ids = {a["id"] for a in accts}
    history = [round(sum(series[aid][i] or 0 for aid in ids if aid in series), 2) for i in range(len(dates))]
    first = next((v for v in history if v), None)
    return {
        "total": round(total, 2),
        "change": round(history[-1] - first, 2) if first is not None and history else None,
        "change_pct": round((history[-1] - first) / first * 100, 2) if first else None,
        "cost_basis": round(basis, 2) if with_basis else None,
        "unrealized_gain": round(basis_value - basis, 2) if with_basis else None,
        "unrealized_pct": round((basis_value - basis) / basis * 100, 2) if basis else None,
        "accounts": accts,
        "holdings": holdings,
        "by_type": sorted(({"type": k, "value": round(v, 2), "percent": round(v / total * 100, 1) if total else 0}
                           for k, v in by_type.items()), key=lambda r: -r["value"]),
        "history": {"dates": dates, "values": history},
    }


def positions(group: str = "account") -> dict:
    """Stable, documented shape for other apps (see README: Connecting other apps)."""
    rows = db.rows("""SELECT h.quantity, h.price, h.value, h.cost_basis, s.ticker, s.name, s.type, s.price_as_of,
                             a.id account_id, a.name account, i.institution
                      FROM holdings h JOIN securities s ON s.id=h.security_id
                      JOIN accounts a ON a.id=h.account_id JOIN items i ON i.id=a.item_id
                      WHERE a.hidden=0""")
    if group == "ticker":
        merged: dict[str, dict] = {}
        for r in rows:
            key = r["ticker"] or r["name"]
            m = merged.setdefault(key, {**r, "quantity": 0.0, "value": 0.0, "cost_basis": 0.0, "accounts": [],
                                        "_basis_known": True})
            m["quantity"] += r["quantity"] or 0
            m["value"] += r["value"] or 0
            if r["cost_basis"] is None:
                m["_basis_known"] = False
            else:
                m["cost_basis"] += r["cost_basis"]
            m["accounts"].append(r["account"])
        rows = []
        for m in merged.values():
            if not m.pop("_basis_known"):
                m["cost_basis"] = None
            m["account"] = ", ".join(m.pop("accounts"))
            m.pop("account_id", None)
            m["institution"] = None
            rows.append(m)
    total = sum(r["value"] or 0 for r in rows)
    for r in rows:
        r["value"] = round(r["value"] or 0, 2)
        r["quantity"] = round(r["quantity"] or 0, 6)
        r["gain"] = round(r["value"] - r["cost_basis"], 2) if r["cost_basis"] else None
        r["gain_pct"] = round(r["gain"] / r["cost_basis"] * 100, 2) if r["cost_basis"] else None
        r["weight"] = round(r["value"] / total * 100, 2) if total else 0
    rows.sort(key=lambda r: -r["value"])
    return {"as_of": dt.datetime.now().isoformat(timespec="seconds"), "group": group,
            "total_value": round(total, 2), "positions": rows}
