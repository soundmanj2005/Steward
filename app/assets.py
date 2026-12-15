"""Things you own (or owe) that no bank reports: your house, your car, a boat, a private loan.

Each one stores the last value you entered (or that was looked up) and an optional
yearly change, so a car loses value and a house gains it between updates without you
touching it. Homes with an address can refresh their value from RentCast once a month.
"""
import datetime as dt

import httpx

from . import config, db

MANUAL_ITEM = "manual"
KINDS = {
    # kind: (account type, subtype, default yearly % change)
    "home": ("property", "real estate", 3.0),
    "vehicle": ("property", "vehicle", -15.0),
    "other": ("property", "other", 0.0),
    "debt": ("loan", "manual", 0.0),
}
REFRESH_DAYS = 30


def _today() -> dt.date:
    return dt.date.today()


def value_on(acct, day: dt.date) -> float:
    """The asset's value on a given day, compounding its yearly change from the last known value."""
    base = acct["base_value"] or 0.0
    rate = (acct["annual_change"] or 0.0) / 100
    since = dt.date.fromisoformat(acct["value_date"]) if acct["value_date"] else day
    years = (day - since).days / 365.25
    return round(base * (1 + rate) ** years, 2) if rate else base


def _ensure_item(c) -> None:
    c.execute("INSERT OR IGNORE INTO items (id, institution, status) VALUES (?, 'Added by you', 'ok')", (MANUAL_ITEM,))


def add(kind: str, name: str, value: float, acquired: str | None = None,
        annual_change: float | None = None, address: str | None = None) -> str:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    typ, subtype, default_rate = KINDS[kind]
    rate = default_rate if annual_change is None else float(annual_change)
    today = _today()
    acq = dt.date.fromisoformat(acquired) if acquired else None
    if acq and acq > today:
        raise ValueError("Owned-since date is in the future")
    aid = f"manual-{kind}-{int(dt.datetime.now().timestamp() * 1000)}"
    with db.connect() as c:
        _ensure_item(c)
        c.execute("""INSERT INTO accounts (id, item_id, name, type, subtype, balance, manual, base_value, value_date,
                                           annual_change, acquired, address, value_source)
                     VALUES (?,?,?,?,?,?,1,?,?,?,?,?, 'manual')""",
                  (aid, MANUAL_ITEM, name.strip()[:80], typ, subtype, float(value), float(value), today.isoformat(),
                   rate, acq.isoformat() if acq else None, (address or "").strip() or None))
        _backfill(c, aid)
    return aid


def _backfill(c, aid: str) -> None:
    """History for a newly added asset: from the owned-since date (or as far back as the
    rest of your history goes), valued by running its yearly change backwards."""
    from .sync import signed_balance
    a = c.execute("SELECT * FROM accounts WHERE id=?", (aid,)).fetchone()
    today = _today()
    if a["acquired"]:
        start = dt.date.fromisoformat(a["acquired"])
    else:
        first = c.execute("SELECT MIN(date) d FROM snapshots").fetchone()["d"]
        start = dt.date.fromisoformat(first) if first else today
    start = max(start, today - dt.timedelta(days=1825))
    c.execute("DELETE FROM snapshots WHERE account_id=?", (aid,))
    d = start
    while d <= today:
        c.execute("INSERT INTO snapshots (date, account_id, balance) VALUES (?,?,?)",
                  (d.isoformat(), aid, signed_balance(a["type"], value_on(a, d))))
        d += dt.timedelta(days=1)


def update(aid: str, body: dict) -> None:
    from .sync import snapshot
    with db.connect() as c:
        a = c.execute("SELECT * FROM accounts WHERE id=? AND manual=1", (aid,)).fetchone()
        if not a:
            raise KeyError(aid)
        if body.get("name"):
            c.execute("UPDATE accounts SET name=? WHERE id=?", (str(body["name"]).strip()[:80], aid))
        if "address" in body:
            c.execute("UPDATE accounts SET address=? WHERE id=?", ((body["address"] or "").strip() or None, aid))
        if body.get("annual_change") is not None:
            # Re-anchor at today's value so changing the rate doesn't rewrite the past.
            c.execute("UPDATE accounts SET base_value=?, value_date=?, annual_change=? WHERE id=?",
                      (value_on(a, _today()), _today().isoformat(), float(body["annual_change"]), aid))
        if body.get("value") is not None:
            _set_value(c, aid, float(body["value"]), "manual")
        if "acquired" in body:
            c.execute("UPDATE accounts SET acquired=? WHERE id=?", (body["acquired"] or None, aid))
            _backfill(c, aid)
        snapshot(c)


def _set_value(c, aid: str, value: float, source: str) -> None:
    c.execute("UPDATE accounts SET base_value=?, value_date=?, balance=?, value_source=? WHERE id=?",
              (value, _today().isoformat(), value, source, aid))


def refresh(c) -> None:
    """Rolls every hand-entered asset forward to today's value. Called before each snapshot."""
    today = _today()
    for a in c.execute("SELECT * FROM accounts WHERE manual=1 AND type != 'investment'").fetchall():
        c.execute("UPDATE accounts SET balance=? WHERE id=?", (value_on(a, today), a["id"]))


def remove(aid: str) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM snapshots WHERE account_id=?", (aid,))
        c.execute("DELETE FROM accounts WHERE id=? AND manual=1", (aid,))


# ---------------------------- home value lookups ----------------------------
class EstimateError(Exception):
    pass


def rentcast_estimate(address: str) -> dict:
    """Automated value estimate for an address. Docs: https://developers.rentcast.io/reference/value-estimate"""
    if not config.RENTCAST_API_KEY:
        raise EstimateError("Add RENTCAST_API_KEY to .env to look up home values automatically.")
    r = httpx.get("https://api.rentcast.io/v1/avm/value", params={"address": address},
                  headers={"X-Api-Key": config.RENTCAST_API_KEY, "Accept": "application/json"}, timeout=30)
    if r.status_code != 200:
        try:
            msg = r.json().get("message") or r.text
        except ValueError:
            msg = r.text
        raise EstimateError(f"RentCast said: {msg[:200]} ({r.status_code})")
    d = r.json()
    if not d.get("price"):
        raise EstimateError("RentCast had no estimate for that address. Check the spelling, or enter the value yourself.")
    return {"price": d["price"], "low": d.get("priceRangeLow"), "high": d.get("priceRangeHigh")}


def estimate_home(aid: str) -> dict:
    from .sync import snapshot
    with db.connect() as c:
        a = c.execute("SELECT * FROM accounts WHERE id=? AND manual=1", (aid,)).fetchone()
    if not a or not a["address"]:
        raise EstimateError("This asset has no address to look up.")
    est = rentcast_estimate(a["address"])
    with db.connect() as c:
        _set_value(c, aid, float(est["price"]), "rentcast")
        snapshot(c)
    return est


def refresh_home_estimates() -> None:
    """Monthly: re-estimate every home that has an address and was last valued by RentCast
    (a value you typed yourself is left alone)."""
    if not config.RENTCAST_API_KEY:
        return
    cutoff = (_today() - dt.timedelta(days=REFRESH_DAYS)).isoformat()
    for a in db.rows("""SELECT id FROM accounts WHERE manual=1 AND subtype='real estate' AND address IS NOT NULL
                        AND value_source='rentcast' AND value_date <= ?""", (cutoff,)):
        try:
            estimate_home(a["id"])
        except (EstimateError, httpx.HTTPError) as e:
            print("home estimate failed:", e)
