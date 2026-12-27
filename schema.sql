-- ============================================================
--  SKEMA DATABASE: maintenance.db  (Divisi Maintenance & Spare Part)
--  Dijalankan oleh init_db.py
-- ============================================================
PRAGMA foreign_keys = ON;

-- 1. Pengguna / login ---------------------------------------
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    nama          TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('maintenance_manager','supervisor','foreman','maintenance_admin','technician'))
);

-- 2. Master mesin -------------------------------------------
CREATE TABLE master_mesin (
    kode_mesin            TEXT PRIMARY KEY,
    nama_mesin            TEXT NOT NULL,
    proses                TEXT,
    kapasitas             TEXT,
    lokasi                TEXT,
    status                TEXT NOT NULL DEFAULT 'SIAP OPERASI'
                          CHECK (status IN ('SIAP OPERASI','PERLU PERAWATAN','BREAKDOWN')),
    interval_servis_hari  INTEGER NOT NULL DEFAULT 30 CHECK (interval_servis_hari > 0),
    biaya_per_jam         INTEGER NOT NULL DEFAULT 0,   -- estimasi kerugian produksi per jam downtime (Rp)
    tgl_servis_terakhir   TEXT,          -- format YYYY-MM-DD
    tgl_servis_berikutnya TEXT,          -- format YYYY-MM-DD
    qr_code               TEXT,          -- nama file PNG di static/qr/
    keterangan            TEXT
);

-- 3. Komponen checklist LCH per mesin -----------------------
CREATE TABLE checklist_komponen (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kode_mesin TEXT NOT NULL REFERENCES master_mesin(kode_mesin) ON DELETE CASCADE,
    urutan     INTEGER NOT NULL,
    komponen   TEXT NOT NULL,
    standar    TEXT NOT NULL
);

-- 4. Master spare part --------------------------------------
CREATE TABLE master_spare_part (
    kode_part     TEXT PRIMARY KEY,
    nama_part     TEXT NOT NULL,
    satuan        TEXT NOT NULL,
    lokasi_rak    TEXT,
    stok_awal     INTEGER NOT NULL DEFAULT 0 CHECK (stok_awal >= 0),
    safety_stock  INTEGER NOT NULL DEFAULT 0,
    reorder_point INTEGER NOT NULL DEFAULT 0,
    lead_time_hari INTEGER NOT NULL DEFAULT 7,   -- estimasi hari pengiriman dari supplier
    harga_satuan  INTEGER NOT NULL DEFAULT 0,
    kode_mesin    TEXT REFERENCES master_mesin(kode_mesin),
    keterangan    TEXT
);

-- 5. Lembar Cek Harian: header + detail ---------------------
CREATE TABLE log_lch (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    no_dokumen   TEXT NOT NULL UNIQUE,            -- LCH/2026/12/001
    tanggal      TEXT NOT NULL,
    shift        TEXT NOT NULL,
    kode_mesin   TEXT NOT NULL REFERENCES master_mesin(kode_mesin),
    teknisi      TEXT NOT NULL,
    status_hasil TEXT NOT NULL CHECK (status_hasil IN ('SIAP OPERASI','PERLU PERAWATAN','BREAKDOWN')),
    catatan      TEXT,
    created_at   TEXT NOT NULL
);
CREATE TABLE log_lch_detail (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    lch_id   INTEGER NOT NULL REFERENCES log_lch(id) ON DELETE CASCADE,
    komponen TEXT NOT NULL,
    standar  TEXT,
    kondisi  TEXT NOT NULL CHECK (kondisi IN ('OK','NG')),
    tingkat  TEXT CHECK (tingkat IN ('RINGAN','BERAT')),   -- hanya bila NG
    temuan   TEXT
);

-- 6. Izin Kerja & LOTO --------------------------------------
CREATE TABLE izin_kerja (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    no_izin           TEXT NOT NULL UNIQUE,       -- IZK/2026/12/001
    tanggal           TEXT NOT NULL,
    kode_mesin        TEXT NOT NULL REFERENCES master_mesin(kode_mesin),
    jenis_pekerjaan   TEXT NOT NULL CHECK (jenis_pekerjaan IN ('Breakdown','Preventive','Terjadwal')),
    isolasi_listrik   INTEGER NOT NULL DEFAULT 0,
    isolasi_pneumatik INTEGER NOT NULL DEFAULT 0,
    gembok_terpasang  INTEGER NOT NULL DEFAULT 0,
    apd_lengkap       INTEGER NOT NULL DEFAULT 0,
    no_gembok         TEXT NOT NULL,
    foto_loto         TEXT,
    petugas           TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'MENUNGGU' CHECK (status IN ('MENUNGGU','AKTIF','SELESAI','BATAL')),
    disetujui_oleh    TEXT,
    tgl_disetujui     TEXT,
    waktu_selesai     TEXT
);

-- 7. Laporan Maintenance / Work Order -----------------------
CREATE TABLE log_lmt (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    no_lmt          TEXT NOT NULL UNIQUE,         -- LMt/2026/12/001
    tanggal         TEXT NOT NULL,
    kode_mesin      TEXT NOT NULL REFERENCES master_mesin(kode_mesin),
    ref_lch         TEXT,
    izin_id         INTEGER REFERENCES izin_kerja(id),
    jenis           TEXT NOT NULL CHECK (jenis IN ('Breakdown','Preventive','Terjadwal')),
    deskripsi       TEXT NOT NULL,
    akar_masalah    TEXT,
    tindakan        TEXT,
    downtime_menit  INTEGER NOT NULL DEFAULT 0 CHECK (downtime_menit >= 0),
    status          TEXT NOT NULL DEFAULT 'Open'
                    CHECK (status IN ('Open','In Progress','Waiting Part','Closed')),
    teknisi         TEXT NOT NULL,
    foto_bukti      TEXT,
    tgl_close       TEXT,
    handover_ke     TEXT,
    handover_catatan TEXT,
    handover_waktu  TEXT,
    created_at      TEXT NOT NULL
);

-- 8. Mutasi stok spare part ---------------------------------
--  MASUK / KELUAR: qty selalu positif.  ADJUSTMENT: qty bertanda (+/-).
CREATE TABLE mutasi_spare_part (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    tanggal        TEXT NOT NULL,
    no_dokumen     TEXT NOT NULL,                 -- BPB/..., RST/..., ADJ/...
    jenis          TEXT NOT NULL CHECK (jenis IN ('MASUK','KELUAR','ADJUSTMENT')),
    kode_part      TEXT NOT NULL REFERENCES master_spare_part(kode_part),
    qty            INTEGER NOT NULL CHECK (qty <> 0),
    harga_satuan   INTEGER NOT NULL DEFAULT 0,
    lmt_id         INTEGER REFERENCES log_lmt(id),
    kode_mesin     TEXT,
    oleh           TEXT,                          -- teknisi pengambil / petugas
    diserahkan_oleh TEXT,                         -- admin gudang (untuk BPB)
    keterangan     TEXT,
    created_at     TEXT NOT NULL
);

-- 9. Stock opname -------------------------------------------
CREATE TABLE stock_opname_part (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    no_opname      TEXT NOT NULL,                 -- SO/2026/12/001 (satu sesi opname)
    no_adjustment  TEXT NOT NULL UNIQUE,          -- ADJ/2026/12/001
    tgl_opname     TEXT NOT NULL,
    kode_part      TEXT NOT NULL REFERENCES master_spare_part(kode_part),
    stok_sistem    INTEGER NOT NULL,
    stok_fisik     INTEGER NOT NULL CHECK (stok_fisik >= 0),
    selisih        INTEGER NOT NULL,
    nilai_selisih  INTEGER NOT NULL,
    alasan         TEXT,
    disetujui_oleh TEXT,
    status_posting TEXT NOT NULL,
    mutasi_id      INTEGER REFERENCES mutasi_spare_part(id),
    dibuat_oleh    TEXT
);

-- 10. Foto upload (LOTO / bukti LMt) disimpan di DB agar persisten
CREATE TABLE foto_blob (
    nama TEXT PRIMARY KEY,
    mime TEXT NOT NULL,
    data BLOB NOT NULL
);

CREATE INDEX idx_lch_mesin   ON log_lch(kode_mesin, tanggal);
CREATE INDEX idx_lmt_mesin   ON log_lmt(kode_mesin, status);
CREATE INDEX idx_mutasi_part ON mutasi_spare_part(kode_part);
CREATE INDEX idx_mutasi_lmt  ON mutasi_spare_part(lmt_id);
