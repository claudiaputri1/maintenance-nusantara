"""TEMP DEBUG: return environ info mentah."""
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


def app(environ, start_response):
    keys = ["PATH_INFO", "SCRIPT_NAME", "RAW_URI", "REQUEST_URI", "HTTP_X_VERCEL_REWRITE",
            "HTTP_X_FORWARDED_PREFIX", "QUERY_STRING"]
    body = "\n".join(f"{k}={environ.get(k)!r}" for k in keys).encode()
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [body]


application = app
