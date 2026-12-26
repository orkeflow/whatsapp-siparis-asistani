"""Kalıcı kayıtlar: konuşma durumu, siparişler, taslak mesajlar, log, mükerrer kontrolü.

Canlıda Railway Postgres (pg8000), yerel testte SQLite kullanılır. SQL ikisinde de aynıdır
(soru işareti parametre biçimi).

Çok firmalı yapı: her veri tablosunda firma_id vardır. Depo nesnesi tek bir firmaya bağlıdır
(depo.firma("x") aynı bağlantıyla başka firmanın görünümünü verir); her sorgu firma_id ile süzülür.
Çok firmalı Postgres'te ayrıca Row Level Security açıktır: uygulama RLS'e tabi ayrı bir rolle bağlanır
ve her işlemin başında app.firma_id ayarlanır; veritabanı başka firmanın satırını vermez.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlparse, unquote
from zoneinfo import ZoneInfo

import pg8000.dbapi

pg8000.dbapi.paramstyle = "qmark"

SEMA_SURUMU = 15
VARSAYILAN_FIRMA = "varsayilan"   # tek firmalı kurulumlarda (demo, deneme) bütün veri bu firmadadır

_KIMLIK_SEMA = """
CREATE TABLE IF NOT EXISTS firmalar (
    id TEXT PRIMARY KEY,
    ad TEXT NOT NULL,
    durum TEXT NOT NULL DEFAULT 'aktif',
    kapso_numara_id TEXT UNIQUE,
    kapso_musteri_id TEXT,
    olusturuldu TEXT NOT NULL,
    plan TEXT,
    deneme_bitis TEXT,
    abonelik_bitis TEXT,
    whatsapp_numara TEXT,
    kapso_waba_id TEXT,
    baglanti_turu TEXT,
    baglanti_durumu TEXT,
    baglanti_tarihi TEXT,
    deneme_baslangic TEXT,
    kanal TEXT NOT NULL DEFAULT 'telegram',
    telegram_bot_adi TEXT,
    telegram_bot_gizli TEXT,
    telegram_anahtar TEXT,
    manager_anahtari TEXT,
    hizmet_durumu TEXT NOT NULL DEFAULT 'aktif',
    lisans_kaynagi TEXT,
    manager_surum INTEGER NOT NULL DEFAULT 0,
    giris_bilgisi TEXT,
    giris_bilgisi_tarihi TEXT,
    sesli_firma_id BIGINT,
    yazili_acik INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS silinen_firmalar (
    id TEXT PRIMARY KEY,
    ad TEXT NOT NULL,
    silindi TEXT NOT NULL,
    yonetici TEXT,
    sayimlar TEXT,
    manager_anahtari TEXT
);
CREATE TABLE IF NOT EXISTS kullanicilar (
    id {ID},
    firma_id TEXT REFERENCES firmalar(id),
    eposta TEXT NOT NULL UNIQUE,
    ad TEXT NOT NULL DEFAULT '',
    sifre_ozeti TEXT NOT NULL,
    rol TEXT NOT NULL,
    sifre_degismeli INTEGER NOT NULL DEFAULT 1,
    gecici_bitis TEXT,
    oturum_surumu INTEGER NOT NULL DEFAULT 1,
    aktif INTEGER NOT NULL DEFAULT 1,
    olusturuldu TEXT NOT NULL,
    son_giris TEXT,
    iki_asama_gizli TEXT,
    iki_asama_acik INTEGER NOT NULL DEFAULT 0,
    iki_asama_son_adim INTEGER,
    kurtarma_kodlari TEXT,
    izinler TEXT,
    telefon TEXT
);
CREATE TABLE IF NOT EXISTS sema_surumu (
    surum INTEGER PRIMARY KEY,
    uygulandi TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS kullanicilar_firma ON kullanicilar (firma_id);
"""

_SEMA = """
CREATE TABLE IF NOT EXISTS islenen_mesajlar (
    firma_id TEXT NOT NULL {FK},
    mesaj_id TEXT NOT NULL,
    alindi TEXT NOT NULL,
    PRIMARY KEY (firma_id, mesaj_id)
);
CREATE TABLE IF NOT EXISTS konusmalar (
    firma_id TEXT NOT NULL {FK},
    telefon TEXT NOT NULL,
    durum TEXT NOT NULL,
    veri TEXT NOT NULL,
    guncellendi TEXT NOT NULL,
    PRIMARY KEY (firma_id, telefon)
);
CREATE TABLE IF NOT EXISTS siparisler (
    id {ID},
    firma_id TEXT NOT NULL {FK},
    siparis_no TEXT NOT NULL,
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
    sepet_hash TEXT NOT NULL,
    bayi_id TEXT,
    surum INTEGER NOT NULL DEFAULT 1,
    personel_notu TEXT,
    stok_izi INTEGER NOT NULL DEFAULT 0,
    hazir_tarihi TEXT,
    yola_cikis_tarihi TEXT,
    teslim_tarihi TEXT,
    teslim_kaynagi TEXT,
    teslim_eden TEXT,
    CONSTRAINT siparisler_firma_no UNIQUE (firma_id, siparis_no),
    CONSTRAINT siparisler_firma_hash UNIQUE (firma_id, sepet_hash)
);
CREATE TABLE IF NOT EXISTS stok_yok_talepler (
    id {ID},
    firma_id TEXT NOT NULL {FK},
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
    firma_id TEXT NOT NULL {FK},
    tarih TEXT NOT NULL,
    alici TEXT NOT NULL,
    metin TEXT NOT NULL,
    tur TEXT NOT NULL,
    durum TEXT NOT NULL,
    hata TEXT,
    butonlar TEXT,
    ek TEXT,
    son_deneme TEXT,
    olay TEXT,
    deneme_sayisi INTEGER NOT NULL DEFAULT 0,
    sonraki_deneme TEXT
);
CREATE TABLE IF NOT EXISTS islem_log (
    id {ID},
    firma_id TEXT {FK},
    tarih TEXT NOT NULL,
    adim TEXT NOT NULL,
    girdi TEXT,
    cikti TEXT,
    sure_ms INTEGER,
    hata TEXT
);
CREATE TABLE IF NOT EXISTS urunler (
    firma_id TEXT NOT NULL {FK},
    kod TEXT NOT NULL,
    ad TEXT NOT NULL,
    birim TEXT NOT NULL,
    fiyat {PARA},
    stok {PARA},
    es_anlamlilar TEXT NOT NULL DEFAULT '',
    alternatif_kod TEXT NOT NULL DEFAULT '',
    grup TEXT NOT NULL DEFAULT '',
    aktif INTEGER NOT NULL DEFAULT 1,
    guncellendi TEXT NOT NULL,
    kritik_stok {PARA},
    PRIMARY KEY (firma_id, kod)
);
CREATE TABLE IF NOT EXISTS bayiler (
    firma_id TEXT NOT NULL {FK},
    telefon TEXT NOT NULL,
    bayi_adi TEXT NOT NULL,
    iskonto_orani {PARA} NOT NULL DEFAULT 0,
    aktif INTEGER NOT NULL DEFAULT 1,
    guncellendi TEXT NOT NULL,
    bayi_id TEXT,
    yetkili TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (firma_id, telefon)
);
CREATE TABLE IF NOT EXISTS mesaj_metinleri (
    firma_id TEXT NOT NULL {FK},
    anahtar TEXT NOT NULL,
    metin TEXT NOT NULL,
    guncellendi TEXT NOT NULL,
    PRIMARY KEY (firma_id, anahtar)
);
CREATE TABLE IF NOT EXISTS ayarlar (
    firma_id TEXT NOT NULL {FK},
    anahtar TEXT NOT NULL,
    deger TEXT NOT NULL,
    guncellendi TEXT NOT NULL,
    PRIMARY KEY (firma_id, anahtar)
);
CREATE TABLE IF NOT EXISTS muhasebe_baglantilari (
    firma_id TEXT NOT NULL {FK},
    program TEXT NOT NULL,
    adres TEXT NOT NULL,
    kullanici TEXT NOT NULL,
    firma_kodu TEXT NOT NULL,
    gizli TEXT NOT NULL,
    guncellendi TEXT NOT NULL,
    PRIMARY KEY (firma_id, program)
);
CREATE TABLE IF NOT EXISTS teknisyen_bulgulari (
    id {ID},
    firma_id TEXT {FK},
    iz TEXT NOT NULL,
    sinif TEXT NOT NULL,
    tur TEXT NOT NULL,
    sade_aciklama TEXT NOT NULL,
    duzeltme_yeri TEXT,
    ornek_iz TEXT,
    sayi INTEGER NOT NULL DEFAULT 1,
    ilk_gorulme TEXT NOT NULL,
    son_gorulme TEXT NOT NULL,
    durum TEXT NOT NULL,
    son_bildirim TEXT,
    bildirilen_sayi INTEGER NOT NULL DEFAULT 0,
    kapandi TEXT
);
CREATE TABLE IF NOT EXISTS takilan_mesajlar (
    id {ID},
    firma_id TEXT NOT NULL {FK},
    telefon TEXT NOT NULL,
    metin TEXT NOT NULL,
    mesaj_id TEXT,
    iz TEXT NOT NULL,
    tarih TEXT NOT NULL,
    deneme_sayisi INTEGER NOT NULL DEFAULT 0,
    sonraki_deneme TEXT,
    son_surum TEXT,
    durum TEXT NOT NULL,
    sebep TEXT,
    guncellendi TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS urun_vektorleri (
    firma_id TEXT NOT NULL {FK},
    kod TEXT NOT NULL,
    ozet TEXT NOT NULL,
    vektor TEXT NOT NULL,
    guncellendi TEXT NOT NULL,
    PRIMARY KEY (firma_id, kod)
);
CREATE TABLE IF NOT EXISTS telegram_baglar (
    firma_id TEXT NOT NULL {FK},
    telegram_id TEXT NOT NULL,
    sohbet_id TEXT NOT NULL,
    telefon TEXT NOT NULL,
    tarih TEXT NOT NULL,
    PRIMARY KEY (firma_id, telegram_id)
);
CREATE TABLE IF NOT EXISTS hata_bildirimleri (
    id {ID},
    firma_id TEXT NOT NULL {FK},
    bildiren TEXT NOT NULL,
    konu TEXT NOT NULL,
    bayi TEXT,
    aciklama TEXT NOT NULL,
    olay_zamani TEXT,
    baglam TEXT,
    durum TEXT NOT NULL,
    yonetici_notu TEXT,
    firmaya_cevap TEXT,
    firma_okudu INTEGER NOT NULL DEFAULT 1,
    olusturma TEXT NOT NULL,
    guncelleme TEXT NOT NULL,
    cozum_tarihi TEXT,
    bildirim_gitti INTEGER NOT NULL DEFAULT 0,
    inceleme_durumu TEXT,
    inceleme TEXT,
    inceleme_tarihi TEXT,
    inceleme_deneme INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS stok_hareketleri (
    id {ID},
    firma_id TEXT NOT NULL {FK},
    tarih TEXT NOT NULL,
    kod TEXT NOT NULL,
    onceki {PARA},
    sonraki {PARA},
    degisim {PARA},
    sebep TEXT NOT NULL,
    siparis_no TEXT,
    kisi TEXT
);
CREATE TABLE IF NOT EXISTS denetim_kayitlari (
    id {ID},
    firma_id TEXT NOT NULL {FK},
    tarih TEXT NOT NULL,
    kisi TEXT NOT NULL,
    rol TEXT NOT NULL,
    islem TEXT NOT NULL,
    nesne_turu TEXT NOT NULL,
    nesne TEXT,
    ayrinti TEXT
);
CREATE TABLE IF NOT EXISTS siparis_talepleri (
    id {ID},
    firma_id TEXT NOT NULL {FK},
    siparis_no TEXT NOT NULL,
    tur TEXT NOT NULL,
    durum TEXT NOT NULL,
    bayi_id TEXT,
    telefon TEXT NOT NULL,
    bayi_adi TEXT NOT NULL,
    siparis_surumu INTEGER NOT NULL,
    eski_kalemler TEXT,
    yeni_kalemler TEXT,
    sorun_turu TEXT,
    aciklama TEXT,
    foto TEXT,
    cevap TEXT,
    karar_veren TEXT,
    olusturma TEXT NOT NULL,
    guncelleme TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS talep_firma_siparis ON siparis_talepleri (firma_id, siparis_no);
CREATE INDEX IF NOT EXISTS talep_firma_durum ON siparis_talepleri (firma_id, durum, id);
CREATE UNIQUE INDEX IF NOT EXISTS talep_tek_acik ON siparis_talepleri (firma_id, siparis_no, tur) WHERE durum IN ('bekliyor', 'inceleniyor');
CREATE UNIQUE INDEX IF NOT EXISTS taslak_firma_olay ON taslaklar (firma_id, olay);
CREATE INDEX IF NOT EXISTS stok_hareket_firma_kod ON stok_hareketleri (firma_id, kod, id);
CREATE INDEX IF NOT EXISTS stok_hareket_firma_siparis ON stok_hareketleri (firma_id, siparis_no);
CREATE INDEX IF NOT EXISTS stok_hareket_firma_tarih ON stok_hareketleri (firma_id, tarih);
CREATE INDEX IF NOT EXISTS denetim_firma_nesne ON denetim_kayitlari (firma_id, nesne_turu, nesne);
CREATE INDEX IF NOT EXISTS denetim_firma_tarih ON denetim_kayitlari (firma_id, tarih);
CREATE INDEX IF NOT EXISTS siparisler_firma_durum_gun ON siparisler (firma_id, durum, gun);
CREATE INDEX IF NOT EXISTS siparisler_firma_bayi_gun ON siparisler (firma_id, bayi_id, gun);
CREATE INDEX IF NOT EXISTS siparisler_firma_tarih ON siparisler (firma_id, tarih);
CREATE UNIQUE INDEX IF NOT EXISTS bayiler_firma_kimlik ON bayiler (firma_id, bayi_id);
CREATE INDEX IF NOT EXISTS hata_bildirimi_firma_durum ON hata_bildirimleri (firma_id, durum);
CREATE INDEX IF NOT EXISTS telegram_baglar_telefon ON telegram_baglar (firma_id, telefon);
CREATE UNIQUE INDEX IF NOT EXISTS firmalar_telegram_anahtar ON firmalar (telegram_anahtar);
CREATE UNIQUE INDEX IF NOT EXISTS firmalar_manager_anahtari ON firmalar (manager_anahtari);
CREATE UNIQUE INDEX IF NOT EXISTS firmalar_sesli_firma ON firmalar (sesli_firma_id);
CREATE INDEX IF NOT EXISTS siparisler_firma_gun ON siparisler (firma_id, gun);
CREATE INDEX IF NOT EXISTS siparisler_firma_telefon ON siparisler (firma_id, telefon);
CREATE INDEX IF NOT EXISTS stok_yok_firma_gun ON stok_yok_talepler (firma_id, gun);
CREATE INDEX IF NOT EXISTS taslak_firma_durum ON taslaklar (firma_id, durum);
CREATE INDEX IF NOT EXISTS islem_log_firma_adim ON islem_log (firma_id, adim);
CREATE INDEX IF NOT EXISTS bulgu_firma_iz ON teknisyen_bulgulari (firma_id, iz);
CREATE INDEX IF NOT EXISTS takilan_firma_durum ON takilan_mesajlar (firma_id, durum);
"""

# firma verisi tutan tablolar (RLS bunlarda açılır); anahtar sütunları sürüm 1 → 2 taşımasında kullanılır
VERI_TABLOLARI = {
    "islenen_mesajlar": ("mesaj_id",), "konusmalar": ("telefon",), "siparisler": None, "stok_yok_talepler": None,
    "taslaklar": None, "islem_log": None, "urunler": ("kod",), "bayiler": ("telefon",), "mesaj_metinleri": ("anahtar",),
    "ayarlar": ("anahtar",), "muhasebe_baglantilari": ("program",),
    # sürüm 6: teknisyen (firma_id boş satır sistem bulgusudur, islem_log gibi)
    "teknisyen_bulgulari": None, "takilan_mesajlar": None,
    # sürüm 7: ürün araması için anlam vektörleri (ürün adından yeniden üretilebilir)
    "urun_vektorleri": ("kod",),
    # sürüm 8: Telegram kullanıcısı ↔ bayi telefonu eşleşmesi (bayi numarasını bir kez paylaşır)
    "telegram_baglar": None,
    # sürüm 10: firmanın panelden Orkeflow'a yazdığı hata bildirimleri (yeni tablo; _SEMA kurar, taşıma gerekmez)
    "hata_bildirimleri": None,
    # sürüm 12: stok hareketleri ve panelde kimin ne yaptığı (yeni tablolar)
    "stok_hareketleri": None, "denetim_kayitlari": None,
    # sürüm 13: bayinin düzenleme / iptal talebi ve teslimat sorunu (yeni tablo)
    "siparis_talepleri": None,
}
DISA_AKTARILMAZ = ("urun_vektorleri",)   # müşteriye teslim dosyasına girmez (yalnız hesaplanmış veri)
SISTEM_SATIRLI = ("islem_log", "teknisyen_bulgulari")   # firma_id boş olabilen tablolar

FIRMA_KIMLIGI = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
_ROL_ADI = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


@dataclass(frozen=True)
class Kisi:
    """İşlemi yapan: panel kullanıcısının e-postası, Telegram düğmesi ya da sistemin kendisi."""
    ad: str
    rol: str


SISTEM = Kisi("Sistem", "sistem")


class SurumCakismasi(RuntimeError):
    """Kayıt, ekrandaki halinden sonra başka biri tarafından değiştirildi; hiçbir şey yazılmadı."""


class DegerDegisti(SurumCakismasi):
    """Ürünün stoğu ya da fiyatı, kullanıcı formu doldururken değişti."""
    def __init__(self, alan: str, simdi: float | None):
        super().__init__(alan)
        self.alan, self.simdi = alan, simdi


class StokYetersiz(RuntimeError):
    """Düzenlemede istenen fazlalık stokta yok; hiçbir şey yazılmadı."""
    def __init__(self, kod: str, kalan: float):
        super().__init__(kod)
        self.kod, self.kalan = kod, kalan


class FirmaSecilmedi(RuntimeError):
    """Firma seçilmeden firma verisine erişilmeye çalışıldı (programlama hatası, veri sızıntısını önler)."""


def _simdi() -> str:
    # sunucu UTC çalışır; kayıtlar Türkiye saatiyle tutulur
    return datetime.now(ZoneInfo(os.getenv("SAAT_DILIMI", "Europe/Istanbul"))).replace(tzinfo=None).isoformat(timespec="seconds")


def _miktarlar(kalemler: list[dict]) -> dict[str, float]:
    m: dict[str, float] = {}
    for k in kalemler:
        m[k["kod"]] = m.get(k["kod"], 0) + float(k["miktar"])
    return m


def sade_durum(durum: str) -> str:
    return durum.removesuffix("_fiyat_eksik")


# siparişin yoldaki adımları ve o adıma geçince yazılan zaman sütunu
_ADIM_TARIHLERI = (("hazir", "hazir_tarihi"), ("yolda", "yola_cikis_tarihi"), ("teslim", "teslim_tarihi"))
_ADIM_SIRASI = {"kontrol_bekliyor": 0, "yeni": 0, "sabah_islenecek": 0, "hazirlaniyor": 0, "hazir": 1, "yolda": 2, "teslim": 3}


def _sayilar(r: dict, *alanlar: str) -> dict:
    """Postgres'in Decimal değerlerini sayıya çevirir (boş kalan boş kalır)."""
    for a in alanlar:
        if r.get(a) is not None:
            r[a] = float(r[a])
    return r


def _baglanti_bilgisi(database_url: str) -> dict:
    u = urlparse(database_url)
    return dict(user=unquote(u.username or ""), password=unquote(u.password or ""),
                host=u.hostname, port=u.port or 5432, database=(u.path or "/").lstrip("/"))


DB_KOK_SERTIFIKA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "veri", "db_kok_sertifika.pem")


def _pg_baglan(bilgi: dict):
    import ssl as ssl_mod
    ctx = None
    # Canlıda bağlantı Railway iç ağından gider (şifreleme ağ katmanında).
    # Yerelden Railway'in genel kapısına bağlanırken Railway Postgres'in kökü (CN=root-ca, 2029-01-31'e kadar)
    # sabitlenir ve sunucu adı denetlenir; araya giren biri kendini veritabanı gibi gösteremez. Sunucu
    # sertifikasının kendisi sabitlenmez: Railway güvenlik güncellemesinde onu yeniler (Tezgah Sesli, 2026-12-12).
    if bilgi["host"] not in ("localhost", "127.0.0.1") and not str(bilgi["host"]).endswith(".railway.internal"):
        ctx = ssl_mod.create_default_context(cafile=DB_KOK_SERTIFIKA)
        # kökte "key usage" alanı yok; Python 3.13+ sıkı biçim kuralı onu reddeder (zincir ve ad denetimi sürer)
        ctx.verify_flags &= ~ssl_mod.VERIFY_X509_STRICT
    return pg8000.dbapi.connect(**bilgi, ssl_context=ctx, timeout=15)


PARALAR = ("ara_toplam", "iskonto_orani", "iskonto", "toplam")


class _Baglanti:
    """Tek veritabanı bağlantısı; bütün firma görünümleri bunu paylaşır (kilitle sıralı)."""

    def __init__(self, database_url: str | None, rls: bool):
        self.kilit = threading.RLock()
        self.pg = bool(database_url) and database_url.startswith("postgres")
        self.rls = rls and self.pg
        self._derinlik = 0      # açık işlem (transaction) sayısı; yalnız kilidi tutan iş parçacığı artırır
        self._bozuk = False     # işlem içindeki bir sorgu hata verdi (kayıt noktasına dönülmedikçe kaydedilemez)
        if self.pg:
            self.bilgi = _baglanti_bilgisi(database_url)
            self.con = None
        else:
            yol = database_url.replace("sqlite:///", "") if database_url else ":memory:"
            self.con = sqlite3.connect(yol, check_same_thread=False)

    def baglan(self):
        if self.pg and self.con is None:
            self.con = _pg_baglan(self.bilgi)
        return self.con

    def calistir(self, sql: str, params: tuple, getir: str | None, firma_id: str | None):
        with self.kilit:
            if self._derinlik:
                return self._islemde_calistir(sql, params, getir)
            for deneme in range(2):
                con = self.baglan()
                try:
                    cur = con.cursor()
                    if self.rls:
                        # yalnız bu işlem için geçerli; commit'le birlikte silinir, başka isteğe sızmaz
                        cur.execute("SELECT set_config('app.firma_id', ?, true)", (firma_id or "",))
                    cur.execute(sql, params)
                    sonuc = self._sonuc(cur, getir)
                    con.commit()
                    return sonuc
                except (pg8000.dbapi.InterfaceError, OSError):
                    # kopan bağlantı: bir kez yeniden bağlan
                    if self.pg and deneme == 0:
                        self.con = None
                        continue
                    raise
                except Exception:
                    con.rollback()
                    raise

    @staticmethod
    def _sonuc(cur, getir: str | None):
        if not getir:
            return None
        satirlar = [cur.fetchone()] if getir == "bir" else cur.fetchall()
        adlar = [d[0] for d in cur.description or []]
        liste = [dict(zip(adlar, r)) for r in satirlar if r is not None]
        return (liste[0] if liste else None) if getir == "bir" else liste

    def _islemde_calistir(self, sql: str, params: tuple, getir: str | None):
        cur = self.con.cursor()
        try:
            cur.execute(sql, params)
            return self._sonuc(cur, getir)
        except Exception:
            self._bozuk = True
            raise

    @contextmanager
    def islem(self, firma_id: str | None):
        """İçindeki bütün sorgular birlikte kaydedilir ya da hiçbiri kaydedilmez. İç içe çağrı dıştakine katılır."""
        with self.kilit:
            if self._derinlik:
                self._derinlik += 1
                try:
                    yield
                finally:
                    self._derinlik -= 1
                return
            self.calistir("SELECT 1 AS v", (), "bir", firma_id)   # kopmuş bağlantı işlemden önce yenilensin
            cur = self.con.cursor()
            if not self.pg:
                cur.execute("BEGIN IMMEDIATE")
            elif self.rls:
                cur.execute("SELECT set_config('app.firma_id', ?, true)", (firma_id or "",))
            self._derinlik, self._bozuk = 1, False
            try:
                yield
                if self._bozuk:   # hata yutulduysa yarım kayıt bırakma
                    raise RuntimeError("işlem içinde hata oldu, değişiklikler geri alındı")
                self.con.commit()
            except BaseException as e:
                try:
                    self.con.rollback()
                except Exception:
                    if self.pg:
                        self.con = None
                if self.pg and isinstance(e, (pg8000.dbapi.InterfaceError, OSError)):
                    self.con = None
                raise
            finally:
                self._derinlik, self._bozuk = 0, False

    @contextmanager
    def kayit_noktasi(self):
        """İşlem içinde vazgeçilebilir bölüm: hata olursa yalnız bu bölüm geri alınır ve hata yine yükselir."""
        cur = self.con.cursor()
        cur.execute("SAVEPOINT bolum")
        try:
            yield
        except Exception:
            cur.execute("ROLLBACK TO SAVEPOINT bolum")
            cur.execute("RELEASE SAVEPOINT bolum")
            self._bozuk = False
            raise
        cur.execute("RELEASE SAVEPOINT bolum")

    def firma_sil(self, firma_id: str, sistem_satirlari: list[tuple[str, tuple]]) -> dict[str, int]:
        """Firmanın bütün satırlarını TEK işlemde siler. RLS açıkken işlem boyunca app.firma_id silinen firmadır, veritabanı
        başka firmanın satırını göstermez. Sonunda sayımlar yeniden okunur; bir satır bile kalırsa ya da herhangi bir adım
        hata verirse işlem geri alınır ve hiçbir şey silinmemiş olur. sistem_satirlari (mezar kaydı, denetim logu) aynı
        işlemde, firma seçimi boşaltıldıktan sonra yazılır. Tablo başına silinen satır sayısını döner."""
        with self.kilit:
            con = self.baglan()
            cur = con.cursor()
            try:
                if not self.pg:
                    cur.execute("BEGIN")
                if self.rls:
                    cur.execute("SELECT set_config('app.firma_id', ?, true)", (firma_id,))
                cur.execute("SELECT durum FROM firmalar WHERE id = ?" + (" FOR UPDATE" if self.pg else ""), (firma_id,))
                r = cur.fetchone()
                if not r:
                    raise LookupError("firma bulunamadı")
                sayim = {}
                for t in list(VERI_TABLOLARI) + ["kullanicilar"]:
                    cur.execute(f"DELETE FROM {t} WHERE firma_id = ?", (firma_id,))
                    sayim[t] = max(cur.rowcount, 0)
                cur.execute("DELETE FROM firmalar WHERE id = ?", (firma_id,))
                if cur.rowcount != 1:
                    raise RuntimeError("firma kaydı silinemedi")
                for t in list(VERI_TABLOLARI) + ["kullanicilar", "firmalar"]:
                    cur.execute(f"SELECT COUNT(*) FROM {t} WHERE {'id' if t == 'firmalar' else 'firma_id'} = ?", (firma_id,))
                    if cur.fetchone()[0]:
                        raise RuntimeError(f"{t} tablosunda satır kaldı")
                if self.rls:
                    cur.execute("SELECT set_config('app.firma_id', '', true)")
                for sql, p in sistem_satirlari:
                    cur.execute(sql, p)
                con.commit()
                return sayim
            except Exception:
                con.rollback()
                raise


def _toplu(con, pg: bool, komutlar: list[str]) -> None:
    """Komutları tek işlemde çalıştırır (biri hata verirse hiçbiri kalmaz)."""
    cur = con.cursor()
    try:
        if not pg:
            cur.execute("BEGIN")
        for k in komutlar:
            cur.execute(k)
        con.commit()
    except Exception:
        con.rollback()
        raise


def _sutunlar(con, pg: bool, tablo: str) -> set[str]:
    cur = con.cursor()
    if pg:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ?",
                    (tablo,))
        sonuc = {r[0] for r in cur.fetchall()}
    else:
        cur.execute(f"PRAGMA table_info({tablo})")
        sonuc = {r[1] for r in cur.fetchall()}
    con.commit()
    return sonuc


def _komutlar(sema: str, pg: bool) -> list[str]:
    s = sema.format(ID="BIGSERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT",
                    PARA="NUMERIC(14,2)" if pg else "REAL", FK="REFERENCES firmalar(id)")
    return [k.strip() for k in s.split(";") if k.strip()]


def _goc_1_2(con, pg: bool) -> None:
    """Sürüm 1 (tek firma, firma_id yok) → 2. Bütün eski satırlar 'varsayilan' firmasına geçer; hiçbir satır silinmez."""
    var = {t for t in VERI_TABLOLARI if _sutunlar(con, pg, t)}
    # sürüm 1'e sonradan eklenmiş sütunlar (çok eski veritabanı)
    if "taslaklar" in var:
        eksik = {"butonlar", "ek"} - _sutunlar(con, pg, "taslaklar")
        _toplu(con, pg, [f"ALTER TABLE taslaklar ADD COLUMN {s} TEXT" for s in sorted(eksik)])
    k = [f"INSERT INTO firmalar (id, ad, durum, olusturuldu) VALUES ('{VARSAYILAN_FIRMA}', 'Varsayılan', 'aktif', '{_simdi()}') "
         "ON CONFLICT (id) DO NOTHING"]
    if pg:
        k += ["DROP INDEX IF EXISTS siparisler_gun", "DROP INDEX IF EXISTS stok_yok_gun", "DROP INDEX IF EXISTS taslak_durum"]
        for t, anahtar in VERI_TABLOLARI.items():
            if t not in var:
                continue
            k.append(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS firma_id TEXT")
            k.append(f"UPDATE {t} SET firma_id = '{VARSAYILAN_FIRMA}' WHERE firma_id IS NULL")
            if t != "islem_log":
                k.append(f"ALTER TABLE {t} ALTER COLUMN firma_id SET NOT NULL")
            k.append(f"ALTER TABLE {t} ADD CONSTRAINT {t}_firma_fk FOREIGN KEY (firma_id) REFERENCES firmalar(id)")
            if anahtar:
                k.append(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS {t}_pkey")
                k.append(f"ALTER TABLE {t} ADD PRIMARY KEY (firma_id, {', '.join(anahtar)})")
        if "siparisler" in var:
            k += ["ALTER TABLE siparisler DROP CONSTRAINT IF EXISTS siparisler_siparis_no_key",
                  "ALTER TABLE siparisler DROP CONSTRAINT IF EXISTS siparisler_sepet_hash_key",
                  "ALTER TABLE siparisler ADD CONSTRAINT siparisler_firma_no UNIQUE (firma_id, siparis_no)",
                  "ALTER TABLE siparisler ADD CONSTRAINT siparisler_firma_hash UNIQUE (firma_id, sepet_hash)"]
        _toplu(con, pg, k)
        return
    # SQLite birincil anahtar değiştiremez: tablo yeni yapıyla kurulur, satırlar kopyalanır
    for t in var:
        k.append(f"ALTER TABLE {t} RENAME TO {t}_eski")
    k += ["DROP INDEX IF EXISTS siparisler_gun", "DROP INDEX IF EXISTS stok_yok_gun", "DROP INDEX IF EXISTS taslak_durum"]
    k += _komutlar(_SEMA, pg=False)
    for t in var:
        sut = ", ".join(sorted(_sutunlar(con, pg, t)))
        k.append(f"INSERT INTO {t} (firma_id, {sut}) SELECT '{VARSAYILAN_FIRMA}', {sut} FROM {t}_eski")
        k.append(f"DROP TABLE {t}_eski")
    _toplu(con, pg, k)


# sürüm 3: abonelik/deneme ve müşteri numarası (firmalar), iki aşamalı doğrulama (kullanicilar). Yalnız sütun eklenir.
_EK_SUTUNLAR = {
    "firmalar": (("plan", "TEXT"), ("deneme_bitis", "TEXT"), ("abonelik_bitis", "TEXT"), ("whatsapp_numara", "TEXT")),
    "kullanicilar": (("iki_asama_gizli", "TEXT"), ("iki_asama_acik", "INTEGER NOT NULL DEFAULT 0"),
                     ("iki_asama_son_adim", "INTEGER"), ("kurtarma_kodlari", "TEXT")),
}


def _goc_2_3(con, pg: bool) -> None:
    """Sürüm 2 → 3. Eksik sütunlar eklenir; o güne kadar açılmış bütün firmalar süresiz sayılır (kimsenin hattı kesilmez).
    Hiçbir satır silinmez, hiçbir sütun değişmez."""
    k = []
    for t, sutunlar in _EK_SUTUNLAR.items():
        var = _sutunlar(con, pg, t)
        k += [f"ALTER TABLE {t} ADD COLUMN {ad} {tur}" for ad, tur in sutunlar if ad not in var]
    k.append("UPDATE firmalar SET plan = 'suresiz' WHERE plan IS NULL")
    _toplu(con, pg, k)


# sürüm 4: WhatsApp bağlantısının ayrıntısı. kapso_waba_id: işletme hesabı (WABA) kimliği;
# baglanti_turu: coexistence (WhatsApp Business uygulamasıyla birlikte) | dedicated (yalnız sisteme ayrılmış) | sandbox;
# baglanti_durumu: bagli | koptu (Kapso'dan gelen olaya göre). Yalnız sütun eklenir.
_EK_SUTUNLAR_4 = {"firmalar": (("kapso_waba_id", "TEXT"), ("baglanti_turu", "TEXT"), ("baglanti_durumu", "TEXT"),
                               ("baglanti_tarihi", "TEXT"))}


def _goc_3_4(con, pg: bool) -> None:
    """Sürüm 3 → 4. Numarası bağlı firmalar 'bagli' sayılır; numara kimliği ve diğer alanlar değişmez."""
    k = []
    for t, sutunlar in _EK_SUTUNLAR_4.items():
        var = _sutunlar(con, pg, t)
        k += [f"ALTER TABLE {t} ADD COLUMN {ad} {tur}" for ad, tur in sutunlar if ad not in var]
    k.append("UPDATE firmalar SET baglanti_durumu = 'bagli' WHERE kapso_numara_id IS NOT NULL AND baglanti_durumu IS NULL")
    _toplu(con, pg, k)


# sürüm 5: firma bazlı tek seferlik deneme ve firma silme. deneme_baslangic bir kez yazılır, bir daha değişmez;
# o güne kadar denemede olan firmaların hakkı kullanılmış sayılır (bitiş tarihi aynen kalır).
def _goc_4_5(con, pg: bool) -> None:
    k = []
    if "deneme_baslangic" not in _sutunlar(con, pg, "firmalar"):
        k.append("ALTER TABLE firmalar ADD COLUMN deneme_baslangic TEXT")
    k.append("UPDATE firmalar SET deneme_baslangic = olusturuldu WHERE plan = 'deneme' AND deneme_baslangic IS NULL")
    _toplu(con, pg, k)


# sürüm 8: mesaj kanalı. Her firmanın kendi Telegram botu (BotFather); WhatsApp (Kapso) kenarda, firma bazında açılabilir.
# kanal: telegram | whatsapp. Numarası Kapso'ya bağlı firmalar whatsapp'ta kalır, diğerleri telegram olur.
# telegram_bot_gizli: bot anahtarı SIFRELEME_ANAHTARI ile şifreli; telegram_anahtar: webhook adresi ve gizli başlık.
_EK_SUTUNLAR_8 = {"firmalar": (("kanal", "TEXT NOT NULL DEFAULT 'telegram'"), ("telegram_bot_adi", "TEXT"),
                               ("telegram_bot_gizli", "TEXT"), ("telegram_anahtar", "TEXT"))}


def _goc_7_8(con, pg: bool) -> None:
    k = []
    for t, sutunlar in _EK_SUTUNLAR_8.items():
        var = _sutunlar(con, pg, t)
        k += [f"ALTER TABLE {t} ADD COLUMN {ad} {tur}" for ad, tur in sutunlar if ad not in var]
    k.append("UPDATE firmalar SET kanal = 'whatsapp' WHERE kapso_numara_id IS NOT NULL")
    _toplu(con, pg, k)


# sürüm 9: ürün grubu (Telegram'da bayi önce grubu, sonra ürünü düğmeyle seçer). Boş grup "Diğer" sayılır.
def _goc_8_9(con, pg: bool) -> None:
    var = _sutunlar(con, pg, "urunler")
    if var and "grup" not in var:   # yeni kurulumda tablo henüz yok; birazdan grup sütunuyla kurulur
        _toplu(con, pg, ["ALTER TABLE urunler ADD COLUMN grup TEXT NOT NULL DEFAULT ''"])


# sürüm 11: teknisyenin hata bildirimi incelemesi (yapay zeka teşhisi, onarımlar, sonuç)
_EK_SUTUNLAR_11 = {"hata_bildirimleri": (("inceleme_durumu", "TEXT"), ("inceleme", "TEXT"), ("inceleme_tarihi", "TEXT"),
                                         ("inceleme_deneme", "INTEGER NOT NULL DEFAULT 0"))}


def _goc_10_11(con, pg: bool) -> None:
    k = []
    for t, sutunlar in _EK_SUTUNLAR_11.items():
        var = _sutunlar(con, pg, t)
        if var:   # yeni kurulumda tablo henüz yok; birazdan bu sütunlarla kurulur
            k += [f"ALTER TABLE {t} ADD COLUMN {ad} {tur}" for ad, tur in sutunlar if ad not in var]
    if k:
        _toplu(con, pg, k)


# sürüm 12: panel v2. Kalıcı bayi kimliği, sipariş sürümü ve notu, kritik stok, personel rolleri. Yalnız sütun eklenir.
_EK_SUTUNLAR_12 = {
    "bayiler": (("bayi_id", "TEXT"), ("yetkili", "TEXT NOT NULL DEFAULT ''")),
    "siparisler": (("bayi_id", "TEXT"), ("surum", "INTEGER NOT NULL DEFAULT 1"), ("personel_notu", "TEXT"),
                   ("stok_izi", "INTEGER NOT NULL DEFAULT 0")),
    "urunler": (("kritik_stok", "{PARA}"),),
    "taslaklar": (("son_deneme", "TEXT"),),
    "kullanicilar": (("izinler", "TEXT"),),
}


def _goc_11_12(con, pg: bool) -> None:
    k = []
    for t, sutunlar in _EK_SUTUNLAR_12.items():
        var = _sutunlar(con, pg, t)
        if var:
            k += [f"ALTER TABLE {t} ADD COLUMN {ad} {tur.format(PARA='NUMERIC(14,2)' if pg else 'REAL')}"
                  for ad, tur in sutunlar if ad not in var]
    if k:
        _toplu(con, pg, k)


# sürüm 13: siparişten teslimata. Hazır / yola çıkış / teslim bilgisi, personelin telefonu (Telegram yetkisi) ve
# gidemeyen haberin güvenli yeniden denenmesi. Yalnız sütun eklenir, hiçbir satır değişmez.
_EK_SUTUNLAR_13 = {
    "siparisler": (("hazir_tarihi", "TEXT"), ("yola_cikis_tarihi", "TEXT"), ("teslim_tarihi", "TEXT"), ("teslim_kaynagi", "TEXT"),
                   ("teslim_eden", "TEXT")),
    "taslaklar": (("olay", "TEXT"), ("deneme_sayisi", "INTEGER NOT NULL DEFAULT 0"), ("sonraki_deneme", "TEXT")),
    "kullanicilar": (("telefon", "TEXT"),),
}


def _goc_12_13(con, pg: bool) -> None:
    k = []
    for t, sutunlar in _EK_SUTUNLAR_13.items():
        var = _sutunlar(con, pg, t)
        if var:
            k += [f"ALTER TABLE {t} ADD COLUMN {ad} {tur}" for ad, tur in sutunlar if ad not in var]
    if k:
        _toplu(con, pg, k)


# sürüm 14: firmayı Orkeflow Manager açar (bkz. manager_kapisi). manager_anahtari: Manager firma kimliği + otomasyon kodu,
# benzersiz; aynı istek ikinci firmayı açamaz, silinen firma aynı anahtarla geri gelmez. hizmet_durumu: Manager'ın aç/durdur
# bilgisi (firmanın teknik durumundan ayrı). lisans_kaynagi 'manager' ise süreyi Manager belirler. Yalnız sütun eklenir.
_EK_SUTUNLAR_14 = {
    "firmalar": (("manager_anahtari", "TEXT"), ("hizmet_durumu", "TEXT NOT NULL DEFAULT 'aktif'"), ("lisans_kaynagi", "TEXT"),
                 ("manager_surum", "INTEGER NOT NULL DEFAULT 0"), ("giris_bilgisi", "TEXT"), ("giris_bilgisi_tarihi", "TEXT")),
    "silinen_firmalar": (("manager_anahtari", "TEXT"),),
}


def _goc_13_14(con, pg: bool) -> None:
    k = []
    for t, sutunlar in _EK_SUTUNLAR_14.items():
        var = _sutunlar(con, pg, t)
        k += [f"ALTER TABLE {t} ADD COLUMN {ad} {tur}" for ad, tur in sutunlar if ad not in var]
    if k:
        _toplu(con, pg, k)


# sürüm 15: iki panel tek girişte. sesli_firma_id: firmanın Sesli Sipariş veritabanındaki kaydı (boşsa sesli yok, bir kayıt tek
# firmaya bağlanır). yazili_acik: firma Yazılı Sipariş'i kullanıyor mu. Yalnız sütun eklenir, var olan firma Yazılı'da kalır.
_EK_SUTUNLAR_15 = (("sesli_firma_id", "BIGINT"), ("yazili_acik", "INTEGER NOT NULL DEFAULT 1"))


def _goc_14_15(con, pg: bool) -> None:
    var = _sutunlar(con, pg, "firmalar")
    k = [f"ALTER TABLE firmalar ADD COLUMN {ad} {tur}" for ad, tur in _EK_SUTUNLAR_15 if ad not in var]
    if k:
        _toplu(con, pg, k)


def _bayi_kimlikleri(con, pg: bool) -> None:
    """Kimliği olmayan bayiye kalıcı kimlik verir, eski siparişi telefonuyla o kimliğe bağlar. Her açılışta güvenle
    yeniden çalışır (yayın sırasında eski sürümün eklediği bayi de kimlik alsın). RLS sahibine de uygulandığı için
    firma firma ilerler."""
    uret = "md5(random()::text || clock_timestamp()::text || telefon)" if pg else "lower(hex(randomblob(16)))"
    cur = con.cursor()
    try:
        cur.execute("SELECT id FROM firmalar")
        firmalar = [r[0] for r in cur.fetchall()]
        if not pg:
            con.commit()
            cur.execute("BEGIN")
        for f in firmalar:
            if pg:
                cur.execute("SELECT set_config('app.firma_id', ?, true)", (f,))
            cur.execute(f"UPDATE bayiler SET bayi_id = {uret} WHERE firma_id = ? AND bayi_id IS NULL", (f,))
            cur.execute("UPDATE siparisler SET bayi_id = (SELECT b.bayi_id FROM bayiler b WHERE b.firma_id = siparisler.firma_id "
                        "AND b.telefon = siparisler.telefon) WHERE firma_id = ? AND bayi_id IS NULL AND EXISTS "
                        "(SELECT 1 FROM bayiler b WHERE b.firma_id = siparisler.firma_id AND b.telefon = siparisler.telefon)", (f,))
        con.commit()
    except Exception:
        con.rollback()
        raise


KORUNAN_FIRMA = "orkeflow-test"   # telefon testlerinin firması; veritabanı da silinmesine izin vermez


def _tetikleyiciler(con, pg: bool) -> None:
    """Veritabanı düzeyinde iki kilit: (1) deneme başlangıcı bir kez yazılınca değişmez ya da silinmez;
    (2) firma kaydı yalnız durdurulmuşsa ve korunan firma değilse silinir. Tekrar kurmak güvenlidir."""
    if pg:
        k = [f"""CREATE OR REPLACE FUNCTION firma_kilidi() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.deneme_baslangic IS NOT NULL AND NEW.deneme_baslangic IS DISTINCT FROM OLD.deneme_baslangic THEN
      RAISE EXCEPTION 'deneme hakki kullanilmis: %', OLD.id;
    END IF;
    RETURN NEW;
  END IF;
  IF OLD.id = '{KORUNAN_FIRMA}' OR OLD.durum <> 'durduruldu' THEN
    RAISE EXCEPTION 'firma silinemez: %', OLD.id;
  END IF;
  RETURN OLD;
END $$""",
             "DROP TRIGGER IF EXISTS firma_kilidi ON firmalar",
             "CREATE TRIGGER firma_kilidi BEFORE UPDATE OR DELETE ON firmalar FOR EACH ROW EXECUTE FUNCTION firma_kilidi()"]
    else:
        k = ["""CREATE TRIGGER IF NOT EXISTS firma_deneme_kilidi BEFORE UPDATE OF deneme_baslangic ON firmalar
WHEN OLD.deneme_baslangic IS NOT NULL AND NEW.deneme_baslangic IS NOT OLD.deneme_baslangic
BEGIN SELECT RAISE(ABORT, 'deneme hakki kullanilmis'); END""",
             f"""CREATE TRIGGER IF NOT EXISTS firma_silme_kilidi BEFORE DELETE ON firmalar
WHEN OLD.id = '{KORUNAN_FIRMA}' OR OLD.durum <> 'durduruldu'
BEGIN SELECT RAISE(ABORT, 'firma silinemez'); END"""]
    _toplu(con, pg, k)


def _rls_kur(con, uygulama_rolu: str | None, uygulama_sifresi: str | None) -> None:
    """Çok firmalı Postgres: uygulama rolü, yetkiler ve her veri tablosunda firma izolasyonu politikası."""
    k = []
    if uygulama_rolu:
        if not _ROL_ADI.match(uygulama_rolu):
            raise ValueError("uygulama rolü adı geçersiz")
        sifre = (uygulama_sifresi or "").replace("'", "''")
        k += [f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{uygulama_rolu}') THEN "
              f"CREATE ROLE {uygulama_rolu} LOGIN; END IF; END $$",
              f"ALTER ROLE {uygulama_rolu} LOGIN PASSWORD '{sifre}' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE",
              "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
              f"GRANT USAGE ON SCHEMA public TO {uygulama_rolu}",
              f"GRANT SELECT, INSERT, UPDATE, DELETE ON firmalar, kullanicilar TO {uygulama_rolu}",
              f"GRANT SELECT, INSERT ON silinen_firmalar TO {uygulama_rolu}",
              f"GRANT SELECT ON sema_surumu TO {uygulama_rolu}",
              f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {uygulama_rolu}"]
    for t in VERI_TABLOLARI:
        if t in SISTEM_SATIRLI:
            # firma_id boş satırlar sistem kaydıdır; yalnız firma seçilmemiş bağlamda görünür
            kosul = "firma_id IS NOT DISTINCT FROM (SELECT NULLIF(current_setting('app.firma_id', true), ''))"
        else:
            kosul = "firma_id = (SELECT current_setting('app.firma_id', true))"
        k += [f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY", f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY",
              f"DROP POLICY IF EXISTS firma_izolasyonu ON {t}",
              f"CREATE POLICY firma_izolasyonu ON {t} USING ({kosul}) WITH CHECK ({kosul})"]
        if uygulama_rolu:
            k.append(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {uygulama_rolu}")
    _toplu(con, True, k)


def sema_kur(con, pg: bool, rls: bool = False, uygulama_rolu: str | None = None, uygulama_sifresi: str | None = None) -> None:
    """Tabloları kurar, eski sürümü taşır, istenirse RLS'i açar. Tekrar çalıştırmak güvenlidir."""
    _toplu(con, pg, _komutlar(_KIMLIK_SEMA, pg))
    cur = con.cursor()
    cur.execute("SELECT MAX(surum) FROM sema_surumu")
    surum = cur.fetchone()[0]
    con.commit()
    if not surum and any((s := _sutunlar(con, pg, t)) and "firma_id" not in s for t in VERI_TABLOLARI):
        _goc_1_2(con, pg)
    if (surum or 0) < 3:
        _goc_2_3(con, pg)
    if (surum or 0) < 4:
        _goc_3_4(con, pg)
    if (surum or 0) < 5:
        _goc_4_5(con, pg)
    if (surum or 0) < 8:
        _goc_7_8(con, pg)
    if (surum or 0) < 9:
        _goc_8_9(con, pg)
    if (surum or 0) < 11:
        _goc_10_11(con, pg)
    if (surum or 0) < 12:
        _goc_11_12(con, pg)
    if (surum or 0) < 13:
        _goc_12_13(con, pg)
    if (surum or 0) < 14:
        _goc_13_14(con, pg)
    if (surum or 0) < 15:
        _goc_14_15(con, pg)
    _toplu(con, pg, _komutlar(_SEMA, pg))
    _bayi_kimlikleri(con, pg)
    if (surum or 0) < SEMA_SURUMU:
        _toplu(con, pg, [f"INSERT INTO sema_surumu (surum, uygulandi) VALUES ({SEMA_SURUMU}, '{_simdi()}') ON CONFLICT (surum) DO NOTHING"])
    _tetikleyiciler(con, pg)
    if rls and pg:
        _rls_kur(con, uygulama_rolu, uygulama_sifresi)


class Depo:
    """Bir firmanın verisine erişim. firma_id None ise yalnız sistem işleri (firma/kullanıcı, sistem logu) yapılabilir."""

    def __init__(self, database_url: str | None, firma_id: str | None = VARSAYILAN_FIRMA,
                 yonetici_url: str | None = None, rls: bool = False):
        self._b = _Baglanti(database_url, rls)
        self.firma_id = firma_id
        if yonetici_url and self._b.pg:
            # çok firmalı canlı: tablolar ve RLS yönetici kullanıcısıyla kurulur, uygulama RLS'e tabi rolle bağlanır
            yon = _pg_baglan(_baglanti_bilgisi(yonetici_url))
            try:
                sema_kur(yon, True, rls=rls, uygulama_rolu=self._b.bilgi["user"], uygulama_sifresi=self._b.bilgi["password"])
            finally:
                yon.close()
        else:
            with self._b.kilit:
                sema_kur(self._b.baglan(), self._b.pg, rls=rls)
        if firma_id:
            self.firma_ekle(firma_id, "Varsayılan" if firma_id == VARSAYILAN_FIRMA else firma_id)

    def firma(self, firma_id: str) -> "Depo":
        """Aynı bağlantıyla başka bir firmanın görünümü."""
        if not firma_id:
            raise FirmaSecilmedi("firma kimliği boş")
        v = object.__new__(Depo)
        v._b, v.firma_id = self._b, firma_id
        return v

    @property
    def pg(self) -> bool:
        return self._b.pg

    @property
    def _kilit(self):
        return self._b.kilit

    # --- alt seviye ---
    def _f(self) -> str:
        if not self.firma_id:
            raise FirmaSecilmedi("firma seçilmeden firma verisine erişilemez")
        return self.firma_id

    def _calistir(self, sql: str, params: tuple = (), getir: str | None = None):
        return self._b.calistir(sql, params, getir, self.firma_id)

    def islem(self):
        """with depo.islem(): içindeki kayıtlar birlikte yazılır ya da hiçbiri yazılmaz."""
        return self._b.islem(self.firma_id)

    # --- denetim: panelde kim, ne yaptı ---
    def denetim(self, kisi: "Kisi | None", islem: str, nesne_turu: str, nesne=None, ayrinti: dict | None = None) -> None:
        kisi = kisi or SISTEM
        self._calistir("INSERT INTO denetim_kayitlari (firma_id, tarih, kisi, rol, islem, nesne_turu, nesne, ayrinti) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (self._f(), _simdi(), kisi.ad, kisi.rol, islem, nesne_turu, None if nesne is None else str(nesne),
                        json.dumps(ayrinti, ensure_ascii=False, default=str) if ayrinti else None))

    def son_denetim(self, limit: int) -> tuple[int, list[dict]]:
        """Firma panelinde yapılan işlemler: (toplam, en yeni limit kayıt)."""
        n = int(self._calistir("SELECT COUNT(*) AS n FROM denetim_kayitlari WHERE firma_id = ?", (self._f(),), getir="bir")["n"])
        return n, self._calistir("SELECT id, tarih, kisi, rol, islem, nesne_turu, nesne FROM denetim_kayitlari WHERE firma_id = ? "
                                 "ORDER BY tarih DESC, id DESC LIMIT ?", (self._f(), limit), getir="hepsi")

    def denetim_kayitlari(self, nesne_turu: str, nesne: str, limit: int = 100) -> list[dict]:
        rows = self._calistir("SELECT tarih, kisi, rol, islem, ayrinti FROM denetim_kayitlari WHERE firma_id = ? AND nesne_turu = ? "
                              "AND nesne = ? ORDER BY id LIMIT ?", (self._f(), nesne_turu, str(nesne), limit), getir="hepsi")
        for r in rows:
            r["ayrinti"] = json.loads(r["ayrinti"]) if r["ayrinti"] else {}
        return rows

    # --- firmalar ve kullanıcılar (RLS dışı; yalnız sunucu kodu erişir) ---
    def firma_ekle(self, firma_id: str, ad: str, plan: str = "suresiz", deneme_bitis: str | None = None) -> bool:
        """Firmayı ekler; bu kimlikle firma zaten varsa dokunmaz ve False döner. Müşteri firması plan='deneme' ile açılır."""
        r = self._calistir("INSERT INTO firmalar (id, ad, durum, olusturuldu, plan, deneme_bitis) VALUES (?, ?, 'aktif', ?, ?, ?) "
                           "ON CONFLICT (id) DO NOTHING RETURNING id", (firma_id, ad, _simdi(), plan, deneme_bitis), getir="bir")
        return r is not None

    def rls_dogrula(self) -> None:
        """Çok firmalı canlıda uygulama rolü RLS'i atlayamamalı; atlayabiliyorsa sunucu açılmaz."""
        r = self._calistir("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user", getir="bir")
        if not r or r["rolsuper"] or r["rolbypassrls"]:
            raise RuntimeError("Uygulama veritabanına RLS'i atlayabilen bir kullanıcıyla bağlanıyor; DATABASE_URL uygulama rolü olmalı.")

    def firmalar(self) -> list[dict]:
        return self._calistir("SELECT * FROM firmalar ORDER BY ad", getir="hepsi")

    def yonetici_acilis_firmasi(self, eposta: str) -> str | None:
        """Yöneticinin girişte açılacak firması: en son geçtiği aktif firma, yoksa adına göre ilk aktif firma."""
        aktif = [f["id"] for f in self.firmalar() if f["durum"] == "aktif"]
        for r in self._calistir("SELECT girdi FROM islem_log WHERE firma_id IS NULL AND adim = 'firmaya_gecis' "
                                "ORDER BY id DESC LIMIT 50", getir="hepsi"):
            try:
                g = json.loads(r["girdi"] or "{}")
            except ValueError:
                continue
            if g.get("yonetici") == eposta and g.get("firma") in aktif:
                return g["firma"]
        return aktif[0] if aktif else None

    def firma_al(self, firma_id: str) -> dict | None:
        return self._calistir("SELECT * FROM firmalar WHERE id = ?", (firma_id,), getir="bir")

    def firma_numaradan(self, numara_id: str) -> dict | None:
        if not numara_id:
            return None
        return self._calistir("SELECT * FROM firmalar WHERE kapso_numara_id = ?", (numara_id,), getir="bir")

    def firma_telegramdan(self, anahtar: str) -> dict | None:
        if not anahtar:
            return None
        return self._calistir("SELECT * FROM firmalar WHERE telegram_anahtar = ?", (anahtar,), getir="bir")

    def firma_guncelle(self, firma_id: str, **alanlar) -> None:
        izinli = {"ad", "durum", "kapso_numara_id", "kapso_musteri_id", "plan", "deneme_bitis", "abonelik_bitis", "whatsapp_numara",
                  "kapso_waba_id", "baglanti_turu", "baglanti_durumu", "baglanti_tarihi",
                  "kanal", "telegram_bot_adi", "telegram_bot_gizli", "telegram_anahtar",
                  "manager_anahtari", "hizmet_durumu", "lisans_kaynagi", "manager_surum", "giris_bilgisi", "giris_bilgisi_tarihi",
                  "sesli_firma_id", "yazili_acik"}
        if not alanlar or set(alanlar) - izinli:
            raise ValueError("geçersiz firma alanı")
        atama = ", ".join(f"{a} = ?" for a in alanlar)
        self._calistir(f"UPDATE firmalar SET {atama} WHERE id = ?", tuple(alanlar.values()) + (firma_id,))

    def deneme_baslat(self, firma_id: str, baslangic: str, bitis: str) -> bool:
        """Denemeyi başlatır. Tek koşullu sorgu: plan 'baslamadi' ve başlangıç boşsa yazar. Hak kullanılmışsa ya da aynı anda
        gelen ikinci istekse hiçbir satır değişmez ve False döner (veritabanı tetikleyicisi de başlangıcın değişmesini engeller)."""
        r = self._calistir("UPDATE firmalar SET plan = 'deneme', deneme_baslangic = ?, deneme_bitis = ? "
                           "WHERE id = ? AND plan = 'baslamadi' AND deneme_baslangic IS NULL RETURNING id",
                           (baslangic, bitis, firma_id), getir="bir")
        return r is not None

    def yeni_siparis_sayisi(self) -> int:
        """Henüz hazırlanmaya başlanmamış siparişler: onay bekleyen, yeni ve sabah işlenecek (kart ekranındaki sayı)."""
        r = self._calistir("SELECT COUNT(*) AS n FROM siparisler WHERE firma_id = ? AND (durum LIKE 'kontrol%' OR durum LIKE 'yeni%' "
                           "OR durum LIKE 'sabah%')", (self._f(),), getir="bir")
        return int(r["n"])

    def silinmis_mi(self, firma_id: str) -> bool:
        return self._calistir("SELECT 1 AS v FROM silinen_firmalar WHERE id = ?", (firma_id,), getir="bir") is not None

    # --- Orkeflow Manager'ın açtığı ya da eşleştirdiği firmalar (bkz. manager_kapisi) ---
    def firma_manager(self, anahtar: str, kilitle: bool = False) -> dict | None:
        """kilitle: işlem içinde okunur ve işlem bitene kadar aynı satırı başkası değiştiremez (SQLite'ta işlem zaten tektir)."""
        return self._calistir("SELECT * FROM firmalar WHERE manager_anahtari = ?" + (" FOR UPDATE" if kilitle and self.pg else ""),
                              (anahtar,), getir="bir")

    def manager_silinmis_mi(self, anahtar: str) -> bool:
        return self._calistir("SELECT 1 AS v FROM silinen_firmalar WHERE manager_anahtari = ?", (anahtar,), getir="bir") is not None

    def manager_firma_ekle(self, firma_id: str, ad: str, anahtar: str) -> bool:
        """Kimlik ya da anahtar doluysa hiçbir şey yazmaz ve False döner (aynı anda gelen istekler dahil)."""
        return self._calistir("INSERT INTO firmalar (id, ad, durum, olusturuldu, plan, manager_anahtari, lisans_kaynagi, giris_bilgisi) "
                              "VALUES (?, ?, 'aktif', ?, 'baslamadi', ?, 'manager', 'bekliyor') ON CONFLICT DO NOTHING RETURNING id",
                              (firma_id, ad, _simdi(), anahtar), getir="bir") is not None

    def manager_esle(self, firma_id: str, anahtar: str) -> bool:
        """Var olan firmaya anahtarı yazar. Firma ya da anahtar başka eşleşmedeyse dokunmaz ve False döner."""
        with self.islem():
            sahibi = self.firma_manager(anahtar)
            if sahibi:
                return sahibi["id"] == firma_id
            return self._calistir("UPDATE firmalar SET manager_anahtari = ? WHERE id = ? AND manager_anahtari IS NULL RETURNING id",
                                  (anahtar, firma_id), getir="bir") is not None

    def giris_gonderimi_al(self, firma_id: str, takili: str, bekleme: str) -> bool:
        """Giriş bilgisi gönderimini tek isteğe verir. takili: bundan eski 'gonderiliyor' yarıda kalmış sayılır;
        bekleme: bundan yeni 'gonderildi' varsa yenisi gönderilmez."""
        return self._calistir("UPDATE firmalar SET giris_bilgisi = 'gonderiliyor', giris_bilgisi_tarihi = ? WHERE id = ? "
                              "AND NOT (giris_bilgisi = 'gonderiliyor' AND COALESCE(giris_bilgisi_tarihi, '') > ?) "
                              "AND NOT (giris_bilgisi = 'gonderildi' AND COALESCE(giris_bilgisi_tarihi, '') > ?) RETURNING id",
                              (_simdi(), firma_id, takili, bekleme), getir="bir") is not None

    def kullanici_eposta_duzelt(self, kullanici_id: int, eposta: str) -> bool:
        """Yalnız hiç giriş yapılmamış ve şifresi belirlenmemiş hesapta; e-posta başka hesaptaysa False döner."""
        return self._calistir("UPDATE kullanicilar SET eposta = ?, oturum_surumu = oturum_surumu + 1 WHERE id = ? AND son_giris IS NULL "
                              "AND sifre_degismeli = 1 AND NOT EXISTS (SELECT 1 FROM kullanicilar x WHERE x.eposta = ?) RETURNING id",
                              (eposta, kullanici_id, eposta), getir="bir") is not None

    def firma_sayimlari(self, firma_id: str) -> dict[str, int]:
        """Firmanın tablo başına satır sayısı (silme önizlemesi). Sayım firma görünümüyle yapılır (RLS)."""
        d = self.firma(firma_id)
        sayim = {t: int(d._calistir(f"SELECT COUNT(*) AS n FROM {t} WHERE firma_id = ?", (firma_id,), getir="bir")["n"])
                 for t in VERI_TABLOLARI}
        sayim["kullanicilar"] = len(self.kullanicilar(firma_id=firma_id))
        return sayim

    def firma_disa_aktar(self, firma_id: str) -> dict:
        """Firmanın bütün satırları (silmeden önce müşteriye teslim için). Şifre özeti ve doğrulama sırları çıkarılır."""
        d = self.firma(firma_id)
        gizli = {"sifre_ozeti", "iki_asama_gizli", "iki_asama_son_adim", "kurtarma_kodlari"}
        return {"alindi": _simdi(), "firma": self.firma_al(firma_id),
                "kullanicilar": [{a: v for a, v in k.items() if a not in gizli} for k in self.kullanicilar(firma_id=firma_id)],
                "tablolar": {t: d._calistir(f"SELECT * FROM {t} WHERE firma_id = ?", (firma_id,), getir="hepsi") for t in VERI_TABLOLARI if t not in DISA_AKTARILMAZ}}

    def firma_sil(self, firma_id: str, yonetici: str) -> dict[str, int]:
        """Firmayı ve bütün verisini kalıcı siler (bkz. _Baglanti.firma_sil). Kısa ad mezar kaydına yazılır, bir daha açılamaz.
        Denetim kaydı sistem loguna düşer; kişisel veri (bayi, sipariş) yazılmaz."""
        f = self.firma_al(firma_id)
        if not f:
            raise LookupError("firma bulunamadı")
        on = self.firma_sayimlari(firma_id)
        an = _simdi()
        yazi = json.dumps(on, ensure_ascii=False)
        sayim = self._b.firma_sil(firma_id, [
            ("INSERT INTO silinen_firmalar (id, ad, silindi, yonetici, sayimlar, manager_anahtari) VALUES (?, ?, ?, ?, ?, ?)",
             (firma_id, f["ad"], an, yonetici, yazi, f.get("manager_anahtari"))),
            ("INSERT INTO islem_log (firma_id, tarih, adim, girdi, cikti) VALUES (NULL, ?, 'firma_silindi', ?, ?)",
             (an, json.dumps({"firma": firma_id, "ad": f["ad"], "yonetici": yonetici}, ensure_ascii=False), yazi))])
        return sayim

    def sistem_olaylari(self, adimlar: tuple[str, ...], anahtar: str, limit: int = 10) -> list[dict]:
        """Sistem logunda bir firmayı anan son kayıtlar (girdisinde ya da çıktısında "anahtar" geçen)."""
        yer = ", ".join("?" * len(adimlar))
        desen = f'%"{anahtar}"%'
        return self._calistir(
            f"SELECT tarih, adim, girdi, cikti, hata FROM islem_log WHERE firma_id IS NULL AND adim IN ({yer}) "
            "AND (girdi LIKE ? OR cikti LIKE ?) ORDER BY id DESC LIMIT ?", tuple(adimlar) + (desen, desen, limit), getir="hepsi")

    @staticmethod
    def _kullanici(r: dict | None) -> dict | None:
        if r:
            for a in ("sifre_degismeli", "aktif", "iki_asama_acik"):
                r[a] = bool(r[a])
        return r

    def kullanici_ekle(self, firma_id: str | None, eposta: str, sifre_ozeti: str, rol: str, ad: str = "",
                       sifre_degismeli: bool = True, gecici_bitis: str | None = None, izinler: str | None = None) -> int:
        r = self._calistir(
            "INSERT INTO kullanicilar (firma_id, eposta, ad, sifre_ozeti, rol, sifre_degismeli, gecici_bitis, olusturuldu, izinler) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
            (firma_id, eposta.strip().lower(), ad, sifre_ozeti, rol, 1 if sifre_degismeli else 0, gecici_bitis, _simdi(), izinler), getir="bir")
        return int(r["id"])

    def kullanici_eposta(self, eposta: str) -> dict | None:
        return self._kullanici(self._calistir("SELECT * FROM kullanicilar WHERE eposta = ?", (eposta.strip().lower(),), getir="bir"))

    def kullanici_al(self, kullanici_id: int) -> dict | None:
        return self._kullanici(self._calistir("SELECT * FROM kullanicilar WHERE id = ?", (kullanici_id,), getir="bir"))

    def kullanicilar(self, firma_id: str | None = None, rol: str | None = None) -> list[dict]:
        kosul, p = [], []
        if firma_id:
            kosul.append("firma_id = ?"); p.append(firma_id)
        if rol:
            kosul.append("rol = ?"); p.append(rol)
        nerede = f"WHERE {' AND '.join(kosul)} " if kosul else ""
        return [self._kullanici(r) for r in self._calistir(f"SELECT * FROM kullanicilar {nerede}ORDER BY id", tuple(p), getir="hepsi")]

    def kullanici_sifre_yaz(self, kullanici_id: int, sifre_ozeti: str, sifre_degismeli: bool, gecici_bitis: str | None = None) -> None:
        """Şifreyi yazar ve oturum sürümünü artırır: o kullanıcının açık bütün oturumları düşer."""
        self._calistir("UPDATE kullanicilar SET sifre_ozeti = ?, sifre_degismeli = ?, gecici_bitis = ?, oturum_surumu = oturum_surumu + 1 "
                       "WHERE id = ?", (sifre_ozeti, 1 if sifre_degismeli else 0, gecici_bitis, kullanici_id))

    def kullanici_aktif_yap(self, kullanici_id: int, aktif: bool) -> None:
        self._calistir("UPDATE kullanicilar SET aktif = ?, oturum_surumu = oturum_surumu + 1 WHERE id = ?",
                       (1 if aktif else 0, kullanici_id))

    def personel_guncelle(self, kullanici_id: int, firma_id: str, ad: str, rol: str, izinler: str | None, aktif: bool) -> bool:
        """Firmanın kendi personeli. Rol, izin ya da açıklık değişirse açık oturumları düşer. En az bir açık firma
        yöneticisi kalmalıdır; kalmayacaksa hiçbir şey yazılmaz ve False döner."""
        with self.islem():
            if self.pg:   # aynı firmada aynı anda iki yöneticinin birbirini kapatması da sıraya girsin
                self._calistir("SELECT id FROM firmalar WHERE id = ? FOR UPDATE", (firma_id,), getir="bir")
            k = self._calistir("SELECT * FROM kullanicilar WHERE id = ? AND firma_id = ? AND rol <> 'orkeflow'", (kullanici_id, firma_id), getir="bir")
            if not k:
                return False
            if k["rol"] == "firma" and k["aktif"] and (rol != "firma" or not aktif):
                n = self._calistir("SELECT COUNT(*) AS n FROM kullanicilar WHERE firma_id = ? AND rol = 'firma' AND aktif = 1 AND id <> ?",
                                   (firma_id, kullanici_id), getir="bir")["n"]
                if not int(n):
                    return False
            degisti = (rol, izinler, bool(aktif)) != (k["rol"], k["izinler"], bool(k["aktif"]))
            self._calistir("UPDATE kullanicilar SET ad = ?, rol = ?, izinler = ?, aktif = ?, oturum_surumu = oturum_surumu + ? "
                           "WHERE id = ? AND firma_id = ?", (ad, rol, izinler, 1 if aktif else 0, 1 if degisti else 0, kullanici_id, firma_id))
            return True

    def personel_telefonu_yaz(self, kullanici_id: int, firma_id: str, telefon: str | None) -> None:
        self._calistir("UPDATE kullanicilar SET telefon = ? WHERE id = ? AND firma_id = ? AND rol <> 'orkeflow'", (telefon, kullanici_id, firma_id))

    def telefondan_personel(self, firma_id: str, telefon: str) -> dict | None:
        """Firmanın bu telefonla kayıtlı AÇIK personeli (Telegram yetkisi). Hesabı kapatılanın yetkisi o anda biter."""
        return self._kullanici(self._calistir("SELECT * FROM kullanicilar WHERE firma_id = ? AND telefon = ? AND aktif = 1 AND rol <> 'orkeflow' "
                                              "ORDER BY id LIMIT 1", (firma_id, telefon), getir="bir"))

    def iki_asama_yaz(self, kullanici_id: int, **alanlar) -> None:
        """İki aşamalı doğrulama alanları: iki_asama_gizli (şifreli), iki_asama_acik, iki_asama_son_adim, kurtarma_kodlari."""
        izinli = {"iki_asama_gizli", "iki_asama_acik", "iki_asama_son_adim", "kurtarma_kodlari"}
        if not alanlar or set(alanlar) - izinli:
            raise ValueError("geçersiz iki aşama alanı")
        atama = ", ".join(f"{a} = ?" for a in alanlar)
        self._calistir(f"UPDATE kullanicilar SET {atama} WHERE id = ?", tuple(alanlar.values()) + (kullanici_id,))

    def kullanici_giris_yazildi(self, kullanici_id: int) -> None:
        self._calistir("UPDATE kullanicilar SET son_giris = ? WHERE id = ?", (_simdi(), kullanici_id))

    # --- mükerrer mesaj ---
    def mesaj_yeni_mi(self, mesaj_id: str) -> bool:
        """Mesaj ilk kez geliyorsa işaretler ve True döner."""
        if not mesaj_id:
            return True
        r = self._calistir(
            "INSERT INTO islenen_mesajlar (firma_id, mesaj_id, alindi) VALUES (?, ?, ?) "
            "ON CONFLICT (firma_id, mesaj_id) DO NOTHING RETURNING mesaj_id",
            (self._f(), mesaj_id, _simdi()), getir="bir")
        return r is not None

    # --- Telegram eşleşmesi (bir telefon tek Telegram hesabına bağlıdır) ---
    def telegram_bagla(self, telegram_id: str, sohbet_id: str, telefon: str) -> None:
        f = self._f()
        with self._kilit:
            self._calistir("DELETE FROM telegram_baglar WHERE firma_id = ? AND (telegram_id = ? OR telefon = ?)", (f, telegram_id, telefon))
            self._calistir("INSERT INTO telegram_baglar (firma_id, telegram_id, sohbet_id, telefon, tarih) VALUES (?, ?, ?, ?, ?)",
                           (f, telegram_id, sohbet_id, telefon, _simdi()))

    def telegram_telefonu(self, telegram_id: str) -> str | None:
        r = self._calistir("SELECT telefon FROM telegram_baglar WHERE firma_id = ? AND telegram_id = ?", (self._f(), telegram_id), getir="bir")
        return r["telefon"] if r else None

    def telegram_sohbeti(self, telefon: str) -> str | None:
        r = self._calistir("SELECT sohbet_id FROM telegram_baglar WHERE firma_id = ? AND telefon = ?", (self._f(), telefon), getir="bir")
        return r["sohbet_id"] if r else None

    def telegram_telefonlari(self) -> set[str]:
        return {r["telefon"] for r in self._calistir("SELECT telefon FROM telegram_baglar WHERE firma_id = ?", (self._f(),), getir="hepsi")}

    # --- konuşma durumu ---
    def konusma_al(self, telefon: str) -> tuple[str, dict]:
        r = self._calistir("SELECT durum, veri FROM konusmalar WHERE firma_id = ? AND telefon = ?", (self._f(), telefon), getir="bir")
        if not r:
            return "BOS", {}
        return r["durum"], json.loads(r["veri"])

    def konusma_kaydet(self, telefon: str, durum: str, veri: dict) -> None:
        self._calistir(
            "INSERT INTO konusmalar (firma_id, telefon, durum, veri, guncellendi) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (firma_id, telefon) DO UPDATE SET durum = EXCLUDED.durum, veri = EXCLUDED.veri, guncellendi = EXCLUDED.guncellendi",
            (self._f(), telefon, durum, json.dumps(veri, ensure_ascii=False), _simdi()))

    def bekleyen_konusmalar(self) -> list[dict]:
        rows = self._calistir(
            "SELECT telefon, durum, veri, guncellendi FROM konusmalar WHERE firma_id = ? AND durum <> 'BOS' ORDER BY guncellendi DESC",
            (self._f(),), getir="hepsi")
        for r in rows:
            r["veri"] = json.loads(r["veri"])
        return rows

    # --- siparişler ---
    def siparis_kaydet(self, s: dict) -> tuple[str, bool]:
        """Siparişi yazar. Aynı sepet daha önce yazıldıysa (mükerrer) eski numarayı ve False döner."""
        f = self._f()
        stok_hatasi = None
        with self.islem():
            eski = self._calistir("SELECT siparis_no FROM siparisler WHERE firma_id = ? AND sepet_hash = ?", (f, s["sepet_hash"]), getir="bir")
            if eski:
                return eski["siparis_no"], False
            on_ek = "SP-" + s["gun"].replace("-", "")[2:] + "-"
            r = self._calistir("SELECT COUNT(*) AS n FROM siparisler WHERE firma_id = ? AND gun = ?", (f, s["gun"]), getir="bir")
            bayi = self._calistir("SELECT bayi_id FROM bayiler WHERE firma_id = ? AND telefon = ?", (f, s["telefon"]), getir="bir")
            for sira in range(int(r["n"]) + 1, int(r["n"]) + 101):
                no = f"{on_ek}{sira:03d}"
                yazildi = self._calistir(
                    "INSERT INTO siparisler (firma_id, siparis_no, gun, tarih, telefon, bayi_adi, kalemler, ara_toplam, iskonto_orani, "
                    "iskonto, toplam, durum, sepet_hash, bayi_id, surum, stok_izi) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1) "
                    "ON CONFLICT DO NOTHING RETURNING siparis_no",
                    (f, no, s["gun"], s["tarih"], s["telefon"], s["bayi_adi"], json.dumps(s["kalemler"], ensure_ascii=False),
                     s["ara_toplam"], s["iskonto_orani"], s["iskonto"], s["toplam"], s["durum"], s["sepet_hash"],
                     bayi["bayi_id"] if bayi else None), getir="bir")
                if yazildi:
                    break
                # numara çakışması: sıradakini dene; sepet çakışması (başka örnek aynı anda yazdı): mükerrer
                eski = self._calistir("SELECT siparis_no FROM siparisler WHERE firma_id = ? AND sepet_hash = ?",
                                      (f, s["sepet_hash"]), getir="bir")
                if eski:
                    return eski["siparis_no"], False
            else:
                raise RuntimeError("Sipariş numarası üretilemedi (100 deneme).")
            # sipariş yazıldı: stok düşümü hata verirse sipariş "mükerrer" sanılmaz, yeni kayıt olarak döner
            try:
                with self._b.kayit_noktasi():
                    self._stok_uygula(s["kalemler"], -1, "siparis", no)
            except Exception as e:
                stok_hatasi = e
        if stok_hatasi is not None:
            print(f"[depo] {no} stok düşülemedi: {type(stok_hatasi).__name__}", flush=True)
            self.log("stok_dusulemedi", {"siparis_no": no}, None, hata=f"{type(stok_hatasi).__name__}: {stok_hatasi}")
        return no, True

    def siparisler(self, gun: str | None = None, baslangic: str | None = None, bitis: str | None = None,
                   ara: str = "", durum: str = "", limit: int = 2000) -> list[dict]:
        if gun:
            baslangic = bitis = gun
        kosul, p = ["firma_id = ?", "gun >= ?", "gun <= ?"], [self._f(), baslangic or "0000", bitis or "9999"]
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
            _sayilar(r, *PARALAR)
        return rows

    def siparis_al(self, siparis_no: str) -> dict | None:
        r = self._calistir("SELECT * FROM siparisler WHERE firma_id = ? AND siparis_no = ?", (self._f(), siparis_no), getir="bir")
        if r:
            r["kalemler"] = json.loads(r["kalemler"])
            _sayilar(r, *PARALAR)
        return r

    def _siparis_kilitle(self, siparis_no: str) -> dict | None:
        """İşlem içinde siparişi okur; Postgres'te satır işlem bitene kadar kilitli kalır (iki sunucu örneği de sıraya girer)."""
        r = self._calistir("SELECT * FROM siparisler WHERE firma_id = ? AND siparis_no = ?" + (" FOR UPDATE" if self.pg else ""),
                           (self._f(), siparis_no), getir="bir")
        if r:
            r["kalemler"] = json.loads(r["kalemler"])
        return r

    def siparis_durum_degistir(self, siparis_no: str, durum: str, yalniz_onek: str | None = None, surum: int | None = None,
                               kisi: Kisi | None = None, sebep: str = "", teslim_kaynagi: str = "panel") -> str | None:
        """Durumu değiştirir. İptale geçen siparişin stoğu geri eklenir, iptalden çıkanınki yeniden düşülür.
        Eski durumu döner (sipariş yoksa None). yalniz_onek verilirse durum yalnız eski durum bu önekle başlıyorsa
        değişir (personel kararı: iki eşzamanlı karar ikisi de geçmesin); değişmediyse yine eski durum döner.
        surum verilirse ve sipariş o günden beri değiştiyse SurumCakismasi. Durum, stok ve denetim birlikte yazılır."""
        with self.islem():
            r = self._siparis_kilitle(siparis_no)
            if not r:
                return None
            eski = r["durum"]
            if yalniz_onek and not eski.startswith(yalniz_onek):
                return eski
            if surum is not None and int(r["surum"]) != surum:
                raise SurumCakismasi(siparis_no)
            if durum == eski:
                return eski
            self._calistir("UPDATE siparisler SET durum = ?, surum = surum + 1 WHERE firma_id = ? AND siparis_no = ?",
                           (durum, self._f(), siparis_no))
            self._adim_tarihleri(siparis_no, sade_durum(durum), kisi, teslim_kaynagi)
            eski_iptal, yeni_iptal = eski.startswith("iptal"), durum.startswith("iptal")
            if yeni_iptal and not eski_iptal:
                self._stok_geri(r, kisi)
            elif eski_iptal and not yeni_iptal:
                self._stok_uygula(r["kalemler"], -1, "siparis", siparis_no, kisi)
            self.denetim(kisi, "siparis_durum", "siparis", siparis_no, {"eski": eski, "yeni": durum, **({"sebep": sebep} if sebep else {})})
            return eski

    def _adim_tarihleri(self, siparis_no: str, durum: str, kisi: Kisi | None, teslim_kaynagi: str) -> None:
        """Girilen adımın zamanını yazar; sipariş geri alındıysa sonraki adımların zamanı silinir. İptalde geçmiş kalır."""
        sira = _ADIM_SIRASI.get(durum)
        if sira is None:
            return
        atama, p = [], []
        for i, (ad, sutun) in enumerate(_ADIM_TARIHLERI, 1):
            if ad == durum:
                atama.append(f"{sutun} = ?"); p.append(_simdi())
            elif i > sira:
                atama.append(f"{sutun} = NULL")
        atama.append("teslim_kaynagi = ?"); p.append(teslim_kaynagi if durum == "teslim" else None)
        atama.append("teslim_eden = ?"); p.append((kisi or SISTEM).ad if durum == "teslim" else None)
        self._calistir(f"UPDATE siparisler SET {', '.join(atama)} WHERE firma_id = ? AND siparis_no = ?", tuple(p) + (self._f(), siparis_no))

    def siparis_kalemleri_degistir(self, siparis_no: str, kalemler: list[dict], ara_toplam: float, iskonto: float,
                                   toplam: float, surum: int | None = None, yalniz_onek: str | None = None,
                                   kisi: Kisi | None = None, iskonto_orani: float | None = None, durum: str | None = None,
                                   stok_denetle: bool = False) -> bool:
        """Personel düzeltmesi: kalemleri ve tutarları yazar, miktar farkı kadar stoğu düzeltir. Bu arada sipariş
        değiştiyse (sürüm) ya da durumu yalniz_onek ile başlamıyorsa SurumCakismasi; hiçbir şey yazılmaz.
        stok_denetle: fazladan istenen miktar stokta yoksa StokYetersiz (ürün satırı kilitliyken bakılır).
        iskonto_orani ve durum verilirse onlar da aynı kayıtta değişir."""
        with self.islem():
            r = self._siparis_kilitle(siparis_no)
            if not r:
                return False
            if (surum is not None and int(r["surum"]) != surum) or (yalniz_onek and not r["durum"].startswith(yalniz_onek)):
                raise SurumCakismasi(siparis_no)
            eski, yeni = _miktarlar(r["kalemler"]), _miktarlar(kalemler)
            self._calistir("UPDATE siparisler SET kalemler = ?, ara_toplam = ?, iskonto = ?, toplam = ?, iskonto_orani = ?, durum = ?, "
                           "surum = surum + 1 WHERE firma_id = ? AND siparis_no = ?",
                           (json.dumps(kalemler, ensure_ascii=False), ara_toplam, iskonto, toplam,
                            r["iskonto_orani"] if iskonto_orani is None else iskonto_orani, durum or r["durum"], self._f(), siparis_no))
            if durum and sade_durum(durum) != sade_durum(r["durum"]):
                self._adim_tarihleri(siparis_no, sade_durum(durum), kisi, "")
            dusulen = self._stoktan_dusulen(siparis_no) if r["stok_izi"] else {}
            for kod in sorted(eski | yeni):
                if eski.get(kod, 0) == yeni.get(kod, 0):
                    continue
                # stok sipariş sırasında sıfırda kaldıysa istenenden az düşülmüştür; fark gerçekten düşülene göre alınır
                fark = yeni.get(kod, 0) - dusulen.get(kod, 0 if r["stok_izi"] else eski.get(kod, 0))
                # azaltmak stok yüzünden geri çevrilmez: stoğu sonradan yazılan üründe fark artı çıkabilir
                if stok_denetle and fark > 0 and yeni.get(kod, 0) > eski.get(kod, 0):
                    u = self._calistir("SELECT stok FROM urunler WHERE firma_id = ? AND kod = ?" + (" FOR UPDATE" if self.pg else ""),
                                       (self._f(), kod), getir="bir")
                    if u and u["stok"] is not None and fark > float(u["stok"]):
                        raise StokYetersiz(kod, float(u["stok"]))
                self._stok_oynat(kod, -fark, "duzeltme", siparis_no, kisi)
            self.denetim(kisi, "siparis_duzelt", "siparis", siparis_no,
                         {**({"eski": r["durum"], "yeni": durum} if durum and durum != r["durum"] else {}), "degisen": [{"kod": kod, "eski": eski.get(kod, 0), "yeni": yeni.get(kod, 0)}
                                      for kod in sorted(eski | yeni) if eski.get(kod, 0) != yeni.get(kod, 0)]})
            return True

    def siparis_notu_yaz(self, siparis_no: str, metin: str, kisi: Kisi | None = None) -> bool:
        with self.islem():
            r = self._calistir("UPDATE siparisler SET personel_notu = ? WHERE firma_id = ? AND siparis_no = ? RETURNING siparis_no",
                               (metin or None, self._f(), siparis_no), getir="bir")
            if r:
                self.denetim(kisi, "siparis_notu", "siparis", siparis_no, {"not": metin})
            return r is not None

    # --- stok ---
    def _stoktan_dusulen(self, siparis_no: str) -> dict[str, float]:
        """Siparişin stoktan gerçekten düştüğü miktar (stok sıfırda kaldıysa istenenden azdır)."""
        return {r["kod"]: -float(r["net"] or 0) for r in self._calistir(
            "SELECT kod, SUM(degisim) AS net FROM stok_hareketleri WHERE firma_id = ? AND siparis_no = ? GROUP BY kod",
            (self._f(), siparis_no), getir="hepsi")}

    def _stok_geri(self, siparis: dict, kisi: Kisi | None) -> None:
        """İptal: hareketi izlenen siparişte yalnız gerçekten düşülen, eski siparişte yazılı miktar geri eklenir."""
        no = siparis["siparis_no"]
        geri = self._stoktan_dusulen(no) if siparis["stok_izi"] else _miktarlar(siparis["kalemler"])
        for kod in sorted(geri):
            self._stok_oynat(kod, geri[kod], "iptal", no, kisi)

    def _stok_uygula(self, kalemler: list[dict], yon: int, sebep: str = "siparis", siparis_no: str | None = None,
                     kisi: Kisi | None = None) -> None:
        """yon=-1: stoktan düş, yon=+1: stoğa geri ekle. Stok bilgisi boş ürünlere dokunulmaz, stok eksiye inmez."""
        # ürünler hep aynı sırayla kilitlenir: iki örnek birbirini beklerken kilitlenmesin
        for kod, miktar in sorted(_miktarlar(kalemler).items()):
            self._stok_oynat(kod, yon * miktar, sebep, siparis_no, kisi)

    def _stok_oynat(self, kod: str, degisim: float, sebep: str, siparis_no: str | None = None, kisi: Kisi | None = None) -> None:
        f = self._f()
        with self.islem():
            r = self._calistir("SELECT stok FROM urunler WHERE firma_id = ? AND kod = ?" + (" FOR UPDATE" if self.pg else ""),
                               (f, kod), getir="bir")
            if not r or r["stok"] is None or not degisim:
                return
            onceki = float(r["stok"])
            sonraki = max(0.0, round(onceki + degisim, 2))
            self._calistir("UPDATE urunler SET stok = ?, guncellendi = ? WHERE firma_id = ? AND kod = ?", (sonraki, _simdi(), f, kod))
            self._stok_hareketi(kod, onceki, sonraki, sebep, siparis_no, kisi)

    def _stok_hareketi(self, kod: str, onceki: float | None, sonraki: float | None, sebep: str, siparis_no: str | None = None,
                       kisi: Kisi | None = None) -> None:
        self._calistir("INSERT INTO stok_hareketleri (firma_id, tarih, kod, onceki, sonraki, degisim, sebep, siparis_no, kisi) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (self._f(), _simdi(), kod, onceki, sonraki, round((sonraki or 0) - (onceki or 0), 2), sebep, siparis_no,
                        (kisi or SISTEM).ad))

    def stok_hareketleri(self, kod: str, limit: int = 50) -> list[dict]:
        return [_sayilar(r, "onceki", "sonraki", "degisim") for r in self._calistir(
            "SELECT tarih, onceki, sonraki, degisim, sebep, siparis_no, kisi FROM stok_hareketleri WHERE firma_id = ? AND kod = ? "
            "ORDER BY id DESC LIMIT ?", (self._f(), kod, limit), getir="hepsi")]

    # --- stok yok talepleri ---
    def stok_yok_ekle(self, gun: str, telefon: str, bayi_adi: str, urun: dict, istenen: float, stok: float) -> None:
        self._calistir(
            "INSERT INTO stok_yok_talepler (firma_id, gun, tarih, telefon, bayi_adi, urun_kodu, urun_adi, istenen, stok) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (self._f(), gun, _simdi(), telefon, bayi_adi, urun.get("kod", ""), urun.get("ad", ""), istenen, stok))

    def stok_yok_talepler(self, gun: str) -> list[dict]:
        rows = self._calistir("SELECT * FROM stok_yok_talepler WHERE firma_id = ? AND gun = ? ORDER BY tarih DESC",
                              (self._f(), gun), getir="hepsi")
        for r in rows:
            r["istenen"] = float(r["istenen"] or 0); r["stok"] = float(r["stok"] or 0)
        return rows

    # --- taslak / giden mesajlar ---
    def taslak_ekle(self, alici: str, metin: str, tur: str, durum: str, butonlar: dict | None = None, ek: dict | None = None,
                    olay: str | None = None, sonraki_deneme: str | None = None) -> int | None:
        """ek: şablonla gönderilirse kullanılacak özet değerleri (toptancı bildirimleri).
        olay: haberin firma içinde tekil adı; aynı olayın haberi zaten yazıldıysa None döner (ikinci haber oluşmaz)."""
        def _js(x):
            return json.dumps(x, ensure_ascii=False) if x else None
        r = self._calistir(
            "INSERT INTO taslaklar (firma_id, tarih, alici, metin, tur, durum, butonlar, ek, olay, sonraki_deneme) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (firma_id, olay) DO NOTHING RETURNING id",
            (self._f(), _simdi(), alici, metin, tur, durum, _js(butonlar), _js(ek), olay, sonraki_deneme), getir="bir")
        return int(r["id"]) if r else None

    TEKRAR_ARALIKLARI_DK = (2, 10, 30)   # gidemeyen sipariş haberi en çok üç kez, artan aralıkla yeniden denenir

    def taslak_tekrar_planla(self, taslak_id: int) -> bool:
        """Kesin gitmemiş haberin sonraki denemesini yazar; hakkı bittiyse False döner ve bir daha denenmez."""
        t = self.taslak_al(taslak_id)
        n = int(t["deneme_sayisi"]) if t else len(self.TEKRAR_ARALIKLARI_DK)
        son = n >= len(self.TEKRAR_ARALIKLARI_DK)
        an = None if son else (datetime.fromisoformat(_simdi()) + timedelta(minutes=self.TEKRAR_ARALIKLARI_DK[n])).isoformat(timespec="seconds")
        self._calistir("UPDATE taslaklar SET sonraki_deneme = ?, deneme_sayisi = deneme_sayisi + ? WHERE firma_id = ? AND id = ?",
                       (an, 0 if son else 1, self._f(), taslak_id))
        return not son

    def taslak_tekrar_yok(self, taslak_id: int) -> None:
        self._calistir("UPDATE taslaklar SET sonraki_deneme = NULL WHERE firma_id = ? AND id = ?", (self._f(), taslak_id))

    def tekrar_denenecekler(self, an: str) -> list[int]:
        """Zamanı gelmiş sipariş haberleri. Bayiye giden onay bekleyen taslaklar olay taşımadığı için buraya giremez."""
        return [int(r["id"]) for r in self._calistir(
            "SELECT id FROM taslaklar WHERE firma_id = ? AND olay IS NOT NULL AND durum IN ('bekliyor', 'hata') AND sonraki_deneme <= ? "
            "ORDER BY id LIMIT 50", (self._f(), an), getir="hepsi")]

    # --- siparişler: bayinin gördüğü listeler ---
    def _bayi_kosulu(self, bayi: dict) -> tuple[str, tuple]:
        """Siparişin sahibi kalıcı bayi kimliğidir; kimliği olmayan eski kayıtta telefon. (Telefon başka bayiye geçse de karışmaz.)"""
        return ("firma_id = ? AND (bayi_id = ? OR (bayi_id IS NULL AND telefon = ?))",
                (self._f(), bayi.get("bayi_id") or "-", bayi["telefon"]))

    def _durum_kosulu(self, durumlar: tuple[str, ...]) -> tuple[str, tuple]:
        hepsi = tuple(x for d in durumlar for x in (d, d + "_fiyat_eksik"))
        return f"durum IN ({', '.join('?' * len(hepsi))})", hepsi

    def siparis_sayfasi(self, durumlar: tuple[str, ...], limit: int, atla: int = 0, bayi: dict | None = None, gun: str | None = None,
                        artan: bool = False) -> tuple[list[dict], int]:
        """Durumlara göre siparişler ve toplam sayı. bayi verilirse yalnız onunkiler."""
        kosul, p = self._bayi_kosulu(bayi) if bayi else ("firma_id = ?", (self._f(),))
        dk, dp = self._durum_kosulu(durumlar)
        kosul, p = f"{kosul} AND {dk}", p + dp
        if gun:
            kosul, p = kosul + " AND gun = ?", p + (gun,)
        n = self._calistir(f"SELECT COUNT(*) AS n FROM siparisler WHERE {kosul}", p, getir="bir")["n"]
        yon = "ASC" if artan else "DESC"
        rows = self._calistir(f"SELECT * FROM siparisler WHERE {kosul} ORDER BY tarih {yon}, id {yon} LIMIT ? OFFSET ?",
                              p + (limit, atla), getir="hepsi")
        for r in rows:
            r["kalemler"] = json.loads(r["kalemler"])
            _sayilar(r, *PARALAR)
        return rows, int(n)

    def bayi_kimlikten(self, bayi_id: str) -> dict | None:
        return self._calistir("SELECT telefon, bayi_adi, aktif, iskonto_orani, bayi_id FROM bayiler WHERE firma_id = ? AND bayi_id = ?",
                              (self._f(), bayi_id), getir="bir")

    # --- sipariş talepleri (düzenleme, iptal, teslimat sorunu) ---
    @staticmethod
    def _talep(r: dict | None) -> dict | None:
        if r:
            for a in ("eski_kalemler", "yeni_kalemler"):
                r[a] = json.loads(r[a]) if r.get(a) else None
        return r

    def talep_ekle(self, siparis: dict, tur: str, **alanlar) -> dict | None:
        """Aynı siparişte aynı türden açık talep varsa yenisi açılmaz ve None döner."""
        js = lambda x: json.dumps(x, ensure_ascii=False) if x is not None else None
        an = _simdi()
        return self._talep(self._calistir(
            "INSERT INTO siparis_talepleri (firma_id, siparis_no, tur, durum, bayi_id, telefon, bayi_adi, siparis_surumu, eski_kalemler, "
            "yeni_kalemler, sorun_turu, aciklama, foto, olusturma, guncelleme) VALUES (?, ?, ?, 'bekliyor', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT DO NOTHING RETURNING *",
            (self._f(), siparis["siparis_no"], tur, siparis.get("bayi_id"), siparis["telefon"], siparis["bayi_adi"], siparis["surum"],
             js(alanlar.get("eski_kalemler")), js(alanlar.get("yeni_kalemler")), alanlar.get("sorun_turu"), alanlar.get("aciklama"),
             alanlar.get("foto"), an, an), getir="bir"))

    def talep_al(self, talep_id: int) -> dict | None:
        return self._talep(self._calistir("SELECT * FROM siparis_talepleri WHERE firma_id = ? AND id = ?", (self._f(), talep_id), getir="bir"))

    def talepler(self, siparis_no: str | None = None, acik: bool = False, limit: int = 100, atla: int = 0) -> list[dict]:
        kosul, p = "firma_id = ?", (self._f(),)
        if siparis_no:
            kosul, p = kosul + " AND siparis_no = ?", p + (siparis_no,)
        if acik:
            kosul += " AND durum IN ('bekliyor', 'inceleniyor')"
        return [self._talep(r) for r in self._calistir(f"SELECT * FROM siparis_talepleri WHERE {kosul} ORDER BY id {'ASC' if acik else 'DESC'} "
                                                       "LIMIT ? OFFSET ?", p + (limit, atla), getir="hepsi")]

    def acik_talep_sayisi(self) -> int:
        return int(self._calistir("SELECT COUNT(*) AS n FROM siparis_talepleri WHERE firma_id = ? AND durum IN ('bekliyor', 'inceleniyor')",
                                  (self._f(),), getir="bir")["n"])

    def talep_guncelle(self, talep_id: int, durum: str, kisi: Kisi | None, eski: tuple[str, ...] = ("bekliyor", "inceleniyor"),
                       cevap: str | None = None) -> dict | None:
        """Koşullu tek sorgu: talep artık eski durumlardan birinde değilse None döner (iki kişi aynı anda karar veremez)."""
        r = self._calistir(
            "UPDATE siparis_talepleri SET durum = ?, karar_veren = ?, cevap = COALESCE(?, cevap), guncelleme = ? WHERE firma_id = ? AND id = ? "
            f"AND durum IN ({', '.join('?' * len(eski))}) RETURNING *",
            (durum, (kisi or SISTEM).ad, cevap, _simdi(), self._f(), talep_id) + eski, getir="bir")
        if r:
            self.denetim(kisi, "siparis_talebi", "siparis", r["siparis_no"], {"talep": r["tur"], "yeni": durum, **({"sebep": cevap} if cevap else {})})
        return self._talep(r)

    @staticmethod
    def _taslak(r: dict | None) -> dict | None:
        if r:
            for alan in ("butonlar", "ek"):
                r[alan] = json.loads(r[alan]) if r.get(alan) else None
        return r

    def taslak_al(self, taslak_id: int) -> dict | None:
        return self._taslak(self._calistir("SELECT * FROM taslaklar WHERE firma_id = ? AND id = ?", (self._f(), taslak_id), getir="bir"))

    def taslak_guncelle(self, taslak_id: int, durum: str, hata: str | None = None) -> bool:
        """Taslak bu firmada yoksa hiçbir şey yapmaz ve False döner."""
        r = self._calistir("UPDATE taslaklar SET durum = ?, hata = ? WHERE firma_id = ? AND id = ? RETURNING id",
                           (durum, hata, self._f(), taslak_id), getir="bir")
        return r is not None

    TASLAK_TAKILMA_DK = 10   # gönderim ortasında kalan mesaj bu süreden sonra yeniden denenebilir

    def taslak_sahiplen(self, taslak_id: int) -> bool:
        """Mesajı bu istek gönderecek: koşullu tek sorgu, aynı anda basılan iki "Gönder"den yalnız biri alır."""
        an = _simdi()
        eski = (datetime.fromisoformat(an) - timedelta(minutes=self.TASLAK_TAKILMA_DK)).isoformat(timespec="seconds")
        r = self._calistir("UPDATE taslaklar SET durum = 'gonderiliyor', son_deneme = ? WHERE firma_id = ? AND id = ? AND "
                           "(durum IN ('bekliyor', 'hata', 'alici_eksik') OR (durum = 'gonderiliyor' AND COALESCE(son_deneme, tarih) < ?)) "
                           "RETURNING id", (an, self._f(), taslak_id, eski), getir="bir")
        return r is not None

    def taslak_iptal(self, taslak_id: int) -> bool:
        """Yalnız gönderilmemiş mesaj iptal edilir; gönderilmiş ya da şu an gönderilen mesaja dokunulmaz."""
        r = self._calistir("UPDATE taslaklar SET durum = 'iptal' WHERE firma_id = ? AND id = ? AND durum IN ('bekliyor', 'hata', 'alici_eksik') "
                           "RETURNING id", (self._f(), taslak_id), getir="bir")
        return r is not None

    def taslak_alici_yaz(self, taslak_id: int, alici: str) -> None:
        self._calistir("UPDATE taslaklar SET alici = ? WHERE firma_id = ? AND id = ?", (alici, self._f(), taslak_id))

    def taslaklar(self, durum: str | None = None, limit: int = 100) -> list[dict]:
        if durum:
            rows = self._calistir("SELECT * FROM taslaklar WHERE firma_id = ? AND durum = ? ORDER BY id DESC LIMIT ?",
                                  (self._f(), durum, limit), getir="hepsi")
        else:
            rows = self._calistir("SELECT * FROM taslaklar WHERE firma_id = ? ORDER BY id DESC LIMIT ?", (self._f(), limit), getir="hepsi")
        return [self._taslak(r) for r in rows]

    # --- log (firma seçilmemişse sistem kaydı) ---
    def _log_kosulu(self) -> tuple[str, tuple]:
        return ("firma_id = ?", (self.firma_id,)) if self.firma_id else ("firma_id IS NULL", ())

    def log(self, adim: str, girdi=None, cikti=None, sure_ms: int | None = None, hata: str | None = None) -> None:
        def _yazi(x):
            if x is None or isinstance(x, str):
                return x
            return json.dumps(x, ensure_ascii=False, default=str)
        try:
            self._calistir(
                "INSERT INTO islem_log (firma_id, tarih, adim, girdi, cikti, sure_ms, hata) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (self.firma_id, _simdi(), adim, _yazi(girdi), _yazi(cikti), sure_ms, hata))
        except Exception as e:  # log yazılamazsa uygulama durmasın
            print(f"[log yazılamadı] {self.firma_id} {adim}: {e}", flush=True)

    def log_var_mi(self, adim: str, girdi: str) -> bool:
        kosul, p = self._log_kosulu()
        r = self._calistir(f"SELECT 1 AS v FROM islem_log WHERE {kosul} AND adim = ? AND girdi = ? AND hata IS NULL LIMIT 1",
                           p + (adim, girdi), getir="bir")
        return r is not None

    def son_hatalar(self, limit: int = 20) -> list[dict]:
        kosul, p = self._log_kosulu()
        return self._calistir(
            f"SELECT tarih, adim, girdi, hata FROM islem_log WHERE {kosul} AND hata IS NOT NULL ORDER BY id DESC LIMIT ?",
            p + (limit,), getir="hepsi")

    def saglik(self) -> None:
        self._calistir("SELECT 1 AS v", getir="bir")

    def log_hatalari(self, son_id: int, alt_tarih: str, limit: int = 200) -> list[dict]:
        """Bu firmanın (firma seçilmemişse sistemin) son_id'den sonraki ve alt_tarih'ten yeni hatalı log satırları."""
        kosul, p = self._log_kosulu()
        return self._calistir(f"SELECT id, tarih, adim, hata FROM islem_log WHERE {kosul} AND hata IS NOT NULL AND id > ? "
                              "AND tarih >= ? ORDER BY id LIMIT ?", p + (son_id, alt_tarih, limit), getir="hepsi")

    def hata_sayisi(self, alt_tarih: str, haric: tuple[str, ...] = ()) -> int:
        """alt_tarih'ten beri düşen hatalı kayıtlar; haric: sistem hatası sayılmayan adımlar."""
        kosul, p = self._log_kosulu()
        ek = f" AND adim NOT IN ({', '.join('?' * len(haric))})" if haric else ""
        return int(self._calistir(f"SELECT COUNT(*) AS n FROM islem_log WHERE {kosul} AND hata IS NOT NULL AND tarih >= ?{ek}",
                                  p + (alt_tarih,) + tuple(haric), getir="bir")["n"])

    def hata_kayitlari(self, alt_tarih: str, haric: tuple[str, ...] = (), limit: int = 50) -> list[dict]:
        kosul, p = self._log_kosulu()
        ek = f" AND adim NOT IN ({', '.join('?' * len(haric))})" if haric else ""
        return self._calistir(f"SELECT id, tarih, adim, hata FROM islem_log WHERE {kosul} AND hata IS NOT NULL AND tarih >= ?{ek} "
                              "ORDER BY id DESC LIMIT ?", p + (alt_tarih,) + tuple(haric) + (limit,), getir="hepsi")

    def islem_kayitlari(self, adimlar: tuple[str, ...], limit: int, firma: str | None = None) -> tuple[int, list[dict]]:
        """İşlem kayıtları: (toplam, en yeni limit kayıt). firma: sistem logunda yalnız o firmayı anan kayıtlar."""
        kosul, p = self._log_kosulu()
        kosul += f" AND adim IN ({', '.join('?' * len(adimlar))})"
        p += tuple(adimlar)
        if firma:
            kosul += " AND girdi LIKE ?"
            p += (f'%"firma": "{firma}"%',)
        n = int(self._calistir(f"SELECT COUNT(*) AS n FROM islem_log WHERE {kosul}", p, getir="bir")["n"])
        return n, self._calistir(f"SELECT id, tarih, adim, girdi, cikti, hata FROM islem_log WHERE {kosul} ORDER BY tarih DESC, id DESC LIMIT ?",
                                 p + (limit,), getir="hepsi")

    def log_kayitlari(self, adim: str, alt_tarih: str, limit: int = 50) -> list[dict]:
        kosul, p = self._log_kosulu()
        return self._calistir(f"SELECT tarih, girdi, cikti FROM islem_log WHERE {kosul} AND adim = ? AND tarih >= ? "
                              "ORDER BY id DESC LIMIT ?", p + (adim, alt_tarih, limit), getir="hepsi")

    # --- teknisyen: bulgular (firma seçilmemişse sistem bulgusu) ---
    def _bulgu_kosulu(self) -> tuple[str, tuple]:
        return ("firma_id = ?", (self.firma_id,)) if self.firma_id else ("firma_id IS NULL", ())

    def bulgu_yaz(self, iz: str, sinif: str, tur: str, sade_aciklama: str, an: str, duzeltme_yeri: str | None = None,
                  ornek_iz: str | None = None, artir: bool = True) -> dict:
        """Aynı iz tek kayıtta birikir. Kapanmış iz yeniden görülürse yeniden açılır ve bildirimi sıfırlanır.
        artir=False: yalnız durumu doğrular (denetimle bulunan eksik her turda sayılmaz). Kaydı, 'yeni' alanıyla döner."""
        kosul, p = self._bulgu_kosulu()
        with self._kilit:
            r = self._calistir(f"SELECT * FROM teknisyen_bulgulari WHERE {kosul} AND iz = ? ORDER BY id DESC LIMIT 1",
                               p + (iz,), getir="bir")
            if r is None:
                r = self._calistir(
                    "INSERT INTO teknisyen_bulgulari (firma_id, iz, sinif, tur, sade_aciklama, duzeltme_yeri, ornek_iz, sayi, "
                    "ilk_gorulme, son_gorulme, durum) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 'acik') RETURNING *",
                    (self.firma_id, iz, sinif, tur, sade_aciklama, duzeltme_yeri, ornek_iz, an, an), getir="bir")
                r["yeni"] = True
                return r
            yeniden = r["durum"] != "acik"
            if yeniden:
                r = self._calistir(
                    "UPDATE teknisyen_bulgulari SET durum = 'acik', sayi = 1, ilk_gorulme = ?, son_gorulme = ?, son_bildirim = NULL, "
                    "bildirilen_sayi = 0, kapandi = NULL, sade_aciklama = ?, duzeltme_yeri = ?, ornek_iz = COALESCE(?, ornek_iz) "
                    "WHERE id = ? RETURNING *", (an, an, sade_aciklama, duzeltme_yeri, ornek_iz, r["id"]), getir="bir")
            elif artir:
                r = self._calistir(
                    "UPDATE teknisyen_bulgulari SET sayi = sayi + 1, son_gorulme = ?, sade_aciklama = ?, duzeltme_yeri = ?, "
                    "ornek_iz = COALESCE(?, ornek_iz) WHERE id = ? RETURNING *",
                    (an, sade_aciklama, duzeltme_yeri, ornek_iz, r["id"]), getir="bir")
            else:
                r = self._calistir("UPDATE teknisyen_bulgulari SET son_gorulme = ?, sade_aciklama = ?, duzeltme_yeri = ? "
                                   "WHERE id = ? RETURNING *", (an, sade_aciklama, duzeltme_yeri, r["id"]), getir="bir")
            r["yeni"] = yeniden
            return r

    def bulgular(self, durum: str | None = None, sinif: str | None = None, limit: int = 200) -> list[dict]:
        kosul, p = self._bulgu_kosulu()
        ek = ""
        if durum:
            ek += " AND durum = ?"; p += (durum,)
        if sinif:
            ek += " AND sinif = ?"; p += (sinif,)
        return self._calistir(f"SELECT * FROM teknisyen_bulgulari WHERE {kosul}{ek} ORDER BY son_gorulme DESC LIMIT ?",
                              p + (limit,), getir="hepsi")

    def bulgu_kapat(self, bulgu_id: int, an: str) -> bool:
        kosul, p = self._bulgu_kosulu()
        r = self._calistir(f"UPDATE teknisyen_bulgulari SET durum = 'duzeldi', kapandi = ? WHERE {kosul} AND id = ? AND durum = 'acik' "
                           "RETURNING id", (an,) + p + (bulgu_id,), getir="bir")
        return r is not None

    def bulgu_bildirildi(self, bulgu_id: int, an: str, sayi: int) -> None:
        kosul, p = self._bulgu_kosulu()
        self._calistir(f"UPDATE teknisyen_bulgulari SET son_bildirim = ?, bildirilen_sayi = ? WHERE {kosul} AND id = ?",
                       (an, sayi) + p + (bulgu_id,))

    def kapanan_bulgular(self, alt_tarih: str) -> list[dict]:
        kosul, p = self._bulgu_kosulu()
        return self._calistir(f"SELECT * FROM teknisyen_bulgulari WHERE {kosul} AND durum = 'duzeldi' AND kapandi >= ? "
                              "ORDER BY kapandi DESC", p + (alt_tarih,), getir="hepsi")

    # --- firmanın panelden Orkeflow'a yazdığı hata bildirimleri ---
    @staticmethod
    def _hata_bildirimi(r: dict | None) -> dict | None:
        if r:
            for alan in ("baglam", "inceleme"):
                try:
                    r[alan] = json.loads(r[alan]) if r.get(alan) else {}
                except ValueError:
                    r[alan] = {}
            r["firma_okudu"], r["bildirim_gitti"] = bool(r["firma_okudu"]), bool(r["bildirim_gitti"])
        return r

    def hata_bildirimi_ekle(self, bildiren: str, konu: str, bayi: str | None, aciklama: str, olay_zamani: str | None,
                            baglam: dict, an: str) -> dict:
        r = self._calistir(
            "INSERT INTO hata_bildirimleri (firma_id, bildiren, konu, bayi, aciklama, olay_zamani, baglam, durum, firma_okudu, "
            "olusturma, guncelleme, bildirim_gitti) VALUES (?, ?, ?, ?, ?, ?, ?, 'yeni', 1, ?, ?, 0) RETURNING *",
            (self._f(), bildiren, konu, bayi, aciklama, olay_zamani, json.dumps(baglam, ensure_ascii=False, default=str), an, an),
            getir="bir")
        return self._hata_bildirimi(r)

    def hata_bildirimi_ayni(self, aciklama: str, alt_tarih: str) -> dict | None:
        """alt_tarih'ten sonra aynı metinle açılmış bildirim (çift basışta ikinci kayıt açılmasın)."""
        return self._hata_bildirimi(self._calistir(
            "SELECT * FROM hata_bildirimleri WHERE firma_id = ? AND aciklama = ? AND olusturma >= ? ORDER BY id DESC LIMIT 1",
            (self._f(), aciklama, alt_tarih), getir="bir"))

    def hata_bildirimi_sayisi(self, alt_tarih: str) -> int:
        r = self._calistir("SELECT COUNT(*) AS n FROM hata_bildirimleri WHERE firma_id = ? AND olusturma >= ?",
                           (self._f(), alt_tarih), getir="bir")
        return int(r["n"])

    def hata_bildirimleri(self, durum: str | None = None, limit: int = 100) -> list[dict]:
        ek, p = ("", ()) if not durum else (" AND durum = ?", (durum,))
        rows = self._calistir(f"SELECT * FROM hata_bildirimleri WHERE firma_id = ?{ek} ORDER BY id DESC LIMIT ?",
                              (self._f(),) + p + (limit,), getir="hepsi")
        return [self._hata_bildirimi(r) for r in rows]

    def hata_bildirimi_al(self, bildirim_id: int) -> dict | None:
        return self._hata_bildirimi(self._calistir("SELECT * FROM hata_bildirimleri WHERE firma_id = ? AND id = ?",
                                                   (self._f(), bildirim_id), getir="bir"))

    def hata_bildirimi_guncelle(self, bildirim_id: int, an: str, eski_durum: str | None = None, **alanlar) -> dict | None:
        """Bildirim bu firmada yoksa (eski_durum verildiyse durumu o değilse) hiçbir şey yapmaz ve None döner."""
        izinli = {"durum", "yonetici_notu", "firmaya_cevap", "firma_okudu", "cozum_tarihi"}
        if not alanlar or set(alanlar) - izinli:
            raise ValueError("geçersiz bildirim alanı")
        atama = ", ".join(f"{a} = ?" for a in alanlar)
        kosul, p = ("", ()) if eski_durum is None else (" AND durum = ?", (eski_durum,))
        return self._hata_bildirimi(self._calistir(
            f"UPDATE hata_bildirimleri SET {atama}, guncelleme = ? WHERE firma_id = ? AND id = ?{kosul} RETURNING *",
            tuple(alanlar.values()) + (an, self._f(), bildirim_id) + p, getir="bir"))

    def incelenecek_bildirimler(self, eski: str) -> list[dict]:
        """Teknisyenin incelemesi gereken yeni bildirimler: hiç incelenmemiş ya da incelemesi eski'den önce başlayıp takılmış."""
        return [self._hata_bildirimi(r) for r in self._calistir(
            "SELECT * FROM hata_bildirimleri WHERE firma_id = ? AND durum = 'yeni' AND inceleme_deneme < 2 AND "
            "(inceleme_durumu IS NULL OR (inceleme_durumu = 'suruyor' AND inceleme_tarihi < ?)) ORDER BY id",
            (self._f(), eski), getir="hepsi")]

    def inceleme_sahiplen(self, bildirim_id: int, an: str, eski: str) -> bool:
        """İncelemeyi bu örnek yapacak: koşullu tek sorgu, iki örnek aynı anda isterse yalnız biri alır. En çok 2 deneme."""
        r = self._calistir(
            "UPDATE hata_bildirimleri SET inceleme_durumu = 'suruyor', inceleme_tarihi = ?, inceleme_deneme = inceleme_deneme + 1 "
            "WHERE firma_id = ? AND id = ? AND inceleme_deneme < 2 AND "
            "(inceleme_durumu IS NULL OR (inceleme_durumu = 'suruyor' AND inceleme_tarihi < ?)) RETURNING id",
            (an, self._f(), bildirim_id, eski), getir="bir")
        return r is not None

    def inceleme_yaz(self, bildirim_id: int, durum: str, inceleme: dict, an: str) -> None:
        self._calistir("UPDATE hata_bildirimleri SET inceleme_durumu = ?, inceleme = ?, inceleme_tarihi = ? WHERE firma_id = ? AND id = ?",
                       (durum, json.dumps(inceleme, ensure_ascii=False, default=str), an, self._f(), bildirim_id))

    def hata_cevabi_okunmamis(self) -> int:
        r = self._calistir("SELECT COUNT(*) AS n FROM hata_bildirimleri WHERE firma_id = ? AND firma_okudu = 0",
                           (self._f(),), getir="bir")
        return int(r["n"])

    def hata_cevaplari_okundu(self) -> int:
        r = self._calistir("UPDATE hata_bildirimleri SET firma_okudu = 1 WHERE firma_id = ? AND firma_okudu = 0 RETURNING id",
                           (self._f(),), getir="hepsi")
        return len(r or [])

    def hata_haberi_bekleyenler(self) -> list[dict]:
        return [self._hata_bildirimi(r) for r in self._calistir(
            "SELECT * FROM hata_bildirimleri WHERE firma_id = ? AND bildirim_gitti = 0 ORDER BY id", (self._f(),), getir="hepsi")]

    def hata_haberi_sahiplen(self, bildirim_id: int) -> bool:
        """Telegram haberini bu örnek gönderecek: koşullu tek sorgu, iki örnek aynı anda isterse yalnız biri alır."""
        r = self._calistir("UPDATE hata_bildirimleri SET bildirim_gitti = 1 WHERE firma_id = ? AND id = ? AND bildirim_gitti = 0 "
                           "RETURNING id", (self._f(), bildirim_id), getir="bir")
        return r is not None

    def hata_haberi_geri_al(self, bildirim_id: int) -> None:
        self._calistir("UPDATE hata_bildirimleri SET bildirim_gitti = 0 WHERE firma_id = ? AND id = ?", (self._f(), bildirim_id))

    def bayi_kayitlari(self, telefon: str, limit: int = 5) -> list[dict]:
        """Bayinin son işlem kayıtları (mesaj, düğme, sipariş adımları)."""
        return self._calistir("SELECT tarih, adim, girdi, cikti, hata FROM islem_log WHERE firma_id = ? AND girdi LIKE ? "
                              "ORDER BY id DESC LIMIT ?", (self._f(), f'%"telefon": "{telefon}"%', limit), getir="hepsi")

    # --- teknisyen: hata yüzünden cevapsız kalan bayi mesajları ---
    def takilan_ekle(self, telefon: str, metin: str, mesaj_id: str | None, iz: str, tarih: str, sonraki: str,
                     surum: str | None = None) -> int:
        r = self._calistir(
            "INSERT INTO takilan_mesajlar (firma_id, telefon, metin, mesaj_id, iz, tarih, deneme_sayisi, sonraki_deneme, son_surum, "
            "durum, guncellendi) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, 'bekliyor', ?) RETURNING id",
            (self._f(), telefon, metin or "", mesaj_id, iz, tarih, sonraki, surum, tarih), getir="bir")
        return int(r["id"])

    def takilanlari_atla(self, telefon: str, sebep: str, an: str) -> int:
        """Bayi yeniden yazdı: o bayinin bekleyen eski mesajları yeniden işlenmez (çift sipariş olmasın)."""
        r = self._calistir("UPDATE takilan_mesajlar SET durum = 'atlandi', sebep = ?, guncellendi = ? "
                           "WHERE firma_id = ? AND telefon = ? AND durum = 'bekliyor' RETURNING id",
                           (sebep, an, self._f(), telefon), getir="hepsi")
        return len(r or [])

    def takilanlar(self, durum: str | None = None, limit: int = 200) -> list[dict]:
        if durum:
            return self._calistir("SELECT * FROM takilan_mesajlar WHERE firma_id = ? AND durum = ? ORDER BY id LIMIT ?",
                                  (self._f(), durum, limit), getir="hepsi")
        return self._calistir("SELECT * FROM takilan_mesajlar WHERE firma_id = ? ORDER BY id DESC LIMIT ?",
                              (self._f(), limit), getir="hepsi")

    def takilan_sayilari(self) -> dict[str, int]:
        return {r["durum"]: int(r["n"]) for r in self._calistir(
            "SELECT durum, COUNT(*) AS n FROM takilan_mesajlar WHERE firma_id = ? GROUP BY durum", (self._f(),), getir="hepsi")}

    def takilan_sahiplen(self, takilan_id: int, an: str) -> bool:
        """Mesajı yeniden işlemek için tek koşullu sorguyla alır; aynı anda ikinci bir işleyici alamaz."""
        r = self._calistir("UPDATE takilan_mesajlar SET durum = 'isleniyor', guncellendi = ? "
                           "WHERE firma_id = ? AND id = ? AND durum = 'bekliyor' RETURNING id", (an, self._f(), takilan_id), getir="bir")
        return r is not None

    def takilan_guncelle(self, takilan_id: int, an: str, **alanlar) -> None:
        izinli = {"durum", "sebep", "deneme_sayisi", "sonraki_deneme", "son_surum"}
        if not alanlar or set(alanlar) - izinli:
            raise ValueError("geçersiz alan")
        atama = ", ".join(f"{a} = ?" for a in alanlar)
        self._calistir(f"UPDATE takilan_mesajlar SET {atama}, guncellendi = ? WHERE firma_id = ? AND id = ?",
                       tuple(alanlar.values()) + (an, self._f(), takilan_id))

    def taslaklar_eski(self, durum: str, once: str) -> list[dict]:
        return self._calistir("SELECT id, tarih, alici, tur, hata FROM taslaklar WHERE firma_id = ? AND durum = ? AND tarih < ? "
                              "ORDER BY id", (self._f(), durum, once), getir="hepsi")

    def taslaklar_sonra(self, durum: str, sonra: str) -> list[dict]:
        return self._calistir("SELECT id, tarih, alici, tur, hata, olay FROM taslaklar WHERE firma_id = ? AND durum = ? AND tarih >= ? "
                              "ORDER BY id", (self._f(), durum, sonra), getir="hepsi")

    # --- aynı anda tek teknisyen turu (yayın sırasında iki örnek açık olabilir) ---
    def tur_kilidi_al(self, anahtar: int) -> bool:
        if not self.pg:
            return True
        r = self._calistir("SELECT pg_try_advisory_lock(CAST(? AS BIGINT)) AS v", (anahtar,), getir="bir")
        return bool(r and r["v"])

    def tur_kilidi_birak(self, anahtar: int) -> None:
        if self.pg:
            self._calistir("SELECT pg_advisory_unlock(CAST(? AS BIGINT)) AS v", (anahtar,), getir="bir")

    # --- katalog: ürünler, bayiler, mesaj metinleri, ayarlar ---
    @staticmethod
    def _urun_satiri(r: dict) -> dict:
        r = dict(r)
        r.pop("firma_id", None)
        r["fiyat"] = None if r["fiyat"] is None else float(r["fiyat"])
        r["stok"] = None if r["stok"] is None else float(r["stok"])
        r["kritik_stok"] = None if r.get("kritik_stok") is None else float(r["kritik_stok"])
        r["aktif"] = bool(r["aktif"])
        return r

    def urunler(self) -> list[dict]:
        return [self._urun_satiri(r) for r in self._calistir("SELECT * FROM urunler WHERE firma_id = ? ORDER BY ad", (self._f(),), getir="hepsi")]

    def urun_al(self, kod: str) -> dict | None:
        r = self._calistir("SELECT * FROM urunler WHERE firma_id = ? AND kod = ?", (self._f(), kod), getir="bir")
        return self._urun_satiri(r) if r else None

    def urun_kaydet(self, u: dict, kisi: Kisi | None = None, sebep: str = "elle", beklenen: dict | None = None) -> bool:
        """Ürünü ekler ya da günceller. Yeni eklendiyse True. Verilmeyen grup, fiyat, stok ve kritik seviye (ör. o sütunu
        olmayan eski Excel, fiyat yetkisi olmayan personel) kayıtlı değerini korur. Stok değişirse hareketi yazılır.
        beklenen: formun açıldığı andaki stok ve fiyat; bu arada değiştiyse DegerDegisti, hiçbir şey yazılmaz."""
        f = self._f()
        with self.islem():
            eski = self._calistir("SELECT stok, fiyat FROM urunler WHERE firma_id = ? AND kod = ?" + (" FOR UPDATE" if self.pg else ""),
                                  (f, u["kod"]), getir="bir")
            for alan, deger in (beklenen or {}).items():
                simdi = None if not eski or eski[alan] is None else float(eski[alan])
                if simdi != deger:
                    raise DegerDegisti(alan, simdi)
            korunan = "".join(f", {a} = EXCLUDED.{a}" for a in ("grup", "fiyat", "stok", "kritik_stok") if a in u)
            self._calistir(
                "INSERT INTO urunler (firma_id, kod, ad, birim, fiyat, stok, es_anlamlilar, alternatif_kod, grup, aktif, guncellendi, "
                "kritik_stok) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (firma_id, kod) DO UPDATE SET ad = EXCLUDED.ad, "
                "birim = EXCLUDED.birim, es_anlamlilar = EXCLUDED.es_anlamlilar, "
                f"alternatif_kod = EXCLUDED.alternatif_kod, aktif = EXCLUDED.aktif, guncellendi = EXCLUDED.guncellendi{korunan}",
                (f, u["kod"], u["ad"], u["birim"], u.get("fiyat"), u.get("stok"), u.get("es_anlamlilar", ""),
                 u.get("alternatif_kod", ""), u.get("grup", ""), 1 if u.get("aktif", True) else 0, _simdi(), u.get("kritik_stok")))
            onceki = None if not eski or eski["stok"] is None else float(eski["stok"])
            if "stok" in u and u["stok"] != onceki:
                self._stok_hareketi(u["kod"], onceki, u["stok"], sebep, kisi=kisi)
            return eski is None

    def urunler_toplu(self, liste: list[dict], kisi: Kisi | None = None, sebep: str = "excel") -> int:
        """Excel yüklemesi: urun_kaydet ile aynı kurallar, ama çok satırlı sorgularla (ortak bağlantı uzun süre tutulmasın).
        Liste tek işlemde yazılır, kodlar listede bir kez geçer. Yeni eklenen sayısını döner."""
        f, an = self._f(), _simdi()
        with self.islem():
            eski = {r["kod"]: None if r["stok"] is None else float(r["stok"]) for r in self._calistir(
                "SELECT kod, stok FROM urunler WHERE firma_id = ? ORDER BY kod" + (" FOR UPDATE" if self.pg else ""), (f,), getir="hepsi")}
            gruplar: dict[tuple, list[dict]] = {}
            for u in liste:
                gruplar.setdefault(tuple(a for a in ("grup", "fiyat", "stok", "kritik_stok") if a in u), []).append(u)
            for korunan, satirlar in gruplar.items():
                self._cok_satir(
                    "INSERT INTO urunler (firma_id, kod, ad, birim, fiyat, stok, es_anlamlilar, alternatif_kod, grup, aktif, guncellendi, kritik_stok)",
                    [(f, u["kod"], u["ad"], u["birim"], u.get("fiyat"), u.get("stok"), u.get("es_anlamlilar", ""), u.get("alternatif_kod", ""),
                      u.get("grup", ""), 1 if u.get("aktif", True) else 0, an, u.get("kritik_stok")) for u in satirlar],
                    "ON CONFLICT (firma_id, kod) DO UPDATE SET ad = EXCLUDED.ad, birim = EXCLUDED.birim, es_anlamlilar = EXCLUDED.es_anlamlilar, "
                    "alternatif_kod = EXCLUDED.alternatif_kod, aktif = EXCLUDED.aktif, guncellendi = EXCLUDED.guncellendi"
                    + "".join(f", {a} = EXCLUDED.{a}" for a in korunan))
            self._cok_satir(
                "INSERT INTO stok_hareketleri (firma_id, tarih, kod, onceki, sonraki, degisim, sebep, kisi)",
                [(f, an, u["kod"], eski.get(u["kod"]), u["stok"], round((u["stok"] or 0) - (eski.get(u["kod"]) or 0), 2), sebep, (kisi or SISTEM).ad)
                 for u in liste if "stok" in u and u["stok"] != eski.get(u["kod"])])
            return sum(1 for u in liste if u["kod"] not in eski)

    def bayiler_toplu(self, liste: list[dict]) -> int:
        """Excel yüklemesi: bayi_kaydet ile aynı kurallar, çok satırlı sorgularla. Yeni eklenen sayısını döner."""
        f, an = self._f(), _simdi()
        with self.islem():
            eski = {r["telefon"] for r in self._calistir("SELECT telefon FROM bayiler WHERE firma_id = ?", (f,), getir="hepsi")}
            for var in (True, False):   # yetkili sütunu olmayan eski Excel, kayıtlı yetkiliyi silmesin
                self._cok_satir(
                    "INSERT INTO bayiler (firma_id, telefon, bayi_adi, iskonto_orani, aktif, guncellendi, bayi_id, yetkili)",
                    [(f, b["telefon"], b["bayi_adi"], b.get("iskonto_orani", 0), 1 if b.get("aktif", True) else 0, an, secrets.token_hex(16),
                      b.get("yetkili", "")) for b in liste if ("yetkili" in b) == var],
                    "ON CONFLICT (firma_id, telefon) DO UPDATE SET bayi_adi = EXCLUDED.bayi_adi, iskonto_orani = EXCLUDED.iskonto_orani, "
                    "aktif = EXCLUDED.aktif, guncellendi = EXCLUDED.guncellendi, bayi_id = COALESCE(bayiler.bayi_id, EXCLUDED.bayi_id)"
                    + (", yetkili = EXCLUDED.yetkili" if var else ""))
            return sum(1 for b in liste if b["telefon"] not in eski)

    def _cok_satir(self, bas: str, satirlar: list[tuple], son: str = "", boy: int = 250) -> None:
        for i in range(0, len(satirlar), boy):
            parca = satirlar[i:i + boy]
            yer = "(" + ", ".join("?" * len(parca[0])) + ")"
            self._calistir(f"{bas} VALUES {', '.join([yer] * len(parca))} {son}", tuple(x for s in parca for x in s))

    def urun_alani_yaz(self, kod: str, alan: str, deger, kisi: Kisi | None = None, beklenen: dict | None = None) -> dict | None:
        """Tek alanı değiştirir (listede hızlı düzenleme); ürünün diğer alanlarına dokunmaz. Eski kaydı döner."""
        if alan not in ("fiyat", "stok", "kritik_stok", "aktif"):
            raise ValueError("geçersiz ürün alanı")
        f = self._f()
        with self.islem():
            r = self._calistir("SELECT * FROM urunler WHERE firma_id = ? AND kod = ?" + (" FOR UPDATE" if self.pg else ""), (f, kod), getir="bir")
            if not r:
                return None
            eski = self._urun_satiri(r)
            for a, v in (beklenen or {}).items():
                if eski[a] != v:
                    raise DegerDegisti(a, eski[a])
            self._calistir(f"UPDATE urunler SET {alan} = ?, guncellendi = ? WHERE firma_id = ? AND kod = ?",
                           ((1 if deger else 0) if alan == "aktif" else deger, _simdi(), f, kod))
            if alan == "stok" and deger != eski["stok"]:
                self._stok_hareketi(kod, eski["stok"], deger, "elle", kisi=kisi)
            self.denetim(kisi, "urun_" + alan, "urun", kod, {"eski": eski[alan], "yeni": deger})
            return eski

    # --- ürün araması vektörleri ---
    def urun_vektorleri(self) -> list[dict]:
        return self._calistir("SELECT kod, ozet, vektor FROM urun_vektorleri WHERE firma_id = ?", (self._f(),), getir="hepsi")

    def urun_vektoru_kaydet(self, kod: str, ozet: str, vektor: str) -> None:
        self._calistir("INSERT INTO urun_vektorleri (firma_id, kod, ozet, vektor, guncellendi) VALUES (?, ?, ?, ?, ?) "
                       "ON CONFLICT (firma_id, kod) DO UPDATE SET ozet = EXCLUDED.ozet, vektor = EXCLUDED.vektor, "
                       "guncellendi = EXCLUDED.guncellendi", (self._f(), kod, ozet, vektor, _simdi()))

    def urun_vektorlerini_sil(self, kodlar: list[str]) -> None:
        f = self._f()
        for i in range(0, len(kodlar), 200):
            parca = kodlar[i:i + 200]
            self._calistir(f"DELETE FROM urun_vektorleri WHERE firma_id = ? AND kod IN ({', '.join('?' * len(parca))})", (f, *parca))

    def bayiler(self) -> list[dict]:
        rows = self._calistir("SELECT * FROM bayiler WHERE firma_id = ? ORDER BY bayi_adi", (self._f(),), getir="hepsi")
        for r in rows:
            r.pop("firma_id", None)
            r["iskonto_orani"] = float(r["iskonto_orani"]); r["aktif"] = bool(r["aktif"])
        return rows

    def bayi_kaydet(self, b: dict) -> bool:
        """Bayiyi ekler ya da günceller. Kimliği (bayi_id) ilk kayıtta verilir ve bir daha değişmez."""
        f = self._f()
        with self.islem():
            vardi = self._calistir("SELECT 1 AS v FROM bayiler WHERE firma_id = ? AND telefon = ?", (f, b["telefon"]), getir="bir") is not None
            yetkili = ", yetkili = EXCLUDED.yetkili" if "yetkili" in b else ""   # sütunu olmayan eski Excel yetkiliyi silmesin
            self._calistir(
                "INSERT INTO bayiler (firma_id, telefon, bayi_adi, iskonto_orani, aktif, guncellendi, bayi_id, yetkili) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (firma_id, telefon) DO UPDATE SET bayi_adi = EXCLUDED.bayi_adi, iskonto_orani = EXCLUDED.iskonto_orani, "
                "aktif = EXCLUDED.aktif, guncellendi = EXCLUDED.guncellendi, bayi_id = COALESCE(bayiler.bayi_id, EXCLUDED.bayi_id)" + yetkili,
                (f, b["telefon"], b["bayi_adi"], b.get("iskonto_orani", 0), 1 if b.get("aktif", True) else 0, _simdi(),
                 secrets.token_hex(16), b.get("yetkili", "")))
            return not vardi

    # --- muhasebe bağlantıları (gizli alan şifreli metin olarak gelir, burada çözülmez)
    def muhasebe_baglantilari(self) -> list[dict]:
        rows = self._calistir("SELECT * FROM muhasebe_baglantilari WHERE firma_id = ? ORDER BY program", (self._f(),), getir="hepsi")
        for r in rows:
            r.pop("firma_id", None)
        return rows

    def muhasebe_kaydet(self, b: dict) -> None:
        self._calistir(
            "INSERT INTO muhasebe_baglantilari (firma_id, program, adres, kullanici, firma_kodu, gizli, guncellendi) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (firma_id, program) DO UPDATE SET adres = EXCLUDED.adres, kullanici = EXCLUDED.kullanici, "
            "firma_kodu = EXCLUDED.firma_kodu, gizli = EXCLUDED.gizli, guncellendi = EXCLUDED.guncellendi",
            (self._f(), b["program"], b["adres"], b["kullanici"], b["firma_kodu"], b["gizli"], _simdi()))

    def muhasebe_sil(self, program: str) -> None:
        self._calistir("DELETE FROM muhasebe_baglantilari WHERE firma_id = ? AND program = ?", (self._f(), program))

    def bayi_telefon_degistir(self, eski: str, yeni: str) -> None:
        self._calistir("UPDATE bayiler SET telefon = ?, guncellendi = ? WHERE firma_id = ? AND telefon = ?", (yeni, _simdi(), self._f(), eski))

    def mesaj_metinleri(self) -> dict[str, str]:
        return {r["anahtar"]: r["metin"] for r in self._calistir("SELECT anahtar, metin FROM mesaj_metinleri WHERE firma_id = ?",
                                                                 (self._f(),), getir="hepsi")}

    def mesaj_kaydet(self, anahtar: str, metin: str) -> None:
        self._calistir(
            "INSERT INTO mesaj_metinleri (firma_id, anahtar, metin, guncellendi) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (firma_id, anahtar) DO UPDATE SET metin = EXCLUDED.metin, guncellendi = EXCLUDED.guncellendi",
            (self._f(), anahtar, metin, _simdi()))

    def ayarlar(self) -> dict[str, str]:
        return {r["anahtar"]: r["deger"] for r in self._calistir("SELECT anahtar, deger FROM ayarlar WHERE firma_id = ?",
                                                                 (self._f(),), getir="hepsi")}

    def ayar_kaydet(self, degerler: dict[str, str]) -> None:
        f = self._f()
        for k, v in degerler.items():
            self._calistir(
                "INSERT INTO ayarlar (firma_id, anahtar, deger, guncellendi) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (firma_id, anahtar) DO UPDATE SET deger = EXCLUDED.deger, guncellendi = EXCLUDED.guncellendi",
                (f, k, str(v), _simdi()))

    def tum_verileri_sil(self) -> None:
        """Yalnız demo sıfırlaması için: bu firmanın işlem kaydı dışındaki bütün verisini siler."""
        f = self._f()
        with self._kilit:
            for t in ("siparis_talepleri", "siparisler", "stok_hareketleri", "denetim_kayitlari", "stok_yok_talepler", "taslaklar", "konusmalar", "islenen_mesajlar",
                      "urunler", "bayiler", "mesaj_metinleri", "ayarlar"):
                self._calistir(f"DELETE FROM {t} WHERE firma_id = ?", (f,))

    def katalog_bos_mu(self) -> bool:
        return self._calistir("SELECT COUNT(*) AS n FROM mesaj_metinleri WHERE firma_id = ?", (self._f(),), getir="bir")["n"] == 0
