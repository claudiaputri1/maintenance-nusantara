"""exports.py — pembuatan file Excel (openpyxl) dan PDF (reportlab)."""
import io
import os
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PERUSAHAAN = "PT CUP PLASTIK NUSANTARA"
ALAMAT = "Jl. Industri Pelangi No. 21, Surakarta, Jawa Tengah | Divisi Maintenance"

# ============================================================ EXCEL
_HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
_HEAD_FONT = Font(bold=True, color="FFFFFF")
_THIN = Side(style="thin", color="BBBBBB")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _sheet(ws, judul, headers, rows, money_cols=(), int_cols=()):
    ws["A1"] = judul
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([])
    ws.append(headers)
    for c in ws[3]:
        c.fill, c.font, c.border = _HEAD_FILL, _HEAD_FONT, _BORDER
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rows:
        ws.append(list(r))
    for row in ws.iter_rows(min_row=4, max_row=ws.max_row):
        for c in row:
            c.border = _BORDER
            c.alignment = Alignment(vertical="top", wrap_text=True)
            if c.column in money_cols:
                c.number_format = '"Rp" #,##0'
            elif c.column in int_cols:
                c.number_format = "#,##0"
    for i, h in enumerate(headers, start=1):
        width = max([len(str(h))] + [len(str(ws.cell(row=r, column=i).value or "")) for r in range(4, min(ws.max_row, 60) + 1)])
        ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 48)
    ws.freeze_panes = "A4"
    if rows:
        ws.auto_filter.ref = f"A3:{get_column_letter(len(headers))}{ws.max_row}"


def _out(wb):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def xlsx_mesin(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Rekap Mesin"
    data = [(m["kode_mesin"], m["nama_mesin"], m["proses"], m["kapasitas"], m["lokasi"], m["status"],
             m["interval_servis_hari"], m["tgl_servis_terakhir"], m["tgl_servis_berikutnya"], m["pm"]["label"],
             m["qr_code"]) for m in rows]
    _sheet(ws, "REKAP MESIN — Divisi Maintenance", ["Kode Mesin", "Nama Mesin", "Proses / Lini", "Kapasitas Standar", "Lokasi",
           "Status", "Interval Servis (hari)", "Servis Terakhir", "Servis Berikutnya", "Status Jadwal PM", "File QR"], data)
    return _out(wb)


def xlsx_stok(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Stok & ROP"
    data = [(s["kode_part"], s["nama_part"], s["satuan"], s["lokasi_rak"], s["stok_awal"], s["total_masuk"], s["total_keluar"],
             s["total_adj"], s["stok"], s["safety_stock"], s["reorder_point"], s["status_rop"], s["saran_order"],
             s["harga_satuan"], s["nilai"]) for s in rows]
    _sheet(ws, "REKAP STOK SPARE PART, SAFETY STOCK & REORDER POINT   (Stok = Awal + Masuk - Keluar ± Adjustment)",
           ["Kode Part", "Nama Spare Part", "Satuan", "Lokasi Rak", "Stok Awal", "Total Masuk", "Total Keluar (LMt)",
            "Adjustment", "Stok Akhir", "Safety Stock", "ROP", "Status ROP", "Saran Order", "Harga Satuan", "Nilai Stok"],
           data, money_cols=(14, 15))
    return _out(wb)


def xlsx_log(data):
    wb = Workbook()
    wb.remove(wb.active)
    spec = {
        "LCH": ("LOG LEMBAR CEK HARIAN (LCH)", ["No. Dokumen", "Tanggal", "Shift", "Kode Mesin", "Nama Mesin", "Komponen",
                "Kondisi", "Tingkat NG", "Temuan", "Teknisi", "Status Hasil"], ()),
        "LMt": ("LOG LAPORAN MAINTENANCE (LMt)", ["No. LMt", "Tanggal", "Kode Mesin", "Nama Mesin", "Jenis", "Status", "Deskripsi",
                "Akar Masalah", "Tindakan", "Downtime (mnt)", "Teknisi", "Tgl Close", "Handover Ke"], ()),
        "Mutasi": ("RIWAYAT MUTASI STOK SPARE PART", ["Tanggal", "No. Dokumen", "Jenis", "Kode Part", "Nama Part", "Satuan", "Qty",
                   "Harga Satuan", "Kode Mesin", "No. LMt", "Oleh", "Keterangan"], (8,)),
        "Opname": ("LOG STOCK OPNAME", ["No. Opname", "No. Adjustment", "Tgl Opname", "Kode Part", "Nama Part", "Satuan", "Stok Sistem",
                   "Stok Fisik", "Selisih", "Nilai Selisih", "Alasan", "Disetujui", "Status Posting"], (10,)),
    }
    for nama, (judul, head, money) in spec.items():
        ws = wb.create_sheet(nama)
        _sheet(ws, judul, head, [tuple(r) for r in data[nama]], money_cols=money)
    return _out(wb)


# ============================================================ PDF
_ss = getSampleStyleSheet()
P = ParagraphStyle("p", parent=_ss["Normal"], fontSize=9, leading=12)
PB = ParagraphStyle("pb", parent=P, fontName="Helvetica-Bold")
PS = ParagraphStyle("ps", parent=P, fontSize=8, leading=10)
H1 = ParagraphStyle("h1", parent=_ss["Title"], fontSize=14, leading=17, spaceAfter=2)
H2 = ParagraphStyle("h2", parent=PB, fontSize=10, spaceBefore=8, spaceAfter=3, textColor=colors.HexColor("#1F3A5F"))
C = ParagraphStyle("c", parent=P, alignment=1)


def _p(text, style=P):
    return Paragraph(escape(str(text if text not in (None, "") else "-")).replace("\n", "<br/>"), style)


def _grid(extra=()):
    return TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                       ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE6F2")), *extra])


def _kop(story, judul):
    story += [Paragraph(PERUSAHAAN, H1), Paragraph(escape(ALAMAT), ParagraphStyle("k", parent=PS, alignment=1)),
              Spacer(1, 3), Paragraph(judul, ParagraphStyle("j", parent=PB, fontSize=11, alignment=1, spaceAfter=6))]


def _ttd(labels, names=None):
    names = names or [""] * len(labels)
    head = [_p(l, C) for l in labels]
    body = [""] * len(labels)
    foot = [_p(f"( {n or '..................'} )", C) for n in names]
    t = Table([head, body, foot], colWidths=[(A4[0] - 30 * mm) / len(labels)] * len(labels), rowHeights=[None, 22 * mm, None])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.grey), ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.grey)]))
    return t


def _doc(buf, title):
    return SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm,
                             bottomMargin=12 * mm, title=title)


def pdf_lmt(l, parts, izin):
    buf = io.BytesIO()
    s = []
    _kop(s, "LAPORAN MAINTENANCE (LMt) & BUKTI AMBIL PART")
    info = [[_p("No. LMt", PB), _p(l["no_lmt"]), _p("Tanggal", PB), _p(l["tanggal"])],
            [_p("Mesin", PB), _p(f"{l['kode_mesin']} — {l['nama_mesin']}"), _p("Jenis", PB), _p(l["jenis"])],
            [_p("Ref. LCH", PB), _p(l["ref_lch"]), _p("Status Tiket", PB), _p(l["status"])],
            [_p("Teknisi", PB), _p(l["teknisi"]), _p("Downtime", PB), _p(f"{l['downtime_menit']} menit")]]
    t = Table(info, colWidths=[28 * mm, 70 * mm, 28 * mm, 54 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]))
    s += [t, Paragraph("A. Deskripsi Kerusakan / Temuan", H2), _p(l["deskripsi"]),
          Paragraph("B. Akar Masalah & Tindakan Perbaikan", H2),
          _p(f"Akar masalah: {l['akar_masalah'] or '-'}\nTindakan: {l['tindakan'] or '-'}"),
          Paragraph("C. Rincian Pemakaian Spare Part (Gudang Gabungan — Zona Maintenance)", H2)]
    rows = [[_p(h, PB) for h in ("No", "Kode", "Nama Spare Part", "Sat.", "Qty", "No. Bukti Ambil (BPB)", "Lokasi Rak")]]
    for i, p in enumerate(parts, 1):
        rows.append([_p(i), _p(p["kode_part"]), _p(p["nama_part"]), _p(p["satuan"]), _p(p["qty"]), _p(p["no_dokumen"]), _p(p["lokasi_rak"])])
    if not parts:
        rows.append([_p("-")] * 7)
    t = Table(rows, colWidths=[9 * mm, 17 * mm, 52 * mm, 12 * mm, 12 * mm, 40 * mm, 38 * mm], repeatRows=1)
    t.setStyle(_grid())
    s += [t, Paragraph("D. Izin Kerja & Safety LOTO", H2)]
    if izin:
        ya = lambda v: "Ya" if v else "Tidak"
        s.append(_p(f"No. Izin: {izin['no_izin']}  |  Gembok/Tag LOTO: {izin['no_gembok']}  |  Isolasi listrik: {ya(izin['isolasi_listrik'])}  |  "
                    f"Isolasi pneumatik: {ya(izin['isolasi_pneumatik'])}  |  Gembok terpasang: {ya(izin['gembok_terpasang'])}  |  APD lengkap: {ya(izin['apd_lengkap'])}"))
    else:
        s.append(_p("-"))
    s += [Paragraph("E. Serah Terima (Handover) ke Produksi", H2),
          _p(f"Diterima oleh: {l['handover_ke'] or '-'}  |  Waktu: {l['handover_waktu'] or '-'}\nCatatan: {l['handover_catatan'] or '-'}"),
          Spacer(1, 8)]
    gudang = next((p["diserahkan_oleh"] for p in parts if p["diserahkan_oleh"]), "")
    s.append(_ttd(["Teknisi Pelaksana", "Admin Gudang (Penyerah Part)", "Operator Produksi (Penerima)", "Supervisor Maintenance"],
                  [l["teknisi"], gudang, l["handover_ke"], ""]))
    _doc(buf, l["no_lmt"]).build(s)
    buf.seek(0)
    return buf


def pdf_opname(rows):
    buf = io.BytesIO()
    first = rows[0]
    s = []
    _kop(s, "BERITA ACARA STOCK OPNAME & PENYESUAIAN STOK SPARE PART")
    s.append(_p(f"No. Opname: {first['no_opname']}   |   Tanggal: {first['tgl_opname']}   |   Lokasi: Gudang Gabungan (Zona Spare Part)"))
    s.append(Spacer(1, 6))
    data = [[_p(h, ParagraphStyle("hs", parent=PB, fontSize=8)) for h in ("No", "Kode", "Nama Spare Part", "Sat.", "Sistem", "Fisik", "Selisih", "Nilai Selisih", "Alasan / No. ADJ")]]
    total = 0
    for i, r in enumerate(rows, 1):
        total += r["nilai_selisih"]
        data.append([_p(i), _p(r["kode_part"]), _p(r["nama_part"]), _p(r["satuan"]), _p(r["stok_sistem"]), _p(r["stok_fisik"]),
                     _p(f"{r['selisih']:+d}"), _p("Rp {:,}".format(r["nilai_selisih"]).replace(",", ".")),
                     _p(f"{r['alasan'] or '-'}\n{r['no_adjustment']} ({r['status_posting']})", PS)])
    data.append([_p(""), _p(""), _p("TOTAL NILAI SELISIH", PB), "", "", "", "", _p("Rp {:,}".format(total).replace(",", "."), PB), ""])
    t = Table(data, colWidths=[9 * mm, 15 * mm, 38 * mm, 11 * mm, 15 * mm, 13 * mm, 16 * mm, 26 * mm, 37 * mm], repeatRows=1)
    t.setStyle(_grid())
    s += [t, Spacer(1, 12), _p("Dengan ini dinyatakan bahwa hasil penghitungan fisik telah dicocokkan dengan stok sistem dan selisih (bila ada) telah diposting sebagai Adjustment."),
          Spacer(1, 8), _ttd(["Petugas Opname", "Admin Gudang", "Disetujui oleh", "Supervisor Maintenance"],
                             [first["dibuat_oleh"], "", first["disetujui_oleh"], ""])]
    _doc(buf, first["no_opname"]).build(s)
    buf.seek(0)
    return buf


def pdf_qr_labels(mesin_rows, qr_dir):
    """Lembar label QR: 2 kolom x 4 baris per halaman A4, siap digunting & ditempel di mesin."""
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    cw, ch, margin = 90 * mm, 62 * mm, 12 * mm
    per_page = 8
    for idx, m in enumerate(mesin_rows):
        pos = idx % per_page
        if idx and pos == 0:
            c.showPage()
        col, row = pos % 2, pos // 2
        x = margin + col * (cw + 6 * mm)
        y = H - margin - (row + 1) * ch - row * 4 * mm
        c.setStrokeColor(colors.grey)
        c.setDash(3, 2)
        c.rect(x, y, cw, ch)
        c.setDash()
        path = os.path.join(qr_dir, f"{m['kode_mesin']}.png")
        if os.path.exists(path):
            c.drawImage(path, x + 4 * mm, y + 6 * mm, width=50 * mm, height=50 * mm)
        tx = x + 57 * mm
        c.setFont("Helvetica-Bold", 13)
        c.drawString(tx, y + ch - 14 * mm, m["kode_mesin"])
        c.setFont("Helvetica", 8)
        for i, line in enumerate(_wrap(m["nama_mesin"], 22) + _wrap(m["lokasi"] or "", 22)):
            c.drawString(tx, y + ch - 21 * mm - i * 4 * mm, line)
        c.setFont("Helvetica-Oblique", 6.5)
        c.drawString(tx, y + 5 * mm, "Scan via menu Scan QR")
    c.save()
    buf.seek(0)
    return buf


def _wrap(text, n):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines
