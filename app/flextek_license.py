"""Drop-in license check for FlexTek apps (Steward and others).

Copy this one file into the app. It needs only the `cryptography` package, which Steward
already uses. The app embeds the server's public key, so a lease token can be checked offline:
nobody can forge or edit one without FlexTek's private key.

Usage:
    lic = LicenseClient(server="https://license.example.com", product="steward",
                        public_key=PUBLIC_KEY, data_dir=Path("/app/data"))
    lic.activate("FLX-....")        # once, when the customer enters their key
    status = lic.status()            # at startup; refreshes online when due, works offline
    if status.commercial: ...

The machine id is a random id saved in data_dir on first use, so it survives container
rebuilds that keep the data volume and is not tied to hardware details.
"""
from __future__ import annotations

import base64
import json
import platform
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

REFRESH_AFTER = 24 * 3600  # try to renew the lease once a day when online


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def verify(public_key: str, token: str) -> dict | None:
    try:
        body, sig = token.split(".")
        Ed25519PublicKey.from_public_bytes(_b64d(public_key)).verify(_b64d(sig), _b64d(body))
        return json.loads(_b64d(body))
    except (ValueError, InvalidSignature):
        return None


@dataclass
class LicenseStatus:
    licensed: bool
    tier: str = "noncommercial"
    customer: str = ""
    valid_until: int | None = None
    message: str = ""

    @property
    def commercial(self) -> bool:
        return self.licensed and self.tier == "commercial"


class LicenseError(Exception):
    pass


class LicenseClient:
    def __init__(self, server: str, product: str, public_key: str, data_dir: Path,
                 timeout: float = 10.0):
        self.server = server.rstrip("/")
        self.product = product
        self.public_key = public_key
        self.dir = Path(data_dir)
        self.timeout = timeout
        self.state_path = self.dir / "license.json"

    # ---- local state ----
    def machine_id(self) -> str:
        path = self.dir / "machine_id"
        if not path.exists():
            self.dir.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_hex(16))
        return path.read_text().strip()

    def _load(self) -> dict:
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, state: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state))

    # ---- server calls ----
    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(self.server + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "Accept": "application/json",
                                              # Cloudflare's Browser Integrity Check blocks the default
                                              # "Python-urllib" agent with a 403 (error 1010).
                                              "User-Agent": f"FlexTek-License-Client/1.1 ({self.product})"},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                detail = json.loads(raw).get("detail", str(e))
            except ValueError:
                # Not the license server's own answer: usually a proxy or Cloudflare page.
                detail = (f"The license server's proxy refused the request (HTTP {e.code}). "
                          "Check its Cloudflare security settings.") if e.code in (403, 429, 503) \
                    else f"The license server answered HTTP {e.code}."
            raise LicenseError(detail) from None

    def _accept(self, key: str, resp: dict) -> LicenseStatus:
        payload = verify(self.public_key, resp.get("token", ""))
        if not payload or payload.get("machine_id") != self.machine_id() \
                or payload.get("product") != self.product:
            raise LicenseError("The server's answer failed the signature check")
        self._save({"license_key": key, "token": resp["token"], "checked_at": int(time.time())})
        return self._from_payload(payload)

    def activate(self, license_key: str) -> LicenseStatus:
        key = license_key.strip().upper()
        resp = self._post("/v1/activate", {"license_key": key, "product": self.product,
                                           "machine_id": self.machine_id(),
                                           "machine_name": platform.node()[:100]})
        return self._accept(key, resp)

    def deactivate(self) -> None:
        state = self._load()
        if state.get("license_key"):
            try:
                self._post("/v1/deactivate", {"license_key": state["license_key"],
                                              "machine_id": self.machine_id()})
            finally:
                self.state_path.unlink(missing_ok=True)

    # ---- asking for a free key by email, from inside the app ----
    # The server emails a link; once the customer presses Confirm there, check_request() picks the
    # new key up with the saved secret and activates it here.
    @property
    def request_path(self) -> Path:
        return self.dir / "key_request.json"

    def pending_request(self) -> dict | None:
        try:
            req = json.loads(self.request_path.read_text())
        except (OSError, ValueError):
            return None
        if req.get("expires_at", 0) < time.time():
            self.request_path.unlink(missing_ok=True)
            return None
        return req

    def request_key(self, name: str, email: str, agree: bool) -> dict:
        resp = self._post("/v1/key-request", {"name": name, "email": email, "agree": agree,
                                              "product": self.product, "machine_name": platform.node()[:100]})
        req = {"request_id": resp["request_id"], "secret": resp["secret"], "email": email.strip().lower(),
               "expires_at": resp.get("expires_at") or int(time.time()) + 48 * 3600}
        self.dir.mkdir(parents=True, exist_ok=True)
        self.request_path.write_text(json.dumps(req))
        return req

    def cancel_request(self) -> None:
        self.request_path.unlink(missing_ok=True)

    def check_request(self) -> LicenseStatus | None:
        """None while still waiting; the new status once the key arrived and was activated."""
        req = self.pending_request()
        if not req:
            return None
        try:
            resp = self._post("/v1/key-request/status", {"request_id": req["request_id"], "secret": req["secret"]})
        except LicenseError:
            self.cancel_request()  # expired or unknown on the server
            raise
        if resp.get("status") != "ready" or not resp.get("license_key"):
            return None
        status = self.activate(resp["license_key"])
        self.cancel_request()
        return status

    # ---- the check apps call ----
    def _from_payload(self, p: dict) -> LicenseStatus:
        return LicenseStatus(True, p.get("tier", ""), p.get("customer", ""), p.get("valid_until"))

    def status(self, online: bool = True) -> LicenseStatus:
        state = self._load()
        token, key = state.get("token"), state.get("license_key")
        if not token:
            return LicenseStatus(False, message="No license entered")
        now = int(time.time())
        if online and now - state.get("checked_at", 0) > REFRESH_AFTER:
            try:
                resp = self._post("/v1/validate", {"license_key": key, "machine_id": self.machine_id()})
                return self._accept(key, resp)
            except LicenseError as e:
                # The server answered no (revoked, expired, machine removed): stop now.
                self.state_path.unlink(missing_ok=True)
                return LicenseStatus(False, message=str(e))
            except (OSError, ValueError):
                pass  # offline or server down: fall back to the saved lease below
        payload = verify(self.public_key, token)
        if not payload or payload.get("machine_id") != self.machine_id() \
                or payload.get("product") != self.product:
            return LicenseStatus(False, message="Saved license is not valid on this machine")
        if payload.get("valid_until", 0) < now:
            return LicenseStatus(False, message="License lease ran out. Connect to the internet to renew it.")
        return self._from_payload(payload)
