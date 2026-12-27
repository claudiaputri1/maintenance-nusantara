"""Uji alur lengkap aplikasi (jalankan:  python tests/test_flow.py).
Memakai salinan database sementara, sehingga maintenance.db asli tidak berubah."""
import io
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import app as A  # noqa: E402
from PIL import Image  # noqa: E402

tmp = tempfile.mkdtemp()
shutil.copy(os.path.join(ROOT, "maintenance.db"), os.path.join(tmp, "t.db"))
A.DB_PATH = os.path.join(tmp, "t.db")
A.UPLOAD_DIR = os.path.join(tmp, "up")
A.app.config["TESTING"] = True

ok_n = 0


def check(cond, label):
    global ok_n
    print(("  PASS " if cond else "  FAIL ") + label)
    if not cond:
        raise SystemExit(f"GAGAL: {label}")
    ok_n += 1


def png():
    b = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(b, "PNG")
    b.seek(0)
    return b


def db():
    d = sqlite3.connect(A.DB_PATH)
    d.row_factory = sqlite3.Row
    return d


def one(sql, *a):
    d = db()
    r = d.execute(sql, a).fetchone()
    d.close()
    return r


def text(r):
    return r.get_data(as_text=True)


def login(c, u, p):
    return c.post("/login", data={"username": u, "password": p}, follow_redirects=True)


c = A.app.test_client()
print("== Autentikasi")
check(c.get("/").status_code == 302, "halaman tanpa login diarahkan ke /login")
check("salah" in text(login(c, "endah@cupnusa.com", "xxx")), "password salah ditolak")
check("Dashboard Monitoring" in text(login(c, "endah@cupnusa.com", "endah203")), "login teknisi berhasil")

print("== Semua halaman GET terbuka")
for url in ["/", "/scan", "/mesin", "/mesin/MSN-TH01", "/mesin/qr-sheet", "/lch", "/lch/baru?mesin=MSN-TH02", "/izin", "/izin/baru",
            "/lmt", "/lmt/baru?mesin=MSN-TH01", "/lmt/1", "/lmt/1/print", "/lch/1", "/gudang", "/gudang/mutasi", "/laporan",
            "/api/mesin/MSN-TH01", "/qr/MSN-TH01.png"]:
    check(c.get(url).status_code == 200, f"GET {url}")
check(c.get("/api/mesin/NGAWUR").status_code == 404, "API kode mesin tak dikenal -> 404")

print("== Dashboard: PM terlambat & notifikasi")
d = text(c.get("/"))
check("TERLAMBAT" in d, "PM EXT01 terdeteksi terlambat")

print("== LCH: NG berat -> status mesin otomatis BREAKDOWN")
items = [dict(r) for r in db().execute("SELECT id FROM checklist_komponen WHERE kode_mesin='MSN-TH02' ORDER BY urutan")]
form = {"mesin": "MSN-TH02", "shift": "Shift 1 (07.00 WIB)"}
for i, it in enumerate(items):
    form[f"k_{it['id']}"] = "OK"
r = c.post("/lch/baru", data=form, follow_redirects=True)
check("tersimpan" in text(r) and one("SELECT status FROM master_mesin WHERE kode_mesin='MSN-TH02'")[0] == "SIAP OPERASI", "LCH semua OK tidak mengubah status")
form[f"k_{items[1]['id']}"] = "NG"
r = c.post("/lch/baru", data=form, follow_redirects=True)
check("isi catatan temuan" in text(r), "NG tanpa catatan ditolak")
form[f"f_{items[1]['id']}"] = "Heater tidak panas"
form[f"t_{items[1]['id']}"] = "BERAT"
c.post("/lch/baru", data=form, follow_redirects=True)
check(one("SELECT status FROM master_mesin WHERE kode_mesin='MSN-TH02'")[0] == "BREAKDOWN", "NG berat -> BREAKDOWN")
check(one("SELECT COUNT(*) FROM log_lch")[0] == 5, "LCH tersimpan (3 seed + 2)")

print("== LOTO wajib sebelum LMt")
r = c.post("/lmt/baru", data={"mesin": "MSN-TH02", "jenis": "Breakdown", "deskripsi": "x"}, follow_redirects=True)
check("belum ada Izin Kerja" in text(r), "LMt tanpa izin LOTO ditolak")
r = c.post("/izin/baru", data={"kode_mesin": "MSN-TH02", "jenis_pekerjaan": "Breakdown", "isolasi_listrik": "1", "no_gembok": "L-1",
                               "foto_loto": (png(), "a.png")}, content_type="multipart/form-data", follow_redirects=True)
check("wajib dicentang" in text(r), "izin dengan checklist tidak lengkap ditolak")
full = {"kode_mesin": "MSN-TH02", "jenis_pekerjaan": "Breakdown", "isolasi_listrik": "1", "isolasi_pneumatik": "1",
        "gembok_terpasang": "1", "apd_lengkap": "1", "no_gembok": "LOTO-017"}
r = c.post("/izin/baru", data={**full, "foto_loto": (io.BytesIO(b"bukan gambar"), "a.png")}, content_type="multipart/form-data", follow_redirects=True)
check("bukan gambar" in text(r), "file palsu .png ditolak (validasi isi gambar)")
r = c.post("/izin/baru", data={**full}, content_type="multipart/form-data", follow_redirects=True)
check("Foto bukti LOTO wajib" in text(r), "izin tanpa foto ditolak")
r = c.post("/izin/baru", data={**full, "foto_loto": (png(), "loto.png")}, content_type="multipart/form-data", follow_redirects=True)
check("IZK/" in text(r) and "menunggu persetujuan" in text(r), "izin valid diajukan -> status MENUNGGU")
iid = one("SELECT id FROM izin_kerja WHERE kode_mesin='MSN-TH02' AND status='MENUNGGU'")[0]
r = c.post("/lmt/baru", data={"mesin": "MSN-TH02", "jenis": "Breakdown", "deskripsi": "x"}, follow_redirects=True)
check("belum ada Izin Kerja" in text(r), "LMt ditolak selama izin masih MENUNGGU")
c.get("/logout")
login(c, "husnul@cupnusa.com", "husnul205")
r = c.post(f"/izin/{iid}/setujui", follow_redirects=True)
check("disetujui" in text(r), "supervisor menyetujui izin")
c.get("/logout")
login(c, "endah@cupnusa.com", "endah203")
r = c.post("/izin/baru", data={**full, "foto_loto": (png(), "loto.png")}, content_type="multipart/form-data", follow_redirects=True)
check("masih memiliki izin kerja MENUNGGU/AKTIF" in text(r), "izin ganda MENUNGGU/AKTIF pada 1 mesin ditolak")

print("== Izin: self-approval ditolak & pembatalan")
c.get("/logout")
login(c, "claudia@cupnusa.com", "claud206")
c.post("/izin/baru", data={**full, "kode_mesin": "MSN-TH01", "jenis_pekerjaan": "Preventive", "foto_loto": (png(), "l.png")}, content_type="multipart/form-data")
iid3 = one("SELECT id FROM izin_kerja WHERE kode_mesin='MSN-TH01' AND status='MENUNGGU'")[0]
r = c.post(f"/izin/{iid3}/setujui", follow_redirects=True)
check("tidak boleh menyetujui izin yang Anda ajukan sendiri" in text(r), "self-approval ditolak")
r = c.post(f"/izin/{iid3}/batal", follow_redirects=True)
check("dibatalkan" in text(r), "pengaju membatalkan izin sendiri")
check(one("SELECT status FROM izin_kerja WHERE id=?", iid3)[0] == "BATAL", "status izin menjadi BATAL")
c.post("/izin/baru", data={**full, "kode_mesin": "MSN-TH01", "jenis_pekerjaan": "Preventive", "foto_loto": (png(), "l.png")}, content_type="multipart/form-data")
check(one("SELECT COUNT(*) FROM izin_kerja WHERE kode_mesin='MSN-TH01' AND status='MENUNGGU'")[0] == 1, "izin baru bisa diajukan setelah yang lama dibatalkan")
c.get("/logout")
login(c, "endah@cupnusa.com", "endah203")

print("== LMt Breakdown + ambil part")
r = c.post("/lmt/baru", data={"mesin": "MSN-TH02", "jenis": "Breakdown", "deskripsi": "Heater mati total"}, follow_redirects=True)
check("LMt/" in text(r) and "(status Open)" in text(r), "LMt dibuat (Open)")
lid = one("SELECT id FROM log_lmt WHERE kode_mesin='MSN-TH02' AND status='Open'")[0]
no_lmt = one("SELECT no_lmt FROM log_lmt WHERE id=?", lid)[0]
check(no_lmt == f"LMt/{date.today().year}/{date.today().month:02d}/001", f"penomoran LMt bulan ini mulai 001 ({no_lmt})")
stok_sp03 = one("SELECT stok_awal FROM master_spare_part WHERE kode_part='SP-03'")[0] - 1  # = 3 setelah seed
r = c.post(f"/lmt/{lid}/part", data={"kode_part": "SP-03", "qty": "99"}, follow_redirects=True)
check("tidak cukup" in text(r), "ambil part melebihi stok ditolak")
r = c.post(f"/lmt/{lid}/part", data={"kode_part": "SP-03", "qty": "0"}, follow_redirects=True)
check("minimal 1" in text(r), "qty 0 ditolak")
r = c.post(f"/lmt/{lid}/part", data={"kode_part": "SP-03", "qty": "2", "diserahkan_oleh": "Claudia Putri"}, follow_redirects=True)
check("BPB/" in text(r), "ambil part sah menerbitkan nomor BPB")
with A.app.app_context():
    check(A.get_stok("SP-03")[0]["stok"] == stok_sp03 - 2, f"stok SP-03 turun otomatis ke {stok_sp03 - 2}")

print("== Tutup tiket + handover")
r = c.post(f"/lmt/{lid}/close", data={"akar_masalah": "Elemen putus", "tindakan": "Ganti elemen", "downtime_menit": "0", "handover_ke": "Budi"},
           content_type="multipart/form-data", follow_redirects=True)
check("Breakdown wajib mengisi durasi downtime" in text(r), "breakdown downtime 0 ditolak")
r = c.post(f"/lmt/{lid}/close", data={"akar_masalah": "Elemen putus", "tindakan": "Ganti elemen", "downtime_menit": "75", "handover_ke": "Budi"},
           content_type="multipart/form-data", follow_redirects=True)
check("Foto bukti perbaikan wajib" in text(r), "tutup tanpa foto ditolak")
r = c.post(f"/lmt/{lid}/update", data={"status": "Waiting Part", "downtime_menit": "20", "foto_bukti": (png(), "bukti.png")},
           content_type="multipart/form-data", follow_redirects=True)
check(one("SELECT status FROM log_lmt WHERE id=?", lid)[0] == "Waiting Part", "status Waiting Part tersimpan")
r = c.post(f"/lmt/{lid}/close", data={"akar_masalah": "Elemen putus", "tindakan": "Ganti elemen", "downtime_menit": "75", "handover_ke": ""},
           content_type="multipart/form-data", follow_redirects=True)
check("penerima handover" in text(r), "tutup tanpa nama penerima handover ditolak")
r = c.post(f"/lmt/{lid}/close", data={"akar_masalah": "Elemen putus", "tindakan": "Ganti elemen", "downtime_menit": "75",
                                       "handover_ke": "Budi", "handover_catatan": "uji OK"}, content_type="multipart/form-data", follow_redirects=True)
check("ditutup" in text(r), "tiket ditutup")
check(one("SELECT status FROM master_mesin WHERE kode_mesin='MSN-TH02'")[0] == "SIAP OPERASI", "mesin kembali SIAP OPERASI")
check(one("SELECT status FROM izin_kerja WHERE kode_mesin='MSN-TH02' ORDER BY id DESC")[0] == "SELESAI", "izin LOTO otomatis SELESAI")
r = c.post(f"/lmt/{lid}/part", data={"kode_part": "SP-03", "qty": "1"}, follow_redirects=True)
check("sudah Closed" in text(r), "tiket Closed tidak bisa tambah part")
check(c.get(f"/lmt/{lid}/pdf").data[:4] == b"%PDF", "PDF LMt terbit")

print("== Preventive: tanggal servis berikutnya maju otomatis")
c.post("/izin/baru", data={**full, "kode_mesin": "MSN-EXT01", "jenis_pekerjaan": "Preventive", "foto_loto": (png(), "l.png")}, content_type="multipart/form-data")
iid2 = one("SELECT id FROM izin_kerja WHERE kode_mesin='MSN-EXT01' AND status='MENUNGGU'")[0]
c.get("/logout")
login(c, "husnul@cupnusa.com", "husnul205")
c.post(f"/izin/{iid2}/setujui")
c.get("/logout")
login(c, "endah@cupnusa.com", "endah203")
c.post("/lmt/baru", data={"mesin": "MSN-EXT01", "jenis": "Preventive", "deskripsi": "PM bulanan"}, follow_redirects=True)
pid = one("SELECT id FROM log_lmt WHERE kode_mesin='MSN-EXT01' AND status='Open'")[0]
check(one("SELECT status FROM master_mesin WHERE kode_mesin='MSN-EXT01'")[0] == "PERLU PERAWATAN", "mesin PERLU PERAWATAN selama PM")
c.post(f"/lmt/{pid}/close", data={"akar_masalah": "Rutin", "tindakan": "Bersih & lumasi", "downtime_menit": "40", "handover_ke": "Siti",
                                   "foto_bukti": (png(), "p.png")}, content_type="multipart/form-data")
nxt = one("SELECT tgl_servis_berikutnya, tgl_servis_terakhir FROM master_mesin WHERE kode_mesin='MSN-EXT01'")
check(nxt[0] == (date.today() + timedelta(days=30)).isoformat() and nxt[1] == date.today().isoformat(), f"PM berikutnya = hari ini + 30 ({nxt[0]})")

print("== Hak akses")
check("tidak memiliki akses" in text(c.get("/gudang/restock", follow_redirects=True)), "teknisi tidak boleh restock")
c.get("/logout")
login(c, "claudia@cupnusa.com", "claud206")
check(c.get("/lch/baru").status_code == 200, "maintenance admin boleh isi LCH")
check("tidak memiliki akses" in text(c.get("/admin", follow_redirects=True)), "maintenance admin tidak boleh akses /admin")

print("== Restock & stock opname")
with A.app.app_context():
    before = A.get_stok("SP-02")[0]["stok"]
r = c.post("/gudang/restock", data={"kode_part": "SP-02", "qty": "10", "no_dokumen": "PO-TEST-1"}, follow_redirects=True)
with A.app.app_context():
    after = A.get_stok("SP-02")[0]["stok"]
check(after == before + 10, f"restock +10 ({before}->{after})")
r = c.post("/gudang/opname", data={"disetujui_oleh": "Kepala Gudang", "fisik_SP-01": "1"}, follow_redirects=True)
check("alasan selisih wajib" in text(r), "selisih tanpa alasan ditolak")
r = c.post("/gudang/opname", data={"disetujui_oleh": "Kepala Gudang", "fisik_SP-01": "1", "alasan_SP-01": "Rusak di rak", "fisik_SP-06": "3"}, follow_redirects=True)
check("BERITA ACARA STOCK OPNAME" in text(r), "opname diposting -> halaman BA")
with A.app.app_context():
    check(A.get_stok("SP-01")[0]["stok"] == 1, "stok SP-01 disesuaikan ke stok fisik (1)")
o = one("SELECT selisih, nilai_selisih, status_posting FROM stock_opname_part WHERE kode_part='SP-01' ORDER BY id DESC")
check(tuple(o) == (-3, -3 * 450000, "Sudah diposting"), f"selisih & nilai selisih benar {tuple(o)}")
o2 = one("SELECT selisih, status_posting FROM stock_opname_part WHERE kode_part='SP-06' ORDER BY id DESC")
check(tuple(o2) == (0, "Tidak perlu adjustment"), "tanpa selisih tidak membuat adjustment")
no_so = one("SELECT no_opname FROM stock_opname_part ORDER BY id DESC")[0]
check(c.get(f"/gudang/opname/ba.pdf?no={no_so}").data[:4] == b"%PDF", "PDF Berita Acara terbit")
check(c.get("/mesin/qr-sheet.pdf").data[:4] == b"%PDF", "PDF label QR terbit")

print("== Export Excel")
from openpyxl import load_workbook  # noqa: E402
for url, sheets in [("/export/mesin.xlsx", ["Rekap Mesin"]), ("/export/stok.xlsx", ["Stok & ROP"]),
                    ("/export/log.xlsx", ["LCH", "LMt", "Mutasi", "Opname"])]:
    r = c.get(url)
    wb = load_workbook(io.BytesIO(r.data))
    check(wb.sheetnames == sheets and wb[sheets[0]].max_row >= 4, f"{url} -> sheet {wb.sheetnames}")
wb = load_workbook(io.BytesIO(c.get("/export/stok.xlsx").data))
check(wb.active["I4"].value is not None, "kolom stok akhir terisi")

print(f"\nSEMUA UJI LULUS ({ok_n} pemeriksaan)")
shutil.rmtree(tmp, ignore_errors=True)
