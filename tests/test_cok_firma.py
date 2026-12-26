"""Çok firmalı mod (COK_FIRMA=evet) uçtan uca: giriş, geçici şifre, yönetim ve firma izolasyonu.

İki firma (A, B) aynı ürün kodunu ve aynı bayi telefonunu kullanır. A'nın kullanıcısı B'nin hiçbir verisini
hiçbir uçtan göremez ve değiştiremez; gelen WhatsApp mesajı yalnız yazıldığı numaranın firmasına gider.
"""
import hashlib
import hmac
import importlib
import json
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

TZ = ZoneInfo("Europe/Istanbul")
YONETICI = ("ops@orkeflow.test", "orkeflow-yonetici-sifresi")
SIR = "kapso-sir"
BAYI = "905301110001"
A_NUMARA, B_NUMARA = "1110001", "2220002"


class Kayit:
    def __init__(self):
        self.giden = []


@pytest.fixture
def sistem(monkeypatch):
    for ad, deger in {"DATABASE_URL": "sqlite:///:memory:", "COK_FIRMA": "evet", "DEMO_MODU": "", "ORNEK_VERI": "",
                      "OTURUM_ANAHTARI": "t" * 40, "YONETICI_EPOSTA": YONETICI[0], "PANEL_SIFRE": YONETICI[1],
                      "MUSTERI_SIFRE": "", "TEST_UCU_ACIK": "evet", "GONDERIM_YOLU": "kapso", "KAPSO_API_KEY": "kapso-anahtar",
                      "KAPSO_PHONE_NUMBER_ID": "", "KAPSO_WEBHOOK_SECRET": SIR, "YONETICI_TELEFON": "",
                      "GMAIL_ISTEMCI_ID": "", "GMAIL_ISTEMCI_SIRRI": "", "GMAIL_YENILEME_JETONU": "", "GMAIL_GONDEREN": "",
                      "PANEL_ADRESI": "https://test", "SIFRELEME_ANAHTARI": "s" * 40, "IKI_ASAMA": "evet"}.items():
        monkeypatch.setenv(ad, deger)
    import app.main as main
    main = importlib.reload(main)
    kayit = Kayit()
    from app.mesajlasma import KapsoGonderici
    monkeypatch.setattr(KapsoGonderici, "_gonder", lambda self, govde: kayit.giden.append((self.numara_id, govde)) or "wamid.giden")
    # yöneticinin elle bağladığı numara Kapso'da denetlenir: testlerde Kapso'ya gidilmez, numara projede müşterisiz görünür
    from app import kapso
    monkeypatch.setattr(kapso, "numara_bul", lambda anahtar, pid: {"phone_number_id": pid, "kind": "production"})
    monkeypatch.setattr(kapso, "webhook_kur", lambda anahtar, pid, adres, gizli: {"id": "wh-" + pid, "yeni": True})
    yon = TestClient(main.app, base_url="https://test")
    assert yon.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False).headers["location"] == "/iki-asama"
    assert yon.get("/yonetim", follow_redirects=False).headers["location"] == "/iki-asama"  # kodsuz yönetim yok
    gizli, kurtarma = iki_asama_kur(yon)
    assert yon.get("/panel", follow_redirects=False).headers["location"] == "/yonetim"  # henüz firma yok: liste açılır
    sifreler = {}
    for fid, ad, eposta, numara in (("a-gida", "A Gıda", "patron@a.test", A_NUMARA), ("b-gida", "B Gıda", "patron@b.test", B_NUMARA)):
        r = yon.post("/yonetim/firmalar", json={"id": fid, "ad": ad, "eposta": eposta, "yetkili_adi": "Patron"})
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["eposta_gonderildi"] is False and v["gecici_sifre"]  # e-posta kurulu değil: şifre bir kez ekranda
        sifreler[fid] = (eposta, v["gecici_sifre"])
        assert yon.post(f"/yonetim/firmalar/{fid}/numara", json={"kapso_numara_id": numara}).status_code == 200
        assert yon.post(f"/yonetim/firmalar/{fid}/deneme-baslat").status_code == 200  # deneme kendiliğinden başlamaz
    s = type("Sistem", (), {})()
    s.main, s.yon, s.kayit, s.sifreler, s.gizli, s.kurtarma = main, yon, kayit, sifreler, gizli, kurtarma
    return s


def totp(gizli, kayma=0):
    from app.kimlik import _totp
    return _totp(gizli, int(time.time() // 30) + kayma)


def iki_asama_kur(c):
    """Yöneticinin ilk girişi: anahtarı sayfadan okur, kodu girer. (gizli, kurtarma_kodlari) döner."""
    sayfa = c.get("/iki-asama")
    assert sayfa.status_code == 200 and "kurulumu" in sayfa.text
    gizli = re.search(r"secret=([A-Z2-7]+)", sayfa.text).group(1)
    assert gizli in c.get("/iki-asama").text.replace(" ", "")  # yenilenince anahtar değişmez
    r = c.post("/iki-asama", data={"kod": totp(gizli)})
    assert r.status_code == 200 and "Kurtarma kodları" in r.text, r.text
    kodlar = re.search(r'<pre class="kurtarma"[^>]*>(.*?)</pre>', r.text, re.S).group(1).split()
    assert len(kodlar) == 10
    return gizli, kodlar


def _giris(s, fid, yeni_sifre="kendi-sifrem-123"):
    """Firma kullanıcısı geçici şifreyle girer ve şifresini değiştirir. Hazır istemci döner."""
    eposta, gecici = s.sifreler[fid]
    c = TestClient(s.main.app, base_url="https://test")
    r = c.post("/giris", data={"eposta": eposta, "sifre": gecici}, follow_redirects=False)
    assert r.headers["location"] == "/sifre"
    assert c.get("/panel/veri").status_code == 403  # şifre değişmeden panel yok
    r = c.post("/sifre", data={"mevcut": gecici, "yeni": yeni_sifre, "yeni2": yeni_sifre}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/secim", r.text
    return c


def _veri_ekle(c, onek):
    assert c.post("/panel/urunler", json={"kod": "UN-50", "ad": f"{onek} Un 50 kg", "birim": "çuval", "fiyat": "100",
                                          "stok": "100"}).status_code == 200
    assert c.post("/panel/bayiler", json={"telefon": BAYI, "bayi_adi": f"{onek} Bayisi", "iskonto_orani": "0"}).status_code == 200


def _kapso(s, numara, metin, mesaj_id):
    govde = json.dumps({"message": {"id": mesaj_id, "type": "text", "from": BAYI, "text": {"body": metin},
                                    "kapso": {"direction": "inbound"}}, "phone_number_id": numara}).encode()
    imza = hmac.new(SIR.encode(), govde, hashlib.sha256).hexdigest()
    return s.yon.post("/webhook/kapso", content=govde, headers={"x-webhook-signature": imza, "content-type": "application/json"})


def _saat_sabitle(s, fid):
    s.main.baglamlar.al(fid).asistan._simdi = lambda: datetime(2026, 11, 5, 11, 0, tzinfo=TZ)


def test_giris_sifre_degistirme_ve_yanlis_sifre(sistem):
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.get("/panel", follow_redirects=False).headers["location"] == "/giris"
    assert "E-posta" in c.get("/giris").text
    r = c.post("/giris", data={"eposta": "patron@a.test", "sifre": "yanlis"})
    assert r.status_code == 401 and "E-posta ya da şifre yanlış" in r.text
    r = c.post("/giris", data={"eposta": "kimse@yok.test", "sifre": "yanlis"})
    assert r.status_code == 401 and "E-posta ya da şifre yanlış" in r.text  # kayıtlı olup olmadığı anlaşılmaz
    eposta, gecici = sistem.sifreler["a-gida"]
    c.post("/giris", data={"eposta": eposta.upper(), "sifre": gecici})  # e-posta büyük/küçük harf duyarsız
    assert c.get("/sifre").status_code == 200
    r = c.post("/sifre", data={"mevcut": gecici, "yeni": "kisa", "yeni2": "kisa"})
    assert r.status_code == 422 and "en az" in r.text
    r = c.post("/sifre", data={"mevcut": gecici, "yeni": gecici, "yeni2": gecici})
    assert r.status_code == 422
    r = c.post("/sifre", data={"mevcut": "yanlis", "yeni": "kendi-sifrem-123", "yeni2": "kendi-sifrem-123"})
    assert r.status_code == 401
    c.post("/sifre", data={"mevcut": gecici, "yeni": "kendi-sifrem-123", "yeni2": "kendi-sifrem-123"})
    v = c.get("/panel/veri").json()
    assert v["rol"] == "musteri" and v["firma"] == "A Gıda" and v["yonetim"] is False
    # geçici şifre artık geçmez, yenisi geçer
    c2 = TestClient(sistem.main.app, base_url="https://test")
    assert c2.post("/giris", data={"eposta": eposta, "sifre": gecici}).status_code == 401
    assert c2.post("/giris", data={"eposta": eposta, "sifre": "kendi-sifrem-123"}, follow_redirects=False).headers["location"] == "/secim"


def test_cok_hatali_denemede_e_posta_kilitlenir(sistem):
    eposta, _ = sistem.sifreler["a-gida"]
    for i in range(8):
        # her deneme farklı adresten gelse de aynı e-postaya 8 hatadan sonra kilit
        TestClient(sistem.main.app, base_url="https://test").post("/giris", data={"eposta": eposta, "sifre": "x"},
                                                                  headers={"x-forwarded-for": f"10.0.0.{i}"})
    r = TestClient(sistem.main.app, base_url="https://test").post("/giris", data={"eposta": eposta, "sifre": sistem.sifreler["a-gida"][1]},
                                                                 headers={"x-forwarded-for": "10.0.1.1"})
    assert r.status_code == 429


def test_gecici_sifrenin_suresi_dolar(sistem):
    k = sistem.main.kok_depo.kullanici_eposta("patron@a.test")
    sistem.main.kok_depo._calistir("UPDATE kullanicilar SET gecici_bitis = ? WHERE id = ?", ("2000-01-01T00:00:00", k["id"]))
    r = TestClient(sistem.main.app, base_url="https://test").post("/giris", data={"eposta": "patron@a.test", "sifre": sistem.sifreler["a-gida"][1]})
    assert r.status_code == 401 and "süresi doldu" in r.text


def test_firma_kullanicisi_yonetime_giremez_ve_cerez_degistirilemez(sistem):
    a = _giris(sistem, "a-gida")
    assert a.get("/yonetim", follow_redirects=False).status_code == 403
    assert a.get("/yonetim/firmalar").status_code == 403
    assert a.post("/yonetim/firmalar/b-gida/gec").status_code == 403
    assert a.post("/yonetim/firmalar", json={"id": "c", "ad": "C", "eposta": "c@c.test"}).status_code == 403
    assert a.post("/test/mesaj", json={"telefon": BAYI, "metin": "1 çuval un"}).status_code == 403
    assert a.post("/panel/gonderim-modu", json={"mod": "otomatik"}).status_code == 403
    # çerezin içindeki firmayı değiştirmek imzayı bozar
    from app.oturum import CEREZ
    deger = a.cookies.get(CEREZ)
    import base64
    govde, imza = deger.rsplit(".", 1)
    v = json.loads(base64.urlsafe_b64decode(govde))
    v["f"] = "b-gida"
    sahte = base64.urlsafe_b64encode(json.dumps(v).encode()).decode() + "." + imza
    c = TestClient(sistem.main.app, base_url="https://test", cookies={CEREZ: sahte})
    assert c.get("/panel/veri").status_code == 401


def test_iki_firma_birbirinin_verisini_goremez(sistem):
    a, b = _giris(sistem, "a-gida"), _giris(sistem, "b-gida", "b-firmasinin-sifresi")
    _veri_ekle(a, "AAA")
    _veri_ekle(b, "BBB")
    for fid in ("a-gida", "b-gida"):
        _saat_sabitle(sistem, fid)
    # aynı bayi iki firmaya da yazar; mesaj yazıldığı numaranın firmasına gider
    assert _kapso(sistem, B_NUMARA, "3 çuval un", "w1").status_code == 200
    _kapso(sistem, B_NUMARA, "onay", "w2")
    sb = b.get("/panel/siparisler").json()["siparisler"]
    assert len(sb) == 1 and sb[0]["kalemler"][0]["ad"] == "BBB Un 50 kg"
    assert a.get("/panel/siparisler").json()["siparisler"] == []
    # A'nın paneli: B'ye ait hiçbir iz yok (bütün parametresiz GET uçları taranır; yeni uç eklenirse o da taranır)
    taranan = 0
    for yol in sorted({r.path for r in sistem.main.app.routes if getattr(r, "methods", None) and "GET" in r.methods
                       and r.path.startswith("/panel") and "{" not in r.path}):
        cevap = a.get(yol)
        assert cevap.status_code == 200, yol
        if yol.endswith(".xlsx"):
            import io
            from openpyxl import load_workbook
            metin = " ".join(str(h.value) for s in load_workbook(io.BytesIO(cevap.content)).worksheets for r in s.iter_rows() for h in r)
        else:
            metin = cevap.text
        assert "BBB" not in metin and "B Gıda" not in metin and "b-gida" not in metin, yol
        taranan += 1
    assert taranan >= 10
    # A, B'nin sipariş numarasını, taslağını ve ürününü değiştiremez
    no = sb[0]["siparis_no"]
    assert a.post(f"/panel/siparis/{no}/durum", json={"durum": "iptal"}).status_code == 404
    assert a.post(f"/panel/siparis/{no}/karar", json={"karar": "onay"}).status_code == 404
    assert a.post(f"/panel/siparis/{no}/duzelt", json={"kalemler": []}).status_code == 404
    b_taslak = b.get("/panel/mesaj-merkezi").json()["mesajlar"][0]["id"]
    assert a.post(f"/panel/taslak/{b_taslak}/iptal").status_code == 404
    assert a.post(f"/panel/taslak/{b_taslak}/gonder").status_code == 404
    assert any(t["id"] == b_taslak and t["durum"] == "bekliyor" for t in b.get("/panel/mesaj-merkezi").json()["mesajlar"])
    # A aynı kodlu ürünü değiştirince B'nin ürünü değişmez
    a.post("/panel/urunler/UN-50/hizli", json={"alan": "fiyat", "deger": "999"})
    assert b.get("/panel/urunler").json()["urunler"][0]["fiyat"] == 100
    assert sb[0]["durum"] == b.get("/panel/siparisler").json()["siparisler"][0]["durum"]


def test_gelen_mesaj_firmanin_numarasindan_cevaplanir(sistem):
    a = _giris(sistem, "a-gida")
    _veri_ekle(a, "AAA")
    _saat_sabitle(sistem, "a-gida")
    sistem.yon.post("/yonetim/firmalar/a-gida/gec")
    assert sistem.yon.post("/panel/gonderim-modu", json={"mod": "otomatik"}).json()["gonderim_modu"] == "otomatik"
    _kapso(sistem, A_NUMARA, "2 çuval un", "x1")
    assert sistem.kayit.giden and {n for n, _ in sistem.kayit.giden} == {A_NUMARA}
    # bilinmeyen numaraya gelen mesaj hiçbir firmada işlenmez
    sistem.kayit.giden.clear()
    _kapso(sistem, "9999999", "2 çuval un", "x2")
    assert sistem.kayit.giden == []
    assert any(h["adim"] == "bilinmeyen_numara" for h in sistem.main.kok_depo.son_hatalar())
    # imzasız webhook reddedilir; çok firmada Meta'nın doğrudan webhook'u kapalı
    assert sistem.yon.post("/webhook/kapso", content=b"{}", headers={"x-webhook-signature": "x"}).status_code == 401
    assert sistem.yon.post("/webhook", content=b"{}").status_code == 404


def test_durdurulan_firma_giremez_mesaji_islenmez_verisi_kalir(sistem):
    b = _giris(sistem, "b-gida")
    _veri_ekle(b, "BBB")
    _saat_sabitle(sistem, "b-gida")
    assert sistem.yon.post("/yonetim/firmalar/b-gida/durum", json={"durum": "durduruldu"}).json()["durum"] == "durduruldu"
    assert b.get("/panel/veri").status_code == 401  # açık oturum düşer
    eposta = sistem.sifreler["b-gida"][0]
    assert TestClient(sistem.main.app, base_url="https://test").post(
        "/giris", data={"eposta": eposta, "sifre": "kendi-sifrem-123"}).status_code == 401
    _kapso(sistem, B_NUMARA, "1 çuval un", "d1")
    assert sistem.main.kok_depo.firma("b-gida").konusma_al(BAYI) == ("BOS", {})
    assert len(sistem.main.kok_depo.firma("b-gida").urunler()) == 1  # veri silinmedi
    sistem.yon.post("/yonetim/firmalar/b-gida/durum", json={"durum": "aktif"})
    assert TestClient(sistem.main.app, base_url="https://test").post(
        "/giris", data={"eposta": eposta, "sifre": "kendi-sifrem-123"}, follow_redirects=False).headers["location"] == "/secim"


def test_sifre_sifirlama_ve_giris_kapatma_oturumu_dusurur(sistem):
    a = _giris(sistem, "a-gida")
    kid = sistem.main.kok_depo.kullanici_eposta("patron@a.test")["id"]
    v = sistem.yon.post(f"/yonetim/kullanicilar/{kid}/sifre-sifirla").json()
    assert v["gecici_sifre"] and a.get("/panel/veri").status_code == 401
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.post("/giris", data={"eposta": "patron@a.test", "sifre": v["gecici_sifre"]}, follow_redirects=False).headers["location"] == "/sifre"
    sistem.yon.post(f"/yonetim/kullanicilar/{kid}/durum", json={"aktif": False})
    assert c.get("/sifre", follow_redirects=False).headers["location"] == "/giris"
    assert sistem.yon.post("/yonetim/kullanicilar/999/sifre-sifirla").status_code == 404
    # Orkeflow yöneticisinin şifresi bu uçtan sıfırlanamaz
    yid = sistem.main.kok_depo.kullanici_eposta(YONETICI[0])["id"]
    assert sistem.yon.post(f"/yonetim/kullanicilar/{yid}/sifre-sifirla").status_code == 404


def test_yonetici_firma_secer_panelini_gorur(sistem):
    y = sistem.yon
    assert y.get("/panel", follow_redirects=False).headers["location"] == "/yonetim"
    assert y.get("/panel/veri").status_code == 409
    liste = y.get("/yonetim/firmalar").json()["firmalar"]
    assert {f["id"] for f in liste} == {"a-gida", "b-gida"}
    assert y.post("/yonetim/firmalar/a-gida/gec").json()["git"] == "/panel"
    v = y.get("/panel/veri").json()
    assert v["firma"] == "A Gıda" and v["rol"] == "yonetici" and v["yonetim"] is True
    y.post("/yonetim/firmalar/b-gida/gec")
    assert y.get("/panel/veri").json()["firma"] == "B Gıda"
    assert y.post("/yonetim/firmalar/yok/gec").status_code == 404


def test_yonetim_dogrulamalari(sistem):
    y = sistem.yon
    r = y.post("/yonetim/firmalar", json={"id": "A Gıda!", "ad": "x", "eposta": "bozuk"})
    assert r.status_code == 422 and set(r.json()["hatalar"]) >= {"id", "ad"}
    r = y.post("/yonetim/firmalar", json={"id": "a-gida", "ad": "Tekrar", "eposta": "yeni@a.test"})
    assert r.status_code == 422 and "id" in r.json()["hatalar"]
    r = y.post("/yonetim/firmalar", json={"id": "c-gida", "ad": "C Gıda", "eposta": "patron@a.test"})
    assert r.status_code == 422 and "eposta" in r.json()["hatalar"]
    assert y.post("/yonetim/firmalar", json={"id": "varsayilan", "ad": "X", "eposta": "x@x.test"}).status_code == 422
    # aynı numara iki firmaya bağlanamaz
    r = y.post("/yonetim/firmalar/b-gida/numara", json={"kapso_numara_id": A_NUMARA})
    assert r.status_code == 422 and "A Gıda" in r.json()["hatalar"]["kapso_numara_id"]
    assert y.post("/yonetim/firmalar/b-gida/numara", json={"kapso_numara_id": "12ab"}).status_code == 422
    assert y.get("/yonetim/firmalar").json()["firmalar"][1]["kapso_numara_id"] == B_NUMARA
    # yeni firma kendi mesaj metinleri ve ayarlarıyla gelir
    y.post("/yonetim/firmalar", json={"id": "c-gida", "ad": "C Gıda", "eposta": "c@c.test"})
    d = sistem.main.kok_depo.firma("c-gida")
    assert d.ayarlar()["firma_adi"] == "C Gıda" and d.mesaj_metinleri() and d.urunler() == []


def test_hata_bildirimi_firmanin_taslaklarina_dusmez(sistem):
    b = sistem.main.baglamlar.al("a-gida")
    b.postaci.ilet([{"alici": None, "metin": "deneme hatası", "tur": "hata_bildirimi"}])
    assert b.depo.taslaklar() == []


def test_tek_firma_modunda_yonetim_yok(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("COK_FIRMA", "")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "musteri-sifre")
    import app.main as main
    main = importlib.reload(main)
    c = TestClient(main.app, base_url="https://test")
    c.post("/giris", data={"sifre": "yonetici-sifre"})
    assert c.get("/yonetim").status_code == 404 and c.get("/sifre").status_code == 404
    assert "E-posta" not in TestClient(main.app, base_url="https://test").get("/giris").text


def test_yonetici_giriste_dogrudan_panele_duser(sistem):
    kodlar = iter(sistem.kurtarma)  # aynı 30 saniyede tekrar giriş: doğrulama kodu ikinci kez geçmez, kurtarma kodu kullanılır

    def gir():
        c = TestClient(sistem.main.app, base_url="https://test")
        assert c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False).headers["location"] == "/iki-asama"
        assert c.post("/iki-asama", data={"kod": next(kodlar)}, follow_redirects=False).headers["location"] == "/secim"
        assert c.get("/panel", follow_redirects=False).status_code == 200
        return c, c.get("/panel/veri").json()["firma"]
    c, firma = gir()
    assert firma == "A Gıda"  # hiç geçiş yok: adına göre ilk aktif firma
    assert c.post("/yonetim/firmalar/b-gida/gec").status_code == 200
    assert gir()[1] == "B Gıda"  # en son girilen firma
    assert sistem.yon.post("/yonetim/firmalar/b-gida/durum", json={"durum": "durduruldu"}).status_code == 200
    assert gir()[1] == "A Gıda"  # durdurulan firmaya düşmez
