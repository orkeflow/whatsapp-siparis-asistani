"""Yeni müşteri için Kapso WhatsApp bağlantı linki üretir (tek firmalı kurulumlar için; çok firmalı
sistemde aynı iş yönetim ekranındaki "WhatsApp bağlantı linki" düğmesiyle yapılır).

Müşteri linke tıklar, Facebook ile girer ve kendi WhatsApp numarasını bağlar.
Mevcut WhatsApp Business numarasını bırakmadan (coexistence) ya da yalnız sisteme ayrılmış
numarayla (dedicated) bağlayabilir. Link 30 gün geçerlidir.

Kullanım:  python araclar/musteri_linki.py "Firma Adı" firma-kisa-adi
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.ayarlar import Ayar  # noqa: E402
from app.kapso import baglanti_linki  # noqa: E402

CANLI = "https://siparis-asistani-production.up.railway.app"


def main():
    if len(sys.argv) < 3:
        raise SystemExit('Kullanım: python araclar/musteri_linki.py "Firma Adı" firma-kisa-adi')
    ad, kisa = sys.argv[1], sys.argv[2]
    d = baglanti_linki(Ayar().KAPSO_API_KEY, ad, kisa, CANLI)
    print(f"Müşteri: {ad} ({kisa})")
    print(f"Bağlantı linki: {d['url']}")
    print(f"Son geçerlilik: {d['son']}")


if __name__ == "__main__":
    main()
