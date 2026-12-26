"""Araclar icin ortam yukleme: once proje .env, eksikse master.env."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJE))
load_dotenv(PROJE / ".env")
_master = PROJE.parent.parent / "_knowledge" / "credentials" / "master.env"
if _master.exists():
    load_dotenv(_master, override=False)
# info@orkeflow.com Gmail izni: denetim uyarisi e-postasi icin (railway_degisken.py buradan da okur)
_gmail = _master.parent / "gmail-info-orkeflow.env"
if _gmail.exists():
    load_dotenv(_gmail, override=False)
os.environ.setdefault("TEZGAH_DB_SSL", "acik")
