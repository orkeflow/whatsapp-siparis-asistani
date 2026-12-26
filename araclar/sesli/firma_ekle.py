"""Yeni firma acar ya da arac anahtarini yeniler. Anahtar master.env'e yazilir, veritabaninda yalniz ozeti durur.

Kullanim: python araclar/sesli/firma_ekle.py <kisa-ad> "<Firma Adi>" [--anahtari-yenile]
"""
import secrets
import sys

import ortak  # noqa: F401

from app.sesli.db import baglanti
from app.sesli.telefon import anahtar_ozeti

kisa_ad, ad = sys.argv[1], sys.argv[2]
anahtar = secrets.token_urlsafe(32)
with baglanti() as c:
    var = c.run("select id from firmalar where kisa_ad=:k", k=kisa_ad)
    if var and "--anahtari-yenile" not in sys.argv:
        sys.exit("firma zaten var; anahtari yenilemek icin --anahtari-yenile")
    if var:
        c.run("update firmalar set arac_anahtari_ozet=:o where kisa_ad=:k", o=anahtar_ozeti(anahtar), k=kisa_ad)
    else:
        c.run("insert into firmalar (kisa_ad, ad, arac_anahtari_ozet) values (:k, :a, :o)",
              k=kisa_ad, a=ad, o=anahtar_ozeti(anahtar))
ad_degisken = "TEZGAH_ARAC_ANAHTARI_" + kisa_ad.upper().replace("-", "_")
master = ortak.PROJE.parent.parent / "_knowledge" / "credentials" / "master.env"
satirlar = [s for s in master.read_text(encoding="utf-8").splitlines() if not s.startswith(ad_degisken + "=")]
satirlar.append(f"{ad_degisken}={anahtar}")
master.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
print(f"anahtar master.env icine yazildi: {ad_degisken}")
