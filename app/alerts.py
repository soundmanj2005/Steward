"""Alerts: things worth knowing about your money, checked after every sync.

Each alert has a key so the same event is raised only once (a budget going over in March
alerts once, not on every sync). New alerts can also be pushed to your phone through ntfy
or sent by email.
"""
import datetime as dt
import smtplib
import statistics
from email.message import EmailMessage

import httpx

from . import budgets, config, db, settings
from .dates import fmt_date

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE NOT NULL,
    kind TEXT NOT NULL,
    level TEXT NOT NULL,          -- info | warn | bad | good
    title TEXT NOT NULL,
    body TEXT,
    view TEXT,                    -- tab to open
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    read INTEGER DEFAULT 0
);
-- cash accounts below zero right now, and since when, so each overdraft alerts once
CREATE TABLE IF NOT EXISTS negative_balances (
    account_id TEXT PRIMARY KEY,
    since TEXT NOT NULL
);
"""
KEEP_DAYS = 120


def init(c) -> None:
    c.executescript(SCHEMA)


def _money(v: float) -> str:
    return f"${v:,.2f}" if abs(v) < 1000 else f"${v:,.0f}"


def candidates(today: dt.date | None = None) -> list[dict]:
    """Everything that deserves an alert right now (already-raised ones are filtered later)."""
    today = today or dt.date.today()
    s = settings.get_all()
    on, feat = s["alerts"], s["features"]
    out = []

    def add(kind, key, level, title, body, view):
        out.append({"kind": kind, "key": key, "level": level, "title": title, "body": body, "view": view})

    negative = _negative_accounts(today)
    if on["negative"]:
        for a in negative:
            mask = f" ••{a['mask']}" if a["mask"] else ""
            add("negative", f"negative:{a['id']}:{a['since']}", "bad", f"{a['name']}{mask} is overdrawn: -{_money(-a['balance'])}",
                f"Move {_money(-a['balance'])} in to bring it back to zero and avoid overdraft fees.", "accounts")

    if on["low_balance"]:
        for a in db.rows("SELECT id, name, balance FROM accounts WHERE type='depository' AND hidden=0 AND manual=0"):
            if on["negative"] and a["balance"] < 0:
                continue  # the overdrawn alert above covers it
            if a["balance"] < s["low_balance"]:
                # once per account per week while it stays low
                add("low_balance", f"low:{a['id']}:{today.isocalendar()[0]}-{today.isocalendar()[1]}", "bad",
                    f"{a['name']} is low: {_money(a['balance'])}",
                    f"Below your {_money(s['low_balance'])} alert level.", "accounts")

    if on["large_tx"]:
        for t in db.rows("""SELECT t.id, t.date, t.name, t.amount, a.name || COALESCE(' ••' || NULLIF(a.mask, ''), '') account FROM transactions t
                            JOIN accounts a ON a.id=t.account_id
                            WHERE t.amount <= ? AND t.date >= ? AND t.category NOT IN ('Transfer', 'Credit Card Payment', 'Investments')""",
                         (-s["large_tx"], (today - dt.timedelta(days=3)).isoformat())):
            add("large_tx", f"large:{t['id']}", "warn", f"Large purchase: {_money(-t['amount'])} at {t['name'].title()}",
                f"{t['account']}, {fmt_date(dt.date.fromisoformat(t['date']), '%b %-d')}.", "transactions")

    month = today.strftime("%Y-%m")
    if on["budget"] and feat["budgets"]:
        rep = budgets.report(month)
        for r in rep["rows"]:
            if r["status"] == "over":
                add("budget", f"budget:{month}:{r['category']}:over", "bad", f"{r['category']} is over budget",
                    f"{_money(r['spent'])} spent of {_money(r['budget'])} this month.", "budgets")
            elif r["status"] == "close":
                add("budget", f"budget:{month}:{r['category']}:close", "warn", f"{r['category']} budget is {r['percent']:.0f}% spent",
                    f"{_money(r['remaining'])} left for the rest of the month.", "budgets")

    if on["budget"] and feat.get("funds", True):
        from . import events
        for ev in events.overview(today)["events"]:
            t = ev["totals"]
            if ev["state"] != "running":
                continue
            if t["status"] == "over":
                add("budget", f"event:{ev['id']}:over", "bad", f"{ev['name']} is over budget",
                    f"{_money(t['spent'])} spent of {_money(t['budget'])}.", "funds")
            elif t["status"] == "close":
                add("budget", f"event:{ev['id']}:close", "warn", f"{ev['name']} budget is {t['percent']:.0f}% spent",
                    f"{_money(t['remaining'])} left, {ev['days_left']} days to go.", "funds")

    if on["budget"] and feat.get("funds", True):
        from . import funds
        for f in funds.report(today)["funds"]:
            if f["state"] == "behind" and 0 <= f["days_left"] <= 45:
                add("budget", f"fund:{f['id']}:{f['due']}:short", "warn", f"{f['name']} fund is behind",
                    f"{_money(f['balance'])} saved of {_money(f['target'])}, due {fmt_date(dt.date.fromisoformat(f['due']), '%b %-d')}.", "budgets")

    if on["bill"] and feat["bills"]:
        from . import bills
        for b in bills.report()["bills"]:
            if b["state"] == "overdue":
                add("bill", f"bill:{b['id']}:{b['due']}:overdue", "bad", f"{b['name']} is overdue",
                    f"It was due {fmt_date(dt.date.fromisoformat(b['due']), '%b %-d')}" + (f". Pay at {b['pay_url']}" if b["pay_url"] else "."), "bills")
            elif b["state"] in ("due_soon", "due_today") and b["days"] <= 3 and not b["autopay"]:
                when = "today" if b["days"] == 0 else f"in {b['days']} day{'s' if b['days'] != 1 else ''}"
                add("bill", f"bill:{b['id']}:{b['due']}:soon", "warn", f"{b['name']} is due {when}",
                    (f"About {_money(b['typical'])}. " if b["typical"] else "") + (f"Pay at {b['pay_url']}" if b["pay_url"] else ""), "bills")

    if on["unusual"]:
        out.extend(_unusual(today))

    if on["subscription"] and feat["subscriptions"]:
        from . import subscriptions
        for sub in subscriptions.report()["subscriptions"]:
            if sub["status"] == "charged_after_cancel":
                add("subscription", f"sub:{sub['key']}:after-cancel:{sub['last_date']}", "bad",
                    f"{sub['name']} charged you after you cancelled",
                    f"{_money(sub['amount'])} on {fmt_date(dt.date.fromisoformat(sub['last_date']), '%b %-d')}. Check the cancellation went through.", "bills")
            elif sub["status"] == "active" and sub["change"] and sub["change"]["to"] > sub["change"]["from"] \
                    and (today - dt.date.fromisoformat(sub["change"]["date"])).days <= 45:
                c = sub["change"]
                add("subscription", f"sub:{sub['key']}:price:{c['to']}", "warn", f"{sub['name']} went up {c['percent']:.0f}%",
                    f"{_money(c['from'])} to {_money(c['to'])}, about {_money((c['to'] - c['from']) * (sub['yearly'] / sub['amount']))} more a year.", "bills")
            elif sub["status"] == "active" and sub["count"] <= 3 and (today - dt.date.fromisoformat(sub["first_date"])).days <= 100:
                add("subscription", f"sub:{sub['key']}:new", "info", f"New subscription: {sub['name']}",
                    f"{_money(sub['amount'])} {sub['cadence']}, {_money(sub['yearly'])} a year.", "bills")

    for kind, feature, module in (("forecast", "forecast", "forecast"), ("tax", "taxes", "taxes"), ("credit", "credit", "credit"),
                                  ("document", "documents", "documents")):
        if on.get(kind) and feat.get(feature):
            import importlib
            try:
                out.extend(importlib.import_module(f".{module}", __package__).alert_candidates(today))
            except Exception as e:  # one feature's problem must not stop the other alerts
                print(f"{kind} alerts failed:", e)

    if on["goal"]:
        if feat["goals"]:
            from . import goals
            for g in goals.report()["goals"]:
                if g["state"] == "done" and g["reached"]:
                    add("goal", f"goal:{g['id']}:{g['target']}", "good", f"Goal reached: {g['name']}",
                        f"You hit {_money(g['target'])}.", "goals")
        if feat["milestones"]:
            from . import insights
            for m in insights.milestones(today)["reached"]:
                add("goal", f"milestone:{m['amount']}", "good", f"Net worth passed {_money(m['amount'])}",
                    "Already there when your history starts." if m["before_history"]
                    else f"Reached {fmt_date(dt.date.fromisoformat(m['date']), '%b %-d, %Y')}.", "dashboard")
    return out


def _negative_accounts(today: dt.date) -> list[dict]:
    """Checking and savings accounts below zero, each with the date it first went negative.

    Credit cards and loans are left out: their balance is what you owe, so a positive number
    there is normal. The start date is remembered, so one overdraft raises one alert however
    many syncs happen while it lasts, and going negative again later raises a new one.
    """
    rows = db.rows("""SELECT id, name, mask, balance FROM accounts
                      WHERE type='depository' AND hidden=0 AND manual=0 AND balance < 0""")
    with db.connect() as c:
        known = {r["account_id"]: r["since"] for r in c.execute("SELECT account_id, since FROM negative_balances")}
        ids = {a["id"] for a in rows}
        c.executemany("DELETE FROM negative_balances WHERE account_id=?", [(i,) for i in known if i not in ids])
        for a in rows:
            if a["id"] not in known:
                known[a["id"]] = today.isoformat()
                c.execute("INSERT INTO negative_balances (account_id, since) VALUES (?, ?)", (a["id"], known[a["id"]]))
            a["since"] = known[a["id"]]
    return rows


def _unusual(today: dt.date) -> list[dict]:
    """Categories where this month is running far above the last 6 months' average."""
    from .categorize import INCOME_CATEGORIES, NON_CASHFLOW
    if today.day < 8:  # too early in the month to judge
        return []
    from .business import personal_only_sql
    month = today.strftime("%Y-%m")
    rows = db.rows(f"""SELECT substr(t.date,1,7) m, t.category, -SUM(t.amount) s FROM tx_lines t
                      JOIN accounts a ON a.id=t.account_id WHERE a.hidden=0 AND t.date >= ?{personal_only_sql()}
                      GROUP BY m, t.category""", ((today.replace(day=1) - dt.timedelta(days=186)).replace(day=1).isoformat(),))
    by_cat: dict[str, dict] = {}
    for r in rows:
        if r["category"] in NON_CASHFLOW | INCOME_CATEGORIES:
            continue
        by_cat.setdefault(r["category"], {})[r["m"]] = r["s"]
    out = []
    for cat, months in by_cat.items():
        now = months.get(month, 0)
        past = [v for m, v in months.items() if m != month]
        if len(past) < 3:
            continue
        avg = statistics.mean(past)
        if avg > 0 and now > avg * 1.5 and now - avg > 150:
            out.append({"kind": "unusual", "key": f"unusual:{month}:{cat}", "level": "warn",
                        "title": f"{cat} spending is running high",
                        "body": f"{_money(now)} so far this month vs about {_money(avg)} in a normal month.", "view": "transactions"})
    return out


def check(notify: bool = True, today: dt.date | None = None) -> list[dict]:
    """Raises new alerts and sends them out. Returns the new ones."""
    if not settings.on("alerts"):
        return []
    new = []
    first_run = not db.rows("SELECT 1 FROM alerts LIMIT 1")  # don't push a backlog of old news
    with db.connect() as c:
        for a in candidates(today):
            cur = c.execute("""INSERT OR IGNORE INTO alerts (key, kind, level, title, body, view) VALUES (?,?,?,?,?,?)""",
                            (a["key"], a["kind"], a["level"], a["title"], a["body"], a["view"]))
            if cur.rowcount:
                new.append(a)
        c.execute("DELETE FROM alerts WHERE created < datetime('now', ?)", (f"-{KEEP_DAYS} days",))
    if notify and new and not first_run and not _demo_only():
        send(new)
    return new


def _demo_only() -> bool:
    """No pushes for the made-up demo data."""
    return not db.rows("SELECT 1 FROM items WHERE is_demo=0 LIMIT 1") and not db.rows("SELECT 1 FROM accounts WHERE manual=1 LIMIT 1")


def send(new: list[dict]) -> dict:
    s = settings.get_all()
    result = {"ntfy": None, "email": None}
    if s["ntfy_url"]:
        try:
            for a in new[:10]:
                httpx.post(s["ntfy_url"], content=(a["body"] or "").encode(), timeout=10,
                           headers={"Title": a["title"].encode("ascii", "ignore").decode() or "Steward",
                                    "Priority": "high" if a["level"] == "bad" else "default",
                                    "Tags": {"bad": "warning", "warn": "money_with_wings", "good": "tada"}.get(a["level"], "bell")})
            result["ntfy"] = "sent"
        except httpx.HTTPError as e:
            result["ntfy"] = f"failed: {e}"
    if s["email_to"] and config.SMTP_HOST:
        try:
            email(new[0]["title"] if len(new) == 1 else f"Steward: {len(new)} new alerts",
                  "\n\n".join(f"{a['title']}\n{a['body'] or ''}" for a in new), to=s["email_to"])
            result["email"] = "sent"
        except (OSError, smtplib.SMTPException) as e:
            result["email"] = f"failed: {e}"
    return result


def email(subject: str, text: str, html: str | None = None, to: str | None = None) -> None:
    """Sends one email through the SMTP server in .env. Raises OSError / SMTPException on failure."""
    if not config.SMTP_HOST:
        raise OSError("No mail server set: add STEWARD_SMTP_HOST, STEWARD_SMTP_USER and STEWARD_SMTP_PASSWORD to .env")
    to = to or settings.get("email_to")
    if not to:
        raise OSError("No address to send to")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config.SMTP_FROM
    msg["To"] = to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    if config.SMTP_PORT == 465:
        smtp = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=20)
    else:
        smtp = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20)
        smtp.starttls()
    with smtp:
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(msg)


def listing(limit: int = 60) -> dict:
    items = db.rows("SELECT * FROM alerts ORDER BY created DESC, id DESC LIMIT ?", (limit,))
    unread = db.rows("SELECT COUNT(*) n FROM alerts WHERE read=0")[0]["n"]
    return {"items": items, "unread": unread}


def mark_read(ids: list[int] | None = None) -> None:
    with db.connect() as c:
        if ids:
            c.executemany("UPDATE alerts SET read=1 WHERE id=?", [(i,) for i in ids])
        else:
            c.execute("UPDATE alerts SET read=1")


def test() -> dict:
    return send([{"title": "Steward test alert", "body": "Alerts will arrive here.", "level": "info"}])
