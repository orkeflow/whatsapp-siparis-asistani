import importlib

import pytest
from fastapi.testclient import TestClient


def _istemci(monkeypatch, demo: bool):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "demo-sifre")
    monkeypatch.setenv("GONDERIM_YOLU", "meta")
    monkeypatch.setenv("WHATSAPP_TOKEN", "")
    monkeypatch.setenv("DEMO_MODU", "evet" if demo else "hayir")
    import app.main as main
    main = importlib.reload(main)
    c = TestClient(main.app, base_url="https://test")
    c.main = main
    return c


@pytest.fixture
def demo(monkeypatch):
    return _istemci(monkeypatch, True)


def test_asil_sistemde_demo_kapali(monkeypatch):
    c = _istemci(monkeypatch, False)
    for yol in ("/demo", "/demo/ozet"):
        assert c.get(yol).status_code == 404
    assert c.post("/demo/oturum").status_code == 404
    assert c.post("/demo/sifirla").status_code == 404
    assert c.get("/", follow_redirects=False).headers["location"] == "/panel"


def test_demo_sayfasi_ve_kok(demo):
    r = demo.get("/demo")
    assert r.status_code == 200 and "data:image/png;base64," in r.text and "{{" not in r.text
    assert "demo-sifre" in r.text
    assert demo.get("/", follow_redirects=False).headers["location"] == "/demo"
    assert demo.get("/demo/ozet").json()["firma"] == "Akdeniz Gıda (Demo)"


def test_ziyaretci_siparis_verir_panelde_gorunur(demo):
    o = demo.post("/demo/oturum").json()
    assert o["bayi"].startswith("Demo Bayi")
    v1 = demo.post("/demo/mesaj", json={"oturum": o["oturum"], "metin": "3 kl ayç yağ 5lt, 10 kl mak brg"}).json()
    c1 = v1["cevaplar"]
    assert o["bayi"] in c1[0] and "ONAY" in c1[0]
    onay = v1["butonlar"][0]["secenekler"][0]
    assert onay["baslik"] == "Onayla"
    c2 = demo.post("/demo/mesaj", json={"oturum": o["oturum"], "metin": onay["id"]}).json()["cevaplar"]
    assert "Sipariş numaranız" in c2[0]
    ozet = demo.get("/demo/ozet").json()
    assert ozet["siparis_sayisi"] == 1 and ozet["siparisler"][0]["bayi_adi"] == o["bayi"]


def test_kayitsiz_numara_ve_iki_ziyaretci_karismaz(demo):
    a, b = demo.post("/demo/oturum").json(), demo.post("/demo/oturum").json()
    assert a["oturum"] != b["oturum"]
    demo.post("/demo/mesaj", json={"oturum": a["oturum"], "metin": "5 koli spagetti"})
    # b'nin "onay"ı a'nın sepetini onaylamaz
    assert "Onay bekleyen" in demo.post("/demo/mesaj", json={"oturum": b["oturum"], "metin": "onay"}).json()["cevaplar"][0]
    k = demo.post("/demo/mesaj", json={"oturum": a["oturum"], "metin": "5 koli spagetti", "kayitsiz": True}).json()["cevaplar"]
    assert "kayıtlı değil" in k[0]


def test_sahte_oturum_ve_bos_mesaj_reddedilir(demo):
    assert demo.post("/demo/mesaj", json={"oturum": "905550000000.sahte", "metin": "x"}).status_code == 401
    o = demo.post("/demo/oturum").json()
    assert demo.post("/demo/mesaj", json={"oturum": o["oturum"], "metin": "   "}).status_code == 422


def test_sifirlama_ornek_verilere_doner_ve_oturum_devam_eder(demo):
    o = demo.post("/demo/oturum").json()
    demo.post("/demo/mesaj", json={"oturum": o["oturum"], "metin": "5 koli spagetti"})
    demo.post("/demo/mesaj", json={"oturum": o["oturum"], "metin": "onay"})
    assert demo.post("/demo/sifirla").json()["ok"] is True
    assert demo.get("/demo/ozet").json()["siparis_sayisi"] == 0
    assert demo.post("/demo/sifirla").status_code == 429  # dakikada bir
    # sıfırlamadan sonra eski oturum yeniden bayi olarak tanınır
    c = demo.post("/demo/mesaj", json={"oturum": o["oturum"], "metin": "2 koli çay"}).json()["cevaplar"]
    assert "ONAY" in c[0]


def test_demoda_whatsapp_gonderimi_yok(demo):
    assert demo.main.postaci.gonderici is None
    assert demo.main.ayar.whatsapp_hazir is False
