"""Siparis kaydetme ve gecmis siparis okuma."""
from datetime import datetime, timedelta, timezone

from .db import satirlar

TR_SAATI = timezone(timedelta(hours=3))


class SiparisHatasi(Exception):
    def __init__(self, sorunlar: list[dict]):
        super().__init__("siparis kaydedilemedi")
        self.sorunlar = sorunlar


def _bayi(c, firma_id: int, bayi_kodu: str) -> dict | None:
    r = satirlar(c, "select id, kod, ad, yetkili, telefon, bolge from bayiler where firma_id=:f and lower(kod)=lower(:k) "
                    "and aktif", f=firma_id, k=bayi_kodu.strip())
    return r[0] if r else None


def gecen_siparis(c, firma_id: int, bayi_kodu: str) -> dict:
    b = _bayi(c, firma_id, bayi_kodu)
    if not b:
        return {"bulundu": False, "neden": "bayi_yok"}
    s = satirlar(c, """select id, no, olusturma from siparisler
                       where firma_id=:f and bayi_id=:b and durum <> 'iptal'
                       order by olusturma desc limit 1""", f=firma_id, b=b["id"])
    if not s:
        return {"bulundu": False, "neden": "onceki_siparis_yok"}
    kalemler = satirlar(c, """select u.kod as urun_kodu, k.urun_ad as ad, k.miktar, k.birim
                              from siparis_kalemleri k join urunler u on u.id = k.urun_id
                              where k.siparis_id=:s order by k.id""", s=s[0]["id"])
    return {"bulundu": True, "siparis_no": s[0]["no"],
            "tarih": s[0]["olusturma"].astimezone(TR_SAATI).strftime("%d.%m.%Y"), "kalemler": kalemler}


def kaydet(c, firma_id: int, bayi_kodu: str, kalemler: list[dict], notu: str | None, cagri_id: str | None,
           numara_dogrulandi: bool = True) -> dict:
    b = _bayi(c, firma_id, bayi_kodu)
    if not b:
        raise SiparisHatasi([{"sorun": "bayi_yok", "bayi_kodu": bayi_kodu}])
    if not kalemler:
        raise SiparisHatasi([{"sorun": "kalem_yok"}])

    # Ayni urun tek satir: urun kodu kucuk harfle eslenir (urun aramasi da oyle). Yoksa "yag-1" ve "YAG-1" iki satir
    # olur, her biri stogu ayri ayri gecer ve stok eksiye duser; iptal de yalniz birini geri koyar.
    birlesik: dict[str, int] = {}
    ilk_kod: dict[str, str] = {}
    sozler: dict[str, str] = {}
    for k in kalemler:
        kod, miktar = str(k.get("urun_kodu", "")).strip(), k.get("miktar")
        if not isinstance(miktar, int) or isinstance(miktar, bool) or miktar <= 0:
            raise SiparisHatasi([{"sorun": "gecersiz_miktar", "urun_kodu": kod, "miktar": miktar}])
        a = kod.lower()
        birlesik[a] = birlesik.get(a, 0) + miktar
        ilk_kod.setdefault(a, kod)
        if (k.get("bayinin_soyledigi") or "").strip():
            sozler.setdefault(a, k["bayinin_soyledigi"].strip())   # iptalde ogrenilen ad geri alinsin diye saklanir

    urunler = {u["kod"].lower(): u for u in satirlar(
        c, "select id, kod, ad, birim, fiyat, stok, aktif from urunler where firma_id=:f and lower(kod) = any(cast(:k as text[]))",
        f=firma_id, k=list(birlesik))}
    sorunlar, satirlar_ = [], []
    for a, miktar in birlesik.items():
        u = urunler.get(a)
        if not u or not u["aktif"]:
            sorunlar.append({"sorun": "urun_yok", "urun_kodu": ilk_kod[a]})
        elif u["stok"] is not None and u["stok"] < miktar:
            sorunlar.append(_yetersiz(ilk_kod[a], u, miktar, u["stok"]))
        else:
            satirlar_.append((u, miktar, sozler.get(a), ilk_kod[a]))
    if sorunlar:
        raise SiparisHatasi(sorunlar)

    simdi = datetime.now(TR_SAATI)
    gun = simdi.strftime("%y%m%d")
    c.run("begin")
    try:
        c.run("select pg_advisory_xact_lock(:f)", f=firma_id)  # ayni firmada sira numarasi cakismasin
        sira = c.run("select count(*) from siparisler where firma_id=:f and no like :p",
                     f=firma_id, p=f"TZ-{gun}-%")[0][0] + 1
        no = f"TZ-{gun}-{sira:03d}"
        toplam = sum(float(u["fiyat"] or 0) * m for u, m, _, _ in satirlar_)
        sid = c.run("""insert into siparisler (firma_id, no, bayi_id, notu, toplam, cagri_id, numara_dogrulandi)
                       values (:f, :no, :b, :n, :t, :c, :d) returning id""",
                    f=firma_id, no=no, b=b["id"], n=notu or None, t=toplam, c=cagri_id, d=numara_dogrulandi)[0][0]
        for u, m, soz, kod in satirlar_:
            # stok islem icinde, kosullu duser: on denetimden sonra yaristan bir siparis stogu tukettiyse kayit geri alinir
            if not c.run("update urunler set stok = stok - :m where id=:u and (stok is null or stok >= :m) returning id",
                         m=m, u=u["id"]):
                kalan = c.run("select stok from urunler where id=:u", u=u["id"])[0][0]
                raise SiparisHatasi([_yetersiz(kod, u, m, kalan)])
            c.run("""insert into siparis_kalemleri (siparis_id, urun_id, urun_ad, miktar, birim, birim_fiyat, bayinin_soyledigi)
                     values (:s, :u, :a, :m, :b, :p, :soz)""",
                  s=sid, u=u["id"], a=u["ad"], m=m, b=u["birim"], p=u["fiyat"], soz=soz)
        c.run("commit")
    except Exception:
        c.run("rollback")
        raise
    return {"siparis_no": no, "bayi": b,
            "kalemler": [{"ad": u["ad"], "miktar": m, "birim": u["birim"]} for u, m, _, _ in satirlar_],
            "toplam": toplam, "notu": notu, "saat": simdi.strftime("%H:%M")}


def _yetersiz(kod: str, u: dict, istenen: int, stok) -> dict:
    return {"sorun": "yetersiz_stok", "urun_kodu": kod, "ad": u["ad"], "istenen": istenen,
            "verilebilecek": max(stok or 0, 0), "birim": u["birim"]}
