"""Teknisyen: hata kaydı ve sınıflama, firma eksikleri, takılan mesajın yeniden işlenmesi, geçici hatada yeniden deneme,
Telegram haberi (sessiz saat, tekrar sınırı), panel uyarıları ve yönetim ekranı.

Hiçbir test Kapso, OpenAI ya da Telegram'a gerçek istek atmaz.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from app import mesajlasma, teknisyen as tk
from app.ayarlar import Ayar
from app.baglam import Baglamlar
from app.depo import Depo
from app.mesajlasma import GonderimHatasi, KapsoGonderici
from app.teknisyen import Teknisyen, hata_kaydet, konum, maskele, parmak_izi, siniflandir

TZ = ZoneInfo("Europe/Istanbul")
BAYI = "905301110001"


class Saat:
    def __init__(self, an):
        self.an = an

    def __call__(self):
        return self.an

    def ileri(self, **kw):
        self.an += timedelta(**kw)


class SahteTelegram:
    def __init__(self, hata=False):
        self.giden, self.hata = [], hata

    hazir = True

    def gonder(self, metin):
        if self.hata:
            raise RuntimeError("Telegram 502")
        self.giden.append(metin)


class Bozuk(Exception):
    pass


@pytest.fixture
def ortam(monkeypatch):
    """Tek firmalı SQLite kurulum: örnek ürün ve bayilerle, onay modunda, WhatsApp'sız (cevaplar taslakta bekler)."""
    for ad, deger in {"DATABASE_URL": "sqlite:///:memory:", "COK_FIRMA": "", "DEMO_MODU": "", "ORNEK_VERI": "evet",
                      "GONDERIM_YOLU": "meta", "WHATSAPP_TOKEN": "", "WHATSAPP_PHONE_NUMBER_ID": "", "YONETICI_TELEFON": ""}.items():
        monkeypatch.setenv(ad, deger)
    monkeypatch.setenv("RAILWAY_DEPLOYMENT_ID", "surum-1")
    ayar = Ayar()
    kok = Depo(ayar.DATABASE_URL)
    baglamlar = Baglamlar(kok, ayar)
    b = baglamlar.al("varsayilan")
    saat = Saat(datetime(2026, 11, 5, 11, 0, tzinfo=TZ))  # perşembe, mesai içi
    b.asistan._simdi = saat
    tg = SahteTelegram()
    t = Teknisyen(kok, baglamlar, ayar, telegram=tg, simdi=saat, surum="surum-1")
    o = type("Ortam", (), {})()
    o.ayar, o.kok, o.baglamlar, o.b, o.saat, o.tg, o.t = ayar, kok, baglamlar, b, saat, tg, t
    return o


def bozuk_yap(o, monkeypatch, kac_kez=None):
    """Asistanın iç akışını bozar. kac_kez verilirse o kadar çağrıdan sonra düzelir."""
    asil = o.b.asistan._isle
    sayac = {"n": 0}

    def _isle(telefon, metin):
        sayac["n"] += 1
        if kac_kez is None or sayac["n"] <= kac_kez:
            raise Bozuk("bozuk yol")
        return asil(telefon, metin)
    monkeypatch.setattr(o.b.asistan, "_isle", _isle)
    return sayac


def onar(o, monkeypatch):
    monkeypatch.setattr(o.b.asistan, "_isle", type(o.b.asistan)._isle.__get__(o.b.asistan))


# ------------------------------------------------------------------ C. sınıflama ve kayıt
def test_siniflama_kuralla():
    assert siniflandir("ConnectTimeout", "") == "gecici_dis"
    assert siniflandir("GonderimHatasi", "Kapso 503: meşgul") == "gecici_dis"
    assert siniflandir("YZHatasi", "OpenAI 429") == "gecici_dis"
    assert siniflandir("GonderimHatasi", "Kapso 400: (#131047) 24-hour window") == "firma_eksigi"
    assert siniflandir("KeyError", "'fiyat'") == "kod_hatasi"
    assert siniflandir("GonderimHatasi", "Kapso 401: yetki yok") == "kod_hatasi"


def test_parmak_izi_yer_ve_ture_gore():
    iz1 = 'Traceback:\n  File "/srv/app/main.py", line 10, in x\n  File "/srv/app/akis.py", line 99, in _onayla\nKeyError'
    iz2 = 'Traceback:\n  File "C:\\p\\app\\main.py", line 10, in x\n  File "C:\\p\\app\\akis.py", line 120, in _onayla\nKeyError'
    assert konum(iz1) == konum(iz2) == "akis.py:_onayla"  # satır numarası değişse de aynı yer
    assert parmak_izi("KeyError", konum(iz1)) == parmak_izi("KeyError", konum(iz2))
    assert parmak_izi("KeyError", "akis.py:_onayla") != parmak_izi("KeyError", "akis.py:_devam")
    assert parmak_izi("KeyError", "akis.py:_onayla") != parmak_izi("ValueError", "akis.py:_onayla")


def test_maskeleme():
    m = maskele("Bayi: 905301110001 yazdı, e-posta patron@a.test, anahtar sk-abcdefghijklmnop1234, "
                "Bearer abcdefghijk12345, kimlik 0123456789abcdef0123456789abcdef01, satır 1234")
    assert "905301110001" not in m and "•••0001" in m
    assert "patron@a.test" not in m and "sk-abcdefghijklmnop1234" not in m and "abcdefghijk12345" not in m
    assert "0123456789abcdef0123456789abcdef01" not in m and "satır 1234" in m


def test_mesaj_hatasi_tam_izle_kaydedilir_ve_mesaj_bekletilir(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch)
    cevap = o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "wamid.1")
    assert [c["tur"] for c in cevap] == ["bayi_cevap", "hata_bildirimi"]  # bayiye kısa hata metni gider (eskisi gibi)
    bulgu = o.b.depo.bulgular(durum="acik")
    assert len(bulgu) == 1 and bulgu[0]["sinif"] == "kod_hatasi" and bulgu[0]["tur"] == "Bozuk"
    assert "bozuk_yap" in bulgu[0]["ornek_iz"] or "_isle" in bulgu[0]["ornek_iz"]   # kesilmemiş tam iz
    assert "Traceback" in bulgu[0]["ornek_iz"] and BAYI not in bulgu[0]["ornek_iz"]
    t = o.b.depo.takilanlar("bekliyor")
    assert len(t) == 1 and t[0]["metin"] == "10 koli spagetti" and t[0]["iz"] == bulgu[0]["iz"]
    assert t[0]["sonraki_deneme"] == "2026-11-05T11:05:00" and t[0]["son_surum"] == "surum-1"
    assert o.b.depo.son_hatalar(1)[0]["adim"] == "mesaj_isle"  # eski log yazımı sürer
    # aynı hata ikinci kez: tek kayıt, sayı 2
    o.b.asistan.mesaj_isle("905301110002", "5 koli un", "wamid.2")
    bulgu = o.b.depo.bulgular(durum="acik")
    assert len(bulgu) == 1 and bulgu[0]["sayi"] == 2


def test_hata_konusmayi_yarim_birakmaz(ortam, monkeypatch):
    o = ortam
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "wamid.1")
    durum, veri = o.b.depo.konusma_al(BAYI)
    asil = o.b.asistan._isle

    def yarida_kalan(telefon, metin):
        o.b.depo.konusma_kaydet(BAYI, "SORU", {"sepet": [], "sorular": [{"x": 1}]})
        raise Bozuk("yarıda")
    monkeypatch.setattr(o.b.asistan, "_isle", yarida_kalan)
    o.b.asistan.mesaj_isle(BAYI, "5 koli un", "wamid.2")
    assert o.b.depo.konusma_al(BAYI) == (durum, veri)
    monkeypatch.setattr(o.b.asistan, "_isle", asil)


def test_hata_kaydi_asil_isi_durdurmaz(ortam, monkeypatch):
    monkeypatch.setattr(ortam.kok, "bulgu_yaz", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("yazılamadı")))
    assert hata_kaydet(ortam.kok, exc=KeyError("x")) is None


# ------------------------------------------------------------------ A. tur
def test_bir_kontrol_patlarsa_digerleri_surer(ortam, monkeypatch):
    o = ortam
    monkeypatch.setattr(o.t, "_icmal_denetle", lambda b, an: (_ for _ in ()).throw(ZeroDivisionError("bozuk kontrol")))
    o.b.depo.urun_kaydet({"kod": "X1", "ad": "Fiyatsız ürün", "birim": "koli", "fiyat": None, "stok": 5})
    sonuc = o.t.tur()
    assert sonuc["kontroller"]["varsayilan:icmal"] == "hata"
    assert sonuc["kontroller"]["varsayilan:eksikler"] == "tamam" and sonuc["kontroller"]["varsayilan:takilan"] == "tamam"
    assert any(r["tur"] == "urun_eksik" for r in o.b.depo.bulgular(durum="acik"))
    assert any(r["tur"] == "ZeroDivisionError" for r in o.kok.bulgular(durum="acik"))  # patlayan kontrol kendisi bulgu


def test_tur_suresi_asilinca_kalanlar_sonraki_tura(ortam):
    o = ortam
    zaman = iter([0, 0, 61, 61, 61, 61, 61, 61, 61, 61])
    o.t._saat = lambda: next(zaman)
    sonuc = o.t.tur()
    assert sonuc["yarim"] is True and "varsayilan:takilan" not in sonuc["kontroller"]


def test_demoda_teknisyen_kurulmaz(monkeypatch):
    import importlib
    from apscheduler.schedulers.background import BackgroundScheduler
    for ad, deger in {"DATABASE_URL": "sqlite:///:memory:", "DATABASE_ADMIN_URL": "", "COK_FIRMA": "", "DEMO_MODU": ""}.items():
        monkeypatch.setenv(ad, deger)
    import app.main as main
    main = importlib.reload(main)
    z = BackgroundScheduler()
    monkeypatch.setattr(main.ayar, "DEMO_MODU", True)
    main.teknisyen_kur(z)
    assert z.get_job("teknisyen") is None
    monkeypatch.setattr(main.ayar, "DEMO_MODU", False)
    main.teknisyen_kur(z)
    assert z.get_job("teknisyen") is not None


# ------------------------------------------------------------------ B. firma eksikleri
def test_bos_fiyat_panelde_uyari_olur_duzelince_kalkar_telegrama_gitmez(ortam):
    o = ortam
    o.b.depo.urun_kaydet({"kod": "X1", "ad": "Fiyatsız ürün", "birim": "koli", "fiyat": None, "stok": 5})
    o.t.tur()
    u = o.t.firma_uyarilari(o.b)
    assert [x["tur"] for x in u] == ["urun_eksik"] and "Fiyatsız ürün" in u[0]["aciklama"] and u[0]["yer"] == "urunler"
    assert o.tg.giden == []
    o.saat.ileri(minutes=5)
    o.t.tur()
    assert o.b.depo.bulgular(durum="acik")[0]["sayi"] == 1  # her tur sayılmaz
    o.b.depo.urun_kaydet({"kod": "X1", "ad": "Fiyatsız ürün", "birim": "koli", "fiyat": 12, "stok": 5})
    assert o.t.firma_uyarilari(o.b) == []
    assert o.b.depo.bulgular(durum="acik") == []


def test_rapor_numarasi_gecersizse_uyari(ortam):
    o = ortam
    o.b.depo.ayar_kaydet({"kurulum_tamam": "evet", "toptanci_telefon": "123"})
    assert [x["tur"] for x in o.t.firma_uyarilari(o.b)] == ["rapor_numarasi"]
    o.b.depo.ayar_kaydet({"toptanci_telefon": "905321112233"})
    assert o.t.firma_uyarilari(o.b) == []


def _taslak(o, tarih, durum="bekliyor", hata=None):
    o.b.depo._calistir("INSERT INTO taslaklar (firma_id, tarih, alici, metin, tur, durum, hata) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       ("varsayilan", tarih, BAYI, "m", "bayi_cevap", durum, hata))


def test_uzun_bekleyen_taslak_ve_kapali_pencere_uyarisi(ortam):
    o = ortam
    _taslak(o, "2026-11-05T09:30:00")   # 1,5 saat: henüz değil
    assert o.t.firma_uyarilari(o.b) == []
    o.saat.ileri(hours=1)
    assert [x["tur"] for x in o.t.firma_uyarilari(o.b)] == ["bekleyen_taslak"]
    _taslak(o, "2026-11-05T11:30:00", "hata", mesajlasma.PENCERE_UYARISI + ". Alıcı yazınca yeniden gönderebilirsiniz.")
    assert {x["tur"] for x in o.t.firma_uyarilari(o.b)} == {"bekleyen_taslak", "pencere_kapali"}
    o.b.depo.ayar_kaydet({"gonderim_modu": "otomatik"}); o.b.katalog.yenile()
    assert [x["tur"] for x in o.t.firma_uyarilari(o.b)] == ["pencere_kapali"]


def test_kacan_icmal_bir_kez_yeniden_denenir(ortam):
    o = ortam
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    o.b.asistan.mesaj_isle(BAYI, "onay", "w2")
    assert o.b.depo.siparisler(gun="2026-11-05")
    cagri = []
    o.t.icmal = lambda b: cagri.append(b.firma_id)   # gönderemeyen icmal
    o.saat.an = datetime(2026, 11, 5, 18, 35, tzinfo=TZ)
    o.t.tur()
    assert cagri == []   # saat 18:30, 10 dakika pay
    o.saat.ileri(minutes=10)
    o.t.tur()
    assert cagri == ["varsayilan"]
    assert [r["tur"] for r in o.b.depo.bulgular(durum="acik")] == ["icmal_gonderilemedi"]
    assert "gün sonu raporu" in o.tg.giden[-1]
    o.saat.ileri(minutes=5)
    o.t.tur()
    assert cagri == ["varsayilan"]   # günde bir kez


def test_kacan_icmali_teknisyen_tamamlar(ortam):
    o = ortam
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    o.b.asistan.mesaj_isle(BAYI, "onay", "w2")
    o.t.icmal = lambda b: b.depo.log("icmal", "2026-11-05", {"metin": "rapor"})
    o.saat.an = datetime(2026, 11, 5, 18, 45, tzinfo=TZ)
    o.t.tur()
    assert o.b.depo.bulgular(durum="acik") == [] and o.tg.giden == []
    assert o.b.depo.log_kayitlari("teknisyen_onarim", "2026-11-05")[0]["cikti"] == "rapor gönderildi"


def test_sistem_kaydindaki_hatalar_gruplanir_bilinenler_sayilmaz(ortam):
    o = ortam
    o.kok.log("webhook_isle", {"x": 1}, None, hata="KeyError: 'numara_id'")
    o.kok.log("webhook_isle", {"x": 2}, None, hata="KeyError: 'numara_id'")
    o.kok.log("panel_giris", {"x": 3}, None, hata="şifre yanlış")
    o.t.tur()
    b = o.kok.bulgular(durum="acik")
    assert len(b) == 1 and b[0]["sayi"] == 2 and b[0]["tur"] == "KeyError" and "webhook_isle" in b[0]["sade_aciklama"]
    o.saat.ileri(minutes=5)
    o.t.tur()
    assert o.kok.bulgular(durum="acik")[0]["sayi"] == 2   # aynı satır iki kez sayılmaz


# ------------------------------------------------------------------ D. takılan mesajın yeniden işlenmesi
def test_takilan_mesaj_onarim_sonrasi_yeniden_islenir_tek_siparis(ortam, monkeypatch):
    o = ortam
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "onay", "w2")   # onay hatada kaldı
    assert o.b.depo.siparisler() == []
    o.saat.ileri(minutes=4)
    o.t.tur()
    assert o.b.depo.takilanlar("bekliyor")[0]["deneme_sayisi"] == 0   # vakti gelmedi
    onar(o, monkeypatch)
    o.saat.ileri(minutes=1)
    o.t.tur()
    t = o.b.depo.takilanlar()[0]
    assert t["durum"] == "yeniden_islendi" and t["deneme_sayisi"] == 1
    assert len(o.b.depo.siparisler()) == 1
    bekleyen = o.b.depo.taslaklar("bekliyor")
    assert bekleyen and "SP-" in bekleyen[0]["metin"]   # cevap onay modunda taslakta bekler
    assert all(r["durum"] == "duzeldi" for r in o.b.depo.bulgular())   # iz düzeldi
    # mükerrer engeli kalkmadı: aynı mesaj webhook'tan yeniden gelirse işlenmez
    assert o.b.asistan.mesaj_isle(BAYI, "onay", "w2") == []
    o.saat.ileri(minutes=5)
    o.t.tur()
    assert len(o.b.depo.siparisler()) == 1


def test_ayni_takilan_iki_kez_islenmez(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    tid = o.b.depo.takilanlar("bekliyor")[0]["id"]
    assert o.b.depo.takilan_sahiplen(tid, "2026-11-05T11:06:00") is True
    assert o.b.depo.takilan_sahiplen(tid, "2026-11-05T11:06:00") is False


def test_bayi_yeniden_yazdiysa_atlanir(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch, kac_kez=1)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w2")   # bayi tekrar yazdı, bu kez işlendi
    t = o.b.depo.takilanlar()[0]
    assert t["durum"] == "atlandi" and t["sebep"] == "bayi yeniden yazdı"
    o.saat.ileri(minutes=10)
    o.t.tur()
    assert o.b.depo.takilanlar()[0]["durum"] == "atlandi"


def test_suresi_dolan_takilan_atlanir(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    onar(o, monkeypatch)
    o.saat.ileri(hours=25)
    o.t.tur()
    t = o.b.depo.takilanlar()[0]
    assert t["durum"] == "atlandi" and t["sebep"] == "süre doldu" and t["deneme_sayisi"] == 0


def test_uc_denemede_olmazsa_haber_yeni_surumde_son_deneme(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    for dakika, beklenen in ((5, 1), (25, 2), (90, 3)):   # 11:05, 11:30, 13:00
        o.saat.ileri(minutes=dakika)
        o.t.tur()
        assert o.b.depo.takilanlar()[0]["deneme_sayisi"] == beklenen
    t = o.b.depo.takilanlar()[0]
    assert t["durum"] == "bekliyor" and t["sonraki_deneme"] is None
    assert any("üç denemede de işlenemedi" in m for m in o.tg.giden)
    o.saat.ileri(hours=1)
    o.t.tur()
    assert o.b.depo.takilanlar()[0]["deneme_sayisi"] == 3   # aynı sürümde artık denenmez
    o.t.surum = "surum-2"   # yeni sürüm yayına çıktı
    o.t.tur()
    t = o.b.depo.takilanlar()[0]
    assert t["deneme_sayisi"] == 4 and t["durum"] == "atlandi" and t["sebep"] == "onarılamadı"


def test_yeni_surumde_onarilan_mesaj_hemen_islenir(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    onar(o, monkeypatch)
    o.t.surum = "surum-2"
    o.saat.ileri(minutes=1)   # 5 dakika dolmadan, yeni sürüm açılınca
    o.t.tur()
    assert o.b.depo.takilanlar()[0]["durum"] == "yeniden_islendi"


def test_kapso_gecici_hatada_uc_kez_dener(monkeypatch):
    bekleme = []
    monkeypatch.setattr(mesajlasma, "_uyku", bekleme.append)
    cagri = []

    def _gonder(self, govde):
        cagri.append(1)
        if len(cagri) < 3:
            raise GonderimHatasi("Kapso 503: meşgul", 503)
        return "wamid.ok"
    monkeypatch.setattr(KapsoGonderici, "_gonder", _gonder)
    g = KapsoGonderici(type("A", (), {"KAPSO_PHONE_NUMBER_ID": "1", "KAPSO_API_KEY": "k"})())
    assert g.gonder(BAYI, "merhaba") == "wamid.ok" and len(cagri) == 3 and bekleme == [1.0, 2.0]
    # kalıcı hata (400) ve okuma zaman aşımı yeniden denenmez (mesaj gitmiş olabilir)
    for hata in (GonderimHatasi("Kapso 400: kötü", 400), httpx.ReadTimeout("okuma")):
        cagri.clear()
        monkeypatch.setattr(KapsoGonderici, "_gonder", lambda self, govde, h=hata: cagri.append(1) or (_ for _ in ()).throw(h))
        with pytest.raises(type(hata)):
            g.gonder(BAYI, "merhaba")
        assert len(cagri) == 1
    # üç denemede de olmazsa hata çağırana gider
    cagri.clear()
    monkeypatch.setattr(KapsoGonderici, "_gonder", lambda self, govde: cagri.append(1) or (_ for _ in ()).throw(httpx.ConnectError("x")))
    with pytest.raises(httpx.ConnectError):
        g.gonder(BAYI, "merhaba")
    assert len(cagri) == 3


def test_openai_gecici_hatada_uc_kez_artan_beklemeyle(monkeypatch):
    from app.yapay_zeka import YapayZeka, YZHatasi

    class Istemci:
        def __init__(self, kodlar):
            self.kodlar, self.n = list(kodlar), 0

        def post(self, *a, **k):
            self.n += 1
            return httpx.Response(self.kodlar.pop(0), json={"output": []})
    bekleme = []
    ist = Istemci([503, 429, 503])
    with pytest.raises(YZHatasi):
        YapayZeka("k", istemci=ist, uyku=bekleme.append).yorumla("k", "b", "m")
    assert ist.n == 3 and bekleme == [1.0, 2.0]
    # bozuk (200 ama boş) cevap eskisi gibi en çok iki kez istenir, beklemeden
    bekleme.clear()
    ist = Istemci([200, 200, 200])
    with pytest.raises(YZHatasi):
        YapayZeka("k", istemci=ist, uyku=bekleme.append).yorumla("k", "b", "m")
    assert ist.n == 2 and bekleme == []


# ------------------------------------------------------------------ F. Telegram
def test_kod_hatasi_telegrama_sade_dille_gider_tekrar_sinirli(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    o.t.tur()
    assert len(o.tg.giden) == 1
    m = o.tg.giden[0]
    assert "Programda beklenmeyen bir hata oldu (bayi mesajını işlerken)" in m
    assert "Etkilenen bayi: 1" in m and "Senden:" in m and "Yaptığım:" in m
    assert "Traceback" not in m and BAYI not in m
    # aynı iz 6 saat içinde yeniden haber verilmez; sonra biriken sayıyla bir kez
    o.b.asistan.mesaj_isle("905301110002", "5 koli un", "w2")
    o.saat.ileri(hours=1)
    o.t.tur()
    assert len(o.tg.giden) == 1
    o.saat.ileri(hours=5)
    o.t.tur()
    assert len(o.tg.giden) == 2 and "1 kez daha oldu (toplam 2)" in o.tg.giden[1]
    o.saat.ileri(hours=7)
    o.t.tur()
    assert len(o.tg.giden) == 2   # yeni olay yok


def test_sessiz_saatte_gonderilmez_sabah_tek_ozet(ortam, monkeypatch):
    o = ortam
    o.saat.an = datetime(2026, 11, 5, 23, 30, tzinfo=TZ)
    o.kok.log("webhook_isle", None, None, hata="ValueError: bozuk gövde")
    o.kok.log("numara_olayi", None, None, hata="KeyError: 'phone_number_id'")
    o.t.tur()
    assert o.tg.giden == []
    o.saat.an = datetime(2026, 11, 6, 7, 55, tzinfo=TZ)
    o.t.tur()
    assert o.tg.giden == []
    o.saat.an = datetime(2026, 11, 6, 8, 0, tzinfo=TZ)
    o.t.tur()
    assert len(o.tg.giden) == 1 and "sabah özeti" in o.tg.giden[0]
    assert "1)" in o.tg.giden[0] and "2)" in o.tg.giden[0]
    o.saat.ileri(minutes=5)
    o.t.tur()
    assert len(o.tg.giden) == 1


def test_hicbir_sey_yoksa_mesaj_gitmez(ortam):
    ortam.saat.an = datetime(2026, 11, 6, 8, 0, tzinfo=TZ)
    ortam.t.tur()
    assert ortam.tg.giden == []


def test_telegram_hatasi_akisi_durdurmaz(ortam, monkeypatch):
    o = ortam
    o.t.telegram = SahteTelegram(hata=True)
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    sonuc = o.t.tur()
    assert sonuc["kontroller"]["veritabani"] == "tamam"
    assert o.kok.son_hatalar(1)[0]["adim"] == "teknisyen_telegram"
    assert o.b.depo.bulgular(durum="acik")[0]["son_bildirim"] is None   # sonraki turda yeniden denenir


def test_telegram_ayarli_degilse_haber_yok(ortam, monkeypatch):
    o = ortam
    o.t.telegram = tk.SahipPostasi(None, "")
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    o.t.tur()   # hata atmaz
    assert o.b.depo.bulgular(durum="acik")[0]["son_bildirim"] is None


def test_veritabani_yanitsizsa_haber_doninca_ikinci_haber(ortam, monkeypatch):
    o = ortam
    asil = o.kok.saglik
    monkeypatch.setattr(o.kok, "saglik", lambda: (_ for _ in ()).throw(OSError("bağlantı yok")))
    assert o.t.tur()["kontroller"] == {"veritabani": "yanıt yok"}
    o.saat.ileri(minutes=5)
    o.t.tur()
    assert len(o.tg.giden) == 1 and "veritabanı cevap vermiyor" in o.tg.giden[0]
    monkeypatch.setattr(o.kok, "saglik", asil)
    o.t.tur()
    assert len(o.tg.giden) == 2 and "yeniden cevap veriyor" in o.tg.giden[1]


def test_eskiyen_hata_24_saatte_kapanir(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch, kac_kez=1)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w2")
    o.saat.ileri(hours=25)
    o.t.tur()
    assert [r["durum"] for r in o.b.depo.bulgular()] == ["duzeldi"]


def test_yeniden_acilan_hata_yeniden_haber_verilir(ortam, monkeypatch):
    o = ortam
    bozuk_yap(o, monkeypatch)
    o.b.asistan.mesaj_isle(BAYI, "10 koli spagetti", "w1")
    o.t.tur()
    o.saat.ileri(hours=25)
    o.t.tur()
    o.b.asistan.mesaj_isle(BAYI, "5 koli un", "w2")
    o.t.tur()
    assert len(o.tg.giden) == 2


def test_kilit_hatasi_turu_durdurmaz(ortam, monkeypatch):
    o = ortam
    monkeypatch.setattr(o.kok, "tur_kilidi_al", lambda anahtar: (_ for _ in ()).throw(RuntimeError("kilit yok")))
    monkeypatch.setattr(o.kok, "tur_kilidi_birak", lambda anahtar: (_ for _ in ()).throw(RuntimeError("kilit yok")))
    o.b.depo.urun_kaydet({"kod": "X1", "ad": "Fiyatsız ürün", "birim": "koli", "fiyat": None, "stok": 5})
    sonuc = o.t.tur()
    assert sonuc["kontroller"]["varsayilan:eksikler"] == "tamam"
    assert any(r["tur"] == "RuntimeError" for r in o.kok.bulgular(durum="acik"))


class _SahtePostane:
    hazir = True

    def __init__(self):
        self.giden = []

    def gonder(self, alici, konu, metin):
        self.giden.append((alici, konu, metin))


def test_sahibe_haber_mail_olur_konu_ilk_anlamli_satir():
    p = _SahtePostane()
    k = tk.SahipPostasi(p, "sahip@ornek.com")
    assert k.hazir
    k.gonder("Teknisyen\nSipariş asistanının veritabanı cevap vermiyor.\nAyrıntı")
    alici, konu, metin = p.giden[0]
    assert alici == "sahip@ornek.com" and konu == "[Tezgah] Sipariş asistanının veritabanı cevap vermiyor."
    assert "Ayrıntı" in metin


def test_sahip_adresi_ya_da_gmail_yoksa_haber_kanali_hazir_degil():
    assert not tk.SahipPostasi(_SahtePostane(), "").hazir
    kapali = _SahtePostane()
    kapali.hazir = False
    assert not tk.SahipPostasi(kapali, "sahip@ornek.com").hazir
