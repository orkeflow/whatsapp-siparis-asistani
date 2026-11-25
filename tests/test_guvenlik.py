"""2026-11-25 güvenlik taraması düzeltmeleri: oturum anahtarı, Basic deneme sınırı, Excel şişirme, yabancı numara."""
import base64
import hashlib
import hmac
import importlib
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import yonetim
from app.akis import Asistan
from app.depo import Depo
from app.katalog import Katalog, gelen_numara, ornek_veri_yukle
from app.oturum import Oturum
from app.yonetim import DogrulamaHatasi


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "musteri-sifre")
    monkeypatch.setenv("GONDERIM_YOLU", "meta")
    monkeypatch.setenv("WHATSAPP_TOKEN", "")
    monkeypatch.setenv("OTURUM_ANAHTARI", "")
    import app.main as main
    main = importlib.reload(main)
    c = TestClient(main.app, base_url="https://test")
    c.main = main
    return c


# --- 1. Tek firmalı çerez anahtarı şifrelerden çevrimdışı bulunamaz -----------------------------------------

def _sifreden_sahte_cerez(yonetici: str, musteri: str) -> str:
    """Eski tasarımda çerez anahtarı yalnız iki şifrenin özetiydi; müşteri şifresini bilen bunu deneyebilirdi."""
    anahtar = hashlib.sha256(("oturum|" + yonetici + "|" + musteri).encode()).digest()
    govde = base64.urlsafe_b64encode(json.dumps({"r": "yonetici", "b": int(time.time()) + 3600}).encode()).decode()
    return govde + "." + hmac.new(anahtar, govde.encode(), hashlib.sha256).hexdigest()


def test_sifreleri_bilen_yonetici_cerezi_uretemez():
    o = Oturum("yonetici-sifre", "musteri-sifre")
    assert o.cerez_coz(o.cerez_uret("musteri")) == "musteri"
    assert o.cerez_coz(_sifreden_sahte_cerez("yonetici-sifre", "musteri-sifre")) is None


def test_oturum_anahtari_verilirse_cerezler_yeniden_baslatmada_gecerli_kalir():
    gizli = "x" * 40
    eski = Oturum("a-sifre", "b-sifre", gizli).cerez_uret("musteri")
    assert Oturum("a-sifre", "b-sifre", gizli).cerez_coz(eski) == "musteri"
    assert Oturum("a-sifre", "b-sifre", "y" * 40).cerez_coz(eski) is None
    assert Oturum("a-sifre", "c-sifre", gizli).cerez_coz(eski) is None  # şifre değişince oturumlar düşer


def test_canli_uygulamada_sifreden_turetilen_cerez_reddedilir(istemci):
    istemci.cookies.set("siparis_oturum", _sifreden_sahte_cerez("yonetici-sifre", "musteri-sifre"))
    assert istemci.get("/panel/veri").status_code == 401


# --- 2. Basic şifre yolu da deneme sınırına tabi; sınır adres başlığına bağlı değil ----------------

def test_basic_sifre_denemesi_sinirlanir(istemci):
    for _ in range(8):
        assert istemci.get("/panel/veri", auth=("x", "yanlis")).status_code == 401
    assert istemci.get("/panel/veri", auth=("x", "yanlis")).status_code == 429
    assert istemci.get("/panel/veri", auth=("x", "yonetici-sifre")).status_code == 429  # doğru şifre de beklemeli


def test_basic_dogru_sifre_calisir(istemci):
    assert istemci.get("/panel/veri", auth=("x", "musteri-sifre")).json()["rol"] == "musteri"


def test_basic_sinirini_adres_basligi_degistirerek_asamaz(istemci):
    for i in range(8):
        istemci.get("/panel/veri", auth=("x", "yanlis"), headers={"x-forwarded-for": f"10.0.0.{i}"})
    assert istemci.get("/panel/veri", auth=("x", "yanlis"), headers={"x-forwarded-for": "10.9.9.9"}).status_code == 429


# --- 3. Excel: açılmış boyut ölçülür, şişirilmiş dosya okunmadan reddedilir ---------------------------------

def _sisirilmis_xlsx(ek_bayt: int) -> bytes:
    wb = Workbook()
    wb.active.append(["Kod", "Ürün adı"])
    tampon = io.BytesIO()
    wb.save(tampon)
    kaynak = zipfile.ZipFile(io.BytesIO(tampon.getvalue()))
    cikti = io.BytesIO()
    with zipfile.ZipFile(cikti, "w", zipfile.ZIP_DEFLATED) as z:
        for ad in kaynak.namelist():
            z.writestr(ad, kaynak.read(ad))
        z.writestr("xl/doldurma.xml", b"a" * ek_bayt)
    return cikti.getvalue()


def test_sisirilmis_excel_okunmadan_reddedilir(monkeypatch):
    veri = _sisirilmis_xlsx(yonetim.EXCEL_ACIK_SINIRI + 1)
    assert len(veri) < yonetim.EXCEL_SINIRI  # sıkıştırılmış hali sınırın çok altında

    def acilmamali(*a, **k):
        raise AssertionError("şişirilmiş dosya openpyxl'e verilmemeli")

    monkeypatch.setattr(yonetim, "load_workbook", acilmamali)
    with pytest.raises(DogrulamaHatasi) as e:
        yonetim.excel_urunleri_oku(veri, set())
    assert "açıldığında" in e.value.hatalar["dosya"]


def test_bozuk_zip_reddedilir():
    with pytest.raises(DogrulamaHatasi):
        yonetim.excel_bayileri_oku(b"bu bir excel degil")


def test_istek_govdesi_siniri_asilinca_okuma_durur(istemci):
    istemci.post("/giris", data={"sifre": "musteri-sifre"})
    r = istemci.post("/panel/urunler/yukle", content=b"0" * (yonetim.EXCEL_SINIRI + 1))
    assert r.status_code == 422 and "5 MB" in r.text


def test_normal_excel_hala_yuklenir(istemci):
    istemci.post("/giris", data={"sifre": "musteri-sifre"})
    veri = istemci.get("/panel/bayiler.xlsx").content
    r = istemci.post("/panel/bayiler/yukle", content=veri)
    assert r.status_code == 200 and r.json()["eklenen"] == 0


# --- 4. Gelen WhatsApp numarası ülke koduyla gelir; yabancı numara Türk bayiye dönüşmez ----------------------

def test_gelen_numara_turk_onekini_eklemez():
    assert gelen_numara("5301110001") == "5301110001"      # Küba +53 gibi 10 haneli yabancı numara
    assert gelen_numara("+90 530 111 00 01") == "905301110001"
    assert gelen_numara("05301110001") == "905301110001"  # yerel yazım (panelden deneme) yine çalışır


def test_yabanci_numara_bayi_yerine_gecemez():
    depo = Depo("sqlite:///:memory:")
    ornek_veri_yukle(depo)
    katalog = Katalog(depo)
    asistan = Asistan(katalog, depo)
    assert katalog.bayi("905301110001")  # örnek veride kayıtlı bayi
    cevaplar = asistan.mesaj_isle("5301110001", "5 koli spagetti", "wamid.yabanci")
    assert [c["metin"] for c in cevaplar if c["tur"] == "bayi_cevap"] == [katalog.mesaj("kayitsiz")]
    assert depo.konusma_al("905301110001")[0] == "BOS"
