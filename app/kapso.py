"""Kapso platform işleri: müşteriye WhatsApp bağlantı linki, bağlı numaraların listesi.

Tek Orkeflow Kapso projesi kullanılır; her müşteri kendi numarasını bağlantı linkiyle bu projeye bağlar.
"""
from __future__ import annotations

import httpx

API = "https://api.kapso.ai/platform/v1"


class KapsoHatasi(Exception):
    pass


def _istek(yontem: str, yol: str, api_anahtari: str, **kw) -> dict:
    if not api_anahtari:
        raise KapsoHatasi("Kapso anahtarı tanımlı değil (KAPSO_API_KEY).")
    r = httpx.request(yontem, f"{API}{yol}", headers={"X-API-Key": api_anahtari}, timeout=30, **kw)
    if r.status_code >= 300:
        raise KapsoHatasi(f"Kapso {r.status_code}: {r.text[:300]}")
    return r.json()


def baglanti_linki(api_anahtari: str, firma_adi: str, kisa_ad: str, donus_adresi: str) -> dict:
    """Müşteri kaydını bulur ya da açar, 30 gün geçerli bağlantı linki üretir. {musteri_id, url, son} döner.

    Müşteri linke tıklar, Facebook ile girer ve kendi WhatsApp numarasını bağlar. Mevcut WhatsApp Business
    numarasını bırakmadan (coexistence) ya da yalnız sisteme ayrılmış numarayla (dedicated) bağlayabilir."""
    mevcut = [m for m in _istek("GET", "/customers", api_anahtari, params={"external_customer_id": kisa_ad}).get("data", [])
              if m.get("external_customer_id") == kisa_ad]
    if mevcut:
        musteri_id = mevcut[0]["id"]
    else:
        musteri_id = _istek("POST", "/customers", api_anahtari,
                            json={"customer": {"name": firma_adi, "external_customer_id": kisa_ad}})["data"]["id"]
    d = _istek("POST", f"/customers/{musteri_id}/setup_links", api_anahtari, json={"setup_link": {
        "success_redirect_url": f"{donus_adresi}/baglandi",
        "failure_redirect_url": f"{donus_adresi}/baglanamadi",
        "allowed_connection_types": ["coexistence", "dedicated"],
        "language": "en",
    }})["data"]
    return {"musteri_id": musteri_id, "url": d["url"], "son": d.get("expires_at", "")}


def numaralar(api_anahtari: str) -> list[dict]:
    """Projeye bağlı WhatsApp numaraları: [{phone_number_id, display_phone_number, kind, customer_id, ...}]."""
    return _istek("GET", "/whatsapp/phone_numbers", api_anahtari, params={"per_page": 100}).get("data", [])


def musteri_numaralari(api_anahtari: str, musteri_id: str) -> list[dict]:
    """Kapso'da bu müşteri kaydına bağlanmış numaralar (Kapso süzer; sonuç yine müşteri kimliğiyle denetlenir)."""
    if not musteri_id:
        return []
    liste = _istek("GET", "/whatsapp/phone_numbers", api_anahtari, params={"customer_id": musteri_id, "per_page": 100}).get("data", [])
    return [n for n in liste if (n.get("customer_id") or (n.get("customer") or {}).get("id")) == musteri_id]


def webhook_kur(api_anahtari: str, numara_id: str, adres: str, gizli: str) -> dict:
    """Numaraya gelen mesajların sunucuya düşmesi için numara düzeyinde webhook. Kapso'da proje düzeyindeki webhook
    mesaj olaylarını taşımaz; her numaraya ayrı kurulur. Aynı adreste webhook varsa yenisi açılmaz. {id, yeni} döner."""
    if not gizli:
        raise KapsoHatasi("Webhook gizli anahtarı tanımlı değil (KAPSO_WEBHOOK_SECRET).")
    for w in _istek("GET", f"/whatsapp/phone_numbers/{numara_id}/webhooks", api_anahtari).get("data", []):
        if w.get("url") == adres:
            return {"id": w.get("id"), "yeni": False}
    # deneme numarasında çalışan ayarın aynısı: Kapso v2 olayı, yalnız gelen mesaj
    d = _istek("POST", f"/whatsapp/phone_numbers/{numara_id}/webhooks", api_anahtari, json={"whatsapp_webhook": {
        "url": adres, "secret_key": gizli, "kind": "kapso", "events": ["whatsapp.message.received"],
        "payload_version": "v2", "active": True,
    }})["data"]
    return {"id": d.get("id"), "yeni": True}
