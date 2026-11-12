"""Muhasebe programı bağlantı bilgileri (Logo, Mikro, Paraşüt...).

Müşteri panelden girer. API anahtarı ve şifre veritabanında SIFRELEME_ANAHTARI ile şifreli durur;
panele yalnız son 4 karakteri döner. Siparişi muhasebe programına aktaran entegrasyon bu bilgiyi
muhasebe_bilgisi() ile okur.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re

from cryptography.fernet import Fernet, InvalidToken

PROGRAMLAR = {
    "logo": "Logo (Tiger, GO, j-Platform)",
    "netsis": "Logo Netsis",
    "mikro": "Mikro",
    "parasut": "Paraşüt",
    "luca": "Luca",
    "eta": "ETA",
    "nebim": "Nebim",
    "bizimhesap": "BizimHesap",
    "diger": "Diğer",
}
GIZLI_ALANLAR = ("api_anahtari", "sifre")
ACIK_ALANLAR = ("adres", "kullanici", "firma_kodu")


class Kasa:
    """Gizli alanları şifreler. Anahtar en az 32 karakterlik rastgele bir metin olmalı."""

    def __init__(self, anahtar: str):
        anahtar = (anahtar or "").strip()
        self._f = Fernet(base64.urlsafe_b64encode(hashlib.sha256(anahtar.encode()).digest())) if len(anahtar) >= 32 else None

    @property
    def hazir(self) -> bool:
        return self._f is not None

    def sifrele(self, veri: dict) -> str:
        return self._f.encrypt(json.dumps(veri, ensure_ascii=False).encode()).decode()

    def coz(self, sifreli: str) -> dict:
        try:
            return json.loads(self._f.decrypt(sifreli.encode()))
        except (InvalidToken, ValueError):
            return {}  # anahtar değiştiyse eski kayıt okunamaz; panelde yeniden girilir


def maskele(s: str) -> str:
    if not s:
        return ""
    return "••••" + s[-4:] if len(s) >= 10 else "••••"


def baglanti_dogrula(g: dict, yeni: bool) -> tuple[dict, dict]:
    hata: dict[str, str] = {}
    temiz = {"program": str(g.get("program") or "").strip()}
    if temiz["program"] not in PROGRAMLAR:
        hata["program"] = "Listeden bir program seçin."
    for a in (*ACIK_ALANLAR, *GIZLI_ALANLAR):
        temiz[a] = str(g.get(a) or "").strip()
    if temiz["adres"] and not re.fullmatch(r"https?://\S{3,300}", temiz["adres"]):
        hata["adres"] = "Adres http:// ya da https:// ile başlamalı."
    for a, sinir in (("kullanici", 200), ("firma_kodu", 50), ("api_anahtari", 4000), ("sifre", 500)):
        if len(temiz[a]) > sinir:
            hata[a] = "Çok uzun."
    if yeni and not (temiz["api_anahtari"] or temiz["sifre"]):
        hata["api_anahtari"] = "API anahtarı ya da şifreden en az birini girin."
    return temiz, hata


def muhasebe_bilgisi(depo, kasa: Kasa, program: str) -> dict | None:
    """Entegrasyon için çözülmüş bağlantı bilgisi (panele asla döndürülmez)."""
    for b in depo.muhasebe_baglantilari():
        if b["program"] == program:
            return {**{a: b[a] for a in ("program", *ACIK_ALANLAR)}, **kasa.coz(b["gizli"])}
    return None
