"""Panel listeleri: sayfalama, filtre ve sayımlar veritabanında yapılır (Postgres ve SQLite'ta aynı sonuç).

Her sorgu firma_id ile süzülür; ayrıca Postgres'te RLS vardır.
"""
from __future__ import annotations

import json

from .depo import PARALAR, _sayilar

GECERLI = "s.durum NOT LIKE 'iptal%'"
KONTROL = "s.durum LIKE 'kontrol%bekliyor%'"
BAYI_ANAHTARI = "COALESCE(s.bayi_id, 'tel:' || s.telefon)"
OLAGAN = "s.kalemler LIKE '%\"olagan_disi\": true%'"
FIYAT_EKSIK = "s.kalemler LIKE '%\"fiyat\": null%'"
STOK_SORUNU = "s.kalemler LIKE '%\"stok_eksik\": true%'"
_HARFLER = (("İ", "i"), ("I", "i"), ("ı", "i"), ("Ş", "s"), ("ş", "s"), ("Ğ", "g"), ("ğ", "g"), ("Ü", "u"), ("ü", "u"),
            ("Ö", "o"), ("ö", "o"), ("Ç", "c"), ("ç", "c"))
SAYFA_BOYU, EN_COK_SAYFA_BOYU = 25, 100


def sade(kolon: str) -> str:
    """Türkçe harfleri sadeleştirilmiş küçük harfli SQL ifadesi ("ŞEKER" araması "Şeker"i bulsun)."""
    for a, b in _HARFLER:
        kolon = f"REPLACE({kolon}, '{a}', '{b}')"
    return f"LOWER({kolon})"


def aranan(metin: str) -> str:
    """Kullanıcının yazdığı metni LIKE desenine çevirir; % ve _ düz karakter sayılır (ESCAPE '!')."""
    for a, b in _HARFLER:
        metin = metin.replace(a, b)
    metin = metin.lower().strip()[:80]
    for c in "!%_":
        metin = metin.replace(c, "!" + c)
    return f"%{metin}%"


def _benzer(kolon: str) -> str:
    return f"{sade(kolon)} LIKE ? ESCAPE '!'"


def telefon_parcasi(metin: str) -> str:
    """"0532 111" ya da "+90 532" yazılınca kayıttaki 90532... içinde aranacak rakamlar."""
    r = "".join(c for c in metin if c.isdigit())
    if r.startswith("0"):
        r = r[1:]
    return r


def sayfa_sinirla(sayfa, boyut) -> tuple[int, int]:
    def _i(x, v):
        try:
            return int(x)
        except (TypeError, ValueError):
            return v
    return max(1, min(_i(sayfa, 1), 100_000)), max(1, min(_i(boyut, SAYFA_BOYU), EN_COK_SAYFA_BOYU))


# ------------------------------------------------------------------ siparişler
ACIK_TALEP = ("EXISTS (SELECT 1 FROM siparis_talepleri t WHERE t.firma_id = s.firma_id AND t.siparis_no = s.siparis_no "
              "AND t.durum IN ('bekliyor', 'inceleniyor'))")


def siparis_kosulu(firma: str, f: dict) -> tuple[str, list]:
    """Ortak sipariş filtresi: ara, no, bayi, telefon, bas, bit, durum, bayi_id, kontrol, olagan, fiyat_eksik, stok_sorunu,
    talep (bayinin açık talebi ya da sorunu var)."""
    k, p = ["s.firma_id = ?"], [firma]
    ara = (f.get("ara") or "").strip()
    if ara:
        parca, tel = [f"{_benzer('s.bayi_adi')}", f"{_benzer('s.siparis_no')}"], telefon_parcasi(ara)
        p += [aranan(ara)] * 2
        if len(tel) >= 3:
            parca.append("s.telefon LIKE ?"); p.append(f"%{tel}%")
        k.append("(" + " OR ".join(parca) + ")")
    if f.get("no"):
        k.append(_benzer("s.siparis_no")); p.append(aranan(f["no"]))
    if f.get("bayi"):
        k.append(_benzer("s.bayi_adi")); p.append(aranan(f["bayi"]))
    if f.get("telefon"):
        k.append("s.telefon LIKE ?"); p.append(f"%{telefon_parcasi(f['telefon']) or '-'}%")
    if f.get("bas"):
        k.append("s.gun >= ?"); p.append(f["bas"][:10])
    if f.get("bit"):
        k.append("s.gun <= ?"); p.append(f["bit"][:10])
    if f.get("durum"):
        k.append("s.durum IN (?, ?)"); p += [f["durum"], f["durum"] + "_fiyat_eksik"]
    if f.get("bayi_id"):
        k.append(f"{BAYI_ANAHTARI} = ?"); p.append(f["bayi_id"])
    for ad, sql in (("kontrol", KONTROL), ("gecerli", GECERLI), ("olagan", OLAGAN), ("fiyat_eksik", FIYAT_EKSIK), ("stok_sorunu", STOK_SORUNU),
                    ("talep", ACIK_TALEP)):
        if f.get(ad):
            k.append(sql)
    return " AND ".join(k), p


def siparis_uyarilari(s: dict) -> dict:
    kal = s["kalemler"]
    return {"olagan": sum(1 for k in kal if k.get("olagan_disi")), "fiyat_eksik": sum(1 for k in kal if k.get("fiyat") is None),
            "stok_sorunu": sum(1 for k in kal if k.get("stok_eksik"))}


SIPARIS_SIRALARI = {"tarih": "s.tarih", "toplam": "s.toplam", "bayi": "s.bayi_adi", "no": "s.siparis_no", "durum": "s.durum"}


def siparis_listesi(depo, f: dict, sayfa=1, boyut=SAYFA_BOYU, sirala: str = "tarih", artan: bool = False) -> dict:
    sayfa, boyut = sayfa_sinirla(sayfa, boyut)
    kosul, p = siparis_kosulu(depo._f(), f)
    t = depo._calistir(f"SELECT COUNT(*) AS adet, SUM(CASE WHEN {GECERLI} THEN s.toplam ELSE 0 END) AS tutar, "
                       f"SUM(CASE WHEN {GECERLI} THEN 0 ELSE 1 END) AS iptal FROM siparisler s WHERE {kosul}", tuple(p), getir="bir")
    yon = "ASC" if artan else "DESC"
    rows = depo._calistir(f"SELECT s.* FROM siparisler s WHERE {kosul} ORDER BY {SIPARIS_SIRALARI.get(sirala, 's.tarih')} {yon}, s.id {yon} "
                          "LIMIT ? OFFSET ?", tuple(p) + (boyut, (sayfa - 1) * boyut), getir="hepsi")
    return {"siparisler": [siparis_satiri(r) for r in rows], "adet": int(t["adet"]), "tutar": round(float(t["tutar"] or 0), 2),
            "iptal_adet": int(t["iptal"] or 0), "sayfa": sayfa, "boyut": boyut}


def siparis_satiri(r: dict) -> dict:
    r = _sayilar(dict(r), *PARALAR)
    if isinstance(r["kalemler"], str):
        r["kalemler"] = json.loads(r["kalemler"])
    r["bayi_id"] = r.get("bayi_id") or f"tel:{r['telefon']}"
    r["kalem_sayisi"] = len(r["kalemler"])
    r["uyarilar"] = siparis_uyarilari(r)
    for a in ("firma_id", "sepet_hash", "id", "stok_izi"):
        r.pop(a, None)
    return r


def bayinin_yazdiklari(depo, s: dict, en_cok: int = 12) -> list[dict]:
    """Bayinin bu siparişten önce bota yazdığı mesajlar (işlem kaydından): bir önceki siparişinden sonrası, en çok 24 saat.
    Kayıt yoksa boş döner; hiçbir şey uydurulmaz. Düğme kimlikleri mesaj sayılmaz."""
    from datetime import datetime, timedelta
    son = s["tarih"].replace(" ", "T")
    alt = (datetime.fromisoformat(son) - timedelta(hours=24)).isoformat(timespec="seconds")
    onceki = depo._calistir("SELECT MAX(tarih) AS t FROM siparisler WHERE firma_id = ? AND telefon = ? AND tarih < ?",
                            (depo._f(), s["telefon"], s["tarih"]), getir="bir")["t"]
    if onceki:
        alt = max(alt, onceki.replace(" ", "T") + ":59")
    rows = depo._calistir("SELECT tarih, girdi FROM islem_log WHERE firma_id = ? AND adim = 'mesaj_isle' AND tarih >= ? AND tarih <= ? "
                          "AND girdi LIKE ? ORDER BY id DESC LIMIT ?",
                          (depo._f(), alt, son + ":59", f'%"telefon": "{s["telefon"]}"%', en_cok * 3), getir="hepsi")
    sonuc = []
    for r in reversed(rows):
        try:
            metin = str(json.loads(r["girdi"]).get("metin") or "").strip()
        except ValueError:
            continue
        # düğme kimlikleri ("onay:ab12", "m:siparis") ve tek rakamlık seçimler sipariş metni değildir
        if len(metin) < 3 or (":" in metin.split()[0] and len(metin.split()) == 1):
            continue
        sonuc.append({"tarih": r["tarih"], "metin": metin[:1000]})
    return sonuc[-en_cok:]


# ------------------------------------------------------------------ ürünler
_AKTIF = "aktif = 1"
URUN_DURUMLARI = {
    "aktif": _AKTIF, "pasif": "aktif = 0",
    "kritik": f"{_AKTIF} AND stok > 0 AND kritik_stok IS NOT NULL AND stok <= kritik_stok",
    "tukenen": f"{_AKTIF} AND stok IS NOT NULL AND stok <= 0",
    "stok_bilinmiyor": f"{_AKTIF} AND stok IS NULL",
    "fiyat_eksik": f"{_AKTIF} AND fiyat IS NULL",
}
URUN_SIRALARI = {"ad": "ad", "kod": "kod", "fiyat": "fiyat", "stok": "stok", "grup": "grup"}


def urun_sayimlari(depo) -> dict:
    alanlar = ", ".join(f"SUM(CASE WHEN {k} THEN 1 ELSE 0 END) AS {ad}" for ad, k in URUN_DURUMLARI.items())
    r = depo._calistir(f"SELECT COUNT(*) AS toplam, {alanlar}, SUM(CASE WHEN {_AKTIF} AND kritik_stok IS NOT NULL THEN 1 ELSE 0 END) "
                       "AS seviyeli FROM urunler WHERE firma_id = ?", (depo._f(),), getir="bir")
    return {a: int(v or 0) for a, v in r.items()}


def urun_listesi(depo, f: dict, sayfa=1, boyut=SAYFA_BOYU, sirala: str = "ad", artan: bool = True) -> dict:
    sayfa, boyut = sayfa_sinirla(sayfa, boyut)
    k, p = ["firma_id = ?"], [depo._f()]
    if (f.get("ara") or "").strip():
        k.append("(" + " OR ".join(_benzer(x) for x in ("ad", "kod", "es_anlamlilar")) + ")")
        p += [aranan(f["ara"])] * 3
    if f.get("grup"):
        k.append("grup = ?"); p.append("" if f["grup"] == "-" else f["grup"])
    if f.get("durum") in URUN_DURUMLARI:
        k.append(f"({URUN_DURUMLARI[f['durum']]})")
    kosul, kolon = " AND ".join(k), URUN_SIRALARI.get(sirala, "ad")
    adet = depo._calistir(f"SELECT COUNT(*) AS n FROM urunler WHERE {kosul}", tuple(p), getir="bir")["n"]
    rows = depo._calistir(f"SELECT * FROM urunler WHERE {kosul} ORDER BY CASE WHEN {kolon} IS NULL THEN 1 ELSE 0 END, {kolon} "
                          f"{'ASC' if artan else 'DESC'}, kod LIMIT ? OFFSET ?", tuple(p) + (boyut, (sayfa - 1) * boyut), getir="hepsi")
    return {"urunler": [depo._urun_satiri(r) for r in rows], "adet": int(adet), "sayfa": sayfa, "boyut": boyut}


def urun_gruplari(depo) -> list[str]:
    return [r["grup"] for r in depo._calistir("SELECT DISTINCT grup FROM urunler WHERE firma_id = ? AND grup <> '' ORDER BY grup",
                                              (depo._f(),), getir="hepsi")]


# ------------------------------------------------------------------ bayiler
_TELEGRAM = "EXISTS (SELECT 1 FROM telegram_baglar t WHERE t.firma_id = b.firma_id AND t.telefon = b.telefon)"


def bayi_sayimlari(depo) -> dict:
    r = depo._calistir(
        "SELECT COUNT(*) AS toplam, SUM(CASE WHEN b.aktif = 1 THEN 1 ELSE 0 END) AS aktif, "
        "SUM(CASE WHEN b.aktif = 1 THEN 0 ELSE 1 END) AS pasif, "
        f"SUM(CASE WHEN b.aktif = 1 AND {_TELEGRAM} THEN 1 ELSE 0 END) AS bagli, "
        f"SUM(CASE WHEN b.aktif = 1 AND NOT {_TELEGRAM} THEN 1 ELSE 0 END) AS bagsiz FROM bayiler b WHERE b.firma_id = ?",
        (depo._f(),), getir="bir")
    return {a: int(v or 0) for a, v in r.items()}


def siparissiz(b: dict) -> dict:
    """Bayi kaydı, sipariş bilgisi (tutar, adet, son sipariş) olmadan."""
    return {k: v for k, v in b.items() if k not in ("son", "ay_tutar", "ay_adet")}


BAYI_SIRALARI = {"ad": "b.bayi_adi", "son": "x.son", "ay": "x.ay_tutar", "iskonto": "b.iskonto_orani"}


def bayi_listesi(depo, f: dict, ay_basi: str, sayfa=1, boyut=SAYFA_BOYU, sirala: str = "ad", artan: bool = True) -> dict:
    sayfa, boyut = sayfa_sinirla(sayfa, boyut)
    firma = depo._f()
    k, p = ["b.firma_id = ?"], [firma]
    ara = (f.get("ara") or "").strip()
    if ara:
        parca, tel = [_benzer("b.bayi_adi"), _benzer("b.yetkili")], telefon_parcasi(ara)
        p += [aranan(ara)] * 2
        if len(tel) >= 3:
            parca.append("b.telefon LIKE ?"); p.append(f"%{tel}%")
        k.append("(" + " OR ".join(parca) + ")")
    if f.get("durum") in ("aktif", "pasif"):
        k.append("b.aktif = 1" if f["durum"] == "aktif" else "b.aktif = 0")
    if f.get("telegram") in ("bagli", "bagsiz"):
        k.append(_TELEGRAM if f["telegram"] == "bagli" else "NOT " + _TELEGRAM)
    if f.get("bayi_id"):
        k.append("b.bayi_id = ?"); p.append(f["bayi_id"])
    kosul, kolon = " AND ".join(k), BAYI_SIRALARI.get(sirala, "b.bayi_adi")
    adet = depo._calistir(f"SELECT COUNT(*) AS n FROM bayiler b WHERE {kosul}", tuple(p), getir="bir")["n"]
    rows = depo._calistir(
        f"SELECT b.*, x.son, x.ay_tutar, x.ay_adet, CASE WHEN {_TELEGRAM} THEN 1 ELSE 0 END AS telegram FROM bayiler b LEFT JOIN "
        f"(SELECT s.bayi_id AS kimlik, MAX(s.tarih) AS son, SUM(CASE WHEN s.gun >= ? AND {GECERLI} THEN s.toplam ELSE 0 END) AS ay_tutar, "
        f"SUM(CASE WHEN s.gun >= ? AND {GECERLI} THEN 1 ELSE 0 END) AS ay_adet FROM siparisler s "
        "WHERE s.firma_id = ? GROUP BY s.bayi_id) x ON x.kimlik = b.bayi_id "
        f"WHERE {kosul} ORDER BY CASE WHEN {kolon} IS NULL THEN 1 ELSE 0 END, {kolon} {'ASC' if artan else 'DESC'}, b.telefon LIMIT ? OFFSET ?",
        (ay_basi, ay_basi, firma) + tuple(p) + (boyut, (sayfa - 1) * boyut), getir="hepsi")
    for r in rows:
        r.pop("firma_id")
        _sayilar(r, "iskonto_orani", "ay_tutar")
        r["aktif"], r["telegram"] = bool(r["aktif"]), bool(r["telegram"])
        r["ay_tutar"], r["ay_adet"] = round(r["ay_tutar"] or 0, 2), int(r["ay_adet"] or 0)
    return {"bayiler": rows, "adet": int(adet), "sayfa": sayfa, "boyut": boyut}


# ------------------------------------------------------------------ mesajlar
MESAJ_SEKMELERI = {"bekleyen": ("bekliyor",), "gonderilen": ("gonderildi",), "basarisiz": ("hata", "alici_eksik", "gonderiliyor"),
                   "iptal": ("iptal",)}


def mesaj_sayimlari(depo) -> dict:
    r = {x["durum"]: int(x["n"]) for x in depo._calistir("SELECT durum, COUNT(*) AS n FROM taslaklar WHERE firma_id = ? GROUP BY durum",
                                                         (depo._f(),), getir="hepsi")}
    return {ad: sum(r.get(d, 0) for d in durumlar) for ad, durumlar in MESAJ_SEKMELERI.items()}


def mesaj_listesi(depo, sekme: str, sayfa=1, boyut=SAYFA_BOYU) -> dict:
    sayfa, boyut = sayfa_sinirla(sayfa, boyut)
    durumlar = MESAJ_SEKMELERI.get(sekme, MESAJ_SEKMELERI["bekleyen"])
    kosul = f"m.firma_id = ? AND m.durum IN ({', '.join('?' * len(durumlar))})"
    p = (depo._f(),) + durumlar
    adet = depo._calistir(f"SELECT COUNT(*) AS n FROM taslaklar m WHERE {kosul}", p, getir="bir")["n"]
    rows = depo._calistir("SELECT m.id, m.tarih, m.alici, m.metin, m.tur, m.durum, m.hata, m.son_deneme, b.bayi_adi FROM taslaklar m "
                          f"LEFT JOIN bayiler b ON b.firma_id = m.firma_id AND b.telefon = m.alici WHERE {kosul} ORDER BY m.id DESC LIMIT ? OFFSET ?",
                          p + (boyut, (sayfa - 1) * boyut), getir="hepsi")
    return {"mesajlar": rows, "adet": int(adet), "sayfa": sayfa, "boyut": boyut}
