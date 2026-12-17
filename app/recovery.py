"""Resetting a forgotten password, from the sign-in page or the Profile page.

Three ways to prove it's you, whichever the person has set up:
  email      a 6-digit code sent to the email on their Profile (needs STEWARD_SMTP_* in .env)
  questions  answers to the security questions they picked on their Profile
  totp       a code from their authenticator app, or one of their recovery codes (personal sign-ins only)

Passing one gives a short-lived reset ticket; the ticket sets the new password once. Resetting does
not turn off two-step sign-in, so someone who guesses the answers still needs the phone to get in.

Works for personal sign-ins (account "user:<id>") and for the shared password ("install"), where a
password set here replaces STEWARD_PASSWORD (python -m app.users reset-shared goes back to it).
"""
import hashlib
import hmac
import json
import secrets
import threading
import time

from . import config, db, secure, users

QUESTIONS = [
    "What was the name of your first pet?",
    "What city were you born in?",
    "What was the make and model of your first car?",
    "What was the name of your elementary school?",
    "What is your oldest cousin's first name?",
    "What street did you live on in third grade?",
    "What was your childhood nickname?",
    "In what city did your parents meet?",
    "What was the first concert you went to?",
    "What is the middle name of your oldest sibling?",
    "What was your first job?",
    "What was the name of your favorite teacher?",
]
HOW_MANY = 3
CODE_MINUTES = 15
TICKET_MINUTES = 10
MAILS_PER_15_MIN = 3

_CODES: dict[str, tuple[str, float]] = {}      # account key -> (sha256 of the emailed code, expires)
_TICKETS: dict[str, tuple[str, float]] = {}    # reset ticket -> (account key, expires)
_MAILS: dict[str, list[float]] = {}            # account key -> when codes were emailed


class ResetError(Exception):
    pass


# ---------------------------------- accounts ----------------------------------
def account(username: str) -> dict | None:
    """Who a reset is for. None when there's no such sign-in (or Steward has no passwords)."""
    name = str(username or "").strip()
    if users.any_users():
        r = db.rows("SELECT * FROM users WHERE username=? AND disabled=0", (name,)) if name else []
        if not r:
            return None
        u = r[0]
        return {"key": f"user:{u['id']}", "uid": u["id"], "username": u["username"], "email": u["email"], "user": u}
    if not users.shared_password_set():
        return None
    if config.USERNAME and name.lower() != config.USERNAME.lower():
        return None
    from . import settings
    return {"key": "install", "uid": None, "username": config.USERNAME, "email": settings.get("profile_email") or None, "user": None}


def mask_email(e: str) -> str:
    name, _, domain = e.partition("@")
    return (name[:1] + "•" * max(2, min(len(name) - 1, 6))) + "@" + domain


def methods(acct: dict | None) -> list[dict]:
    """The ways this account can prove it's them. Unknown names get an empty list, like a known
    name with nothing set up, so the sign-in page doesn't say which names exist."""
    if not acct:
        return []
    out = []
    if config.SMTP_HOST and acct["email"]:
        out.append({"kind": "email", "label": f"Email a code to {mask_email(acct['email'])}"})
    qs = questions(acct["key"])
    if qs:
        out.append({"kind": "questions", "label": "Answer my security questions", "questions": qs})
    if acct["user"] and acct["user"]["totp_enabled"]:
        out.append({"kind": "totp", "label": "Use my authenticator app or a recovery code"})
    return out


# ------------------------------ security questions -----------------------------
def _norm(answer: str) -> str:
    """Answers match without caring about case, spaces or punctuation: "St. Louis" = "st louis"."""
    return "".join(ch for ch in str(answer or "").lower() if ch.isalnum())


def questions(key: str) -> list[str]:
    r = db.rows("SELECT data FROM security_questions WHERE owner=?", (key,))
    return [x["q"] for x in json.loads(r[0]["data"])] if r else []


def set_questions(key: str, items: list) -> None:
    """Saves exactly three questions and answers, or clears them when items is empty."""
    if not items:
        with db.connect() as c:
            c.execute("DELETE FROM security_questions WHERE owner=?", (key,))
        return
    if not isinstance(items, list) or len(items) != HOW_MANY:
        raise ValueError(f"Pick {HOW_MANY} questions")
    seen, data = set(), []
    for it in items:
        q = str((it or {}).get("q") or "").strip()[:150]
        a = _norm((it or {}).get("a"))
        if len(q) < 5:
            raise ValueError("Pick or type a question for each one")
        if q.lower() in seen:
            raise ValueError("Use three different questions")
        if len(a) < 2:
            raise ValueError(f'Give a longer answer for "{q}"')
        seen.add(q.lower())
        data.append({"q": q, "h": users.hash_password(a)})
    with db.connect() as c:
        c.execute("INSERT INTO security_questions (owner, data, updated) VALUES (?,?,CURRENT_TIMESTAMP) "
                  "ON CONFLICT(owner) DO UPDATE SET data=excluded.data, updated=excluded.updated", (key, json.dumps(data)))


def _answers_ok(key: str, answers) -> bool:
    r = db.rows("SELECT data FROM security_questions WHERE owner=?", (key,))
    if not r or not isinstance(answers, list):
        return False
    stored = json.loads(r[0]["data"])
    if len(answers) != len(stored):
        return False
    ok = True
    for s, a in zip(stored, answers):  # check all of them, so timing doesn't say which one was wrong
        ok = users.check_password(_norm(a), s["h"]) and ok
    return ok


# ---------------------------------- email code ---------------------------------
def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def send_code(acct: dict | None, ip: str) -> None:
    """Emails a 6-digit code. Quietly does nothing for unknown names (the page says "if...")."""
    wait = users._locked(f"resetmail|{ip}")
    if wait:
        raise ResetError(f"Too many codes asked for. Wait {wait // 60 + 1} minutes and try again.")
    users._fail(f"resetmail|{ip}")  # counts sends from this address, not mistakes: 5 every 15 minutes
    if not acct or not acct["email"] or not config.SMTP_HOST:
        return
    now = time.time()
    sent = [t for t in _MAILS.get(acct["key"], []) if now - t < 15 * 60]
    if len(sent) >= MAILS_PER_15_MIN:
        raise ResetError("A few codes were already sent. Check your email (and spam), or wait 15 minutes.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    who = acct["username"] or "Steward"
    text = (f"Your Steward password reset code is {code}\n\n"
            f"Type it on the Forgot password screen within {CODE_MINUTES} minutes. It works once.\n\n"
            f"If you didn't ask to reset the password for {who}, ignore this email; nothing has changed.")
    from . import alerts
    try:
        alerts.email("Your Steward password reset code", text, to=acct["email"])
    except Exception as e:  # noqa: BLE001 - SMTP raises many kinds
        raise ResetError(f"Steward couldn't send the email ({e.__class__.__name__}). Check the mail settings in .env.")
    _CODES[acct["key"]] = (_hash(code), now + CODE_MINUTES * 60)  # a new code replaces the last one
    _MAILS[acct["key"]] = sent + [now]


# ------------------------------------ verify -----------------------------------
def verify(acct: dict | None, method: str, body: dict, ip: str) -> str:
    """Checks the proof and returns a reset ticket, good for one new password."""
    wait = users._locked(f"reset|{ip}") or (acct and users._locked(f"reset|{acct['key']}"))
    if wait:
        raise ResetError(f"Too many tries. Wait {wait // 60 + 1} minutes and try again.")
    ok = False
    if acct and method == "email":
        held = _CODES.get(acct["key"])
        code = "".join(ch for ch in str(body.get("code") or "") if ch.isdigit())
        if held and held[1] < time.time():
            _CODES.pop(acct["key"], None)
            raise ResetError("That code expired. Send a new one.")
        ok = bool(held) and len(code) == 6 and hmac.compare_digest(held[0], _hash(code))
        if ok:
            _CODES.pop(acct["key"], None)
    elif acct and method == "questions":
        ok = _answers_ok(acct["key"], body.get("answers"))
    elif acct and method == "totp" and acct["user"] and acct["user"]["totp_enabled"]:
        u = users.get(acct["uid"])
        secret = secure.decrypt(u["totp_secret_enc"]) if u["totp_secret_enc"] else None
        step = users.totp_verify(secret, str(body.get("code") or ""), u["totp_last"]) if secret else None
        if step is not None:
            with db.connect() as c:
                c.execute("UPDATE users SET totp_last=? WHERE id=?", (step, u["id"]))
            ok = True
        else:
            ok = users._use_recovery(u, str(body.get("code") or ""))
    if not ok:
        users._fail(f"reset|{ip}")
        if acct:
            users._fail(f"reset|{acct['key']}")
        raise ResetError({"email": "That code isn't right. Check the newest email.",
                          "questions": "One or more answers don't match. Spelling counts; capitals and punctuation don't.",
                          "totp": "That code isn't right. Codes change every 30 seconds."}.get(method, "That didn't match."))
    users._FAILS.pop(f"reset|{acct['key']}", None)
    now = time.time()
    for k in [k for k, (_, exp) in _TICKETS.items() if exp < now]:
        del _TICKETS[k]
    t = secrets.token_urlsafe(24)
    _TICKETS[t] = (acct["key"], now + TICKET_MINUTES * 60)
    return t


def finish(ticket: str, new: str) -> dict:
    """Sets the new password and signs that account out everywhere."""
    held = _TICKETS.get(ticket or "")
    if not held or held[1] < time.time():
        _TICKETS.pop(ticket or "", None)
        raise ResetError("That reset expired or was already used. Start the reset again.")
    key = held[0]
    if key == "install":
        users.set_shared_password(new)  # raises ValueError for a weak password, ticket kept so they can retry
        from . import settings
        email = settings.get("profile_email") or None
    else:
        u = users.get(int(key.split(":", 1)[1]))
        if not u or u["disabled"]:
            raise ResetError("That sign-in is turned off. Ask the owner.")
        users._check_new_password(new, u["username"])
        with db.connect() as c:
            c.execute("UPDATE users SET pw_hash=? WHERE id=?", (users.hash_password(new), u["id"]))
            c.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        email = u["email"]
    _TICKETS.pop(ticket, None)
    _notify(email)
    return {"key": key}


def _notify(to: str | None) -> None:
    """Tells the person by email that their password changed, in case it wasn't them."""
    if not (to and config.SMTP_HOST):
        return

    def send():
        from . import alerts
        try:
            alerts.email("Your Steward password was changed",
                         "The password for Steward was just reset.\n\nIf this was you, there's nothing to do. "
                         "If it wasn't, sign in and change it now, and check Profile > Password and recovery.", to=to)
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=send, daemon=True).start()
