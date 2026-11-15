"""Çok firmalı giriş: e-posta + şifre, geçici şifre, kullanıcı oturum çerezi.

Şifreler scrypt ile özetlenir (Python standart kütüphanesi). Oturum çerezi sunucuda saklanmaz;
içindeki kullanıcı, seçili firma ve oturum sürümü OTURUM_ANAHTARI ile imzalanır. Kullanıcının
şifresi değişince ya da hesabı kapatılınca oturum sürümü artar, eski çerezler kendiliğinden düşer.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time

SIFRE_EN_AZ = 10
SIFRE_EN_COK = 128
GECICI_SIFRE_GUN = 7
EPOSTA = re.compile(r"^[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
_N, _R, _P = 2 ** 14, 8, 1
# karıştırılabilen harfler (0/O, 1/l/I) yok
_GECICI_HARFLER = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def eposta_temizle(eposta: str) -> str:
    return str(eposta or "").strip().lower()


def eposta_gecerli(eposta: str) -> bool:
    return bool(EPOSTA.match(eposta or ""))


def sifre_ozeti(sifre: str) -> str:
    tuz = secrets.token_bytes(16)
    ozet = hashlib.scrypt(sifre.encode(), salt=tuz, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${tuz.hex()}${ozet.hex()}"


def sifre_dogru(sifre: str, kayit: str) -> bool:
    try:
        tur, n, r, p, tuz, ozet = kayit.split("$")
        if tur != "scrypt":
            return False
        hesap = hashlib.scrypt(sifre.encode(), salt=bytes.fromhex(tuz), n=int(n), r=int(r), p=int(p), dklen=len(ozet) // 2)
        return hmac.compare_digest(hesap.hex(), ozet)
    except (ValueError, AttributeError):
        return False


# kullanıcı bulunamadığında da aynı süre harcansın (e-postanın kayıtlı olup olmadığı süreden anlaşılmasın)
SAHTE_OZET = sifre_ozeti(secrets.token_hex(8))


def gecici_sifre() -> str:
    """Okunması kolay 3x4 gruplu geçici şifre: 'Kx7m-Pq3r-Tw9z' gibi (yaklaşık 70 bit)."""
    return "-".join("".join(secrets.choice(_GECICI_HARFLER) for _ in range(4)) for _ in range(3))


def yeni_sifre_hatasi(yeni: str, tekrar: str, eposta: str, eski: str | None = None) -> str | None:
    if len(yeni) < SIFRE_EN_AZ:
        return f"Yeni şifre en az {SIFRE_EN_AZ} karakter olmalı."
    if len(yeni) > SIFRE_EN_COK:
        return "Yeni şifre çok uzun."
    if yeni != tekrar:
        return "Yeni şifreler birbirinin aynısı değil."
    if eski is not None and yeni == eski:
        return "Yeni şifre geçici şifreden farklı olmalı."
    if yeni.strip().lower() == eposta:
        return "Şifre e-posta adresinizle aynı olamaz."
    return None


class KullaniciCerezi:
    def __init__(self, anahtar: str, sure_sn: int):
        if len(anahtar or "") < 32:
            raise ValueError("OTURUM_ANAHTARI en az 32 karakter olmalı")
        self._anahtar = hashlib.sha256(("kullanici-oturum|" + anahtar).encode()).digest()
        self.sure_sn = sure_sn

    def uret(self, kullanici_id: int, firma_id: str | None, surum: int) -> str:
        govde = base64.urlsafe_b64encode(json.dumps(
            {"u": kullanici_id, "f": firma_id, "v": surum, "b": int(time.time()) + self.sure_sn}).encode()).decode()
        imza = hmac.new(self._anahtar, govde.encode(), hashlib.sha256).hexdigest()
        return f"{govde}.{imza}"

    def coz(self, deger: str | None) -> dict | None:
        if not deger or "." not in deger:
            return None
        govde, imza = deger.rsplit(".", 1)
        beklenen = hmac.new(self._anahtar, govde.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(beklenen, imza):
            return None
        try:
            v = json.loads(base64.urlsafe_b64decode(govde.encode()))
        except ValueError:
            return None
        if not isinstance(v, dict) or v.get("b", 0) < time.time() or not isinstance(v.get("u"), int):
            return None
        return v
