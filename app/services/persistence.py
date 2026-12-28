"""Durable state for hosts with an ephemeral disk (Render free, Fly, Spaces).

A free web service usually wipes its filesystem on every restart, which would
erase users, orders and codes. This module keeps a consistent snapshot of the
SQLite database in a *private* Hugging Face dataset and restores it before the
database is opened, so a restart behaves like nothing happened.

Enabled only when both AZD_BACKUP_REPO (e.g. "user/azadrah-data") and HF_TOKEN
are set; otherwise it is a no-op and the app keeps using the local file.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

from ..config import settings

log = logging.getLogger("azadrah.persistence")

REPO = os.getenv("AZD_BACKUP_REPO", "").strip()
TOKEN = os.getenv("HF_TOKEN", "").strip() or os.getenv("HUGGING_FACE_HUB_TOKEN", "").strip()
INTERVAL = int(os.getenv("AZD_BACKUP_SECONDS", "300") or 300)
FILE_NAME = "azadrah.db"

_stop = threading.Event()
_thread: threading.Thread | None = None


def db_path() -> Path | None:
    url = os.getenv("DATABASE_URL", "").strip()
    if url and not url.startswith("sqlite"):
        return None                      # Postgres is already durable
    return Path(settings.data_dir) / FILE_NAME


def enabled() -> bool:
    return bool(REPO and TOKEN and db_path())


_repo_ready = False


def _api():
    from huggingface_hub import HfApi        # imported lazily: optional dependency
    return HfApi(token=TOKEN)


def _ensure_repo() -> None:
    """The snapshot repo is created on first use, private by design."""
    global _repo_ready
    if _repo_ready:
        return
    _api().create_repo(REPO, repo_type="dataset", private=True, exist_ok=True)
    _repo_ready = True


def restore() -> bool:
    """Pull the last snapshot down before the database is opened."""
    if not enabled():
        return False
    target = db_path()
    assert target is not None
    if target.exists() and target.stat().st_size > 0:
        return False
    try:
        _ensure_repo()
        target.parent.mkdir(parents=True, exist_ok=True)
        downloaded = _api().hf_hub_download(REPO, FILE_NAME, repo_type="dataset",
                                           local_dir=str(target.parent))
        if Path(downloaded).resolve() != target.resolve():
            Path(downloaded).replace(target)
        for suffix in ("-wal", "-shm"):     # stale journals must never be reused
            side = target.with_name(target.name + suffix)
            if side.exists():
                side.unlink()
        log.info("persistence: restored %s (%.1f MB) from %s",
                 FILE_NAME, target.stat().st_size / 1e6, REPO)
        return True
    except Exception as exc:                # noqa: BLE001 - never block the boot
        log.info("persistence: no snapshot to restore (%s)", type(exc).__name__)
        return False


def snapshot() -> Path | None:
    """Consistent copy of the live database (WAL-safe) in a temp file."""
    source = db_path()
    if source is None or not source.exists():
        return None
    handle, raw = tempfile.mkstemp(suffix=".db")
    os.close(handle)
    tmp = Path(raw)
    tmp.unlink(missing_ok=True)             # VACUUM INTO refuses an existing file
    conn = sqlite3.connect(str(source), timeout=30)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("VACUUM INTO ?", (str(tmp),))
    finally:
        conn.close()
    return tmp


def backup_once() -> bool:
    if not enabled():
        return False
    tmp = snapshot()
    if tmp is None:
        return False
    try:
        _ensure_repo()
        _api().upload_file(path_or_fileobj=str(tmp), path_in_repo=FILE_NAME,
                           repo_id=REPO, repo_type="dataset",
                           commit_message=f"snapshot {time.strftime('%Y-%m-%d %H:%M:%S')}")
        log.info("persistence: snapshot uploaded (%.1f MB)", tmp.stat().st_size / 1e6)
        return True
    except Exception as exc:                # noqa: BLE001
        log.warning("persistence: upload failed (%s: %s)", type(exc).__name__, exc)
        return False
    finally:
        tmp.unlink(missing_ok=True)


def _loop() -> None:
    while not _stop.wait(INTERVAL):
        backup_once()


def start() -> None:
    global _thread
    if not enabled() or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="azadrah-backup", daemon=True)
    _thread.start()
    log.info("persistence: snapshot every %ss to %s", INTERVAL, REPO)


def stop() -> None:
    if not enabled():
        return
    _stop.set()
    backup_once()
