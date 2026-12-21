"""Teknisyen çok firmalı kurulumda: panel uyarısı yalnız kendi firmasına, WhatsApp kopması Telegram'a, hata haberi
Telegram ayarlıysa WhatsApp'a gitmez, takılan bayi mesajı yalnız kendi firmasında yeniden işlenir, yönetim ekranı."""
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app.mesajlasma import KapsoGonderici
from tests.test_cok_firma import A_NUMARA, BAYI, TZ, _giris, _kapso, _veri_ekle, sistem  # noqa: F401
from tests.test_teknisyen import Bozuk, SahteTelegram, Saat


def _saat(sistem, an=datetime(2026, 11, 5, 11, 0, tzinfo=TZ)):
    saat = Saat(an)
    for fid in ("a-gida", "b-gida"):
        sistem.main.baglamlar.al(fid).asistan._simdi = saat
    sistem.main.teknisyen._simdi = saat
    sistem.main.teknisyen.telegram = SahteTelegram()
    return saat


def test_panel_uyarisi_yalniz_kendi_firmasinda(sistem):
    a, b = _giris(sistem, "a-gida"), _giris(sistem, "b-gida", "b-sifresi-123")
    _veri_ekle(a, "A"); _veri_ekle(b, "B")
    assert a.post("/panel/urunler", json={"kod": "YAG-5", "ad": "A Yağ 5 lt", "birim": "koli", "fiyat": "", "stok": "4"}).status_code == 200
    ua = a.get("/panel/veri").json()["uyarilar"]
    assert [u["tur"] for u in ua] == ["urun_eksik"] and "A Yağ 5 lt" in ua[0]["aciklama"]
    assert b.get("/panel/veri").json()["uyarilar"] == []
    assert sistem.main.kok_depo.firma("b-gida").bulgular() == []
    # fiyat girilince uyarı kalkar
    assert a.post("/panel/urunler", json={"kod": "YAG-5", "eski_kod": "YAG-5", "ad": "A Yağ 5 lt", "birim": "koli",
                                         "fiyat": "250", "stok": "4"}).status_code == 200
    assert a.get("/panel/veri").json()["uyarilar"] == []


def test_kopan_whatsapp_panelde_ve_telegramda(sistem):
    _saat(sistem)
    sistem.main.kok_depo.firma_guncelle("a-gida", baglanti_durumu="koptu")
    sistem.main.teknisyen.tur()
    tg = sistem.main.teknisyen.telegram.giden
    assert len(tg) == 1 and "A Gıda" in tg[0] and "koptu" in tg[0] and "B Gıda" not in tg[0]
    a = _giris(sistem, "a-gida")
    assert [u["tur"] for u in a.get("/panel/veri").json()["uyarilar"]] == ["whatsapp_koptu"]
    sistem.main.kok_depo.firma_guncelle("a-gida", baglanti_durumu="bagli")
    assert a.get("/panel/veri").json()["uyarilar"] == []


def test_telegram_ayarliysa_hata_haberi_whatsappa_gitmez(sistem, monkeypatch):
    m = sistem.main
    b = m.baglamlar.al("a-gida")
    monkeypatch.setattr(m.ayar, "YONETICI_TELEFON", "905009998877")
    monkeypatch.setattr(b.postaci, "sistem", (KapsoGonderici(m.ayar, "9990009"), m.kok_depo))
    sistem.kayit.giden.clear()
    b.postaci.ilet([{"alici": None, "metin": "deneme hatası", "tur": "hata_bildirimi"}])
    assert [n for n, _ in sistem.kayit.giden] == ["9990009"]   # Telegram yokken eskisi gibi WhatsApp
    sistem.kayit.giden.clear()
    for ad, deger in (("SAHIP_EPOSTA", "sahip@ornek.com"), ("GMAIL_ISTEMCI_ID", "i"), ("GMAIL_ISTEMCI_SIRRI", "s"),
                      ("GMAIL_YENILEME_JETONU", "j"), ("GMAIL_GONDEREN", "info@ornek.com")):
        monkeypatch.setattr(m.ayar, ad, deger)
    assert b.postaci.ilet([{"alici": None, "metin": "deneme hatası", "tur": "hata_bildirimi"}]) == [{"durum": "teknisyene"}]
    assert sistem.kayit.giden == [] and b.depo.taslaklar() == []


def test_takilan_bayi_mesaji_kendi_firmasinda_yeniden_islenir(sistem, monkeypatch):
    a = _giris(sistem, "a-gida")
    _veri_ekle(a, "A")
    saat = _saat(sistem)
    asistan = sistem.main.baglamlar.al("a-gida").asistan
    asil = asistan._isle
    monkeypatch.setattr(asistan, "_isle", lambda t, m: (_ for _ in ()).throw(Bozuk("bozuk yol")))
    assert _kapso(sistem, A_NUMARA, "10 çuval un", "wamid.t1").status_code == 200
    da, db = sistem.main.kok_depo.firma("a-gida"), sistem.main.kok_depo.firma("b-gida")
    assert len(da.takilanlar("bekliyor")) == 1 and db.takilanlar() == []
    monkeypatch.setattr(asistan, "_isle", asil)
    saat.ileri(minutes=5)
    sistem.main.teknisyen.tur()
    assert da.takilanlar()[0]["durum"] == "yeniden_islendi"
    bekleyen = da.taslaklar("bekliyor")
    assert bekleyen and bekleyen[0]["alici"] == BAYI and "Un 50 kg" in bekleyen[0]["metin"]   # onay modunda taslak
    assert db.taslaklar() == []
    # aynı turda kendiliğinden düzeldi: Telegram'a gitmez, yönetim ekranında düzelmiş olarak görünür
    assert sistem.main.teknisyen.telegram.giden == []
    assert [r["durum"] for r in da.bulgular()] == ["duzeldi"]


def test_yonetim_teknisyen_bolumu(sistem):
    _saat(sistem)
    sistem.main.kok_depo.log("webhook_isle", None, None, hata="KeyError: 'x'")
    sistem.main.teknisyen.tur()
    v = sistem.yon.get("/yonetim/teknisyen").json()
    assert v["son_tur"]["kontroller"]["veritabani"] == "tamam" and v["telegram"] is True
    assert any(r["firma"] == "Sistem" and r["tur"] == "KeyError" and r["durum"] == "acik" for r in v["bulgular"])
    # firma kullanıcısı ve oturumsuz istek göremez
    a = _giris(sistem, "a-gida")
    assert a.get("/yonetim/teknisyen", follow_redirects=False).status_code in (303, 401, 403)
    assert TestClient(sistem.main.app, base_url="https://test").get("/yonetim/teknisyen", follow_redirects=False).status_code in (303, 401, 403)
