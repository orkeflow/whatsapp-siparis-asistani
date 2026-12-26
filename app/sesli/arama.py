"""Anlamla + yaziyla karma arama (RAG). Urunler, bilgi parcalari ve bayiler icin."""
from . import gomme
from .db import satirlar
from .metin import sade, telefon

KESIN_ESIK = 0.62     # en iyi aday bu skorun ustundeyse ve ikinciden belirgin ondeyse "kesin"
FARK_ESIK = 0.10
BULUNAMADI_ESIK = 0.40


def _stok_durumu(stok):
    if stok is None:
        return "bilinmiyor"
    return "var" if stok > 0 else "yok"


def _aday(a: dict, skor: float) -> dict:
    return {"urun_kodu": a["kod"], "ad": a["ad"], "satis_birimi": a["birim"], "koli_ici_adet": a["koli_ici"],
            "liste_fiyati_tl": float(a["fiyat"]) if a["fiyat"] is not None else None,
            "stok": _stok_durumu(a["stok"]), "skor": skor}


def urun_ara(c, firma_id: int, sorgu: str, adet: int = 5, bayi_kodu: str | None = None) -> dict:
    from .ogrenme import aliskanlik   # dongusel ice aktarmayi onler
    m = sade(sorgu)
    v = gomme.sql_bicimi(gomme.vektor(sorgu))
    adaylar = satirlar(c, """
        select kod, ad, marka, birim, koli_ici, fiyat, stok,
               greatest(similarity(arama_metni, :m), word_similarity(:m, arama_metni)) as yazi,
               1 - (gomme <=> cast(:v as vector)) as anlam
        from urunler
        where firma_id = :f and aktif and gomme is not null
        order by 0.5 * greatest(similarity(arama_metni, :m), word_similarity(:m, arama_metni))
               + 0.5 * (1 - (gomme <=> cast(:v as vector))) desc
        limit :n""", m=m, v=v, f=firma_id, n=adet)
    sonuc = [_aday(a, round(0.5 * float(a["yazi"]) + 0.5 * float(a["anlam"]), 3)) for a in adaylar]
    aliskin = aliskanlik(c, firma_id, bayi_kodu, sorgu)
    if aliskin:
        # Bu bayi bu sozle daha once hep bu urunu aldi: ilk aday ve kesin; ajan "her zamanki X mi?" diye teyit eder
        sonuc = [_aday(aliskin, 1.0) | {"bayi_aliskanligi": True}] + [s for s in sonuc if s["urun_kodu"] != aliskin["kod"]]
        return {"eslesme": "kesin", "adaylar": sonuc[:adet]}
    return {"eslesme": eslesme_turu([s["skor"] for s in sonuc]), "adaylar": sonuc}


def eslesme_turu(skorlar: list[float]) -> str:
    if not skorlar or skorlar[0] < BULUNAMADI_ESIK:
        return "bulunamadi"
    if skorlar[0] >= KESIN_ESIK and (len(skorlar) == 1 or skorlar[0] - skorlar[1] >= FARK_ESIK):
        return "kesin"
    return "belirsiz"


def bilgi_ara(c, firma_id: int, soru: str, adet: int = 3) -> dict:
    v = gomme.sql_bicimi(gomme.vektor(soru))
    parcalar = satirlar(c, """
        select baslik, metin, 1 - (gomme <=> cast(:v as vector)) as benzerlik
        from bilgi_parcalari where firma_id = :f
        order by gomme <=> cast(:v as vector) limit :n""", v=v, f=firma_id, n=adet)
    uygun = [{"baslik": p["baslik"], "metin": p["metin"]} for p in parcalar if float(p["benzerlik"]) >= 0.25]
    return {"bulundu": bool(uygun), "parcalar": uygun}


def numara_bayileri(c, firma_id: int, tel: str | None) -> list[dict]:
    """Arayan numaranin kayitli oldugu aktif bayiler. Telefonla kimlik bu baga dayanir."""
    t = telefon(tel)
    if not t:
        return []
    return satirlar(c, "select kod, ad, yetkili, bolge from bayiler where firma_id=:f and telefon=:t and aktif",
                    f=firma_id, t=t)


def bayi_bul(c, firma_id: int, tel: str | None = None, ad_veya_kod: str | None = None) -> dict:
    r = numara_bayileri(c, firma_id, tel)
    if r:
        return {"bulundu": True, "kaynak": "telefon", "bayiler": r}
    if ad_veya_kod:
        m = sade(ad_veya_kod)
        r = satirlar(c, """
            select kod, ad, yetkili, bolge,
                   greatest(similarity(arama_metni, :m), word_similarity(:m, arama_metni)) as skor
            from bayiler where firma_id=:f and aktif
              and (lower(kod) = :m or greatest(similarity(arama_metni, :m), word_similarity(:m, arama_metni)) > 0.35)
            order by (lower(kod) = :m) desc, skor desc limit 3""", f=firma_id, m=m)
        for b in r:
            b["skor"] = round(float(b["skor"]), 3)
        if r and (r[0]["skor"] >= 0.9 or sade(r[0]["kod"]) == m):
            r = r[:1]          # adi ya da kodu tam tuttu: diger adaylari okutma
        if r:
            return {"bulundu": True, "kaynak": "ad", "bayiler": r}
    return {"bulundu": False, "bayiler": []}
