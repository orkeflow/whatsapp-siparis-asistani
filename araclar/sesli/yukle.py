"""Firmanin urun listesini, bayi listesini ve bilgi metnini yukler; anlam vektorlerini hesaplar.

Kullanim: python araclar/sesli/yukle.py <kisa-ad> <klasor>
Klasorde: urunler.xlsx, bayiler.xlsx, bilgi.md (hangisi varsa o yuklenir).
urunler.xlsx sutunlari: Kod, Ürün Adı, Marka, Kategori, Birim, Koli İçi, Fiyat, Stok, Diğer Adlar
bayiler.xlsx sutunlari: Kod, Bayi Adı, Yetkili, Telefon, Adres, Bölge
bilgi.md: her '## Baslik' bir bilgi parcasi olur.
"""
import re
import sys
from pathlib import Path

import openpyxl

import ortak  # noqa: F401

from app.sesli import gomme
from app.sesli.db import baglanti
from app.sesli.metin import sade, telefon
from app.sesli.ogrenme import urun_anlam_metni


def excel_satirlari(yol: Path) -> list[dict]:
    kitap = openpyxl.load_workbook(yol, read_only=True, data_only=True)
    try:
        satirlar = list(kitap.active.iter_rows(values_only=True))
    finally:
        kitap.close()   # salt okunur kitap dosyayi acik tutar (Windows'ta dosya silinemez/degistirilemez)
    basliklar = [str(b).strip() if b else "" for b in satirlar[0]]
    return [dict(zip(basliklar, s)) for s in satirlar[1:] if any(v not in (None, "") for v in s)]


def _metin(v) -> str | None:
    return str(v).strip() if v not in (None, "") else None


def _sayi(v):
    return None if v in (None, "") else v


def urunleri_yukle(c, firma_id: int, yol: Path):
    urunler = []
    for s in excel_satirlari(yol):
        u = {"kod": _metin(s.get("Kod")), "ad": _metin(s.get("Ürün Adı")), "marka": _metin(s.get("Marka")),
             "kategori": _metin(s.get("Kategori")), "birim": (_metin(s.get("Birim")) or "adet").lower(),
             "koli_ici": _sayi(s.get("Koli İçi")), "fiyat": _sayi(s.get("Fiyat")), "stok": _sayi(s.get("Stok")),
             "diger_adlar": _metin(s.get("Diğer Adlar"))}
        if not u["kod"] or not u["ad"]:
            continue
        u["arama_metni"] = sade(" ".join(filter(None, [u["ad"], u["marka"], u["diger_adlar"]])))
        urunler.append(u)
    for i in range(0, len(urunler), 100):
        grup = urunler[i:i + 100]
        for u, v in zip(grup, gomme.vektorler([urun_anlam_metni(u) for u in grup])):
            u["gomme"] = gomme.sql_bicimi(v)
    for u in urunler:
        c.run("""insert into urunler (firma_id, kod, ad, marka, kategori, birim, koli_ici, fiyat, stok, diger_adlar,
                                      aktif, arama_metni, gomme)
                 values (:f, :kod, :ad, :marka, :kategori, :birim, :koli_ici, :fiyat, :stok, :diger_adlar,
                         true, :arama_metni, cast(:gomme as vector))
                 on conflict (firma_id, kod) do update set ad=excluded.ad, marka=excluded.marka,
                   kategori=excluded.kategori, birim=excluded.birim, koli_ici=excluded.koli_ici,
                   fiyat=excluded.fiyat, stok=excluded.stok, diger_adlar=excluded.diger_adlar, aktif=true,
                   arama_metni=excluded.arama_metni, gomme=excluded.gomme""", f=firma_id, **u)
    c.run("update urunler set aktif=false where firma_id=:f and not (kod = any(cast(:k as text[])))",
          f=firma_id, k=[u["kod"] for u in urunler])
    print("urun:", len(urunler))


def bayileri_yukle(c, firma_id: int, yol: Path):
    """Bayi listesi tam listedir (urunlerdeki gibi): dosyada olmayan bayi pasif olur. Pasif bayi telefonla ya da
    adla tanınmaz, siparis veremez; eski siparisleri panelde kalir. Yeniden listeye girerse aktif olur."""
    kodlar = []
    for s in excel_satirlari(yol):
        kod, ad = _metin(s.get("Kod")), _metin(s.get("Bayi Adı"))
        if not kod or not ad:
            continue
        c.run("""insert into bayiler (firma_id, kod, ad, yetkili, telefon, adres, bolge, arama_metni, aktif)
                 values (:f, :kod, :ad, :y, :t, :a, :b, :m, true)
                 on conflict (firma_id, kod) do update set ad=excluded.ad, yetkili=excluded.yetkili,
                   telefon=excluded.telefon, adres=excluded.adres, bolge=excluded.bolge, arama_metni=excluded.arama_metni,
                   aktif=true""",
              f=firma_id, kod=kod, ad=ad, y=_metin(s.get("Yetkili")), t=telefon(_metin(s.get("Telefon"))),
              a=_metin(s.get("Adres")), b=_metin(s.get("Bölge")), m=sade(f"{ad} {kod}"))
        kodlar.append(kod)
    if not kodlar:
        sys.exit("bayi dosyasinda gecerli satir yok; hicbir bayi pasif yapilmadi")
    pasif = c.run("update bayiler set aktif=false where firma_id=:f and aktif and not (kod = any(cast(:k as text[]))) "
                  "returning kod", f=firma_id, k=kodlar)
    print("bayi:", len(kodlar), "| listede olmadigi icin pasif yapilan:", len(pasif or []))


def bilgiyi_yukle(c, firma_id: int, yol: Path):
    parcalar = []
    for blok in re.split(r"^## ", yol.read_text(encoding="utf-8"), flags=re.M)[1:]:
        baslik, _, govde = blok.partition("\n")
        if govde.strip():
            parcalar.append((baslik.strip(), govde.strip()))
    vektorler = gomme.vektorler([f"{b}\n{g}" for b, g in parcalar]) if parcalar else []
    c.run("begin")
    c.run("delete from bilgi_parcalari where firma_id=:f", f=firma_id)
    for (b, g), v in zip(parcalar, vektorler):
        c.run("insert into bilgi_parcalari (firma_id, baslik, metin, gomme) values (:f, :b, :g, cast(:v as vector))",
              f=firma_id, b=b, g=g, v=gomme.sql_bicimi(v))
    c.run("commit")
    print("bilgi parcasi:", len(parcalar))


if __name__ == "__main__":
    kisa_ad, klasor = sys.argv[1], Path(sys.argv[2])
    with baglanti() as c:
        r = c.run("select id from firmalar where kisa_ad=:k", k=kisa_ad)
        if not r:
            sys.exit("firma yok: once araclar/sesli/firma_ekle.py")
        fid = r[0][0]
        if (klasor / "urunler.xlsx").exists():
            urunleri_yukle(c, fid, klasor / "urunler.xlsx")
        if (klasor / "bayiler.xlsx").exists():
            bayileri_yukle(c, fid, klasor / "bayiler.xlsx")
        if (klasor / "bilgi.md").exists():
            bilgiyi_yukle(c, fid, klasor / "bilgi.md")
