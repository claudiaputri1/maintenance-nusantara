import db as dbapi

db = dbapi.connect_pg(dbapi.DATABASE_URL)
for r in db.execute("SELECT username, substr(password_hash,1,40) ph, length(password_hash) len FROM users ORDER BY id").fetchall():
    print(r["username"], "| len:", r["len"], "|", r["ph"])
