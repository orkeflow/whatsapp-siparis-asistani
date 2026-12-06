"""Telegram kanalı uçtan uca: yönetici firmaya bot bağlar, bayi botu başlatıp numarasını paylaşır, sipariş verir.

Telegram'a gidilmez: telegram._istek sahte bir kayda yazar. WhatsApp (Kapso) kenarda kalır, eski testleri ayrıdır.
"""
import importlib
import json

import pytest
from fastapi.testclient import TestClient

from tests.test_cok_firma import YONETICI, iki_asama_kur

ANAHTAR = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw"
BAYI = "905301110001"
RAPOR = "905321234567"


class SahteTelegram:
    def __init__(self):
        self.cagrilar = []
        self.sayac = 100

    def __call__(self, anahtar, yontem, govde=None, zaman=20):
        self.cagrilar.append((anahtar, yontem, govde or {}))
        if yontem == "getMe":
            return {"id": 1, "username": "gunes_siparis_bot", "first_name": "Güneş Gıda Sipariş"}
        if yontem == "sendMessage":
            self.sayac += 1
            return {"message_id": self.sayac}
        return True

    def mesajlar(self):
        return [g for _, y, g in self.cagrilar if y == "sendMessage"]


@pytest.fixture
def sistem(monkeypatch):
    for ad, deger in {"DATABASE_URL": "sqlite:///:memory:", "COK_FIRMA": "evet", "DEMO_MODU": "", "ORNEK_VERI": "",
                      "OTURUM_ANAHTARI": "t" * 40, "YONETICI_EPOSTA": YONETICI[0], "PANEL_SIFRE": YONETICI[1],
                      "MUSTERI_SIFRE": "", "TEST_UCU_ACIK": "", "GONDERIM_YOLU": "kapso", "KAPSO_API_KEY": "",
                      "KAPSO_PHONE_NUMBER_ID": "", "KAPSO_WEBHOOK_SECRET": "x", "YONETICI_TELEFON": "",
                      "GMAIL_ISTEMCI_ID": "", "GMAIL_ISTEMCI_SIRRI": "", "GMAIL_YENILEME_JETONU": "", "GMAIL_GONDEREN": "",
                      "PANEL_ADRESI": "https://test", "SIFRELEME_ANAHTARI": "s" * 40, "IKI_ASAMA": "evet"}.items():
        monkeypatch.setenv(ad, deger)
    import app.main as main
    main = importlib.reload(main)
    from app import telegram
    tg = SahteTelegram()
    monkeypatch.setattr(telegram, "_istek", tg)
    yon = TestClient(main.app, base_url="https://test")
    yon.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False)
    iki_asama_kur(yon)
    r = yon.post("/yonetim/firmalar", json={"id": "gunes", "ad": "Güneş Gıda", "eposta": "patron@g.test", "yetkili_adi": "Patron"})
    assert r.status_code == 200, r.text
    assert yon.post("/yonetim/firmalar/gunes/deneme-baslat").status_code == 200
    d = main.kok_depo.firma("gunes")
    d.bayi_kaydet({"telefon": BAYI, "bayi_adi": "Yıldız Market", "iskonto_orani": 0, "aktif": True})
    d.urun_kaydet({"kod": "YAG5", "ad": "Ayçiçek Yağı 5 L", "birim": "koli", "fiyat": 100, "stok": 50, "aktif": True})
    d.ayar_kaydet({"toptanci_telefon": RAPOR, "gonderim_modu": "otomatik"})
    s = type("S", (), {})()
    s.main, s.yon, s.tg, s.depo = main, yon, tg, d
    return s


def _bagla(s):
    r = s.yon.post("/yonetim/firmalar/gunes/telegram", json={"anahtar": ANAHTAR})
    assert r.status_code == 200, r.text
    return r.json()


def _gizli(s):
    return s.main.kok_depo.firma_al("gunes")["telegram_anahtar"]


def _yolla(s, guncelleme, gizli=None):
    g = gizli or _gizli(s)
    c = TestClient(s.main.app, base_url="https://test")
    return c.post(f"/webhook/telegram/{g}", json=guncelleme, headers={"X-Telegram-Bot-Api-Secret-Token": s.main._telegram_basligi(g)})


_uid = iter(range(1, 10_000))


def _metin(s, kullanici, metin):
    return _yolla(s, {"update_id": next(_uid), "message": {"message_id": 1, "from": {"id": kullanici},
                                                           "chat": {"id": kullanici, "type": "private"}, "text": metin}})


def _kisi(s, kullanici, telefon, kisi_id=None):
    return _yolla(s, {"update_id": next(_uid), "message": {"message_id": 1, "from": {"id": kullanici},
                                                           "chat": {"id": kullanici, "type": "private"},
                                                           "contact": {"phone_number": telefon, "user_id": kisi_id or kullanici}}})


def _dugme(s, kullanici, veri):
    return _yolla(s, {"update_id": next(_uid), "callback_query": {"id": "cb1", "from": {"id": kullanici}, "data": veri,
                                                                 "message": {"message_id": 5, "chat": {"id": kullanici, "type": "private"}}}})


# ------------------------------------------------------------------ bot bağlama
def test_bot_baglanir_anahtar_sifreli_saklanir_ve_cevapta_yok(sistem):
    v = _bagla(sistem)
    assert v["kanal"] == "telegram" and v["telegram"]["bot"] == "gunes_siparis_bot"
    assert v["telegram"]["link"] == "https://t.me/gunes_siparis_bot"
    assert ANAHTAR not in json.dumps(v)
    f = sistem.main.kok_depo.firma_al("gunes")
    assert ANAHTAR not in (f["telegram_bot_gizli"] or "") and f["telegram_anahtar"]
    kur = [g for _, y, g in sistem.tg.cagrilar if y == "setWebhook"][0]
    assert kur["url"] == f"https://test/webhook/telegram/{f['telegram_anahtar']}"
    assert kur["secret_token"] == sistem.main._telegram_basligi(f["telegram_anahtar"])
    assert kur["secret_token"] != f["telegram_anahtar"]   # adres bilinse de başlık bilinmez
    loglar = json.dumps(sistem.main.kok_depo._calistir("SELECT * FROM islem_log", getir="hepsi"), default=str)
    assert ANAHTAR not in loglar


def test_hatali_anahtar_reddedilir(sistem):
    r = sistem.yon.post("/yonetim/firmalar/gunes/telegram", json={"anahtar": "yanlis"})
    assert r.status_code == 422 or r.status_code == 400
    assert sistem.main.kok_depo.firma_al("gunes")["telegram_bot_gizli"] is None


def test_ayni_bot_iki_firmaya_baglanamaz(sistem):
    _bagla(sistem)
    sistem.yon.post("/yonetim/firmalar", json={"id": "ay", "ad": "Ay Gıda", "eposta": "p@ay.test", "yetkili_adi": "P"})
    r = sistem.yon.post("/yonetim/firmalar/ay/telegram", json={"anahtar": ANAHTAR})
    assert r.status_code in (400, 422) and "Güneş Gıda" in r.text


def test_bot_kaldirilinca_mesaj_islenmez(sistem):
    _bagla(sistem)
    gizli = _gizli(sistem)
    assert sistem.yon.post("/yonetim/firmalar/gunes/telegram/kaldir").status_code == 200
    assert _yolla(sistem, {"update_id": 1}, gizli=gizli).status_code == 403


# ------------------------------------------------------------------ güvenlik
def test_yanlis_gizli_baslik_403(sistem):
    _bagla(sistem)
    g = _gizli(sistem)
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.post(f"/webhook/telegram/{g}", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "baska"}).status_code == 403
    assert c.post(f"/webhook/telegram/{g}", json={}).status_code == 403
    # adresteki anahtarı başlık olarak yollamak yetmez
    assert c.post(f"/webhook/telegram/{g}", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": g}).status_code == 403
    assert c.post("/webhook/telegram/" + "a" * 43, json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "a" * 43}).status_code == 403


def test_baskasinin_numarasi_kabul_edilmez(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI, kisi_id=999)
    assert sistem.depo.telegram_telefonu("77") is None
    assert "kendi numaranızı" in sistem.tg.mesajlar()[-1]["text"]


def test_kayitsiz_numara_baglanmaz(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+905009999999")
    assert sistem.depo.telegram_telefonu("77") is None
    assert "kayıtlı değil" in sistem.tg.mesajlar()[-1]["text"]


def test_grup_mesaji_yok_sayilir(sistem):
    _bagla(sistem)
    _yolla(sistem, {"update_id": 5, "message": {"message_id": 1, "from": {"id": 77}, "chat": {"id": -5, "type": "group"}, "text": "selam"}})
    assert sistem.tg.mesajlar() == []


# ------------------------------------------------------------------ bayi akışı
def test_baslat_numara_iste_bagla_ve_siparis(sistem):
    _bagla(sistem)
    _metin(sistem, 77, "/start")
    ilk = sistem.tg.mesajlar()[-1]
    assert "Güneş Gıda" in ilk["text"] and ilk["reply_markup"]["keyboard"][0][0]["request_contact"] is True

    _kisi(sistem, 77, "+" + BAYI)
    assert sistem.depo.telegram_telefonu("77") == BAYI
    hos = sistem.tg.mesajlar()[-1]
    assert "Yıldız Market" in hos["text"] and hos["reply_markup"] == {"remove_keyboard": True}

    once = len(sistem.tg.mesajlar())
    _metin(sistem, 77, "5 koli ayçiçek yağı")
    yeni = sistem.tg.mesajlar()[once:]
    assert yeni and all(m["chat_id"] == "77" for m in yeni)
    son = yeni[-1]
    dugmeler = [b for satir in son["reply_markup"]["inline_keyboard"] for b in satir]
    onay = next(b for b in dugmeler if b["callback_data"].startswith("onay:"))

    once = len(sistem.tg.mesajlar())
    _dugme(sistem, 77, onay["callback_data"])
    assert any(y == "answerCallbackQuery" for _, y, _ in sistem.tg.cagrilar)
    assert sistem.depo.siparisler(limit=10), "düğmeyle onaylanan sipariş kaydedilmeli"
    # rapor alıcısı botu başlatmadığı için "yeni sipariş" bildirimi gönderilemez, firma eksiği olarak taslakta durur
    hatali = [t for t in sistem.depo._calistir("SELECT * FROM taslaklar WHERE firma_id = 'gunes'", getir="hepsi") if t["durum"] == "hata"]
    assert hatali and all("botunu henüz başlatmadı" in t["hata"] for t in hatali)


def test_rapor_alicisi_baglaninca_bildirim_gelir(sistem):
    _bagla(sistem)
    _kisi(sistem, 88, "+" + RAPOR)
    assert sistem.depo.telegram_telefonu("88") == RAPOR
    assert "Gün sonu raporu" in sistem.tg.mesajlar()[-1]["text"]
    b = sistem.main.baglamlar.al("gunes")
    b.postaci.ilet([{"alici": None, "metin": "Yeni sipariş: SP-1", "tur": "yeni_siparis"}])
    assert sistem.tg.mesajlar()[-1] == {"chat_id": "88", "text": "Yeni sipariş: SP-1", "disable_web_page_preview": True}


def test_ayni_guncelleme_iki_kez_islenmez(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    g = {"update_id": 4242, "message": {"message_id": 1, "from": {"id": 77}, "chat": {"id": 77, "type": "private"}, "text": "merhaba"}}
    _yolla(sistem, g)
    n = len(sistem.tg.mesajlar())
    _yolla(sistem, g)
    assert len(sistem.tg.mesajlar()) == n


def test_fotograf_icin_yazili_mesaj_istenir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _yolla(sistem, {"update_id": 9001, "message": {"message_id": 1, "from": {"id": 77}, "chat": {"id": 77, "type": "private"}, "photo": [{}]}})
    assert "yazılı" in sistem.tg.mesajlar()[-1]["text"]


def test_whatsapp_kanalindaki_firmaya_telegram_mesaji_islenmez(sistem):
    _bagla(sistem)
    assert sistem.yon.post("/yonetim/firmalar/gunes/kanal", json={"kanal": "whatsapp"}).json()["kanal"] == "whatsapp"
    _metin(sistem, 77, "/start")
    assert sistem.tg.mesajlar() == []


def test_panel_kanal_durumu(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    v = sistem.yon.get("/yonetim/firmalar").json()["firmalar"]
    t = next(f for f in v if f["id"] == "gunes")["telegram"]
    assert t["bagli_bayi"] == 1 and t["bayi"] == 1 and t["rapor_bagli"] is False


# ------------------------------------------------------------------ biçim
def test_klavye_ve_bolme():
    from app import telegram
    k = telegram.klavye({"tur": "dugme", "secenekler": [{"id": "onay:ab", "baslik": "Onayla"}, {"id": "iptal:ab", "baslik": "İptal"}]})
    assert k == {"inline_keyboard": [[{"text": "Onayla", "callback_data": "onay:ab"}, {"text": "İptal", "callback_data": "iptal:ab"}]]}
    l = telegram.klavye({"tur": "liste", "secenekler": [{"id": "1", "baslik": "1) Ayçiçek Yağı 1 L (ko…", "aciklama": "Ayçiçek Yağı 1 L (koli)"},
                                                       {"id": "0", "baslik": "0) Bu kalemi çıkar"}]})
    assert l["inline_keyboard"] == [[{"text": "1) Ayçiçek Yağı 1 L (koli)", "callback_data": "1"}], [{"text": "0) Bu kalemi çıkar", "callback_data": "0"}]]
    assert telegram.klavye({"secenekler": [{"id": "x" * 65, "baslik": "uzun"}]}) is None
    parcalar = telegram.parcala(("satır\n" * 2000))
    assert len(parcalar) > 1 and all(len(p) <= telegram.METIN_SINIRI for p in parcalar)


def test_anahtar_hata_metnine_sizmaz(monkeypatch):
    import httpx
    from app import telegram

    def patla(*a, **k):
        raise httpx.ConnectError(f"bağlanamadı https://api.telegram.org/bot{ANAHTAR}/sendMessage")
    monkeypatch.setattr(httpx, "post", patla)
    with pytest.raises(httpx.ConnectError) as e:
        telegram._istek(ANAHTAR, "sendMessage", {})
    assert ANAHTAR not in str(e.value)


def test_sema_8_gocu_whatsapp_firmasini_korur(tmp_path):
    import sqlite3
    from app.depo import Depo
    yol = tmp_path / "eski.db"
    Depo(f"sqlite:///{yol}", firma_id=None).firma_ekle("wa", "WA")
    con = sqlite3.connect(yol)
    con.execute("UPDATE firmalar SET kapso_numara_id = '111'")
    con.execute("DELETE FROM sema_surumu WHERE surum = 8")
    con.execute("INSERT INTO sema_surumu (surum, uygulandi) VALUES (7, 'x') ON CONFLICT DO NOTHING")
    con.execute("UPDATE firmalar SET kanal = 'telegram'")
    con.commit()
    con.close()
    d = Depo(f"sqlite:///{yol}", firma_id=None)
    assert d.firma_al("wa")["kanal"] == "whatsapp"


def test_teknisyen_rapor_botu_ve_bot_baslatilmadi_uyarisi(sistem):
    from datetime import datetime
    from app import teknisyen as tk
    _bagla(sistem)
    sistem.depo.ayar_kaydet({"kurulum_tamam": "evet"})
    b = sistem.main.baglamlar.al("gunes")
    an = datetime.now(tk.ZoneInfo("Europe/Istanbul"))
    assert "botunu henüz başlatmadı" in tk._rapor_botu(sistem.main.teknisyen, b, an)
    b.postaci.ilet([{"alici": None, "metin": "Yeni sipariş: SP-1", "tur": "yeni_siparis"}])
    assert "Telegram botunu henüz başlatmadığı" in tk._pencere_kapali(sistem.main.teknisyen, b, an)
    _kisi(sistem, 88, "+" + RAPOR)
    assert tk._rapor_botu(sistem.main.teknisyen, b, an) is None
