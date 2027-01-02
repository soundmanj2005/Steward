import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("STEWARD_DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

# Plaid keys can also be set in Settings > Bank connections; see app/plaid.py for which wins
PLAID_CLIENT_ID = os.environ.get("PLAID_CLIENT_ID", "")
PLAID_SECRET = os.environ.get("PLAID_SECRET", "")
PLAID_ENV = os.environ.get("PLAID_ENV", "sandbox").lower()
RENTCAST_API_KEY = os.environ.get("RENTCAST_API_KEY", "")
PASSWORD = os.environ.get("STEWARD_PASSWORD", "")
# Optional username to go with STEWARD_PASSWORD. Set it and the sign-in page asks for both.
USERNAME = os.environ.get("STEWARD_USERNAME", "").strip()
# Set by the Docker image: the server is reachable from the network, so a password is mandatory
EXPOSED = os.environ.get("STEWARD_EXPOSED", "") == "1"
SYNC_HOUR = int(os.environ.get("STEWARD_SYNC_HOUR", "6") or 6)
DB_PATH = DATA_DIR / "steward.db"
KEY_PATH = DATA_DIR / "secret.key"
API_TOKEN_PATH = DATA_DIR / "api_token"
# Browser apps on other ports that may call the read-only API, comma separated
CORS_ORIGINS = [o.strip() for o in os.environ.get("STEWARD_CORS_ORIGINS", "").split(",") if o.strip()]

# Optional email for alerts (any SMTP server, e.g. Gmail with an app password)
SMTP_HOST = os.environ.get("STEWARD_SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("STEWARD_SMTP_PORT", "587") or 587)
SMTP_USER = os.environ.get("STEWARD_SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("STEWARD_SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("STEWARD_SMTP_FROM", "") or SMTP_USER

# Optional: Ask Steward (questions about your data, answered by Claude). Can also be set in Settings.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
