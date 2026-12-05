"""Büyük ürün listelerinde mesaja en yakın ürünleri bulur (yapay zekaya bütün liste yerine bunlar gider).

İki yol birleşir: yazım benzerliği (rapidfuzz, her zaman çalışır) ve anlam benzerliği (OpenAI gömme vektörleri;
"sıvı yağ" ~ "ayçiçek yağı"). Vektörler firma başına veritabanında durur, bellekte önbelleklenir; ürün adı
değişince zamanlayıcı yeniden üretir. Anlam yolu hata verirse yazım yolu tek başına sürer.

Kural: burası yalnız yapay zekaya aday bulur. Kısa Türkçe ürün adlarında anlam puanı tek başına güvenilir değil
(2026-12-06 ölçümü: "ağartıcı" için en yakın çıkan Ayçiçek Yağı), bu yüzden anlamdan doğrudan öneri yapılmaz;
adayları yapay zeka okur, ürünü yine eşleştirme kuralları ya da bayi seçer.
"""
from __future__ import annotations

import base64
import hashlib
import math
import threading
import time
from array import array

import httpx
from rapidfuzz import fuzz, process

from .eslestirme import normalize, satirlara_bol, satiri_coz

API = "https://api.openai.com/v1/embeddings"
BOYUT = 512
TOPLU = 500                 # bir istekte en çok bu kadar metin
TUR_SINIRI = 2000           # bir güncelleme turunda firma başına en çok bu kadar ürün
ONBELLEK_SN = 300


class GommeHatasi(RuntimeError):
    pass


class Gomucu:
    """Metinleri anlam vektörüne çevirir (OpenAI embeddings)."""
    DENEME_BEKLEME_SN = (1.0, 2.0)

    def __init__(self, api_key: str, model: str = "text-embedding-3-small", zaman_asimi: float = 15.0, istemci=None,
                 uyku=time.sleep):
        self.api_key, self.model, self._uyku = api_key, model, uyku
        self.istemci = istemci or httpx.Client(timeout=zaman_asimi)

    def gom(self, metinler: list[str]) -> list[array]:
        sonuc: list[array] = []
        for i in range(0, len(metinler), TOPLU):
            sonuc += self._istek(metinler[i:i + TOPLU])
        return sonuc

    def _istek(self, parca: list[str]) -> list[array]:
        govde = {"model": self.model, "input": parca, "dimensions": BOYUT}
        son = None
        for deneme in range(len(self.DENEME_BEKLEME_SN) + 1):
            if deneme:
                self._uyku(self.DENEME_BEKLEME_SN[deneme - 1])
            try:
                r = self.istemci.post(API, json=govde, headers={"Authorization": f"Bearer {self.api_key}"})
                if r.status_code == 429 or r.status_code >= 500:
                    son = GommeHatasi(f"OpenAI {r.status_code}")
                    continue
                if r.status_code != 200:
                    raise GommeHatasi(f"OpenAI {r.status_code}: {r.text[:200]}")
                veri = sorted(r.json()["data"], key=lambda d: d["index"])
                if len(veri) != len(parca):
                    raise GommeHatasi("eksik vektör")
                return [array("f", d["embedding"]) for d in veri]
            except httpx.HTTPError as e:
                son = e
        raise GommeHatasi(f"{type(son).__name__}: {son}")


def urun_metni(u: dict) -> str:
    return normalize(f"{u.get('ad', '')} {u.get('birim', '')} {u.get('es_anlamlilar', '')}")


def ozet(metin: str) -> str:
    return hashlib.sha1(metin.encode("utf-8")).hexdigest()


def vektor_yaz(v: array) -> str:
    return base64.b64encode(v.tobytes()).decode("ascii")


def vektor_oku(s: str) -> array:
    v = array("f")
    v.frombytes(base64.b64decode(s))
    return v


def _birim(v: array) -> array:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return array("f", (x / n for x in v))


if hasattr(math, "sumprod"):          # Python 3.12+: C hızında
    _benzerlik = math.sumprod
else:                                  # pragma: no cover
    def _benzerlik(a, b) -> float:
        return sum(x * y for x, y in zip(a, b))


def aktif(u: dict) -> bool:
    return bool(u.get("aktif", True)) and str(u.get("aktif", "evet")).lower() not in ("hayir", "hayır", "false", "0")


class UrunArama:
    """Bir firmanın ürün araması. gomucu None ise yalnız yazım benzerliği çalışır."""

    def __init__(self, depo, gomucu: Gomucu | None = None):
        self.depo, self.gomucu = depo, gomucu
        self._vektor: dict[str, array] = {}    # kod -> birim uzunlukta vektör
        self._zaman = 0.0
        self._kilit = threading.Lock()

    # ----------------------------------------------------------- vektörler
    def _vektorler(self) -> dict[str, array]:
        with self._kilit:
            if time.time() - self._zaman > ONBELLEK_SN:
                try:
                    self._vektor = {r["kod"]: _birim(vektor_oku(r["vektor"])) for r in self.depo.urun_vektorleri()}
                except Exception:
                    pass  # veritabanı bir an cevap vermezse eldekiyle devam
                self._zaman = time.time()
            return self._vektor

    def guncelle(self, urunler: list[dict]) -> int:
        """Eksik ya da adı değişmiş ürünlerin vektörünü üretir, silinmiş ürünlerinkini atar. Üretilen sayıyı döner."""
        if not self.gomucu:
            return 0
        aktifler = {u["kod"]: urun_metni(u) for u in urunler if aktif(u)}
        kayitli = {r["kod"]: r["ozet"] for r in self.depo.urun_vektorleri()}
        eksik = [(k, m) for k, m in sorted(aktifler.items()) if kayitli.get(k) != ozet(m)][:TUR_SINIRI]
        if eksik:
            vektorler = self.gomucu.gom([m for _, m in eksik])
            for (kod, metin), v in zip(eksik, vektorler):
                self.depo.urun_vektoru_kaydet(kod, ozet(metin), vektor_yaz(v))
        fazla = set(kayitli) - set(aktifler)
        if fazla:
            self.depo.urun_vektorlerini_sil(sorted(fazla))
        if eksik or fazla:
            with self._kilit:
                self._zaman = 0.0
        return len(eksik)

    # ----------------------------------------------------------- arama
    @staticmethod
    def ifadeler(metin: str) -> list[str]:
        """Mesajdaki ürün ifadeleri ("5 koli sıvı yağ" -> "sivi yag")."""
        sonuc = []
        for ham in satirlara_bol(metin)[:20]:
            m = satiri_coz(ham).urun_metni
            if m and m not in sonuc:
                sonuc.append(m)
        return sonuc or ([normalize(metin)] if normalize(metin) else [])

    def adaylar(self, metin: str, urunler: list[dict], ek_kodlar=(), k: int = 60, ifade_basi: int = 15) -> list[dict]:
        """Mesaja en yakın ürünler (en çok k). ek_kodlar (geçmiş sipariş, sepet, bekleyen soru) her zaman eklenir."""
        liste = [u for u in urunler if aktif(u)]
        kodla = {u["kod"]: u for u in liste}
        adlar = {u["kod"]: urun_metni(u) for u in liste}
        ifadeler = self.ifadeler(metin)
        secilen: list[str] = [c for c in ek_kodlar if c in kodla]
        anlam = self._anlam_siralari(ifadeler, kodla, ifade_basi)
        for i, ifade in enumerate(ifadeler):
            yazim = [kod for _, _, kod in process.extract(ifade, adlar, scorer=fuzz.WRatio, limit=ifade_basi)]
            # yazım ve anlam sonuçları sırayla harmanlanır: ikisi de ilk sıralara girer
            for a, b in zip(yazim + [None] * ifade_basi, (anlam[i] if anlam else []) + [None] * ifade_basi):
                for kod in (a, b):
                    if kod and kod not in secilen:
                        secilen.append(kod)
        return [kodla[c] for c in secilen[:k]]

    def _anlam_siralari(self, ifadeler: list[str], kodla: dict, n: int) -> list[list[str]] | None:
        if not (self.gomucu and ifadeler):
            return None
        vektor = {kod: v for kod, v in self._vektorler().items() if kod in kodla}
        if not vektor:
            return None
        try:
            sorgular = [_birim(v) for v in self.gomucu.gom(ifadeler)]
        except Exception as e:
            self.depo.log("urun_arama", {"ifade_sayisi": len(ifadeler)}, None, hata=f"{type(e).__name__}: {e}")
            return None
        sonuc = []
        for q in sorgular:
            puan = sorted(((_benzerlik(q, v), kod) for kod, v in vektor.items()), reverse=True)
            sonuc.append([kod for _, kod in puan[:n]])
        return sonuc
