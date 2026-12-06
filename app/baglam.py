"""Firma bağlamı: bir firmanın veri görünümü, kataloğu, asistanı ve postacısı bir arada.

Tek firmalı kurulumda yalnız 'varsayilan' bağlamı vardır. Çok firmalı kurulumda bağlamlar ilk
ihtiyaçta kurulur ve saklanır; firmanın numarası ya da durumu değişince unutulur, sonraki istekte
güncel bilgiyle yeniden kurulur.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass

from .akis import Asistan
from .depo import VARSAYILAN_FIRMA, Depo
from .katalog import Katalog, ornek_veri_yukle
from .mesajlasma import Postaci, gonderici_olustur
from .telegram import TelegramGonderici
from .urun_arama import UrunArama


@dataclass
class Baglam:
    firma_id: str
    depo: Depo
    katalog: Katalog
    asistan: Asistan
    postaci: Postaci


class Baglamlar:
    def __init__(self, kok: Depo, ayar, yz=None, cok_firma: bool = False, gomucu=None, kasa=None):
        self.kok, self.ayar, self.yz, self.cok_firma, self.gomucu, self.kasa = kok, ayar, yz, cok_firma, gomucu, kasa
        self._liste: dict[str, Baglam] = {}
        self._kilit = threading.Lock()
        # çok firmada hata bildirimleri Orkeflow'un kendi numarasından (KAPSO_PHONE_NUMBER_ID) gider
        self.sistem = (gonderici_olustur(ayar), kok) if cok_firma else None

    def al(self, firma_id: str) -> Baglam:
        with self._kilit:
            b = self._liste.get(firma_id)
            if b is None:
                b = self._liste[firma_id] = self._kur(firma_id)
            return b

    def _kur(self, firma_id: str) -> Baglam:
        if self.cok_firma:
            f = self.kok.firma_al(firma_id)
            if not f:
                raise KeyError(f"firma yok: {firma_id}")
            depo = self.kok.firma(firma_id)
            gonderici = self._gonderici(f, depo)
        else:
            if firma_id != VARSAYILAN_FIRMA:
                raise KeyError(f"tek firmalı kurulumda firma yok: {firma_id}")
            depo = self.kok
            if depo.katalog_bos_mu():
                # ilk açılış: mesaj metinleri ve ayarlar her zaman, örnek ürün/bayi yalnız ORNEK_VERI=evet ise
                ornek_veri_yukle(depo, sadece_ayar_ve_mesaj=os.getenv("ORNEK_VERI", "").lower() != "evet")
            gonderici = gonderici_olustur(self.ayar)
        katalog = Katalog(depo)
        asistan = Asistan(katalog, depo, self.ayar.SAAT_DILIMI, yz=self.yz, arama=UrunArama(depo, self.gomucu))
        postaci = Postaci(self.ayar, katalog, depo, gonderici, sistem=self.sistem)
        return Baglam(firma_id, depo, katalog, asistan, postaci)

    def _gonderici(self, f: dict, depo: Depo):
        """Firmanın kanalına göre gönderici: Telegram botu ya da (kenardaki) WhatsApp numarası. Kurulmamışsa None."""
        if (f.get("kanal") or "telegram") == "telegram":
            if not (f.get("telegram_bot_gizli") and self.kasa and self.kasa.hazir):
                return None
            anahtar = self.kasa.coz(f["telegram_bot_gizli"]).get("t")
            return TelegramGonderici(anahtar, depo) if anahtar else None
        return gonderici_olustur(self.ayar, f["kapso_numara_id"]) if f.get("kapso_numara_id") else None

    def unut(self, firma_id: str) -> None:
        with self._kilit:
            self._liste.pop(firma_id, None)

    def aktif_firmalar(self) -> list[str]:
        if not self.cok_firma:
            return [VARSAYILAN_FIRMA]
        return [f["id"] for f in self.kok.firmalar() if f["durum"] == "aktif"]
