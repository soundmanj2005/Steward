"""Thin Plaid REST client (no SDK needed). Docs: https://plaid.com/docs/api/"""
import httpx

from . import config

HOSTS = {
    "sandbox": "https://sandbox.plaid.com",
    "production": "https://production.plaid.com",
}


class PlaidError(Exception):
    def __init__(self, body: dict):
        self.code = body.get("error_code", "UNKNOWN")
        self.body = body
        super().__init__(f"{self.code}: {body.get('error_message', '')}")


def _post(path: str, payload: dict) -> dict:
    if not config.plaid_configured():
        raise PlaidError({"error_code": "NOT_CONFIGURED",
                          "error_message": "Set PLAID_CLIENT_ID and PLAID_SECRET in .env"})
    url = HOSTS.get(config.PLAID_ENV, HOSTS["sandbox"]) + path
    body = {"client_id": config.PLAID_CLIENT_ID, "secret": config.PLAID_SECRET, **payload}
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
