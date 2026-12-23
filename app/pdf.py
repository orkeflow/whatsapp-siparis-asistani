"""Sipariş ve rapor PDF'leri (fpdf2). Yazı tipi projeyle gelir (Inter, açık lisans), Türkçe harfler eksiksiz basılır."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fpdf import FPDF

_FONT = Path(__file__).parent / "varlik" / "font"
SATIR_SINIRI = 2000
_TURUNCU, _KOYU, _SOLUK, _CIZGI = (255, 107, 0), (23, 23, 23), (100, 116, 139), (229, 231, 235)
SAYISAL = ("adet", "miktar", "para", "yuzde")


def para(x) -> str:
    return f"{float(x or 0):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def sayi(x) -> str:
    y = f"{float(x or 0):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return y.rstrip("0").rstrip(",") if "," in y else y


def tarih(x) -> str:
    x = str(x or "")
    return f"{x[8:10]}.{x[5:7]}.{x[:4]}" + (f" {x[11:16]}" if len(x) >= 16 else "") if len(x) >= 10 and x[4] == "-" else x


def bicim(x, tur: str) -> str:
    if x is None or x == "":
        return "-"
    if tur == "para":
        return para(x) + " TL"
    if tur in ("adet", "miktar"):
        return sayi(x)
    if tur == "yuzde":
        return "%" + sayi(x)
    return tarih(x) if tur == "tarih" else str(x)


class _Belge(FPDF):
    def __init__(self, firma: str, yatay: bool):
        super().__init__("L" if yatay else "P", "mm", "A4")
        self.firma = firma
        self.add_font("Inter", "", str(_FONT / "inter-Regular.ttf"))
        self.add_font("Inter", "B", str(_FONT / "inter-SemiBold.ttf"))
        self.set_margins(14, 14)
        self.set_auto_page_break(True, 16)
        self.alias_nb_pages()
        self.add_page()

    def footer(self):
        self.set_y(-11)
        self.set_font("Inter", "", 7.5)
        self.set_text_color(*_SOLUK)
        self.cell(self.epw / 2, 5, f"{self.firma} · Tezgah by Orkeflow")
        self.cell(self.epw / 2, 5, f"Sayfa {self.page_no()} / {{nb}}", align="R")

    def baslik(self, ad: str, alt: str, an: datetime):
        self.set_fill_color(*_TURUNCU)
        self.rect(14, 14, 1.4, 12, "F")
        self.set_xy(18, 13.4)
        self.yaz(15, "B", _KOYU)
        self.cell(0, 7, self.sigdir(ad, self.epw - 60))
        self.set_xy(18, 20.6)
        self.yaz(9, "", _SOLUK)
        self.cell(0, 5, self.sigdir(f"{self.firma} · {alt}", self.epw - 60))
        self.set_xy(14, 13.6)
        self.cell(0, 6, f"Hazırlanma: {an:%d.%m.%Y %H:%M}", align="R")
        self.set_y(32)

    def yaz(self, boy: float, stil: str = "", renk=_KOYU):
        self.set_font("Inter", stil, boy)
        self.set_text_color(*renk)

    def sigdir(self, metin: str, en: float) -> str:
        metin = " ".join(str(metin).split())
        if self.get_string_width(metin) <= en:
            return metin
        while metin and self.get_string_width(metin + "…") > en:
            metin = metin[:-1]
        return metin + "…"

    def tablo(self, sutunlar: list[dict], satirlar: list[list]):
        """Sütun enleri içeriğe göre paylaşılır; sığmayan metin kısaltılır, başlık her sayfada yinelenir."""
        self.yaz(8)
        yazilar = [[bicim(x, s["tur"]) for x, s in zip(r, sutunlar)] for r in satirlar]
        istek = []
        for i, s in enumerate(sutunlar):
            en = max([self.get_string_width(s["ad"]) * 1.08] + [self.get_string_width(y[i]) for y in yazilar[:300]]) + 4
            istek.append(en if s["tur"] in SAYISAL or s["tur"] == "tarih" else min(en, 90))
        esnek = [i for i, s in enumerate(sutunlar) if s["tur"] not in SAYISAL and s["tur"] != "tarih"] or [0]
        fark = self.epw - sum(istek)
        if fark < 0:
            pay = sum(istek[i] for i in esnek)
            for i in esnek:
                istek[i] = max(14, istek[i] + fark * istek[i] / pay)
            oran = min(1.0, self.epw / sum(istek))
            istek = [e * oran for e in istek]
        else:
            for i in esnek:
                istek[i] += fark / len(esnek)

        def bas():
            self.yaz(8, "B", _SOLUK)
            self.set_draw_color(*_CIZGI)
            for e, s in zip(istek, sutunlar):
                self.cell(e, 7, self.sigdir(s["ad"], e - 2), border="B", align="R" if s["tur"] in SAYISAL else "L")
            self.ln()
            self.yaz(8)
        bas()
        for y in yazilar:
            if self.get_y() + 6.4 > self.page_break_trigger:
                self.add_page()
                bas()
            for e, s, x in zip(istek, sutunlar, y):
                self.cell(e, 6.4, self.sigdir(x, e - 2), border="B", align="R" if s["tur"] in SAYISAL else "L")
            self.ln()

    def ozet(self, kalemler: list[dict]):
        """Etiket ve değer kutuları, satıra en çok dört."""
        en = self.epw / 4
        for i in range(0, len(kalemler), 4):
            y = self.get_y()
            for j, k in enumerate(kalemler[i:i + 4]):
                self.set_xy(14 + j * en, y)
                self.yaz(7.5, "", _SOLUK)
                self.cell(en, 4.5, self.sigdir(k["ad"], en - 3))
                self.set_xy(14 + j * en, y + 4.5)
                self.yaz(11, "B")
                self.cell(en, 6, self.sigdir(bicim(k["deger"], k["tur"]), en - 3))
            self.set_y(y + 14)
        self.ln(1)


def rapor_pdf(r: dict, firma: str, an: datetime) -> bytes:
    p = _Belge(firma, yatay=len(r["sutunlar"]) > 6)
    p.baslik(r["baslik"], r["aralik"], an)
    if r["ozet"]:
        p.ozet(r["ozet"])
    if r["satirlar"]:
        p.tablo(r["sutunlar"], r["satirlar"][:SATIR_SINIRI])
    else:
        p.yaz(9.5, "", _SOLUK)
        p.cell(0, 8, "Bu aralıkta kayıt yok.")
        p.ln()
    notlar = list(r.get("notlar") or [])
    if len(r["satirlar"]) > SATIR_SINIRI:
        notlar.append(f"PDF'te ilk {SATIR_SINIRI} satır gösterilir. Tamamı için Excel dosyasını indirin.")
    p.ln(3)
    p.yaz(8, "", _SOLUK)
    for n in notlar:
        p.multi_cell(0, 4.6, n, new_x="LMARGIN", new_y="NEXT")
    return bytes(p.output())


def siparis_pdf(s: dict, firma: str, durum: str, an: datetime) -> bytes:
    p = _Belge(firma, yatay=False)
    p.baslik(f"Sipariş {s['siparis_no']}", tarih(s["tarih"]), an)
    p.ozet([{"ad": "Bayi", "deger": s["bayi_adi"], "tur": "metin"}, {"ad": "Telefon", "deger": "0" + s["telefon"][2:], "tur": "metin"},
            {"ad": "Durum", "deger": durum, "tur": "metin"}, {"ad": "Kalem", "deger": len(s["kalemler"]), "tur": "adet"}])
    p.tablo([{"ad": "Kod", "tur": "metin"}, {"ad": "Ürün", "tur": "metin"}, {"ad": "Miktar", "tur": "miktar"}, {"ad": "Birim", "tur": "metin"},
             {"ad": "Birim fiyat", "tur": "para"}, {"ad": "Tutar", "tur": "para"}],
            [[k["kod"], k["ad"], k["miktar"], k["birim"], k["fiyat"], k["tutar"] if k["fiyat"] is not None else None] for k in s["kalemler"]])
    p.ln(3)
    for ad, deger, kalin in (("Ara toplam", s["ara_toplam"], False), (f"İskonto (%{sayi(s['iskonto_orani'])})", s["iskonto"], False),
                             ("Genel toplam", s["toplam"], True)):
        p.yaz(11 if kalin else 9, "B" if kalin else "", _KOYU if kalin else _SOLUK)
        p.cell(p.epw - 42, 6.4, ad, align="R")
        p.cell(42, 6.4, para(deger) + " TL", align="R")
        p.ln()
    if any(k["fiyat"] is None for k in s["kalemler"]):
        p.ln(2)
        p.yaz(8.5, "", _SOLUK)
        p.multi_cell(0, 5, "Fiyatı eksik ürün var, toplam kesin değildir.")
    return bytes(p.output())
