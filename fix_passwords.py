"""Hash password plain-text yang tersimpan di users.password_hash menjadi Werkzeug hash."""
import db as dbapi
from werkzeug.security import generate_password_hash

db = dbapi.connect_pg(dbapi.DATABASE_URL)
rows = db.execute("SELECT id, username, password_hash FROM users").fetchall()
for r in rows:
    plain = r["password_hash"]
    if plain.startswith("scrypt:"):
        print(r["username"], "-> sudah hash, skip")
        continue
    db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(plain), r["id"]))
    print(r["username"], "-> di-hash")
print("OK")
