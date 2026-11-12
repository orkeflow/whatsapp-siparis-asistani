"""Muhasebe programı bağlantı bilgileri: şifreli saklama, panelde maskeli gösterim."""
import importlib

import pytest
from fastapi.testclient import TestClient

from app.depo import Depo
from app.muhasebe import Kasa, baglanti_dogrula, maskele, muhasebe_bilgisi

ANAHTAR = "test-sifreleme-anahtari-en-az-otuz-iki-karakter"


def test_kasa_sifreler_ve_cozer():
    k = Kasa(ANAHTAR)
    sifreli = k.sifrele({"api_anahtari": "gizli-123"})
    assert "gizli-123" not in sifreli
    assert k.coz(sifreli) == {"api_anahtari": "gizli-123"}
    assert not Kasa("").hazir and not Kasa("kisa").hazir


def test_maskele():
    assert maskele("abcdefghijkl") == "••••ijkl"
    assert maskele("kisa") == "••••"
    assert maskele("") == ""


def test_dogrulama():
    temiz, hata = baglanti_dogrula({"program": "logo", "adres": "https://api.ornek.com", "api_anahtari": "x" * 12}, yeni=True)
    assert not hata and temiz["program"] == "logo"
    _, hata = baglanti_dogrula({"program": "yok", "api_anahtari": "x"}, yeni=True)
    assert "program" in hata
    _, hata = baglanti_dogrula({"program": "mikro", "adres": "ftp://x"}, yeni=True)
    assert "adres" in hata and "api_anahtari" in hata


def test_depoda_duz_metin_yok():
    depo = Depo("sqlite:///:memory:")
    kasa = Kasa(ANAHTAR)
    depo.muhasebe_kaydet({"program": "parasut", "adres": "", "kullanici": "firma@ornek.com", "firma_kodu": "",
                          "gizli": kasa.sifrele({"api_anahtari": "cok-gizli-anahtar", "sifre": ""})})
    ham = depo.muhasebe_baglantilari()[0]
    assert "cok-gizli-anahtar" not in str(ham)
    assert muhasebe_bilgisi(depo, kasa, "parasut")["api_anahtari"] == "cok-gizli-anahtar"


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "musteri-sifre")
    monkeypatch.setenv("SIFRELEME_ANAHTARI", ANAHTAR)
    monkeypatch.setenv("OPENAI_API_KEY", "")
    import app.main as main
    main = importlib.reload(main)
    c = TestClient(main.app, base_url="https://test")
    c.post("/giris", data={"sifre": "musteri-sifre"})
    return c


def test_panelden_kaydet_maskeli_gor_sil(istemci):
    r = istemci.post("/panel/muhasebe", json={"program": "logo", "adres": "https://logo.ornek.com/api",
                                              "kullanici": "entegrasyon", "firma_kodu": "001",
                                              "api_anahtari": "LOGO-ANAHTAR-987654", "sifre": "s3cret-pass"})
    assert r.status_code == 200, r.text
    v = istemci.get("/panel/muhasebe").json()
    assert v["hazir"] is True
    b = v["baglantilar"][0]
    assert b["program"] == "logo" and b["api_anahtari"] == "••••7654" and b["sifre"] == "••••"
    assert "LOGO-ANAHTAR-987654" not in istemci.get("/panel/muhasebe").text

    # anahtar alanı boş gönderilirse eskisi korunur
    assert istemci.post("/panel/muhasebe", json={"program": "logo", "adres": "https://yeni.ornek.com",
                                                 "kullanici": "entegrasyon", "firma_kodu": "001"}).status_code == 200
    b = istemci.get("/panel/muhasebe").json()["baglantilar"][0]
    assert b["adres"] == "https://yeni.ornek.com" and b["api_anahtari"] == "••••7654"

    assert istemci.post("/panel/muhasebe/logo/sil").status_code == 200
    assert istemci.get("/panel/muhasebe").json()["baglantilar"] == []


def test_yeni_baglantida_anahtar_zorunlu(istemci):
    r = istemci.post("/panel/muhasebe", json={"program": "mikro", "adres": "http://192.168.1.10:8084"})
    assert r.status_code == 422 and "api_anahtari" in r.json()["hatalar"]


def test_girissiz_erisilemez(istemci):
    istemci.cookies.clear()
    assert istemci.get("/panel/muhasebe").status_code in (401, 303)
