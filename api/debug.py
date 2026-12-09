"""Debug: return PATH_INFO mentah untuk melihat apa yang Vercel kirim."""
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
    body = ("PATH_INFO=%r SCRIPT_NAME=%r RAW_URI=%r REQUEST_URI=%r" % (
        environ.get("PATH_INFO"), environ.get("SCRIPT_NAME"),
        environ.get("RAW_URI"), environ.get("REQUEST_URI"))).encode()
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [body]


application = app
