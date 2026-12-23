import importlib
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook


@pytest.fixture
def ist(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "musteri-sifre")
    monkeypatch.setenv("TEST_UCU_ACIK", "evet")
    monkeypatch.setenv("GONDERIM_YOLU", "meta")
    monkeypatch.setenv("WHATSAPP_TOKEN", "")
    import app.main as main
    main = importlib.reload(main)
    c = TestClient(main.app, base_url="https://test")
    c.post("/giris", data={"sifre": "musteri-sifre"})
    c.main = main
    return c


def _yaz(c, metin, tel="905301110001"):
    return c.main.asistan.mesaj_isle(tel, metin)


def _urun(c, kod):
    return next(u for u in c.get("/panel/urunler?boyut=100").json()["urunler"] if u["kod"] == kod)


def test_urun_ekle_duzenle_ve_hatalar(ist):
    r = ist.post("/panel/urunler", json={"kod": "mak-ars", "ad": "Makarna Arpa Şehriye 500 g", "birim": "koli",
                                         "fiyat": "1.250,50", "stok": "40", "es_anlamlilar": "arpa şehriye; şehriye, şehriye",
                                         "alternatif_kod": "MAK-BRG"})
    assert r.status_code == 200
    u = r.json()
    assert (u["kod"], u["fiyat"], u["stok"], u["es_anlamlilar"]) == ("MAK-ARS", 1250.5, 40.0, "arpa şehriye, şehriye")
    # yeni ürün hemen eşleşmede kullanılır
    assert "Arpa Şehriye" in _yaz(ist, "3 koli arpa şehriye")[0]["metin"]
    # aynı kodla ikinci ekleme reddedilir
    assert ist.post("/panel/urunler", json={"kod": "MAK-ARS", "ad": "X ürün", "birim": "koli"}).status_code == 422
    # hatalı alanlar
    h = ist.post("/panel/urunler", json={"kod": "", "ad": "A", "birim": "litre", "fiyat": "abc", "stok": -3}).json()["hatalar"]
    assert set(h) == {"kod", "ad", "birim", "fiyat", "stok"}
    # olmayan alternatif
    assert "alternatif_kod" in ist.post("/panel/urunler", json={"kod": "Y1", "ad": "Yeni ürün", "birim": "adet",
                                                                 "alternatif_kod": "YOK-1"}).json()["hatalar"]
    # kod değiştirilemez
    assert ist.post("/panel/urunler", json={**u, "kod": "BASKA", "eski_kod": "MAK-ARS"}).status_code == 422


def test_hizli_fiyat_stok_ve_pasife_alma(ist):
    assert ist.post("/panel/urunler/SUT-1/hizli", json={"alan": "fiyat", "deger": "445"}).json()["fiyat"] == 445
    assert ist.post("/panel/urunler/SUT-1/hizli", json={"alan": "stok", "deger": ""}).json()["stok"] is None
    assert ist.post("/panel/urunler/SUT-1/hizli", json={"alan": "stok", "deger": "-1"}).status_code == 422
    ist.post("/panel/urunler/SUT-1/hizli", json={"alan": "aktif", "deger": "hayir"})
    assert "Süt" not in _yaz(ist, "3 koli süt")[0]["metin"].split("özeti")[-1]


def test_onaylanan_siparis_stoktan_duser_iptalde_geri_gelir(ist):
    assert _urun(ist, "MAK-SPG")["stok"] == 200
    _yaz(ist, "10 koli spagetti"); _yaz(ist, "onay")
    assert _urun(ist, "MAK-SPG")["stok"] == 190
    no = ist.get("/panel/siparisler").json()["siparisler"][0]["siparis_no"]
    # onay adımı durum listesinden atlanamaz; karar verilince bayiye haber de gider
    assert ist.post(f"/panel/siparis/{no}/durum", json={"durum": "hazirlaniyor"}).status_code == 409
    assert ist.post(f"/panel/siparis/{no}/karar", json={"karar": "onay"}).status_code == 200
    assert ist.post(f"/panel/siparis/{no}/durum", json={"durum": "iptal"}).status_code == 422   # sebep zorunlu
    assert ist.post(f"/panel/siparis/{no}/durum", json={"durum": "iptal", "sebep": "bayi vazgeçti"}).status_code == 200
    assert _urun(ist, "MAK-SPG")["stok"] == 200
    ist.post(f"/panel/siparis/{no}/durum", json={"durum": "hazirlaniyor"})
    assert _urun(ist, "MAK-SPG")["stok"] == 190
    assert ist.post(f"/panel/siparis/{no}/durum", json={"durum": "uydurma"}).status_code == 422


def test_stok_eksiye_inmez(ist):
    ist.post("/panel/urunler/PYN-BYZ/hizli", json={"alan": "stok", "deger": "5"})
    _yaz(ist, "5 teneke peynir")
    ist.post("/panel/urunler/PYN-BYZ/hizli", json={"alan": "stok", "deger": "2"})  # onaydan önce stok azaldı
    _yaz(ist, "onay")  # sipariş açılmaz, stok yeniden sorulur
    assert _urun(ist, "PYN-BYZ")["stok"] == 2
    _yaz(ist, "1")  # stoktaki 2 teneke kadarını ekle
    _yaz(ist, "onay")
    assert _urun(ist, "PYN-BYZ")["stok"] == 0


def test_siparis_arama_ve_excel(ist):
    _yaz(ist, "10 koli spagetti"); _yaz(ist, "onay")
    _yaz(ist, "2 koli çay", tel="905301110002"); _yaz(ist, "onay", tel="905301110002")
    assert len(ist.get("/panel/siparisler", params={"ara": "bereket"}).json()["siparisler"]) == 1
    r = ist.get("/panel/siparisler.xlsx")
    ws = load_workbook(io.BytesIO(r.content)).active
    assert ws["A1"].value == "Sipariş no" and ws.max_row == 3


def _xlsx(satirlar):
    wb = Workbook(); ws = wb.active
    for s in satirlar:
        ws.append(s)
    b = io.BytesIO(); wb.save(b)
    return b.getvalue()


def test_urun_excel_indir_yukle(ist):
    indirilen = ist.get("/panel/urunler.xlsx").content
    ws = load_workbook(io.BytesIO(indirilen)).active
    assert [c.value for c in ws[1]][:3] == ["Kod", "Ürün adı", "Grup"] and ws.max_row == 31
    # aynı dosyayı geri yüklemek hiçbir şeyi bozmaz
    assert ist.post("/panel/urunler/yukle", content=indirilen).json() == {"eklenen": 0, "guncellenen": 30}
    yeni = _xlsx([["Kod", "Ürün adı", "Birim", "Fiyat (TL)", "Stok", "Kısa isimler"],
                  ["SKR-TOZ", "Toz Şeker 5 kg", "çuval", 225, 280, "şeker"],
                  ["BAL-850", "Süzme Bal 850 g", "koli", "2.140,00", 12, "bal, süzme bal"]])
    assert ist.post("/panel/urunler/yukle", content=yeni).json() == {"eklenen": 1, "guncellenen": 1}
    assert _urun(ist, "SKR-TOZ")["fiyat"] == 225 and _urun(ist, "BAL-850")["fiyat"] == 2140


def test_urun_excel_hatali_satirlar_hicbirini_kaydetmez(ist):
    hatali = _xlsx([["Kod", "Ürün adı", "Birim", "Fiyat (TL)"],
                    ["YENI-1", "Güzel ürün", "koli", 10],
                    ["YENI-2", "Kötü ürün", "litre", "on"]])
    r = ist.post("/panel/urunler/yukle", content=hatali)
    assert r.status_code == 422 and "Satır 3" in r.json()["hatalar"]
    assert all(u["kod"] != "YENI-1" for u in ist.get("/panel/urunler?boyut=100").json()["urunler"])
    assert ist.post("/panel/urunler/yukle", content=b"bozuk dosya").status_code == 422


def test_bayi_ekle_telefon_degistir_ve_excel(ist):
    assert "kayıtlı değil" in _yaz(ist, "5 koli spagetti", tel="905329998877")[0]["metin"]
    r = ist.post("/panel/bayiler", json={"telefon": "0532 999 88 77", "bayi_adi": "Yeni Bakkal", "iskonto_orani": "4,5"})
    assert r.json()["telefon"] == "905329998877" and r.json()["iskonto_orani"] == 4.5
    assert "Yeni Bakkal" in _yaz(ist, "5 koli spagetti", tel="905329998877")[0]["metin"]
    assert ist.post("/panel/bayiler", json={"telefon": "05329998877", "bayi_adi": "Kopya"}).status_code == 422
    ist.post("/panel/bayiler", json={"telefon": "05329998800", "bayi_adi": "Yeni Bakkal", "eski_telefon": "905329998877"})
    tels = {b["telefon"] for b in ist.get("/panel/bayiler").json()["bayiler"]}
    assert "905329998800" in tels and "905329998877" not in tels
    assert ist.post("/panel/bayiler", json={"telefon": "123", "bayi_adi": "X", "iskonto_orani": 150}).status_code == 422
    yuk = _xlsx([["Telefon", "Bayi adı", "İskonto (%)"], ["0533 111 22 33", "Excel Market", 2]])
    assert ist.post("/panel/bayiler/yukle", content=yuk).json() == {"eklenen": 1, "guncellenen": 0}


def test_mesaj_duzenle_alan_kontrolu_ve_varsayilan(ist):
    ist.post("/panel/firma", json={"firma_adi": "Yıldız Gıda", "toptanci_telefon": "05441089676", "calisma_gunleri": [1, 2, 3, 4, 5],
                                   "calisma_baslangic": "08:30", "calisma_bitis": "18:00", "icmal_saati": "18:30"})
    r = ist.post("/panel/mesajlar/kayitsiz", json={"metin": "Merhaba, {firma} sipariş hattına kayıtlı değilsiniz. Bilgi: {firma_telefon}"})
    assert r.status_code == 200
    assert _yaz(ist, "x", tel="905000000000")[0]["metin"].startswith("Merhaba, Yıldız Gıda sipariş hattına")
    assert ist.post("/panel/mesajlar/kayitsiz", json={"metin": "Toplam {toplam}"}).status_code == 422
    assert ist.post("/panel/mesajlar/yok", json={"metin": "a"}).status_code == 404
    ist.post("/panel/mesajlar/kayitsiz", json={"varsayilana_don": True})
    m = next(m for m in ist.get("/panel/mesajlar").json()["mesajlar"] if m["anahtar"] == "kayitsiz")
    assert m["degisti"] is False


def test_bicim_ifadeli_mesaj_alani_kaydedilemez(ist):
    """Güvenlik taraması F-ee4f0e8c27: yalnız düz {alan} yazılabilir; iç içe ya da biçim ifadeli alan reddedilir."""
    for metin in ("{firma:{firma}}", "{firma:>99999}", "{firma!r}", "{firma.__class__}", "{firma[0]}", "Merhaba {"):
        assert ist.post("/panel/mesajlar/kayitsiz", json={"metin": metin}).status_code == 422, metin


def test_eski_bicim_ifadeli_sablon_dev_metin_uretmez(ist):
    """Güvenlik taraması F-ee4f0e8c27: önceden kaydedilmiş '{firma:{firma}}' ve firma adı 'a>100000' sunucuda
    100 bin karakterlik metin üretmesin (gerçek saldırıda genişlik milyarlar olur, ortak sunucu çöker)."""
    ist.post("/panel/firma", json={"firma_adi": "a>100000", "toptanci_telefon": "05441089676", "calisma_gunleri": [1, 2, 3, 4, 5],
                                   "calisma_baslangic": "08:30", "calisma_bitis": "18:00", "icmal_saati": "18:30"})
    k = ist.main.asistan.k
    k.depo.mesaj_kaydet("kayitsiz", "Merhaba {firma:{firma}} / {firma}")
    k.yenile()
    assert k.mesaj("kayitsiz") == "Merhaba {firma:a>100000} / a>100000"  # biçim ifadesi düz metin kalır


def test_gonderim_modu_yalniz_yonetici(ist):
    assert ist.post("/panel/gonderim-modu", json={"mod": "otomatik"}).status_code == 403
    ist.get("/cikis"); ist.post("/giris", data={"sifre": "yonetici-sifre"})
    assert ist.post("/panel/gonderim-modu", json={"mod": "otomatik"}).json()["gonderim_modu"] == "otomatik"
