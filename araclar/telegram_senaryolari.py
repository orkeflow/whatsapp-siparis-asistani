"""Telegram düğmeli sipariş akışını baştan sona çalıştırır ve konuşma dökümünü JSON olarak yazar.

Telegram'a hiçbir şey gitmez: menü ekranları ve asistan cevapları doğrudan sipariş akışından alınır
(geçici SQLite, örnek veri veri/ornek_veri.json). Sitedeki örnek konuşmalar bu dökümden alınır.

Kullanım:  python araclar/telegram_senaryolari.py [cikti.json]
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.akis import Asistan  # noqa: E402
from app.depo import Depo  # noqa: E402
from app.katalog import Katalog, ornek_veri_yukle, telefon_normalize  # noqa: E402
from app.menu import Menu  # noqa: E402
from app.telegram import klavye  # noqa: E402

TZ = ZoneInfo("Europe/Istanbul")
SAAT = datetime(2026, 12, 7, 10, 15, tzinfo=TZ)   # mesai içi sabit saat: çıktı her çalıştırmada aynı


def _dugmeler(c: dict) -> list[tuple[str, str]]:
    """Telegram'da görünen (yazı, kimlik) çiftleri: telegram.klavye ile aynı dönüşüm."""
    k = klavye(c.get("butonlar")) or {}
    return [(d["text"], d.get("callback_data") or d.get("url", "")) for satir in k.get("inline_keyboard", []) for d in satir]


class Oturum:
    def __init__(self, depo: Depo, bayi_tel: str, saat: datetime = SAAT):
        self.k = Katalog(depo)
        self.a = Asistan(self.k, depo, "Europe/Istanbul", simdi=lambda: saat)
        self.m = Menu(self.a)
        self.tel = telefon_normalize(bayi_tel)
        self.satirlar: list[dict] = []
        self.son_dugmeler: dict[str, str] = {}

    def _ekle(self, kim: str, metin: str, dugmeler: list[str] | None = None):
        self.satirlar.append({"from": kim, "text": metin, **({"buttons": dugmeler} if dugmeler else {})})

    def _goster(self, ekranlar, cevaplar):
        self.son_dugmeler = {}
        for e in ekranlar:
            d = _dugmeler({"butonlar": {"satirlar": e.get("satirlar") or []}})
            self.son_dugmeler.update(dict(d))
            self._ekle("asistan", e["metin"], [y for y, _ in d])
        for c in self.m.dugme_ekle(self.tel, cevaplar):
            if c.get("alici") == self.tel:
                d = _dugmeler(c)
                self.son_dugmeler.update(dict(d))
                self._ekle("asistan", c["metin"], [y for y, _ in d])
            elif c.get("tur") == "yeni_siparis":
                self._ekle("toptanci", c["metin"], ["✅ Onayla", "❌ Reddet", "🖥 Panelde aç"])

    def ana(self):
        self._goster([self.m.ana(self.tel)], [])

    def bas(self, baslik: str):
        kimlik = self.son_dugmeler[baslik]
        self._ekle("bayi", baslik)
        if kimlik.startswith("m:"):
            self._goster(*self.m.isle(self.tel, kimlik))
        else:
            self._goster([], self.a.mesaj_isle(self.tel, kimlik))

    def bas_basi(self, bas: str):
        """Başlığı bu metinle başlayan düğmeye basar (ürün düğmeleri fiyatı da taşır)."""
        self.bas(next(b for b in self.son_dugmeler if b.startswith(bas)))


def senaryolar() -> list[dict]:
    depo = Depo("sqlite:///:memory:")
    ornek_veri_yukle(depo)
    depo.ayar_kaydet({"personel_kontrolu": "acik", "calisma_gunleri": "1,2,3,4,5,6,7"})
    cikti = []

    o = Oturum(depo, "05301110001")   # Yıldız Market
    o.ana(); o.bas("🛒 Sipariş ver"); o.bas("Yağ"); o.bas_basi("Ayçiçek Yağı 5 L"); o.bas("3")
    o.bas("➕ Ürün ekle"); o.bas("Makarna"); o.bas_basi("Makarna Burgu"); o.bas("10")
    o.bas("✅ Siparişi tamamla"); o.bas("Onayla")
    cikti.append({"id": "dugmeli-siparis", "title": "Düğmelerle verilen sipariş",
                  "note": "Bayi hiç yazı yazmaz: grubu, ürünü ve miktarı seçer, sepeti onaylar. Sipariş numaralı kaydedilir, size düğmeli bildirim gelir.",
                  "lines": o.satirlar})

    o = Oturum(depo, "05301110004")   # Akın Toptan
    o.ana(); o.bas("🛒 Sipariş ver"); o.bas("Yağ"); o.bas_basi("Mısırözü Yağı 5 L"); o.bas("🔢 Başka miktar")
    o.bas("5"); o.bas("0"); o.bas("✔ Ekle")
    secenek = next(b for b in o.son_dugmeler if b.startswith("1)"))
    o.bas(secenek)
    cikti.append({"id": "stok-yetmezse", "title": "Stok yetmeyince",
                  "note": "Bayi stoktakinden fazlasını seçer. Sistem siparişi kesmez; stoktaki miktarı ya da tanımlı alternatif ürünü düğmeyle önerir.",
                  "lines": o.satirlar})

    # önceki gün verilmiş bir sipariş (dökümde görünmez), bugün tek düğmeyle tekrarlanır
    dun = Oturum(depo, "05301110002", saat=datetime(2026, 12, 4, 11, 0, tzinfo=TZ))   # Bereket Bakkal
    dun.ana(); dun.bas("🛒 Sipariş ver"); dun.bas("Bakliyat ve Pirinç"); dun.bas_basi("Pirinç Baldo"); dun.bas("5")
    dun.bas("➕ Ürün ekle"); dun.bas("Salça"); dun.bas_basi("Domates Salçası 830"); dun.bas("2")
    dun.bas("✅ Siparişi tamamla"); dun.bas("Onayla")
    o = Oturum(depo, "05301110002")
    o.ana(); o.bas("🔁 Son siparişimi tekrarla"); o.bas("Onayla")
    cikti.append({"id": "son-siparisi-tekrarla", "title": "Son siparişi tekrarlamak",
                  "note": "Düzenli aynı ürünleri alan bayi tek düğmeyle son siparişini yeniden sepete koyar, onaylamadan önce düzenleyebilir.",
                  "lines": o.satirlar})
    return cikti


if __name__ == "__main__":
    yol = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("telegram_senaryolari.json")
    yol.write_text(json.dumps(senaryolar(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"yazıldı: {yol}")
