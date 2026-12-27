"""init_db.py — membuat maintenance.db, mengisi data awal, dan membuat QR Code mesin.

Pemakaian:
    python init_db.py            # buat database baru (gagal bila sudah ada)
    python init_db.py --reset    # hapus database lama lalu buat ulang + data contoh

Data mengacu pada Maintenance_Mesin_Cup_Plastik_v3.xlsx (data contoh/fiktif).
Hal yang TIDAK ada di Excel (interval servis, tanggal servis, standar checklist
mesin TH02 & EXT01, akun login) adalah ASUMSI agar aplikasi bisa didemokan.
"""
import os
import sqlite3
import sys

from werkzeug.security import generate_password_hash

import db as dbapi
import qrutil

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "maintenance.db")

USERS = [
    ("rega@cupnusa.com",     "rega201",  "Rega Dhani Prabowo",   "maintenance_manager"),
    ("husnul@cupnusa.com",   "husnul205","Husnul Khotimah",     "supervisor"),
    ("claudia@cupnusa.com",  "claud206", "Claudia Putri",        "maintenance_admin"),
    ("hayyan@cupnusa.com",   "hayyan202","Hayyan Achmadan",      "foreman"),
    ("endah@cupnusa.com",    "endah203", "Endah Sulistyowati",   "technician"),
    ("ilyas@cupnusa.com",    "ilyas204", "Yanuar Ilyas Pratama", "technician"),
]

# kode, nama, proses, kapasitas, lokasi, status, interval(hari), servis_terakhir, servis_berikutnya, ket
MESIN = [
    ("MSN-TH01", "Thermoforming Line 1", "Pencetakan Cup PP/PET", "12.000 pcs/shift",
     "Lantai Produksi A", "SIAP OPERASI", 30, "2026-11-12", "2026-12-12", "Mesin cetak cup utama"),
    ("MSN-TH02", "Thermoforming Line 2", "Pencetakan Cup PS/PP", "10.000 pcs/shift",
     "Lantai Produksi A", "SIAP OPERASI", 30, "2026-11-18", "2026-12-18", "Mesin cetak cup cadangan/kedua"),
    ("MSN-EXT01", "Extruder Sheet PP 01", "Pembuatan Lembaran Plastik", "1.500 kg/shift",
     "Area Ekstrusi", "SIAP OPERASI", 30, "2026-11-01", "2026-12-01", "Mengolah biji plastik menjadi sheet"),
]

_TH = [
    ("Motor Penggerak Utama", "Suara halus, suhu < 60°C"),
    ("Heater Pemanas Plastik", "Suhu stabil 160°C – 170°C"),
    ("Sistem Pneumatik / Angin", "Tekanan angin 5,5 – 6,0 Bar"),
    ("{MOLD}", "Bersih, tidak ada kerak plastik"),
    ("Pisau Potong (Trimming)", "Tajam, hasil potong bibir rapi"),
    ("Sistem Pelumasan & Oli", "Level oli di garis batas aman"),
    ("Sensor & Emergency Stop", "Berfungsi responsif saat diuji"),
]
CHECKLIST = {
    "MSN-TH01": [(k.replace("{MOLD}", "Cetakan (Mold) Cup 16 oz"), s) for k, s in _TH],
    "MSN-TH02": [(k.replace("{MOLD}", "Cetakan (Mold) Cup 12 oz"), s) for k, s in _TH],
    "MSN-EXT01": [
        ("Motor Screw & Gearbox", "Suara halus, suhu < 70°C"),
        ("Heater Barrel & Die", "Suhu tiap zona stabil sesuai setpoint"),
        ("Thermocouple / Sensor Suhu", "Pembacaan sesuai termometer acuan"),
        ("Sistem Hidrolik & Filter Oli", "Tekanan normal, tidak ada rembesan"),
        ("Sistem Pendingin (Cooling Roll)", "Aliran air lancar, suhu roll normal"),
        ("Hopper & Feeder Biji Plastik", "Bersih, aliran material lancar"),
        ("Sensor & Emergency Stop", "Berfungsi responsif saat diuji"),
    ],
}

# kode, nama, satuan, rak, stok_awal, safety, rop, harga, mesin, ket
PARTS = [
    ("SP-01", "Mata Pisau Trimming Cup", "set", "Gudang Gabungan (Rak MNT-A1)", 4, 1, 2, 450000, "MSN-TH01", "Pisau pemotong bibir cup"),
    ("SP-02", "Seal Valve Pneumatik", "pcs", "Gudang Gabungan (Rak MNT-A2)", 8, 2, 4, 65000, "MSN-TH01", "Seal katup angin tekanan tinggi"),
    ("SP-03", "Elemen Heater Thermoform", "pcs", "Gudang Gabungan (Rak MNT-B1)", 4, 1, 2, 320000, "MSN-TH01", "Pemanas blok cetakan"),
    ("SP-04", "Thermocouple Sensor Tipe K", "pcs", "Gudang Gabungan (Rak MNT-B2)", 5, 1, 2, 125000, "MSN-EXT01", "Sensor pengukur suhu pemanas"),
    ("SP-06", "Filter Oli Hidrolik", "pcs", "Gudang Gabungan (Rak MNT-C2)", 3, 1, 2, 180000, "MSN-EXT01", "Filter sirkulasi oli hidrolik"),
]

# Riwayat contoh (dari Log_LCH, Log_LMt, Bukti_Ambil_Part, Stock_Opname_Part)
LCH_SEED = [  # no, tgl, mesin, teknisi, status, NG{komponen: (tingkat, temuan)}
    ("LCH/2026/11/001", "2026-11-21", "MSN-TH01", "Endah Sulistyowati", "PERLU PERAWATAN",
     {"Pisau Potong (Trimming)": ("RINGAN", "Mulai tumpul, buat LMt terjadwal")}),
    ("LCH/2026/11/002", "2026-11-21", "MSN-TH02", "Endah Sulistyowati", "SIAP OPERASI", {}),
    ("LCH/2026/11/003", "2026-11-21", "MSN-EXT01", "Yanuar Ilyas Pratama", "BREAKDOWN",
     {"Heater Barrel & Die": ("BERAT", "Suhu zona 2 fluktuatif")}),
]
# no_lmt, tgl, mesin, ref_lch, jenis, deskripsi, akar, tindakan, downtime, teknisi, part, qty, BPB
LMT_SEED = [
    ("LMt/2026/11/001", "2026-11-21", "MSN-TH01", "LCH/2026/11/001", "Terjadwal",
     "Hasil potongan bibir cup 16 oz mulai berserabut tipis akibat keausan mata pisau trimming.",
     "Umur pakai mata pisau trimming melewati batas operasi.",
     "Mengganti 1 set mata pisau trimming baru, menyetel kelurusan mold, uji coba cetak 20 pcs (hasil rapi).",
     45, "Endah Sulistyowati", "SP-01", 1, "BPB/2026/11/001"),
    ("LMt/2026/11/002", "2026-11-21", "MSN-EXT01", "LCH/2026/11/003", "Breakdown",
     "Suhu zona 2 heater barrel fluktuatif, mesin dihentikan.",
     "Thermocouple zona 2 rusak (pembacaan tidak stabil).",
     "Mengganti thermocouple tipe K, kalibrasi ulang setpoint, uji jalan.",
     60, "Yanuar Ilyas Pratama", "SP-04", 1, "BPB/2026/11/002"),
    ("LMt/2026/11/003", "2026-11-18", "MSN-TH02", None, "Terjadwal",
     "Penggantian seal valve pneumatik terjadwal (angin bocor halus).",
     "Seal getas karena umur pakai.", "Mengganti 2 seal valve pneumatik, tes tekanan 6 Bar.",
     30, "Endah Sulistyowati", "SP-02", 2, "BPB/2026/11/003"),
    ("LMt/2026/11/005", "2026-11-12", "MSN-TH01", None, "Preventive",
     "Preventive maintenance bulanan Thermoforming Line 1.",
     "Penjadwalan rutin (interval 30 hari).", "Penggantian 1 elemen heater, pembersihan dan pelumasan.",
     50, "Endah Sulistyowati", "SP-03", 1, "BPB/2026/11/004"),
]


TABLES = ["users", "checklist_komponen", "log_lch_detail", "log_lch", "izin_kerja",
          "log_lmt", "mutasi_spare_part", "stock_opname_part", "master_spare_part",
          "master_mesin", "foto_blob"]


def build(reset: bool = False):
    if dbapi.DATABASE_URL:
        db = dbapi.connect_pg(dbapi.DATABASE_URL)
        schema_file = "schema_pg.sql"
        if reset:
            for t in TABLES:
                db.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    else:
        if os.path.exists(DB_PATH):
            if not reset:
                sys.exit("maintenance.db sudah ada. Jalankan 'python init_db.py --reset' untuk membuat ulang.")
            os.remove(DB_PATH)
        db = sqlite3.connect(DB_PATH)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        schema_file = "schema.sql"

    with open(os.path.join(BASE, schema_file), encoding="utf-8") as f:
        sql = f.read()
    if dbapi.is_pg(db):
        for stmt in sql.split(";"):
            if stmt.strip():
                db.execute(stmt)
    else:
        db.executescript(sql)

    # users
    for u, pw, nama, role in USERS:
        db.execute("INSERT INTO users(username,password_hash,nama,role) VALUES (?,?,?,?)",
                   (u, generate_password_hash(pw), nama, role))

    # mesin + QR + checklist
    for m in MESIN:
        qr_file = qrutil.make_qr(m[0])
        db.execute("""INSERT INTO master_mesin(kode_mesin,nama_mesin,proses,kapasitas,lokasi,status,
                      interval_servis_hari,tgl_servis_terakhir,tgl_servis_berikutnya,keterangan,qr_code)
                      VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (*m, qr_file))
        for i, (komp, std) in enumerate(CHECKLIST[m[0]], start=1):
            db.execute("INSERT INTO checklist_komponen(kode_mesin,urutan,komponen,standar) VALUES (?,?,?,?)",
                       (m[0], i, komp, std))

    # spare part
    for p in PARTS:
        db.execute("""INSERT INTO master_spare_part(kode_part,nama_part,satuan,lokasi_rak,stok_awal,
                      safety_stock,reorder_point,harga_satuan,kode_mesin,keterangan)
                      VALUES (?,?,?,?,?,?,?,?,?,?)""", p)

    harga = {p[0]: p[7] for p in PARTS}

    # riwayat LCH
    for no, tgl, mesin, tek, status, ng in LCH_SEED:
        cur = db.execute("""INSERT INTO log_lch(no_dokumen,tanggal,shift,kode_mesin,teknisi,status_hasil,catatan,created_at)
                            VALUES (?,?,?,?,?,?,?,?)""",
                         (no, tgl, "Shift 1 (07.00 WIB)", mesin, tek, status, None, tgl + " 07:30:00"))
        lid = cur.lastrowid
        for row in db.execute("SELECT komponen,standar FROM checklist_komponen WHERE kode_mesin=? ORDER BY urutan",
                              (mesin,)).fetchall():
            komp, std = row["komponen"], row["standar"]
            if komp in ng:
                tingkat, temuan = ng[komp]
                db.execute("INSERT INTO log_lch_detail(lch_id,komponen,standar,kondisi,tingkat,temuan) VALUES (?,?,?,?,?,?)",
                           (lid, komp, std, "NG", tingkat, temuan))
            else:
                db.execute("INSERT INTO log_lch_detail(lch_id,komponen,standar,kondisi,tingkat,temuan) VALUES (?,?,?,?,?,?)",
                           (lid, komp, std, "OK", None, "Normal"))

    # riwayat LMt (semua sudah Closed) + BPB
    for (no, tgl, mesin, ref, jenis, desk, akar, tind, dt, tek, part, qty, bpb) in LMT_SEED:
        cur = db.execute("""INSERT INTO log_lmt(no_lmt,tanggal,kode_mesin,ref_lch,jenis,deskripsi,akar_masalah,tindakan,
                            downtime_menit,status,teknisi,tgl_close,handover_ke,handover_catatan,handover_waktu,created_at)
                            VALUES (?,?,?,?,?,?,?,?,?,'Closed',?,?,?,?,?,?)""",
                         (no, tgl, mesin, ref, jenis, desk, akar, tind, dt, tek, tgl + " 15:00:00",
                          "Operator Produksi", "Mesin sudah diuji dan siap dipakai.", tgl + " 15:10:00", tgl + " 08:00:00"))
        db.execute("""INSERT INTO mutasi_spare_part(tanggal,no_dokumen,jenis,kode_part,qty,harga_satuan,lmt_id,kode_mesin,
                      oleh,diserahkan_oleh,keterangan,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (tgl, bpb, "KELUAR", part, qty, harga[part], cur.lastrowid, mesin, tek, "Claudia Putri",
                    f"Pemakaian untuk {no}", tgl + " 08:30:00"))

    # restock + hasil opname 18/11 (sesuai Excel)
    db.execute("""INSERT INTO mutasi_spare_part(tanggal,no_dokumen,jenis,kode_part,qty,harga_satuan,oleh,keterangan,created_at)
                  VALUES ('2026-11-25','PO-MNT/2611/01','MASUK','SP-01',3,450000,'Claudia Putri','Restock dari supplier','2026-11-25 09:00:00')""")
    for i, (part, sistem, fisik, alasan) in enumerate(
            [("SP-01", 4, 2, "Mata pisau cadangan kurang 1 set"), ("SP-04", 5, 4, "Thermocouple cadangan kurang 1 pcs")], start=1):
        sel = fisik - sistem
        adj = f"ADJ/2026/11/{i:03d}"
        cur = db.execute("""INSERT INTO mutasi_spare_part(tanggal,no_dokumen,jenis,kode_part,qty,harga_satuan,oleh,keterangan,created_at)
                            VALUES ('2026-11-18',?,'ADJUSTMENT',?,?,?,'Claudia Putri',?,'2026-11-18 16:00:00')""",
                         (adj, part, sel, harga[part], "Stock opname: " + alasan))
        db.execute("""INSERT INTO stock_opname_part(no_opname,no_adjustment,tgl_opname,kode_part,stok_sistem,stok_fisik,selisih,
                      nilai_selisih,alasan,disetujui_oleh,status_posting,mutasi_id,dibuat_oleh)
                      VALUES ('SO/2026/11/001',?,'2026-11-18',?,?,?,?,?,?,'Kepala Gudang','Sudah diposting',?,'Claudia Putri')""",
                   (adj, part, sistem, fisik, sel, sel * harga[part], alasan, cur.lastrowid))

    db.commit()
    db.close()
    if dbapi.is_pg(db):
        print(f"OK  -> PostgreSQL ({dbapi.DATABASE_URL.split('@')[-1]})")
    else:
        print(f"OK  -> {DB_PATH}")
    print("QR  -> static/qr/ :", ", ".join(m[0] + ".png" for m in MESIN))
    print("Akun demo:", ", ".join(f"{u}/{pw}" for u, pw, _, _ in USERS))


if __name__ == "__main__":
    reset = "--reset" in sys.argv
    if dbapi.DATABASE_URL and reset and "--reset-pg" not in sys.argv:
        sys.exit("DATABASE_URL terisi (PostgreSQL/Supabase). Reset database live butuh flag --reset-pg.")
    build(reset=reset)
