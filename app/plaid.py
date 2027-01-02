"""Thin Plaid REST client (no SDK needed). Docs: https://plaid.com/docs/api/

Keys come from two places: PLAID_CLIENT_ID / PLAID_SECRET / PLAID_ENV (.env, or the Docker,
Unraid and TrueNAS settings), or Settings > Bank connections in the app. Both end up in one
saved copy in Steward's database (data folder), with the secret encrypted, so the app shows the
keys and they survive the container being recreated.

Which one wins: the most recent change. At start, keys in the environment that differ from the
ones last copied from it replace the saved keys. Keys saved in the app stay until the
environment's keys are changed again, so editing the Docker template later still takes effect.
"""
import hashlib
import json

import httpx

from . import config, db, secure

HOSTS = {
    "sandbox": "https://sandbox.plaid.com",
    "production": "https://production.plaid.com",
}


class PlaidError(Exception):
    def __init__(self, body: dict):
        self.code = body.get("error_code", "UNKNOWN")
        self.body = body
        super().__init__(f"{self.code}: {body.get('error_message', '')}")


# ------------------------------------------------------------------ keys
SETTING = "plaid_keys"   # {"client_id", "secret_enc", "env", "env_fp", "source"}


def _env_keys() -> dict | None:
    if not (config.PLAID_CLIENT_ID and config.PLAID_SECRET):
        return None
    env = config.PLAID_ENV if config.PLAID_ENV in HOSTS else "sandbox"
    return {"client_id": config.PLAID_CLIENT_ID.strip(), "secret": config.PLAID_SECRET.strip(), "env": env}


def _fingerprint(k: dict) -> str:
    return hashlib.sha256(f"{k['client_id']}|{k['secret']}|{k['env']}".encode()).hexdigest()


def _saved() -> dict | None:
    r = db.rows("SELECT value FROM settings WHERE key=?", (SETTING,))
    return json.loads(r[0]["value"]) if r else None


def _write(value: dict | None) -> None:
    with db.connect() as c:
        if value is None:
            c.execute("DELETE FROM settings WHERE key=?", (SETTING,))
        else:
            c.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (SETTING, json.dumps(value)))


def adopt_env() -> None:
    """Copies Plaid keys from the environment into the saved keys when they're new or changed."""
    env = _env_keys()
    if not env:
        return
    saved = _saved() or {}
    fp = _fingerprint(env)
    if saved.get("env_fp") == fp:
        return  # same keys as last time: whatever is saved (maybe edited in the app) stands
    _write({"client_id": env["client_id"], "secret_enc": secure.encrypt(env["secret"]), "env": env["env"],
            "env_fp": fp, "source": "environment"})


def keys() -> dict | None:
    """{client_id, secret, env} in use, or None when none are set."""
    s = _saved()
    if s and s.get("client_id") and s.get("secret_enc"):
        try:
            return {"client_id": s["client_id"], "secret": secure.decrypt(s["secret_enc"]),
                    "env": s.get("env") if s.get("env") in HOSTS else "sandbox"}
        except Exception:
            pass  # secret.key was replaced: fall back to the environment
    return _env_keys()


def configured() -> bool:
    return keys() is not None


def env() -> str:
    k = keys()
    return k["env"] if k else (config.PLAID_ENV if config.PLAID_ENV in HOSTS else "sandbox")


def key_status() -> dict:
    k, s = keys(), _saved() or {}
    envk = _env_keys()
    return {
        "configured": bool(k),
        "client_id": k["client_id"] if k else "",
        "secret_hint": ("…" + k["secret"][-4:]) if k else None,
        "env": env(),
        # where the keys in use came from: "environment" (.env / Docker) or "settings" (typed in the app)
        "source": (s.get("source") or "settings") if s.get("secret_enc") else ("environment" if envk else None),
        "env_set": bool(envk),
        "env_differs": bool(envk and k and _fingerprint(envk) != _fingerprint(k)),
        "linked": db.rows("SELECT COUNT(*) AS n FROM items WHERE COALESCE(is_demo,0)=0")[0]["n"],
    }


def _check(client_id: str, secret: str, env_: str) -> None:
    """Asks Plaid whether the keys work, without linking anything."""
    try:
        r = httpx.post(HOSTS[env_] + "/institutions/get", timeout=20, json={
            "client_id": client_id, "secret": secret, "count": 1, "offset": 0, "country_codes": ["US"]})
    except httpx.HTTPError:
        raise ValueError("Couldn't reach Plaid to check the keys. Check the server's internet connection and try again.")
    if r.status_code == 200:
        return
    try:
        d = r.json()
    except ValueError:
        d = {}
    if d.get("error_type") == "INVALID_INPUT" or d.get("error_code") in ("INVALID_API_KEYS", "INVALID_SECRET", "INVALID_CLIENT_ID"):
        raise ValueError(f"Plaid didn't accept those keys for {env_}. Each environment has its own secret: "
                         "copy the one for the environment you picked from dashboard.plaid.com > Developers > Keys.")
    raise ValueError(f"Plaid said: {d.get('error_message') or r.status_code}")


def test_keys() -> dict:
    """Checks the keys in use with Plaid without changing anything."""
    k = keys()
    if not k:
        raise ValueError("No Plaid keys are set yet. Enter them above and press Check and save.")
    _check(k["client_id"], k["secret"], k["env"])
    return {"ok": True, "env": k["env"]}


def save_keys(body: dict) -> dict:
    """Saves keys typed in Settings. A blank secret keeps the one already saved."""
    cur = keys() or {}
    client_id = str(body.get("client_id") or "").strip()
    secret = str(body.get("secret") or "").strip() or cur.get("secret", "")
    env_ = str(body.get("env") or "sandbox").strip().lower()
    if env_ not in HOSTS:
        raise ValueError("Pick sandbox or production")
    if not client_id or not secret:
        raise ValueError("Enter both the client ID and the secret")
    if len(client_id) > 64 or len(secret) > 64 or " " in client_id + secret:
        raise ValueError("Those don't look like Plaid keys. Copy them from dashboard.plaid.com > Developers > Keys.")
    _check(client_id, secret, env_)
    envk = _env_keys()
    _write({"client_id": client_id, "secret_enc": secure.encrypt(secret), "env": env_,
            # keep the environment's fingerprint so a restart doesn't put its old keys back
            "env_fp": _fingerprint(envk) if envk else None, "source": "settings"})
    return key_status()


def remove_keys() -> dict:
    """Forgets the keys typed in Settings. Keys set in the environment are saved and used again."""
    _write(None)
    adopt_env()
    return key_status()


def _post(path: str, payload: dict) -> dict:
    k = keys()
    if not k:
        raise PlaidError({"error_code": "NOT_CONFIGURED",
                          "error_message": "Add your Plaid keys under Settings > Bank connections"})
    url = HOSTS[k["env"]] + path
    body = {"client_id": k["client_id"], "secret": k["secret"], **payload}
    r = httpx.post(url, json=body, timeout=60)
    data = r.json()
    if r.status_code != 200:
        raise PlaidError(data)
    return data


def link_token(access_token: str | None = None) -> str:
    payload = {
        "user": {"client_user_id": "steward-local-user"},
        "client_name": "Steward",
        "country_codes": ["US"],
        "language": "en",
    }
    if access_token:  # update mode: re-authenticate an existing connection
        payload["access_token"] = access_token
    else:
        payload["products"] = ["transactions"]
        # Brokerages and 401(k)s also share holdings; banks without them just skip it
        payload["optional_products"] = ["investments"]
        payload["transactions"] = {"days_requested": 730}
    return _post("/link/token/create", payload)["link_token"]


def exchange(public_token: str) -> tuple[str, str]:
    d = _post("/item/public_token/exchange", {"public_token": public_token})
    return d["access_token"], d["item_id"]


def sandbox_public_token(institution_id: str = "ins_109508") -> str:
    """Creates a test connection without the Link UI (sandbox only)."""
    return _post("/sandbox/public_token/create", {
        "institution_id": institution_id,
        "initial_products": ["transactions"],
        "options": {"override_username": "user_transactions_dynamic"},
    })["public_token"]


def item(access_token: str) -> dict:
    return _post("/item/get", {"access_token": access_token})["item"]


def institution_name(access_token: str, inst_id: str | None = None) -> str:
    inst_id = inst_id or item(access_token).get("institution_id")
    if not inst_id:
        return "Bank"
    try:
        return _post("/institutions/get_by_id", {"institution_id": inst_id, "country_codes": ["US"]})["institution"]["name"]
    except PlaidError:
        return inst_id


def accounts(access_token: str) -> list[dict]:
    return _post("/accounts/get", {"access_token": access_token})["accounts"]


def transactions_sync(access_token: str, cursor: str | None):
    """Yields pages of {added, modified, removed, next_cursor}."""
    while True:
        payload = {"access_token": access_token, "count": 500,
                   "options": {"include_personal_finance_category": True}}
        if cursor:
            payload["cursor"] = cursor
        d = _post("/transactions/sync", payload)
        yield d
        cursor = d["next_cursor"]
        if not d["has_more"]:
            break


def holdings(access_token: str) -> dict:
    return _post("/investments/holdings/get", {"access_token": access_token})


def remove_item(access_token: str) -> None:
    _post("/item/remove", {"access_token": access_token})
