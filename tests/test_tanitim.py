"""tezgah.orkeflow.com: tanıtım sayfası, eski adresten yönlendirme, Cloudflare kapısı ve bot adresinin sabit kalması."""
import re

import pytest
from fastapi.testclient import TestClient

from tests.test_telegram import ANAHTAR, sistem  # noqa: F401  (fikstür)

YENI = "https://tezgah.orkeflow.com"
ESKI = "https://siparis-asistani-production.up.railway.app"
SIR = "k" * 40


def _ayar(s, **degerler):
    for ad, deger in degerler.items():
        object.__setattr__(s.main.ayar, ad, deger)


def _istemci(s, adres=YENI, **basliklar):
    return TestClient(s.main.app, base_url=adres, headers=basliklar)


def _kapi(s, ip="203.0.113.7", sir=SIR):
    """Cloudflare kapısından gelen istek: adres çubuğunda yeni alan adı, sunucuya ulaşan Host eski Railway adresi."""
    return _istemci(s, ESKI, **{"X-Tezgah-Kapi": sir, "X-Tezgah-Istemci": ip})


# ------------------------------------------------------------------ tanıtım sayfası
def test_kok_tanitim_sayfasini_verir(sistem):
    r = _istemci(sistem).get("/", follow_redirects=False)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert 'href="/giris"' in r.text and "Görüşme iste" in r.text
    assert "https://orkeflow.com/?hizmet=siparis-asistani#iletisim" in r.text
    assert f'<link rel="canonical" href="{YENI}/">' in r.text and "noindex" not in r.text
    assert r.headers["x-frame-options"] == "DENY" and "max-age=300" in r.headers["cache-control"]


def test_tanitim_metni_kurallara_uyar(sistem):
    sayfa = _istemci(sistem).get("/").text
    assert "{{" not in sayfa and "\u2014" not in sayfa and "\u2013" not in sayfa
    assert not re.search(r"[âîûÂÎÛ]", sayfa)
    # fiyat politikası: sitede fiyat yazmaz (örnek siparişin TL tutarları fiyat değildir)
    assert not re.search(r"\$|USD|1\.990|2\.890|lisans|KDV", sayfa)


def test_tanitim_dosyalari_acilir(sistem):
    c = _istemci(sistem)
    for yol in ("/", "/giris"):
        adresler = set(re.findall(r'(?:href|src|srcset)="(/varlik/[^"\s]+)', c.get(yol).text))
        assert adresler
        for a in adresler:
            r = c.get(a)
            assert r.status_code == 200, a
            assert "immutable" in r.headers["cache-control"], a


def test_robots_ve_site_haritasi(sistem):
    c = _istemci(sistem)
    robots = c.get("/robots.txt").text
    assert f"Sitemap: {YENI}/sitemap.xml" in robots and "Disallow: /panel" in robots
    assert "Disallow: /giris" not in robots   # taranmazsa sayfadaki noindex görülmez
    harita = c.get("/sitemap.xml")
    assert harita.headers["content-type"].startswith("application/xml") and re.findall(r"<loc>(.*?)</loc>", harita.text) == [f"{YENI}/"]


# ------------------------------------------------------------------ giriş ekranı
def test_giris_ekrani(sistem):
    r = _istemci(sistem).get("/giris")
    assert r.status_code == 200 and "{{" not in r.text and "noindex" in r.text
    assert "Sipariş paneline giriş" in r.text and 'name="eposta"' in r.text
    assert 'href="/"' in r.text   # tanıtım sayfasına dönüş
    assert r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"


# ------------------------------------------------------------------ eski adres
@pytest.mark.parametrize("yol", ["/", "/giris"])
def test_eski_adres_yeni_adrese_gider(sistem, yol):
    _ayar(sistem, PANEL_ADRESI=YENI)
    r = _istemci(sistem, ESKI).get(yol, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == YENI + yol


def test_eski_adreste_makine_uclari_ve_acik_oturum_calisir(sistem):
    _ayar(sistem, PANEL_ADRESI=YENI)
    c = _istemci(sistem, ESKI)
    assert c.get("/saglik", follow_redirects=False).status_code == 200
    assert c.post("/webhook/telegram/" + "a" * 43, json={}, follow_redirects=False).status_code == 403
    assert c.get("/ic/bot-yoneticisi/firma/gunes", follow_redirects=False).status_code == 404
    assert c.post("/giris", data={"eposta": "x@y.test", "sifre": "yanlis"}, follow_redirects=False).status_code == 401
    assert c.get("/panel", follow_redirects=False).headers["location"] == "/giris"


def test_panel_adresi_eskiyken_yonlenmez(sistem):
    _ayar(sistem, PANEL_ADRESI=ESKI)
    c = _istemci(sistem, ESKI)
    assert c.get("/", follow_redirects=False).status_code == 200
    assert c.get("/giris", follow_redirects=False).status_code == 200


# ------------------------------------------------------------------ Cloudflare kapısı
def test_kapidan_gelen_yonlenmez(sistem):
    _ayar(sistem, PANEL_ADRESI=YENI, KAPI_SIRRI=SIR)
    assert _kapi(sistem).get("/", follow_redirects=False).status_code == 200
    assert _kapi(sistem).get("/giris", follow_redirects=False).status_code == 200
    # sırrı bilmeyen kapı sayılmaz
    assert _kapi(sistem, sir="yanlis").get("/", follow_redirects=False).status_code == 302


def test_kisa_ya_da_bos_sir_kapiyi_acmaz(sistem):
    for sir in ("", "kisa"):
        _ayar(sistem, PANEL_ADRESI=YENI, KAPI_SIRRI=sir)
        assert _kapi(sistem, sir=sir).get("/", follow_redirects=False).status_code == 302


def test_deneme_siniri_kapida_ziyaretciye_gore(sistem):
    """Bütün ziyaretçiler Cloudflare'in adresinden gelir: gerçek adres okunmazsa bir kişinin hatası herkesi kilitler."""
    _ayar(sistem, KAPI_SIRRI=SIR)
    for i in range(8):
        assert _kapi(sistem, "203.0.113.7").post("/giris", data={"eposta": f"a{i}@y.test", "sifre": "yanlis"}).status_code == 401
    assert _kapi(sistem, "203.0.113.7").post("/giris", data={"eposta": "b@y.test", "sifre": "yanlis"}).status_code == 429
    assert _kapi(sistem, "198.51.100.9").post("/giris", data={"eposta": "c@y.test", "sifre": "yanlis"}).status_code == 401


def test_ziyaretci_adresi_sirsiz_degistirilemez(sistem):
    _ayar(sistem, KAPI_SIRRI=SIR)
    for i in range(8):
        _kapi(sistem, f"198.51.100.{i}", sir="yanlis").post("/giris", data={"eposta": f"a{i}@y.test", "sifre": "yanlis"})
    assert _kapi(sistem, "198.51.100.99", sir="yanlis").post("/giris", data={"eposta": "b@y.test", "sifre": "yanlis"}).status_code == 429


# ------------------------------------------------------------------ bot adresi
def test_bot_adresi_panel_adresiyle_degismez(sistem):
    _ayar(sistem, PANEL_ADRESI=ESKI)
    assert sistem.yon.post("/yonetim/firmalar/gunes/telegram", json={"anahtar": ANAHTAR}).status_code == 200
    f = sistem.main.kok_depo.firma_al("gunes")
    once = sistem.main._webhook_adresi(f)
    _ayar(sistem, PANEL_ADRESI=YENI, WEBHOOK_ADRESI=ESKI)
    assert sistem.main._webhook_adresi(f) == once and once.startswith(ESKI)
    # yeniden bağlanan bot da eski adrese kurulur; kişinin gördüğü düğme yeni adrese gider
    assert sistem.yon.post("/yonetim/firmalar/gunes/telegram", json={"anahtar": ANAHTAR}).status_code == 200
    assert [g for _, y, g in sistem.tg.cagrilar if y == "setWebhook"][-1]["url"] == once
    assert sistem.main._panel_dugmesi()[0][0]["url"] == YENI + "/panel#siparisler"


def test_webhook_adresi_bossa_panel_adresi(sistem):
    _ayar(sistem, PANEL_ADRESI=ESKI, WEBHOOK_ADRESI="")
    assert sistem.main._mesaj_tabani() == ESKI
