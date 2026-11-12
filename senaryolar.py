"""5 gerçekçi sipariş konuşmasını baştan sona çalıştırır ve dökümünü yazar.

Hiçbir mesaj WhatsApp'a gitmez. Varsayılan: yerel örnek veri + geçici SQLite.
Kullanım:  python senaryolar.py            (yerel)
           python senaryolar.py --canli    (.env'deki Railway veritabanı ile)
           python senaryolar.py --yz       (bayi mesajlarını OpenAI ile anlar; .env'de OPENAI_API_KEY gerekir)
"""
from __future__ import annotations

import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from app.akis import Asistan
from app.ayarlar import Ayar
from app.depo import Depo
from app.katalog import Katalog, ornek_veri_yukle
from app.yapay_zeka import YapayZeka

SENARYOLAR = [
    ("1) Kısaltmalı mesaj", "905301110001", [
        "3 kl ayç yağ 5lt, 10 kl mak brg, 2 çvl şeker",
        "ONAY",
    ]),
    ("2) Yazım hatalı mesaj", "905301110002", [
        "5 koli ayçiçk yağ 1 lt\n2 kasa domatez\n4 koli bulgr pilavlik\n3 koli makarna",
        "onay",
        "1",
        "onay",
    ]),
    ("3) Stokta olmayan ürün", "905301110003", [
        "2 koli kuru fasulye, 3 koli mısır yağı 1 lt, 5 koli nohut",
        "1",
        "1",
        "onay",
    ]),
    ("4) Kayıtsız numara", "905309999999", [
        "Merhaba 10 koli spagetti 5 çuval un lazım",
    ]),
    ("5) Normal sipariş", "905301110004", [
        "Merhaba,\n10 koli spagetti\n5 çuval un 50 kg\n2 koli çay\n20 koli su",
        "ONAY",
        "ONAY",
    ]),
    ("6) Geçen seferki sipariş", "905301110001", [
        "Mehmet abi, geçen seferki yağdan 10 koli, bir de 5 çuval un gönder. Fiyatı da geçen seferki gibi yap.",
        "ONAY",
    ]),
    ("7) Yanlışlıkla 200 koli (geçen sefer 20)", "905301110004", [
        "200 koli su",
        "20 koli",
        "ONAY",
    ]),
]


def main():
    canli = "--canli" in sys.argv
    ayar = Ayar()
    if not canli:
        ayar.DATABASE_URL = "sqlite:///:memory:"
    depo = Depo(ayar.DATABASE_URL)
    if not canli:
        ornek_veri_yukle(depo)
    katalog = Katalog(depo)
    tz = ZoneInfo(ayar.SAAT_DILIMI)
    sabit_saat = None if canli else datetime(2026, 11, 5, 11, 15, tzinfo=tz)
    yz = YapayZeka(ayar.OPENAI_API_KEY, ayar.OPENAI_MODEL) if "--yz" in sys.argv else None
    asistan = Asistan(katalog, depo, ayar.SAAT_DILIMI, simdi=(lambda: sabit_saat) if sabit_saat else None, yz=yz)

    for i, (baslik, tel, mesajlar) in enumerate(SENARYOLAR):
        if not canli:
            depo.konusma_kaydet(tel, "BOS", {})
        print("=" * 70)
        print(baslik, f"  (numara: {tel})")
        print("=" * 70)
        for j, m in enumerate(mesajlar):
            print(f"\n[BAYİ] {m}")
            for c in asistan.mesaj_isle(tel, m, mesaj_id=f"test-{i}-{j}-{datetime.now().timestamp()}"):
                etiket = "ASİSTAN" if c["tur"] == "bayi_cevap" else c["tur"].upper()
                print(f"\n[{etiket}]\n{c['metin']}")
        print()
    print("=" * 70)
    print("GÜN SONU İCMALİ")
    print("=" * 70)
    print(asistan.icmal())


if __name__ == "__main__":
    main()
