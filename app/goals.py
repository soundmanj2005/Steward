"""Savings goals: a target amount, an optional date, and progress from either a linked
account's balance or deposits you record by hand."""
import datetime as dt

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    target REAL NOT NULL,
    target_date TEXT,
    account_id TEXT,             -- progress = this account's balance; empty = deposits below
    notes TEXT,
    created TEXT DEFAULT (date('now')),
    reached TEXT                 -- date it was first reached
);
CREATE TABLE IF NOT EXISTS goal_deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    amount REAL NOT NULL,
    note TEXT
);
"""
PACE_DAYS = 90


def init(c) -> None:
    c.executescript(SCHEMA)


def _months_between(a: dt.date, b: dt.date) -> float:
    return max((b - a).days / 30.44, 0)


def _balance_on(account_id: str, day: dt.date) -> float | None:
    r = db.rows("SELECT balance FROM snapshots WHERE account_id=? AND date<=? ORDER BY date DESC LIMIT 1",
                (account_id, day.isoformat()))
    return r[0]["balance"] if r else None


def status(g: dict, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    if g["account_id"]:
        acct = db.rows("SELECT name, type, balance FROM accounts WHERE id=?", (g["account_id"],))
        if acct:
            from .sync import signed_balance
            current = signed_balance(acct[0]["type"], acct[0]["balance"])
            before = _balance_on(g["account_id"], today - dt.timedelta(days=PACE_DAYS))
            pace = (current - before) / (PACE_DAYS / 30.44) if before is not None else None
            source = acct[0]["name"]
        else:
            current, pace, source = 0.0, None, "account removed"
        deposits = []
    else:
        deposits = db.rows("SELECT id, date, amount, note FROM goal_deposits WHERE goal_id=? ORDER BY date DESC, id DESC", (g["id"],))
        current = sum(d["amount"] for d in deposits)
        recent = sum(d["amount"] for d in deposits if d["date"] >= (today - dt.timedelta(days=PACE_DAYS)).isoformat())
        pace = recent / (PACE_DAYS / 30.44) if deposits else None
        source = "deposits you record"
    current = round(current, 2)
    remaining = round(max(g["target"] - current, 0), 2)
    pct = round(min(current / g["target"] * 100, 100), 1) if g["target"] else 0
    need = months_left = eta = None
    if g["target_date"]:
        months_left = round(_months_between(today, dt.date.fromisoformat(g["target_date"])), 1)
        need = round(remaining / months_left, 2) if months_left >= 0.5 else remaining
    if pace and pace > 0 and remaining > 0:
        eta = (today + dt.timedelta(days=round(remaining / pace * 30.44))).isoformat()
    if remaining <= 0:
        state = "done"
    elif not g["target_date"]:
        state = "no_date"
    elif need is not None and pace is not None and pace >= need * 0.95:
        state = "on_track"
    else:
        state = "behind"
    return {**g, "current": current, "remaining": remaining, "percent": pct, "per_month_needed": need,
            "months_left": months_left, "pace": round(pace, 2) if pace is not None else None, "eta": eta,
            "state": state, "source": source, "deposits": deposits[:20]}


def report() -> dict:
    goals = [status(g) for g in db.rows("SELECT * FROM goals ORDER BY COALESCE(target_date, '9999'), id")]
    newly = []
    with db.connect() as c:
        for g in goals:
            if g["state"] == "done" and not g["reached"]:
                g["reached"] = dt.date.today().isoformat()
                c.execute("UPDATE goals SET reached=? WHERE id=?", (g["reached"], g["id"]))
                newly.append(g)
    return {"goals": goals,
            "totals": {"saved": round(sum(min(g["current"], g["target"]) for g in goals), 2),
                       "target": round(sum(g["target"] for g in goals), 2),
                       "monthly_needed": round(sum(g["per_month_needed"] or 0 for g in goals if g["state"] != "done"), 2)},
            "newly_reached": [g["name"] for g in newly]}


def _validate(body: dict, partial: bool) -> dict:
    v = {}
    if not partial or "name" in body:
        n = str(body.get("name") or "").strip()
        if not n:
            raise ValueError("Give the goal a name")
        v["name"] = n[:80]
    if not partial or "target" in body:
        try:
            t = round(float(body.get("target")), 2)
        except (TypeError, ValueError):
            raise ValueError("Enter the amount you want to reach")
        if t <= 0:
            raise ValueError("Enter the amount you want to reach")
        v["target"] = t
    if "target_date" in body:
        if body["target_date"]:
            try:
                v["target_date"] = dt.date.fromisoformat(body["target_date"]).isoformat()
            except ValueError:
                raise ValueError("That date doesn't look right")
        else:
            v["target_date"] = None
    if "account_id" in body:
        v["account_id"] = body["account_id"] or None
    if "notes" in body:
        v["notes"] = str(body["notes"] or "").strip()[:300] or None
    return v


def add(body: dict) -> int:
    v = _validate(body, False)
    with db.connect() as c:
        cur = c.execute(f"INSERT INTO goals ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values()))
        gid = cur.lastrowid
        start = body.get("starting_amount")
        if start not in (None, "") and not v.get("account_id") and float(start) > 0:
            c.execute("INSERT INTO goal_deposits (goal_id, date, amount, note) VALUES (?,?,?,?)",
                      (gid, dt.date.today().isoformat(), round(float(start), 2), "Starting amount"))
        return gid


def update(goal_id: int, body: dict) -> None:
    v = _validate(body, True)
    if "target" in v:
        v["reached"] = None  # a new target is reached again on its own terms
    if v:
        with db.connect() as c:
            c.execute(f"UPDATE goals SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), goal_id))


def remove(goal_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM goal_deposits WHERE goal_id=?", (goal_id,))
        c.execute("DELETE FROM goals WHERE id=?", (goal_id,))


def deposit(goal_id: int, body: dict) -> int:
    if not db.rows("SELECT 1 FROM goals WHERE id=? AND account_id IS NULL", (goal_id,)):
        raise ValueError("This goal follows an account's balance, so deposits aren't needed")
    try:
        amount = round(float(body.get("amount")), 2)
    except (TypeError, ValueError):
        raise ValueError("Enter an amount")
    if amount == 0:
        raise ValueError("Enter an amount")
    try:
        day = dt.date.fromisoformat(body.get("date") or dt.date.today().isoformat()).isoformat()
    except ValueError:
        raise ValueError("That date doesn't look right")
    with db.connect() as c:
        return c.execute("INSERT INTO goal_deposits (goal_id, date, amount, note) VALUES (?,?,?,?)",
                         (goal_id, day, amount, str(body.get("note") or "").strip()[:200] or None)).lastrowid


def remove_deposit(goal_id: int, deposit_id: int) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM goal_deposits WHERE id=? AND goal_id=?", (deposit_id, goal_id))
