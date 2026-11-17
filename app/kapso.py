"""Kapso platform işleri: müşteriye WhatsApp bağlantı linki, bağlı numaraların listesi.

Tek Orkeflow Kapso projesi kullanılır; her müşteri kendi numarasını bağlantı linkiyle bu projeye bağlar.
"""
from __future__ import annotations

import httpx

API = "https://api.kapso.ai/platform/v1"


# proje düzeyindeki webhook'un dinlediği olaylar: numara bağlandı / koptu / yeniden bağlandı
NUMARA_OLAYLARI = ["whatsapp.phone_number.created", "whatsapp.phone_number.reconnected", "whatsapp.phone_number.disconnected",
                   "whatsapp.phone_number.deleted", "whatsapp.phone_number.offboarded"]


class KapsoHatasi(Exception):
    def __init__(self, mesaj: str, durum: int | None = None):
        super().__init__(mesaj)
        self.durum = durum


class CiftMusteri(KapsoHatasi):
    """Kapso'da aynı External ID ile birden çok müşteri kaydı var; hangisinin doğru olduğuna yönetici karar verir."""


def _istek(yontem: str, yol: str, api_anahtari: str, **kw) -> dict:
    if not api_anahtari:
        raise KapsoHatasi("Kapso anahtarı tanımlı değil (KAPSO_API_KEY).")
    r = httpx.request(yontem, f"{API}{yol}", headers={"X-API-Key": api_anahtari}, timeout=30, **kw)
    if r.status_code >= 300:
        raise KapsoHatasi(f"Kapso {r.status_code}: {r.text[:300]}", r.status_code)
    return r.json()


def musteri_bul(api_anahtari: str, kisa_ad: str, musteri_id: str | None = None) -> str | None:
    """Firmanın Kapso müşteri kaydı. External ID her zaman firma kimliğidir.
    Firmada kayıtlı müşteri varsa önce o okunur; External ID'si tutmazsa kullanılmaz (başka firmanın kaydı olabilir).
    Aynı External ID ile birden çok kayıt varsa CiftMusteri; hiç yoksa None."""
    if musteri_id:
        try:
            m = _istek("GET", f"/customers/{musteri_id}", api_anahtari).get("data") or {}
        except KapsoHatasi as e:
            if e.durum != 404:
                raise
            m = {}
        if m:
            if m.get("external_customer_id") != kisa_ad:
                raise KapsoHatasi(f"Kayıtlı Kapso müşterisinin External ID'si firmayla tutmuyor ({m.get('external_customer_id')!r}).")
            return m["id"]
    mevcut = [m for m in _istek("GET", "/customers", api_anahtari, params={"external_customer_id": kisa_ad, "per_page": 100}).get("data", [])
              if m.get("external_customer_id") == kisa_ad]
    if len(mevcut) > 1:
        raise CiftMusteri(f"Kapso'da External ID {kisa_ad!r} ile {len(mevcut)} müşteri kaydı var.")
    return mevcut[0]["id"] if mevcut else None


def musteri_denetle(api_anahtari: str, kisa_ad: str, musteri_id: str | None) -> dict:
    """Yönetim penceresi için salt okuma: firmadaki Kapso müşteri kaydı var mı, External ID firmayla tutuyor mu,
    aynı External ID ile kaç kayıt var. Kapso'da hiçbir şey açmaz ya da değiştirmez."""
    sonuc = {"kayit_var": False, "external_id": None, "external_tutuyor": None, "ayni_external": 0}
    if musteri_id:
        try:
            m = _istek("GET", f"/customers/{musteri_id}", api_anahtari).get("data") or {}
        except KapsoHatasi as e:
            if e.durum != 404:
                raise
            m = {}
        if m:
            sonuc.update(kayit_var=True, external_id=m.get("external_customer_id"),
                         external_tutuyor=m.get("external_customer_id") == kisa_ad)
    sonuc["ayni_external"] = len([m for m in _istek("GET", "/customers", api_anahtari, params={
        "external_customer_id": kisa_ad, "per_page": 100}).get("data", []) if m.get("external_customer_id") == kisa_ad])
    return sonuc


def numara_webhook_var(api_anahtari: str, numara_id: str, adres: str) -> bool:
    """Numarada gelen mesajları bize getiren webhook kurulu mu (salt okuma)."""
    return any(w.get("url") == adres for w in _istek("GET", f"/whatsapp/phone_numbers/{numara_id}/webhooks", api_anahtari).get("data", []))


def baglanti_linki(api_anahtari: str, firma_adi: str, kisa_ad: str, donus_adresi: str,
                   musteri_id: str | None = None, yeniden_numara: str | None = None) -> dict:
    """Müşteri kaydını bulur ya da açar, 30 gün geçerli bağlantı linki üretir. {musteri_id, url, son} döner.

    Müşteri linke tıklar, Facebook ile girer ve kendi WhatsApp numarasını bağlar. Mevcut WhatsApp Business
    numarasını bırakmadan (coexistence) ya da yalnız sisteme ayrılmış numarayla (dedicated) bağlayabilir.
    yeniden_numara: kopmuş bağlantıyı aynı numarayla yeniden yetkilendirmek için (E.164)."""
    musteri_id = musteri_bul(api_anahtari, kisa_ad, musteri_id) or _istek(
        "POST", "/customers", api_anahtari, json={"customer": {"name": firma_adi, "external_customer_id": kisa_ad}})["data"]["id"]
    ayar = {
        "success_redirect_url": f"{donus_adresi}/baglandi",
        "failure_redirect_url": f"{donus_adresi}/baglanamadi",
        "allowed_connection_types": ["coexistence", "dedicated"],
        "language": "en",  # Kapso kurulum sayfasında Türkçe yok
    }
    if yeniden_numara:
        ayar["reconnect_phone_number"] = yeniden_numara
    d = _istek("POST", f"/customers/{musteri_id}/setup_links", api_anahtari, json={"setup_link": ayar})["data"]
    return {"musteri_id": musteri_id, "url": d["url"], "son": d.get("expires_at", "")}


def numaralar(api_anahtari: str) -> list[dict]:
    """Projeye bağlı WhatsApp numaraları: [{phone_number_id, display_phone_number, kind, customer_id, ...}]."""
    return _istek("GET", "/whatsapp/phone_numbers", api_anahtari, params={"per_page": 100}).get("data", [])


def numara_bul(api_anahtari: str, numara_id: str) -> dict | None:
    """Projedeki numaralardan phone_number_id'si verilen kayıt."""
    return next((n for n in numaralar(api_anahtari) if str(n.get("phone_number_id") or "") == numara_id), None) if numara_id else None


def numara_musterisi(n: dict) -> str | None:
    return n.get("customer_id") or (n.get("customer") or {}).get("id")


def numara_ozeti(n: dict) -> dict:
    """Firmaya yazılacak bağlantı bilgisi: WhatsApp işletme hesabı (WABA) kimliği ve bağlantı türü."""
    tur = "sandbox" if n.get("kind") == "sandbox" else "coexistence" if n.get("is_coexistence") else "dedicated"
    return {"waba": str(n.get("business_account_id") or "") or None, "tur": tur,
            "numara": n.get("display_phone_number") or n.get("phone_number") or ""}


def musteri_numaralari(api_anahtari: str, musteri_id: str) -> list[dict]:
    """Kapso'da bu müşteri kaydına bağlanmış numaralar (Kapso süzer; sonuç yine müşteri kimliğiyle denetlenir)."""
    if not musteri_id:
        return []
    liste = _istek("GET", "/whatsapp/phone_numbers", api_anahtari, params={"customer_id": musteri_id, "per_page": 100}).get("data", [])
    return [n for n in liste if numara_musterisi(n) == musteri_id]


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


def proje_webhook_kur(api_anahtari: str, adres: str, gizli: str) -> dict:
    """Numara bağlanınca/kopunca sunucuya haber veren proje düzeyindeki webhook (mesaj taşımaz). Bir kez kurulur;
    aynı adreste varsa yenisi açılmaz. {id, yeni} döner."""
    if not gizli:
        raise KapsoHatasi("Webhook gizli anahtarı tanımlı değil (KAPSO_WEBHOOK_SECRET).")
    for w in _istek("GET", "/whatsapp/webhooks", api_anahtari, params={"per_page": 100}).get("data", []):
        if w.get("url") == adres and not w.get("phone_number_id"):
            return {"id": w.get("id"), "yeni": False}
    d = _istek("POST", "/whatsapp/webhooks", api_anahtari, json={"whatsapp_webhook": {
        "url": adres, "secret_key": gizli, "kind": "kapso", "events": NUMARA_OLAYLARI, "active": True,
    }})["data"]
    return {"id": d.get("id"), "yeni": True}
