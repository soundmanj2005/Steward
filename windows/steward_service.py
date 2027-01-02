"""Starts Steward for the Windows service (run by steward-service.exe, see steward-service.xml).

Reads the settings files in %ProgramData%\\Steward before Steward itself loads:
  installer.env  written by the installer each time it runs (address, port, network password)
  steward.env    your own settings (Plaid keys, email, ...), the same names as .env.example
A setting in installer.env wins over the same one in steward.env.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # C:\Program Files\Steward
sys.path.insert(0, str(HERE))
HOME = Path(os.environ.get("STEWARD_HOME") or Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Steward")


def _read(path: Path) -> dict:
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if v:
            out[k.strip()] = v
    return out


def main() -> None:
    settings = _read(HOME / "steward.env")
    settings.update(_read(HOME / "installer.env"))
    for k, v in settings.items():
        os.environ.setdefault(k, v)
    os.environ.setdefault("STEWARD_DATA_DIR", str(HOME / "data"))
    host = os.environ.get("STEWARD_HOST", "127.0.0.1")
    port = int(os.environ.get("STEWARD_PORT", "8090") or 8090)
    if host not in ("127.0.0.1", "localhost", "::1"):
        # Reachable from other devices, so Steward insists on a password (same rule as Docker)
        os.environ["STEWARD_EXPOSED"] = "1"
    os.chdir(HERE)

    import uvicorn
    uvicorn.run("app.main:app", host=host, port=port, proxy_headers=False)


if __name__ == "__main__":
    main()
