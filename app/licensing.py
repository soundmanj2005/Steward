"""License key for this install, checked against the FlexTek License Server.

Steward is free for personal and noncommercial use under PolyForm Noncommercial 1.0.0. Everyone can
get a free key at the license server; tracking your own business's income and expenses is
allowed, making money from Steward itself (selling or hosting it) is not, and FlexTek doesn't offer
commercial licenses at this time. Keys are entered under Settings > License. The check runs
offline against FlexTek's public key and renews about once a day when the server is reachable.

STEWARD_LICENSE_SERVER and STEWARD_LICENSE_PUBLIC_KEY override the built-in values, for testing
against your own license server.
"""
import os

from . import config
from .flextek_license import LicenseClient, LicenseError, LicenseStatus

# FlexTek's live License Server and its Ed25519 public key (from GET /v1/public-key).
# The public key is safe to publish; the matching private key stays on the server.
DEFAULT_SERVER = "https://licensing.soundmanj.xyz"
DEFAULT_PUBLIC_KEY = "KHbSK4WjbKwW-nrgiW_Sh73U5CKQIbdYs6c_nPb7qZU"

SERVER = os.environ.get("STEWARD_LICENSE_SERVER", DEFAULT_SERVER).strip()
PUBLIC_KEY = os.environ.get("STEWARD_LICENSE_PUBLIC_KEY", DEFAULT_PUBLIC_KEY).strip()


def configured() -> bool:
    return bool(SERVER and PUBLIC_KEY)


def client() -> LicenseClient:
    return LicenseClient(server=SERVER, product="steward", public_key=PUBLIC_KEY,
                         data_dir=config.DATA_DIR / "license", timeout=5.0)


def _public(s: LicenseStatus) -> dict:
    return {"configured": configured(), "licensed": s.licensed, "commercial": s.commercial,
            "tier": s.tier if s.licensed else "noncommercial", "customer": s.customer,
            "valid_until": s.valid_until, "expires_at": s.expires_at, "message": s.message}


_OFFLINE = ("Couldn't reach the FlexTek license server. Check this server's internet connection "
            "and try again.")


def request_key(name: str, email: str, agree: bool) -> dict:
    """Get a free key from the license server for this name and email and turn it on (Settings > License)."""
    if not configured():
        raise ValueError("Licensing isn't set up in this build yet.")
    name, email = " ".join((name or "").split()), (email or "").strip()
    if not name:
        raise ValueError("Enter your name.")
    if "@" not in email:
        raise ValueError("Enter your email address.")
    if not agree:
        raise ValueError("Please agree to the Terms of Service and Privacy Policy first.")
    try:
        c = client()
        out = _public(c.request_key(name, email, True))
        # Shown once in Settings so they can keep a copy of their new key.
        return {**out, "license_key": c._load().get("license_key", "")}
    except LicenseError as e:
        raise ValueError(str(e)) from None
    except OSError:
        raise ValueError(_OFFLINE) from None


def status() -> dict:
    if not configured():
        return _public(LicenseStatus(False, message="Licensing isn't set up in this build yet."))
    return _public(client().status())


def activate(key: str) -> dict:
    if not configured():
        raise ValueError("Licensing isn't set up in this build yet.")
    key = (key or "").strip()
    if not key:
        raise ValueError("Enter a license key.")
    try:
        return _public(client().activate(key))
    except LicenseError as e:
        raise ValueError(str(e)) from None
    except OSError:
        raise ValueError(_OFFLINE) from None


def deactivate() -> dict:
    if configured():
        try:
            client().deactivate()
        except (LicenseError, OSError):
            # The local license is removed either way; the slot can be freed by FlexTek if needed.
            pass
    return status()
