"""Telegram'da düğmeli sipariş: bayi isterse her şeyi düğmeyle yapar (ana menü → grup → ürün → miktar → sepet → onay).
Bayi yazarak da sipariş verebilir (2026-12-20); yazılı mesaj doğrudan akis.Asistan'a gider, menü aynı sepeti kullanır.

Düğme kimlikleri "m:" ile başlar (Telegram sınırı 64 bayt; ürün kodu en fazla 30 karakter). Sepet, sorular (stok, alışılmadık
miktar), özet ve onay WhatsApp'taki sipariş akışının aynısıdır (akis.Asistan): menü yalnız kalemi düğmeyle seçtirir.

Gezinme ekranları (menü, grup, ürün, miktar, sepet) basılan mesajın yerine yazılır ve taslak kaydı açmaz. Asistanın cevapları
(soru, özet, sipariş sonucu) Postacı üzerinden gider; düğmeli akışta onay beklemez (bayi her adımı kendisi seçti).
"""
from __future__ import annotations

import re
import uuid

from .akis import miktar_yaz, para
from .bayi_siparisleri import ISLEMLER, YARIM_KALAN, BayiSiparisleri
from .siparis_ekranlari import YarimIs

SAYFA = 8
HAZIR_MIKTARLAR = (1, 2, 3, 5, 10, 20)
RAKAM_SINIRI = 6
DIGER = "Diğer"


# hazır mesajlardaki "yazın / rakamla seçin" yönlendirmeleri (WhatsApp için); düğmeli akışta bayi yazmaz
_YAZ_IFADESI = re.compile(r"\s*ya da ONAY yazın", re.I)
_YAZ_CUMLESI = re.compile(r"yazabilirsiniz|yazın\b|yazınız|rakamla (?:seçin|cevaplayın)", re.I)


def yazisiz(metin: str) -> str:
    """Yazmaya yönlendiren cümleleri çıkarır (satır yapısı korunur)."""
    satirlar = []
    metin = re.sub(r"ONAY yazarsanız", "\"Onayla\"ya basarsanız", metin or "")
    metin = re.sub(r"\byazdınız\b", "seçtiniz", metin)   # bayi miktarı yazmadı, düğmeyle seçti
    for satir in _YAZ_IFADESI.sub("", metin).split("\n"):
        parcalar = re.split(r"(?<=[.!?:])\s+", satir)
        kalan = " ".join(p for p in parcalar if not _YAZ_CUMLESI.search(p))
        if kalan.strip() or not satir.strip():
            satirlar.append(kalan)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(satirlar)).strip()


def _d(baslik: str, kimlik: str) -> dict:
    return {"id": kimlik, "baslik": baslik}


ANA_MENU = _d("🏠 Ana Menü", "m:ana")   # 2026-12-24: her alt ekranda yeniden var (kullanıcı isteği)
URUN_EKLE = _d("➕ Ürün ekle", "m:siparis")


class Menu:
    def __init__(self, asistan, servis=None):
        """servis: SiparisServisi. Verilmezse verilmiş siparişlerin ekranları açılmaz (yalnız sepet)."""
        self.servis = servis
        self.a, self.k, self.depo = asistan, asistan.k, asistan.depo

    # ------------------------------------------------------------ yardımcılar
    def _durum(self, tel) -> tuple[str, dict]:
        durum, veri = self.depo.konusma_al(tel)
        veri.setdefault("sepet", []); veri.setdefault("sorular", [])
        return durum, veri

    def _gruplar(self) -> list[tuple[str, list[dict]]]:
        g: dict[str, list[dict]] = {}
        for u in self.k.urunler:
            if u.get("aktif", True):
                g.setdefault((u.get("grup") or "").strip() or DIGER, []).append(u)
        adlar = sorted((a for a in g if a != DIGER), key=lambda a: a.casefold())
        if DIGER in g:
            adlar.append(DIGER)
        return [(a, sorted(g[a], key=lambda u: u["ad"].casefold())) for a in adlar]

    @staticmethod
    def _urun_yazisi(u) -> str:
        fiyat = f" · {para(u['fiyat'])} TL" if u.get("fiyat") is not None else ""
        return f"{u['ad']} · {u.get('birim', '')}{fiyat}"

    def _sepet_ozeti(self, veri) -> str:
        if not veri["sepet"]:
            return "Sepetiniz boş."
        satirlar = [f"• {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']}" for k in veri["sepet"]]
        return "Sepetiniz:\n" + "\n".join(satirlar)

    # ------------------------------------------------------------ ekranlar
    def ana(self, tel, onek: str = "") -> dict:
        _, veri = self._durum(tel)
        n = len(veri["sepet"])
        bayi = self.k.gelen_bayi(tel) or {}
        firma = self.k.ayar_degeri("firma_adi", "") or "Sipariş Hattı"
        metin = (onek + "\n\n" if onek else "") + (f"🏪 {firma}\n\nHoş geldiniz, {bayi.get('bayi_adi', '')}.\n\nSiparişlerinizi aşağıdaki "
                                                      "düğmelerden oluşturabilir veya doğrudan mesaj yazarak iletebilirsiniz.")
        return {"metin": metin, "satirlar": [
            [_d("🛒 Sipariş Ver", "m:siparis"), _d(f"🧺 Sepetim ({n})" if n else "🧺 Sepetim", "m:sepet")],
            [_d("📦 Siparişlerim", "m:durum"), _d("🚚 Teslimat Takibi", "m:ol:t:0")],
            [_d("🔄 Tekrar Sipariş", "m:tl:0"), _d("💬 Destek", "m:destek")]]}

    def _destek(self) -> dict:
        yetkili, tel = self.k.ayar_degeri("yetkili_adi", ""), self.k.ayar_degeri("firma_telefon", "")
        kim = "\n".join(x for x in (f"Yetkili: {yetkili}" if yetkili else "", f"Telefon: +{tel}" if tel.isdigit() else f"Telefon: {tel}" if tel else "") if x)
        return {"metin": "💬 Destek\n\n" + (kim + "\n\n" if kim else "") + "Yola çıkan ya da teslim edilen bir siparişle ilgili sorunu Siparişlerim "
                         "bölümünden siparişi açıp \"Sorun Bildir\" düğmesiyle iletebilirsiniz.",
                "satirlar": [[_d("📦 Siparişlerim", "m:durum")], [_d("◀ Geri", "m:ana"), ANA_MENU]]}

    def _grup_ekrani(self) -> dict:
        gruplar = self._gruplar()
        if not gruplar:
            return {"metin": "Şu an sipariş verilebilecek ürün yok.", "satirlar": [[ANA_MENU]]}
        if len(gruplar) == 1:
            return self._urun_ekrani(0, 0)
        dugmeler = [_d(ad, f"m:g:{i}:0") for i, (ad, _) in enumerate(gruplar)]
        satirlar = [dugmeler[i:i + 2] for i in range(0, len(dugmeler), 2)] + [[_d("◀ Geri", "m:ana"), ANA_MENU]]
        return {"metin": "Hangi gruptan sipariş vereceksiniz?", "satirlar": satirlar}

    def _urun_ekrani(self, gi: int, sayfa: int) -> dict:
        gruplar = self._gruplar()
        if not 0 <= gi < len(gruplar):
            return self._grup_ekrani()
        ad, urunler = gruplar[gi]
        sayfa_sayisi = max(1, -(-len(urunler) // SAYFA))
        sayfa = min(max(sayfa, 0), sayfa_sayisi - 1)
        parca = urunler[sayfa * SAYFA:(sayfa + 1) * SAYFA]
        satirlar = [[_d(self._urun_yazisi(u), f"m:u:{u['kod']}:{gi}")] for u in parca]
        gezinti = []
        if sayfa > 0:
            gezinti.append(_d("◀ Önceki", f"m:g:{gi}:{sayfa - 1}"))
        if sayfa < sayfa_sayisi - 1:
            gezinti.append(_d("Sonraki ▶", f"m:g:{gi}:{sayfa + 1}"))
        if gezinti:
            satirlar.append(gezinti)
        satirlar.append([_d("◀ Geri", "m:siparis" if len(gruplar) > 1 else "m:ana"), ANA_MENU])
        baslik = ad + (f" ({sayfa + 1}/{sayfa_sayisi})" if sayfa_sayisi > 1 else "")
        return {"metin": f"{baslik}\nÜrün seçin:", "satirlar": satirlar}

    def _miktar_ekrani(self, tel, kod: str, gi: str) -> dict:
        u = self.k.urun(kod)
        if not u or not u.get("aktif", True):
            return {"metin": "Bu ürün artık listede yok.", "satirlar": [[URUN_EKLE]]}
        _, veri = self._durum(tel)
        sepette = sum(k["miktar"] for k in veri["sepet"] if k["kod"] == kod)
        b = u.get("birim", "")
        metin = self._urun_yazisi(u) + (f"\nSepette: {miktar_yaz(sepette)} {b}" if sepette else "") + f"\n\nKaç {b}?"
        hazir = [_d(str(m), f"m:a:{kod}:{m}") for m in HAZIR_MIKTARLAR]
        geri = f"m:g:{gi}:0" if gi.isdigit() else "m:siparis"
        if sepette:
            metin += " (sepettekine eklenir)"
        satirlar = [hazir[:3], hazir[3:], [_d("🔢 Başka miktar", f"m:k:{kod}:")]]
        if sepette:
            satirlar.append([_d("✏️ Sepetteki miktarı değiştir", f"m:d:{kod}")])
        return {"metin": metin, "satirlar": satirlar + [[_d("◀ Geri", geri), ANA_MENU]]}

    def _duzenle_ekrani(self, tel, kod: str, onek: str = "") -> dict:
        """Sepetteki kalemin miktarını değiştirme: +1 / -1, hazır miktarlar, tuş takımı, çıkar. Seçilen miktar
        sepettekinin YERİNE geçer (eklenmez)."""
        u = self.k.urun(kod)
        _, veri = self._durum(tel)
        kalem = next((k for k in veri["sepet"] if k["kod"] == kod), None)
        if not u or not kalem:
            return self._sepet_ekrani(tel, "Bu ürün sepetinizde yok.")
        m, b = kalem["miktar"], u.get("birim", "")
        yaz = lambda x: f"{x:g}"
        satir = []
        if m - 1 > 0:
            satir.append(_d(f"➖ 1 ({miktar_yaz(m - 1)})", f"m:s:{kod}:{yaz(m - 1)}"))
        satir.append(_d(f"➕ 1 ({miktar_yaz(m + 1)})", f"m:s:{kod}:{yaz(m + 1)}"))
        hazir = [_d(str(x), f"m:s:{kod}:{x}") for x in HAZIR_MIKTARLAR if x != m]
        metin = (onek + "\n\n" if onek else "") + f"{u['ad']}\nSepette: {miktar_yaz(m)} {b}\n\nYeni miktarı seçin (sepettekinin yerine geçer):"
        return {"metin": metin, "satirlar": [satir, hazir[:3], hazir[3:6], [_d("🔢 Başka miktar", f"m:t:{kod}:")],
                                             [_d("❌ Sepetten çıkar", f"m:c:{kod}")], [_d("◀ Geri", "m:sepet"), ANA_MENU]]}

    def _tus_takimi(self, kod: str, rakam: str, onek: str = "", degistir: bool = False) -> dict:
        """Rakam tuşları. degistir=True: sepetteki miktarın yerine geçer (m:t / m:s), değilse eklenir (m:k / m:a)."""
        u = self.k.urun(kod)
        if not u:
            return {"metin": "Bu ürün artık listede yok.", "satirlar": [[URUN_EKLE]]}
        on, onay, geri = ("m:t", ("✔ Kaydet", "m:s"), f"m:d:{kod}") if degistir else ("m:k", ("✔ Ekle", "m:a"), f"m:u:{kod}:-")
        rakam = "".join(c for c in rakam if c.isdigit())[:RAKAM_SINIRI].lstrip("0")
        tus = lambda c: _d(c, f"{on}:{kod}:{(rakam + c)[:RAKAM_SINIRI]}")
        satirlar = [[tus("1"), tus("2"), tus("3")], [tus("4"), tus("5"), tus("6")], [tus("7"), tus("8"), tus("9")],
                    [_d("⌫", f"{on}:{kod}:{rakam[:-1]}"), tus("0")]]
        if rakam:
            satirlar[-1].append(_d(onay[0], f"{onay[1]}:{kod}:{rakam}"))
        satirlar.append([_d("◀ Geri", geri), ANA_MENU])
        metin = (onek + "\n\n" if onek else "") + f"{u['ad']}\nMiktar: {rakam or '…'} {u.get('birim', '')}"
        return {"metin": metin, "satirlar": satirlar}

    def _sepet_ekrani(self, tel, onek: str = "") -> dict:
        _, veri = self._durum(tel)
        on = onek + "\n\n" if onek else ""
        if not veri["sepet"]:
            return {"metin": on + "Sepetiniz boş.", "satirlar": [[_d("🛒 Sipariş Ver", "m:siparis")], [_d("◀ Geri", "m:ana"), ANA_MENU]]}
        satirlar = [[_d(f"✏️ {k['ad']} ({miktar_yaz(k['miktar'])} {k['birim']})"[:64], f"m:d:{k['kod']}"),
                     _d("❌", f"m:c:{k['kod']}")] for k in veri["sepet"]]
        satirlar += [[_d("✅ Siparişi tamamla", "m:bitir")], [URUN_EKLE, _d("🗑 Sepeti boşalt", "m:bosalt")], [_d("◀ Geri", "m:ana"), ANA_MENU]]
        return {"metin": on + self._sepet_ozeti(veri) + "\n\nMiktarı değiştirmek için ürünün adına, çıkarmak için ❌ düğmesine basın.",
                "satirlar": satirlar}

    # ------------------------------------------------------------ işlemler
    def isle(self, tel: str, kimlik: str) -> tuple[list[dict], list]:
        """(ekranlar, asistan_cevaplari). Ekran: {"metin", "satirlar"}; asistan cevapları Postacı'ya gider."""
        bayi = self.k.gelen_bayi(tel)
        if not bayi:
            return [{"metin": self.k.mesaj("kayitsiz")}], []
        p = kimlik.split(":")
        islem = p[1] if len(p) > 1 else ""
        if islem not in YARIM_KALAN:
            YarimIs(self.depo, tel).sil()   # başka ekrana geçildi: yarım kalan sorun bildirimi ya da düzenleme kapanır
        if islem in ISLEMLER and self.servis:
            return BayiSiparisleri(self, self.servis, tel, bayi).isle(p)
        if islem == "destek":
            return [self._destek()], []
        if islem == "siparis":
            return [self._grup_ekrani()], []
        if islem == "g" and len(p) == 4 and p[2].isdigit() and p[3].isdigit():
            return [self._urun_ekrani(int(p[2]), int(p[3]))], []
        if islem == "u" and len(p) == 4:
            return [self._miktar_ekrani(tel, p[2], p[3])], []
        if islem == "k" and len(p) == 4:
            return [self._tus_takimi(p[2], p[3])], []
        if islem == "a" and len(p) == 4 and p[3].isdigit() and int(p[3]) > 0:
            return self._ekle(tel, bayi, p[2], int(p[3]))
        if islem == "sepet":
            return [self._sepet_ekrani(tel)], []
        if islem == "d" and len(p) == 3:
            return [self._duzenle_ekrani(tel, p[2])], []
        if islem == "t" and len(p) == 4:
            return [self._tus_takimi(p[2], p[3], degistir=True)], []
        if islem == "s" and len(p) == 4 and re.fullmatch(r"\d{1,6}(?:\.\d{1,3})?", p[3]) and float(p[3]) > 0:
            return self._ayarla(tel, bayi, p[2], float(p[3]))
        if islem == "c" and len(p) == 3:
            return self._cikar(tel, p[2])
        if islem == "bosalt":
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.ana(tel, "Sepetiniz boşaltıldı.")], []
        if islem == "bitir":
            return self._bitir(tel, bayi)
        if islem == "tekrar":
            return self._tekrar(tel, bayi)
        return [self.ana(tel)], []

    def _yeni_sepet(self, durum, veri) -> dict:
        return {"sepet": [], "sorular": [], "sepet_id": uuid.uuid4().hex} if durum == "BOS" else veri

    def _ekle(self, tel, bayi, kod, miktar) -> tuple[list[dict], list]:
        u = self.k.urun(kod)
        if not u or not u.get("aktif", True):
            return [{"metin": "Bu ürün artık listede yok.", "satirlar": [[URUN_EKLE]]}], []
        durum, veri = self._durum(tel)
        veri = self._yeni_sepet(durum, veri)
        if veri["sorular"] and veri["sorular"][0].get("kod") == kod:
            veri["sorular"].pop(0)   # bu ürün için bekleyen miktar/teyit/stok sorusunun yerine yeni miktar geçer
        bilgi = self.a._kalem_degerlendir(tel, bayi, veri, u, float(miktar), None, u["ad"])
        self.depo.log("menu_ekle", {"telefon": tel, "kod": kod, "miktar": miktar}, None)
        if veri["sorular"]:
            self.depo.konusma_kaydet(tel, "SORU", veri)
            return [], self.a._bicimle(tel, "", [self.a._soru_mesaji(veri["sorular"][0], [bilgi] if bilgi else [])], None)
        if not veri["sepet"]:
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.ana(tel, bilgi or "Ürün eklenemedi.")], []
        self.depo.konusma_kaydet(tel, "ONAY", veri)
        ust = (bilgi + "\n\n" if bilgi else "") + f"✔ {miktar_yaz(float(miktar))} {u.get('birim', '')} {u['ad']} sepete eklendi.\n\n"
        return [{"metin": ust + self._sepet_ozeti(veri),
                 "satirlar": [[URUN_EKLE], [_d("✅ Siparişi tamamla", "m:bitir")], [_d("🧺 Sepeti düzenle", "m:sepet"), ANA_MENU]]}], []

    def _ayarla(self, tel, bayi, kod, miktar: float) -> tuple[list[dict], list]:
        """Sepetteki kalemin miktarını verilen miktar yapar (stok, alışılmadık miktar ve birim denetimi yeniden yapılır)."""
        u = self.k.urun(kod)
        if not u or not u.get("aktif", True):
            return [self._sepet_ekrani(tel, "Bu ürün artık listede yok.")], []
        durum, veri = self._durum(tel)
        kalem = next((k for k in veri["sepet"] if k["kod"] == kod), None) if durum != "BOS" else None
        if kalem is None:   # sepette değilse (eski ekranın düğmesi) normal ekleme
            return self._ekle(tel, bayi, kod, miktar)
        veri["sepet"] = [k for k in veri["sepet"] if k["kod"] != kod]
        veri["sorular"] = [s for s in veri["sorular"] if s.get("kod") != kod]
        bilgi = self.a._kalem_degerlendir(tel, bayi, veri, u, float(miktar), None, u["ad"], kalem.get("kaynak"))
        self.depo.log("menu_miktar_degisti", {"telefon": tel, "kod": kod}, {"eski": kalem["miktar"], "yeni": miktar})
        if veri["sorular"]:
            self.a._kaydet(tel, "SORU", veri)
            return [], self.a._bicimle(tel, "", [self.a._soru_mesaji(veri["sorular"][0], [bilgi] if bilgi else [])], None)
        if not veri["sepet"]:
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.ana(tel, bilgi or "Sepetiniz boş.")], []
        self.a._kaydet(tel, "ONAY", veri)
        ust = (bilgi + "\n\n" if bilgi else "") + f"✔ {u['ad']} miktarı {miktar_yaz(float(miktar))} {u.get('birim', '')} oldu."
        return [self._sepet_ekrani(tel, ust)], []

    def _cikar(self, tel, kod) -> tuple[list[dict], list]:
        durum, veri = self._durum(tel)
        veri["sepet"] = [k for k in veri["sepet"] if k["kod"] != kod]
        veri["sorular"] = [s for s in veri["sorular"] if s.get("kod") != kod]
        if not veri["sepet"] and not veri["sorular"]:
            self.depo.konusma_kaydet(tel, "BOS", {})
        else:
            self.depo.konusma_kaydet(tel, "SORU" if veri["sorular"] else "ONAY", veri)
        return [self._sepet_ekrani(tel)], []

    def _bitir(self, tel, bayi) -> tuple[list[dict], list]:
        durum, veri = self._durum(tel)
        if veri["sorular"]:
            return [], self.a._bicimle(tel, "", [self.a._soru_mesaji(veri["sorular"][0])], None)
        if not veri["sepet"]:
            return [self.ana(tel, "Sepetiniz boş.")], []
        self.depo.konusma_kaydet(tel, "ONAY", veri)
        return [], self.a._bicimle(tel, "", [self.a._ozet_mesaji(tel, bayi, veri)], None)

    def _tekrar(self, tel, bayi, siparis: dict | None = None) -> tuple[list[dict], list]:
        durum, veri = self._durum(tel)
        veri = self._yeni_sepet(durum, veri)
        bilgiler = self.a._siparisi_tekrarla(tel, bayi, veri, siparis)
        if not veri["sepet"] and not veri["sorular"]:
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.ana(tel, "\n".join(bilgiler) or "Daha önce verilmiş bir siparişiniz yok.")], []
        return [], self.a._bicimle(tel, "", self.a._devam(tel, bayi, veri, bilgiler), None)

    # ------------------------------------------------------------ asistan cevaplarına düğme
    def dugme_ekle(self, tel: str, cevaplar: list[dict], yazi_kaynakli: bool = False) -> list[dict]:
        """Bayiye giden asistan cevaplarına menü düğmeleri eklenir: özetin altına "Ürün ekle", miktar sorusuna tuş takımı,
        menüye Telegram'ın "Menu" düğmesindeki /start götürür. Böylece bayi hiçbir adımda yazı yazmak zorunda kalmaz.
        yazi_kaynakli: bayi yazarak sipariş veriyor; "... yazın" yönlendirmeleri silinmez (yazı da kabul edilir)."""
        durum, veri = self._durum(tel)
        soru = veri["sorular"][0] if durum == "SORU" and veri["sorular"] else None
        for c in cevaplar:
            if c.get("alici") != tel:
                continue
            b = dict(c.get("butonlar") or {})
            secenekler = b.get("secenekler") or []
            if not yazi_kaynakli:
                c["metin"] = yazisiz(c["metin"])
            if any(str(s["id"]).startswith("onay:") for s in secenekler):
                b["satirlar"] = [[URUN_EKLE, _d("🧺 Sepeti düzenle", "m:sepet")]]
                c["metin"] += "\n\nOnaylamak için \"Onayla\" düğmesine basın."
            elif soru and soru.get("tur") == "miktar" and soru.get("kod") and not secenekler:
                b["satirlar"] = self._tus_takimi(soru["kod"], "")["satirlar"]
            satirlar = b.get("satirlar") or []
            if not any(d["id"] == "m:ana" for satir in satirlar for d in satir):
                b["satirlar"] = satirlar + [[ANA_MENU]]
            c["butonlar"] = b
        return cevaplar
