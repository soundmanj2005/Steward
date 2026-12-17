"""Two-step sign-in (MFA) for both kinds of sign-in: personal sign-ins and the shared password.

An account is "user:<id>" (a personal sign-in) or "install" (the shared STEWARD_PASSWORD, or a
password set in Steward that replaced it). Two ways to give the second step, either or both:
  totp   a 6-digit code from an authenticator app (Google Authenticator, 1Password, Authy...)
  email  a 6-digit code emailed to the address on the Profile (needs STEWARD_SMTP_* in .env)

Turning on the first way also makes 8 recovery codes; each works once in place of a code, for a
lost phone or a mail server that stopped working. They're kept until the last way is turned off.

Personal sign-ins keep their values in the users table; the shared password keeps them in
auth_store under "shared_" keys, so /api/settings never shows them.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import quote

from . import config, db, secure, users

EMAIL_CODE_MINUTES = 10
TICKET_SECONDS = 600
MAILS_PER_15_MIN = 4
FIELDS = ("totp_secret_enc", "totp_enabled", "totp_last", "recovery", "email_2fa")

_TICKETS: dict[str, tuple[str, float]] = {}     # password checked, waiting for the second step -> (account, expires)
_CODES: dict[str, tuple[str, float, str]] = {}  # account -> (sha256 of the emailed code, expires, purpose)
_MAILS: dict[str, list[float]] = {}             # account -> when codes were emailed


class MfaError(Exception):
    pass


# ---------------------------------- storage -----------------------------------
def _uid(key: str) -> int | None:
    return int(key.split(":", 1)[1]) if key.startswith("user:") else None


def _get(key: str) -> dict:
    uid = _uid(key)
    if uid is not None:
        u = users.get(uid) or {}
        out = {f: u.get(f) for f in FIELDS}
        out["email"] = u.get("email")
        out["label"] = u.get("username") or "Steward"
        return out
    rows = db.rows("SELECT key, value FROM auth_store WHERE key LIKE 'shared\\_%' ESCAPE '\\'")
    vals = {r["key"][7:]: r["value"] for r in rows}
    out = {f: vals.get(f) for f in FIELDS}
    out["totp_enabled"] = int(out["totp_enabled"] or 0)
    out["email_2fa"] = int(out["email_2fa"] or 0)
    out["totp_last"] = int(out["totp_last"]) if out["totp_last"] else None
    from . import settings
    out["email"] = settings.get("profile_email") or None
    out["label"] = config.USERNAME or "Steward"
    return out


def _set(key: str, **vals) -> None:
    uid = _uid(key)
    with db.connect() as c:
        if uid is not None:
            c.execute(f"UPDATE users SET {', '.join(k + '=?' for k in vals)} WHERE id=?", (*vals.values(), uid))
            return
        for k, v in vals.items():
            if v is None:
                c.execute("DELETE FROM auth_store WHERE key=?", ("shared_" + k,))
            else:
                c.execute("INSERT INTO auth_store (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                          ("shared_" + k, str(v)))


# ----------------------------------- status -----------------------------------
def has_totp(key: str) -> bool:
    return bool(_get(key)["totp_enabled"])


def enabled(key: str) -> bool:
    a = _get(key)
    return bool(a["totp_enabled"] or a["email_2fa"])


def status(key: str) -> dict:
    a = _get(key)
    on = bool(a["totp_enabled"] or a["email_2fa"])
    return {"on": on, "totp": bool(a["totp_enabled"]), "email": bool(a["email_2fa"]), "email_to": a["email"],
            "smtp": bool(config.SMTP_HOST), "recovery_left": len(json.loads(a["recovery"] or "[]")) if on else None}


def mask_email(e: str) -> str:
    name, _, domain = e.partition("@")
    return (name[:1] + "•" * max(2, min(len(name) - 1, 6))) + "@" + domain


def sign_in_methods(key: str) -> dict:
    """What the sign-in page offers after the password."""
    a = _get(key)
    can_mail = bool(a["email_2fa"] and a["email"] and config.SMTP_HOST)
    return {"totp": bool(a["totp_enabled"]), "email": can_mail,
            "email_hint": mask_email(a["email"]) if can_mail else None}


def _new_codes(key: str) -> list[str] | None:
    """Makes recovery codes when the first way is turned on. None if they already exist."""
    if json.loads(_get(key)["recovery"] or "[]"):
        return None
    return regenerate_codes(key)


def regenerate_codes(key: str) -> list[str]:
    codes = [secrets.token_hex(5) for _ in range(8)]
    _set(key, recovery=json.dumps([hashlib.sha256(x.encode()).hexdigest() for x in codes]))
    return [f"{x[:5]}-{x[5:]}" for x in codes]


def _maybe_clear_codes(key: str) -> None:
    if not enabled(key):
        _set(key, recovery=None)


# ------------------------------- authenticator app ------------------------------
def totp_setup(key: str) -> dict:
    """Makes a new secret (not active until a code from it is confirmed)."""
    if has_totp(key):
        raise MfaError("The authenticator app is already on. Turn it off first to move it to a new phone.")
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    _set(key, totp_secret_enc=secure.encrypt(secret), totp_enabled=0, totp_last=None)
    label = _get(key)["label"]
    uri = (f"otpauth://totp/{quote(users.ISSUER)}:{quote(label)}?secret={secret}"
           f"&issuer={quote(users.ISSUER)}&digits=6&period=30")
    return {"secret": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)), "uri": uri, "qr_svg": users.qr_svg(uri)}


def totp_enable(key: str, code: str) -> list[str] | None:
    a = _get(key)
    if not a["totp_secret_enc"]:
        raise MfaError("Start the setup first")
    step = users.totp_verify(secure.decrypt(a["totp_secret_enc"]), code, None)
    if step is None:
        raise MfaError("That code doesn't match. Check the time on your phone is set automatically, and try the newest code.")
    codes = _new_codes(key)
    _set(key, totp_enabled=1, totp_last=step)
    return codes


def totp_disable(key: str) -> None:
    _set(key, totp_enabled=0, totp_secret_enc=None, totp_last=None)
    _maybe_clear_codes(key)


# ----------------------------------- email codes --------------------------------
def send_email_code(key: str, purpose: str, to: str | None = None) -> None:
    """Emails a 6-digit code. purpose is "signin" or "setup" (a code for one won't work for the other)."""
    a = _get(key)
    to = to or a["email"]
    if not config.SMTP_HOST:
        raise MfaError("Steward can't send email yet: add STEWARD_SMTP_HOST, STEWARD_SMTP_USER and STEWARD_SMTP_PASSWORD, then restart.")
    if not to:
        raise MfaError("Add your email to your profile first.")
    now = time.time()
    sent = [t for t in _MAILS.get(key, []) if now - t < 15 * 60]
    if len(sent) >= MAILS_PER_15_MIN:
        raise MfaError("A few codes were already sent. Check your email (and spam), or wait 15 minutes.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    what = "sign-in" if purpose == "signin" else "two-step sign-in setup"
    text = (f"Your Steward {what} code is {code}\n\n"
            f"It works once, for the next {EMAIL_CODE_MINUTES} minutes.\n\n"
            + ("If you didn't just type your Steward password, someone else may know it: sign in and change it."
               if purpose == "signin" else "If you didn't ask for this, you can ignore it; nothing has changed."))
    from . import alerts
    try:
        alerts.email(f"Your Steward {what} code: {code}", text, to=to)
    except Exception as e:  # noqa: BLE001 - SMTP raises many kinds
        raise MfaError(f"Steward couldn't send the email ({e.__class__.__name__}). Check the mail settings.")
    _CODES[key] = (hashlib.sha256(code.encode()).hexdigest(), now + EMAIL_CODE_MINUTES * 60, purpose)
    _MAILS[key] = sent + [now]


def _email_code_ok(key: str, code: str, purpose: str) -> bool:
    held = _CODES.get(key)
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if not held or held[2] != purpose or held[1] < time.time() or len(code) != 6:
        return False
    if hmac.compare_digest(held[0], hashlib.sha256(code.encode()).hexdigest()):
        _CODES.pop(key, None)
        return True
    return False


def email_enable(key: str, code: str) -> list[str] | None:
    if not _email_code_ok(key, code, "setup"):
        raise MfaError("That code isn't right, or it expired. Send a new one.")
    codes = _new_codes(key)
    _set(key, email_2fa=1)
    return codes


def email_disable(key: str) -> None:
    _set(key, email_2fa=0)
    _maybe_clear_codes(key)


def turn_off_all(key: str) -> None:
    _set(key, totp_enabled=0, totp_secret_enc=None, totp_last=None, recovery=None, email_2fa=0)


# -------------------------------- checking a code --------------------------------
def check_app_or_recovery(key: str, code: str) -> bool:
    """An authenticator code (once only) or an unused recovery code."""
    a = _get(key)
    if a["totp_enabled"] and a["totp_secret_enc"]:
        step = users.totp_verify(secure.decrypt(a["totp_secret_enc"]), code, a["totp_last"])
        if step is not None:
            _set(key, totp_last=step)
            return True
    c = "".join(ch for ch in str(code or "").lower() if ch.isalnum())
    if len(c) != 10:
        return False
    hashes = json.loads(a["recovery"] or "[]")
    h = hashlib.sha256(c.encode()).hexdigest()
    if h not in hashes:
        return False
    hashes.remove(h)
    _set(key, recovery=json.dumps(hashes))
    return True


def check(key: str, code: str) -> bool:
    if _get(key)["email_2fa"] and _email_code_ok(key, code, "signin"):
        return True
    return check_app_or_recovery(key, code)


# ----------------------------------- sign-in -----------------------------------
def new_ticket(key: str) -> dict:
    """After the password: a short-lived ticket for the second step. Emails a code straight
    away when email is the only way on."""
    now = time.time()
    for k in [k for k, (_, exp) in _TICKETS.items() if exp < now]:
        del _TICKETS[k]
    t = secrets.token_urlsafe(24)
    _TICKETS[t] = (key, now + TICKET_SECONDS)
    m = sign_in_methods(key)
    out = {"ticket": t, **m, "sent": False}
    if m["email"] and not m["totp"]:
        try:
            send_email_code(key, "signin")
            out["sent"] = True
        except MfaError as e:
            out["send_error"] = str(e)
    return out


def ticket_account(ticket: str) -> str:
    held = _TICKETS.get(ticket or "")
    if not held or held[1] < time.time():
        _TICKETS.pop(ticket or "", None)
        raise users.SignInError("That took too long. Sign in again.")
    return held[0]


def email_for_ticket(ticket: str, ip: str) -> None:
    key = ticket_account(ticket)
    if not sign_in_methods(key)["email"]:
        raise users.SignInError("Email codes aren't turned on for this sign-in.")
    wait = users._locked(f"mfamail|{ip}")
    if wait:
        raise users.SignInError(f"Too many codes asked for. Wait {wait // 60 + 1} minutes and try again.")
    users._fail(f"mfamail|{ip}")  # counts sends, not mistakes: 5 every 15 minutes from one address
    try:
        send_email_code(key, "signin")
    except MfaError as e:
        raise users.SignInError(str(e))


def finish(ticket: str, code: str, ip: str) -> str:
    """Step 2. Returns the account key once the code is right."""
    key = ticket_account(ticket)
    if users._locked(f"mfa|{key}") or users._locked(ip):
        raise users.SignInError("Too many wrong codes. Wait 15 minutes and sign in again.")
    if not check(key, code):
        users._fail(f"mfa|{key}")
        users._fail(ip)
        m = sign_in_methods(key)
        raise users.SignInError("That code isn't right. " + ("Codes change every 30 seconds." if m["totp"] else "Use the newest email."))
    _TICKETS.pop(ticket, None)
    users._FAILS.pop(f"mfa|{key}", None)
    return key
