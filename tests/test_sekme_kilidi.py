"""Sekme kilidi ve firma geçişi: panel işlemi yalnız sekmenin açıldığı firmada yapılır, geçiş yalnız onaylı POST ile olur."""
import re

import pytest
from fastapi.testclient import TestClient

from tests.test_cok_firma import YONETICI, _giris, sistem, totp  # noqa: F401 (sistem: fixture)

pytestmark = pytest.mark.sekmesiz   # başlıkları conftest eklemesin; burada elle denenir


def _basliklar(c):
    """Tarayıcının yaptığı: panel sayfasını açar, sayfaya yazılmış firma ve anahtarı okur."""
    s = c.get("/panel").text
    return {"X-Firma": re.search(r'data-firma="([^"]*)"', s).group(1),
            "X-Sekme-Anahtari": re.search(r'data-anahtar="([^"]*)"', s).group(1)}


def _yonetim_basligi(c):
    return {"X-Sekme-Anahtari": re.search(r'data-anahtar="([^"]*)"', c.get("/yonetim").text).group(1)}


def _gec(c, fid):
    """Yönetici onay ekranından geçer."""
    r = c.get(f"/panel/ac/{fid}", follow_redirects=False)
    if r.status_code == 303:
        return r
    anahtar = re.search(r'name="anahtar" value="([^"]+)"', r.text).group(1)
    return c.post(f"/panel/ac/{fid}", data={"anahtar": anahtar}, follow_redirects=False)


def _urunler(s, fid):
    d = s.main.baglamlar.al(fid)
    return d.katalog.urunler


URUN = {"kod": "X1", "ad": "Kilit Ürünü", "birim": "adet", "fiyat": "10", "stok": "5", "aktif": True}


def test_get_ile_firma_degismez(sistem):
    c = sistem.yon
    _gec(c, "a-gida")
    r = c.get("/panel/ac/b-gida", follow_redirects=False)
    assert r.status_code == 200 and "B Gıda" in r.text and "A Gıda" in r.text
    assert c.get("/panel/firma").json()["firma_adi"] == "A Gıda"      # oturum hâlâ A'da
    assert _basliklar(c)["X-Firma"] == "a-gida"
    assert c.get("/panel/ac/a-gida", follow_redirects=False).headers["location"] == "/panel"
    assert c.get("/panel/ac/yok-firma", follow_redirects=False).headers["location"] == "/yonetim"


def test_gecis_onayi_anahtar_ister(sistem):
    c = sistem.yon
    _gec(c, "a-gida")
    sayfa = c.get("/panel/ac/b-gida").text
    b_anahtari = re.search(r'name="anahtar" value="([^"]+)"', sayfa).group(1)
    panel = _basliklar(c)["X-Sekme-Anahtari"]
    for veri in ({}, {"anahtar": "x"}, {"anahtar": panel}, {"anahtar": "ğ"}):
        assert c.post("/panel/ac/b-gida", data=veri, follow_redirects=False).status_code == 403
    assert c.post("/panel/ac/a-gida", data={"anahtar": b_anahtari}, follow_redirects=False).status_code == 403
    assert _basliklar(c)["X-Firma"] == "a-gida"
    assert c.post("/panel/ac/b-gida", data={"anahtar": b_anahtari}, follow_redirects=False).headers["location"] == "/panel"
    assert _basliklar(c)["X-Firma"] == "b-gida"
    m = _giris(sistem, "a-gida")   # müşteri yöneticinin anahtarıyla da geçemez
    assert m.post("/panel/ac/b-gida", data={"anahtar": b_anahtari}, follow_redirects=False).status_code == 403


def test_get_disi_butun_uclar_korunur(sistem):
    """Yeni eklenen bir uç da korunmasız kalamaz: uç listesi taranır."""
    c = sistem.yon
    _gec(c, "a-gida")
    denenen = 0
    for r in sistem.main.app.routes:
        yol, yontemler = getattr(r, "path", ""), getattr(r, "methods", None) or set()
        if not yol.startswith(("/panel", "/yonetim", "/test/")):
            continue
        for y in yontemler - {"GET", "HEAD", "OPTIONS"}:
            adres = re.sub(r"\{[^}]+\}", "a-gida", yol)
            for h in ({}, {"X-Firma": "a-gida", "X-Sekme-Anahtari": "0" * 64}):
                assert c.request(y, adres, headers=h, follow_redirects=False).status_code == 403, (y, yol, h)
            denenen += 1
    assert denenen > 30


def test_iki_sekme_eski_sekme_islem_yapamaz(sistem):
    c = sistem.yon
    _gec(c, "a-gida")
    a = _basliklar(c)
    assert c.post("/panel/urunler", json=URUN, headers=a).status_code == 200, "kendi firmasında çalışır"
    _gec(c, "b-gida")
    b = _basliklar(c)
    a_once, b_once = list(_urunler(sistem, "a-gida")), list(_urunler(sistem, "b-gida"))
    firma_once = [c.get("/panel/firma", headers=b).json()]
    for yol, govde in (("/panel/urunler", {**URUN, "kod": "X2"}), ("/panel/bayiler", {"bayi_adi": "Y", "telefon": "05321112233"}),
                       ("/panel/firma", {"firma_adi": "Bozuk"}), ("/panel/siparis/1/karar", {"karar": "onayla"}),
                       ("/panel/siparis/1/durum", {"durum": "iptal"}), ("/panel/gonderim-modu", {"mod": "otomatik"}),
                       ("/panel/icmal", {}), ("/panel/urunler/X1/hizli", {"stok": 1})):
        r = c.post(yol, json=govde, headers=a)
        assert r.status_code == 409 and r.json()["sekme_kilidi"] is True, yol
        assert "A Gıda" in r.json()["hata"] and "B Gıda" in r.json()["hata"]
    assert list(_urunler(sistem, "a-gida")) == a_once and list(_urunler(sistem, "b-gida")) == b_once
    assert [c.get("/panel/firma", headers=b).json()] == firma_once
    # okuma da karışmaz: eski sekme B'nin verisini gösteremez, Excel bağlantısı B'nin dosyasını indirmez
    assert c.get("/panel/veri", headers=a).status_code == 409
    x = c.get("/panel/urunler.xlsx?sekme_firma=a-gida")
    assert x.status_code == 409 and "text/html" in x.headers["content-type"]
    assert c.get("/panel/urunler.xlsx?sekme_firma=b-gida").status_code == 200
    # A'nın anahtarını B diye sunmak da geçmez
    assert c.post("/panel/urunler", json=URUN, headers={**a, "X-Firma": "b-gida"}).status_code == 403
    assert c.post("/panel/urunler", json=URUN, headers=b).status_code == 200


def test_anahtar_kullaniciya_ve_firmaya_bagli(sistem):
    a, b = _giris(sistem, "a-gida"), _giris(sistem, "b-gida")
    ha, hb = _basliklar(a), _basliklar(b)
    assert a.post("/panel/urunler", json=URUN, headers=ha).status_code == 200
    assert a.post("/panel/urunler", json=URUN, headers={**hb, "X-Firma": "a-gida"}).status_code == 403
    assert a.post("/panel/urunler", json=URUN, headers=hb).status_code == 403
    _gec(sistem.yon, "a-gida")
    assert a.post("/panel/urunler", json=URUN, headers=_basliklar(sistem.yon)).status_code == 403


def test_yonetim_islemi_anahtar_ister(sistem):
    c = sistem.yon
    g = {"durum": "durduruldu"}
    _gec(c, "a-gida")
    assert c.post("/yonetim/firmalar/b-gida/durum", json=g).status_code == 403
    assert c.post("/yonetim/firmalar/b-gida/durum", json=g, headers=_basliklar(c)).status_code == 403   # panel anahtarı burada geçmez
    assert c.post("/yonetim/firmalar/b-gida/gec", headers=_yonetim_basligi(c)).status_code == 200
    assert _basliklar(c)["X-Firma"] == "b-gida"
    assert c.post("/yonetim/firmalar/b-gida/durum", json=g, headers=_yonetim_basligi(c)).status_code == 200


def test_musteri_baska_firmayi_acamaz(sistem):
    a = _giris(sistem, "a-gida")
    r = a.get("/panel/ac/b-gida", follow_redirects=False)
    assert r.headers["location"] == "/panel"
    assert _basliklar(a)["X-Firma"] == "a-gida" and a.get("/panel/firma").json()["firma_adi"] == "A Gıda"


def test_oturumsuz_giristen_sonra_hedef_onayi(sistem):
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.get("/panel/ac/b-gida", follow_redirects=False).headers["location"] == "/giris"
    r = c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False)
    assert r.headers["location"] == "/iki-asama"                                    # kod adımı atlanmaz
    assert c.get("/panel/ac/b-gida", follow_redirects=False).headers["location"] == "/iki-asama"
    assert c.post("/panel/ac/b-gida", data={"anahtar": "x"}, follow_redirects=False).headers["location"] == "/iki-asama"
    r = c.post("/iki-asama", data={"kod": totp(sistem.gizli, 1)}, follow_redirects=False)
    assert r.headers["location"] == "/panel/ac/b-gida"
    assert "B Gıda" in c.get("/panel/ac/b-gida").text                               # yine onay ekranı
    assert _basliklar(c)["X-Firma"] == "a-gida"
    assert c.get("/giris", follow_redirects=False).headers["location"] == "/secim"  # hedef bir kez kullanılır


def test_oturumsuz_musteri_kendi_paneline_gider(sistem):
    _giris(sistem, "a-gida")
    c = TestClient(sistem.main.app, base_url="https://test")
    c.get("/panel/ac/b-gida", follow_redirects=False)
    c.post("/giris", data={"eposta": "patron@a.test", "sifre": "kendi-sifrem-123"})
    assert _basliklar(c)["X-Firma"] == "a-gida"


@pytest.mark.parametrize("kotu", ["//kotu.test", "%2F%2Fkotu.test", "A_BUYUK", "<script>", "a" * 60])
def test_bozuk_hedef_tasinmaz(sistem, kotu):
    c = TestClient(sistem.main.app, base_url="https://test")
    r = c.get(f"/panel/ac/{kotu}", follow_redirects=False)
    assert "hedef_firma" not in r.headers.get("set-cookie", "")
    assert r.status_code in (303, 404) and "kotu" not in r.headers.get("location", "")


def test_yonetici_seridi(sistem):
    _gec(sistem.yon, "b-gida")
    s = sistem.yon.get("/panel").text
    assert "B Gıda" in s and 'id="yonetici-seridi"' in s and "firmasının panelini yönetiyorsunuz" in s
    assert 'id="yonetici-seridi"' not in _giris(sistem, "a-gida").get("/panel").text


def test_firma_adi_sayfaya_kacisli_yazilir(sistem):
    sistem.main.kok_depo.firma_guncelle("b-gida", ad='"><img src=x onerror=alert(1)>{{SERIT}}')
    assert "<img src=x" not in sistem.yon.get("/panel/ac/b-gida").text
    _gec(sistem.yon, "b-gida")
    assert "<img src=x" not in sistem.yon.get("/panel").text


def test_sekme_ucu_oturum_ister(sistem):
    assert TestClient(sistem.main.app, base_url="https://test").get("/panel/sekme").status_code == 401
    a = _giris(sistem, "a-gida")
    v = a.get("/panel/sekme").json()
    assert v == {"firma": "a-gida", "anahtar": _basliklar(a)["X-Sekme-Anahtari"]}
