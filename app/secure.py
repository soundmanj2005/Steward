"""Encrypts Plaid access tokens at rest. The key lives in data/secret.key (chmod 600)."""
import os

from cryptography.fernet import Fernet

from .config import KEY_PATH


def _fernet() -> Fernet:
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(Fernet.generate_key())
        os.chmod(KEY_PATH, 0o600)
    return Fernet(KEY_PATH.read_bytes())


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def api_token(regenerate: bool = False) -> str:
    """Bearer token other apps use for Steward's read-only API (data/api_token, chmod 600)."""
    import secrets
    from .config import API_TOKEN_PATH
    if regenerate or not API_TOKEN_PATH.exists():
        API_TOKEN_PATH.write_text("stw_" + secrets.token_urlsafe(32))
        os.chmod(API_TOKEN_PATH, 0o600)
    return API_TOKEN_PATH.read_text().strip()
