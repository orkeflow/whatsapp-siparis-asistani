"""Şifreleme kasası (Telegram bot anahtarı) ve kaldırılan muhasebe bölümünün geri gelmediği."""
import importlib

import pytest
from fastapi.testclient import TestClient

from app.kasa import Kasa

ANAHTAR = "test-sifreleme-anahtari-en-az-otuz-iki-karakter"


def test_kasa_sifreler_ve_cozer():
    k = Kasa(ANAHTAR)
    sifreli = k.sifrele({"api_anahtari": "gizli-123"})
    assert "gizli-123" not in sifreli
    assert k.coz(sifreli) == {"api_anahtari": "gizli-123"}
    assert not Kasa("").hazir and not Kasa("kisa").hazir
    assert Kasa(ANAHTAR + "x").coz(sifreli) == {}  # farklı anahtar eski kaydı okuyamaz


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


def test_muhasebe_bolumu_kaldirildi(istemci):
    assert istemci.get("/panel/muhasebe").status_code == 404
    assert istemci.post("/panel/muhasebe", json={"program": "logo"}).status_code in (404, 405)
    sayfa = istemci.get("/panel").text
    assert "Tezgah" in sayfa and "Muhasebe" not in sayfa and "muhasebe" not in sayfa
