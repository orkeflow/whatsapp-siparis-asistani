"""Sesli panelin veri katmani: siparis listesi/ayrintisi, durum degistirme, ad onerileri.
Her siparis sorgusu firma_id ile suzulur; firma oturumdan gelir, kullanicidan asla."""
from datetime import date, datetime, time, timedelta

from . import ogrenme
from .db import satirlar
from .metin import sade
from .siparis import TR_SAATI

DURUMLAR = {"yeni": "Yeni", "hazirlaniyor": "Hazırlanıyor", "yolda": "Yola çıktı", "teslim": "Teslim edildi",
            "iptal": "İptal"}
GECISLER = {"yeni": ("hazirlaniyor", "iptal"), "hazirlaniyor": ("yolda", "iptal"), "yolda": ("teslim",)}


class DurumHatasi(Exception):
    pass


def gecis_izinli(eski: str, yeni: str) -> bool:
    return yeni in GECISLER.get(eski, ())


# --- firmalar (yonetici eslestirmesi) ---

def firmalar(c) -> list[dict]:
    return satirlar(c, "select id, kisa_ad, ad from firmalar order by ad")


def yeni_sayisi(c, firma_id: int) -> int:
    return int(c.run("select count(*) from siparisler where firma_id=:f and durum='yeni'", f=firma_id)[0][0])


# --- siparisler ---

def _tr(an: datetime) -> datetime:
    return an.astimezone(TR_SAATI)


def siparisler(c, firma_id: int, bas: date, bit: date, ara: str | None = None, durum: str | None = None) -> list[dict]:
    sql = """select s.no, s.olusturma, s.durum, s.toplam, s.numara_dogrulandi, b.ad as bayi_ad, b.kod as bayi_kod,
                    (select count(*) from siparis_kalemleri k where k.siparis_id = s.id) as kalem_sayisi
             from siparisler s join bayiler b on b.id = s.bayi_id
             where s.firma_id=:f and s.olusturma >= :bas and s.olusturma < :bit"""
    p = {"f": firma_id, "bas": datetime.combine(bas, time(), TR_SAATI),
         "bit": datetime.combine(bit + timedelta(days=1), time(), TR_SAATI)}
    if durum in DURUMLAR:
        sql += " and s.durum = :d"
        p["d"] = durum
    if aranan := sade(ara):
        sql += " and (b.arama_metni like :a or lower(b.kod) like :a)"
        p["a"] = f"%{aranan}%"
    sql += " order by s.olusturma desc limit 500"
    sonuc = satirlar(c, sql, **p)
    for s in sonuc:
        an = _tr(s.pop("olusturma"))
        s["saat"], s["tarih"] = an.strftime("%H:%M"), an.strftime("%d.%m.%Y")
        s["toplam"] = float(s["toplam"] or 0)
    return sonuc


def siparis(c, firma_id: int, no: str) -> dict | None:
    r = satirlar(c, """select s.id, s.no, s.durum, s.notu, s.toplam, s.cagri_id, s.olusturma,
                              b.ad as bayi_ad, b.kod as bayi_kod, b.yetkili, b.telefon, b.adres, b.bolge,
                              s.numara_dogrulandi
                       from siparisler s join bayiler b on b.id = s.bayi_id
                       where s.firma_id=:f and s.no=:n""", f=firma_id, n=no)
    if not r:
        return None
    s = r[0]
    an = _tr(s.pop("olusturma"))
    s["saat"], s["tarih"] = an.strftime("%H:%M"), an.strftime("%d.%m.%Y")
    s["toplam"] = float(s["toplam"] or 0)
    s["kalemler"] = satirlar(c, """select urun_ad as ad, miktar, birim, birim_fiyat from siparis_kalemleri
                                  where siparis_id=:s order by id""", s=s["id"])
    for k in s["kalemler"]:
        k["tutar"] = float(k["birim_fiyat"] or 0) * k["miktar"]
    s["ozet"] = None
    if s["cagri_id"]:
        o = satirlar(c, "select ozet, sure_sn from cagrilar where cagri_id=:cid and firma_id=:f", cid=s["cagri_id"], f=firma_id)
        if o:
            s["ozet"], s["sure_sn"] = o[0]["ozet"], o[0]["sure_sn"]
    s["hareketler"] = satirlar(c, """select eski, yeni, kim, zaman from siparis_hareketleri
                                    where siparis_id=:s order by zaman""", s=s["id"])
    for h in s["hareketler"]:
        h["zaman"] = _tr(h["zaman"]).strftime("%d.%m %H:%M")
    s["sonraki"] = GECISLER.get(s["durum"], ())
    return s


def durum_degistir(c, firma_id: int, no: str, yeni: str, kim: str | None) -> dict:
    r = satirlar(c, "select id, durum from siparisler where firma_id=:f and no=:n", f=firma_id, n=no)
    if not r:
        raise DurumHatasi("Sipariş bulunamadı.")
    sid, eski = r[0]["id"], r[0]["durum"]
    if not gecis_izinli(eski, yeni):
        raise DurumHatasi(f"Bu sipariş \"{DURUMLAR.get(eski, eski)}\" durumunda, "
                          f"\"{DURUMLAR.get(yeni, yeni)}\" yapılamaz.")
    c.run("begin")
    try:
        if not c.run("update siparisler set durum=:y where id=:i and durum=:e returning id", y=yeni, i=sid, e=eski):
            raise DurumHatasi("Sipariş bu arada başka biri tarafından değiştirildi. Sayfayı yenileyin.")
        if yeni == "iptal":
            # urun basina toplam: eski siparislerde ayni urun iki satir olabilir, satir satir eklemek birini kacirir
            c.run("""update urunler u set stok = u.stok + k.m
                     from (select urun_id, sum(miktar) as m from siparis_kalemleri where siparis_id=:s group by urun_id) k
                     where u.id = k.urun_id and u.stok is not null""", s=sid)
            ogrenme.iptalde_geri_al(c, firma_id, sid)
        c.run("insert into siparis_hareketleri (siparis_id, eski, yeni, kim) values (:s, :e, :y, :k)",
              s=sid, e=eski, y=yeni, k=kim)
        c.run("commit")
    except Exception:
        c.run("rollback")
        raise
    return {"no": no, "eski": eski, "yeni": yeni}


def son_durum(c, firma_id: int) -> dict:
    """Panelin 15 saniyede bir sordugu ozet: en son siparis, bekleyen 'yeni' sayisi, bekleyen oneri sayisi."""
    r = satirlar(c, """select (select no from siparisler where firma_id=:f order by olusturma desc, id desc limit 1) as son_no,
                              (select count(*) from siparisler where firma_id=:f and durum='yeni') as yeni_sayisi,
                              (select count(*) from ad_onerileri where firma_id=:f and durum='bekliyor') as oneri""",
                 f=firma_id)[0]
    return {"son_no": r["son_no"], "yeni_sayisi": int(r["yeni_sayisi"]), "oneri": int(r["oneri"])}


# --- ad onerileri ---

def oneri_sayisi(c, firma_id: int) -> int:
    return c.run("select count(*) from ad_onerileri where firma_id=:f and durum='bekliyor'", f=firma_id)[0][0]


def bekleyen_oneriler(c, firma_id: int) -> list[dict]:
    """Birden cok bayinin ayni urune verdigi yeni ad: firma 'Ekle' derse herkes icin gecerli olur."""
    sonuc = satirlar(c, """
        select o.id, o.ifade_orijinal, o.olusturma, u.kod as urun_kod, u.ad as urun_ad,
               (select count(distinct a.bayi_id) from bayi_urun_adlari a
                where a.firma_id = o.firma_id and a.ifade = o.ifade and a.urun_id = o.urun_id) as bayi_sayisi
        from ad_onerileri o join urunler u on u.id = o.urun_id
        where o.firma_id=:f and o.durum='bekliyor' order by o.olusturma desc limit 200""", f=firma_id)
    for o in sonuc:
        o["tarih"] = _tr(o.pop("olusturma")).strftime("%d.%m.%Y")
    return sonuc
