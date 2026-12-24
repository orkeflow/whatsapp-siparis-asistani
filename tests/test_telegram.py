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
    d.urun_kaydet({"kod": "YAG5", "ad": "Ayçiçek Yağı 5 L", "birim": "koli", "fiyat": 100, "stok": 50, "grup": "Yağ", "aktif": True})
    d.urun_kaydet({"kod": "MAK1", "ad": "Spagetti 500 g", "birim": "koli", "fiyat": 40, "stok": 100, "grup": "Makarna", "aktif": True})
    d.ayar_kaydet({"toptanci_telefon": RAPOR, "gonderim_modu": "onay"})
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
def _dugmeler(mesaj):
    return [b for satir in (mesaj.get("reply_markup") or {}).get("inline_keyboard", []) for b in satir]


def _veri(mesaj, on_ek):
    return next(b["callback_data"] for b in _dugmeler(mesaj) if b["callback_data"].startswith(on_ek))


def _son_ekran(s):
    """Son gönderilen ya da yerine yazılan ekran."""
    return [g for _, y, g in s.tg.cagrilar if y in ("sendMessage", "editMessageText")][-1]


def test_baslat_numara_iste_bagla_ve_dugmeyle_siparis(sistem):
    _bagla(sistem)
    _metin(sistem, 77, "/start")
    ilk = sistem.tg.mesajlar()[-1]
    assert "Güneş Gıda" in ilk["text"] and ilk["reply_markup"]["keyboard"][0][0]["request_contact"] is True

    _kisi(sistem, 77, "+" + BAYI)
    assert sistem.depo.telegram_telefonu("77") == BAYI
    hos, menu = sistem.tg.mesajlar()[-2:]
    # 2026-12-20: alttaki kalıcı "Menü" düğmesi kaldırıldı; numara paylaş düğmesi de kalkar
    assert "Yıldız Market" in hos["text"] and hos["reply_markup"] == {"remove_keyboard": True} and "/start" in hos["text"]
    assert _veri(menu, "m:siparis") == "m:siparis"

    _dugme(sistem, 77, "m:siparis")
    gruplar = _son_ekran(sistem)
    assert {b["text"] for b in _dugmeler(gruplar)} >= {"Makarna", "Yağ"}
    _dugme(sistem, 77, next(b["callback_data"] for b in _dugmeler(gruplar) if b["text"] == "Yağ"))
    urunler = _son_ekran(sistem)
    assert any("Ayçiçek Yağı 5 L" in b["text"] and "100 TL" in b["text"] for b in _dugmeler(urunler))
    _dugme(sistem, 77, _veri(urunler, "m:u:YAG5"))
    miktar = _son_ekran(sistem)
    assert [b["text"] for b in _dugmeler(miktar)][:6] == ["1", "2", "3", "5", "10", "20"]
    _dugme(sistem, 77, "m:a:YAG5:5")
    eklendi = _son_ekran(sistem)
    assert "sepete eklendi" in eklendi["text"] and "5 koli" in eklendi["text"]
    # gezinme ekranları basılan mesajın yerine yazılır
    assert any(y == "editMessageText" for _, y, _ in sistem.tg.cagrilar)

    _dugme(sistem, 77, "m:bitir")
    ozet = sistem.tg.mesajlar()[-1]
    assert "Toplam" in ozet["text"] and "yazabilirsiniz" not in ozet["text"] and "Onayla\" düğmesine" in ozet["text"]
    assert _veri(ozet, "m:siparis") == "m:siparis"   # özetin altında "Ürün ekle"
    # onay modunda da düğmeli akışın cevabı taslakta beklemez
    assert not [t for t in sistem.depo._calistir("SELECT * FROM taslaklar WHERE firma_id = 'gunes'", getir="hepsi") if t["durum"] == "bekliyor"]

    _dugme(sistem, 77, _veri(ozet, "onay:"))
    assert any(y == "answerCallbackQuery" for _, y, _ in sistem.tg.cagrilar)
    siparisler = sistem.depo.siparisler(limit=10)
    assert siparisler and siparisler[0]["kalemler"][0]["miktar"] == 5
    son = sistem.tg.mesajlar()[-1]   # 2026-12-24: "Ana Menü" düğmesi her ekranda (kullanıcı isteği, 2026-12-20 kararının yerine)
    assert _veri(son, "m:ana") and _veri(son, "m:od:")
    assert all(y in son["text"] for y in (siparisler[0]["siparis_no"], "Tarih:", "Saat:", "5 koli x 100,00 TL", "Genel toplam: 500,00 TL", "Durum:"))
    # rapor alıcısı botu başlatmadığı için "yeni sipariş" bildirimi gönderilemez, firma eksiği olarak taslakta durur
    hatali = [t for t in sistem.depo._calistir("SELECT * FROM taslaklar WHERE firma_id = 'gunes'", getir="hepsi") if t["durum"] == "hata"]
    assert hatali and all("botunu henüz başlatmadı" in t["hata"] for t in hatali)


def test_yazili_siparis_islenir_ozet_gelir(sistem):
    # 2026-12-20: Telegram'da yazıyla da sipariş alınır (eskiden yazı işlenmez, menü gelirdi)
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _metin(sistem, 77, "5 koli ayçiçek yağı")
    m = sistem.tg.mesajlar()[-1]
    assert "Ayçiçek Yağı 5 L: 5 koli" in m["text"] and _veri(m, "onay:")
    durum, veri = sistem.depo.konusma_al(BAYI)
    assert durum == "ONAY" and [(k["kod"], k["miktar"]) for k in veri["sepet"]] == [("YAG5", 5)]


def test_tus_takimiyla_baska_miktar(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:k:MAK1:")
    _dugme(sistem, 77, "m:k:MAK1:1")
    _dugme(sistem, 77, "m:k:MAK1:12")
    e = _son_ekran(sistem)
    assert "Miktar: 12 koli" in e["text"] and _veri(e, "m:a:MAK1:") == "m:a:MAK1:12"
    _dugme(sistem, 77, "m:a:MAK1:12")
    assert "12 koli" in _son_ekran(sistem)["text"]


def test_sepetten_cikar_ve_bosalt(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:2")
    _dugme(sistem, 77, "m:a:MAK1:3")
    _dugme(sistem, 77, "m:sepet")
    assert {b["callback_data"] for b in _dugmeler(_son_ekran(sistem))} >= {"m:c:YAG5", "m:c:MAK1"}
    _dugme(sistem, 77, "m:c:YAG5")
    assert [k["kod"] for k in sistem.depo.konusma_al(BAYI)[1]["sepet"]] == ["MAK1"]
    _dugme(sistem, 77, "m:bosalt")
    assert sistem.depo.konusma_al(BAYI)[0] == "BOS"


def test_stoktan_fazlasi_secenekli_soru_olur(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:60")
    soru = sistem.tg.mesajlar()[-1]
    assert "stok" in soru["text"].lower()
    secim = [b for b in _dugmeler(soru) if b["callback_data"] == "1"]
    assert secim, soru
    _dugme(sistem, 77, "1")   # stoktaki 50'yi ekle
    ozet = sistem.tg.mesajlar()[-1]
    assert "50" in ozet["text"] and _veri(ozet, "onay:")


def test_son_siparisi_tekrarla(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:MAK1:4")
    _dugme(sistem, 77, "m:bitir")
    _dugme(sistem, 77, _veri(sistem.tg.mesajlar()[-1], "onay:"))
    _dugme(sistem, 77, "m:tekrar")
    ozet = sistem.tg.mesajlar()[-1]
    assert "Spagetti" in ozet["text"] and _veri(ozet, "onay:")


def test_bilinmeyen_urun_kodu(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YOK1:3")
    assert "listede yok" in _son_ekran(sistem)["text"]


def test_rapor_alicisi_baglaninca_bildirim_gelir(sistem):
    _bagla(sistem)
    _kisi(sistem, 88, "+" + RAPOR)
    assert sistem.depo.telegram_telefonu("88") == RAPOR
    hos, menu = sistem.tg.mesajlar()[-2:]   # 2026-12-24: ardından toptancı menüsü gelir
    assert "Gün sonu raporu" in hos["text"] and "Sipariş Yönetimi" in menu["text"]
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


def test_fotograf_islenmez_menu_gelir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _yolla(sistem, {"update_id": 9001, "message": {"message_id": 1, "from": {"id": 77}, "chat": {"id": 77, "type": "private"}, "photo": [{}]}})
    m = sistem.tg.mesajlar()[-1]
    assert "okuyamıyorum" in m["text"] and _veri(m, "m:siparis")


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
    con.execute("DELETE FROM sema_surumu WHERE surum >= 8")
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


def test_urun_grubu_kaydedilir_ve_eski_excel_grubu_silmez(sistem):
    d = sistem.depo
    assert d.urun_al("YAG5")["grup"] == "Yağ"
    d.urun_kaydet({"kod": "YAG5", "ad": "Ayçiçek Yağı 5 L", "birim": "koli", "fiyat": 110, "stok": 50, "aktif": True})
    assert d.urun_al("YAG5")["grup"] == "Yağ" and d.urun_al("YAG5")["fiyat"] == 110
    from app.yonetim import urun_dogrula
    assert "grup" not in urun_dogrula({"kod": "X1", "ad": "Xx", "birim": "koli"})
    assert urun_dogrula({"kod": "X1", "ad": "Xx", "birim": "koli", "grup": "  Bakliyat  "})["grup"] == "Bakliyat"


# ------------------------------------------------------------------ yeni sipariş bildirimi düğmeleri
def _siparis_ver(s, miktar=5):
    _dugme(s, 77, f"m:a:YAG5:{miktar}")
    _dugme(s, 77, "m:bitir")
    _dugme(s, 77, _veri(s.tg.mesajlar()[-1], "onay:"))
    return s.depo.siparisler(limit=1)[0]


def _bildirim(s):
    return [m for m in s.tg.mesajlar() if m["chat_id"] == "88"][-1]


def _personel_bas(s, kullanici, veri, metin="Yeni sipariş"):
    return _yolla(s, {"update_id": next(_uid), "callback_query": {
        "id": "cb2", "from": {"id": kullanici}, "data": veri,
        "message": {"message_id": 9, "text": metin, "chat": {"id": kullanici, "type": "private"}}}})


@pytest.fixture
def bagli(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _kisi(sistem, 88, "+" + RAPOR)
    return sistem


def test_bildirimde_onayla_reddet_ve_panel_dugmesi(bagli):
    s = _siparis_ver(bagli)
    b = _bildirim(bagli)
    veriler = {d.get("callback_data") for d in _dugmeler(b)}
    no, v = s["siparis_no"], s["surum"]
    assert {f"p:o:{no}:{v}", f"p:r:{no}:{v}", f"p:e:{no}", f"p:d:{no}"} <= veriler   # 2026-12-24: sürüm, Düzenle, Detaylar
    assert any(d.get("url") == "https://test/panel#siparisler" for d in _dugmeler(b))


def test_telegramdan_onay(bagli):
    s = _siparis_ver(bagli)
    _personel_bas(bagli, 88, f"p:o:{s['siparis_no']}")
    assert bagli.depo.siparis_al(s["siparis_no"])["durum"].startswith("hazirlaniyor")
    assert "Onaylandı" in _son_ekran(bagli)["text"]
    assert any(m["chat_id"] == "77" and s["siparis_no"] in m["text"] for m in bagli.tg.mesajlar()[-3:])


def test_telegramdan_ret_sebep_dugmesiyle(bagli):
    stok_once = bagli.depo.urun_al("YAG5")["stok"]
    s = _siparis_ver(bagli)
    _personel_bas(bagli, 88, f"p:r:{s['siparis_no']}")
    sebepler = _son_ekran(bagli)
    assert "Ret sebebi" in sebepler["text"] and _veri(sebepler, f"p:s:{s['siparis_no']}:0")
    _personel_bas(bagli, 88, f"p:s:{s['siparis_no']}:0")
    assert bagli.depo.siparis_al(s["siparis_no"])["durum"].startswith("iptal")
    assert bagli.depo.urun_al("YAG5")["stok"] == stok_once
    assert any(m["chat_id"] == "77" and "Stokta yok" in m["text"] for m in bagli.tg.mesajlar())


def test_bayi_personel_dugmesine_basamaz(bagli):
    s = _siparis_ver(bagli)
    _personel_bas(bagli, 77, f"p:o:{s['siparis_no']}")
    assert bagli.depo.siparis_al(s["siparis_no"])["durum"].startswith("kontrol_bekliyor")


def test_iki_kez_karar_verilemez(bagli):
    s = _siparis_ver(bagli)
    _personel_bas(bagli, 88, f"p:o:{s['siparis_no']}")
    _personel_bas(bagli, 88, f"p:s:{s['siparis_no']}:1")
    assert bagli.depo.siparis_al(s["siparis_no"])["durum"].startswith("hazirlaniyor")
    assert "karar zaten verilmiş" in _son_ekran(bagli)["text"]


# ------------------------------------------------------------------ gün sonu raporu kanalı
def _rapor(s, monkeypatch, kanal, patlat=False):
    giden = []
    def gonder(alici, konu, metin):
        if patlat:
            raise RuntimeError("gmail yok")
        giden.append((alici, konu, metin))
    monkeypatch.setattr(s.main.postane, "gonder", gonder)
    s.depo.ayar_kaydet({"rapor_kanali": kanal, "rapor_eposta": "rapor@gunes.test"})
    b = s.main.baglamlar.al("gunes")
    b.katalog.yenile()
    once = len([m for m in s.tg.mesajlar() if m["chat_id"] == "88"])
    s.main.icmal_kontrol(b, zorla=True)
    telegram_giden = len([m for m in s.tg.mesajlar() if m["chat_id"] == "88"]) - once
    return giden, telegram_giden


def test_rapor_epostaya(bagli, monkeypatch):
    giden, tg = _rapor(bagli, monkeypatch, "eposta")
    assert giden and giden[0][0] == "rapor@gunes.test" and "gün sonu raporu" in giden[0][1] and tg == 0


def test_rapor_ikisine(bagli, monkeypatch):
    giden, tg = _rapor(bagli, monkeypatch, "ikisi")
    assert giden and tg == 1


def test_rapor_telegrama(bagli, monkeypatch):
    giden, tg = _rapor(bagli, monkeypatch, "telegram")
    assert not giden and tg == 1


def test_eposta_gidemezse_telegrama_duser(bagli, monkeypatch):
    giden, tg = _rapor(bagli, monkeypatch, "eposta", patlat=True)
    assert not giden and tg == 1


def test_rapor_eposta_dogrulama(sistem):
    temiz, hata = sistem.main.firma_dogrula({"rapor_kanali": "eposta", "rapor_eposta": ""})
    assert "rapor_eposta" in hata
    temiz, hata = sistem.main.firma_dogrula({"rapor_kanali": "ikisi", "rapor_eposta": "x@y.test"})
    assert "rapor_eposta" not in hata and temiz["rapor_kanali"] == "ikisi"
    temiz, _ = sistem.main.firma_dogrula({"rapor_kanali": "baska"})
    assert temiz["rapor_kanali"] == "telegram"


def test_kalici_menu_dugmesi_ve_karar_mesajinda_yeni_siparis(bagli):
    _metin(bagli, 77, "🏠 Menü")
    m = bagli.tg.mesajlar()[-1]
    assert m["text"].startswith("🏪 Güneş Gıda") and "Hoş geldiniz, Yıldız Market." in m["text"] and _veri(m, "m:siparis")
    s = _siparis_ver(bagli)
    _personel_bas(bagli, 88, f"p:o:{s['siparis_no']}")
    bayiye = [x for x in bagli.tg.mesajlar() if x["chat_id"] == "77"][-1]
    assert s["siparis_no"] in bayiye["text"] and _veri(bayiye, "m:siparis") == "m:siparis"


def test_baslat_eski_kalici_klavyeyi_kaldirir(bagli):
    _metin(bagli, 77, "/start")
    once, son = bagli.tg.mesajlar()[-2:]
    assert once["reply_markup"] == {"remove_keyboard": True} and _veri(son, "m:siparis")


def test_eski_menu_dugmesine_basan_menu_alir_ve_dugme_kalkar(bagli):
    _metin(bagli, 77, "🏠 Menü")   # eskiden kurulmuş kalıcı düğme
    once, son = bagli.tg.mesajlar()[-2:]
    assert once["reply_markup"] == {"remove_keyboard": True} and _veri(son, "m:siparis")
    assert bagli.depo.konusma_al(BAYI)[0] == "BOS"   # sipariş metni sanılmaz


def test_reddedilen_telegram_istegi_kod_hatasi_sayilmaz(sistem):
    from datetime import datetime
    from app import teknisyen as tk
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.post("/webhook/telegram/" + "a" * 43, json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "x"}).status_code == 403
    sistem.main.teknisyen._log_tara(sistem.main.kok_depo, datetime.now(tk.ZoneInfo("Europe/Istanbul")))
    bulgular = sistem.main.kok_depo.bulgular()
    assert not [b for b in bulgular if "telegram_imza" in (b["ornek_iz"] or "")]


def test_telegram_firmasinda_whatsapp_kontrolu_kapsoya_gitmez(sistem, monkeypatch):
    from app import kapso
    cagri = []
    monkeypatch.setattr(sistem.main.ayar, "KAPSO_API_KEY", "k")
    monkeypatch.setattr(kapso, "numara_bul", lambda anahtar, pid: cagri.append(pid) or None)
    sistem.main.kok_depo.firma_guncelle("gunes", kapso_numara_id="111", kanal="telegram")
    f = sistem.main.kok_depo.firma_al("gunes")
    assert sistem.main._numara_esle(f, "https://test", "t")["durum"] == "bagli"
    assert cagri == []
    sistem.main.kok_depo.firma_guncelle("gunes", kanal="whatsapp")
    sistem.main._numara_esle(sistem.main.kok_depo.firma_al("gunes"), "https://test", "t")
    assert cagri == ["111"]
