"""Tezgah · Teknik Yönetim ekranının uçları: yetki, firma izolasyonu, gizli bilgi, gerçek sağlık verisi, roller, işlem kaydı."""
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from tests.test_cok_firma import YONETICI, _giris
from tests.test_telegram import ANAHTAR, _bagla, sistem  # noqa: F401 (sistem: fixture)

OKUMA = ("/yonetim/genel", "/yonetim/firma-listesi", "/yonetim/saglik", "/yonetim/islemler", "/yonetim/firmalar/gunes/detay")
YAZMA = ("/yonetim/firmalar/gunes/baglanti-kontrol", "/yonetim/kullanicilar/2")


@pytest.fixture
def s(sistem):
    r = sistem.yon.post("/yonetim/firmalar", json={"id": "deniz", "ad": "Deniz Gıda", "eposta": "patron@d.test", "yetkili_adi": "Deniz Patron"})
    assert r.status_code == 200
    sistem.sifreler = {"deniz": ("patron@d.test", r.json()["gecici_sifre"])}
    sistem.webhook = {}
    asil = sistem.tg.__class__.__call__

    def cagri(self, anahtar, yontem, govde=None, zaman=20):
        if yontem == "getWebhookInfo":
            self.cagrilar.append((anahtar, yontem, {}))
            if isinstance(sistem.webhook, Exception):
                raise sistem.webhook
            return sistem.webhook
        return asil(self, anahtar, yontem, govde, zaman)
    tg = type("Tg", (sistem.tg.__class__,), {"__call__": cagri})()
    sistem.main.telegram._istek = tg     # sistem fixture'ının monkeypatch'i sonunda geri alır
    sistem.tg = tg
    return sistem


def _firma(s, fid):
    return next(f for f in s.yon.get("/yonetim/firma-listesi").json()["firmalar"] if f["id"] == fid)


def _adres(s):
    return s.main._webhook_adresi(s.main.kok_depo.firma_al("gunes"))


def _patron(s, fid):
    return next(k for k in s.main.kok_depo.kullanicilar(firma_id=fid))


# ------------------------------------------------------------------ yetki
def test_uclar_yalniz_orkeflow_yoneticisine(s):
    disari = TestClient(s.main.app, base_url="https://test")
    musteri = _giris(s, "deniz")
    for yol in OKUMA:
        assert disari.get(yol, follow_redirects=False).status_code == 401, yol
        assert musteri.get(yol).status_code == 403, yol
        assert s.yon.get(yol).status_code == 200, yol
    for yol in YAZMA:
        assert disari.post(yol, json={}).status_code == 401, yol
        assert musteri.post(yol, json={}).status_code == 403, yol


@pytest.mark.sekmesiz
def test_yazan_uclar_sekme_anahtari_ister(s):
    for yol in YAZMA:
        r = s.yon.post(yol, json={})
        assert r.status_code == 403 and r.json()["sekme_kilidi"], yol


def test_kodsuz_oturum_giremez(s):
    c = TestClient(s.main.app, base_url="https://test")
    c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False)
    for yol in OKUMA:
        assert c.get(yol, follow_redirects=False).status_code in (401, 403), yol


def test_gizli_bilgi_hicbir_cevapta_yok(s):
    _bagla(s)
    s.webhook = {"url": _adres(s)}
    s.yon.post("/yonetim/firmalar/gunes/baglanti-kontrol")
    s.main.kok_depo.log("telegram_bagla", {"firma": "gunes"}, None, hata=f"RuntimeError: {ANAHTAR} 905301110001")
    f = s.main.kok_depo.firma_al("gunes")
    for yol in OKUMA:
        metin = s.yon.get(yol).text
        for gizli in (ANAHTAR, ANAHTAR.split(":")[1], f["telegram_bot_gizli"], f["telegram_anahtar"], "905301110001", "sifre_ozeti", "kurtarma"):
            assert gizli not in metin, (yol, gizli[:12])


# ------------------------------------------------------------------ gerçek sayılar
def test_genel_sayilar_ve_okunamayan_veri(s, monkeypatch):
    v = s.yon.get("/yonetim/genel").json()
    assert (v["toplam_firma"], v["aktif_firma"], v["bagli_bot"], v["bugun_siparis"], v["acik_destek"]) == (2, 2, 0, 0, 0)
    assert {x["id"] for x in v["ilgilenilecek"]} == {"deniz", "gunes"}
    from app import raporlar
    asil = raporlar.Raporlar.toplam

    def bozuk(self, *a, **k):
        if self.depo.firma_id == "deniz":
            raise RuntimeError("okunamadı")
        return asil(self, *a, **k)
    monkeypatch.setattr(raporlar.Raporlar, "toplam", bozuk)
    v = s.yon.get("/yonetim/genel").json()
    assert v["bugun_siparis"] is None and v["okunamayan"] == ["Deniz Gıda"]
    assert _firma(s, "deniz")["sistem"]["durum"] == "dogrulanamadi"


def test_hata_sayisi_24_saat_ve_erisim_olaylari_haric(s):
    k, once = s.main.kok_depo, s.yon.get("/yonetim/genel").json()["hata_24s"]
    k.log("sunucu_hatasi", {"yol": "/x"}, None, hata="ValueError: a")
    k.firma("deniz").log("mesaj_isle", None, None, hata="ValueError: b")
    k.log("panel_giris", {}, None, hata="çok fazla hatalı deneme")
    k.log("telegram_imza", None, None, hata="tutmadı")
    k.log("eski", None, None, hata="ValueError: eski")
    k._calistir("UPDATE islem_log SET tarih = '2020-01-01T00:00:00' WHERE adim = 'eski'")
    assert s.yon.get("/yonetim/genel").json()["hata_24s"] == once + 2
    v = s.yon.get("/yonetim/saglik").json()
    assert v["hata_sayisi"] == once + 2 and v["veritabani"]["durum"] == "calisiyor"
    assert {(h["firma"], h["adim"]) for h in v["hatalar"]} >= {("Sistem", "sunucu_hatasi"), ("Deniz Gıda", "mesaj_isle")}


def test_firma_detayi_baska_firmayi_gostermez(s):
    s.main.kok_depo.firma("deniz").log("mesaj_isle", None, None, hata="ValueError: yalniz-deniz")
    assert "yalniz-deniz" in s.yon.get("/yonetim/firmalar/deniz/detay").text
    g = s.yon.get("/yonetim/firmalar/gunes/detay")
    assert "yalniz-deniz" not in g.text and "patron@d.test" not in g.text
    assert g.json()["aktif_bayi"] == 1 and g.json()["urun_sayisi"] == 2
    assert s.yon.get("/yonetim/firmalar/yok-firma/detay").status_code == 404


# ------------------------------------------------------------------ bot bağlantısı
def test_baglanti_kontrolu_sonuclari(s):
    from app.mesajlasma import GonderimHatasi
    yol = "/yonetim/firmalar/gunes/baglanti-kontrol"
    assert s.yon.post(yol).status_code == 409
    _bagla(s)
    assert _firma(s, "gunes")["baglanti"]["durum"] == "denetlenmedi"      # bakılmamış bot sağlıklı sayılmaz
    assert s.yon.get("/yonetim/genel").json()["denetlenmemis_bot"] == 1
    s.tg.cagrilar.clear()
    s.webhook = {"url": _adres(s)}
    assert s.yon.post(yol).json()["baglanti"]["durum"] == "calisiyor"
    assert {y for _, y, _ in s.tg.cagrilar} == {"getMe", "getWebhookInfo"}   # yalnız okur
    assert _firma(s, "gunes")["sistem"]["durum"] == "calisiyor"
    for bilgi, durum in (({"url": ""}, "sorunlu"), ({"url": "https://baska/x"}, "sorunlu"),
                         ({"url": _adres(s), "last_error_date": time.time() - 60}, "sorunlu"),
                         (GonderimHatasi("Telegram 401: Unauthorized", 401), "sorunlu"), (TimeoutError("x"), "ulasilamadi")):
        s.webhook = bilgi
        b = s.yon.post(yol).json()["baglanti"]
        assert b["durum"] == durum and b["son_basarili"], bilgi
    assert _firma(s, "gunes")["sistem"]["durum"] == "dogrulanamadi"
    assert s.yon.get("/yonetim/genel").json()["sorunlu_bot"] == 0
    assert not [b for b in s.main.kok_depo.firma("gunes").bulgular() if b["tur"] != "urun_eksik"]


def test_teknisyen_turu_sonucu_hatirlar_ve_eskitir(s):
    _bagla(s)
    t = s.main.teknisyen
    an = t._simdi().replace(hour=12)
    t._simdi = lambda: an
    s.webhook = {"url": _adres(s)}
    t.tur()
    f = s.main.kok_depo.firma_al("gunes")
    assert t.baglanti(f)["durum"] == "calisiyor" and t.son_basarili_tur
    t._simdi = lambda: an + timedelta(minutes=31)
    b = t.baglanti(f)
    assert b["durum"] == "denetlenmedi" and b["son_basarili"]
    s.yon.post("/yonetim/firmalar/gunes/telegram/kaldir")
    assert t.baglanti(s.main.kok_depo.firma_al("gunes"))["durum"] == "bagli_degil"


def test_sistem_durumu_nedenleri(s):
    d = _firma(s, "deniz")["sistem"]
    assert d["durum"] == "dikkat" and any("deneme başlatılmadı" in n for n in d["nedenler"])
    s.main.kok_depo.firma("deniz").takilan_ekle("905301110001", "2 koli", "m1", "iz", "2026-01-01T10:00:00", "2026-01-01T10:05:00")
    assert _firma(s, "deniz")["sistem"]["durum"] == "sorun"
    s.yon.post("/yonetim/firmalar/deniz/durum", json={"durum": "durduruldu"})
    assert _firma(s, "deniz")["sistem"]["durum"] == "durduruldu"


# ------------------------------------------------------------------ kullanıcılar
def test_kullanici_rolle_eklenir_ve_rolu_degisir(s):
    yol = "/yonetim/firmalar/deniz/kullanici"
    assert s.yon.post(yol, json={"ad": "Ali Veli", "eposta": "x@d.test", "rol": "orkeflow"}).status_code == 422
    assert s.yon.post(yol, json={"ad": "Ali Veli", "eposta": "x@d.test", "rol": "izleyici"}).status_code == 422   # bölüm seçilmedi
    v = s.yon.post(yol, json={"ad": "Ali Veli", "eposta": "x@d.test", "rol": "depo"}).json()
    k = s.main.kok_depo.kullanici_al(v["kullanici_id"])
    assert k["rol"] == "depo"
    eski = s.yon.post(yol, json={"ad": "Eski Yol", "eposta": "y@d.test"}).json()          # rolsüz eski çağrı aynı çalışır
    assert s.main.kok_depo.kullanici_al(eski["kullanici_id"])["rol"] == "firma"
    r = s.yon.post(f"/yonetim/kullanicilar/{k['id']}", json={"ad": "Ali Can", "rol": "izleyici", "bolumler": ["siparisler"]})
    assert r.status_code == 200
    son = s.main.kok_depo.kullanici_al(k["id"])
    assert (son["ad"], son["rol"]) == ("Ali Can", "izleyici") and son["oturum_surumu"] > k["oturum_surumu"]
    assert s.yon.post(f"/yonetim/kullanicilar/{k['id']}", json={"rol": "orkeflow"}).status_code == 422


def test_son_firma_yoneticisi_ve_orkeflow_hesabi_korunur(s):
    p = _patron(s, "deniz")
    assert s.yon.post(f"/yonetim/kullanicilar/{p['id']}", json={"rol": "depo"}).status_code == 409
    assert s.main.kok_depo.kullanici_al(p["id"])["rol"] == "firma"
    ork = s.main.kok_depo.kullanici_eposta(YONETICI[0])
    assert s.yon.post(f"/yonetim/kullanicilar/{ork['id']}", json={"rol": "depo"}).status_code == 404


# ------------------------------------------------------------------ işlem kayıtları
def test_islem_kaydi_kim_ne_yapti(s):
    p = _patron(s, "deniz")
    s.yon.post(f"/yonetim/kullanicilar/{p['id']}/sifre-sifirla")
    s.yon.post(f"/yonetim/kullanicilar/{p['id']}/durum", json={"aktif": False})
    s.yon.post("/yonetim/firmalar/deniz/durum", json={"durum": "durduruldu"})
    v = s.yon.get("/yonetim/islemler?firma=deniz&tur=kullanici").json()
    assert {i["islem"] for i in v["islemler"]} == {"Geçici şifre verildi", "Giriş yetkisi değişti"}
    assert all(i["kim"] == YONETICI[0] and i["firma"] == "Deniz Gıda" and "patron@d.test" in i["ayrinti"] for i in v["islemler"])
    hepsi = s.yon.get("/yonetim/islemler?firma=deniz").json()["islemler"]
    assert "Firma durumu değişti" in {i["islem"] for i in hepsi} and {i["firma_id"] for i in hepsi} == {"deniz"}
    assert s.yon.get("/yonetim/islemler?tur=yok").status_code == 422
    assert s.yon.get("/yonetim/islemler?firma=%25").status_code == 404


def test_islem_kaydi_sayfalari_birbirini_tekrarlamaz(s):
    for i in range(30):
        s.main.kok_depo.log("firma_durum", {"firma": "deniz", "yonetici": "a@b.test"}, f"no{i}")
    a, b = (s.yon.get(f"/yonetim/islemler?tur=firma&sayfa={n}").json() for n in (1, 2))
    assert a["adet"] == b["adet"] and len(a["islemler"]) == 25
    assert not {x["ayrinti"] for x in a["islemler"] if x["ayrinti"].startswith("no")} & {x["ayrinti"] for x in b["islemler"]}
