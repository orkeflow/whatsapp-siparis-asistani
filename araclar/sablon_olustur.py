"""Toptancı bildirimlerinin onaylı WhatsApp şablonlarını Meta onayına gönderir (müşteri başına bir kez).

Toptancı son 24 saatte hatta yazmadıysa gün sonu raporu ve yeni sipariş bildirimi bu şablonlarla
(özet + "Detayı göster" düğmesi) gider. Şablonlar numaranın bağlı olduğu WhatsApp işletme hesabına
kaydedilir; Meta onayı genelde birkaç dakika sürer. Zaten varsa atlanır. Kapso deneme numarası şablon desteklemez.

Kullanım:  python araclar/sablon_olustur.py            (oluşturur ve durumları yazar)
           python araclar/sablon_olustur.py durum      (yalnız durumları yazar)
"""
from __future__ import annotations

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.ayarlar import Ayar  # noqa: E402
from app.sablonlar import SABLONLAR, olusturma_govdeleri  # noqa: E402

PLATFORM = "https://api.kapso.ai/platform/v1"
META = "https://api.kapso.ai/meta/whatsapp/v24.0"


def isletme_hesabi(ayar: Ayar, h: dict) -> str:
    r = httpx.get(f"{PLATFORM}/whatsapp/phone_numbers", headers=h, params={"per_page": 100}, timeout=30)
    r.raise_for_status()
    for n in r.json().get("data", []):
        if n.get("phone_number_id") == ayar.KAPSO_PHONE_NUMBER_ID:
            if n.get("kind") == "sandbox":
                raise SystemExit("Bu Kapso deneme numarası; deneme numarası şablon desteklemez. Müşterinin gerçek numarası bağlanınca çalıştırın.")
            return n["business_account_id"]
    raise SystemExit("KAPSO_PHONE_NUMBER_ID bu Kapso hesabında bulunamadı.")


def main():
    ayar = Ayar()
    h = {"X-API-Key": ayar.KAPSO_API_KEY}
    waba = isletme_hesabi(ayar, h)
    adlar = {ad for ad, *_ in SABLONLAR.values()}
    r = httpx.get(f"{META}/{waba}/message_templates", headers=h, params={"limit": 100}, timeout=30)
    r.raise_for_status()
    mevcut = {t["name"]: t.get("status") for t in r.json().get("data", []) if t.get("name") in adlar}
    if sys.argv[1:] != ["durum"]:
        for govde in olusturma_govdeleri():
            if govde["name"] in mevcut:
                continue
            r = httpx.post(f"{META}/{waba}/message_templates", headers=h, json=govde, timeout=30)
            if r.status_code >= 300:
                raise SystemExit(f"{govde['name']} oluşturulamadı: {r.status_code} {r.text[:400]}")
            mevcut[govde["name"]] = r.json().get("status", "PENDING")
    for ad in sorted(adlar):
        print(f"{ad}: {mevcut.get(ad, 'yok')}")


if __name__ == "__main__":
    main()
