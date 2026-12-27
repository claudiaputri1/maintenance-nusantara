"""Migrasi revisi: kolom baru + status izin MENUNGGU di PostgreSQL/Supabase.

Jalankan SEKALI terhadap database produksi sebelum deploy kode baru:
    set DATABASE_URL=postgresql://...   (Windows)
    python migrate_revisi.py

Idempotent: aman dijalankan berulang (cek information_schema dulu).
Untuk SQLite lokal tidak perlu — init_db.py --reset membuat schema terbaru.
"""
import db as dbapi

db = dbapi.connect_pg(dbapi.DATABASE_URL)


def col_exists(table, col):
    return db.execute("""SELECT 1 FROM information_schema.columns
                         WHERE table_name=%s AND column_name=%s""", (table, col)).fetchone() is not None


def constraint_exists(table, name):
    return db.execute("""SELECT 1 FROM information_schema.table_constraints
                         WHERE table_name=%s AND constraint_name=%s""", (table, name)).fetchone() is not None


# master_mesin.biaya_per_jam  (untuk estimasi biaya downtime)
if not col_exists("master_mesin", "biaya_per_jam"):
    db.execute("ALTER TABLE master_mesin ADD COLUMN biaya_per_jam INTEGER NOT NULL DEFAULT 0")
    print("master_mesin.biaya_per_jam ditambah")

# master_spare_part.lead_time_hari  (untuk ROP ideal)
if not col_exists("master_spare_part", "lead_time_hari"):
    db.execute("ALTER TABLE master_spare_part ADD COLUMN lead_time_hari INTEGER NOT NULL DEFAULT 7")
    print("master_spare_part.lead_time_hari ditambah")

# izin_kerja: approval supervisor
if not col_exists("izin_kerja", "disetujui_oleh"):
    db.execute("ALTER TABLE izin_kerja ADD COLUMN disetujui_oleh TEXT")
    db.execute("ALTER TABLE izin_kerja ADD COLUMN tgl_disetujui TEXT")
    print("izin_kerja.disetujui_oleh/tgl_disetujui ditambah")

# status izin_kerja: tambah 'MENUNGGU' ke CHECK constraint (jika ada)
if constraint_exists("izin_kerja", "izin_kerja_status_check"):
    db.execute("ALTER TABLE izin_kerja DROP CONSTRAINT izin_kerja_status_check")
    db.execute("""ALTER TABLE izin_kerja ADD CONSTRAINT izin_kerja_status_check
                  CHECK (status IN ('MENUNGGU','AKTIF','SELESAI','BATAL'))""")
    print("constraint status izin_kerja diperbarui (+'MENUNGGU')")

db.commit()
print("Migrasi selesai.")
