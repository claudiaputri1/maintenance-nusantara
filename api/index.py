"""Vercel serverless entry point.

Filesystem Vercel read-only -> SQLite & upload dialihkan ke /tmp
(data reset setiap cold start; cocok untuk demo).
"""
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

if os.environ.get("VERCEL"):
    tmp = "/tmp"
    db_tmp = os.path.join(tmp, "maintenance.db")
    if not os.path.exists(db_tmp):
        os.makedirs(tmp, exist_ok=True)
        shutil.copy(os.path.join(BASE, "maintenance.db"), db_tmp)
    os.environ["DB_PATH"] = db_tmp
    os.environ.setdefault("UPLOAD_DIR", os.path.join(tmp, "uploads"))

from app import app  # noqa: E402

application = app  # alias untuk WSGI server lain
