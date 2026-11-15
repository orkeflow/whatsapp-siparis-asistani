"""Çok firmalı veritabanı katmanı: firma izolasyonu ve eski (sürüm 1) veritabanının kayıpsız taşınması."""
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.akis import Asistan
from app.depo import VARSAYILAN_FIRMA, Depo, FirmaSecilmedi
from app.katalog import Katalog, ornek_veri_yukle

TZ = ZoneInfo("Europe/Istanbul")
BAYI = "905301110001"
SEMA_V1 = (Path(__file__).parent / "veri" / "sema_v1_sqlite.sql").read_text(encoding="utf-8")


def _iki_firma():
    kok = Depo("sqlite:///:memory:", firma_id=None)
    for f in ("a-gida", "b-gida"):
        kok.firma_ekle(f, f.upper())
    a, b = kok.firma("a-gida"), kok.firma("b-gida")
    ornek_veri_yukle(a)
    ornek_veri_yukle(b)
    return kok, a, b


def _asistan(depo):
    return Asistan(Katalog(depo), depo, simdi=lambda: datetime(2026, 11, 5, 11, 0, tzinfo=TZ))


def test_firma_secilmeden_veri_okunamaz():
    kok = Depo("sqlite:///:memory:", firma_id=None)
    for islem in (kok.urunler, kok.bayiler, kok.siparisler, kok.ayarlar, kok.taslaklar, kok.bekleyen_konusmalar):
        with pytest.raises(FirmaSecilmedi):
            islem()
    with pytest.raises(FirmaSecilmedi):
        kok.firma("")


def test_ayni_urun_kodu_ve_bayi_iki_firmada_ayri():
    _, a, b = _iki_firma()
    u = a.urun_al("MAK-SPG")
    a.urun_kaydet({**u, "fiyat": 999.0, "stok": 7})
    assert b.urun_al("MAK-SPG")["fiyat"] != 999.0
    a.bayi_kaydet({"telefon": BAYI, "bayi_adi": "A'nın bayisi", "iskonto_orani": 10})
    b.bayi_kaydet({"telefon": BAYI, "bayi_adi": "B'nin bayisi", "iskonto_orani": 0})
    assert {x["bayi_adi"] for x in a.bayiler() if x["telefon"] == BAYI} == {"A'nın bayisi"}
    assert {x["bayi_adi"] for x in b.bayiler() if x["telefon"] == BAYI} == {"B'nin bayisi"}
    a.ayar_kaydet({"firma_adi": "A Gıda"})
    assert b.ayarlar().get("firma_adi") != "A Gıda"
    a.mesaj_kaydet("kayitsiz", "A metni")
    assert b.mesaj_metinleri()["kayitsiz"] != "A metni"


def test_siparisler_taslaklar_konusmalar_firmaya_ozel():
    _, a, b = _iki_firma()
    a.bayi_kaydet({"telefon": BAYI, "bayi_adi": "Ortak Bayi", "iskonto_orani": 0})
    b.bayi_kaydet({"telefon": BAYI, "bayi_adi": "Ortak Bayi", "iskonto_orani": 0})
    asa, asb = _asistan(a), _asistan(b)
    asa.mesaj_isle(BAYI, "5 koli spagetti", "m1")
    asa.mesaj_isle(BAYI, "onay", "m2")
    # aynı WhatsApp mesaj kimliği başka firmada yeni sayılır, B'nin konuşması A'dan etkilenmez
    assert b.konusma_al(BAYI) == ("BOS", {})
    asb.mesaj_isle(BAYI, "2 koli spagetti", "m1")
    asb.mesaj_isle(BAYI, "onay", "m2")
    sa, sb = a.siparisler(), b.siparisler()
    assert len(sa) == 1 and len(sb) == 1
    # numaralar firmaya göre ayrı sayılır
    assert sa[0]["siparis_no"] == sb[0]["siparis_no"]
    assert sa[0]["kalemler"][0]["miktar"] == 5 and sb[0]["kalemler"][0]["miktar"] == 2
    no = sa[0]["siparis_no"]
    # B, A'nın siparişini aynı numarayla değiştiremez (kendi siparişini değiştirir)
    b.siparis_durum_degistir(no, "iptal")
    assert a.siparis_al(no)["durum"] != "iptal"
    # taslaklar: A'nın taslağı B'den görünmez ve güncellenmez
    tid = a.taslak_ekle(BAYI, "gizli", "bayi_cevap", "bekliyor")
    assert b.taslak_al(tid) is None
    assert b.taslak_guncelle(tid, "iptal") is False
    assert a.taslak_al(tid)["durum"] == "bekliyor"
    assert all(t["id"] != tid for t in b.taslaklar())


def test_stok_dusumu_yalniz_kendi_firmasinda():
    _, a, b = _iki_firma()
    stok_b = b.urun_al("MAK-SPG")["stok"]
    a.siparis_kaydet({"sepet_hash": "h1", "gun": "2026-11-05", "tarih": "2026-11-05T11:00", "telefon": BAYI, "bayi_adi": "x",
                      "kalemler": [{"kod": "MAK-SPG", "miktar": 3}], "ara_toplam": 1, "iskonto_orani": 0, "iskonto": 0,
                      "toplam": 1, "durum": "alindi"})
    assert b.urun_al("MAK-SPG")["stok"] == stok_b


def test_loglar_firmaya_ve_sisteme_ayri():
    kok, a, b = _iki_firma()
    a.log("deneme", "x", hata="A hatası")
    kok.log("sistem", "y", hata="sistem hatası")
    assert [h["hata"] for h in a.son_hatalar()] == ["A hatası"]
    assert b.son_hatalar() == []
    assert [h["hata"] for h in kok.son_hatalar()] == ["sistem hatası"]
    assert a.log_var_mi("deneme", "x") is False  # hatalı kayıt sayılmaz
    a.log("icmal", "2026-11-05", {"ok": 1})
    assert a.log_var_mi("icmal", "2026-11-05") and not b.log_var_mi("icmal", "2026-11-05")


def test_tum_verileri_sil_yalniz_kendi_firmasini_siler():
    _, a, b = _iki_firma()
    a.tum_verileri_sil()
    assert a.urunler() == [] and len(b.urunler()) > 0


def test_kullanici_ve_firma_kayitlari():
    kok, _, _ = _iki_firma()
    kid = kok.kullanici_ekle("a-gida", "Patron@A.com ", "ozet", "firma")
    k = kok.kullanici_eposta("patron@a.com")
    assert k["id"] == kid and k["firma_id"] == "a-gida" and k["sifre_degismeli"] is True and k["oturum_surumu"] == 1
    kok.kullanici_sifre_yaz(kid, "yeni", sifre_degismeli=False)
    k = kok.kullanici_al(kid)
    assert k["sifre_ozeti"] == "yeni" and k["sifre_degismeli"] is False and k["oturum_surumu"] == 2
    with pytest.raises(Exception):
        kok.kullanici_ekle("b-gida", "patron@a.com", "x", "firma")  # aynı e-posta iki kez olmaz
    kok.firma_guncelle("a-gida", kapso_numara_id="111")
    assert kok.firma_numaradan("111")["id"] == "a-gida" and kok.firma_numaradan("222") is None
    with pytest.raises(ValueError):
        kok.firma_guncelle("a-gida", id="b-gida")
    assert kok.firma_ekle("a-gida", "tekrar") is False


def _v1_veritabani(yol):
    con = sqlite3.connect(yol)
    con.executescript(SEMA_V1)
    con.execute("INSERT INTO urunler (kod, ad, birim, fiyat, stok, guncellendi) VALUES ('U1', 'Un', 'çuval', 100, 50, 't')")
    con.execute("INSERT INTO bayiler (telefon, bayi_adi, iskonto_orani, guncellendi) VALUES (?, 'Eski Bayi', 5, 't')", (BAYI,))
    con.execute("INSERT INTO siparisler (siparis_no, gun, tarih, telefon, bayi_adi, kalemler, ara_toplam, iskonto_orani, iskonto, "
                "toplam, durum, sepet_hash) VALUES ('SP-261105-001', '2026-11-05', 't', ?, 'Eski Bayi', ?, 100, 5, 5, 95, 'alindi', 'h1')",
                (BAYI, json.dumps([{"kod": "U1", "miktar": 1}])))
    con.execute("INSERT INTO taslaklar (tarih, alici, metin, tur, durum, butonlar) VALUES ('t', ?, 'eski taslak', 'bayi_cevap', 'bekliyor', NULL)", (BAYI,))
    con.execute("INSERT INTO islem_log (tarih, adim, girdi) VALUES ('t', 'icmal', '2026-11-04')")
    con.execute("INSERT INTO ayarlar (anahtar, deger, guncellendi) VALUES ('firma_adi', 'Eski Firma', 't')")
    con.execute("INSERT INTO mesaj_metinleri (anahtar, metin, guncellendi) VALUES ('kayitsiz', 'eski metin', 't')")
    con.execute("INSERT INTO islenen_mesajlar (mesaj_id, alindi) VALUES ('wamid.1', 't')")
    con.execute("INSERT INTO konusmalar (telefon, durum, veri, guncellendi) VALUES (?, 'ONAY', '{\"sepet\": []}', 't')", (BAYI,))
    con.execute("INSERT INTO muhasebe_baglantilari (program, adres, kullanici, firma_kodu, gizli, guncellendi) VALUES ('logo', 'a', 'k', 'f', 'g', 't')")
    con.execute("INSERT INTO stok_yok_talepler (gun, tarih, telefon, urun_kodu, urun_adi) VALUES ('2026-11-05', 't', ?, 'U1', 'Un')", (BAYI,))
    con.commit()
    sayilar = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
               ("urunler", "bayiler", "siparisler", "taslaklar", "islem_log", "ayarlar", "mesaj_metinleri",
                "islenen_mesajlar", "konusmalar", "muhasebe_baglantilari", "stok_yok_talepler")}
    con.close()
    return sayilar


def test_eski_veritabani_kayipsiz_tasinir_ve_iki_kez_acilabilir(tmp_path):
    yol = tmp_path / "v1.db"
    once = _v1_veritabani(yol)
    for _ in range(2):  # ikinci açılış bir şey bozmamalı
        depo = Depo(f"sqlite:///{yol}")
        assert depo.firma_id == VARSAYILAN_FIRMA
        assert depo.urun_al("U1")["stok"] == 50
        assert depo.bayiler()[0]["bayi_adi"] == "Eski Bayi"
        assert depo.siparis_al("SP-261105-001")["toplam"] == 95
        assert depo.taslaklar()[0]["metin"] == "eski taslak"
        assert depo.log_var_mi("icmal", "2026-11-04")
        assert depo.ayarlar()["firma_adi"] == "Eski Firma"
        assert depo.mesaj_yeni_mi("wamid.1") is False
        assert depo.konusma_al(BAYI)[0] == "ONAY"
        assert depo.muhasebe_baglantilari()[0]["program"] == "logo"
        assert depo.stok_yok_talepler("2026-11-05")[0]["urun_kodu"] == "U1"
    con = sqlite3.connect(yol)
    sonra = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in once}
    assert sonra == once
    assert con.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE '%_eski'").fetchone()[0] == 0
    # yeni sipariş eski numaranın devamından gelir, sıra id'leri çakışmaz
    depo.siparis_kaydet({"sepet_hash": "h2", "gun": "2026-11-05", "tarih": "t2", "telefon": BAYI, "bayi_adi": "x",
                         "kalemler": [{"kod": "U1", "miktar": 1}], "ara_toplam": 1, "iskonto_orani": 0, "iskonto": 0,
                         "toplam": 1, "durum": "alindi"})
    assert {s["siparis_no"] for s in depo.siparisler()} == {"SP-261105-001", "SP-261105-002"}
    assert depo.taslak_ekle(BAYI, "yeni", "bayi_cevap", "bekliyor") > 1
