"""Müşterinin panelden yönettiği bilgiler: ürünler, bayiler, mesaj metinleri, ayarlar.

Hepsi Railway veritabanında durur. Okumalar kısa süre önbellekte tutulur; panelden yapılan her
değişiklik önbelleği hemen yeniler.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from .eslestirme import normalize

ORNEK_DOSYA = Path(__file__).resolve().parent.parent / "veri" / "ornek_veri.json"


def telefon_normalize(tel: str) -> str:
    rakam = "".join(c for c in str(tel or "") if c.isdigit())
    if rakam.startswith("0") and len(rakam) == 11:
        rakam = "90" + rakam[1:]
    elif len(rakam) == 10 and rakam[0] in "2345":
        rakam = "90" + rakam
    return rakam


def gelen_numara(tel: str) -> str:
    """WhatsApp'tan gelen gönderen numarası ülke koduyla gelir. Türkiye öneki yalnız yerel yazıma (0 ile 11 hane)
    eklenir; 10 haneli yabancı numara (ör. Küba +53 5...) Türk numarasına çevrilip bir bayinin yerine geçemez."""
    rakam = "".join(c for c in str(tel or "") if c.isdigit())
    return "90" + rakam[1:] if rakam.startswith("0") and len(rakam) == 11 else rakam


_ALAN = re.compile(r"\{(\w+)\}")  # mesaj metnindeki düz {alan}


def varsayilan_mesajlar() -> dict[str, str]:
    """Kurulumla gelen mesaj metinleri (panelde "varsayılana dön" için)."""
    veri = json.loads(ORNEK_DOSYA.read_text(encoding="utf-8"))
    return {m["anahtar"]: m["metin"] for m in veri["Mesajlar"]}


def ornek_veri_yukle(depo, sadece_ayar_ve_mesaj: bool = False) -> None:
    """Boş veritabanına örnek ürün, bayi, mesaj ve ayarları yazar."""
    veri = json.loads(ORNEK_DOSYA.read_text(encoding="utf-8"))
    for m in veri["Mesajlar"]:
        depo.mesaj_kaydet(m["anahtar"], m["metin"])
    depo.ayar_kaydet({a["anahtar"]: a["deger"] for a in veri["Ayarlar"]})
    if sadece_ayar_ve_mesaj:
        return
    for u in veri["Urunler"]:
        depo.urun_kaydet({**u, "aktif": str(u.get("aktif", "evet")).lower() != "hayir"})
    for b in veri["Bayiler"]:
        depo.bayi_kaydet({**b, "telefon": telefon_normalize(b["telefon"]), "aktif": str(b.get("aktif", "evet")).lower() != "hayir"})


# Kurulumla gelen metnin eski sürümü firmanın kaydında aynen duruyorsa firma onu değiştirmemiştir: yeni varsayılan
# gösterilir. Firmanın kendi yazdığı metne dokunulmaz (kayıt da değişmez).
ESKI_VARSAYILANLAR = {
    "yeni_siparis": "Yeni sipariş: {siparis_no}\nBayi: {bayi}\n{kalemler}\nToplam: {toplam} TL",
    "personel_onayladi": "{siparis_no} numaralı siparişiniz onaylandı, hazırlanıyor.\n{kalemler}\nToplam: {toplam} TL",
}


class Katalog:
    kaynak = "veritabani"

    def __init__(self, depo, onbellek_sn: int = 60):
        self.depo = depo
        self.onbellek_sn = onbellek_sn
        self._veri: dict | None = None
        self._zaman = 0.0
        self._kilit = threading.Lock()
        self._varsayilan_mesaj = varsayilan_mesajlar()

    def veri(self, zorla: bool = False) -> dict:
        with self._kilit:
            if zorla or self._veri is None or time.time() - self._zaman > self.onbellek_sn:
                try:
                    urunler = self.depo.urunler()
                    bayiler = {b["telefon"]: b for b in self.depo.bayiler() if b["aktif"]}
                    self._veri = {"urunler": urunler, "urun_kod": {u["kod"]: u for u in urunler}, "bayiler": bayiler,
                                  "mesajlar": {**self._varsayilan_mesaj, **{a: m for a, m in self.depo.mesaj_metinleri().items()
                                                                              if m != ESKI_VARSAYILANLAR.get(a)}},
                                  "ayarlar": self.depo.ayarlar()}
                    self._zaman = time.time()
                except Exception:
                    if self._veri is None:
                        raise
                    # veritabanı bir an cevap vermezse eldeki veriyle devam et
            return self._veri

    def anlik(self) -> "Katalog":
        """Şu anki verinin donmuş kopyası. Veritabanı işlemi içinde yalnız bu kullanılır: canlı katalog önbelleğini
        yenilemek isterse kendi kilidiyle veritabanı kilidini ters sırada bekler ve iki istek birbirini kilitler."""
        return _AnlikKatalog(self.veri())

    def yenile(self) -> dict:
        return self.veri(zorla=True)

    # --- kısayollar ---
    @property
    def urunler(self) -> list[dict]:
        return self.veri()["urunler"]

    def urun(self, kod: str) -> dict | None:
        return self.veri()["urun_kod"].get(kod)

    def bayi(self, telefon: str) -> dict | None:
        return self.veri()["bayiler"].get(telefon_normalize(telefon))

    def gelen_bayi(self, telefon: str) -> dict | None:
        """WhatsApp'tan yazan numaranın bayisi (numara ülke koduyla eşleşmeli)."""
        return self.veri()["bayiler"].get(gelen_numara(telefon))

    def ayar_degeri(self, anahtar: str, varsayilan: str = "") -> str:
        return self.veri()["ayarlar"].get(anahtar) or varsayilan

    def ayarlari_kaydet(self, degerler: dict[str, str]) -> None:
        self.depo.ayar_kaydet(degerler)
        self.yenile()

    def mesaj(self, anahtar: str, **degerler) -> str:
        sablon = self.veri()["mesajlar"].get(anahtar)
        if sablon is None:
            sablon = "[eksik mesaj metni: " + anahtar + "]"
        # mesaj metinlerinde {firma} ve {firma_telefon} her zaman kullanılabilir
        degerler = {"firma": self.ayar_degeri("firma_adi", ""), "firma_telefon": self.ayar_degeri("firma_telefon", ""),
                    **degerler}
        # str.format kullanılmaz: firmanın yazdığı metindeki "{firma:{firma}}" gibi biçim ifadeleri
        # ortak sunucuda dev metin üretip belleği bitirebilir. Yalnız düz {alan} değiştirilir, bilinmeyen kalır.
        return _ALAN.sub(lambda m: str(degerler[m.group(1)]) if m.group(1) in degerler else m.group(0), sablon)

    def alternatif(self, urun: dict) -> dict | None:
        """Önce ürüne tanımlı alternatif, yoksa aynı başlıklı stoklu ürün."""
        alt = self.urun(str(urun.get("alternatif_kod", "")).strip())
        if alt and alt.get("aktif", True) and (alt.get("stok") or 0) > 0:
            return alt
        ilk = normalize(urun["ad"]).split()[0]
        for u in self.urunler:
            if u["kod"] != urun["kod"] and u.get("aktif", True) and normalize(u["ad"]).split()[0] == ilk and (u.get("stok") or 0) > 0:
                return u
        return None


class _AnlikKatalog(Katalog):
    def __init__(self, veri: dict):
        self._veri = veri

    def veri(self, zorla: bool = False) -> dict:
        return self._veri
