import db as dbapi

db = dbapi.connect_pg(dbapi.DATABASE_URL)
for r in db.execute("SELECT id,username,nama,role FROM users ORDER BY id").fetchall():
    print(r["id"], "|", r["username"], "|", r["nama"], "|", r["role"])
print("---")
try:
    cons = db.execute("""SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
                         WHERE conrelid='users'::regclass AND contype='c'""").fetchall()
    for c in cons:
        print(c["conname"], "->", c["pg_get_constraintdef"])
except Exception as e:
    print("constraint check:", e)
