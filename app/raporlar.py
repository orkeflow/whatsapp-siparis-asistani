"""Dönem hesapları ve raporlar. Bütün toplamlar veritabanında COUNT/SUM/GROUP BY ile alınır; kayıt sayısı sınırı yoktur.

Kurallar: geçerli sipariş = iptal dışındaki her şey; iptaller ayrı sayılır. Onay bekleyen sipariş "onaylı" tutara girmez.
Teslim edilen tutar ayrıdır. Bayiler ada göre değil kalıcı kimliğe göre toplanır. Günler Türkiye saatiyledir (kayıtlar öyle).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .sorgular import BAYI_ANAHTARI, FIYAT_EKSIK, GECERLI, KONTROL, _benzer, aranan, siparis_kosulu

DONEMLER = {"bugun": "Bugün", "dun": "Dün", "son7": "Son 7 gün", "son30": "Son 30 gün", "bu_ay": "Bu ay", "gecen_ay": "Geçen ay", "ozel": "Özel"}
EN_UZUN_GUN = 800


@dataclass(frozen=True)
class Donem:
    ad: str
    bas: str
    bit: str
    onceki_bas: str
    onceki_bit: str
    onceki_an: str | None   # dönem hâlâ sürüyorsa önceki dönem de aynı saatte kesilir (yarım gün tam günle kıyaslanmasın)

    @property
    def gunler(self) -> list[str]:
        b, s = date.fromisoformat(self.bas), date.fromisoformat(self.bit)
        return [(b + timedelta(days=i)).isoformat() for i in range((s - b).days + 1)]


def donem_hesapla(ad: str, an: datetime, bas: str = "", bit: str = "") -> Donem:
    """Geçersiz özel tarihte ValueError (mesajı ekranda gösterilir)."""
    g = an.date()
    ay = g.replace(day=1)
    if ad == "dun":
        b = s = g - timedelta(days=1)
    elif ad in ("son7", "son30"):
        b, s = g - timedelta(days=int(ad[3:]) - 1), g
    elif ad == "bu_ay":
        b, s = ay, g
    elif ad == "gecen_ay":
        s = ay - timedelta(days=1)
        b = s.replace(day=1)
    elif ad == "ozel":
        try:
            b, s = date.fromisoformat(bas), date.fromisoformat(bit)
        except ValueError:
            raise ValueError("Başlangıç ve bitiş tarihini seçin.") from None
        if s < b:
            raise ValueError("Bitiş tarihi başlangıçtan önce olamaz.")
        if (s - b).days >= EN_UZUN_GUN:
            raise ValueError(f"En fazla {EN_UZUN_GUN} günlük aralık seçilebilir.")
    else:
        ad, b, s = "bugun", g, g
    if ad == "gecen_ay":
        os = b - timedelta(days=1)
        ob = os.replace(day=1)
    elif ad == "bu_ay":
        son = ay - timedelta(days=1)
        ob = son.replace(day=1)
        os = min(ob + timedelta(days=(s - b).days), son)
    else:
        os = b - timedelta(days=1)
        ob = os - (s - b)
    kesik = s == g and not (ad == "bu_ay" and os.day < g.day)
    return Donem(ad, b.isoformat(), s.isoformat(), ob.isoformat(), os.isoformat(),
                 f"{os.isoformat()} {an:%H:%M}" if kesik else None)


def _n(x) -> int:
    return int(x or 0)


def _t(x) -> float:
    return round(float(x or 0), 2)


class Raporlar:
    def __init__(self, depo):
        self.depo = depo

    def _q(self, sql: str, p: tuple | list, getir: str = "hepsi"):
        return self.depo._calistir(sql, tuple(p), getir=getir)

    def _kalemler(self) -> tuple[str, callable]:
        """Kalem listesini satırlara açan FROM parçası ve alan okuyucu (iki veritabanı için)."""
        if self.depo.pg:
            return ("siparisler s CROSS JOIN LATERAL jsonb_array_elements(CAST(s.kalemler AS jsonb)) AS k(value)",
                    lambda a, sayi=False: f"CAST(k.value->>'{a}' AS NUMERIC)" if sayi else f"k.value->>'{a}'")
        return "siparisler s, json_each(s.kalemler) AS k", lambda a, sayi=False: f"json_extract(k.value, '$.{a}')"

    # --- toplamlar ---
    def toplam(self, bas: str, bit: str, son_an: str | None = None, ek: dict | None = None) -> dict:
        kosul, p = siparis_kosulu(self.depo._f(), {**(ek or {}), "bas": bas, "bit": bit})
        if son_an:
            kosul += " AND s.tarih <= ?"; p.append(son_an)
        r = self._q(
            f"SELECT SUM(CASE WHEN {GECERLI} THEN 1 ELSE 0 END) AS adet, SUM(CASE WHEN {GECERLI} THEN s.toplam ELSE 0 END) AS tutar, "
            f"SUM(CASE WHEN {KONTROL} THEN 1 ELSE 0 END) AS bekleyen_adet, SUM(CASE WHEN {KONTROL} THEN s.toplam ELSE 0 END) AS bekleyen_tutar, "
            "SUM(CASE WHEN s.durum LIKE 'teslim%' THEN 1 ELSE 0 END) AS teslim_adet, "
            "SUM(CASE WHEN s.durum LIKE 'teslim%' THEN s.toplam ELSE 0 END) AS teslim_tutar, "
            f"SUM(CASE WHEN {GECERLI} THEN 0 ELSE 1 END) AS iptal_adet, SUM(CASE WHEN {GECERLI} THEN 0 ELSE s.toplam END) AS iptal_tutar, "
            f"SUM(CASE WHEN {GECERLI} AND {FIYAT_EKSIK} THEN 1 ELSE 0 END) AS fiyat_eksik FROM siparisler s WHERE {kosul}", p, "bir")
        v = {a: (_t(x) if a.endswith("tutar") else _n(x)) for a, x in r.items()}
        v["onayli_adet"] = v["adet"] - v["bekleyen_adet"]
        v["onayli_tutar"] = _t(v["tutar"] - v["bekleyen_tutar"])
        return v

    def onay_bekleyen(self) -> dict:
        """Personel onayı bekleyenler: tarih filtresinden bağımsız, önceki günlerden kalanlar dahil."""
        r = self._q(f"SELECT COUNT(*) AS adet, SUM(s.toplam) AS tutar, MIN(s.tarih) AS en_eski FROM siparisler s WHERE s.firma_id = ? AND {KONTROL}",
                    (self.depo._f(),), "bir")
        return {"adet": _n(r["adet"]), "tutar": _t(r["tutar"]), "en_eski": r["en_eski"]}

    def surecler(self) -> dict:
        """Birbirine karıştırılmaması gereken yedi ayrı iş kuyruğu ve sipariş durumu (şu anki sayılar)."""
        f = self.depo._f()
        k = {r["durum"]: _n(r["n"]) for r in self._q("SELECT durum, COUNT(*) AS n FROM konusmalar WHERE firma_id = ? AND durum <> 'BOS' GROUP BY durum", (f,))}
        d = self._q("SELECT SUM(CASE WHEN s.durum LIKE 'hazirlaniyor%' THEN 1 ELSE 0 END) AS hazirlanan, SUM(CASE WHEN s.durum LIKE 'yolda%' "
                    "THEN 1 ELSE 0 END) AS yolda, SUM(CASE WHEN s.durum IN ('hazir', 'hazir_fiyat_eksik') THEN 1 ELSE 0 END) AS hazir, SUM(CASE WHEN s.durum LIKE 'yeni%' OR s.durum LIKE 'sabah%' THEN 1 ELSE 0 END) AS yeni "
                    "FROM siparisler s WHERE s.firma_id = ?", (f,), "bir")
        m = self._q("SELECT COUNT(*) AS n FROM taslaklar WHERE firma_id = ? AND durum = 'bekliyor'", (f,), "bir")
        return {"gorusme": sum(n for a, n in k.items() if a != "ONAY"), "bayi_teyidi": k.get("ONAY", 0),
                "personel_kontrolu": self.onay_bekleyen()["adet"], "mesaj_onayi": _n(m["n"]), **{a: _n(x) for a, x in d.items()}}

    def gunluk_seri(self, d: Donem, ek: dict | None = None, saatlik: bool = True) -> list[dict]:
        """Gün gün toplamlar; tek günlük dönemde grafik için saat saat (saatlik=False: yine gün)."""
        kosul, p = siparis_kosulu(self.depo._f(), {**(ek or {}), "bas": d.bas, "bit": d.bit})
        tek = saatlik and d.bas == d.bit
        anahtar = "SUBSTR(s.tarih, 12, 2)" if tek else "s.gun"
        rows = self._q(f"SELECT {anahtar} AS x, SUM(CASE WHEN {GECERLI} THEN 1 ELSE 0 END) AS adet, "
                       f"SUM(CASE WHEN {GECERLI} THEN s.toplam ELSE 0 END) AS tutar, "
                       f"SUM(CASE WHEN {KONTROL} THEN 1 ELSE 0 END) AS bekleyen_adet, SUM(CASE WHEN {KONTROL} THEN s.toplam ELSE 0 END) AS bekleyen_tutar, "
                       "SUM(CASE WHEN s.durum LIKE 'teslim%' THEN 1 ELSE 0 END) AS teslim_adet, "
                       "SUM(CASE WHEN s.durum LIKE 'teslim%' THEN s.toplam ELSE 0 END) AS teslim_tutar, "
                       f"SUM(CASE WHEN {GECERLI} THEN 0 ELSE 1 END) AS iptal_adet, SUM(CASE WHEN {GECERLI} THEN 0 ELSE s.toplam END) AS iptal_tutar "
                       f"FROM siparisler s WHERE {kosul} GROUP BY {anahtar}", p)
        var = {r["x"]: r for r in rows}
        xler = [f"{i:02d}" for i in range(24)] if tek else d.gunler
        return [{"x": x, **{a: (_t if a.endswith("tutar") else _n)((var.get(x) or {}).get(a)) for a in
                            ("adet", "tutar", "bekleyen_adet", "bekleyen_tutar", "teslim_adet", "teslim_tutar", "iptal_adet", "iptal_tutar")}} for x in xler]

    def durum_dagilimi(self, d: Donem) -> list[dict]:
        kosul, p = siparis_kosulu(self.depo._f(), {"bas": d.bas, "bit": d.bit})
        ad = "REPLACE(s.durum, '_fiyat_eksik', '')"
        return [{"durum": r["durum"], "adet": _n(r["adet"]), "tutar": _t(r["tutar"])} for r in self._q(
            f"SELECT {ad} AS durum, COUNT(*) AS adet, SUM(s.toplam) AS tutar FROM siparisler s WHERE {kosul} GROUP BY {ad} ORDER BY COUNT(*) DESC", p)]

    def bayiler(self, d: Donem, limit: int = 10, ek: dict | None = None) -> list[dict]:
        kosul, p = siparis_kosulu(self.depo._f(), {**(ek or {}), "bas": d.bas, "bit": d.bit})
        return [{"bayi_id": r["kimlik"], "bayi": r["ad"], "telefon": r["telefon"], "adet": _n(r["adet"]), "tutar": _t(r["tutar"]),
                 "ortalama": _t(float(r["tutar"] or 0) / _n(r["adet"])) if _n(r["adet"]) else 0.0,
                 "teslim_tutar": _t(r["teslim_tutar"]), "iptal_adet": _n(r["iptal_adet"]), "son": r["son"]} for r in self._q(
            f"SELECT {BAYI_ANAHTARI} AS kimlik, COALESCE(MAX(b.bayi_adi), MAX(s.bayi_adi)) AS ad, COALESCE(MAX(b.telefon), MAX(s.telefon)) AS telefon, "
            f"SUM(CASE WHEN {GECERLI} THEN 1 ELSE 0 END) AS adet, SUM(CASE WHEN {GECERLI} THEN s.toplam ELSE 0 END) AS tutar, "
            "SUM(CASE WHEN s.durum LIKE 'teslim%' THEN s.toplam ELSE 0 END) AS teslim_tutar, "
            f"SUM(CASE WHEN {GECERLI} THEN 0 ELSE 1 END) AS iptal_adet, MAX(s.tarih) AS son "
            "FROM siparisler s LEFT JOIN bayiler b ON b.firma_id = s.firma_id AND b.bayi_id = s.bayi_id "
            f"WHERE {kosul} GROUP BY {BAYI_ANAHTARI} ORDER BY tutar DESC, adet DESC LIMIT ?", p + [limit])]

    def urunler(self, d: Donem, limit: int = 10, ek: dict | None = None) -> list[dict]:
        """Tutar bayi iskontosu düşülmüş halidir. Fiyatı olmayan kalem miktara girer, tutara girmez."""
        kaynak, alan = self._kalemler()
        kosul, p = siparis_kosulu(self.depo._f(), {**(ek or {}), "bas": d.bas, "bit": d.bit, "gecerli": True})
        return [{"kod": r["kod"], "ad": r["ad"], "birim": r["birim"], "adet": _n(r["adet"]), "miktar": _t(r["miktar"]), "tutar": _t(r["tutar"]),
                 "fiyat_eksik": _n(r["fiyat_eksik"])} for r in self._q(
            f"SELECT {alan('kod')} AS kod, MAX({alan('ad')}) AS ad, {alan('birim')} AS birim, COUNT(DISTINCT s.siparis_no) AS adet, "
            f"SUM({alan('miktar', True)}) AS miktar, SUM(COALESCE({alan('tutar', True)}, 0) * (100 - s.iskonto_orani) / 100) AS tutar, "
            f"SUM(CASE WHEN {alan('fiyat')} IS NULL THEN 1 ELSE 0 END) AS fiyat_eksik FROM {kaynak} WHERE {kosul} "
            f"GROUP BY {alan('kod')}, {alan('birim')} ORDER BY tutar DESC, miktar DESC LIMIT ?", p + [limit])]

    # --- stokta karşılanamayan talepler: bayi aynı gün aynı ürünü birkaç kez yazarsa tek talep sayılır ---
    _TALEP = "FROM stok_yok_talepler WHERE firma_id = ? AND gun >= ? AND gun <= ? GROUP BY gun, telefon, urun_kodu"

    def karsilanamayan_sayisi(self, bas: str, bit: str, son_an: str | None = None) -> int:
        sql, p = self._TALEP, [self.depo._f(), bas, bit]
        if son_an:
            sql = sql.replace(" GROUP BY", " AND tarih <= ? GROUP BY"); p.append(son_an.replace(" ", "T") + ":59")
        return _n(self._q(f"SELECT COUNT(*) AS n FROM (SELECT 1 AS v {sql}) x", p, "bir")["n"])

    def karsilanamayanlar(self, d: Donem, limit: int = 20000, bayi: str = "") -> list[dict]:
        talep = self._TALEP.replace(" GROUP BY", f" AND {_benzer('bayi_adi')} GROUP BY") if bayi else self._TALEP
        rows = self._q("SELECT gun, MAX(tarih) AS tarih, telefon, MAX(bayi_adi) AS bayi_adi, urun_kodu, MAX(urun_adi) AS urun_adi, "
                       f"MAX(istenen) AS istenen, MIN(stok) AS stok {talep} "
                       "ORDER BY MAX(tarih) DESC LIMIT ?",
                       (self.depo._f(), d.bas, d.bit) + ((aranan(bayi),) if bayi else ()) + (limit,))
        for r in rows:
            r["istenen"], r["stok"] = _t(r["istenen"]), _t(r["stok"])
        return rows

    # --- iptaller ve personel ---
    def iptaller(self, d: Donem, limit: int = 5000, ek: dict | None = None) -> list[dict]:
        kosul, p = siparis_kosulu(self.depo._f(), {**(ek or {}), "bas": d.bas, "bit": d.bit})
        rows = self._q(f"SELECT s.siparis_no, s.tarih, s.bayi_adi, s.telefon, s.toplam FROM siparisler s WHERE {kosul} AND NOT ({GECERLI}) "
                       "ORDER BY s.tarih DESC LIMIT ?", p + [limit])
        kim: dict[str, dict] = {}
        for r in self._q("SELECT nesne, kisi, ayrinti FROM denetim_kayitlari WHERE firma_id = ? AND nesne_turu = 'siparis' AND islem = 'siparis_durum' "
                         "AND nesne IN (SELECT s.siparis_no FROM siparisler s WHERE " + kosul + f" AND NOT ({GECERLI})) ORDER BY id",
                         [self.depo._f()] + p):
            a = json.loads(r["ayrinti"] or "{}")
            if str(a.get("yeni", "")).startswith("iptal"):
                kim[r["nesne"]] = {"kisi": r["kisi"], "sebep": a.get("sebep", "")}
        return [{**r, "toplam": _t(r["toplam"]), "kisi": kim.get(r["siparis_no"], {}).get("kisi", ""),
                 "sebep": kim.get(r["siparis_no"], {}).get("sebep", "")} for r in rows]

    def personel(self, d: Donem) -> list[dict]:
        """Denetim kaydından kişi başına iş sayıları. Kayıt, bu sürümle başladı; öncesi yoktur."""
        rows = self._q("SELECT kisi, rol, islem, ayrinti FROM denetim_kayitlari WHERE firma_id = ? AND tarih >= ? AND tarih < ? AND rol NOT IN ('sistem', 'bayi')",
                       (self.depo._f(), d.bas, (date.fromisoformat(d.bit) + timedelta(days=1)).isoformat()))
        s: dict[tuple, dict] = {}
        for r in rows:
            v = s.setdefault((r["kisi"], r["rol"]), {"kisi": r["kisi"], "rol": r["rol"], "onay": 0, "ret": 0, "duzeltme": 0, "durum": 0,
                                                     "stok_fiyat": 0, "mesaj": 0, "diger": 0, "toplam": 0})
            v["toplam"] += 1
            if r["islem"] == "siparis_durum":
                a = json.loads(r["ayrinti"] or "{}")
                kontrol = str(a.get("eski", "")).startswith("kontrol_bekliyor")
                iptal = str(a.get("yeni", "")).startswith("iptal")
                v["ret" if kontrol and iptal else "onay" if kontrol else "durum"] += 1
            elif r["islem"] == "siparis_duzelt":
                v["duzeltme"] += 1
            elif r["islem"].startswith("urun_"):
                v["stok_fiyat"] += 1
            elif r["islem"].startswith("mesaj_"):
                v["mesaj"] += 1
            else:
                v["diger"] += 1
        return sorted(s.values(), key=lambda v: -v["toplam"])


# ------------------------------------------------------------------ panelde ve dosyada aynı görünen dokuz rapor
RAPORLAR = {   # ad: (başlık, açıklama, izin, bayi filtresi var mı)
    "gunluk": ("Günlük sipariş raporu", "Her günün sipariş sayısı ve tutarı", ("rapor.siparis",), True),
    "haftalik": ("Haftalık sipariş raporu", "Pazartesiden pazara hafta hafta toplamlar", ("rapor.siparis",), True),
    "aylik": ("Aylık sipariş raporu", "Ay ay toplamlar", ("rapor.siparis",), True),
    "bayi": ("Bayi performans raporu", "Hangi bayi ne kadar sipariş verdi", ("rapor.siparis",), True),
    "urun": ("Ürün performans raporu", "Hangi üründen ne kadar istendi", ("rapor.stok",), True),
    "iptal": ("İptal edilen siparişler", "İptaller, sebepleri ve işlemi yapan", ("rapor.siparis",), True),
    "karsilanamayan": ("Stokta karşılanamayan talepler", "Bayinin istediği, stokta yetmeyen ürünler", ("rapor.stok", "rapor.siparis"), True),
    "personel": ("Personel işlem raporu", "Kim kaç onay, ret, düzeltme yaptı", ("rapor.personel",), False),
    "icmal": ("Gün sonu icmali", "Seçilen günün bayi bayi özeti", ("rapor.siparis",), False),
}
ROL_ADLARI = {"telegram": "Telegram"}


def _s(ad: str, tur: str = "metin") -> dict:
    return {"ad": ad, "tur": tur}


def _o(ad: str, deger, tur: str = "adet") -> dict:
    return {"ad": ad, "deger": deger, "tur": tur}


def _gun(x: str) -> str:
    return f"{x[8:10]}.{x[5:7]}.{x[:4]}"


_AYLAR = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")


def rapor_hazirla(depo, ad: str, d: Donem, bayi: str = "") -> dict:
    """{baslik, aralik, sutunlar, satirlar, ozet, notlar}: ekran, Excel, PDF ve yazdırma aynı veriyi kullanır. Mesaj göndermez."""
    from .yetki import rol_adi
    r, ek, baslik, notlar = Raporlar(depo), ({"bayi": bayi} if bayi else {}), RAPORLAR[ad][0], []
    aralik = _gun(d.bas) if d.bas == d.bit else f"{_gun(d.bas)} - {_gun(d.bit)}"
    if bayi:
        aralik += f" · Bayi: {bayi}"
    t = r.toplam(d.bas, d.bit, ek=ek)
    ozet = [_o("Sipariş", t["adet"]), _o("Sipariş tutarı", t["tutar"], "para"), _o("Onay bekleyen tutar", t["bekleyen_tutar"], "para"),
            _o("Teslim edilen tutar", t["teslim_tutar"], "para")]
    siparis_notu = ["İptal edilen siparişler sipariş sayısına ve tutara dahil değildir, ayrı sütundadır.",
                    "Sipariş tutarı satış ya da tahsilat değildir; onay bekleyen siparişleri de içerir."]
    if t["fiyat_eksik"]:
        siparis_notu.append(f"{t['fiyat_eksik']} siparişte fiyatı eksik ürün var, tutarlar kesin değildir.")
    if ad in ("gunluk", "haftalik", "aylik"):
        gruplar: dict[str, dict] = {}
        for g in r.gunluk_seri(d, ek, saatlik=False):
            gun = date.fromisoformat(g["x"])
            if ad == "gunluk":
                k = g["x"]
            elif ad == "haftalik":
                b = gun - timedelta(days=gun.weekday())
                k = f"{_gun(max(b.isoformat(), d.bas))} - {_gun(min((b + timedelta(days=6)).isoformat(), d.bit))}"
            else:
                k = f"{_AYLAR[gun.month - 1]} {gun.year}"
            v = gruplar.setdefault(k, dict.fromkeys((a for a in g if a != "x"), 0))
            for a in v:
                v[a] += g[a]
        satirlar = [[k, v["adet"], _t(v["tutar"]), v["bekleyen_adet"], _t(v["bekleyen_tutar"]), _t(v["teslim_tutar"]), v["iptal_adet"], _t(v["iptal_tutar"])]
                    for k, v in gruplar.items() if ad != "gunluk" or v["adet"] or v["iptal_adet"]]
        sutunlar = [_s({"gunluk": "Gün", "haftalik": "Hafta", "aylik": "Ay"}[ad], "tarih" if ad == "gunluk" else "metin"), _s("Sipariş", "adet"),
                    _s("Tutar", "para"), _s("Onay bekleyen", "adet"), _s("Bekleyen tutar", "para"), _s("Teslim tutarı", "para"),
                    _s("İptal", "adet"), _s("İptal tutarı", "para")]
        notlar = siparis_notu + (["Sipariş olmayan günler listede gösterilmez."] if ad == "gunluk" else [])
    elif ad in ("bayi", "icmal"):
        liste = r.bayiler(d, 20000, ek)
        satirlar = [[b["bayi"], "0" + b["telefon"][2:], b["adet"], b["tutar"], b["ortalama"], b["teslim_tutar"], b["iptal_adet"], b["son"]] for b in liste]
        sutunlar = [_s("Bayi"), _s("Telefon"), _s("Sipariş", "adet"), _s("Tutar", "para"), _s("Ortalama", "para"), _s("Teslim tutarı", "para"),
                    _s("İptal", "adet"), _s("Son sipariş", "tarih")]
        notlar = siparis_notu
        if ad == "icmal":
            ozet += [_o("Onaylanan tutar", t["onayli_tutar"], "para"), _o("İptal", t["iptal_adet"]), _o("Karşılanamayan talep", r.karsilanamayan_sayisi(d.bas, d.bit))]
            en = r.urunler(d, 1)
            ozet.append(_o("En yüksek tutarlı ürün", en[0]["ad"] if en else None, "metin"))
    elif ad == "urun":
        satirlar = [[u["kod"], u["ad"], u["birim"], u["adet"], u["miktar"], u["tutar"]] for u in r.urunler(d, 20000, ek)]
        sutunlar = [_s("Kod"), _s("Ürün"), _s("Birim"), _s("Sipariş", "adet"), _s("Miktar", "miktar"), _s("Tutar", "para")]
        ozet = [_o("Ürün çeşidi", len(satirlar)), _o("Sipariş", t["adet"]), _o("Sipariş tutarı", t["tutar"], "para")]
        notlar = ["Tutar bayi iskontosu düşülmüş halidir. İptal edilen siparişler dahil değildir."] + siparis_notu[2:]
    elif ad == "iptal":
        satirlar = [[i["siparis_no"], i["tarih"], i["bayi_adi"], i["toplam"], i["sebep"] or "Kayıtlı sebep yok", i["kisi"] or "Bilinmiyor"]
                    for i in r.iptaller(d, 20000, ek)]
        sutunlar = [_s("Sipariş no"), _s("Sipariş tarihi", "tarih"), _s("Bayi"), _s("Tutar", "para"), _s("Sebep"), _s("İşlemi yapan")]
        ozet = [_o("İptal edilen sipariş", t["iptal_adet"]), _o("İptal tutarı", t["iptal_tutar"], "para")]
        notlar = ["Sebep ve işlemi yapan kişi yeni panelle birlikte kaydedilmeye başladı; eski iptallerde boştur."]
    elif ad == "karsilanamayan":
        liste = r.karsilanamayanlar(d, bayi=bayi)
        satirlar = [[k["tarih"], k["bayi_adi"], k["urun_kodu"], k["urun_adi"], k["istenen"], k["stok"], round(max(0, k["istenen"] - k["stok"]), 2)] for k in liste]
        sutunlar = [_s("Tarih", "tarih"), _s("Bayi"), _s("Kod"), _s("Ürün"), _s("İstenen", "miktar"), _s("O anki stok", "miktar"), _s("Eksik", "miktar")]
        ozet = [_o("Talep", len(satirlar)), _o("Farklı ürün", len({k["urun_kodu"] for k in liste})), _o("Farklı bayi", len({k["telefon"] for k in liste}))]
        notlar = ["Aynı bayinin aynı gün aynı ürün için tekrarladığı istek tek talep sayılır."]
    else:
        liste = r.personel(d)
        satirlar = [[p["kisi"], ROL_ADLARI.get(p["rol"]) or rol_adi(p["rol"]), p["onay"], p["ret"], p["duzeltme"], p["durum"], p["stok_fiyat"], p["mesaj"],
                     p["diger"], p["toplam"]] for p in liste]
        sutunlar = [_s("Kişi"), _s("Rol")] + [_s(x, "adet") for x in ("Onay", "Ret", "Düzeltme", "Durum", "Ürün ve stok", "Mesaj", "Diğer", "Toplam")]
        ozet = [_o("İşlem yapan", len(satirlar)), _o("Toplam işlem", sum(p["toplam"] for p in liste))]
        notlar = ["İşlem kaydı yeni panelle birlikte tutulmaya başladı; daha eski işlemler bu raporda yoktur."]
    return {"ad": ad, "baslik": baslik, "aralik": aralik, "sutunlar": sutunlar, "satirlar": satirlar, "ozet": ozet, "notlar": notlar}
