"""Vercel serverless entry point.

Filesystem Vercel read-only -> SQLite & upload dialihkan ke /tmp
(data reset setiap cold start; cocok untuk demo).

Rewrite Vercel mengirim PATH_INFO=/api/index.py/... ke function,
jadi prefix itu harus distrip sebelum masuk Flask.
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

from app import app as flask_app  # noqa: E402


class StripApiPrefix:
    """Hilangkan prefix /api/index(.py) dari PATH_INFO."""

    PREFIXES = ("/api/index.py", "/api/index")

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "/")
        for prefix in self.PREFIXES:
            if path == prefix:
                environ["PATH_INFO"] = "/"
                break
            if path.startswith(prefix + "/"):
                environ["PATH_INFO"] = path[len(prefix):]
                break
        return self.wsgi_app(environ, start_response)


app = StripApiPrefix(flask_app)
application = app  # alias untuk WSGI server lain
