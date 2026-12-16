"""Migrasi satu kali: constraint role users -> 5 role baru + remap data lama."""
import db as dbapi

db = dbapi.connect_pg(dbapi.DATABASE_URL)
db.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check")
db.execute("UPDATE users SET role='technician' WHERE role='teknisi'")
db.execute("UPDATE users SET role='maintenance_admin' WHERE role='admin_gudang'")
db.execute("UPDATE users SET role='maintenance_manager' WHERE username='admin'")
db.execute("""ALTER TABLE users ADD CONSTRAINT users_role_check
              CHECK (role IN ('maintenance_manager','supervisor','foreman','maintenance_admin','technician'))""")
for r in db.execute("SELECT username,nama,role FROM users ORDER BY id").fetchall():
    print(r["username"], "|", r["nama"], "|", r["role"])
print("OK")
