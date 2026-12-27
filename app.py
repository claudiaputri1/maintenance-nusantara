"""app.py — Aplikasi Web Divisi Maintenance & Spare Part (Pabrik Cup Plastik).

Jalankan:  python app.py   ->  http://127.0.0.1:5000
"""
import io
import os
import re
import shutil
import uuid
from datetime import date, datetime, timedelta, timezone
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, send_file, session, url_for)
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import db as dbapi
import exports
import qrutil

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE, "maintenance.db"))
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(BASE, "static", "uploads"))
DATABASE_URL = dbapi.DATABASE_URL

if os.environ.get("VERCEL") and not DATABASE_URL:
    # Filesystem Vercel read-only + tanpa DATABASE_URL: pakai /tmp (data reset tiap cold start).
    DB_PATH = "/tmp/maintenance.db"
    UPLOAD_DIR = "/tmp/uploads"
    if not os.path.exists(DB_PATH):
        os.makedirs("/tmp", exist_ok=True)
        shutil.copy(os.path.join(BASE, "maintenance.db"), DB_PATH)

ALLOWED_EXT = {"png", "jpg", "jpeg", "webp"}

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "ganti-kunci-rahasia-ini-di-produksi"),
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,   # maks 8 MB per request
)

STATUS_MESIN = ("SIAP OPERASI", "PERLU PERAWATAN", "BREAKDOWN")
JENIS_KERJA = ("Breakdown", "Preventive", "Terjadwal")
STATUS_TIKET = ("Open", "In Progress", "Waiting Part", "Closed")
SHIFT = ("Shift 1 (07.00 WIB)", "Shift 2 (15.00 WIB)", "Shift 3 (23.00 WIB)")
PM_WARN_DAYS = 7           # PM dianggap "mendekati" bila <= 7 hari lagi
MTBF_OBS_DAYS = 30         # periode pengamatan tetap untuk MTBF (perkiraan awal)
ROP_PERIOD_DAYS = 90       # periode hitung pemakaian rata-rata spare part

ROLE_FULL = ("maintenance_manager", "supervisor", "maintenance_admin")   # akses penuh
ROLE_OPS = ("foreman", "technician")                                    # operasional lapangan
ROLE_TEKNISI = ROLE_FULL + ROLE_OPS                                     # boleh buat LCH/LMt/Izin
ROLE_GUDANG = ROLE_FULL                                                # kelola stok gudang
ROLE_AMBIL = ROLE_FULL + ROLE_OPS                                      # boleh ambil part
ROLE_ADMIN = ("maintenance_manager",)                                  # kelola user & master data
ROLES = ("maintenance_manager", "supervisor", "foreman", "maintenance_admin", "technician")


class Bisnis(Exception):
    """Pelanggaran aturan bisnis; pesannya ditampilkan ke pengguna."""


# ---------------------------------------------------------------- database
def get_db():
    if "db" not in g:
        if DATABASE_URL:
            g.db = dbapi.connect_pg(DATABASE_URL)
        else:
            g.db = dbapi.connect_sqlite(DB_PATH)
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


tx = dbapi.tx


def q(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


WIB = timezone(timedelta(hours=7))  # WIB = UTC+7 tetap (tanpa DST)


def wib_now():
    return datetime.now(WIB)


def today_date():
    return wib_now().date()


def today():
    return today_date().isoformat()


def now():
    return wib_now().strftime("%Y-%m-%d %H:%M:%S")


def next_no(db, prefix_fmt, table, col):
    """Nomor dokumen berurutan per bulan, mis. LMt/2026/12/007.
    Dipanggil di dalam tx() agar tidak bentrok."""
    ym = today_date()
    prefix = prefix_fmt.format(y=ym.year, m=ym.month)
    row = db.execute(f"SELECT MAX({col}) AS mx FROM {table} WHERE {col} LIKE ?", (prefix + "%",)).fetchone()
    last = int(row["mx"].rsplit("/", 1)[-1]) if row["mx"] else 0
    return f"{prefix}{last + 1:03d}"


MIME_FOTO = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


def save_photo(file_storage, prefix):
    """Simpan foto upload ke tabel foto_blob (persisten di DB). Return nama file atau None."""
    if not file_storage or not file_storage.filename:
        return None
    ext = file_storage.filename.rsplit(".", 1)[-1].lower() if "." in file_storage.filename else ""
    if ext not in ALLOWED_EXT:
        raise Bisnis("Format foto harus PNG/JPG/WEBP.")
    try:
        Image.open(file_storage.stream).verify()
    except Exception:
        raise Bisnis("File yang diunggah bukan gambar yang valid.")
    file_storage.stream.seek(0)
    data = file_storage.read()
    name = f"{prefix}-{uuid.uuid4().hex[:10]}.{ext}"
    get_db().execute("INSERT INTO foto_blob(nama,mime,data) VALUES (?,?,?)",
                     (name, MIME_FOTO[ext], data))
    return name


@app.route("/foto/<nama>")
def foto(nama):
    row = q("SELECT mime,data FROM foto_blob WHERE nama=?", (nama,), one=True)
    if row:
        return send_file(io.BytesIO(row["data"]), mimetype=row["mime"])
    # fallback: foto lama yang masih tersimpan di static/uploads
    path = os.path.join(UPLOAD_DIR, secure_filename(nama))
    if os.path.exists(path):
        return send_file(path)
    abort(404)


# ---------------------------------------------------------------- stok
STOK_SQL = """
SELECT p.*,
  COALESCE(SUM(CASE WHEN m.jenis='MASUK'      THEN m.qty END),0) AS total_masuk,
  COALESCE(SUM(CASE WHEN m.jenis='KELUAR'     THEN m.qty END),0) AS total_keluar,
  COALESCE(SUM(CASE WHEN m.jenis='ADJUSTMENT' THEN m.qty END),0) AS total_adj,
  p.stok_awal
    + COALESCE(SUM(CASE WHEN m.jenis='MASUK'  THEN m.qty END),0)
    - COALESCE(SUM(CASE WHEN m.jenis='KELUAR' THEN m.qty END),0)
    + COALESCE(SUM(CASE WHEN m.jenis='ADJUSTMENT' THEN m.qty END),0) AS stok
FROM master_spare_part p
LEFT JOIN mutasi_spare_part m ON m.kode_part = p.kode_part
{where}
GROUP BY p.kode_part ORDER BY p.kode_part
"""


def status_rop(stok, safety, rop):
    if stok < 0:
        return "STOK MINUS"
    if stok < safety:
        return "DI BAWAH SAFETY STOCK"
    if stok <= rop:
        return "PERLU REORDER"
    return "AMAN"


def get_stok(kode=None):
    where, args = ("WHERE p.kode_part=?", (kode,)) if kode else ("", ())
    out = []
    for r in q(STOK_SQL.format(where=where), args):
        d = dict(r)
        # ROP ideal = pemakaian rata-rata/hari (periode tetap 90 hari) x lead time + safety stock
        cutoff = (today_date() - timedelta(days=ROP_PERIOD_DAYS)).isoformat()
        pakai = q("""SELECT COALESCE(SUM(qty),0) t FROM mutasi_spare_part
                    WHERE kode_part=? AND jenis='KELUAR' AND tanggal >= ?""",
                  (d["kode_part"], cutoff), one=True)
        avg_hari = pakai["t"] / ROP_PERIOD_DAYS
        d["pakai_per_hari"] = round(avg_hari, 2)
        d["rop_ideal"] = int(avg_hari * (d["lead_time_hari"] or 7) + d["safety_stock"])
        d["status_rop"] = status_rop(d["stok"], d["safety_stock"], d["rop_ideal"])
        d["saran_order"] = max(d["rop_ideal"] * 2 - d["stok"], 0) if d["stok"] <= d["rop_ideal"] else 0
        d["nilai"] = d["stok"] * d["harga_satuan"]
        out.append(d)
    return out


# ---------------------------------------------------------------- jadwal PM
def pm_info(m):
    """Hitung sisa hari ke PM berikutnya + label status."""
    if not m["tgl_servis_berikutnya"]:
        return {"sisa": None, "label": "Belum dijadwalkan", "kelas": "muted"}
    sisa = (date.fromisoformat(m["tgl_servis_berikutnya"]) - today_date()).days
    if sisa < 0:
        return {"sisa": sisa, "label": f"TERLAMBAT {-sisa} hari", "kelas": "danger"}
    if sisa <= PM_WARN_DAYS:
        return {"sisa": sisa, "label": "Hari ini" if sisa == 0 else f"{sisa} hari lagi", "kelas": "warn"}
    return {"sisa": sisa, "label": f"{sisa} hari lagi", "kelas": "ok"}


def set_status_mesin(db, kode, status):
    assert status in STATUS_MESIN
    db.execute("UPDATE master_mesin SET status=? WHERE kode_mesin=?", (status, kode))


# ---------------------------------------------------------------- auth
@app.before_request
def wajib_login():
    if request.endpoint in ("login", "static") or request.endpoint is None:
        return
    if "user" not in session:
        return redirect(url_for("login", next=request.path))


def roles(*allowed):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if session.get("user", {}).get("role") not in allowed:
                flash("Peran Anda tidak memiliki akses ke fitur tersebut.", "danger")
                return redirect(request.referrer or url_for("dashboard"))
            return fn(*a, **kw)
        return wrapper
    return deco


@app.context_processor
def inject():
    return {"user": session.get("user"), "STATUS_TIKET": STATUS_TIKET, "JENIS_KERJA": JENIS_KERJA,
            "SHIFT": SHIFT, "today": today(), "rupiah": rupiah}


def rupiah(n):
    try:
        return "Rp " + f"{int(n):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "-"


@app.template_filter("tgl")
def tgl(s):
    if not s:
        return "-"
    try:
        return datetime.fromisoformat(s[:19]).strftime("%d/%m/%Y" + (" %H:%M" if len(s) > 10 else ""))
    except ValueError:
        return s


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT * FROM users WHERE username=?", (request.form.get("username", "").strip(),), one=True)
        if u and check_password_hash(u["password_hash"], request.form.get("password", "")):
            session["user"] = {"id": u["id"], "nama": u["nama"], "role": u["role"], "username": u["username"]}
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
        flash("Username atau password salah.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- 1. dashboard
@app.route("/")
def dashboard():
    mesin = [dict(m) | {"pm": pm_info(m)} for m in q("SELECT * FROM master_mesin ORDER BY kode_mesin")]
    ringkas = {s: sum(1 for m in mesin if m["status"] == s) for s in STATUS_MESIN}
    breakdown = q("""SELECT m.kode_mesin, m.nama_mesin, l.id AS lmt_id, l.no_lmt, l.status AS status_tiket, l.tanggal
                     FROM master_mesin m LEFT JOIN log_lmt l ON l.kode_mesin=m.kode_mesin
                          AND l.jenis='Breakdown' AND l.status!='Closed'
                     WHERE m.status='BREAKDOWN' ORDER BY l.tanggal""")
    pm_due = [m for m in mesin if m["pm"]["sisa"] is not None and m["pm"]["sisa"] <= PM_WARN_DAYS]
    pm_due.sort(key=lambda m: m["pm"]["sisa"])
    bulan = today()[:7]
    downtime = q("""SELECT m.kode_mesin, m.nama_mesin, m.biaya_per_jam,
                      COUNT(l.id) AS jml_lmt,
                      COALESCE(SUM(CASE WHEN l.jenis='Breakdown' THEN 1 END),0) AS jml_bd,
                      COALESCE(SUM(l.downtime_menit),0) AS total,
                      COALESCE(SUM(CASE WHEN substr(l.tanggal,1,7)=? THEN l.downtime_menit END),0) AS bulan_ini
                    FROM master_mesin m LEFT JOIN log_lmt l ON l.kode_mesin=m.kode_mesin
                    GROUP BY m.kode_mesin ORDER BY total DESC""", (bulan,))
    max_dt = max([d["total"] for d in downtime] + [1])
    # KPI maintenance per mesin: MTTR & MTBF hanya dari tiket Breakdown Closed
    # dalam periode pengamatan tetap MTBF_OBS_DAYS hari terakhir (periode sama).
    cutoff_kpi = (today_date() - timedelta(days=MTBF_OBS_DAYS)).isoformat()
    kpi_rows = q("""SELECT kode_mesin,
                     SUM(CASE WHEN jenis='Breakdown' AND tanggal>=? THEN 1 ELSE 0 END) AS n_bd,
                     COALESCE(SUM(CASE WHEN jenis='Breakdown' AND tanggal>=? THEN downtime_menit END),0) AS total_dt
                   FROM log_lmt WHERE status='Closed' GROUP BY kode_mesin""", (cutoff_kpi, cutoff_kpi))
    kpi = {}
    for r in kpi_rows:
        n_bd = r["n_bd"] or 0
        total_dt = r["total_dt"] or 0
        mttr = round(total_dt / n_bd, 1) if n_bd else None                 # menit per kerusakan
        mtbf = round(MTBF_OBS_DAYS * 24 * 60 / n_bd, 0) if n_bd else None  # menit antar kerusakan
        avail = round(mtbf / (mtbf + mttr) * 100, 1) if mtbf and mttr is not None else None
        kpi[r["kode_mesin"]] = {"mttr": mttr, "mtbf": mtbf, "avail": avail, "n_bd": n_bd}
    downtime = [dict(d) | kpi.get(d["kode_mesin"], {"mttr": None, "mtbf": None, "avail": None, "n_bd": 0}) for d in downtime]
    stok_alert = [s for s in get_stok() if s["status_rop"] != "AMAN"]
    tiket_aktif = q("""SELECT l.*, m.nama_mesin FROM log_lmt l JOIN master_mesin m USING(kode_mesin)
                       WHERE l.status!='Closed' ORDER BY l.tanggal""")
    return render_template("dashboard.html", mesin=mesin, ringkas=ringkas, breakdown=breakdown, pm_due=pm_due,
                           downtime=downtime, max_dt=max_dt, stok_alert=stok_alert, tiket_aktif=tiket_aktif,
                           bulan=bulan)


# ---------------------------------------------------------------- 2. mesin & QR
@app.route("/mesin")
def mesin_list():
    rows = [dict(m) | {"pm": pm_info(m)} for m in q("SELECT * FROM master_mesin ORDER BY kode_mesin")]
    return render_template("mesin_list.html", rows=rows)


@app.route("/scan")
def scan():
    return render_template("scan.html", mesin=q("SELECT kode_mesin,nama_mesin FROM master_mesin ORDER BY 1"))


@app.route("/api/mesin/<kode>")
def api_mesin(kode):
    m = q("SELECT kode_mesin,nama_mesin,status FROM master_mesin WHERE kode_mesin=?", (kode.strip().upper(),), one=True)
    if not m:
        return jsonify(ok=False, pesan=f"Kode mesin '{kode}' tidak ditemukan."), 404
    return jsonify(ok=True, **dict(m), url=url_for("mesin_detail", kode=m["kode_mesin"]))


@app.route("/mesin/<kode>")
def mesin_detail(kode):
    m = q("SELECT * FROM master_mesin WHERE kode_mesin=?", (kode.upper(),), one=True)
    if not m:
        flash(f"Mesin '{kode}' tidak ditemukan.", "danger")
        return redirect(url_for("scan"))
    k = m["kode_mesin"]
    parts = get_stok()
    parts = [p for p in parts if p["kode_mesin"] == k]
    lch = q("SELECT * FROM log_lch WHERE kode_mesin=? ORDER BY tanggal DESC, id DESC LIMIT 5", (k,))
    lmt = q("SELECT * FROM log_lmt WHERE kode_mesin=? ORDER BY tanggal DESC, id DESC LIMIT 5", (k,))
    izin = q("SELECT * FROM izin_kerja WHERE kode_mesin=? AND status='AKTIF' ORDER BY id DESC", (k,), one=True)
    tiket = q("SELECT * FROM log_lmt WHERE kode_mesin=? AND status!='Closed' ORDER BY id DESC", (k,))
    return render_template("mesin_detail.html", m=m, pm=pm_info(m), parts=parts, lch=lch, lmt=lmt, izin=izin, tiket=tiket)


@app.route("/qr/<kode>.png")
def qr_png(kode):
    m = q("SELECT kode_mesin FROM master_mesin WHERE kode_mesin=?", (kode,), one=True)
    if not m:
        abort(404)
    path = os.path.join(qrutil.QR_DIR, f"{m['kode_mesin']}.png")
    if not os.path.exists(path):
        qrutil.make_qr(m["kode_mesin"])
    return send_file(path, mimetype="image/png")


@app.route("/mesin/qr-sheet")
def qr_sheet():
    return render_template("qr_sheet.html", rows=q("SELECT * FROM master_mesin ORDER BY kode_mesin"))


@app.route("/mesin/qr-sheet.pdf")
def qr_sheet_pdf():
    for m in q("SELECT kode_mesin FROM master_mesin"):
        if not os.path.exists(os.path.join(qrutil.QR_DIR, f"{m['kode_mesin']}.png")):
            qrutil.make_qr(m["kode_mesin"])
    buf = exports.pdf_qr_labels(q("SELECT * FROM master_mesin ORDER BY kode_mesin"), qrutil.QR_DIR)
    return send_file(buf, mimetype="application/pdf", download_name="Label_QR_Mesin.pdf")


# ---------------------------------------------------------------- 3. LCH
@app.route("/lch")
def lch_list():
    kode = request.args.get("mesin", "")
    sql = """SELECT l.*, m.nama_mesin,
               (SELECT COUNT(*) FROM log_lch_detail d WHERE d.lch_id=l.id AND d.kondisi='NG') AS jml_ng
             FROM log_lch l JOIN master_mesin m USING(kode_mesin)"""
    rows = q(sql + (" WHERE l.kode_mesin=?" if kode else "") + " ORDER BY l.tanggal DESC, l.id DESC LIMIT 200",
             (kode,) if kode else ())
    return render_template("lch_list.html", rows=rows, kode=kode, mesin=q("SELECT kode_mesin,nama_mesin FROM master_mesin"))


@app.route("/lch/baru", methods=["GET", "POST"])
@roles(*ROLE_TEKNISI)
def lch_baru():
    kode = (request.values.get("mesin") or "").upper()
    daftar = q("SELECT kode_mesin,nama_mesin,status FROM master_mesin ORDER BY 1")
    m = q("SELECT * FROM master_mesin WHERE kode_mesin=?", (kode,), one=True) if kode else None
    items = q("SELECT * FROM checklist_komponen WHERE kode_mesin=? ORDER BY urutan", (kode,)) if m else []

    if request.method == "POST" and m:
        db = get_db()
        try:
            hasil, rows = "SIAP OPERASI", []
            for it in items:
                kond = request.form.get(f"k_{it['id']}", "")
                if kond not in ("OK", "NG"):
                    raise Bisnis(f"Komponen '{it['komponen']}' belum dinilai (OK/NG).")
                temuan = request.form.get(f"f_{it['id']}", "").strip()
                tingkat = None
                if kond == "NG":
                    if not temuan:
                        raise Bisnis(f"Komponen '{it['komponen']}' NG: isi catatan temuan.")
                    tingkat = request.form.get(f"t_{it['id']}", "RINGAN")
                    tingkat = tingkat if tingkat in ("RINGAN", "BERAT") else "RINGAN"
                    if tingkat == "BERAT":
                        hasil = "BREAKDOWN"
                    elif hasil != "BREAKDOWN":
                        hasil = "PERLU PERAWATAN"
                rows.append((it["komponen"], it["standar"], kond, tingkat, temuan or "Normal"))
            shift = request.form.get("shift", SHIFT[0])
            tanggal = request.form.get("tanggal") or today()
            with tx(db):
                no = next_no(db, "LCH/{y}/{m:02d}/", "log_lch", "no_dokumen")
                lid = db.execute("""INSERT INTO log_lch(no_dokumen,tanggal,shift,kode_mesin,teknisi,status_hasil,catatan,created_at)
                                    VALUES (?,?,?,?,?,?,?,?)""",
                                 (no, tanggal, shift, kode, session["user"]["nama"], hasil,
                                  request.form.get("catatan", "").strip(), now())).lastrowid
                db.executemany("""INSERT INTO log_lch_detail(lch_id,komponen,standar,kondisi,tingkat,temuan)
                                  VALUES (?,?,?,?,?,?)""", [(lid, *r) for r in rows])
                # status mesin otomatis terbarui
                if hasil == "BREAKDOWN":
                    set_status_mesin(db, kode, "BREAKDOWN")
                elif hasil == "PERLU PERAWATAN" and m["status"] != "BREAKDOWN":
                    set_status_mesin(db, kode, "PERLU PERAWATAN")
            msg = f"LCH {no} tersimpan."
            if hasil != "SIAP OPERASI":
                msg += f" Status mesin otomatis menjadi {hasil}."
            flash(msg, "warn" if hasil != "SIAP OPERASI" else "ok")
            return redirect(url_for("lch_detail", id=lid))
        except Bisnis as e:
            flash(str(e), "danger")
    return render_template("lch_form.html", daftar=daftar, m=m, items=items, form=request.form)


@app.route("/lch/<int:id>")
def lch_detail(id):
    h = q("SELECT l.*, m.nama_mesin FROM log_lch l JOIN master_mesin m USING(kode_mesin) WHERE l.id=?", (id,), one=True)
    if not h:
        abort(404)
    return render_template("lch_detail.html", h=h, det=q("SELECT * FROM log_lch_detail WHERE lch_id=? ORDER BY id", (id,)))


@app.route("/lch/<int:id>/print")
def lch_print(id):
    h = q("SELECT l.*, m.nama_mesin FROM log_lch l JOIN master_mesin m USING(kode_mesin) WHERE l.id=?", (id,), one=True)
    if not h:
        abort(404)
    det = q("SELECT * FROM log_lch_detail WHERE lch_id=? ORDER BY id", (id,))
    return render_template("lch_print.html", h=h, det=det)


# ---------------------------------------------------------------- 4. Izin kerja & LOTO
@app.route("/izin")
def izin_list():
    rows = q("""SELECT i.*, m.nama_mesin, l.no_lmt FROM izin_kerja i JOIN master_mesin m USING(kode_mesin)
                LEFT JOIN log_lmt l ON l.izin_id=i.id ORDER BY i.id DESC LIMIT 200""")
    return render_template("izin_list.html", rows=rows)


@app.route("/izin/baru", methods=["GET", "POST"])
@roles(*ROLE_TEKNISI)
def izin_baru():
    daftar = q("SELECT kode_mesin,nama_mesin FROM master_mesin ORDER BY 1")
    if request.method == "POST":
        db = get_db()
        try:
            kode = request.form.get("kode_mesin", "")
            if not q("SELECT 1 FROM master_mesin WHERE kode_mesin=?", (kode,), one=True):
                raise Bisnis("Pilih mesin yang valid.")
            jenis = request.form.get("jenis_pekerjaan")
            if jenis not in JENIS_KERJA:
                raise Bisnis("Pilih jenis pekerjaan.")
            cek = {k: 1 if request.form.get(k) else 0 for k in
                   ("isolasi_listrik", "isolasi_pneumatik", "gembok_terpasang", "apd_lengkap")}
            if not all(cek.values()):
                raise Bisnis("Seluruh poin K3 & LOTO wajib dicentang sebelum izin kerja diterbitkan.")
            no_gembok = request.form.get("no_gembok", "").strip()
            if not no_gembok:
                raise Bisnis("Nomor gembok / tag LOTO wajib diisi.")
            foto = save_photo(request.files.get("foto_loto"), "loto")
            if not foto:
                raise Bisnis("Foto bukti LOTO wajib diunggah.")
            with tx(db):
                if db.execute("""SELECT 1 FROM izin_kerja WHERE kode_mesin=? AND status IN ('MENUNGGU','AKTIF')""",
                              (kode,)).fetchone():
                    raise Bisnis("Mesin ini masih memiliki izin kerja MENUNGGU/AKTIF. Selesaikan atau batalkan dahulu.")
                no = next_no(db, "IZK/{y}/{m:02d}/", "izin_kerja", "no_izin")
                iid = db.execute("""INSERT INTO izin_kerja(no_izin,tanggal,kode_mesin,jenis_pekerjaan,isolasi_listrik,
                                    isolasi_pneumatik,gembok_terpasang,apd_lengkap,no_gembok,foto_loto,petugas,status)
                                    VALUES (?,?,?,?,?,?,?,?,?,?,?,'MENUNGGU')""",
                                 (no, today(), kode, jenis, cek["isolasi_listrik"], cek["isolasi_pneumatik"],
                                  cek["gembok_terpasang"], cek["apd_lengkap"], no_gembok, foto,
                                  session["user"]["nama"])).lastrowid
            flash(f"Izin Kerja {no} diajukan — menunggu persetujuan supervisor/atasan sebelum bisa dipakai membuat LMt.", "ok")
            return redirect(url_for("izin_list"))
        except Bisnis as e:
            flash(str(e), "danger")
    return render_template("izin_form.html", daftar=daftar, kode=(request.values.get("mesin") or "").upper(),
                           jenis=request.values.get("jenis", ""))


@app.route("/izin/<int:iid>/setujui", methods=["POST"])
@roles(*ROLE_FULL)
def izin_setujui(iid):
    i = q("SELECT * FROM izin_kerja WHERE id=?", (iid,), one=True)
    if not i:
        abort(404)
    try:
        if i["status"] != "MENUNGGU":
            raise Bisnis("Izin ini sudah diproses.")
        if i["petugas"] == session["user"]["nama"]:
            raise Bisnis("Persetujuan harus dilakukan orang lain — Anda tidak boleh menyetujui izin yang Anda ajukan sendiri.")
        get_db().execute("UPDATE izin_kerja SET status='AKTIF', disetujui_oleh=?, tgl_disetujui=? WHERE id=?",
                         (session["user"]["nama"], now(), iid))
        flash(f"Izin Kerja {i['no_izin']} disetujui — sekarang bisa dipakai membuat LMt.", "ok")
    except Bisnis as e:
        flash(str(e), "danger")
    return redirect(url_for("izin_list"))


@app.route("/izin/<int:iid>/batal", methods=["POST"])
@roles(*ROLE_TEKNISI)
def izin_batal(iid):
    i = q("SELECT * FROM izin_kerja WHERE id=?", (iid,), one=True)
    if not i:
        abort(404)
    try:
        if i["status"] != "MENUNGGU":
            raise Bisnis("Hanya izin berstatus MENUNGGU yang bisa dibatalkan.")
        if i["petugas"] != session["user"]["nama"] and session["user"]["role"] not in ROLE_FULL:
            raise Bisnis("Hanya pengaju atau atasan (supervisor/manager/admin) yang dapat membatalkan izin ini.")
        get_db().execute("UPDATE izin_kerja SET status='BATAL' WHERE id=?", (iid,))
        flash(f"Izin Kerja {i['no_izin']} dibatalkan.", "ok")
    except Bisnis as e:
        flash(str(e), "danger")
    return redirect(url_for("izin_list"))


# ---------------------------------------------------------------- 5. LMt / WO
@app.route("/lmt")
def lmt_list():
    st = request.args.get("status", "")
    sql = "SELECT l.*, m.nama_mesin FROM log_lmt l JOIN master_mesin m USING(kode_mesin)"
    rows = q(sql + (" WHERE l.status=?" if st else "") + " ORDER BY l.id DESC LIMIT 300", (st,) if st else ())
    return render_template("lmt_list.html", rows=rows, st=st)


@app.route("/lmt/baru", methods=["GET", "POST"])
@roles(*ROLE_TEKNISI)
def lmt_baru():
    daftar = q("SELECT kode_mesin,nama_mesin FROM master_mesin ORDER BY 1")
    kode = (request.values.get("mesin") or "").upper()
    izin = q("""SELECT * FROM izin_kerja i WHERE kode_mesin=? AND status='AKTIF'
                AND NOT EXISTS (SELECT 1 FROM log_lmt l WHERE l.izin_id=i.id)""", (kode,), one=True) if kode else None
    ref_lch = q("SELECT no_dokumen,tanggal,status_hasil FROM log_lch WHERE kode_mesin=? ORDER BY id DESC LIMIT 5", (kode,)) if kode else []

    if request.method == "POST":
        db = get_db()
        try:
            jenis = request.form.get("jenis")
            if jenis not in JENIS_KERJA:
                raise Bisnis("Pilih jenis pekerjaan.")
            if not izin:
                raise Bisnis("LMt tidak dapat dibuat: belum ada Izin Kerja & LOTO aktif untuk mesin ini.")
            deskripsi = request.form.get("deskripsi", "").strip()
            if not deskripsi:
                raise Bisnis("Deskripsi kerusakan / pekerjaan wajib diisi.")
            with tx(db):
                no = next_no(db, "LMt/{y}/{m:02d}/", "log_lmt", "no_lmt")
                lid = db.execute("""INSERT INTO log_lmt(no_lmt,tanggal,kode_mesin,ref_lch,izin_id,jenis,deskripsi,teknisi,created_at)
                                    VALUES (?,?,?,?,?,?,?,?,?)""",
                                 (no, today(), kode, request.form.get("ref_lch") or None, izin["id"], jenis, deskripsi,
                                  session["user"]["nama"], now())).lastrowid
                cur = db.execute("SELECT status FROM master_mesin WHERE kode_mesin=?", (kode,)).fetchone()["status"]
                if jenis == "Breakdown":
                    set_status_mesin(db, kode, "BREAKDOWN")
                elif cur == "SIAP OPERASI":
                    set_status_mesin(db, kode, "PERLU PERAWATAN")
            flash(f"LMt {no} dibuat (status Open).", "ok")
            return redirect(url_for("lmt_detail", id=lid))
        except Bisnis as e:
            flash(str(e), "danger")
    return render_template("lmt_form.html", daftar=daftar, kode=kode, izin=izin, ref_lch=ref_lch,
                           jenis=request.values.get("jenis", ""), form=request.form)


def _lmt_or_404(id):
    l = q("SELECT l.*, m.nama_mesin, m.interval_servis_hari FROM log_lmt l JOIN master_mesin m USING(kode_mesin) WHERE l.id=?",
          (id,), one=True)
    if not l:
        abort(404)
    return l


@app.route("/lmt/<int:id>")
def lmt_detail(id):
    l = _lmt_or_404(id)
    parts_ambil = q("""SELECT mu.*, p.nama_part, p.satuan, p.lokasi_rak FROM mutasi_spare_part mu
                       JOIN master_spare_part p USING(kode_part) WHERE mu.lmt_id=? AND mu.jenis='KELUAR' ORDER BY mu.id""", (id,))
    izin = q("SELECT * FROM izin_kerja WHERE id=?", (l["izin_id"],), one=True) if l["izin_id"] else None
    return render_template("lmt_detail.html", l=l, parts_ambil=parts_ambil, izin=izin, stok=get_stok(),
                           gudang_users=q("SELECT nama FROM users WHERE role IN ('maintenance_admin','supervisor')"))


@app.route("/lmt/<int:id>/update", methods=["POST"])
@roles(*ROLE_TEKNISI)
def lmt_update(id):
    l = _lmt_or_404(id)
    db = get_db()
    try:
        if l["status"] == "Closed":
            raise Bisnis("Tiket sudah Closed dan tidak dapat diubah.")
        status = request.form.get("status")
        if status not in STATUS_TIKET[:3]:
            raise Bisnis("Status tiket tidak valid (gunakan tombol Tutup Tiket untuk menutup).")
        dt = _int(request.form.get("downtime_menit"), "Downtime", minimum=0)
        foto = save_photo(request.files.get("foto_bukti"), "lmt")
        with tx(db):
            db.execute("""UPDATE log_lmt SET status=?, akar_masalah=?, tindakan=?, downtime_menit=?,
                          foto_bukti=COALESCE(?, foto_bukti) WHERE id=?""",
                       (status, request.form.get("akar_masalah", "").strip(),
                        request.form.get("tindakan", "").strip(), dt, foto, id))
        flash("Progress LMt diperbarui.", "ok")
    except Bisnis as e:
        flash(str(e), "danger")
    return redirect(url_for("lmt_detail", id=id))


@app.route("/lmt/<int:id>/part", methods=["POST"])
@roles(*ROLE_AMBIL)
def lmt_ambil_part(id):
    l = _lmt_or_404(id)
    db = get_db()
    try:
        if l["status"] == "Closed":
            raise Bisnis("Tiket sudah Closed; pengambilan part tidak dapat ditambah.")
        kode_part = request.form.get("kode_part", "")
        qty = _int(request.form.get("qty"), "Jumlah", minimum=1)
        with tx(db):  # cek stok & insert dalam satu transaksi terkunci
            p = db.execute("SELECT * FROM master_spare_part WHERE kode_part=?", (kode_part,)).fetchone()
            if not p:
                raise Bisnis("Pilih spare part yang valid.")
            stok = db.execute(STOK_SQL.format(where="WHERE p.kode_part=?"), (kode_part,)).fetchone()["stok"]
            if qty > stok:
                raise Bisnis(f"Stok {p['nama_part']} tidak cukup: tersedia {stok} {p['satuan']}, diminta {qty}.")
            bpb = next_no(db, "BPB/{y}/{m:02d}/", "mutasi_spare_part", "no_dokumen")
            db.execute("""INSERT INTO mutasi_spare_part(tanggal,no_dokumen,jenis,kode_part,qty,harga_satuan,lmt_id,kode_mesin,
                          oleh,diserahkan_oleh,keterangan,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (today(), bpb, "KELUAR", kode_part, qty, p["harga_satuan"], id, l["kode_mesin"],
                        session["user"]["nama"], request.form.get("diserahkan_oleh") or None,
                        f"Pemakaian untuk {l['no_lmt']}", now()))
        flash(f"Part diambil. No. Bukti Ambil Part (BPB): {bpb}", "ok")
    except Bisnis as e:
        flash(str(e), "danger")
    return redirect(url_for("lmt_detail", id=id))


@app.route("/lmt/<int:id>/close", methods=["POST"])
@roles(*ROLE_TEKNISI)
def lmt_close(id):
    l = _lmt_or_404(id)
    db = get_db()
    try:
        if l["status"] == "Closed":
            raise Bisnis("Tiket sudah Closed.")
        akar = request.form.get("akar_masalah", "").strip() or (l["akar_masalah"] or "")
        tindakan = request.form.get("tindakan", "").strip() or (l["tindakan"] or "")
        if not akar or not tindakan:
            raise Bisnis("Akar masalah dan tindakan perbaikan wajib diisi sebelum tiket ditutup.")
        dt = _int(request.form.get("downtime_menit"), "Downtime", minimum=0)
        if l["jenis"] == "Breakdown" and dt <= 0:
            raise Bisnis("Tiket Breakdown wajib mengisi durasi downtime (menit) lebih dari 0.")
        ho = request.form.get("handover_ke", "").strip()
        if not ho:
            raise Bisnis("Isi nama operator produksi penerima handover.")
        foto = save_photo(request.files.get("foto_bukti"), "lmt")
        if not foto and not l["foto_bukti"]:
            raise Bisnis("Foto bukti perbaikan wajib diunggah sebelum tiket ditutup.")
        with tx(db):
            db.execute("""UPDATE log_lmt SET status='Closed', akar_masalah=?, tindakan=?, downtime_menit=?,
                          foto_bukti=COALESCE(?, foto_bukti), tgl_close=?, handover_ke=?, handover_catatan=?, handover_waktu=?
                          WHERE id=?""",
                       (akar, tindakan, dt, foto, now(), ho, request.form.get("handover_catatan", "").strip(), now(), id))
            if l["izin_id"]:
                db.execute("UPDATE izin_kerja SET status='SELESAI', waktu_selesai=? WHERE id=?", (now(), l["izin_id"]))
            # Mesin hanya kembali SIAP OPERASI bila tidak ada tiket lain yang masih terbuka.
            masih_ada = db.execute("""SELECT COUNT(*) c FROM log_lmt
                                      WHERE kode_mesin=? AND status!='Closed' AND id!=?""",
                                   (l["kode_mesin"], id)).fetchone()["c"]
            if masih_ada:
                ada_bd = db.execute("""SELECT COUNT(*) c FROM log_lmt
                                       WHERE kode_mesin=? AND status!='Closed' AND id!=? AND jenis='Breakdown'""",
                                    (l["kode_mesin"], id)).fetchone()["c"]
                set_status_mesin(db, l["kode_mesin"], "BREAKDOWN" if ada_bd else "PERLU PERAWATAN")
            else:
                set_status_mesin(db, l["kode_mesin"], "SIAP OPERASI")
            if l["jenis"] == "Preventive":
                tgl = today_date()
                db.execute("UPDATE master_mesin SET tgl_servis_terakhir=?, tgl_servis_berikutnya=? WHERE kode_mesin=?",
                           (tgl.isoformat(), (tgl + timedelta(days=l["interval_servis_hari"])).isoformat(), l["kode_mesin"]))
        msg = f"Tiket {l['no_lmt']} ditutup."
        if masih_ada:
            msg += f" Mesin {l['kode_mesin']} masih punya {masih_ada} tiket terbuka lain — status tidak kembali SIAP OPERASI."
        else:
            msg += f" Mesin {l['kode_mesin']} kembali SIAP OPERASI dan diserahterimakan ke {ho}."
        if l["jenis"] == "Preventive":
            msg += " Jadwal PM berikutnya otomatis diperbarui."
        flash(msg, "ok")
    except Bisnis as e:
        flash(str(e), "danger")
    return redirect(url_for("lmt_detail", id=id))


def _lmt_cetak_data(id):
    l = _lmt_or_404(id)
    parts = q("""SELECT mu.*, p.nama_part, p.satuan, p.lokasi_rak FROM mutasi_spare_part mu
                 JOIN master_spare_part p USING(kode_part) WHERE mu.lmt_id=? AND mu.jenis='KELUAR' ORDER BY mu.id""", (id,))
    izin = q("SELECT * FROM izin_kerja WHERE id=?", (l["izin_id"],), one=True) if l["izin_id"] else None
    return l, parts, izin


@app.route("/lmt/<int:id>/print")
def lmt_print(id):
    l, parts, izin = _lmt_cetak_data(id)
    return render_template("lmt_print.html", l=l, parts=parts, izin=izin)


@app.route("/lmt/<int:id>/pdf")
def lmt_pdf(id):
    l, parts, izin = _lmt_cetak_data(id)
    buf = exports.pdf_lmt(l, parts, izin)
    return send_file(buf, mimetype="application/pdf", download_name=l["no_lmt"].replace("/", "-") + ".pdf")


# ---------------------------------------------------------------- 6. gudang
@app.route("/gudang")
def gudang():
    return render_template("gudang.html", rows=get_stok())


@app.route("/gudang/restock", methods=["GET", "POST"])
@roles(*ROLE_GUDANG)
def restock():
    if request.method == "POST":
        db = get_db()
        try:
            kode = request.form.get("kode_part", "")
            qty = _int(request.form.get("qty"), "Jumlah masuk", minimum=1)
            with tx(db):
                p = db.execute("SELECT * FROM master_spare_part WHERE kode_part=?", (kode,)).fetchone()
                if not p:
                    raise Bisnis("Pilih spare part yang valid.")
                doc = request.form.get("no_dokumen", "").strip() or next_no(db, "RST/{y}/{m:02d}/", "mutasi_spare_part", "no_dokumen")
                harga = _int(request.form.get("harga") or p["harga_satuan"], "Harga", minimum=0)
                db.execute("""INSERT INTO mutasi_spare_part(tanggal,no_dokumen,jenis,kode_part,qty,harga_satuan,oleh,keterangan,created_at)
                              VALUES (?,?,?,?,?,?,?,?,?)""",
                           (request.form.get("tanggal") or today(), doc, "MASUK", kode, qty, harga,
                            session["user"]["nama"], request.form.get("keterangan", "").strip() or "Restock", now()))
            flash(f"Restock {qty} {p['satuan']} {p['nama_part']} dicatat ({doc}).", "ok")
            return redirect(url_for("gudang"))
        except Bisnis as e:
            flash(str(e), "danger")
    return render_template("restock.html", parts=get_stok(), kode=request.args.get("kode", ""))


@app.route("/gudang/mutasi")
def mutasi():
    kode, jenis = request.args.get("kode_part", ""), request.args.get("jenis", "")
    where, args = [], []
    if kode:
        where.append("mu.kode_part=?"); args.append(kode)
    if jenis:
        where.append("mu.jenis=?"); args.append(jenis)
    rows = q(f"""SELECT mu.*, p.nama_part, p.satuan, l.no_lmt FROM mutasi_spare_part mu
                 JOIN master_spare_part p USING(kode_part) LEFT JOIN log_lmt l ON l.id=mu.lmt_id
                 {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY mu.id DESC LIMIT 500""", args)
    return render_template("mutasi.html", rows=rows, kode=kode, jenis=jenis,
                           parts=q("SELECT kode_part,nama_part FROM master_spare_part ORDER BY 1"))


@app.route("/gudang/opname", methods=["GET", "POST"])
@roles(*ROLE_GUDANG)
def opname():
    if request.method == "POST":
        db = get_db()
        try:
            disetujui = request.form.get("disetujui_oleh", "").strip()
            if not disetujui:
                raise Bisnis("Isi nama pihak yang menyetujui (mis. Kepala Gudang).")
            tgl_op = request.form.get("tanggal") or today()
            with tx(db):
                stok = {r["kode_part"]: r for r in db.execute(STOK_SQL.format(where="")).fetchall()}  # stok dihitung ulang di server
                baris = []
                for kode, r in stok.items():
                    raw = request.form.get(f"fisik_{kode}", "").strip()
                    if raw == "":
                        continue
                    fisik = _int(raw, f"Stok fisik {kode}", minimum=0)
                    sel = fisik - r["stok"]
                    alasan = request.form.get(f"alasan_{kode}", "").strip()
                    if sel != 0 and not alasan:
                        raise Bisnis(f"{kode}: ada selisih {sel:+d}, alasan selisih wajib diisi.")
                    baris.append((kode, r, fisik, sel, alasan))
                if not baris:
                    raise Bisnis("Isi minimal satu stok fisik hasil hitung.")
                no_so = next_no(db, "SO/{y}/{m:02d}/", "stock_opname_part", "no_opname")
                for kode, r, fisik, sel, alasan in baris:
                    adj = next_no(db, "ADJ/{y}/{m:02d}/", "stock_opname_part", "no_adjustment")
                    mid = None
                    if sel != 0:
                        mid = db.execute("""INSERT INTO mutasi_spare_part(tanggal,no_dokumen,jenis,kode_part,qty,harga_satuan,oleh,keterangan,created_at)
                                            VALUES (?,?,?,?,?,?,?,?,?)""",
                                         (tgl_op, adj, "ADJUSTMENT", kode, sel, r["harga_satuan"], session["user"]["nama"],
                                          f"Stock opname {no_so}: {alasan}", now())).lastrowid
                    db.execute("""INSERT INTO stock_opname_part(no_opname,no_adjustment,tgl_opname,kode_part,stok_sistem,stok_fisik,
                                  selisih,nilai_selisih,alasan,disetujui_oleh,status_posting,mutasi_id,dibuat_oleh)
                                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                               (no_so, adj, tgl_op, kode, r["stok"], fisik, sel, sel * r["harga_satuan"], alasan or None,
                                disetujui, "Sudah diposting" if sel else "Tidak perlu adjustment", mid, session["user"]["nama"]))
            flash(f"Stock opname {no_so} diposting. Stok sistem telah disesuaikan.", "ok")
            return redirect(url_for("opname_ba", no=no_so))
        except Bisnis as e:
            flash(str(e), "danger")
    riwayat = q("""SELECT no_opname, MIN(tgl_opname) AS tgl, COUNT(*) AS jml_item,
                   SUM(CASE WHEN selisih<>0 THEN 1 ELSE 0 END) AS jml_selisih, SUM(nilai_selisih) AS nilai,
                   MAX(disetujui_oleh) AS disetujui FROM stock_opname_part GROUP BY no_opname ORDER BY no_opname DESC""")
    return render_template("opname.html", rows=get_stok(), riwayat=riwayat)


def _ba_data(no):
    rows = q("""SELECT o.*, p.nama_part, p.satuan, p.harga_satuan FROM stock_opname_part o
                JOIN master_spare_part p USING(kode_part) WHERE o.no_opname=? ORDER BY o.id""", (no,))
    if not rows:
        abort(404)
    return rows


@app.route("/gudang/opname/ba")
def opname_ba():
    rows = _ba_data(request.args.get("no", ""))
    return render_template("opname_print.html", rows=rows, no=rows[0]["no_opname"])


@app.route("/gudang/opname/ba.pdf")
def opname_ba_pdf():
    rows = _ba_data(request.args.get("no", ""))
    return send_file(exports.pdf_opname(rows), mimetype="application/pdf",
                     download_name="BA-" + rows[0]["no_opname"].replace("/", "-") + ".pdf")


# ---------------------------------------------------------------- 8. admin
@app.route("/admin")
@roles(*ROLE_ADMIN)
def admin():
    return render_template("admin.html",
                           users=q("SELECT id,username,nama,role FROM users ORDER BY id"),
                           mesin=q("SELECT kode_mesin,nama_mesin,status FROM master_mesin ORDER BY 1"),
                           parts=q("SELECT kode_part,nama_part,satuan FROM master_spare_part ORDER BY 1"),
                           roles=ROLES)


@app.route("/admin/user/tambah", methods=["POST"])
@roles(*ROLE_ADMIN)
def admin_user_tambah():
    username = request.form.get("username", "").strip().lower()
    nama = request.form.get("nama", "").strip()
    role = request.form.get("role", "")
    pw = request.form.get("password", "")
    if not username or "@" not in username:
        raise Bisnis("Username harus berupa alamat email.")
    if not nama:
        raise Bisnis("Nama wajib diisi.")
    if role not in ROLES:
        raise Bisnis("Role tidak valid.")
    if len(pw) < 6:
        raise Bisnis("Password minimal 6 karakter.")
    if q("SELECT 1 FROM users WHERE username=?", (username,), one=True):
        raise Bisnis(f"Email {username} sudah terdaftar.")
    db = get_db()
    db.execute("INSERT INTO users(username,password_hash,nama,role) VALUES (?,?,?,?)",
               (username, generate_password_hash(pw), nama, role))
    flash(f"User {nama} ({role}) ditambahkan.", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/user/<int:uid>/update", methods=["POST"])
@roles(*ROLE_ADMIN)
def admin_user_update(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    nama = request.form.get("nama", "").strip()
    role = request.form.get("role", "")
    pw = request.form.get("password", "").strip()
    if not nama:
        raise Bisnis("Nama wajib diisi.")
    if role not in ROLES:
        raise Bisnis("Role tidak valid.")
    db = get_db()
    if pw:
        if len(pw) < 6:
            raise Bisnis("Password minimal 6 karakter.")
        db.execute("UPDATE users SET nama=?, role=?, password_hash=? WHERE id=?",
                   (nama, role, generate_password_hash(pw), uid))
        flash(f"User {u['username']} diperbarui (nama, role & password).", "ok")
    else:
        db.execute("UPDATE users SET nama=?, role=? WHERE id=?", (nama, role, uid))
        flash(f"User {u['username']} diperbarui.", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/user/<int:uid>/hapus", methods=["POST"])
@roles(*ROLE_ADMIN)
def admin_user_hapus(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    if u["id"] == session["user"]["id"]:
        raise Bisnis("Tidak bisa menghapus akun sendiri.")
    if u["role"] == "maintenance_manager" and q("SELECT COUNT(*) c FROM users WHERE role='maintenance_manager'")[0]["c"] <= 1:
        raise Bisnis("Minimal harus ada satu maintenance manager.")
    get_db().execute("DELETE FROM users WHERE id=?", (uid,))
    flash(f"User {u['username']} dihapus.", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/mesin/<kode>", methods=["GET", "POST"])
@roles(*ROLE_ADMIN)
def admin_mesin_edit(kode):
    m = q("SELECT * FROM master_mesin WHERE kode_mesin=?", (kode.upper(),), one=True)
    if not m:
        abort(404)
    if request.method == "POST":
        f = request.form
        db = get_db()
        db.execute("""UPDATE master_mesin SET nama_mesin=?,proses=?,kapasitas=?,lokasi=?,status=?,
                      interval_servis_hari=?,biaya_per_jam=?,tgl_servis_terakhir=?,tgl_servis_berikutnya=?,keterangan=?
                      WHERE kode_mesin=?""",
                   (f["nama_mesin"].strip(), f.get("proses", "").strip() or None, f.get("kapasitas", "").strip() or None,
                    f.get("lokasi", "").strip() or None, f["status"], _int(f["interval_servis_hari"], "Interval servis", 1),
                    _int(f.get("biaya_per_jam") or 0, "Biaya per jam", 0),
                    f.get("tgl_servis_terakhir") or None, f.get("tgl_servis_berikutnya") or None,
                    f.get("keterangan", "").strip() or None, m["kode_mesin"]))
        flash(f"Mesin {m['kode_mesin']} diperbarui.", "ok")
        return redirect(url_for("admin"))
    return render_template("admin_mesin_form.html", m=m, statuses=STATUS_MESIN)


@app.route("/admin/part/<kode>", methods=["GET", "POST"])
@roles(*ROLE_ADMIN)
def admin_part_edit(kode):
    p = q("SELECT * FROM master_spare_part WHERE kode_part=?", (kode.upper(),), one=True)
    if not p:
        abort(404)
    if request.method == "POST":
        f = request.form
        db = get_db()
        db.execute("""UPDATE master_spare_part SET nama_part=?,satuan=?,lokasi_rak=?,safety_stock=?,
                      reorder_point=?,lead_time_hari=?,harga_satuan=? WHERE kode_part=?""",
                   (f["nama_part"].strip(), f["satuan"].strip(), f.get("lokasi_rak", "").strip() or None,
                    _int(f["safety_stock"], "Safety stock", 0), _int(f["reorder_point"], "Reorder point", 0),
                    _int(f.get("lead_time_hari") or 7, "Lead time", 1),
                    _int(f["harga_satuan"], "Harga satuan", 0), p["kode_part"]))
        flash(f"Spare part {p['kode_part']} diperbarui.", "ok")
        return redirect(url_for("admin"))
    return render_template("admin_part_form.html", p=p)


# ---------------------------------------------------------------- 7. export
@app.route("/laporan")
def laporan():
    return render_template("laporan.html")


@app.route("/export/mesin.xlsx")
def export_mesin():
    rows = [dict(m) | {"pm": pm_info(m)} for m in q("SELECT * FROM master_mesin ORDER BY kode_mesin")]
    return _xlsx(exports.xlsx_mesin(rows), "Rekap_Mesin")


@app.route("/export/stok.xlsx")
def export_stok():
    return _xlsx(exports.xlsx_stok(get_stok()), "Rekap_Stok_ROP")


@app.route("/export/log.xlsx")
def export_log():
    dari, sampai = request.args.get("dari") or "0000-01-01", request.args.get("sampai") or "9999-12-31"
    a = (dari, sampai)
    data = {
        "LCH": q("""SELECT l.no_dokumen,l.tanggal,l.shift,l.kode_mesin,m.nama_mesin,d.komponen,d.kondisi,d.tingkat,d.temuan,
                    l.teknisi,l.status_hasil FROM log_lch l JOIN log_lch_detail d ON d.lch_id=l.id
                    JOIN master_mesin m USING(kode_mesin) WHERE l.tanggal BETWEEN ? AND ? ORDER BY l.tanggal,l.id,d.id""", a),
        "LMt": q("""SELECT l.no_lmt,l.tanggal,l.kode_mesin,m.nama_mesin,l.jenis,l.status,l.deskripsi,l.akar_masalah,l.tindakan,
                    l.downtime_menit,l.teknisi,l.tgl_close,l.handover_ke FROM log_lmt l JOIN master_mesin m USING(kode_mesin)
                    WHERE l.tanggal BETWEEN ? AND ? ORDER BY l.tanggal,l.id""", a),
        "Mutasi": q("""SELECT mu.tanggal,mu.no_dokumen,mu.jenis,mu.kode_part,p.nama_part,p.satuan,mu.qty,mu.harga_satuan,
                       mu.kode_mesin,l.no_lmt,mu.oleh,mu.keterangan FROM mutasi_spare_part mu
                       JOIN master_spare_part p USING(kode_part) LEFT JOIN log_lmt l ON l.id=mu.lmt_id
                       WHERE mu.tanggal BETWEEN ? AND ? ORDER BY mu.tanggal,mu.id""", a),
        "Opname": q("""SELECT o.no_opname,o.no_adjustment,o.tgl_opname,o.kode_part,p.nama_part,p.satuan,o.stok_sistem,o.stok_fisik,
                       o.selisih,o.nilai_selisih,o.alasan,o.disetujui_oleh,o.status_posting FROM stock_opname_part o
                       JOIN master_spare_part p USING(kode_part) WHERE o.tgl_opname BETWEEN ? AND ? ORDER BY o.tgl_opname,o.id""", a),
    }
    return _xlsx(exports.xlsx_log(data), "Log_Maintenance")


def _xlsx(buf, nama):
    return send_file(buf, download_name=f"{nama}_{today()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------- util & error
def _int(raw, label, minimum=None):
    try:
        v = int(str(raw).strip())
    except (TypeError, ValueError):
        raise Bisnis(f"{label} harus berupa bilangan bulat.")
    if minimum is not None and v < minimum:
        raise Bisnis(f"{label} minimal {minimum}.")
    return v


@app.errorhandler(404)
def nf(_e):
    return render_template("error.html", kode=404, pesan="Halaman atau data tidak ditemukan."), 404


@app.errorhandler(413)
def too_big(_e):
    flash("Ukuran unggahan terlalu besar (maks 8 MB).", "danger")
    return redirect(request.referrer or url_for("dashboard"))


if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        raise SystemExit("maintenance.db belum ada. Jalankan dulu:  python init_db.py")
    # Default hanya bisa diakses dari komputer sendiri. Untuk tes dari HP di Wi-Fi yang sama:
    #   HOST=0.0.0.0 DEBUG=0 python app.py     (debugger Flask jangan dibuka ke jaringan)
    # HTTPS=1 -> sertifikat sementara (butuh: pip install cryptography) agar kamera HP bisa dipakai lewat Wi-Fi.
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("DEBUG", "1") == "1", ssl_context="adhoc" if os.environ.get("HTTPS") == "1" else None)
