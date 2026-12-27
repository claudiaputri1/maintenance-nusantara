# Panduan Membangun Aplikasi Web Maintenance & Spare Part
**Pabrik Cup Plastik — Flask + SQLite + HTML/CSS/JavaScript native**

Panduan ini menjelaskan *apa* yang dibangun, *mengapa* dirancang begitu, dan *urutan* mengerjakannya dari nol sampai bisa diuji di browser. Kode lengkapnya sudah ada di folder proyek; baca panduan ini sambil membuka file yang disebut.

> **Catatan data.** Mesin, spare part, stok awal, format LCH/LMt/BPB/Opname mengacu pada `Maintenance_Mesin_Cup_Plastik_v3.xlsx` (data contoh/fiktif). Hal yang **tidak ada di Excel** dan saya **asumsikan** supaya aplikasi bisa didemokan: interval servis (30 hari), tanggal servis terakhir/berikutnya, daftar komponen checklist untuk TH02 & EXT01 (TH01 diambil dari Form_LCH), serta akun login. Semuanya ada di `init_db.py` dan mudah diganti.

---

## 0. Ringkasan Fitur

| # | Modul | Intinya |
|---|-------|---------|
| 1 | Dashboard | Status semua mesin, notifikasi breakdown, PM mendekati/terlambat (≤ 7 hari), rekap downtime, peringatan stok ≤ ROP + saran order |
| 2 | Scan QR & Detail Mesin | Scanner kamera (html5-qrcode) + input manual; profil, status, jadwal PM, part terkait, riwayat, tombol aksi cepat |
| 3 | LCH | Checklist OK/NG per komponen; NG **otomatis** mengubah status mesin |
| 4 | Izin Kerja & LOTO | Checklist K3, no. gembok, foto bukti — **wajib** sebelum LMt dibuat |
| 5 | LMt / Work Order | Open → In Progress → Waiting Part → Closed; ambil part (terbit No. BPB); handover; tutup tiket mengembalikan mesin ke SIAP OPERASI |
| 6 | Gudang | Stok otomatis, cegah stok minus, restock, riwayat mutasi, stock opname |
| 7 | Export | Excel (openpyxl) & PDF (reportlab) + halaman cetak (print view) |

---

## 1. Rancangan Teknis

### 1.1 Struktur Folder

```
maintenance_app/
├── app.py              # backend Flask: semua route + aturan bisnis
├── exports.py          # pembuat Excel (openpyxl) & PDF (reportlab)
├── qrutil.py           # pembuat QR Code (qrcode + pillow)
├── init_db.py          # membuat maintenance.db + data awal + file QR
├── schema.sql          # definisi tabel (DDL)
├── requirements.txt    # daftar library
├── maintenance.db      # (dibuat oleh init_db.py)
├── tests/test_flow.py  # uji otomatis seluruh alur
├── static/
│   ├── css/style.css   # tampilan
│   ├── js/app.js       # JS umum (checklist LCH, hitung opname, dsb.)
│   ├── js/html5-qrcode.min.js   # library scanner (disimpan lokal, tanpa CDN)
│   ├── qr/             # PNG QR tiap mesin (dibuat init_db.py)
│   └── uploads/        # foto bukti LOTO & perbaikan
├── templates/          # halaman HTML (Jinja2)
└── docs/PANDUAN.md     # file ini
```

### 1.2 DFD (Data Flow Diagram)

**Level 0 — Diagram Konteks**

```mermaid
flowchart LR
    T([Teknisi Maintenance]) -->|LCH, izin LOTO, LMt, ambil part, foto| S((Sistem Maintenance & Spare Part))
    G([Admin Gudang]) -->|restock, stock opname, serah part| S
    P([Operator / Produksi]) -->|terima handover| S
    V([Supervisor]) -->|monitoring, persetujuan| S
    S -->|status mesin, jadwal PM, tiket| T
    S -->|stok, ROP, saran order, BPB, BA opname| G
    S -->|dashboard, laporan Excel/PDF| V
    S -->|mesin siap operasi + handover| P
```

**Level 1 — Proses Utama**

```mermaid
flowchart TB
    T([Teknisi]) --> P1[1.0 Scan QR / Pilih Mesin]
    P1 -->|kode mesin| D1[(master_mesin)]
    T --> P2[2.0 Isi LCH]
    P2 --> D2[(log_lch + detail)]
    P2 -->|status otomatis| D1
    T --> P3[3.0 Izin Kerja & LOTO]
    P3 --> D3[(izin_kerja)]
    T --> P4[4.0 LMt / Work Order]
    D3 -->|izin AKTIF wajib| P4
    P4 --> D4[(log_lmt)]
    P4 -->|tutup tiket: SIAP OPERASI, PM maju| D1
    P4 --> P5[5.0 Ambil Spare Part]
    P5 -->|cek stok, terbit BPB| D5[(mutasi_spare_part)]
    G([Admin Gudang]) --> P6[6.0 Restock]
    P6 --> D5
    G --> P7[7.0 Stock Opname]
    P7 --> D6[(stock_opname_part)]
    P7 -->|adjustment| D5
    D1 & D2 & D4 & D5 & D6 --> P8[8.0 Dashboard & Export]
    P8 --> V([Supervisor])
```

### 1.3 ERD (Entity Relationship Diagram)

```mermaid
erDiagram
    users {
        int id PK
        text username
        text password_hash
        text nama
        text role
    }
    master_mesin ||--o{ checklist_komponen : "punya"
    master_mesin ||--o{ master_spare_part : "terkait"
    master_mesin ||--o{ log_lch : "dicek"
    master_mesin ||--o{ izin_kerja : "diisolasi"
    master_mesin ||--o{ log_lmt : "diperbaiki"
    log_lch ||--|{ log_lch_detail : "berisi"
    izin_kerja ||--o| log_lmt : "mengizinkan"
    log_lmt ||--o{ mutasi_spare_part : "memakai (BPB)"
    master_spare_part ||--o{ mutasi_spare_part : "bergerak"
    master_spare_part ||--o{ stock_opname_part : "dihitung"
    stock_opname_part |o--o| mutasi_spare_part : "memposting adjustment"
    master_mesin {
        text kode_mesin PK
        text nama_mesin
        text proses
        text kapasitas
        text lokasi
        text status
        int interval_servis_hari
        text tgl_servis_terakhir
        text tgl_servis_berikutnya
        text qr_code
    }
    checklist_komponen {
        int id PK
        text kode_mesin FK
        text komponen
        text standar
    }
    master_spare_part {
        text kode_part PK
        text nama_part
        text satuan
        text lokasi_rak
        int stok_awal
        int safety_stock
        int reorder_point
        int harga_satuan
        text kode_mesin FK
    }
    log_lch {
        int id PK
        text no_dokumen
        text tanggal
        text kode_mesin FK
        text status_hasil
    }
    log_lch_detail {
        int id PK
        int lch_id FK
        text komponen
        text kondisi
        text tingkat
        text temuan
    }
    izin_kerja {
        int id PK
        text no_izin
        text kode_mesin FK
        text no_gembok
        text foto_loto
        text status
    }
    log_lmt {
        int id PK
        text no_lmt
        text kode_mesin FK
        int izin_id FK
        text jenis
        text status
        int downtime_menit
        text handover_ke
    }
    mutasi_spare_part {
        int id PK
        text no_dokumen
        text jenis
        text kode_part FK
        int qty
        int lmt_id FK
    }
    stock_opname_part {
        int id PK
        text no_opname
        text no_adjustment
        text kode_part FK
        int stok_sistem
        int stok_fisik
        int selisih
        int nilai_selisih
        int mutasi_id FK
    }
```

**Dua keputusan desain yang perlu dipahami:**

1. **`log_lch` dipecah jadi header + detail.** Satu LCH memuat banyak komponen. Header (`log_lch`) menyimpan tanggal/mesin/hasil, detail (`log_lch_detail`) menyimpan tiap baris OK/NG. Ini bentuk normal (relasi 1–N) dan lebih rapi daripada satu baris per komponen seperti di Excel.
2. **Stok tidak disimpan, tapi dihitung.** Kolom stok tidak ada di `master_spare_part`. Stok selalu dihitung dari `stok_awal` + riwayat `mutasi_spare_part`. Hasilnya selalu konsisten dan tiap perubahan punya jejak audit:

   `Stok = Stok Awal + Σ MASUK − Σ KELUAR ± Σ ADJUSTMENT`

### 1.4 Flowchart Alur Kerja

```mermaid
flowchart TD
    A([Mulai]) --> B[Scan QR / pilih mesin]
    B --> C[Isi LCH: tiap komponen OK / NG]
    C --> D{Ada NG?}
    D -- Tidak --> Z1([Mesin tetap SIAP OPERASI])
    D -- Ya, ringan --> E1[Status: PERLU PERAWATAN]
    D -- Ya, berat --> E2[Status: BREAKDOWN]
    E1 --> F
    E2 --> F[Terbitkan Izin Kerja & LOTO]
    F --> G{Semua poin K3 dicentang,<br/>no. gembok & foto ada?}
    G -- Tidak --> F
    G -- Ya --> H[Buat LMt - status Open]
    H --> I[Kerjakan: In Progress]
    I --> J{Butuh spare part?}
    J -- Ya --> K{Qty ≤ stok?}
    K -- Tidak --> L[Ditolak / Waiting Part, tunggu restock]
    L --> K
    K -- Ya --> M[Terbit No. BPB, stok berkurang]
    M --> N
    J -- Tidak --> N[Isi akar masalah, tindakan, downtime, foto]
    N --> O[Handover ke operator produksi]
    O --> P[Tutup tiket - Closed]
    P --> Q[Mesin SIAP OPERASI, LOTO SELESAI]
    Q --> R{Jenis = Preventive?}
    R -- Ya --> S[Tanggal servis berikutnya = hari ini + interval]
    R -- Tidak --> T([Selesai])
    S --> T
```

---

## 2. Langkah-Langkah dari Setup sampai Pengcodingan

### Langkah 1 — Persiapan Lingkungan

**Prasyarat:** Python 3.10 atau lebih baru (disarankan dari python.org, bukan dari MSYS2).

**Linux / macOS / Git Bash**
```bash
cd maintenance_app
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
```

**Windows PowerShell**
```powershell
cd maintenance_app
py -m venv venv
venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Library yang dipasang: `flask` (web), `qrcode` + `pillow` (membuat gambar QR & memvalidasi foto), `openpyxl` (Excel), `reportlab` (PDF).

**Mengatasi kendala yang sering muncul di Windows / MSYS2**

| Gejala | Penyebab & solusi |
|--------|-------------------|
| `'python' is not recognized` / `pip` tidak ditemukan | Python belum masuk PATH. Pasang ulang dengan mencentang **"Add python.exe to PATH"**, atau pakai launcher `py` (`py -m pip ...`). |
| Selalu pakai `python -m pip`, bukan `pip` | Menjamin pip yang dipakai sesuai Python yang aktif; ini menyelesaikan sebagian besar masalah PATH. |
| PowerShell: *"running scripts is disabled"* saat `Activate.ps1` | Jalankan sekali: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, lalu aktifkan ulang venv. |
| `error: externally-managed-environment` | Python sistem melarang pip global. Selalu pakai **venv** (langkah di atas). |
| Di MSYS2, venv punya folder `bin/` bukan `Scripts/`, atau instalasi pillow gagal *build* | Python MSYS2 berbeda dari Python Windows. Paling mudah: gunakan Python Windows (python.org) di PowerShell. Jika tetap di MSYS2: `pacman -S mingw-w64-ucrt-x86_64-python-pillow` lalu buat venv dengan `--system-site-packages`. |
| `pip` tidak bisa unduh (proxy/kampus) | `python -m pip install --proxy http://alamat:port -r requirements.txt` atau pakai hotspot. |

### Langkah 2 — Membuat Database & QR Code (`init_db.py`)

```bash
python init_db.py            # pertama kali
python init_db.py --reset    # hapus & buat ulang (data kembali ke contoh)
```

Isi `init_db.py` (urutannya penting):

1. Membaca `schema.sql` → membuat 10 tabel (`users`, `master_mesin`, `checklist_komponen`, `master_spare_part`, `log_lch`, `log_lch_detail`, `izin_kerja`, `log_lmt`, `mutasi_spare_part`, `stock_opname_part`).
2. Mengisi akun, 3 mesin, checklist, 5 spare part.
3. **Membuat QR Code:** untuk tiap mesin memanggil `qrutil.make_qr(kode)` → file `static/qr/MSN-TH01.png`, dst. Isi QR cukup kode mesin (`MSN-TH01`).
4. Memasukkan riwayat contoh dari Excel (LCH, LMt, BPB, restock, opname) agar dashboard langsung terisi dan stok awalnya cocok: SP-01=4, SP-02=6, SP-03=3, SP-04=3, SP-06=3.

> Ingin QR berisi URL (supaya kamera bawaan HP langsung membuka halaman)? Set `QR_BASE_URL` sebelum `init_db.py`, mis. `QR_BASE_URL=https://mnt.pabrik.local python init_db.py --reset`. Scanner di aplikasi mengerti kedua bentuk.

Akun demo: `rega@cupnusa.com/rega201` (maintenance manager), `husnul@cupnusa.com/husnul205` (supervisor), `claudia@cupnusa.com/claud206` (maintenance admin), `hayyan@cupnusa.com/hayyan202` (foreman), `endah@cupnusa.com/endah203` & `ilyas@cupnusa.com/ilyas204` (teknisi). **Ganti sebelum dipakai sungguhan.**

### Langkah 3 — Pengcodingan Bertahap

Anda boleh membaca kode sesuai tahap berikut. Tiap tahap *berdiri sendiri* dan bisa diuji.

#### Tahap 1 — Pondasi & QR

| Yang dikerjakan | File / fungsi |
|-----------------|---------------|
| Koneksi database per-request & transaksi aman | `app.py`: `get_db()`, `tx()` |
| Login & peran (supervisor / teknisi / admin gudang) | `wajib_login()` (hook `before_request`), `roles()` |
| Template dasar & menu | `templates/base.html`, `static/css/style.css` |
| Dashboard | route `/` → `dashboard.html` |
| Daftar & detail mesin, jadwal PM | `mesin_list`, `mesin_detail`, fungsi `pm_info()` |
| QR Code | `qrutil.py`, route `/qr/<kode>.png`, label cetak `/mesin/qr-sheet` |
| Halaman scan | `templates/scan.html` (html5-qrcode), `api_mesin()` |

Dua potongan kunci:

*Transaksi atomik* — `BEGIN IMMEDIATE` mengunci database untuk penulis lain sehingga dua orang tidak bisa mengambil part terakhir secara bersamaan:
```python
@contextmanager
def tx(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
```

*Scanner* — hasil scan bisa `MSN-TH01` atau `https://.../mesin/MSN-TH01`; JavaScript mengambil bagian paling akhir, memvalidasi lewat `/api/mesin/<kode>`, lalu pindah halaman:
```javascript
function ekstrakKode(teks) {
  let t = String(teks).trim().split(/[?#]/)[0].replace(/\/+$/, "");
  return t.split("/").pop().toUpperCase();
}
```
Kamera browser hanya jalan di **HTTPS atau localhost**. Untuk mencoba dari HP lewat Wi-Fi: `pip install cryptography`, lalu `HOST=0.0.0.0 HTTPS=1 DEBUG=0 python app.py` dan buka `https://IP-KOMPUTER:5000` (terima peringatan sertifikat). Tanpa itu, pakai input manual.

#### Tahap 2 — LCH, LOTO, LMt, Ambil Part & Handover

| Yang dikerjakan | File / fungsi |
|-----------------|---------------|
| Form LCH, status mesin otomatis | `lch_baru()`, `templates/lch_form.html`, `app.js` (bagian 3) |
| Izin Kerja & LOTO + upload foto | `izin_baru()`, `save_photo()` |
| Pembuatan LMt (wajib izin aktif) | `lmt_baru()` |
| Progress, ambil part, tutup tiket, handover | `lmt_update()`, `lmt_ambil_part()`, `lmt_close()` |
| Penomoran otomatis `LMt/2026/12/001` | `next_no()` |

Aturan bisnis yang ditanamkan di kode (semua teruji di `tests/test_flow.py`):

| Aturan | Di mana |
|--------|---------|
| Komponen NG wajib diberi catatan temuan | `lch_baru()` |
| NG *ringan* → PERLU PERAWATAN, NG *berat* → BREAKDOWN (status terburuk menang; BREAKDOWN tidak diturunkan oleh LCH) | `lch_baru()` |
| LMt hanya bisa dibuat bila ada Izin Kerja AKTIF untuk mesin itu | `lmt_baru()` |
| Semua poin K3/LOTO wajib dicentang, no. gembok & foto wajib; 1 izin aktif per mesin | `izin_baru()` |
| Foto divalidasi benar-benar gambar (bukan file palsu berekstensi .png) | `save_photo()` memakai Pillow `verify()` |
| Ambil part ditolak bila `qty > stok`; cek dan simpan dalam satu transaksi | `lmt_ambil_part()` |
| Tiket Breakdown wajib downtime > 0; wajib foto bukti & penerima handover | `lmt_close()` |
| Tutup tiket → mesin SIAP OPERASI, izin SELESAI; bila *Preventive* → `tgl_servis_berikutnya = hari ini + interval` | `lmt_close()` |
| Tiket `Closed` tidak bisa diubah | semua route `lmt_*` |

*Cara kerja status otomatis (inti Tahap 2):*
```python
if hasil == "BREAKDOWN":
    set_status_mesin(db, kode, "BREAKDOWN")
elif hasil == "PERLU PERAWATAN" and m["status"] != "BREAKDOWN":
    set_status_mesin(db, kode, "PERLU PERAWATAN")
```

#### Tahap 3 — Restock, Stock Opname & Export Excel/PDF

| Yang dikerjakan | File / fungsi |
|-----------------|---------------|
| Hitung stok, status ROP, saran order | `STOK_SQL`, `get_stok()`, `status_rop()` |
| Restock & riwayat mutasi | `restock()`, `mutasi()` |
| Stock opname (hitung selisih live di browser, validasi ulang di server) | `opname()`, `static/js/app.js` bagian 4 |
| Berita Acara (cetak & PDF) | `opname_ba()`, `exports.pdf_opname()` |
| Export Excel | `exports.xlsx_mesin/xlsx_stok/xlsx_log` |
| PDF LMt/BPB & label QR | `exports.pdf_lmt()`, `exports.pdf_qr_labels()` |

*Menghitung stok dengan satu query SQL* (`CASE WHEN` menjumlahkan per jenis mutasi):
```sql
p.stok_awal
 + COALESCE(SUM(CASE WHEN m.jenis='MASUK'  THEN m.qty END),0)
 - COALESCE(SUM(CASE WHEN m.jenis='KELUAR' THEN m.qty END),0)
 + COALESCE(SUM(CASE WHEN m.jenis='ADJUSTMENT' THEN m.qty END),0) AS stok
```

*Status ROP* (urutan pengecekan penting):
`stok < 0` → STOK MINUS · `stok < safety` → DI BAWAH SAFETY STOCK · `stok ≤ ROP` → PERLU REORDER · selain itu AMAN.
*Saran order* = `ROP × 2 − stok` bila `stok ≤ ROP` (mengikuti rumus di Excel).

*Stock opname:* input stok fisik → `selisih = fisik − sistem` → `nilai = selisih × harga` → alasan **wajib** bila selisih ≠ 0 → posting membuat satu baris `ADJUSTMENT` di `mutasi_spare_part` + satu baris di `stock_opname_part`. Stok sistem **dihitung ulang di server** saat posting, sehingga tidak bisa dimanipulasi dari browser.

### Langkah 4 — Menjalankan & Menguji di Browser

```bash
python app.py        # buka http://127.0.0.1:5000
```
Uji otomatis (memakai salinan database, data asli aman):
```bash
python tests/test_flow.py     # 65 pemeriksaan
```

**Skenario uji manual (ikuti urutannya):**

| # | Skenario | Yang harus terjadi |
|---|----------|--------------------|
| 1 | Login `endah@cupnusa.com` → Dashboard | MSN-EXT01 PM **TERLAMBAT**, MSN-TH01 "3 hari lagi" (relatif terhadap tanggal hari ini) |
| 2 | Menu *Mesin* → cetak label QR; *Scan QR* → ketik `MSN-TH02` | Masuk ke detail MSN-TH02 |
| 3 | *LCH* MSN-TH02: tandai satu komponen NG **tanpa** catatan | Ditolak. Isi catatan + tingkat *Berat* → status mesin **BREAKDOWN**, Dashboard menampilkan notifikasi merah |
| 4 | Klik *Buat LMt* tanpa izin | Diarahkan untuk menerbitkan Izin Kerja & LOTO |
| 5 | Izin Kerja: centang sebagian saja → coba kirim | Ditolak. Centang semua + no. gembok + foto → izin terbit |
| 6 | Buat LMt (Breakdown) → di bagian *Pengambilan Spare Part* ambil `SP-03` qty 99 | Ditolak "stok tidak cukup" |
| 7 | Ambil `SP-03` qty 2 | Terbit **No. BPB**; stok SP-03 turun 3 → 1; kini sudah di bawah ROP sehingga muncul peringatan di Dashboard dengan saran order |
| 8 | Isi akar masalah, tindakan, downtime, foto → *Tutup Tiket & Handover* tanpa nama penerima | Ditolak. Isi nama operator → tiket Closed, mesin **SIAP OPERASI**, izin LOTO SELESAI |
| 9 | Buat tiket *Preventive* untuk MSN-EXT01 dan tutup | Servis berikutnya maju 30 hari dari hari ini; peringatan "terlambat" hilang |
| 10 | Login `claudia@cupnusa.com` → *Gudang → Restock* `SP-03` +5 | Stok naik, tercatat di *Riwayat Mutasi* |
| 11 | *Stock Opname*: isi fisik `SP-01 = 2` (sistem 4) | Selisih −2 dan nilai −Rp 900.000 muncul langsung; alasan jadi wajib; posting → halaman Berita Acara |
| 12 | *Laporan*: unduh 3 file Excel; buka PDF LMt & Berita Acara | File terbuka; tanda tangan tersedia |
| 13 | Login `endah@cupnusa.com` lalu buka *Gudang → Restock* | Ditolak: peran tidak berwenang |

---

## 3. Hak Akses

| Fitur | supervisor | teknisi | admin_gudang |
|-------|:---:|:---:|:---:|
| Lihat semua halaman, export, cetak | ✔ | ✔ | ✔ |
| LCH, Izin Kerja & LOTO, LMt (buat/ubah/tutup) | ✔ | ✔ | – |
| Ambil spare part untuk LMt | ✔ | ✔ | ✔ |
| Restock & Stock Opname | ✔ | – | ✔ |

---

## 4. Ide Pengembangan Lanjutan

- Tambah/ubah master mesin & spare part lewat halaman admin (saat ini lewat `init_db.py`/SQL).
- Notifikasi WhatsApp/email saat breakdown atau stok ≤ ROP.
- Grafik tren downtime (MTTR/MTBF) per bulan.
- Pindah ke HTTPS sungguhan (Nginx/Waitress) dan ganti `SECRET_KEY` lewat environment variable sebelum dipasang di jaringan pabrik.
- Foto di `static/uploads/` saat ini dapat dibuka siapa pun yang mengetahui nama file acaknya; untuk produksi sajikan lewat route yang mewajibkan login.

## 5. Pemecahan Masalah

| Masalah | Solusi |
|---------|--------|
| `maintenance.db belum ada` | Jalankan `python init_db.py` |
| `ModuleNotFoundError: flask` | Venv belum aktif, atau library belum dipasang (Langkah 1) |
| Kamera tidak mau menyala | Perlu HTTPS/localhost & izin kamera; pakai input manual sebagai cadangan |
| `database is locked` | Tutup program lain (mis. DB Browser) yang sedang membuka `maintenance.db` |
| Ingin mengembalikan data contoh | `python init_db.py --reset` |
| Tanggal PM di dashboard terlihat berbeda dari panduan | Sisa hari dihitung dari tanggal komputer Anda hari ini; data contoh memakai tanggal November–Desember 2026 |
