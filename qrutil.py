"""Utilitas QR Code mesin.

Isi QR = kode mesin saja (mis. MSN-TH01).
Jika environment variable QR_BASE_URL diisi (mis. https://mnt.pabrik.local),
isi QR menjadi URL lengkap: https://mnt.pabrik.local/mesin/MSN-TH01
sehingga kamera bawaan HP juga bisa langsung membuka halaman mesin.
"""
import os
import qrcode
from qrcode.constants import ERROR_CORRECT_M

QR_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "qr")


def payload(kode_mesin: str) -> str:
    base = os.environ.get("QR_BASE_URL", "").rstrip("/")
    return f"{base}/mesin/{kode_mesin}" if base else kode_mesin


def make_qr(kode_mesin: str, folder: str = QR_DIR) -> str:
    """Buat file PNG QR untuk satu mesin. Mengembalikan nama file."""
    os.makedirs(folder, exist_ok=True)
    qr = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=10, border=3)
    qr.add_data(payload(kode_mesin))
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    fname = f"{kode_mesin}.png"
    img.save(os.path.join(folder, fname))
    return fname
