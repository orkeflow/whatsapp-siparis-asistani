import importlib
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "musteri-sifre")
    monkeypatch.setenv("TEST_UCU_ACIK", "evet")
    monkeypatch.setenv("GONDERIM_YOLU", "meta")
    monkeypatch.setenv("WHATSAPP_TOKEN", "")
    import app.main as main
    main = importlib.reload(main)
    return TestClient(main.app, base_url="https://test")


def test_girissiz_panel_giris_sayfasina_yonlenir(istemci):
    r = istemci.get("/panel", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/giris"
    assert istemci.get("/panel/veri").status_code == 401
    assert "Sipariş paneline giriş" in istemci.get("/giris").text


def test_musteri_girer_paneli_gorur_test_ucunu_kullanamaz(istemci):
    r = istemci.post("/giris", data={"sifre": "musteri-sifre"}, follow_redirects=False)
    assert r.status_code == 303 and "siparis_oturum" in r.headers["set-cookie"]
    assert "httponly" in r.headers["set-cookie"].lower() and "secure" in r.headers["set-cookie"].lower()
    v = istemci.get("/panel/veri").json()
    assert v["rol"] == "musteri"
    assert istemci.post("/test/mesaj", json={"telefon": "905301110001", "metin": "5 koli spagetti"}).status_code == 403


def test_yonetici_test_ucunu_kullanir(istemci):
    istemci.post("/giris", data={"sifre": "yonetici-sifre"})
    assert istemci.get("/panel/veri").json()["rol"] == "yonetici"
    assert istemci.post("/test/mesaj", json={"telefon": "905301110001", "metin": "5 koli spagetti"}).status_code == 200


def test_yanlis_sifre_ve_deneme_siniri(istemci):
    for _ in range(8):
        assert istemci.post("/giris", data={"sifre": "yanlis"}).status_code == 401
    assert istemci.post("/giris", data={"sifre": "musteri-sifre"}).status_code == 429


def test_sahte_cerez_reddedilir_ve_cikis(istemci):
    istemci.cookies.set("siparis_oturum", "eyJyIjoieW9uZXRpY2kiLCJiIjo5OTk5OTk5OTk5fQ==.sahte")
    assert istemci.get("/panel/veri").status_code == 401
    istemci.cookies.clear()
    istemci.post("/giris", data={"sifre": "musteri-sifre"})
    assert istemci.get("/panel/veri").status_code == 200
    istemci.get("/cikis")
    assert istemci.get("/panel/veri").status_code == 401


def test_basic_sifre_yonetim_araclari_icin_calisir(istemci):
    assert istemci.get("/panel/veri", auth=("x", "yonetici-sifre")).status_code == 200
    assert istemci.get("/panel/veri", auth=("x", "yanlis")).status_code == 401


def test_firma_bilgisi_ilk_girişte_eksik_kaydedince_tamam(istemci):
    istemci.post("/giris", data={"sifre": "musteri-sifre"})
    assert istemci.get("/panel/firma").json()["kurulum_tamam"] is False
    form = {"firma_adi": "  Yıldız   Gıda Toptan ", "yetkili_adi": "Ayşe Yıldız", "firma_telefon": "0212 555 12 34",
            "toptanci_telefon": "0544 108 96 76", "calisma_gunleri": [1, 2, 3, 4, 5, 6],
            "calisma_baslangic": "08:00", "calisma_bitis": "19:00", "icmal_saati": "19:30"}
    v = istemci.post("/panel/firma", json=form).json()
    assert v["kurulum_tamam"] is True and v["firma_adi"] == "Yıldız Gıda Toptan"
    assert v["toptanci_telefon"] == "905441089676" and v["firma_telefon"] == "902125551234"
    assert v["calisma_gunleri"] == "1,2,3,4,5,6"
    assert istemci.get("/panel/veri").json()["firma"] == "Yıldız Gıda Toptan"


def test_firma_bilgisi_hatalari(istemci):
    istemci.post("/giris", data={"sifre": "musteri-sifre"})
    r = istemci.post("/panel/firma", json={"firma_adi": "A", "toptanci_telefon": "123", "calisma_gunleri": [],
                                           "calisma_baslangic": "18:00", "calisma_bitis": "09:00", "icmal_saati": "25:00"})
    assert r.status_code == 422
    h = r.json()["hatalar"]
    assert set(h) == {"firma_adi", "toptanci_telefon", "calisma_gunleri", "calisma_bitis", "icmal_saati"}
    assert istemci.get("/panel/firma").json()["kurulum_tamam"] is False


def test_firma_bilgisi_girissiz_kaydedilemez(istemci):
    assert istemci.post("/panel/firma", json={"firma_adi": "X"}).status_code == 401
