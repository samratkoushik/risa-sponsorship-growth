"""Optional off-site copy of the SQLite database in Supabase Storage (free plan).

Free hosting (Render free) wipes the local disk when the app sleeps. With SUPABASE_URL and
SUPABASE_SECRET_KEY set, the app downloads its database on start-up and uploads a fresh copy
a few seconds after every change, so edits survive restarts. Without them it simply runs locally.
"""
import datetime as dt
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


def restore():
    """Download the saved database if there is no local one. Returns True if a copy was restored."""
    if not configured() or os.path.exists(db.DB_PATH):
        return False
    os.makedirs(db.DATA_DIR, exist_ok=True)
    last = None
    for path in (f"/storage/v1/object/authenticated/{BUCKET}/{OBJECT}", f"/storage/v1/object/{BUCKET}/{OBJECT}"):
        try:
            r = httpx.get(URL + path, headers=_headers(), timeout=30)
        except httpx.HTTPError as e:
            last = f"download failed: {type(e).__name__}"
            continue
        if r.status_code == 200 and r.content[:16].startswith(b"SQLite format 3"):
            with open(db.DB_PATH, "wb") as f:
                f.write(r.content)
            _status.update(last_restore=_now(), last_error=None)
            return True
        last = f"download returned HTTP {r.status_code}"
        if r.status_code in (400, 404):  # nothing saved yet (first run) or wrong path; try the other form
            continue
    _status["last_error"] = None if last and ("404" in last or "400" in last) else last
    return False


def backup_now():
    """Upload a consistent snapshot of the database (SQLite online backup, then one POST with upsert)."""
    if not configured() or not os.path.exists(db.DB_PATH):
        return False
    with _lock:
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
    if _timer is not None:
        _timer.cancel()
    _timer = threading.Timer(DELAY_SECONDS, backup_now)
    _timer.daemon = True
    _timer.start()
