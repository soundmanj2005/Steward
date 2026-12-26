"""Sign-in for you and your household: people, roles, sessions and two-step sign-in (TOTP).

Until the first person is added, Steward works as before: open on 127.0.0.1, or behind
STEWARD_PASSWORD (typed on the same sign-in page, with its own session cookie). Add an owner on Settings > People and sign-in, and from then on everyone
signs in with their own name and password, and STEWARD_PASSWORD stops being used.

Roles:
  owner     everything, including people, backups and the API token
  full      everything except people, backups and the API token (a spouse)
  readonly  sees everything, changes nothing except their own password and 2FA (an accountant)

Passwords are hashed with scrypt. Sessions are random tokens in an HttpOnly, SameSite=Strict
cookie; only their SHA-256 is stored. Authenticator secrets are encrypted like the Plaid tokens.
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import secrets
import struct
import time

from . import config, db, secure

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT,
    pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'readonly',   -- owner | full | readonly
    totp_secret_enc TEXT,                    -- set while 2FA is on (or being set up)
    totp_enabled INTEGER DEFAULT 0,
    totp_last INTEGER,                       -- last time-step used, so a code works once
    recovery TEXT,                           -- JSON list of sha256 hashes of unused recovery codes
    disabled INTEGER DEFAULT 0,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    last_login TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    expires TEXT NOT NULL,
    last_seen TEXT,
    agent TEXT
);
-- Sign-ins made with the shared STEWARD_PASSWORD (before anyone is added). The hash covers the
-- token and the password, so changing STEWARD_PASSWORD signs everyone out.
CREATE TABLE IF NOT EXISTS shared_sessions (
    token_hash TEXT PRIMARY KEY,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    expires TEXT NOT NULL,
    last_seen TEXT,
    agent TEXT
);
-- Small sign-in values that aren't household settings (so /api/settings never shows them):
-- shared_pw_hash = a password set in the app that replaces STEWARD_PASSWORD.
CREATE TABLE IF NOT EXISTS auth_store (
    key TEXT PRIMARY KEY,
    value TEXT
);
-- Security questions for resetting a forgotten password. owner is "user:<id>" or "install"
-- (the shared password). data is a JSON list of {q, h}: the question and a scrypt hash of the answer.
CREATE TABLE IF NOT EXISTS security_questions (
    owner TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    updated TEXT DEFAULT CURRENT_TIMESTAMP
);
"""
ROLES = {"owner": "Owner", "full": "Full access", "readonly": "Read-only"}
COOKIE = "stw_session"
SESSION_DAYS = 30
MIN_PASSWORD = 10
ISSUER = "Steward"


def init(c) -> None:
    c.executescript(SCHEMA)
    have = {r["name"] for r in c.execute("PRAGMA table_info(users)")}
    if "birth_year" not in have:
        c.execute("ALTER TABLE users ADD COLUMN birth_year INTEGER")  # Profile: compares you with people your age
    if "zip" not in have:
        c.execute("ALTER TABLE users ADD COLUMN zip TEXT")  # Profile: adds your state to that comparison
    if "email" not in have:
        c.execute("ALTER TABLE users ADD COLUMN email TEXT")  # Profile: their own email address
    if "photo" not in have:
        c.execute("ALTER TABLE users ADD COLUMN photo TEXT")  # Profile: small picture for the round button, as a data: URL
    if "email_2fa" not in have:
        c.execute("ALTER TABLE users ADD COLUMN email_2fa INTEGER DEFAULT 0")  # two-step sign-in by emailed code (app/mfa.py)
    if "agent" not in {r["name"] for r in c.execute("PRAGMA table_info(shared_sessions)")}:
        c.execute("ALTER TABLE shared_sessions ADD COLUMN agent TEXT")  # which device, for Profile > Signed-in devices


def any_users() -> bool:
    return bool(db.rows("SELECT 1 FROM users WHERE disabled=0 LIMIT 1"))


# ---------------------------------- passwords ----------------------------------
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def check_password(pw: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(h))
    except (ValueError, TypeError):
        return False


def _check_new_password(pw: str, username: str = "") -> None:
    if len(pw or "") < MIN_PASSWORD:
        raise ValueError(f"Use at least {MIN_PASSWORD} characters. A short sentence is easy to remember and hard to guess.")
    if username and pw.lower() == username.lower():
        raise ValueError("The password can't be the same as the name")


# ------------------------------------ TOTP -------------------------------------
def totp_code(secret_b32: str, step: int) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    h = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def totp_verify(secret_b32: str, code: str, last_step: int | None, now: float | None = None) -> int | None:
    """Returns the matching time-step (to store, so it can't be replayed), or None."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != 6:
        return None
    step = int((now or time.time()) // 30)
    for s in (step - 1, step, step + 1):  # allow 30 seconds of clock drift either way
        if (last_step is None or s > last_step) and hmac.compare_digest(totp_code(secret_b32, s), code):
            return s
    return None


def qr_svg(text: str) -> str | None:
    try:
        import qrcode
        import qrcode.image.svg
    except ImportError:
        return None
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    return img.to_string(encoding="unicode")


# ----------------------------------- people ------------------------------------
def _public(u: dict) -> dict:
    mfa_on = bool(u["totp_enabled"] or u.get("email_2fa"))
    return {"id": u["id"], "username": u["username"], "display_name": u["display_name"] or u["username"], "role": u["role"],
            "role_label": ROLES.get(u["role"], u["role"]), "totp_enabled": mfa_on, "disabled": bool(u["disabled"]),
            "created": u["created"], "last_login": u["last_login"], "birth_year": u["birth_year"], "zip": u["zip"],
            "recovery_left": len(json.loads(u["recovery"] or "[]")) if mfa_on else None}


def listing() -> list[dict]:
    return [_public(u) for u in db.rows("SELECT * FROM users ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'full' THEN 1 ELSE 2 END, username")]


def get(uid: int) -> dict | None:
    r = db.rows("SELECT * FROM users WHERE id=?", (uid,))
    return r[0] if r else None


def add(body: dict, first: bool = False) -> int:
    username = str(body.get("username") or "").strip()[:40]
    if not username or any(ch.isspace() for ch in username):
        raise ValueError("Pick a sign-in name with no spaces, e.g. alex")
    pw = str(body.get("password") or "")
    _check_new_password(pw, username)
    role = "owner" if first else body.get("role") if body.get("role") in ROLES else "readonly"
    if db.rows("SELECT 1 FROM users WHERE username=?", (username,)):
        raise ValueError("Someone already uses that name")
    with db.connect() as c:
        return c.execute("INSERT INTO users (username, display_name, pw_hash, role) VALUES (?,?,?,?)",
                         (username, str(body.get("display_name") or "").strip()[:60] or None, hash_password(pw), role)).lastrowid


def update(uid: int, body: dict, by: dict | None) -> None:
    u = get(uid)
    if not u:
        raise KeyError(uid)
    sets = {}
    if "role" in body and body["role"] != u["role"]:
        if body["role"] not in ROLES:
            raise ValueError("Pick a role")
        if u["role"] == "owner" and _owners() <= 1:
            raise ValueError("Steward needs at least one owner. Make someone else an owner first.")
        sets["role"] = body["role"]
    if "display_name" in body:
        sets["display_name"] = str(body["display_name"] or "").strip()[:60] or None
    if "disabled" in body:
        if body["disabled"] and u["role"] == "owner" and _owners() <= 1:
            raise ValueError("You can't turn off the only owner")
        if body["disabled"] and by and by["id"] == uid:
            raise ValueError("You can't turn off your own sign-in")
        sets["disabled"] = int(bool(body["disabled"]))
    if body.get("password"):
        _check_new_password(body["password"], u["username"])
        sets["pw_hash"] = hash_password(body["password"])
    if body.get("reset_2fa"):
        sets.update(totp_enabled=0, totp_secret_enc=None, totp_last=None, recovery=None, email_2fa=0)
    if sets:
        with db.connect() as c:
            c.execute(f"UPDATE users SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), uid))
            if "pw_hash" in sets or sets.get("disabled") or "role" in sets or body.get("reset_2fa"):
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))  # sign them out everywhere


def update_profile(uid: int, body: dict) -> None:
    """What a person can change about themselves on the Profile page, whatever their role."""
    from .peers import clean_birth_year
    sets = {}
    if "display_name" in body:
        sets["display_name"] = str(body["display_name"] or "").strip()[:60] or None
    if "birth_year" in body:
        sets["birth_year"] = clean_birth_year(body["birth_year"])
    if "zip" in body:
        from .states import clean_zip
        sets["zip"] = clean_zip(body["zip"])
    if "email" in body:
        sets["email"] = clean_email(body["email"])
    if "photo" in body:
        sets["photo"] = clean_photo(body["photo"])
    if sets:
        with db.connect() as c:
            c.execute(f"UPDATE users SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), uid))


PHOTO_MAX = 300_000  # characters of data: URL; the browser shrinks photos to 256 px before sending
PHOTO_PREFIXES = ("data:image/jpeg;base64,", "data:image/png;base64,", "data:image/webp;base64,")


def clean_email(v) -> str | None:
    e = str(v or "").strip()
    if not e:
        return None
    if "@" not in e or " " in e or len(e) > 200:
        raise ValueError("That email address doesn't look right")
    return e


def clean_photo(v) -> str | None:
    p = str(v or "").strip()
    if not p:
        return None
    if not p.startswith(PHOTO_PREFIXES):
        raise ValueError("Use a JPEG, PNG or WebP picture")
    if len(p) > PHOTO_MAX:
        raise ValueError("That picture is too large. Try a smaller one.")
    try:
        base64.b64decode(p.split(",", 1)[1], validate=True)
    except ValueError:
        raise ValueError("That picture couldn't be read")
    return p


def remove(uid: int, by: dict | None) -> None:
    u = get(uid)
    if not u:
        return
    if by and by["id"] == uid:
        raise ValueError("You can't remove yourself")
    if u["role"] == "owner" and _owners() <= 1:
        raise ValueError("You can't remove the only owner")
    with db.connect() as c:
        c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        c.execute("DELETE FROM users WHERE id=?", (uid,))


def _owners() -> int:
    return db.rows("SELECT COUNT(*) n FROM users WHERE role='owner' AND disabled=0")[0]["n"]


# ----------------------------------- sign-in -----------------------------------
_FAILS: dict[str, list[float]] = {}
LOCK_AFTER, LOCK_SECONDS = 5, 15 * 60


def _locked(key: str) -> int:
    now = time.time()
    fails = [t for t in _FAILS.get(key, []) if now - t < LOCK_SECONDS]
    _FAILS[key] = fails
    return int(LOCK_SECONDS - (now - fails[0])) if len(fails) >= LOCK_AFTER else 0


def _fail(key: str) -> None:
    now = time.time()
    if len(_FAILS) > 10_000:  # forget old entries so a flood of made-up names can't grow memory forever
        for k in [k for k, ts in _FAILS.items() if not ts or now - ts[-1] >= LOCK_SECONDS]:
            del _FAILS[k]
    _FAILS.setdefault(key, []).append(now)


class SignInError(Exception):
    pass


def login(username: str, password: str, ip: str) -> dict:
    """Step 1. Returns {"user"} when signed in, or {"ticket", ...} when a second step is needed (app/mfa.py)."""
    key = f"{ip}|{(username or '').lower()}"
    wait = _locked(key) or _locked(ip)
    if wait:
        raise SignInError(f"Too many tries. Wait {wait // 60 + 1} minutes and try again.")
    rows = db.rows("SELECT * FROM users WHERE username=? AND disabled=0", (str(username or "").strip(),))
    u = rows[0] if rows else None
    if not u or not check_password(password or "", u["pw_hash"]):
        if not u:
            check_password(password or "", hash_password("timing-equalizer"))
        _fail(key)
        _fail(ip)
        raise SignInError("Wrong username or password")
    _FAILS.pop(key, None)
    from . import mfa
    if mfa.enabled(f"user:{u['id']}"):
        return mfa.new_ticket(f"user:{u['id']}")
    return {"user": u}


def start_session(uid: int, agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    now = dt.datetime.now(dt.timezone.utc)
    with db.connect() as c:
        c.execute("INSERT INTO sessions (token_hash, user_id, expires, last_seen, agent) VALUES (?,?,?,?,?)",
                  (hashlib.sha256(token.encode()).hexdigest(), uid, (now + dt.timedelta(days=SESSION_DAYS)).isoformat(),
                   now.isoformat(), (agent or "")[:200]))
        c.execute("UPDATE users SET last_login=? WHERE id=?", (now.isoformat(timespec="seconds"), uid))
        c.execute("DELETE FROM sessions WHERE expires < ?", (now.isoformat(),))
    return token


def session_user(token: str | None) -> dict | None:
    if not token:
        return None
    h = hashlib.sha256(token.encode()).hexdigest()
    rows = db.rows("""SELECT u.*, s.expires, s.last_seen FROM sessions s JOIN users u ON u.id=s.user_id
                      WHERE s.token_hash=? AND u.disabled=0""", (h,))
    if not rows:
        return None
    u = rows[0]
    now = dt.datetime.now(dt.timezone.utc)
    if u["expires"] < now.isoformat():
        end_session(token)
        return None
    if not u["last_seen"] or (now - dt.datetime.fromisoformat(u["last_seen"])).total_seconds() > 3600:
        with db.connect() as c:  # slide the expiry forward at most once an hour
            c.execute("UPDATE sessions SET last_seen=?, expires=? WHERE token_hash=?",
                      (now.isoformat(), (now + dt.timedelta(days=SESSION_DAYS)).isoformat(), h))
    return u


def end_session(token: str | None, everywhere_for: int | None = None) -> None:
    with db.connect() as c:
        if token:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
        if everywhere_for:
            c.execute("DELETE FROM sessions WHERE user_id=?", (everywhere_for,))


# ------------------------- the shared STEWARD_PASSWORD -------------------------
def _shared_hash(token: str, secret: str) -> str:
    return hashlib.sha256(f"{token}|{secret}".encode()).hexdigest()


def shared_pw_hash() -> str | None:
    """A password set in the app (Profile, or a reset). When there is one it replaces STEWARD_PASSWORD."""
    r = db.rows("SELECT value FROM auth_store WHERE key='shared_pw_hash'")
    return r[0]["value"] if r and r[0]["value"] else None


def shared_password_set() -> bool:
    return bool(config.PASSWORD or shared_pw_hash())


def shared_secret(password: str, username: str = "") -> str:
    """What a shared session is tied to: changing STEWARD_USERNAME or STEWARD_PASSWORD signs everyone out."""
    return f"{username.lower()}\n{password}" if username else password


def current_shared_secret() -> str:
    """The secret shared sessions are tied to right now: the app-set password's hash, or STEWARD_PASSWORD."""
    return shared_secret(shared_pw_hash() or config.PASSWORD, config.USERNAME)


def shared_check(username: str, password: str, expected_user: str, expected_pw: str) -> bool:
    pw_ok = bool(expected_pw) and hmac.compare_digest((password or "").encode(), expected_pw.encode())
    user_ok = not expected_user or hmac.compare_digest((username or "").strip().lower().encode(), expected_user.lower().encode())
    return pw_ok and user_ok


def shared_ok(username: str, password: str) -> bool:
    """Checks the shared sign-in: the app-set password if there is one, else STEWARD_PASSWORD."""
    h = shared_pw_hash()
    if not h:
        return shared_check(username, password, config.USERNAME, config.PASSWORD)
    user_ok = not config.USERNAME or hmac.compare_digest((username or "").strip().lower().encode(), config.USERNAME.lower().encode())
    return check_password(password or "", h) and user_ok


def set_shared_password(new: str) -> None:
    """Replaces STEWARD_PASSWORD with a password set in the app, and signs everyone out."""
    _check_new_password(new, config.USERNAME)
    with db.connect() as c:
        c.execute("INSERT INTO auth_store (key, value) VALUES ('shared_pw_hash', ?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (hash_password(new),))
        c.execute("DELETE FROM shared_sessions")


def clear_shared_password() -> None:
    """Goes back to STEWARD_PASSWORD (python -m app.users reset-shared)."""
    with db.connect() as c:
        c.execute("DELETE FROM auth_store WHERE key='shared_pw_hash'")
        c.execute("DELETE FROM shared_sessions")


def login_shared(username: str, password: str, ip: str, agent: str = "") -> dict:
    """Sign-in with the shared password (and STEWARD_USERNAME, when set). Returns {"token"}, or
    {"ticket", ...} when two-step sign-in is on and a code is needed next."""
    key = f"shared|{ip}"
    wait = _locked(key)
    if wait:
        raise SignInError(f"Too many tries. Wait {wait // 60 + 1} minutes and try again.")
    if not shared_ok(username, password):
        _fail(key)
        raise SignInError("Wrong username or password" if config.USERNAME else "Wrong password")
    _FAILS.pop(key, None)
    from . import mfa
    if mfa.enabled("install"):
        return mfa.new_ticket("install")
    return {"token": new_shared_session(agent)}


def new_shared_session(agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    now = dt.datetime.now(dt.timezone.utc)
    with db.connect() as c:
        c.execute("INSERT INTO shared_sessions (token_hash, expires, last_seen, agent) VALUES (?,?,?,?)",
                  (_shared_hash(token, current_shared_secret()), (now + dt.timedelta(days=SESSION_DAYS)).isoformat(), now.isoformat(),
                   (agent or "")[:200]))
        c.execute("DELETE FROM shared_sessions WHERE expires < ?", (now.isoformat(),))
    return token


def shared_session_ok(token: str | None, password: str) -> bool:
    if not (token and password):
        return False
    h = _shared_hash(token, password)
    rows = db.rows("SELECT expires, last_seen FROM shared_sessions WHERE token_hash=?", (h,))
    now = dt.datetime.now(dt.timezone.utc)
    if not rows or rows[0]["expires"] < now.isoformat():
        return False
    if not rows[0]["last_seen"] or (now - dt.datetime.fromisoformat(rows[0]["last_seen"])).total_seconds() > 3600:
        with db.connect() as c:
            c.execute("UPDATE shared_sessions SET last_seen=?, expires=? WHERE token_hash=?",
                      (now.isoformat(), (now + dt.timedelta(days=SESSION_DAYS)).isoformat(), h))
    return True


def end_shared_session(token: str | None, password: str) -> None:
    if token and password:
        with db.connect() as c:
            c.execute("DELETE FROM shared_sessions WHERE token_hash=?", (_shared_hash(token, password),))


# ------------------------------ signed-in devices ------------------------------
# Every sign-in is its own token, so each phone, the Steward app and each browser shows up
# separately and can be signed out on its own without touching the others.
def device_name(agent: str | None) -> str:
    a = agent or ""
    if not a:
        return "Unknown device"
    os_ = ("iPhone" if "iPhone" in a else "iPad" if "iPad" in a else "Android" if "Android" in a else
           "Windows" if "Windows" in a else "Mac" if "Macintosh" in a or "Mac OS" in a else "Linux" if "Linux" in a else "")
    if "StewardApp" in a:
        return f"Steward app on {os_ or 'a phone'}"
    app = ("Edge" if "Edg/" in a else "Opera" if "OPR/" in a else "Firefox" if "Firefox/" in a else "Chrome" if "Chrome/" in a
           else "Safari" if "Safari/" in a else "")
    if not app:
        return f"Script or app ({a[:40]})"
    return f"{app} on {os_}" if os_ else app


def devices(u: dict | None, token: str | None) -> list[dict]:
    """The caller's sign-ins: their own personal sessions, or every shared-password session."""
    if u:
        cur = hashlib.sha256(token.encode()).hexdigest() if token else ""
        rows = db.rows("SELECT token_hash, created, last_seen, expires, agent FROM sessions WHERE user_id=? ORDER BY last_seen DESC", (u["id"],))
    else:
        cur = _shared_hash(token, current_shared_secret()) if token else ""
        rows = db.rows("SELECT token_hash, created, last_seen, expires, agent FROM shared_sessions ORDER BY last_seen DESC")
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return [{"id": r["token_hash"][:16], "name": device_name(r["agent"]), "app": "StewardApp" in (r["agent"] or ""),
             "created": r["created"], "last_seen": r["last_seen"], "current": r["token_hash"] == cur}
            for r in rows if r["expires"] >= now]


def end_device(u: dict | None, device_id: str) -> bool:
    """Sign out one device by the short id devices() shows."""
    if not device_id or len(device_id) != 16 or not all(ch in "0123456789abcdef" for ch in device_id):
        return False
    with db.connect() as c:
        if u:
            n = c.execute("DELETE FROM sessions WHERE user_id=? AND substr(token_hash,1,16)=?", (u["id"], device_id)).rowcount
        else:
            n = c.execute("DELETE FROM shared_sessions WHERE substr(token_hash,1,16)=?", (device_id,)).rowcount
    return n > 0


# --------------------------------- your account --------------------------------
def change_password(u: dict, current: str, new: str, keep_token: str | None) -> None:
    if not check_password(current or "", u["pw_hash"]):
        raise ValueError("Your current password isn't right")
    _check_new_password(new, u["username"])
    with db.connect() as c:
        c.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(new), u["id"]))
        keep = hashlib.sha256(keep_token.encode()).hexdigest() if keep_token else ""
        c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash != ?", (u["id"], keep))


# ------------------------------------ access -----------------------------------
# What each role may do, checked by the auth middleware in main.py.
OWNER_ONLY = ("/api/users", "/api/backup", "/api/token", "/api/demo", "/api/assistant/key", "/api/ledger/close/", "/api/license/")
ALWAYS_ALLOWED = ("/api/auth/", "/api/me")
READONLY_POST = ("/api/assistant/ask", "/api/events/tags")  # asking a question / reading tags changes nothing


def allowed(role: str, method: str, path: str) -> bool:
    if path.startswith(ALWAYS_ALLOWED):
        return True
    if role == "owner":
        return True
    if path.startswith(OWNER_ONLY):
        return False
    if role == "full":
        return True
    if method == "POST" and path in READONLY_POST:
        return True
    return method in ("GET", "HEAD")  # readonly: look and download (an accountant can pull the tax package), change nothing


def me(u: dict | None, mode: str) -> dict:
    return {"mode": mode, "user": _public(u) if u else None, "roles": ROLES}


# ------------------------------- command line ----------------------------------
def _cli() -> None:
    """python -m app.users reset <name>: new password, two-step sign-in off, signed out everywhere.
    For when the only owner is locked out. Run it on the server with Steward stopped."""
    import getpass
    import sys
    args = sys.argv[1:]
    if args == ["reset-shared"]:
        db.init()
        clear_shared_password()
        print("Done. The password set in Steward is gone; sign in with STEWARD_PASSWORD again.")
        return
    if args == ["shared-2fa-off"]:
        db.init()
        from . import mfa
        mfa.turn_off_all("install")
        print("Done. Two-step sign-in is off for the shared password. Turn it on again under Profile > Password and recovery.")
        return
    if len(args) != 2 or args[0] != "reset":
        print("usage: python -m app.users reset <name>")
        print("       Sets a new password, turns off two-step sign-in and signs that person out everywhere.")
        print("       python -m app.users reset-shared")
        print("       Without personal sign-ins: forgets a password set in Steward and goes back to STEWARD_PASSWORD.")
        print("       python -m app.users shared-2fa-off")
        print("       Without personal sign-ins: turns off two-step sign-in (lost phone and recovery codes).")
        sys.exit(2)
    db.init()
    row = db.rows("SELECT * FROM users WHERE username=?", (args[1],))
    if not row:
        names = ", ".join(r["username"] for r in db.rows("SELECT username FROM users ORDER BY id")) or "nobody yet"
        sys.exit(f"No one named {args[1]!r}. People: {names}")
    pw = getpass.getpass("New password: ")
    if pw != getpass.getpass("Again: "):
        sys.exit("Those didn't match.")
    try:
        _check_new_password(pw, row[0]["username"])
    except ValueError as e:
        sys.exit(str(e))
    with db.connect() as c:
        c.execute("UPDATE users SET pw_hash=?, totp_enabled=0, totp_secret_enc=NULL, totp_last=NULL, recovery=NULL, email_2fa=0, disabled=0 WHERE id=?",
                  (hash_password(pw), row[0]["id"]))
        c.execute("DELETE FROM sessions WHERE user_id=?", (row[0]["id"],))
    print(f"Done. {row[0]['username']} can sign in with the new password; set up two-step sign-in again under Settings.")


if __name__ == "__main__":
    _cli()
