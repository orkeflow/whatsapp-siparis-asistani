"""Hatali/belirsiz konusmalardan urun adi ogrenme.

- Bayiye ozel: siparis kaydedilince bayinin urun icin kullandigi soz -> urun eslesmesi kendiliginden ogrenilir.
  Sonraki aramada ayni soz bu urunu ilk aday ve 'kesin' yapar (bayi_aliskanligi).
- Firma geneli: ayni soz ayni urun icin ONERI_ESIGI kadar farkli bayide gorulurse panele ad onerisi
  duser, firma 'Ekle/Ekleme' der. Onaylanirsa urunun diger adlarina eklenir ve vektoru yenilenir.
"""
import logging
import os
import re

from . import gomme
from .db import satirlar
from .metin import sade

log = logging.getLogger("tezgah.ogrenme")
_DOLGU = {"istiyorum", "istiyoruz", "lazim", "ver", "verin", "gonder", "gonderin", "alayim", "alacagim", "alicam",
          "de", "da", "bir", "bi", "tane", "lutfen", "olsun", "yolla", "yollayin", "ekle", "ekleyin"}


def ifade_temizle(soz: str | None) -> str:
    """'iki koli beslik yag istiyorum' -> '5 yag': miktar+birim ve dolgu sozleri atilir, urun adi kalir."""
    m = sade(soz)
    # Yalniz birimli miktar atilir ('2 koli'). Yalin sayi birakilir: 'beslik yag' da '5 yag' olur, boyut kaybolmasin.
    m = re.sub(r"\b\d+(?:\.\d+)? (?:koli|paket|adet|cuval|kasa|tane)\b", " ", m)
    m = re.sub(r"\b1 (?:de|da)\b", " ", m)                       # 'bir de ...' (sade 'bir'i 1 yapar)
    return " ".join(k for k in m.split() if k not in _DOLGU).strip()


def urun_anlam_metni(u: dict) -> str:
    parca = [u["ad"]]
    if u.get("marka"):
        parca.append(f"Marka: {u['marka']}")
    if u.get("kategori"):
        parca.append(f"Kategori: {u['kategori']}")
    if u.get("diger_adlar"):
        parca.append(f"Diğer adları: {u['diger_adlar']}")
    birim = u["birim"] + (f" ({u['koli_ici']} adet)" if u.get("koli_ici") else "")
    parca.append(f"Satış birimi: {birim}")
    return ". ".join(parca)


def aliskanlik(c, firma_id: int, bayi_kodu: str | None, sorgu: str) -> dict | None:
    """Bu bayi bu sozu daha once hangi urun icin kullandi? Yoksa None."""
    ifade = ifade_temizle(sorgu)
    if not bayi_kodu or not ifade:
        return None
    r = satirlar(c, """
        select u.kod, u.ad, u.birim, u.koli_ici, u.fiyat, u.stok, a.sayac
        from bayi_urun_adlari a join bayiler b on b.id = a.bayi_id join urunler u on u.id = a.urun_id
        where a.firma_id = :f and lower(b.kod) = lower(:k) and b.aktif and u.aktif and similarity(a.ifade, :i) >= 0.75
        order by similarity(a.ifade, :i) desc, a.sayac desc, a.son_kullanim desc limit 1""",
                 f=firma_id, k=bayi_kodu.strip(), i=ifade)
    return r[0] if r else None


def siparisten_ogren(c, firma_id: int, bayi_id: int, eslesmeler: list[tuple[str, int]]) -> list[dict]:
    """eslesmeler: (bayinin_soyledigi, urun_id). Bayiye ozel kaydi gunceller; firma geneli icin yeni oneri dondurur."""
    esik = int(os.getenv("TEZGAH_ONERI_ESIGI", "2"))
    yeni_oneriler = []
    for orijinal, urun_id in eslesmeler:
        ifade = ifade_temizle(orijinal)
        if len(ifade) < 2:
            continue
        c.run("""insert into bayi_urun_adlari (firma_id, bayi_id, ifade, urun_id) values (:f, :b, :i, :u)
                 on conflict (bayi_id, ifade, urun_id) do update
                 set sayac = bayi_urun_adlari.sayac + 1, son_kullanim = now()""",
              f=firma_id, b=bayi_id, i=ifade, u=urun_id)
        urun = satirlar(c, "select ad, arama_metni from urunler where id=:u", u=urun_id)[0]
        if ifade in urun["arama_metni"]:
            continue                                      # zaten urunun adlarinda var, firmaya sormaya gerek yok
        bayi_sayisi = c.run("select count(distinct bayi_id) from bayi_urun_adlari where firma_id=:f and ifade=:i and urun_id=:u",
                            f=firma_id, i=ifade, u=urun_id)[0][0]
        if bayi_sayisi < esik:
            continue
        r = c.run("""insert into ad_onerileri (firma_id, ifade, ifade_orijinal, urun_id) values (:f, :i, :o, :u)
                     on conflict (firma_id, ifade, urun_id) do nothing returning id""",
                  f=firma_id, i=ifade, o=orijinal.strip(), u=urun_id)
        if r:
            yeni_oneriler.append({"id": r[0][0], "ifade_orijinal": orijinal.strip(), "urun_ad": urun["ad"],
                                  "bayi_sayisi": bayi_sayisi})
    return yeni_oneriler


def iptalde_geri_al(c, firma_id: int, siparis_id: int) -> None:
    """Iptal edilen siparisten ogrenilen bayi adlarini geri alir: sayac bir azalir, sifira inen ad silinir.
    Yoksa tek bir sahte siparis bayinin sozunu kalici olarak yanlis urune baglardi. Yalniz numarasi dogrulanmis
    siparisler ogretir, geri alinacak olan da onlardir."""
    for k in satirlar(c, """select s.bayi_id, k.urun_id, k.bayinin_soyledigi
                            from siparis_kalemleri k join siparisler s on s.id = k.siparis_id
                            where k.siparis_id=:s and s.firma_id=:f and s.numara_dogrulandi
                              and k.bayinin_soyledigi is not null""", s=siparis_id, f=firma_id):
        ifade = ifade_temizle(k["bayinin_soyledigi"])
        if len(ifade) < 2:
            continue
        p = dict(f=firma_id, b=k["bayi_id"], i=ifade, u=k["urun_id"])
        c.run("""update bayi_urun_adlari set sayac = sayac - 1
                 where firma_id=:f and bayi_id=:b and ifade=:i and urun_id=:u""", **p)
        c.run("""delete from bayi_urun_adlari
                 where firma_id=:f and bayi_id=:b and ifade=:i and urun_id=:u and sayac <= 0""", **p)


def oneri_karari(c, firma_id: int, oneri_id: int, onay: bool, kim: str | None = None) -> dict | None:
    """Firmanin karari (yalniz kendi onerisine). Onaysa urunun diger adlarina ekler, arama metnini ve vektorunu yeniler."""
    r = satirlar(c, """select o.id, o.firma_id, o.ifade_orijinal, o.durum, u.id as urun_id, u.ad, u.marka, u.kategori,
                              u.birim, u.koli_ici, u.diger_adlar
                       from ad_onerileri o join urunler u on u.id = o.urun_id
                       where o.id=:i and o.firma_id=:f""", i=oneri_id, f=firma_id)
    if not r or r[0]["durum"] != "bekliyor":
        return r[0] if r else None
    o = r[0]
    if onay:
        o["diger_adlar"] = ", ".join(filter(None, [o["diger_adlar"], o["ifade_orijinal"]]))
        arama_metni = sade(" ".join(filter(None, [o["ad"], o["marka"], o["diger_adlar"]])))
        v = gomme.sql_bicimi(gomme.vektor(urun_anlam_metni(o)))
        c.run("""update urunler set diger_adlar=:d, arama_metni=:a, gomme=cast(:v as vector) where id=:u""",
              d=o["diger_adlar"], a=arama_metni, v=v, u=o["urun_id"])
    c.run("update ad_onerileri set durum=:d, karar_zamani=now(), karar_veren=:k where id=:i and firma_id=:f",
          d="onaylandi" if onay else "reddedildi", k=kim, i=oneri_id, f=firma_id)
    o["durum"] = "onaylandi" if onay else "reddedildi"
    log.info("oneri_karari id=%s durum=%s", oneri_id, o["durum"])
    return o
