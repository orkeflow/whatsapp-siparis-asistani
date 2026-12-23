"""Teknisyen hata bildirimini anlar, ön koşulu tutan onarımı yapar, doğrular ve gerekiyorsa kendisi kapatır.
OpenAI ve Telegram'a gidilmez: yapay zeka ve Telegram sahte."""
import json
import time

from app.mesajlasma import BAGLANTI_YOK  # noqa: F401
from app.telegram import BOT_BASLATILMADI
from app.yapay_zeka import YZHatasi
from tests.test_teknisyen import SahteTelegram as AdminTelegram
from tests.test_telegram import BAYI, RAPOR, SahteTelegram, _bagla, sistem  # noqa: F401


class SahteTG(SahteTelegram):
    """Firmanın botu: mesaj adresinin durumu elle bozulabilir."""
    def __init__(self):
        super().__init__()
        self.webhook = {"url": "", "pending_update_count": 0}

    def __call__(self, anahtar, yontem, govde=None, zaman=20):
        if yontem == "getWebhookInfo":
            return dict(self.webhook)
        r = super().__call__(anahtar, yontem, govde, zaman)
        if yontem == "setWebhook":
            self.webhook = {"url": govde["url"], "pending_update_count": self.webhook.get("pending_update_count", 0)}
        return r

    def kurulumlar(self):
        return [g for _, y, g in self.cagrilar if y == "setWebhook"]


class SahteYZ:
    hazir = True

    def __init__(self, cevap=None, hata=False):
        self.cevap, self.hata, self.girdiler = cevap, hata, []

    def yapilandir(self, talimat, girdiler, ad, sema, **k):
        self.girdiler.append(girdiler)
        if self.hata:
            raise YZHatasi("OpenAI 500")
        return self.cevap


def _kur(sistem, monkeypatch, yz=None):
    from app import telegram
    tg = SahteTG()
    monkeypatch.setattr(telegram, "_istek", tg)
    sistem.tg = tg
    _bagla(sistem)
    m = sistem.main
    m.teknisyen.yz = yz
    m.teknisyen.telegram = AdminTelegram()
    monkeypatch.setattr(m.teknisyen, "sessiz_mi", lambda an: False)   # test gece de koşar; gece sessizliği test_teknisyen'de
    sistem.depo.telegram_bagla("7001", "7001", RAPOR)      # rapor kişisi botu başlatmış
    return m


def _bildir(sistem, **ek):
    """Orkeflow yöneticisi firmanın paneline geçip bildirim gönderir (arka planda teknisyen inceler)."""
    assert sistem.yon.post("/yonetim/firmalar/gunes/gec").status_code == 200
    g = {"konu": "bot_cevap_vermiyor", "aciklama": f"Bayi {BAYI} yazıyor ama bot hiç cevap vermiyor.", **ek}
    r = sistem.yon.post("/panel/hata-bildir", json=g)
    assert r.status_code == 200, r.text
    return sistem.main.kok_depo.firma("gunes").hata_bildirimi_al(r.json()["bildirim"]["id"])


def _yz(sebep, eylemler, guven="yuksek", cevap="Botunuzun bağlantısını yeniledik, bayileriniz yeniden deneyebilir."):
    return {"ozet": "Botun mesaj adresi kopmuş.", "sebep": sebep, "eylemler": eylemler, "firmaya_cevap": cevap, "guven": guven}


def test_kopan_bot_adresi_yenilenir_kapanir_firmaya_yazar(sistem, monkeypatch):
    yz = SahteYZ(_yz("bot_baglantisi", ["webhook_yenile"]))
    m = _kur(sistem, monkeypatch, yz)
    sistem.tg.webhook = {"url": "", "pending_update_count": 3}          # adres kopmuş, 3 bayi mesajı bekliyor
    once = len(sistem.tg.kurulumlar())
    r = _bildir(sistem)
    kurulum = sistem.tg.kurulumlar()[once:]
    assert len(kurulum) == 1 and kurulum[0]["drop_pending_updates"] is False      # bekleyen bayi mesajları atılmaz
    assert r["durum"] == "cozuldu" and r["firmaya_cevap"].startswith("Botunuzun bağlantısını yeniledik")
    inc = r["inceleme"]
    assert inc["kaynak"] == "yapay_zeka" and inc["karar"] == "kapatti" and inc["firmaya_mesaj"] == "gonderildi"
    assert inc["eylemler"] == [{"eylem": "webhook_yenile", "sonuc": "tamam", "ayrinti": "adres yerinde"}]
    assert any("çözüldü" in g["text"] and g["chat_id"] == "7001" for g in sistem.tg.mesajlar())   # firmanın rapor kişisine
    haber = m.teknisyen.telegram.giden
    assert len(haber) == 1 and "Kapattım, firmaya cevap yazdım" in haber[0] and "Botun mesaj adresini yeniledim (oldu" in haber[0]
    # yapay zekaya giden metin maskeli
    giden = json.dumps(yz.girdiler, ensure_ascii=False)
    assert BAYI not in giden and BAYI[-4:] in giden


def test_onkosulu_tutmayan_oneri_calismaz_yoneticiye_kalir(sistem, monkeypatch):
    m = _kur(sistem, monkeypatch, SahteYZ(_yz("bot_baglantisi", ["webhook_yenile", "takilanlari_yeniden_isle"], guven="orta",
                                              cevap="İnceliyoruz.")))
    once = len(sistem.tg.kurulumlar())
    r = _bildir(sistem)     # adres yerinde, hata yok, takılı mesaj yok
    assert len(sistem.tg.kurulumlar()) == once
    inc = r["inceleme"]
    assert [e["sonuc"] for e in inc["eylemler"]] == ["atlandi", "atlandi"]
    assert r["durum"] == "inceleniyor" and r["firmaya_cevap"] is None and inc["karar"] == "birakti" and inc["oneri"] == "İnceliyoruz."
    assert "Sana bıraktım" in m.teknisyen.telegram.giden[0]
    v = sistem.yon.get("/yonetim/hata-bildirimleri").json()["bildirimler"][0]
    assert v["inceleme"]["oneri"] == "İnceliyoruz."


def test_adres_500_hatasi_program_hatasidir_yenilenmez(sistem, monkeypatch):
    _kur(sistem, monkeypatch, None)
    url = sistem.tg.webhook["url"]
    sistem.tg.webhook = {"url": url, "pending_update_count": 2, "last_error_date": time.time() - 60,
                         "last_error_message": "Wrong response from the webhook: 500 Internal Server Error"}
    once = len(sistem.tg.kurulumlar())
    r = _bildir(sistem)
    assert len(sistem.tg.kurulumlar()) == once and r["durum"] == "inceleniyor"
    sistem.tg.webhook["last_error_message"] = "Wrong response from the webhook: 401 Unauthorized"
    r2 = _bildir(sistem, aciklama="Bot yine cevap vermiyor, bayiler şikayetçi.")
    assert len(sistem.tg.kurulumlar()) == once + 1 and r2["durum"] == "cozuldu" and r2["inceleme"]["kaynak"] == "kural"


def test_gidemeyen_mesaj_yeniden_gider_bot_baslatmayan_denenmez(sistem, monkeypatch):
    m = _kur(sistem, monkeypatch, None)
    d = sistem.depo
    d.telegram_bagla("8001", "8001", BAYI)
    gidecek = d.taslak_ekle(BAYI, "Siparişiniz alındı.", "bayi_cevap", "gonderiliyor")
    d.taslak_guncelle(gidecek, "hata", "Telegram 502")
    gidemez = d.taslak_ekle("905559998877", "Merhaba", "bayi_cevap", "gonderiliyor")
    d.taslak_guncelle(gidemez, "hata", BOT_BASLATILMADI)
    r = _bildir(sistem, konu="siparis_sorunu")
    assert d.taslak_al(gidecek)["durum"] == "gonderildi" and d.taslak_al(gidemez)["durum"] == "hata"
    assert r["durum"] == "cozuldu" and r["inceleme"]["eylemler"][0]["eylem"] == "gonderilemeyenleri_yeniden_gonder"
    assert m.teknisyen.telegram.giden and "Gönderilemeyen mesajları yeniden gönderdim (oldu" in m.teknisyen.telegram.giden[0]


def test_bayi_botu_baslatmadiysa_ne_yapacagini_yazip_kapatir(sistem, monkeypatch):
    _kur(sistem, monkeypatch, None)
    r = _bildir(sistem, bayi=BAYI)
    assert r["durum"] == "cozuldu" and r["inceleme"]["teshis"]["sebep"] == "bayi_botu_baslatmadi"
    assert "Numaramı paylaş" in r["firmaya_cevap"] and r["inceleme"]["eylemler"] == []


def test_firma_tarafi_sebep_gercekle_dogrulanmazsa_kapanmaz(sistem, monkeypatch):
    _kur(sistem, monkeypatch, SahteYZ(_yz("bayi_botu_baslatmadi", [], cevap="Bayi botu başlatmamış.")))
    sistem.depo.telegram_bagla("8001", "8001", BAYI)        # aslında başlatmış
    r = _bildir(sistem, bayi=BAYI)
    assert r["durum"] == "inceleniyor" and r["inceleme"]["karar"] == "birakti"


def test_yapay_zeka_hata_verirse_kural_teshisi(sistem, monkeypatch):
    _kur(sistem, monkeypatch, SahteYZ(hata=True))
    r = _bildir(sistem, bayi=BAYI)
    assert r["inceleme"]["kaynak"] == "kural" and r["inceleme"]["yz_hatasi"] == "YZHatasi" and r["durum"] == "cozuldu"


def test_bir_kez_incelenir_yoneticinin_isine_karismaz(sistem, monkeypatch):
    m = _kur(sistem, monkeypatch, None)
    m.teknisyen.bildirimi_incele = lambda *a, **k: None          # arka plan incelemesi bu sefer yok
    r = _bildir(sistem)
    del m.teknisyen.bildirimi_incele
    b = m.baglamlar.al("gunes")
    # yönetici önce davrandı: teknisyen durumu ezmez
    assert sistem.yon.post(f"/yonetim/hata-bildirimleri/gunes/{r['id']}", json={"durum": "inceleniyor"}).status_code == 200
    assert m.teknisyen.bildirimleri_incele(b) == 0
    # yeni bildirim: iki örnek aynı anda → bir inceleme
    m.teknisyen.bildirimi_incele = lambda *a, **k: None
    r2 = _bildir(sistem, aciklama="İkinci bildirim, bot yine sessiz.")
    del m.teknisyen.bildirimi_incele
    assert m.teknisyen.bildirimi_incele(b, r2["id"]) is not None
    assert m.teknisyen.bildirimi_incele(b, r2["id"]) is None
    assert m.teknisyen.bildirimleri_incele(b) == 0


def test_firmanin_botu_hic_bagli_degilse_bayiyi_suclamaz(sistem, monkeypatch):
    m = _kur(sistem, monkeypatch, SahteYZ(_yz("bayi_botu_baslatmadi", [], cevap="Bayi botu başlatsın.")))
    assert sistem.yon.post("/yonetim/firmalar/gunes/telegram/kaldir").status_code == 200
    r = _bildir(sistem, bayi=BAYI)
    assert r["durum"] == "inceleniyor" and r["inceleme"]["karar"] == "birakti"
    m.teknisyen.yz = None
    r2 = _bildir(sistem, bayi=BAYI, aciklama="Bayi hâlâ sipariş veremiyor, bot yok gibi.")
    assert r2["durum"] == "inceleniyor" and r2["inceleme"]["teshis"]["sebep"] == "bot_baglantisi"
