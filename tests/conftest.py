import pytest


@pytest.fixture(autouse=True)
def _yapay_zeka_kapali(monkeypatch):
    # .env'deki gerçek OpenAI anahtarı testlerde kullanılmasın (ağa çıkmasın, ücret yazmasın)
    monkeypatch.setenv("OPENAI_API_KEY", "")
    # teknisyen testlerde sahibe mail atmasın (gerekirse test kendi sahte kanalını takar)
    monkeypatch.setenv("SAHIP_EPOSTA", "")
    # .env'deki DATABASE_URL CANLI veritabanıdır: hiçbir test ona bağlanmasın (test kendi adresini verir)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("DATABASE_ADMIN_URL", "")
    monkeypatch.setenv("TEZGAH_DATABASE_URL", "")   # sesli veritabanı: aynı sebeple


def pytest_configure(config):
    config.addinivalue_line("markers", "sekmesiz: istemci sekme başlıklarını kendisi göndermesin (test elle dener)")


_BASLIKSIZ = []   # doluyken istemci başlık eklemez


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """sekmesiz testlerde hazırlık (firma açma) başlıklarla, testin kendisi başlıksız koşar."""
    if item.get_closest_marker("sekmesiz"):
        _BASLIKSIZ.append(1)
    yield
    _BASLIKSIZ.clear()


@pytest.fixture(autouse=True)
def _panel_sekmesi(monkeypatch):
    """Çok firmalı panelde yazan istekler sayfadaki anahtarı taşır. İstemci tarayıcıdaki sekme.js gibi davranır: oturum
    çerezindeki kullanıcı ve firma için başlıkları ekler. Korumanın kendisi test_sekme_kilidi.py'de elle denenir."""
    import sys
    from fastapi.testclient import TestClient
    asil = TestClient.request

    def istek(self, method, url, **k):
        yol, main = str(url), sys.modules.get("app.main")
        if not _BASLIKSIZ and method.upper() not in ("GET", "HEAD") and yol.startswith(("/panel", "/yonetim", "/test/")) and main and main.COK:
            v = main.kullanici_cerezi.coz((self.cookies.get(main.CEREZ) or "").strip('"'))
            kul = main.kok_depo.kullanici_al(v["u"]) if v else None
            if kul:
                yonetim = yol.startswith("/yonetim")
                firma = "" if yonetim else v.get("f") or ""
                h = {"X-Firma": firma, "X-Sekme-Anahtari": main._sekme_anahtari(kul, "yonetim" if yonetim else "panel", firma)}
                k["headers"] = {**h, **dict(k.get("headers") or {})}
        return asil(self, method, url, **k)
    monkeypatch.setattr(TestClient, "request", istek)
