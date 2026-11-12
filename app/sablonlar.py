"""Toptancıya giden bildirimlerin onaylı WhatsApp şablonları.

Toptancı son 24 saatte hatta yazmadıysa Meta düz metni reddeder; o zaman özet bu şablonla gider.
Şablonun "Detayı göster" düğmesi "detay:<taslak_id>" yükünü geri yollar, asistan tam metni düz mesajla iletir
(düğmeye basılınca 24 saatlik pencere açılmış olur). Şablonlar bir kez araclar/sablon_olustur.py ile Meta onayına gönderilir.
"""
from __future__ import annotations

import re

DIL = "tr"
DUGME_YAZISI = "Detayı göster"

# taslak türü -> (şablon adı, gövde, parametre adları ve onaya giden örnek değerler)
SABLONLAR = {
    "icmal": ("gun_sonu_ozet", "Gün sonu raporu {{tarih}}: {{siparis_sayisi}} sipariş, toplam {{toplam}} TL. "
              "Bayi ve ürün dökümü için aşağıdaki düğmeye basın.",
              {"tarih": "2026-11-12", "siparis_sayisi": "4", "toplam": "18.450,00"}),
    "yeni_siparis": ("yeni_siparis_ozet", "Yeni sipariş {{siparis_no}}: {{bayi}}, toplam {{toplam}} TL. "
                     "Ürün listesi için aşağıdaki düğmeye basın.",
                     {"siparis_no": "SP-261112-001", "bayi": "Örnek Market", "toplam": "3.250,00"}),
}


def _temiz(deger) -> str:
    # Meta: şablon parametresinde satır sonu, sekme ve 4'ten fazla art arda boşluk olamaz
    return re.sub(r"\s+", " ", str(deger)).strip()[:200] or "-"


def sablon_govdesi(alici: str, tur: str, ozet: dict, yuk: str) -> dict:
    """Bir taslağın şablon karşılığı (Meta Cloud API gövdesi)."""
    ad, _, ornek = SABLONLAR[tur]
    return {"messaging_product": "whatsapp", "to": alici, "type": "template", "template": {
        "name": ad, "language": {"code": DIL}, "components": [
            {"type": "body", "parameters": [{"type": "text", "parameter_name": p, "text": _temiz(ozet.get(p, ""))} for p in ornek]},
            {"type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [{"type": "payload", "payload": yuk}]},
        ]}}


def olusturma_govdeleri() -> list[dict]:
    """Meta onayına gönderilecek şablon tanımları."""
    return [{"name": ad, "category": "UTILITY", "language": DIL, "parameter_format": "NAMED", "components": [
        {"type": "BODY", "text": govde,
         "example": {"body_text_named_params": [{"param_name": p, "example": o} for p, o in ornek.items()]}},
        {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": DUGME_YAZISI}]},
    ]} for ad, govde, ornek in SABLONLAR.values()]
