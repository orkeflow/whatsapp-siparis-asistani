"""Orkeflow Bot Manager iç kapısı: imzalı istekle bot bağlama/kaldırma; imzasız, eski ya da kapalı kapı reddedilir."""
import hashlib
import hmac
import json
import time

from fastapi.testclient import TestClient

from tests.test_telegram import ANAHTAR, sistem  # noqa: F401  (fikstür)

GIZLI = "k" * 40


def _imzali(s, yontem, yol, veri=None, gizli=GIZLI, zaman=None):
    govde = json.dumps(veri).encode() if veri is not None else b""
    z = str(int(zaman if zaman is not None else time.time()))
    imza = hmac.new(gizli.encode(), f"{z}.{yontem}.{yol}.{hashlib.sha256(govde).hexdigest()}".encode(), hashlib.sha256).hexdigest()
    c = TestClient(s.main.app, base_url="https://test")
    return c.request(yontem, yol, content=govde, headers={"X-Orkeflow-Zaman": z, "X-Orkeflow-Imza": imza,
                                                          "Content-Type": "application/json"})


def _ac(s):
    object.__setattr__(s.main.ayar, "BOT_YONETICISI_ANAHTARI", GIZLI)


def test_anahtar_yoksa_kapi_yok(sistem):
    assert _imzali(sistem, "GET", "/ic/bot-yoneticisi/firma/gunes").status_code == 404


def test_imzali_bagla_firma_kaldir(sistem):
    _ac(sistem)
    r = _imzali(sistem, "GET", "/ic/bot-yoneticisi/firma/gunes")
    assert r.status_code == 200 and r.json()["telegram_bot"] is None
    r = _imzali(sistem, "POST", "/ic/bot-yoneticisi/telegram-bagla", {"firma_id": "gunes", "anahtar": ANAHTAR})
    assert r.status_code == 200, r.text
    assert r.json()["telegram_bot"] == "gunes_siparis_bot" and ANAHTAR not in r.text
    f = sistem.main.kok_depo.firma_al("gunes")
    assert f["kanal"] == "telegram" and ANAHTAR not in f["telegram_bot_gizli"]
    kur = [g for _, y, g in sistem.tg.cagrilar if y == "setWebhook"][-1]
    assert kur["url"] == f"https://test/webhook/telegram/{f['telegram_anahtar']}"
    # aynı bot tekrar bağlanabilir (token değişimi)
    assert _imzali(sistem, "POST", "/ic/bot-yoneticisi/telegram-bagla", {"firma_id": "gunes", "anahtar": ANAHTAR}).status_code == 200
    r = _imzali(sistem, "POST", "/ic/bot-yoneticisi/telegram-kaldir", {"firma_id": "gunes"})
    assert r.status_code == 200 and r.json()["telegram_bot"] is None
    assert sistem.main.kok_depo.firma_al("gunes")["telegram_bot_gizli"] is None


def test_baska_bot_bagliyken_uzerine_yazilmaz(sistem):
    _ac(sistem)
    assert sistem.yon.post("/yonetim/firmalar/gunes/telegram", json={"anahtar": ANAHTAR}).status_code == 200
    sistem.main.kok_depo.firma_guncelle("gunes", telegram_bot_adi="eski_bot")
    r = _imzali(sistem, "POST", "/ic/bot-yoneticisi/telegram-bagla", {"firma_id": "gunes", "anahtar": ANAHTAR})
    assert r.status_code == 409 and "eski_bot" in r.text


def test_yanlis_imza_eski_zaman_ve_degisen_govde_reddedilir(sistem):
    _ac(sistem)
    assert _imzali(sistem, "GET", "/ic/bot-yoneticisi/firma/gunes", gizli="y" * 40).status_code == 403
    assert _imzali(sistem, "GET", "/ic/bot-yoneticisi/firma/gunes", zaman=time.time() - 3600).status_code == 403
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.get("/ic/bot-yoneticisi/firma/gunes").status_code == 403
    # imza bir gövde için atılıp başka gövde gönderilirse
    z = str(int(time.time()))
    govde = json.dumps({"firma_id": "gunes", "anahtar": ANAHTAR}).encode()
    imza = hmac.new(GIZLI.encode(), f"{z}.POST./ic/bot-yoneticisi/telegram-kaldir.{hashlib.sha256(b'{}').hexdigest()}".encode(),
                    hashlib.sha256).hexdigest()
    r = c.post("/ic/bot-yoneticisi/telegram-kaldir", content=govde, headers={"X-Orkeflow-Zaman": z, "X-Orkeflow-Imza": imza})
    assert r.status_code == 403


def test_olmayan_firma_404(sistem):
    _ac(sistem)
    assert _imzali(sistem, "GET", "/ic/bot-yoneticisi/firma/yok").status_code == 404


def test_hatali_anahtar_reddedilir(sistem):
    _ac(sistem)
    r = _imzali(sistem, "POST", "/ic/bot-yoneticisi/telegram-bagla", {"firma_id": "gunes", "anahtar": "yanlis"})
    assert r.status_code == 422
