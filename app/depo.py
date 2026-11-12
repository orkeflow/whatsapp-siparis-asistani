"""Kalıcı kayıtlar: konuşma durumu, siparişler, taslak mesajlar, log, mükerrer kontrolü.

Canlıda Railway Postgres (pg8000), yerel testte SQLite kullanılır. SQL ikisinde de aynıdır
(soru işareti parametre biçimi).
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime
from urllib.parse import urlparse, unquote
from zoneinfo import ZoneInfo

import pg8000.dbapi

pg8000.dbapi.paramstyle = "qmark"

_SEMA = """
CREATE TABLE IF NOT EXISTS islenen_mesajlar (
    mesaj_id TEXT PRIMARY KEY,
    alindi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS konusmalar (
    telefon TEXT PRIMARY KEY,
    durum TEXT NOT NULL,
    veri TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS siparisler (
    id {ID},
    siparis_no TEXT NOT NULL UNIQUE,
    gun TEXT NOT NULL,
    tarih TEXT NOT NULL,
    telefon TEXT NOT NULL,
    bayi_adi TEXT NOT NULL,
    kalemler TEXT NOT NULL,
    ara_toplam {PARA} NOT NULL,
    iskonto_orani {PARA} NOT NULL,
    iskonto {PARA} NOT NULL,
    toplam {PARA} NOT NULL,
    durum TEXT NOT NULL,
    sepet_hash TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS stok_yok_talepler (
    id {ID},
    gun TEXT NOT NULL,
    tarih TEXT NOT NULL,
    telefon TEXT NOT NULL,
    bayi_adi TEXT,
    urun_kodu TEXT NOT NULL,
    urun_adi TEXT NOT NULL,
    istenen {PARA},
    stok {PARA}
);
CREATE TABLE IF NOT EXISTS taslaklar (
    id {ID},
    tarih TEXT NOT NULL,
    alici TEXT NOT NULL,
    metin TEXT NOT NULL,
    tur TEXT NOT NULL,
    durum TEXT NOT NULL,
    hata TEXT,
    butonlar TEXT,
    ek TEXT
);
CREATE TABLE IF NOT EXISTS islem_log (
    id {ID},
    tarih TEXT NOT NULL,
    adim TEXT NOT NULL,
    girdi TEXT,
    cikti TEXT,
    sure_ms INTEGER,
    hata TEXT
);
CREATE TABLE IF NOT EXISTS urunler (
    kod TEXT PRIMARY KEY,
    ad TEXT NOT NULL,
    birim TEXT NOT NULL,
    fiyat {PARA},
    stok {PARA},
    es_anlamlilar TEXT NOT NULL DEFAULT '',
    alternatif_kod TEXT NOT NULL DEFAULT '',
    aktif INTEGER NOT NULL DEFAULT 1,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bayiler (
    telefon TEXT PRIMARY KEY,
    bayi_adi TEXT NOT NULL,
    iskonto_orani {PARA} NOT NULL DEFAULT 0,
    aktif INTEGER NOT NULL DEFAULT 1,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mesaj_metinleri (
    anahtar TEXT PRIMARY KEY,
    metin TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ayarlar (
    anahtar TEXT PRIMARY KEY,
    deger TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS muhasebe_baglantilari (
    program TEXT PRIMARY KEY,
    adres TEXT NOT NULL,
    kullanici TEXT NOT NULL,
    firma_kodu TEXT NOT NULL,
    gizli TEXT NOT NULL,
    guncellendi TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS siparisler_gun ON siparisler (gun);
CREATE INDEX IF NOT EXISTS stok_yok_gun ON stok_yok_talepler (gun);
CREATE INDEX IF NOT EXISTS taslak_durum ON taslaklar (durum);
"""


def _simdi() -> str:
    # sunucu UTC çalışır; kayıtlar Türkiye saatiyle tutulur
    return datetime.now(ZoneInfo(os.getenv("SAAT_DILIMI", "Europe/Istanbul"))).replace(tzinfo=None).isoformat(timespec="seconds")


class Depo:
    def __init__(self, database_url: str | None):
        self._kilit = threading.RLock()
        self.pg = bool(database_url) and database_url.startswith("postgres")
        if self.pg:
            u = urlparse(database_url)
            self._baglanti_bilgisi = dict(
                user=unquote(u.username or ""), password=unquote(u.password or ""),
                host=u.hostname, port=u.port or 5432, database=(u.path or "/").lstrip("/"),
            )
            self._con = None
        else:
            yol = database_url.replace("sqlite:///", "") if database_url else ":memory:"
            self._con = sqlite3.connect(yol, check_same_thread=False)
        sema = _SEMA.format(
            ID="BIGSERIAL PRIMARY KEY" if self.pg else "INTEGER PRIMARY KEY AUTOINCREMENT",
            PARA="NUMERIC(14,2)" if self.pg else "REAL",
        )
        for komut in [k.strip() for k in sema.split(";") if k.strip()]:
            self._calistir(komut)
        # önceden açılmış veritabanına sonradan eklenen sütunlar
        mevcut = set() if self.pg else {r["name"] for r in self._calistir("PRAGMA table_info(taslaklar)", getir="hepsi")}
        for sutun in ("butonlar", "ek"):
            if self.pg:
                self._calistir(f"ALTER TABLE taslaklar ADD COLUMN IF NOT EXISTS {sutun} TEXT")
            elif sutun not in mevcut:
                self._calistir(f"ALTER TABLE taslaklar ADD COLUMN {sutun} TEXT")

    # --- alt seviye ---
    def _baglan(self):
        if not self.pg:
            return self._con
        if self._con is None:
            ssl = self._baglanti_bilgisi["host"] not in ("localhost", "127.0.0.1") and not str(self._baglanti_bilgisi["host"]).endswith(".railway.internal")
            import ssl as ssl_mod
            ctx = None
            # Canlıda bağlantı Railway iç ağından gider (şifreleme ağ katmanında).
            # Yerelden Railway'in genel kapısına bağlanırken sertifika Railway'in kendi
            # imzalı sertifikasıdır; trafik şifrelenir ama sertifika zinciri doğrulanamaz.
            if ssl:
                ctx = ssl_mod.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl_mod.CERT_NONE
            self._con = pg8000.dbapi.connect(**self._baglanti_bilgisi, ssl_context=ctx, timeout=15)
        return self._con

    def _calistir(self, sql: str, params: tuple = (), getir: str | None = None):
        with self._kilit:
            for deneme in range(2):
                con = self._baglan()
                try:
                    cur = con.cursor()
                    cur.execute(sql, params)
                    sonuc = None
                    if getir == "bir":
                        sonuc = cur.fetchone()
                    elif getir == "hepsi":
                        sonuc = cur.fetchall()
                    if getir and cur.description:
                        adlar = [d[0] for d in cur.description]
                        if getir == "bir":
                            sonuc = dict(zip(adlar, sonuc)) if sonuc else None
                        else:
                            sonuc = [dict(zip(adlar, r)) for r in sonuc]
                    con.commit()
                    return sonuc
                except (pg8000.dbapi.InterfaceError, OSError):
                    # kopan bağlantı: bir kez yeniden bağlan
                    if self.pg and deneme == 0:
                        self._con = None
                        continue
                    raise
                except Exception:
                    con.rollback()
                    raise

    # --- mükerrer mesaj ---
    def mesaj_yeni_mi(self, mesaj_id: str) -> bool:
        """Mesaj ilk kez geliyorsa işaretler ve True döner."""
        if not mesaj_id:
            return True
        r = self._calistir(
            "INSERT INTO islenen_mesajlar (mesaj_id, alindi) VALUES (?, ?) ON CONFLICT (mesaj_id) DO NOTHING RETURNING mesaj_id",
            (mesaj_id, _simdi()), getir="bir")
        return r is not None

    # --- konuşma durumu ---
    def konusma_al(self, telefon: str) -> tuple[str, dict]:
        r = self._calistir("SELECT durum, veri FROM konusmalar WHERE telefon = ?", (telefon,), getir="bir")
        if not r:
            return "BOS", {}
        return r["durum"], json.loads(r["veri"])

    def konusma_kaydet(self, telefon: str, durum: str, veri: dict) -> None:
        self._calistir(
            "INSERT INTO konusmalar (telefon, durum, veri, guncellendi) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (telefon) DO UPDATE SET durum = EXCLUDED.durum, veri = EXCLUDED.veri, guncellendi = EXCLUDED.guncellendi",
            (telefon, durum, json.dumps(veri, ensure_ascii=False), _simdi()))

    def bekleyen_konusmalar(self) -> list[dict]:
        rows = self._calistir(
            "SELECT telefon, durum, veri, guncellendi FROM konusmalar WHERE durum <> 'BOS' ORDER BY guncellendi DESC",
            getir="hepsi")
        for r in rows:
            r["veri"] = json.loads(r["veri"])
        return rows

    # --- siparişler ---
    def siparis_kaydet(self, s: dict) -> tuple[str, bool]:
        """Siparişi yazar. Aynı sepet daha önce yazıldıysa (mükerrer) eski numarayı ve False döner."""
        with self._kilit:
            eski = self._calistir("SELECT siparis_no FROM siparisler WHERE sepet_hash = ?", (s["sepet_hash"],), getir="bir")
            if eski:
                return eski["siparis_no"], False
            on_ek = "SP-" + s["gun"].replace("-", "")[2:] + "-"
            r = self._calistir("SELECT COUNT(*) AS n FROM siparisler WHERE gun = ?", (s["gun"],), getir="bir")
            sira = int(r["n"]) + 1
            while True:
                no = f"{on_ek}{sira:03d}"
                try:
                    self._calistir(
                        "INSERT INTO siparisler (siparis_no, gun, tarih, telefon, bayi_adi, kalemler, ara_toplam, iskonto_orani, iskonto, toplam, durum, sepet_hash) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (no, s["gun"], s["tarih"], s["telefon"], s["bayi_adi"], json.dumps(s["kalemler"], ensure_ascii=False),
                         s["ara_toplam"], s["iskonto_orani"], s["iskonto"], s["toplam"], s["durum"], s["sepet_hash"]))
                    self._stok_uygula(s["kalemler"], -1)
                    return no, True
                except Exception as e:  # numara çakışması: sıradakini dene; hash çakışması: mükerrer
                    eski = self._calistir("SELECT siparis_no FROM siparisler WHERE sepet_hash = ?", (s["sepet_hash"],), getir="bir")
                    if eski:
                        return eski["siparis_no"], False
                    if "siparis_no" not in str(e) and "UNIQUE" not in str(e).upper() and "23505" not in str(e):
                        raise
                    sira += 1

    def siparisler(self, gun: str | None = None, baslangic: str | None = None, bitis: str | None = None,
                   ara: str = "", durum: str = "", limit: int = 2000) -> list[dict]:
        if gun:
            baslangic = bitis = gun
        kosul, p = ["gun >= ?", "gun <= ?"], [baslangic or "0000", bitis or "9999"]
        if ara:
            kosul.append("(LOWER(bayi_adi) LIKE ? OR LOWER(siparis_no) LIKE ? OR telefon LIKE ?)")
            a = f"%{ara.lower()}%"
            p += [a, a, f"%{ara}%"]
        if durum:
            kosul.append("durum LIKE ?")
            p.append(durum + "%")
        rows = self._calistir(f"SELECT * FROM siparisler WHERE {' AND '.join(kosul)} ORDER BY tarih DESC LIMIT ?",
                              tuple(p) + (limit,), getir="hepsi")
        for r in rows:
            r["kalemler"] = json.loads(r["kalemler"])
            for k in ("ara_toplam", "iskonto_orani", "iskonto", "toplam"):
                r[k] = float(r[k])
        return rows

    def siparis_durum_degistir(self, siparis_no: str, durum: str) -> str | None:
        """Durumu değiştirir. İptale geçen siparişin stoğu geri eklenir, iptalden çıkanınki yeniden düşülür.
        Eski durumu döner (sipariş yoksa None)."""
        with self._kilit:
            r = self._calistir("SELECT durum, kalemler FROM siparisler WHERE siparis_no = ?", (siparis_no,), getir="bir")
            if not r:
                return None
            eski = r["durum"]
            self._calistir("UPDATE siparisler SET durum = ? WHERE siparis_no = ?", (durum, siparis_no))
            eski_iptal, yeni_iptal = eski.startswith("iptal"), durum.startswith("iptal")
            if yeni_iptal != eski_iptal:
                self._stok_uygula(json.loads(r["kalemler"]), +1 if yeni_iptal else -1)
            return eski

    def siparis_kalemleri_degistir(self, siparis_no: str, kalemler: list[dict], ara_toplam: float, iskonto: float,
                                   toplam: float) -> None:
        """Personel düzeltmesi: kalemleri ve tutarları yazar, miktar farkı kadar stoğu düzeltir."""
        with self._kilit:
            r = self._calistir("SELECT kalemler FROM siparisler WHERE siparis_no = ?", (siparis_no,), getir="bir")
            fark: dict[str, float] = {}
            for k in json.loads(r["kalemler"]):
                fark[k["kod"]] = fark.get(k["kod"], 0) - float(k["miktar"])
            for k in kalemler:
                fark[k["kod"]] = fark.get(k["kod"], 0) + float(k["miktar"])
            self._calistir("UPDATE siparisler SET kalemler = ?, ara_toplam = ?, iskonto = ?, toplam = ? WHERE siparis_no = ?",
                           (json.dumps(kalemler, ensure_ascii=False), ara_toplam, iskonto, toplam, siparis_no))
            self._stok_uygula([{"kod": kod, "miktar": f} for kod, f in fark.items() if f], -1)

    def _stok_uygula(self, kalemler: list[dict], yon: int) -> None:
        """yon=-1: stoktan düş, yon=+1: stoğa geri ekle. Stok bilgisi boş ürünlere dokunulmaz, stok eksiye inmez."""
        for k in kalemler:
            self._calistir("UPDATE urunler SET stok = stok + ?, guncellendi = ? WHERE kod = ? AND stok IS NOT NULL",
                           (yon * float(k["miktar"]), _simdi(), k["kod"]))
            self._calistir("UPDATE urunler SET stok = 0 WHERE kod = ? AND stok < 0", (k["kod"],))

    # --- stok yok talepleri ---
    def stok_yok_ekle(self, gun: str, telefon: str, bayi_adi: str, urun: dict, istenen: float, stok: float) -> None:
        self._calistir(
            "INSERT INTO stok_yok_talepler (gun, tarih, telefon, bayi_adi, urun_kodu, urun_adi, istenen, stok) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (gun, _simdi(), telefon, bayi_adi, urun.get("kod", ""), urun.get("ad", ""), istenen, stok))

    def stok_yok_talepler(self, gun: str) -> list[dict]:
        rows = self._calistir("SELECT * FROM stok_yok_talepler WHERE gun = ? ORDER BY tarih DESC", (gun,), getir="hepsi")
        for r in rows:
            r["istenen"] = float(r["istenen"] or 0); r["stok"] = float(r["stok"] or 0)
        return rows

    # --- taslak / giden mesajlar ---
    def taslak_ekle(self, alici: str, metin: str, tur: str, durum: str, butonlar: dict | None = None, ek: dict | None = None) -> int:
        """ek: şablonla gönderilirse kullanılacak özet değerleri (toptancı bildirimleri)."""
        def _js(x):
            return json.dumps(x, ensure_ascii=False) if x else None
        r = self._calistir(
            "INSERT INTO taslaklar (tarih, alici, metin, tur, durum, butonlar, ek) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
            (_simdi(), alici, metin, tur, durum, _js(butonlar), _js(ek)), getir="bir")
        return int(r["id"])

    @staticmethod
    def _taslak(r: dict | None) -> dict | None:
        if r:
            for alan in ("butonlar", "ek"):
                r[alan] = json.loads(r[alan]) if r.get(alan) else None
        return r

    def taslak_al(self, taslak_id: int) -> dict | None:
        return self._taslak(self._calistir("SELECT * FROM taslaklar WHERE id = ?", (taslak_id,), getir="bir"))

    def taslak_guncelle(self, taslak_id: int, durum: str, hata: str | None = None) -> None:
        self._calistir("UPDATE taslaklar SET durum = ?, hata = ? WHERE id = ?", (durum, hata, taslak_id))

    def taslaklar(self, durum: str | None = None, limit: int = 100) -> list[dict]:
        if durum:
            rows = self._calistir("SELECT * FROM taslaklar WHERE durum = ? ORDER BY id DESC LIMIT ?", (durum, limit), getir="hepsi")
        else:
            rows = self._calistir("SELECT * FROM taslaklar ORDER BY id DESC LIMIT ?", (limit,), getir="hepsi")
        return [self._taslak(r) for r in rows]

    # --- log ---
    def log(self, adim: str, girdi=None, cikti=None, sure_ms: int | None = None, hata: str | None = None) -> None:
        def _yazi(x):
            if x is None or isinstance(x, str):
                return x
            return json.dumps(x, ensure_ascii=False, default=str)
        try:
            self._calistir(
                "INSERT INTO islem_log (tarih, adim, girdi, cikti, sure_ms, hata) VALUES (?, ?, ?, ?, ?, ?)",
                (_simdi(), adim, _yazi(girdi), _yazi(cikti), sure_ms, hata))
        except Exception as e:  # log yazılamazsa uygulama durmasın
            print(f"[log yazılamadı] {adim}: {e}", flush=True)

    def log_var_mi(self, adim: str, girdi: str) -> bool:
        r = self._calistir("SELECT 1 AS v FROM islem_log WHERE adim = ? AND girdi = ? AND hata IS NULL LIMIT 1", (adim, girdi), getir="bir")
        return r is not None

    def son_hatalar(self, limit: int = 20) -> list[dict]:
        return self._calistir(
            "SELECT tarih, adim, girdi, hata FROM islem_log WHERE hata IS NOT NULL ORDER BY id DESC LIMIT ?",
            (limit,), getir="hepsi")

    # --- katalog: ürünler, bayiler, mesaj metinleri, ayarlar ---
    @staticmethod
    def _urun_satiri(r: dict) -> dict:
        r = dict(r)
        r["fiyat"] = None if r["fiyat"] is None else float(r["fiyat"])
        r["stok"] = None if r["stok"] is None else float(r["stok"])
        r["aktif"] = bool(r["aktif"])
        return r

    def urunler(self) -> list[dict]:
        return [self._urun_satiri(r) for r in self._calistir("SELECT * FROM urunler ORDER BY ad", getir="hepsi")]

    def urun_al(self, kod: str) -> dict | None:
        r = self._calistir("SELECT * FROM urunler WHERE kod = ?", (kod,), getir="bir")
        return self._urun_satiri(r) if r else None

    def urun_kaydet(self, u: dict) -> bool:
        """Ürünü ekler ya da günceller. Yeni eklendiyse True."""
        with self._kilit:
            vardi = self._calistir("SELECT 1 AS v FROM urunler WHERE kod = ?", (u["kod"],), getir="bir") is not None
            self._calistir(
                "INSERT INTO urunler (kod, ad, birim, fiyat, stok, es_anlamlilar, alternatif_kod, aktif, guncellendi) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (kod) DO UPDATE SET ad = EXCLUDED.ad, birim = EXCLUDED.birim, "
                "fiyat = EXCLUDED.fiyat, stok = EXCLUDED.stok, es_anlamlilar = EXCLUDED.es_anlamlilar, "
                "alternatif_kod = EXCLUDED.alternatif_kod, aktif = EXCLUDED.aktif, guncellendi = EXCLUDED.guncellendi",
                (u["kod"], u["ad"], u["birim"], u.get("fiyat"), u.get("stok"), u.get("es_anlamlilar", ""),
                 u.get("alternatif_kod", ""), 1 if u.get("aktif", True) else 0, _simdi()))
            return not vardi

    def bayiler(self) -> list[dict]:
        rows = self._calistir("SELECT * FROM bayiler ORDER BY bayi_adi", getir="hepsi")
        for r in rows:
            r["iskonto_orani"] = float(r["iskonto_orani"]); r["aktif"] = bool(r["aktif"])
        return rows

    def bayi_kaydet(self, b: dict) -> bool:
        with self._kilit:
            vardi = self._calistir("SELECT 1 AS v FROM bayiler WHERE telefon = ?", (b["telefon"],), getir="bir") is not None
            self._calistir(
                "INSERT INTO bayiler (telefon, bayi_adi, iskonto_orani, aktif, guncellendi) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (telefon) DO UPDATE SET bayi_adi = EXCLUDED.bayi_adi, iskonto_orani = EXCLUDED.iskonto_orani, "
                "aktif = EXCLUDED.aktif, guncellendi = EXCLUDED.guncellendi",
                (b["telefon"], b["bayi_adi"], b.get("iskonto_orani", 0), 1 if b.get("aktif", True) else 0, _simdi()))
            return not vardi

    # --- muhasebe bağlantıları (gizli alan şifreli metin olarak gelir, burada çözülmez)
    def muhasebe_baglantilari(self) -> list[dict]:
        return self._calistir("SELECT * FROM muhasebe_baglantilari ORDER BY program", (), getir="hepsi")

    def muhasebe_kaydet(self, b: dict) -> None:
        self._calistir(
            "INSERT INTO muhasebe_baglantilari (program, adres, kullanici, firma_kodu, gizli, guncellendi) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (program) DO UPDATE SET adres = EXCLUDED.adres, kullanici = EXCLUDED.kullanici, "
            "firma_kodu = EXCLUDED.firma_kodu, gizli = EXCLUDED.gizli, guncellendi = EXCLUDED.guncellendi",
            (b["program"], b["adres"], b["kullanici"], b["firma_kodu"], b["gizli"], _simdi()))

    def muhasebe_sil(self, program: str) -> None:
        self._calistir("DELETE FROM muhasebe_baglantilari WHERE program = ?", (program,))

    def bayi_telefon_degistir(self, eski: str, yeni: str) -> None:
        self._calistir("UPDATE bayiler SET telefon = ?, guncellendi = ? WHERE telefon = ?", (yeni, _simdi(), eski))

    def mesaj_metinleri(self) -> dict[str, str]:
        return {r["anahtar"]: r["metin"] for r in self._calistir("SELECT anahtar, metin FROM mesaj_metinleri", getir="hepsi")}

    def mesaj_kaydet(self, anahtar: str, metin: str) -> None:
        self._calistir(
            "INSERT INTO mesaj_metinleri (anahtar, metin, guncellendi) VALUES (?, ?, ?) "
            "ON CONFLICT (anahtar) DO UPDATE SET metin = EXCLUDED.metin, guncellendi = EXCLUDED.guncellendi",
            (anahtar, metin, _simdi()))

    def ayarlar(self) -> dict[str, str]:
        return {r["anahtar"]: r["deger"] for r in self._calistir("SELECT anahtar, deger FROM ayarlar", getir="hepsi")}

    def ayar_kaydet(self, degerler: dict[str, str]) -> None:
        for k, v in degerler.items():
            self._calistir(
                "INSERT INTO ayarlar (anahtar, deger, guncellendi) VALUES (?, ?, ?) "
                "ON CONFLICT (anahtar) DO UPDATE SET deger = EXCLUDED.deger, guncellendi = EXCLUDED.guncellendi",
                (k, str(v), _simdi()))

    def tum_verileri_sil(self) -> None:
        """Yalnız demo sıfırlaması için: işlem kaydı dışındaki bütün tabloları boşaltır."""
        with self._kilit:
            for t in ("siparisler", "stok_yok_talepler", "taslaklar", "konusmalar", "islenen_mesajlar",
                      "urunler", "bayiler", "mesaj_metinleri", "ayarlar"):
                self._calistir(f"DELETE FROM {t}")

    def katalog_bos_mu(self) -> bool:
        return self._calistir("SELECT COUNT(*) AS n FROM mesaj_metinleri", getir="bir")["n"] == 0
