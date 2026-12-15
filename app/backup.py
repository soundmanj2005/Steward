"""Encrypted backups of everything in data/: the database, its encryption key, the API
token and your receipts.

A backup file (.stwbak) is a tar.gz sealed with AES-256-GCM under a key derived from your
passphrase with scrypt, so it is safe to keep on a cloud drive or a USB stick. Without the
passphrase it can't be opened, and nobody (including Steward) can recover a lost one.

  Download one any time:  Settings > Backups (owner only)
  Nightly, automatically: set STEWARD_BACKUP_PASSPHRASE in .env; files go to
                          STEWARD_BACKUP_DIR (default data/backups), keeping the newest
                          STEWARD_BACKUP_KEEP (default 14)
  Check one:              python -m app.backup verify steward-2026-11-24.stwbak
  Restore:                stop Steward, then python -m app.backup restore steward-2026-11-24.stwbak
"""
import datetime as dt
import getpass
import io
import json
import os
import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import config

MAGIC = b"STWBAK01"
MIN_PASSPHRASE = 10
BACKUP_DIR = Path(os.environ.get("STEWARD_BACKUP_DIR") or (config.DATA_DIR / "backups"))
KEEP = int(os.environ.get("STEWARD_BACKUP_KEEP", "14") or 14)
SKIP = {"backups", "pre-restore"}


class BackupError(Exception):
    pass


def _key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode())


def _archive(data_dir: Path) -> bytes:
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(fileobj=buf, mode="w:gz") as tar:
        db_copy = Path(tmp) / "steward.db"
        src = sqlite3.connect(data_dir / "steward.db")
        dst = sqlite3.connect(db_copy)
        with dst:
            src.backup(dst)  # a consistent copy even while Steward is running
        src.close()
        dst.close()
        tar.add(db_copy, arcname="steward.db")
        for p in sorted(data_dir.iterdir()):
            if p.name == "steward.db" or p.name.startswith("steward.db-") or p.name in SKIP or p.name.startswith("pre-restore"):
                continue
            if p.resolve() == BACKUP_DIR.resolve() or p.suffix == ".stwbak":
                continue
            tar.add(p, arcname=p.name)
        meta = json.dumps({"created": dt.datetime.now().isoformat(timespec="seconds"), "app": "steward", "format": 1}).encode()
        info = tarfile.TarInfo("backup.json")
        info.size = len(meta)
        tar.addfile(info, io.BytesIO(meta))
    return buf.getvalue()


def create(passphrase: str, data_dir: Path | None = None) -> bytes:
    if len(passphrase or "") < MIN_PASSPHRASE:
        raise BackupError(f"Use a passphrase of at least {MIN_PASSPHRASE} characters. Write it down somewhere safe: without it the backup can't be opened.")
    salt, nonce = os.urandom(16), os.urandom(12)
    sealed = AESGCM(_key(passphrase, salt)).encrypt(nonce, _archive(data_dir or config.DATA_DIR), MAGIC)
    return MAGIC + salt + nonce + sealed


def open_backup(blob: bytes, passphrase: str) -> bytes:
    if blob[:8] != MAGIC:
        raise BackupError("That isn't a Steward backup file")
    try:
        return AESGCM(_key(passphrase, blob[8:24])).decrypt(blob[24:36], blob[36:], MAGIC)
    except Exception:
        raise BackupError("Wrong passphrase, or the file is damaged")


def verify(blob: bytes, passphrase: str) -> dict:
    raw = open_backup(blob, passphrase)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        names = tar.getnames()
        meta = json.loads(tar.extractfile("backup.json").read()) if "backup.json" in names else {}
        with tempfile.TemporaryDirectory() as tmp:
            tar.extract("steward.db", tmp, filter="data")
            c = sqlite3.connect(Path(tmp) / "steward.db")
            ok = c.execute("PRAGMA integrity_check").fetchone()[0]
            counts = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("accounts", "transactions")}
            c.close()
    return {"created": meta.get("created"), "files": len(names), "receipts": sum(1 for n in names if n.startswith("receipts/")),
            "has_key": "secret.key" in names, "integrity": ok, **counts}


def restore(blob: bytes, passphrase: str, data_dir: Path | None = None) -> Path:
    """Moves the current data aside to data/pre-restore-<time> and unpacks the backup."""
    data_dir = data_dir or config.DATA_DIR
    raw = open_backup(blob, passphrase)
    aside = data_dir / f"pre-restore-{dt.datetime.now():%Y%m%d-%H%M%S}"
    aside.mkdir(parents=True)
    for p in list(data_dir.iterdir()):
        if p == aside or p.name in SKIP or p.name.startswith("pre-restore") or p.resolve() == BACKUP_DIR.resolve():
            continue
        p.rename(aside / p.name)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        tar.extractall(data_dir, filter="data")  # refuses absolute paths and ../ tricks
    (data_dir / "backup.json").unlink(missing_ok=True)
    for name in ("steward.db", "secret.key", "api_token"):
        if (data_dir / name).exists():
            os.chmod(data_dir / name, 0o600)
    return aside


def scheduled_passphrase() -> str:
    return os.environ.get("STEWARD_BACKUP_PASSPHRASE", "")


def run_scheduled() -> dict | None:
    """Nightly backup when STEWARD_BACKUP_PASSPHRASE is set; keeps the newest KEEP files."""
    pw = scheduled_passphrase()
    if not pw:
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    path = BACKUP_DIR / f"steward-{dt.datetime.now():%Y-%m-%d-%H%M}.stwbak"
    path.write_bytes(create(pw))
    os.chmod(path, 0o600)
    old = sorted(BACKUP_DIR.glob("steward-*.stwbak"))[:-KEEP] if KEEP > 0 else []
    for p in old:
        p.unlink()
    return {"file": path.name, "size": path.stat().st_size, "removed": len(old)}


def status() -> dict:
    files = sorted(BACKUP_DIR.glob("steward-*.stwbak"), reverse=True) if BACKUP_DIR.exists() else []
    return {"scheduled": bool(scheduled_passphrase()), "dir": str(BACKUP_DIR), "keep": KEEP,
            "files": [{"name": p.name, "size": p.stat().st_size,
                       "date": dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")} for p in files[:20]]}


def _cli(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("create", "verify", "restore"):
        print(__doc__)
        print("usage: python -m app.backup create OUT.stwbak | verify FILE.stwbak | restore FILE.stwbak")
        return 2
    cmd, path = argv[0], Path(argv[1])
    pw = os.environ.get("STEWARD_BACKUP_PASSPHRASE") or getpass.getpass("Backup passphrase: ")
    try:
        if cmd == "create":
            path.write_bytes(create(pw))
            print(f"wrote {path} ({path.stat().st_size:,} bytes)")
        elif cmd == "verify":
            print(json.dumps(verify(path.read_bytes(), pw), indent=2))
        else:
            info = verify(path.read_bytes(), pw)
            print(f"Backup from {info['created']}: {info['accounts']} accounts, {info['transactions']} transactions, {info['receipts']} receipts.")
            if input("Stop Steward first. Replace the current data with this backup? Type yes: ").strip().lower() != "yes":
                print("Nothing changed.")
                return 1
            aside = restore(path.read_bytes(), pw)
            print(f"Restored. Your previous data is in {aside}. Start Steward again.")
    except BackupError as e:
        print("error:", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
