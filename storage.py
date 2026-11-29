"""Optional off-site copy of the SQLite database in Supabase Storage (free plan).

Free hosting (Render free) wipes the local disk when the app sleeps. With SUPABASE_URL and
SUPABASE_SECRET_KEY set, the app downloads its database on start-up and uploads a fresh copy
a few seconds after every change, so edits survive restarts. Without them it simply runs locally.
"""
import datetime as dt
import hashlib
import os
import sqlite3
import tempfile
import threading

import httpx

from . import db

URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SECRET_KEY", "") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
BUCKET = os.environ.get("SUPABASE_BUCKET", "risa-data")
OBJECT = os.environ.get("SUPABASE_OBJECT", "risa.db")
DELAY_SECONDS = 3

_status = {"configured": bool(URL and KEY), "last_restore": None, "last_backup": None, "last_error": None}
_lock = threading.Lock()
_timer = None


def configured():
    return _status["configured"]


def status():
    return dict(_status)


def _headers():
    h = {"apikey": KEY}
    if KEY.startswith("eyJ"):            # legacy service_role keys are JWTs and also go in Authorization
        h["Authorization"] = f"Bearer {KEY}"
    return h


def _now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_sync = {"remote_hash": None, "dirty": False, "gen": 0}


def _download():
    """Return the saved database bytes, or None if there is none (or it cannot be read)."""
    last = None
    for path in (f"/storage/v1/object/authenticated/{BUCKET}/{OBJECT}", f"/storage/v1/object/{BUCKET}/{OBJECT}"):
        try:
            r = httpx.get(URL + path, headers=_headers(), timeout=30)
        except httpx.HTTPError as e:
            last = f"download failed: {type(e).__name__}"
            continue
        if r.status_code == 200 and r.content[:16].startswith(b"SQLite format 3"):
            return r.content
        last = f"download returned HTTP {r.status_code}"
    _status["last_error"] = None if last and ("404" in last or "400" in last) else last
    return None


def _install(data):
    """Replace the local database with downloaded bytes (atomic rename; requests open fresh connections)."""
    os.makedirs(db.DATA_DIR, exist_ok=True)
    tmp = db.DB_PATH + ".incoming"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, db.DB_PATH)
    _sync["remote_hash"] = hashlib.sha256(data).hexdigest()
    _status.update(last_restore=_now(), last_error=None)


def restore():
    """At start-up: download the saved database if there is no local one. Returns True if restored."""
    if not configured() or os.path.exists(db.DB_PATH):
        return False
    data = _download()
    if data is None:
        return False
    _install(data)
    return True


def refresh_if_stale():
    """Before a change: if this copy has no unsaved edits and the saved copy is newer (for example another
    instance saved during a redeploy overlap), load the saved copy first so its edits are not overwritten."""
    if not configured() or _sync["dirty"] or _sync["remote_hash"] is None:
        return False
    with _lock:
        data = _download()
        if data is None or hashlib.sha256(data).hexdigest() == _sync["remote_hash"]:
            return False
        _install(data)
        return True


def backup_now(only_if_dirty=False):
    """Upload a consistent snapshot of the database (SQLite online backup, then one POST with upsert)."""
    if not configured() or not os.path.exists(db.DB_PATH):
        return False
    if only_if_dirty and not _sync["dirty"]:
        return False                      # nothing new here: never overwrite a newer saved copy with stale data
    with _lock:
        gen = _sync["gen"]
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
        tmp.close()
        try:
            src = sqlite3.connect(db.DB_PATH)
            dst = sqlite3.connect(tmp.name)
            with dst:
                src.backup(dst)
            src.close()
            dst.close()
            with open(tmp.name, "rb") as f:
                data = f.read()
            r = httpx.post(f"{URL}/storage/v1/object/{BUCKET}/{OBJECT}",
                           headers={**_headers(), "x-upsert": "true", "Content-Type": "application/octet-stream"},
                           content=data, timeout=60)
            if r.status_code >= 300:
                _status["last_error"] = f"upload returned HTTP {r.status_code}: {r.text[:200]}"
                return False
            _sync["remote_hash"] = hashlib.sha256(data).hexdigest()
            if _sync["gen"] == gen:      # no edit arrived while uploading
                _sync["dirty"] = False
            _status.update(last_backup=_now(), last_error=None)
            return True
        except (httpx.HTTPError, sqlite3.Error, OSError) as e:
            _status["last_error"] = f"upload failed: {type(e).__name__}: {e}"
            return False
        finally:
            os.unlink(tmp.name)


def schedule_backup():
    """Debounced: many quick edits produce one upload a few seconds after the last one."""
    global _timer
    if not configured():
        return
    _sync["dirty"] = True
    _sync["gen"] += 1
    if _timer is not None:
        _timer.cancel()
    _timer = threading.Timer(DELAY_SECONDS, backup_now)
    _timer.daemon = True
    _timer.start()
