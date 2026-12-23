"""Panel girişi: iki şifre (yönetici ve müşteri), imzalı oturum çerezi, deneme sınırı.

Oturum çerezi sunucuda saklanmaz; içindeki rol ve bitiş zamanı sunucu sırrıyla (OTURUM_ANAHTARI, yoksa
açılışta üretilen rastgele değer) ve iki şifreyle imzalanır. Sır olmadan çerezden şifre denenemez;
şifrelerden biri değişirse bütün oturumlar kendiliğinden düşer.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

CEREZ = "siparis_oturum"
SURE_SN = 7 * 24 * 3600          # oturum 7 gün açık kalır
DENEME_SINIRI = 8                 # aynı adresten 15 dakikada en fazla 8 hatalı deneme
DENEME_PENCERESI = 15 * 60
_RASTGELE_SIR = secrets.token_bytes(32)  # OTURUM_ANAHTARI yoksa: yeniden başlayınca oturumlar düşer


def sunucu_sirri(gizli: str, amac: str) -> bytes:
    """İmza anahtarlarının kökü. Şifre gibi tahmin edilebilir değerler tek başına anahtar olmaz."""
    kok = hashlib.sha256(gizli.encode()).digest() if len(gizli) >= 32 else _RASTGELE_SIR
    return hmac.new(kok, amac.encode(), hashlib.sha256).digest()


def sekme_anahtari(gizli: str, kullanici_id: int, surum: int, amac: str, firma: str = "") -> str:
    """Açılan sayfaya yazılan anahtar: kullanıcıya, oturum sürümüne, işe (panel, yonetim, gecis) ve firmaya bağlıdır.
    Başka siteden gelen istek (CSRF) ve başka firma için açılmış sekme bunu üretemez."""
    veri = json.dumps([kullanici_id, surum, amac, firma]).encode()
    return hmac.new(sunucu_sirri(gizli, "sekme"), veri, hashlib.sha256).hexdigest()


class Oturum:
    def __init__(self, yonetici_sifre: str, musteri_sifre: str, gizli: str = ""):
        self.sifreler = {r: s for r, s in (("yonetici", yonetici_sifre), ("musteri", musteri_sifre)) if s}
        self._anahtar = hmac.new(sunucu_sirri(gizli, "oturum"), ("oturum|" + yonetici_sifre + "|" + musteri_sifre).encode(),
                                 hashlib.sha256).digest()
        self._hatalar: dict[str, list[float]] = {}
        self._kilit = threading.Lock()

    # --- şifre ---
    def rol_bul(self, sifre: str) -> str | None:
        bulunan = None
        for rol, dogru in self.sifreler.items():
            # her şifreyle karşılaştır (süre farkından bilgi sızmasın)
            if secrets.compare_digest(sifre.encode(), dogru.encode()):
                bulunan = rol
        return bulunan

    # --- deneme sınırı ---
    def engelli_mi(self, adres: str, sinir: int = DENEME_SINIRI) -> bool:
        with self._kilit:
            simdi = time.time()
            if len(self._hatalar) > 10000:  # değiştirilmiş adreslerle büyümesin
                self._hatalar = {a: l for a, l in self._hatalar.items() if l and simdi - l[-1] < DENEME_PENCERESI}
            liste = [t for t in self._hatalar.get(adres, []) if simdi - t < DENEME_PENCERESI]
            self._hatalar[adres] = liste
            return len(liste) >= sinir

    def hata_ekle(self, adres: str) -> None:
        with self._kilit:
            self._hatalar.setdefault(adres, []).append(time.time())

    def hatalari_sil(self, adres: str) -> None:
        with self._kilit:
            self._hatalar.pop(adres, None)

    # --- çerez ---
    def cerez_uret(self, rol: str) -> str:
        govde = base64.urlsafe_b64encode(json.dumps({"r": rol, "b": int(time.time()) + SURE_SN}).encode()).decode()
        imza = hmac.new(self._anahtar, govde.encode(), hashlib.sha256).hexdigest()
        return f"{govde}.{imza}"

    def cerez_coz(self, deger: str | None) -> str | None:
        if not deger or "." not in deger:
            return None
        govde, imza = deger.rsplit(".", 1)
        beklenen = hmac.new(self._anahtar, govde.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(beklenen, imza):
            return None
        try:
            veri = json.loads(base64.urlsafe_b64decode(govde.encode()))
        except ValueError:
            return None
        if veri.get("b", 0) < time.time() or veri.get("r") not in self.sifreler:
            return None
        return veri["r"]
