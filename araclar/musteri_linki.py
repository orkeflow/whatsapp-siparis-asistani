"""Yeni müşteri için Kapso WhatsApp bağlantı linki üretir.

Müşteri linke tıklar, Facebook ile girer ve kendi WhatsApp numarasını bağlar.
Mevcut WhatsApp Business numarasını bırakmadan (coexistence) ya da yalnız sisteme ayrılmış
numarayla (dedicated) bağlayabilir. Link 30 gün geçerlidir.

Kullanım:  python araclar/musteri_linki.py "Firma Adı" firma-kisa-adi
"""
from __future__ import annotations

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.ayarlar import Ayar  # noqa: E402

API = "https://api.kapso.ai/platform/v1"
CANLI = "https://siparis-asistani-production.up.railway.app"


def main():
    if len(sys.argv) < 3:
        raise SystemExit('Kullanım: python araclar/musteri_linki.py "Firma Adı" firma-kisa-adi')
    ad, kisa = sys.argv[1], sys.argv[2]
    h = {"X-API-Key": Ayar().KAPSO_API_KEY}
    mevcut = httpx.get(f"{API}/customers", headers=h, params={"external_customer_id": kisa}, timeout=30).json().get("data", [])
    mevcut = [m for m in mevcut if m.get("external_customer_id") == kisa]
    if mevcut:
        musteri_id = mevcut[0]["id"]
    else:
        r = httpx.post(f"{API}/customers", headers=h, timeout=30,
                       json={"customer": {"name": ad, "external_customer_id": kisa}})
        r.raise_for_status()
        musteri_id = r.json()["data"]["id"]
    r = httpx.post(f"{API}/customers/{musteri_id}/setup_links", headers=h, timeout=30, json={"setup_link": {
        "success_redirect_url": f"{CANLI}/baglandi",
        "failure_redirect_url": f"{CANLI}/baglanamadi",
        "allowed_connection_types": ["coexistence", "dedicated"],
        "language": "en",
    }})
    r.raise_for_status()
    d = r.json()["data"]
    print(f"Müşteri: {ad} ({kisa})")
    print(f"Bağlantı linki: {d['url']}")
    print(f"Son geçerlilik: {d['expires_at']}")


if __name__ == "__main__":
    main()
