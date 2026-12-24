"""Gerçek Postgres'te Row Level Security ve sürüm 1 → 2 göçü.

TEST_PG_ADMIN_URL tanımlı değilse atlanır (yerel testler SQLite ile çalışır). Tanımlıysa o sunucuda geçici
iki veritabanı (rls_test_*, goc_test_*) ve geçici bir uygulama rolü açar, iş bitince hepsini siler.
Asla canlı veritabanına yönlendirilmemeli: yalnız geliştirme Postgres'i.
"""
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pg8000.dbapi
import pytest

from app.depo import VERI_TABLOLARI, Depo, _baglanti_bilgisi, _pg_baglan

ADMIN = os.getenv("TEST_PG_ADMIN_URL", "")
pytestmark = pytest.mark.skipif(not ADMIN.startswith("postgres"), reason="TEST_PG_ADMIN_URL yok")
EK = secrets.token_hex(3)


def _url(temel: str, veritabani: str, kullanici: str | None = None, sifre: str | None = None) -> str:
    u = urlparse(temel)
    ag = u.netloc.split("@", 1)[1]
    kimlik = f"{kullanici}:{sifre}" if kullanici else u.netloc.split("@", 1)[0]
    return urlunparse(u._replace(netloc=f"{kimlik}@{ag}", path=f"/{veritabani}"))


def _yonetici_komut(*komutlar):
    con = _pg_baglan(_baglanti_bilgisi(ADMIN))
    con.autocommit = True
    try:
        cur = con.cursor()
        for k in komutlar:
            cur.execute(k)
    finally:
        con.close()


@pytest.fixture(scope="module")
def rls():
    vt, rol, sifre = f"rls_test_{EK}", f"rls_test_uygulama_{EK}", secrets.token_urlsafe(18)
    _yonetici_komut(f"CREATE DATABASE {vt}")
    try:
        kok = Depo(_url(ADMIN, vt, rol, sifre), firma_id=None, yonetici_url=_url(ADMIN, vt), rls=True)
        kok.rls_dogrula()
        yield kok, _url(ADMIN, vt, rol, sifre), _url(ADMIN, vt)
        kok._b.con.close()
    finally:
        _yonetici_komut(f"DROP DATABASE IF EXISTS {vt} WITH (FORCE)", f"DROP ROLE IF EXISTS {rol}")


def _ham(url):
    return _pg_baglan(_baglanti_bilgisi(url))


def _doldur(kok):
    for f in ("a", "b"):
        if kok.firma_ekle(f, f.upper()):
            d = kok.firma(f)
            d.urun_kaydet({"kod": "U1", "ad": f"{f} un", "birim": "çuval", "fiyat": 10, "stok": 5})
            d.bayi_kaydet({"telefon": "905301110001", "bayi_adi": f"{f} bayi"})
            d.ayar_kaydet({"firma_adi": f})
            d.mesaj_kaydet("kayitsiz", f)
            d.taslak_ekle("90", f, "bayi_cevap", "bekliyor")
            d.konusma_kaydet("905301110001", "BOS", {})
            d.mesaj_yeni_mi(f"w-{f}")
            d.stok_yok_ekle("2026-11-05", "90", "x", {"kod": "U1", "ad": "un"}, 1, 0)
            d.muhasebe_kaydet({"program": "logo", "adres": "a", "kullanici": "k", "firma_kodu": "f", "gizli": "g"})
            d.siparis_kaydet({"sepet_hash": f"h-{f}", "gun": "2026-11-05", "tarih": "t", "telefon": "90", "bayi_adi": "x",
                              "kalemler": [{"kod": "U1", "miktar": 1}], "ara_toplam": 1, "iskonto_orani": 0, "iskonto": 0,
                              "toplam": 1, "durum": "alindi"})
            d.log("deneme", f)
            d.bulgu_yaz("iz1", "kod_hatasi", "KeyError", "x", "2026-11-05T10:00:00")
            d.takilan_ekle("90", "m", f"w-{f}", "iz1", "2026-11-05T10:00:00", "2026-11-05T10:05:00")
            d.urun_vektoru_kaydet("U1", "o", "[]")
            d.telegram_bagla(f"tg-{f}", "1", "905301110001")
            d.hata_bildirimi_ekle("x", "diger", None, f, None, {}, "2026-11-05T10:00:00")
            d.denetim(None, "deneme", "urun", "U1")
            d.talep_ekle({"siparis_no": "SP-X", "telefon": "90", "bayi_adi": "B", "surum": 1}, "iptal")
            d._calistir("INSERT INTO stok_hareketleri (firma_id, tarih, kod, onceki, sonraki, degisim, sebep, kisi) "
                        "VALUES (?, 't', 'U1', 5, 4, -1, 'elle', 'x')", (f,))
    kok.log("sistem", "s")
    kok.bulgu_yaz("iz-sistem", "kod_hatasi", "KeyError", "x", "2026-11-05T10:00:00")


def test_her_veri_tablosunda_rls_acik_ve_zorunlu(rls):
    kok, uygulama, yonetici = rls
    con = _ham(yonetici)
    cur = con.cursor()
    cur.execute("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'")
    durum = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    cur.execute("SELECT tablename FROM pg_policies WHERE schemaname = 'public' AND policyname = 'firma_izolasyonu'")
    politikali = {r[0] for r in cur.fetchall()}
    con.close()
    for t in VERI_TABLOLARI:
        assert durum[t] == (True, True), t
        assert t in politikali, t
    # firma verisi tutan ama listede unutulmuş tablo olmamalı
    kimlik = {"firmalar", "kullanicilar", "sema_surumu", "silinen_firmalar"}
    assert set(durum) - kimlik == set(VERI_TABLOLARI)


def test_uygulama_rolu_rls_atlayamaz_ve_sema_degistiremez(rls):
    kok, uygulama, _ = rls
    con = _ham(uygulama)
    cur = con.cursor()
    cur.execute("SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user")
    assert cur.fetchone() == [False, False, False, False]
    con.commit()
    for komut in ("CREATE TABLE sizinti (x int)", "ALTER TABLE urunler DISABLE ROW LEVEL SECURITY",
                  "DROP POLICY firma_izolasyonu ON urunler", "DROP TABLE firmalar",
                  "DROP TRIGGER firma_kilidi ON firmalar", "DELETE FROM sema_surumu"):
        with pytest.raises(pg8000.dbapi.DatabaseError):
            cur.execute(komut)
        con.rollback()
    # row_security kapatılırsa RLS'li tabloyu okumak hata verir (atlamak yerine)
    cur.execute("SET row_security = off")
    with pytest.raises(pg8000.dbapi.DatabaseError):
        cur.execute("SELECT COUNT(*) FROM urunler")
    con.rollback()
    con.close()


def test_firma_ayarlanmadan_hicbir_satir_gorunmez(rls):
    kok, uygulama, _ = rls
    _doldur(kok)
    con = _ham(uygulama)
    cur = con.cursor()
    for t in VERI_TABLOLARI:
        cur.execute(f"SELECT COUNT(*) FROM {t} WHERE firma_id IS NOT NULL")
        assert cur.fetchone()[0] == 0, t
    con.rollback()
    con.close()


def test_toplu_yukleme_tek_tek_kayitla_ayni(rls):
    """Excel yüklemesinin çok satırlı yolu, tek kayıt yoluyla aynı sonucu ve aynı stok hareketini bırakır."""
    kok, *_ = rls
    urunler = [{"kod": f"T{i}", "ad": f"ürün {i}", "birim": "koli", **({"fiyat": i + .5} if i % 2 else {}),
                **({"stok": None if i % 5 == 0 else i} if i % 3 else {}), **({"kritik_stok": 2} if i % 4 else {})} for i in range(600)]
    bayiler = [{"telefon": f"90530{i:07d}", "bayi_adi": f"b{i}", "iskonto_orani": i % 7, **({"yetkili": "y"} if i % 2 else {})} for i in range(300)]
    sonuc = []
    for f in ("toplu", "tek"):
        kok.firma_ekle(f, f)
        d = kok.firma(f)
        for i in range(0, 600, 7):
            d.urun_kaydet({"kod": f"T{i}", "ad": "eski", "birim": "kg", "fiyat": 9, "stok": 9, "grup": "g", "kritik_stok": 1})
        for i in range(0, 300, 7):
            d.bayi_kaydet({"telefon": f"90530{i:07d}", "bayi_adi": "eski", "yetkili": "eski"})
        eklenen = ((d.urunler_toplu(urunler), d.bayiler_toplu(bayiler)) if f == "toplu"
                   else (sum(d.urun_kaydet(u, None, "excel") for u in urunler), sum(d.bayi_kaydet(b) for b in bayiler)))
        sonuc.append((eklenen, [{k: v for k, v in u.items() if k not in ("firma_id", "guncellendi")} for u in d.urunler()],
                      sorted((b["telefon"], b["bayi_adi"], b["iskonto_orani"], b["yetkili"], bool(b["bayi_id"])) for b in d.bayiler()),
                      [[(h["onceki"], h["sonraki"], h["degisim"], h["sebep"]) for h in d.stok_hareketleri(f"T{i}")] for i in range(0, 600, 7)]))
    assert sonuc[0] == sonuc[1]


def test_firma_yalniz_kendi_satirlarini_gorur_degistirir(rls):
    kok, uygulama, _ = rls
    _doldur(kok)
    con = _ham(uygulama)
    cur = con.cursor()
    cur.execute("SELECT set_config('app.firma_id', 'a', false)")
    for t in VERI_TABLOLARI:
        cur.execute(f"SELECT DISTINCT firma_id FROM {t}")
        assert [r[0] for r in cur.fetchall()] == ["a"], t
    # B'nin satırları değiştirilemez, silinemez (0 satır etkilenir)
    for t in ("urunler", "bayiler", "siparisler", "taslaklar", "ayarlar"):
        cur.execute(f"UPDATE {t} SET firma_id = firma_id WHERE firma_id = 'b'")
        assert cur.rowcount == 0, t
        cur.execute(f"DELETE FROM {t} WHERE firma_id = 'b'")
        assert cur.rowcount == 0, t
    con.commit()
    # B adına satır yazılamaz, kendi satırı B'ye taşınamaz
    for komut in ("INSERT INTO ayarlar (firma_id, anahtar, deger, guncellendi) VALUES ('b', 'x', 'y', 't')",
                  "UPDATE urunler SET firma_id = 'b' WHERE kod = 'U1'",
                  "INSERT INTO islem_log (firma_id, tarih, adim) VALUES ('b', 't', 'x')"):
        with pytest.raises(pg8000.dbapi.DatabaseError):
            cur.execute(komut)
        con.rollback()
        cur.execute("SELECT set_config('app.firma_id', 'a', false)")
    con.close()
    # uygulama katmanı da aynı sonucu verir
    b = kok.firma("b")
    assert b.urun_al("U1")["ad"] == "b un" and len(b.siparisler()) == 1


def test_sistem_logu_yalniz_firma_secilmemis_baglamda(rls):
    kok, uygulama, _ = rls
    _doldur(kok)
    assert {h["adim"] for h in kok._calistir("SELECT adim FROM islem_log", getir="hepsi")} == {"sistem"}
    assert {h["adim"] for h in kok.firma("a")._calistir("SELECT adim FROM islem_log", getir="hepsi")} == {"deneme"}


def test_ayar_bir_islemden_digerine_sizmaz(rls):
    """set_config(..., true) yalnız o işlem için: commit'ten sonra aynı bağlantıda firma boştur."""
    kok, uygulama, _ = rls
    _doldur(kok)
    kok.firma("a").urunler()
    r = kok._calistir("SELECT COUNT(*) AS n FROM urunler", getir="bir")
    assert r["n"] == 0


@pytest.fixture
def goc_vt():
    vt = f"goc_test_{EK}"
    _yonetici_komut(f"CREATE DATABASE {vt}")
    try:
        yield _url(ADMIN, vt)
    finally:
        _yonetici_komut(f"DROP DATABASE IF EXISTS {vt} WITH (FORCE)")


def test_postgres_eski_veritabani_kayipsiz_tasinir(goc_vt):
    con = _ham(goc_vt)
    cur = con.cursor()
    for k in [k for k in (Path(__file__).parent / "veri" / "sema_v1_pg.sql").read_text(encoding="utf-8").split(";") if k.strip()]:
        cur.execute(k)
    cur.execute("INSERT INTO urunler (kod, ad, birim, fiyat, stok, guncellendi) VALUES ('U1', 'Un', 'çuval', 100, 50, 't')")
    cur.execute("INSERT INTO bayiler (telefon, bayi_adi, guncellendi) VALUES ('905301110001', 'Eski Bayi', 't')")
    for i in (1, 2):
        cur.execute(f"INSERT INTO siparisler (siparis_no, gun, tarih, telefon, bayi_adi, kalemler, ara_toplam, iskonto_orani, iskonto, "
                    f"toplam, durum, sepet_hash) VALUES ('SP-261105-00{i}', '2026-11-05', 't', '90', 'b', "
                    f"'{json.dumps([{'kod': 'U1', 'miktar': 1}])}', 1, 0, 0, 1, 'alindi', 'h{i}')")
    cur.execute("ALTER TABLE taslaklar ADD COLUMN IF NOT EXISTS butonlar TEXT")
    cur.execute("ALTER TABLE taslaklar ADD COLUMN IF NOT EXISTS ek TEXT")
    cur.execute("INSERT INTO taslaklar (tarih, alici, metin, tur, durum) VALUES ('t', '90', 'eski', 'bayi_cevap', 'bekliyor')")
    cur.execute("INSERT INTO islem_log (tarih, adim, girdi) VALUES ('t', 'icmal', '2026-11-04')")
    cur.execute("INSERT INTO ayarlar (anahtar, deger, guncellendi) VALUES ('firma_adi', 'Eski', 't')")
    cur.execute("INSERT INTO islenen_mesajlar (mesaj_id, alindi) VALUES ('wamid.1', 't')")
    con.commit()
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    eskiler = {r[0] for r in cur.fetchall()}
    tablolar = [t for t in VERI_TABLOLARI if t in eskiler]  # sonradan eklenen tablolar eski veritabanında yoktur
    assert {"siparisler", "urunler", "bayiler", "taslaklar"} <= set(tablolar)
    once = {}
    for t in tablolar:
        cur.execute(f"SELECT COUNT(*) FROM {t}")
        once[t] = cur.fetchone()[0]
    con.close()
    for _ in range(2):  # iki kez açmak güvenli
        d = Depo(goc_vt)
        assert d.urun_al("U1")["stok"] == 50 and d.bayiler()[0]["bayi_adi"] == "Eski Bayi"
        assert len(d.siparisler()) == 2 and d.taslaklar()[0]["metin"] == "eski"
        assert d.log_var_mi("icmal", "2026-11-04") and d.mesaj_yeni_mi("wamid.1") is False
        d._b.con.close()
    con = _ham(goc_vt)
    cur = con.cursor()
    sonra = {}
    for t in tablolar:
        cur.execute(f"SELECT COUNT(*) FROM {t}")
        sonra[t] = cur.fetchone()[0]
    con.close()
    once["islem_log"] = sonra["islem_log"]  # açılışta yeni log satırı yazılabilir
    assert sonra == once
    # sıra numaraları devam eder, yeni firma aynı ürün koduyla kayıt açabilir
    d = Depo(goc_vt)
    assert d.taslak_ekle("90", "yeni", "bayi_cevap", "bekliyor") > 1
    d.firma_ekle("baska", "Başka")
    d.firma("baska").urun_kaydet({"kod": "U1", "ad": "Başka un", "birim": "çuval"})
    assert d.urun_al("U1")["ad"] == "Un"
    d._b.con.close()


def test_firma_silme_rls_ile_yalniz_o_firmayi_siler(rls):
    """Uygulama rolüyle silme: aktif firma ve test firması veritabanında reddedilir; durdurulan firmanın bütün satırları
    tek işlemde gider, diğer firmanın hiçbir satırı değişmez. Deneme başlangıcı bir kez yazılınca değişmez."""
    kok, _, _ = rls
    _doldur(kok)
    kok.firma_ekle("orkeflow-test", "Test")
    b_once = kok.firma_sayimlari("b")
    for fid in ("a", "orkeflow-test"):
        with pytest.raises(Exception):
            kok.firma_sil(fid, "test")  # aktif firma / korunan firma
    assert kok.firma_al("a") is not None and kok.firma_sayimlari("a")["urunler"] == 1
    kok.firma_guncelle("a", durum="durduruldu")
    kok.firma_guncelle("orkeflow-test", durum="durduruldu")
    with pytest.raises(Exception):
        kok.firma_sil("orkeflow-test", "test")
    sayim = kok.firma_sil("a", "test")
    assert sayim["urunler"] == 1 and sayim["siparisler"] == 1
    assert kok.firma_al("a") is None and all(n == 0 for n in kok.firma_sayimlari("a").values())
    assert kok.firma_sayimlari("b") == b_once and kok.silinmis_mi("a")
    kok.firma_ekle("c", "C", plan="baslamadi")
    assert kok.deneme_baslat("c", "2026-11-17T10:00:00", "2026-12-01T10:00:00") is True
    assert kok.deneme_baslat("c", "2026-11-18T10:00:00", "2026-12-02T10:00:00") is False
    with pytest.raises(Exception):
        kok._calistir("UPDATE firmalar SET deneme_baslangic = NULL WHERE id = 'c'")
    assert kok.firma_al("c")["deneme_baslangic"] == "2026-11-17T10:00:00"


def _sahte_baglam(depo):
    """Servisin istediği üç parça; mesaj hattı bağlı değil (haberler taslakta bekler)."""
    from types import SimpleNamespace
    from app.katalog import Katalog
    from app.mesajlasma import Postaci
    k = Katalog(depo)
    return SimpleNamespace(depo=depo, katalog=k, postaci=Postaci(SimpleNamespace(YONETICI_TELEFON=""), k, depo, None))


def _pg_siparisi(d, ek, miktar=10, durum="kontrol_bekliyor"):
    b = d.bayiler()[0]
    k = [{"kod": "U1", "ad": "Un", "birim": "çuval", "miktar": miktar, "fiyat": 10, "tutar": 10 * miktar}]
    return d.siparis_kaydet({"sepet_hash": ek, "gun": "2026-12-24", "tarih": "2026-12-24 10:00", "telefon": b["telefon"], "bayi_adi": b["bayi_adi"],
                             "kalemler": k, "ara_toplam": 10 * miktar, "iskonto_orani": 0, "iskonto": 0, "toplam": 10 * miktar, "durum": durum})[0], b


def test_siparis_yolculugu_postgreste(rls):
    from app import sorgular
    from app.depo import Kisi
    from app.siparis_servisi import IslemHatasi, SiparisServisi
    kok, *_ = rls
    kok.firma_ekle("yol", "Yol")
    d, kisi = kok.firma("yol"), Kisi("Ali", "firma")
    d.urun_kaydet({"kod": "U1", "ad": "Un", "birim": "çuval", "fiyat": 10, "stok": 100})
    d.bayi_kaydet({"telefon": "905301110001", "bayi_adi": "B"})
    d.ayar_kaydet({"toptanci_telefon": "905321234567"})
    s = SiparisServisi(_sahte_baglam(d))
    no, b = _pg_siparisi(d, "y1")
    s.bayi_duzenle(no, b, 1, {"U1": 12.0})
    with pytest.raises(IslemHatasi):
        s.bayi_duzenle(no, b, 2, {"U1": 101.0})   # stok yetmez: hiçbir şey yazılmaz
    assert d.siparis_al(no)["surum"] == 2 and d.urun_al("U1")["stok"] == 88
    s.karar(no, "onay", "", kisi, 2)
    t = s.talep_ac(no, b, "duzenleme", 3, {"U1": 15.0})["talep"]
    with pytest.raises(IslemHatasi):
        s.talep_ac(no, b, "duzenleme", 3, {"U1": 16.0})   # tek açık talep
    assert [x["siparis_no"] for x in sorgular.siparis_listesi(d, {"talep": True})["siparisler"]] == [no]
    s.talep_karari(t["id"], True, kisi)
    assert d.siparis_al(no)["toplam"] == 150 and d.urun_al("U1")["stok"] == 85
    s.ilerlet(no, "hazir", 4, kisi, True)
    s.ilerlet(no, "yolda", 5, kisi, True)
    s.teslim_al(no, b, 6)
    x = d.siparis_al(no)
    assert x["durum"] == "teslim" and x["teslim_kaynagi"] == "bayi" and d.urun_al("U1")["stok"] == 85
    assert d.siparis_sayfasi(("teslim",), 5, 0, b)[1] == 1 and d.tekrar_denenecekler("2099") and d.acik_talep_sayisi() == 0


def test_iki_ayri_baglantidan_ayni_anda_islem(rls):
    """Panel ve Telegram iki ayrı sunucuda olsa bile: onay, bayi iptali ve düzenlemesi aynı anda gelince yalnız biri geçer."""
    import threading
    from app.depo import Kisi
    from app.siparis_servisi import IslemHatasi, SiparisServisi, SurumCakismasi
    kok, uygulama, yonetici = rls
    kok.firma_ekle("yaris", "Yarış")
    d = kok.firma("yaris")
    d.urun_kaydet({"kod": "U1", "ad": "Un", "birim": "çuval", "fiyat": 10, "stok": 1000})
    d.bayi_kaydet({"telefon": "905301110001", "bayi_adi": "B"})
    ayri = [Depo(uygulama, firma_id=None, yonetici_url=yonetici, rls=True) for _ in range(3)]
    servisler = [SiparisServisi(_sahte_baglam(k.firma("yaris"))) for k in ayri]
    try:
        beklenen = 1000.0
        for tur in range(8):
            no, b = _pg_siparisi(d, f"r{tur}")
            isler = [lambda s: s.karar(no, "onay", "", Kisi("P", "firma"), 1), lambda s: s.bayi_iptal(no, b, 1), lambda s: s.bayi_duzenle(no, b, 1, {"U1": 20.0})]
            gecen, baska, kapi = [], [], threading.Barrier(3)

            def calis(i):
                kapi.wait()
                try:
                    isler[i](servisler[i]); gecen.append(i)
                except (IslemHatasi, SurumCakismasi):
                    pass
                except Exception as e:
                    baska.append(repr(e))
            ipler = [threading.Thread(target=calis, args=(i,)) for i in range(3)]
            [t.start() for t in ipler]; [t.join(20) for t in ipler]
            assert len(gecen) == 1 and not baska, (gecen, baska)
            beklenen -= {0: 10, 1: 0, 2: 20}[gecen[0]]
            assert d.siparis_al(no)["surum"] == 2 and d.urun_al("U1")["stok"] == beklenen
    finally:
        [k._b.con.close() for k in ayri]


YEDEK = os.getenv("TEST_YEDEK", "")


@pytest.mark.skipif(not YEDEK, reason="TEST_YEDEK yok")
def test_canli_yedegi_son_surume_kayipsiz_tasinir():
    """Canlının yedeği geçici bir veritabanına yüklenir, uygulama canlıdaki gibi (RLS rolü + yönetici adresi) açılır:
    satır sayıları aynı kalır, yalnız sütun eklenir, planı olmayan firmalar süresiz olur, numaralar ve Kapso müşteri
    kayıtları değişmez, numarası olan firmalar 'bagli' sayılır."""
    from app.depo import SEMA_SURUMU
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "araclar"))
    from yedek_al import yukle
    vt, rol, sifre = f"yedek_test_{EK}", f"yedek_test_uygulama_{EK}", secrets.token_urlsafe(18)
    _yonetici_komut(f"CREATE DATABASE {vt}")
    try:
        yukle(YEDEK, _url(ADMIN, vt))
        yedek = json.loads(Path(YEDEK).read_text(encoding="utf-8"))["tablolar"]
        sut = [c["ad"] for c in yedek["firmalar"]["sutunlar"]]
        firmalar_once = {r[0]: dict(zip(sut, r)) for r in yedek["firmalar"]["satirlar"]}
        for _ in range(2):  # iki kez açmak güvenli
            kok = Depo(_url(ADMIN, vt, rol, sifre), firma_id=None, yonetici_url=_url(ADMIN, vt), rls=True)
            kok.rls_dogrula()
            for f in kok.firmalar():
                once = firmalar_once[f["id"]]
                assert f["plan"] == (once.get("plan") or "suresiz")
                assert f["kapso_numara_id"] == once["kapso_numara_id"] and f["kapso_musteri_id"] == once["kapso_musteri_id"]
                assert f["baglanti_durumu"] == (once.get("baglanti_durumu") or ("bagli" if once["kapso_numara_id"] else None))
                assert f["deneme_bitis"] == once.get("deneme_bitis")
                assert f["deneme_baslangic"] == (once.get("deneme_baslangic") or (once["olusturuldu"] if f["plan"] == "deneme" else None))
            assert all(k["iki_asama_acik"] is False for k in kok.kullanicilar())
            kok._b.con.close()
        con = _ham(_url(ADMIN, vt))
        cur = con.cursor()
        for t, v in yedek.items():
            cur.execute(f"SELECT COUNT(*) FROM {t}")
            beklenen = len(v["satirlar"]) + (1 if t == "sema_surumu" else 0)  # yalnız yeni sürüm satırı eklenir
            if t != "islem_log":  # açılışta yeni log satırı yazılabilir
                assert cur.fetchone()[0] == beklenen, t
        cur.execute("SELECT MAX(surum) FROM sema_surumu")
        assert cur.fetchone()[0] == SEMA_SURUMU
        con.close()
    finally:
        _yonetici_komut(f"DROP DATABASE IF EXISTS {vt} WITH (FORCE)", f"DROP ROLE IF EXISTS {rol}")
