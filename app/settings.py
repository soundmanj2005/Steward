"""Settings: which features are on, alert thresholds and where notifications go.

Turning a feature off hides it in the app and stops its background work. Its data is kept,
so turning it back on picks up where it left off.
"""
import datetime as dt
import json
import os
import time

from . import db

FEATURES = {
    # key: (label, what it does)
    "budgets": ("Budgets", "Monthly spending limits per category, tracked from your transactions."),
    "funds": ("Sinking funds", "Set money aside each month for known costs like car insurance, a vacation or Christmas, with a spending period, who you're buying for and gift lists when you want them."),
    "bills": ("Bills", "Due dates, where you pay, and whether each bill is paid."),
    "subscriptions": ("Subscriptions", "Every recurring charge with its yearly cost and price changes."),
    "goals": ("Savings goals", "Targets like an emergency fund, with progress and how much to save each month."),
    "receipts": ("Receipts", "Upload receipts and match them to transactions."),
    "investments": ("Investments", "Holdings, gains and a read-only positions feed for your other apps."),
    "assets": ("House, car and other assets", "Manual assets with automatic home values."),
    "alerts": ("Alerts", "Low balances, large purchases, budgets, bills and price increases."),
    "milestones": ("Net worth milestones", "Marks when your net worth crosses the targets you set."),
    "health": ("Financial health score", "A 0 to 100 score with what would raise it."),
    "forecast": ("Cash flow forecast", "Your checking balance projected 30 to 90 days out, with a warning before a low day."),
    "debts": ("Debt", "Every card and loan with its rate, payment and payoff date, debt over time, and avalanche vs snowball plans."),
    "trends": ("Trends", "Everything that repeats: paychecks, bills and subscriptions with their next date, and how your spending moves month to month."),
    "reconcile": ("Reconcile accounts", "Tick off transactions against each bank or card statement until the difference is $0, which catches missing or doubled imports."),
    "transfers": ("Match transfers", "Money moving between your own accounts, or paying a card, is found and kept out of income and spending."),
    "statements": ("Statements and month-end close", "A monthly income statement and balance sheet, and closing a finished month so its numbers can't change."),
    "business": ("Business", "Adds a Business tab for a side business or self-employment: tag transactions to it for a separate profit and loss, with taxes and mileage. Off until you turn it on."),
    "taxes": ("Tax helper", "Quarterly estimated taxes from your business profit and a year-end package for your accountant."),
    "mileage": ("Mileage and per diem", "A trip log for client visits and gig drives at the IRS rate, counted in your business deductions."),
    "credit": ("Credit watch", "Your credit scores over time, and new accounts or hard inquiries on your reports."),
    "independence": ("Go independent planner", "What your business must earn to replace your job and benefits, and how many months your cash lasts."),
    "w2": ("W-2 import", "Read your W-2 on your own server (your SSN is never kept) and use your real pay, withholding, 401(k) and health benefits in the Tax helper and the Go independent planner."),
    "documents": ("Document vault", "W-2s, 1099s, policies and contracts in one place, with reminders before something expires."),
    "imports": ("Statement import", "Bring in OFX, QFX, CSV or PDF statements from banks Plaid doesn't reach."),
    "digest": ("Monthly email digest", "Last month on one page in your inbox: spending, net worth, businesses, taxes and what's due."),
    "peers": ("Compare with people your age", "Your net worth, income, retirement savings, cash and debt next to published Federal Reserve survey numbers for households your age. Uses the birth year on your Profile; nothing leaves your server."),
    "assistant": ("Ask Steward", "Ask questions about your money in plain English, answered by Claude. Needs your own Claude API key."),
}

ALERT_KINDS = {
    "negative": "A checking or savings account goes below zero",
    "low_balance": "Checking or savings balance drops below",
    "large_tx": "A single purchase is at least",
    "budget": "A budget reaches 90% or goes over",
    "bill": "A bill is due in 3 days or overdue",
    "unusual": "Spending in a category is well above normal",
    "subscription": "A new subscription or a price increase",
    "goal": "A savings goal or milestone is reached",
    "forecast": "Checking is forecast to drop below your cushion in the next 30 days",
    "tax": "An estimated tax payment is due in 7 days",
    "credit": "A new account, hard inquiry or score drop on your credit",
    "document": "A document in the vault expires soon (you set how soon on each one)",
}

# Opt-in features start off on a new install. "business" also gates taxes and mileage, which
# live on its tab.
OFF_BY_DEFAULT = {"business"}
NEEDS = {"taxes": "business", "mileage": "business", "w2": "documents"}

DEFAULTS = {
    "features": {k: k not in OFF_BY_DEFAULT for k in FEATURES},
    "alerts": {k: True for k in ALERT_KINDS},
    "low_balance": 500,
    "large_tx": 500,
    "milestones": [50_000, 100_000, 250_000, 500_000, 750_000, 1_000_000, 1_500_000, 2_000_000],
    "ntfy_url": "",        # e.g. https://ntfy.sh/steward-8f3kq2 (the topic acts as a password)
    "email_to": "",        # needs STEWARD_SMTP_* settings in .env
    "forecast_floor": 1000,       # warn when checking is forecast to go below this
    "business_separate": True,    # leave business spending out of personal budgets and spending charts
    "digest_day": 1,              # day of the month the digest goes out (covers the month before)
    "digest_to": "",              # blank = the alert email address
    "assistant_model": "claude-opus-5-5",
    "birth_year": None,           # Profile, when Steward runs without personal sign-ins
    "zip": None,                  # Profile, same; only its state is used
    "profile_name": "",           # Profile, same: your name, shown as initials in the round button
    "profile_email": "",          # Profile, same
    "profile_photo": "",          # Profile, same: a small data: URL picture
    "disclaimer_accepted": None,  # when someone first agreed to the use-at-your-own-risk notice
    "timezone": "auto",           # "auto" = the browser's, e.g. America/Denver, or blank = from the host (TZ)
    "browser_timezone": "",       # last time zone a browser reported, used while timezone is "auto"
}

SCHEMA = "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);"


def init(c) -> None:
    c.executescript(SCHEMA)


def migrate(c) -> None:
    """Business became opt-in. Keep it on for installs that already use it, so their
    businesses and tagged transactions don't vanish; everyone else gets the new default.
    Runs after every table exists, and only until the switch is stored."""
    row = c.execute("SELECT value FROM settings WHERE key = 'features'").fetchone()
    feats = json.loads(row["value"]) if row else {}
    if "business" in feats:
        return
    used = c.execute("SELECT 1 FROM businesses LIMIT 1").fetchone() or \
        c.execute("SELECT 1 FROM transactions WHERE business_id IS NOT NULL LIMIT 1").fetchone()
    feats["business"] = bool(used)
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('features', ?)", (json.dumps(feats),))


def get_all() -> dict:
    stored = {r["key"]: json.loads(r["value"]) for r in db.rows("SELECT key, value FROM settings")}
    out = {}
    for k, default in DEFAULTS.items():
        v = stored.get(k, default)
        if isinstance(default, dict):  # a switch never stored takes its default
            v = {**default, **{x: bool(y) for x, y in (v or {}).items() if x in default}}
        out[k] = v
    return out


def get(key: str):
    return get_all()[key]


def on(feature: str) -> bool:
    f = get_all()["features"]
    return bool(f.get(feature, True)) and all(bool(f.get(p, True)) for p in [NEEDS.get(feature)] if p)


def update(body: dict) -> dict:
    cur = get_all()
    new = {}
    for k, v in body.items():
        if k not in DEFAULTS:
            continue
        if k in ("features", "alerts"):
            if not isinstance(v, dict):
                raise ValueError(f"{k} must be a set of switches")
            new[k] = {**cur[k], **{x: bool(y) for x, y in v.items() if x in DEFAULTS[k]}}
        elif k == "business_separate":
            new[k] = bool(v)
        elif k in ("low_balance", "large_tx", "forecast_floor"):
            try:
                n = round(float(v), 2)
            except (TypeError, ValueError):
                raise ValueError("Enter a dollar amount")
            if n < 0:
                raise ValueError("Enter a dollar amount")
            new[k] = n
        elif k == "milestones":
            try:
                vals = sorted({round(float(x)) for x in (v if isinstance(v, list) else str(v).replace("$", "").split(",")) if str(x).strip()})
            except ValueError:
                raise ValueError("List milestones as dollar amounts separated by commas")
            if any(x <= 0 for x in vals) or len(vals) > 30:
                raise ValueError("Use up to 30 amounts above zero")
            new[k] = vals
        elif k == "ntfy_url":
            u = str(v or "").strip()
            if u and not u.startswith("https://"):
                raise ValueError("The ntfy address should start with https://, e.g. https://ntfy.sh/your-topic")
            if u and (" " in u or len(u.split("/")) < 4 or not u.split("/")[3]):
                raise ValueError("Include the topic, e.g. https://ntfy.sh/your-topic")
            new[k] = u[:300]
        elif k in ("email_to", "digest_to"):
            e = str(v or "").strip()
            if e and ("@" not in e or " " in e):
                raise ValueError("That email address doesn't look right")
            new[k] = e[:200]
        elif k == "digest_day":
            try:
                n = int(v)
            except (TypeError, ValueError):
                raise ValueError("Pick a day from 1 to 28")
            if not 1 <= n <= 28:
                raise ValueError("Pick a day from 1 to 28")
            new[k] = n
        elif k == "disclaimer_accepted":
            # Can only be set (to now), never cleared or back-dated from the browser
            new[k] = cur[k] or dt.datetime.now().isoformat(timespec="seconds") if v else cur[k]
        elif k == "zip":
            from .states import clean_zip
            new[k] = clean_zip(v)
        elif k == "profile_name":
            new[k] = str(v or "").strip()[:60]
        elif k == "profile_email":
            from .users import clean_email
            new[k] = clean_email(v) or ""
        elif k == "profile_photo":
            from .users import clean_photo
            new[k] = clean_photo(v) or ""
        elif k == "birth_year":
            from .peers import clean_birth_year
            new[k] = clean_birth_year(v)
        elif k == "timezone":
            tz = str(v or "").strip()
            if tz and tz != "auto" and tz not in timezones():
                raise ValueError("Pick a time zone from the list")
            new[k] = tz
        elif k == "browser_timezone":
            tz = str(v or "").strip()
            if tz and tz not in timezones():
                continue  # a browser zone Steward doesn't know: keep the last good one
            new[k] = tz
        elif k == "assistant_model":
            from .assistant import MODELS
            if v not in MODELS:
                raise ValueError("Pick one of the listed models")
            new[k] = v
    with db.connect() as c:
        for k, v in new.items():
            c.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (k, json.dumps(v)))
    if "timezone" in new or "browser_timezone" in new:
        apply_timezone()
    return public()


# ---------- time zone ----------
# Steward works in local dates (today's snapshot, the daily sync hour, due dates, the digest).
# By default Steward follows the time zone of the browser it's opened in ("auto"). Settings > Time
# zone can pin one instead, or fall back to the server's TZ.
_SERVER_TZ = os.environ.get("TZ", "")
_TZ_LIST: list[str] = []


def timezones() -> list[str]:
    global _TZ_LIST
    if not _TZ_LIST:
        try:
            import zoneinfo
            _TZ_LIST = sorted(z for z in zoneinfo.available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "posix/", "right/"))) + ["UTC"]
        except Exception:
            _TZ_LIST = ["UTC"]
    return _TZ_LIST


def server_timezone() -> str:
    return _SERVER_TZ  # blank: the computer's own setting


def effective_timezone() -> str:
    """The zone Steward runs on: a pinned one, the browser's (auto), or the server's."""
    try:
        s = get_all()
        tz = s["timezone"] or ""
        if tz == "auto":
            tz = s["browser_timezone"] or ""
    except Exception:  # settings table not ready yet
        tz = ""
    return tz or _SERVER_TZ


def apply_timezone() -> str:
    """Point the whole process at the chosen time zone (or back at the server's)."""
    tz = effective_timezone()
    if tz:
        os.environ["TZ"] = tz
    else:
        os.environ.pop("TZ", None)
    if hasattr(time, "tzset"):  # not on Windows, where the computer's own time zone is used
        time.tzset()
    return tz


# Who has agreed to the use-at-your-own-risk notice, and who asked not to see it again. Kept
# server-side so it follows a person across browsers and devices: one entry per personal sign-in
# ("user:<id>"), or one shared "install" entry when Steward runs open or with the shared password.
DISCLAIMER_KEY = "disclaimer_people"


def _disclaimer_people() -> dict:
    row = db.rows("SELECT value FROM settings WHERE key=?", (DISCLAIMER_KEY,))
    try:
        v = json.loads(row[0]["value"]) if row else {}
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


def disclaimer_state(who: str) -> dict:
    me = _disclaimer_people().get(who) or {}
    return {"agreed": me.get("agreed"), "hidden": bool(me.get("agreed") and me.get("hide"))}


def disclaimer_agree(who: str, hide: bool) -> dict:
    """Records an "I understand and agree". hide=True means don't show the notice to this person
    again; hide=False keeps showing it each time they open Steward (and is how "show it again"
    is undone from Settings). The first agreement for the install is kept as disclaimer_accepted."""
    now = dt.datetime.now().isoformat(timespec="seconds")
    people = _disclaimer_people()
    me = people.get(who) or {}
    people[who] = {"agreed": me.get("agreed") or now, "hide": bool(hide)}
    first = not get_all()["disclaimer_accepted"]
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (DISCLAIMER_KEY, json.dumps(people)))
        if first:
            c.execute("INSERT INTO settings (key, value) VALUES ('disclaimer_accepted', ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(now),))
    return disclaimer_state(who)


def public() -> dict:
    s = get_all()
    from . import assistant, config
    return {
        **s,
        "feature_info": [{"key": k, "label": l, "about": a, "needs": NEEDS.get(k)} for k, (l, a) in FEATURES.items()],
        "alert_info": [{"key": k, "label": l} for k, l in ALERT_KINDS.items()],
        "email_ready": bool(config.SMTP_HOST),
        "assistant_ready": assistant.ready(),
        "timezone_options": timezones(),
        "server_timezone": server_timezone(),
        "effective_timezone": effective_timezone(),
        "can_set_timezone": hasattr(time, "tzset"),
    }
