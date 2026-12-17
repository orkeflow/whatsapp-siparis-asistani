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


def test_eszamanli_giris_denemeleri_siniri_asamaz(istemci):
    """Güvenlik taraması X-29c2bfbd05: tek firmalı girişte sınır gövdeden önce denetlenince bekletilen 12 istek
    12 şifre denemesi olurdu (adres sınırı 8)."""
    from tests.eszamanli import gecikmeli_istekler
    kodlar = gecikmeli_istekler(istemci.app, "/giris", [f"sifre=yanlis-{i}".encode() for i in range(12)])
    assert kodlar.count(401) <= 8 and kodlar.count(429) >= 4, kodlar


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


# --- 3b. Excel: az bayt ama milyonlarca minik parça (güvenlik taraması X-4981a71c50) -------------------------
# Bayt sınırı yetmez: openpyxl her <xf/> için ~600, her <si/> için ~90 bayt bellek ayırır. 50 MB'lık sahte
# dosya GB'larca bellek ve dakikalarca işlem demek; ortak sunucu bütün firmalar için durur.

_NS = b'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_ORTAK_METIN_TURU = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"


def _parcali_xlsx(ad: str, govde: bytes, tur: str | None = None, satir: int = 1) -> bytes:
    """Ürün şablonu başlıklı Excel; `ad` bölümü `govde` olur (tur verilirse içerik türü listesine eklenir)."""
    wb = Workbook()
    wb.active.append(["Kod", "Ürün adı", "Birim", "Fiyat (TL)", "Stok"])
    for i in range(satir):
        wb.active.append([f"URN-{i:05d}", f"Ürün adı uzun bir açıklama {i}", "koli", 12.5, 40])
    tampon = io.BytesIO()
    wb.save(tampon)
    kaynak = zipfile.ZipFile(io.BytesIO(tampon.getvalue()))
    cikti = io.BytesIO()
    with zipfile.ZipFile(cikti, "w", zipfile.ZIP_DEFLATED) as z:
        for bilgi in kaynak.infolist():
            d = kaynak.read(bilgi.filename)
            if bilgi.filename == "[Content_Types].xml" and tur:
                d = d.replace(b"</Types>", f'<Override PartName="/{ad}" ContentType="{tur}"/></Types>'.encode())
            if bilgi.filename != ad:
                z.writestr(bilgi.filename, d)
        z.writestr(ad, govde)
    return cikti.getvalue()


def _openpyxl_e_verilmemeli(monkeypatch) -> list:
    """openpyxl'e verilen dosyaları sayar (okuma kodu her hatayı yakaladığı için hata fırlatmak yetmez)."""
    cagrilar = []
    monkeypatch.setattr(yonetim, "load_workbook", lambda *a, **k: cagrilar.append(1))
    return cagrilar


def test_yuz_binlerce_bos_bicim_parcasi_okunmadan_reddedilir(monkeypatch):
    govde = b'<?xml version="1.0"?><styleSheet ' + _NS + b"><cellXfs>" + b"<xf/>" * 200_000 + b"</cellXfs></styleSheet>"
    veri = _parcali_xlsx("xl/styles.xml", govde)
    assert len(veri) < 50_000  # birkaç KB
    cagrilar = _openpyxl_e_verilmemeli(monkeypatch)
    with pytest.raises(DogrulamaHatasi):
        yonetim.excel_urunleri_oku(veri, set())
    assert cagrilar == []


def test_milyonlarca_bos_ortak_metin_okunmadan_reddedilir(monkeypatch):
    govde = b'<?xml version="1.0"?><sst ' + _NS + b">" + b"<si/>" * 1_000_000 + b"</sst>"
    veri = _parcali_xlsx("xl/sharedStrings.xml", govde, _ORTAK_METIN_TURU)
    cagrilar = _openpyxl_e_verilmemeli(monkeypatch)
    with pytest.raises(DogrulamaHatasi):
        yonetim.excel_urunleri_oku(veri, set())
    assert cagrilar == []


def test_ortak_metin_sayfa_klasorune_tasinsa_da_sinir_uygulanir(monkeypatch):
    """Ortak metin tablosunun yeri içerik türü listesinden okunur; sayfa klasörüne koymak sayfa payını vermez."""
    govde = b'<?xml version="1.0"?><sst ' + _NS + b">" + b"<si/>" * 1_000_000 + b"</sst>"
    veri = _parcali_xlsx("xl/worksheets/sheet9.xml", govde, _ORTAK_METIN_TURU)
    cagrilar = _openpyxl_e_verilmemeli(monkeypatch)
    with pytest.raises(DogrulamaHatasi):
        yonetim.excel_urunleri_oku(veri, set())
    assert cagrilar == []


def test_buyuk_gercek_urun_listesi_hala_okunur():
    """5000 satırlık gerçekçi liste (Excel'in yazdığı gibi 45 bin satırlık ortak metin tablosuyla) sınıra takılmaz."""
    govde = b'<?xml version="1.0"?><sst ' + _NS + b">" + b"<si><t>Urun adi uzun bir aciklama</t></si>" * 45_000 + b"</sst>"
    veri = _parcali_xlsx("xl/sharedStrings.xml", govde, _ORTAK_METIN_TURU, satir=yonetim.SATIR_SINIRI)
    assert len(yonetim.excel_urunleri_oku(veri, set())) == yonetim.SATIR_SINIRI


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


# --- 5. Onay anında sepet güncel fiyat, stok ve aktiflikle yeniden denetlenir --------------------------------

BAYI_A, BAYI_B = "905301110001", "905301110002"


@pytest.fixture
def akis():
    depo = Depo("sqlite:///:memory:")
    ornek_veri_yukle(depo)
    katalog = Katalog(depo)
    depo.ayar_kaydet({"personel_kontrolu": "kapali"})
    katalog.yenile()
    return Asistan(katalog, depo), depo, katalog


def _yaz(asistan, tel, metin):
    return [c["metin"] for c in asistan.mesaj_isle(tel, metin) if c["tur"] == "bayi_cevap"]


def _urunu_degistir(depo, katalog, kod, **alanlar):
    u = dict(katalog.urun(kod))
    u.update(alanlar)
    depo.urun_kaydet(u)
    katalog.yenile()


def test_fiyat_degisince_onay_yeni_ozet_ister(akis):
    asistan, depo, katalog = akis
    _yaz(asistan, BAYI_A, "5 koli spagetti")
    eski = katalog.urun("MAK-SPG")["fiyat"]
    _urunu_degistir(depo, katalog, "MAK-SPG", fiyat=eski + 60)
    cevap = _yaz(asistan, BAYI_A, "onay")
    assert depo.siparisler() == []
    assert "fiyatı" in cevap[0] and depo.konusma_al(BAYI_A)[0] == "ONAY"
    _yaz(asistan, BAYI_A, "onay")
    assert depo.siparisler()[0]["kalemler"][0]["fiyat"] == eski + 60


def test_satistan_kalkan_urun_onayda_cikarilir(akis):
    asistan, depo, katalog = akis
    _yaz(asistan, BAYI_A, "5 koli spagetti")
    _urunu_degistir(depo, katalog, "MAK-SPG", aktif=False)
    cevap = _yaz(asistan, BAYI_A, "onay")
    assert depo.siparisler() == [] and "satışta değil" in cevap[0]


def test_stok_azalinca_onayda_yeniden_sorulur(akis):
    asistan, depo, katalog = akis
    _yaz(asistan, BAYI_A, "5 koli spagetti")
    _urunu_degistir(depo, katalog, "MAK-SPG", stok=2)
    _yaz(asistan, BAYI_A, "onay")
    assert depo.siparisler() == [] and depo.konusma_al(BAYI_A)[0] == "SORU"


def test_degisiklik_yoksa_onay_hemen_kaydeder(akis):
    asistan, depo, _ = akis
    _yaz(asistan, BAYI_A, "5 koli spagetti")
    _yaz(asistan, BAYI_A, "onay")
    assert len(depo.siparisler()) == 1


# --- 6. Miktar teyit sorusu başka bayilerin miktarını göstermez ---------------------------------------------

def test_baska_bayinin_miktari_gosterilmez(akis):
    asistan, depo, _ = akis
    _yaz(asistan, BAYI_B, "40 koli spagetti")
    _yaz(asistan, BAYI_B, "onay")
    cevap = " ".join(_yaz(asistan, BAYI_A, "150 koli spagetti"))
    assert "40" not in cevap and "alışılmışın" in cevap


def test_kendi_gecmisi_varsa_onceki_miktar_gosterilir(akis):
    asistan, depo, _ = akis
    _yaz(asistan, BAYI_A, "5 koli spagetti")
    _yaz(asistan, BAYI_A, "onay")
    cevap = " ".join(_yaz(asistan, BAYI_A, "100 koli spagetti"))
    assert "en fazla 5" in cevap


# --- 7. Meta webhook imzası: sır yoksa kabul edilmez -----------------------------------------------------------

def test_sir_yoksa_imza_reddedilir():
    from app.mesajlasma import imza_dogru
    assert not imza_dogru("", b"{}", None)
    assert not imza_dogru("", b"{}", "sha256=abc")


def test_tek_firmada_imzasiz_webhook_reddedilir(istemci):
    assert istemci.post("/webhook", content=b'{"entry":[]}').status_code == 401


# --- 8. Demo ve tek firma girişinde ortak sınırlar; sınırlayıcı belleği büyümez -------------------------------

def test_hiz_siniri_eski_kayitlari_temizler(monkeypatch):
    from app import demo
    h = demo.HizSiniri(5, 60)
    h._kayit = {f"k{i}": [0.0] for i in range(demo.HizSiniri.EN_COK_ANAHTAR + 10)}
    assert h.izin("yeni")
    assert len(h._kayit) <= 2


def test_demo_ortak_oturum_siniri_adres_degisince_de_isler(monkeypatch):
    from app import demo
    monkeypatch.setattr(demo, "GENEL_OTURUM_SINIRI", 3)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "demo-sifre")
    monkeypatch.setenv("GONDERIM_YOLU", "meta")
    monkeypatch.setenv("WHATSAPP_TOKEN", "")
    monkeypatch.setenv("DEMO_MODU", "evet")
    import app.main as main
    main = importlib.reload(main)
    c = TestClient(main.app, base_url="https://test")
    kodlar = [c.post("/demo/oturum", headers={"x-forwarded-for": f"10.0.0.{i}"}).status_code for i in range(4)]
    assert kodlar == [200, 200, 200, 429]


def test_tek_firma_girisinde_ortak_sinir(istemci):
    istemci.main.GIRIS_GENEL_SINIRI = 5
    for i in range(5):
        istemci.post("/giris", data={"sifre": "yanlis"}, headers={"x-forwarded-for": f"10.0.0.{i}"})
    r = istemci.post("/giris", data={"sifre": "yanlis"}, headers={"x-forwarded-for": "10.9.9.9"})
    assert r.status_code == 429
