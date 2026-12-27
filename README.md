# Maintenance & Spare Part — Pabrik Cup Plastik

Aplikasi web divisi Maintenance & Spare Part (Flask + SQLite + HTML/CSS/JS native).

## Mulai cepat

```bash
python -m venv venv
# Windows PowerShell:  venv\Scripts\Activate.ps1      Linux/macOS/Git Bash:  source venv/bin/activate
python -m pip install -r requirements.txt
python init_db.py          # membuat maintenance.db + QR Code mesin
python app.py              # buka http://127.0.0.1:5000
```

Akun demo: `rega@cupnusa.com/rega201` · `husnul@cupnusa.com/husnul205` · `claudia@cupnusa.com/claud206` · `hayyan@cupnusa.com/hayyan202` · `endah@cupnusa.com/endah203` · `ilyas@cupnusa.com/ilyas204`

Uji otomatis: `python tests/test_flow.py`

**Panduan lengkap (DFD, ERD, flowchart, langkah per tahap, skenario uji): [docs/PANDUAN.md](docs/PANDUAN.md)**
