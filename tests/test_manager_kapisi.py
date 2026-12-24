"""Orkeflow Manager'ın kendiliğinden firma kurması: tek işlemde firma + yönetici hesabı, sabit anahtarla mükerrer kayıt
engeli, giriş bilgisi e-postası (şifre hiçbir cevapta ve logda yok), var olan firmayla eşleştirme, lisans ve hizmet eşitleme."""
import re
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from tests.test_bot_yoneticisi_kapisi import _ac, _imzali
from tests.test_telegram import sistem  # noqa: F401  (fikstür)

K1, K2 = "m-firma-1:tezgah_yazili", "m-firma-2:tezgah_yazili"
YOL = "/ic/bot-yoneticisi/"


class SahtePosta:
    """Gmail yerine: gönderilenleri tutar, istenirse hata verir."""
    hazir = True

    def __init__(self):
        self.giden, self.hata = [], None

    def gonder(self, alici, konu, metin):
        if self.hata:
            raise self.hata
        self.giden.append((alici, konu, metin))

    def sifre(self):
        return re.search(r"Geçici şifre: (\S+)", self.giden[-1][2]).group(1)


@pytest.fixture
def s(sistem, monkeypatch):  # noqa: F811
    _ac(sistem)
    sistem.posta = SahtePosta()
    monkeypatch.setattr(sistem.main.postane, "gonder", sistem.posta.gonder)
    monkeypatch.setattr(type(sistem.main.postane), "hazir", property(lambda _: sistem.posta.hazir))
    return sistem


def iste(s, uc, veri, beklenen=200):
    r = _imzali(s, "POST", YOL + uc, veri)
    assert r.status_code == beklenen, r.text
    return r.json()


def ac(s, anahtar=K1, beklenen=200, **ek):
    return iste(s, "firma-olustur", {"anahtar": anahtar, "ad": "Özdemir Gıda", "yetkili": "Ali Özdemir",
                                     "eposta": "ali@ozdemir.test", "kod": "ORK-000001", **ek}, beklenen)


def utc(gun=0):
    return (datetime.now(timezone.utc) + timedelta(days=gun)).replace(microsecond=0)


def lisans(tur, gun, bas=0):
    return {"tur": tur, "baslangic": utc(bas).isoformat(), "bitis": utc(gun).isoformat() if gun is not None else None}


def _gir(s, eposta, sifre):
    c = TestClient(s.main.app, base_url="https://test")
    return c, c.post("/giris", data={"eposta": eposta, "sifre": sifre}, follow_redirects=False)


def _sifre_belirle(s, eposta="ali@ozdemir.test", sifre=None, yeni="yeni-Sifrem-2026"):
    c, r = _gir(s, eposta, sifre or s.posta.sifre())
    assert r.headers["location"] == "/sifre", r.headers
    r = c.post("/sifre", data={"mevcut": sifre or s.posta.sifre(), "yeni": yeni, "yeni2": yeni}, follow_redirects=False)
    assert r.status_code in (302, 303), r.status_code
    return c


def _firma_sayisi(s):
    return len(s.main.kok_depo.firmalar())


# --------------------------------------------------------------- firma bulma ve oluşturma
def test_kapi_imzasiz_kapali(s):
    c = TestClient(s.main.app, base_url="https://test")
    for uc in ("firma-bul", "firma-olustur", "giris-bilgisi", "eslestir", "eslestirme-kaldir", "hizmet"):
        assert c.post(YOL + uc, json={"anahtar": K1}).status_code == 403
        assert _imzali(s, "POST", YOL + uc, {"anahtar": K1}, gizli="y" * 40).status_code == 403
    object.__setattr__(s.main.ayar, "BOT_YONETICISI_ANAHTARI", "")
    assert _imzali(s, "POST", YOL + "firma-olustur", {"anahtar": K1}).status_code == 404


def test_firma_hesap_ayar_birlikte_acilir_ornek_veri_yok(s):
    assert iste(s, "firma-bul", {"anahtar": K1}) == {"durum": "yok"}
    r = ac(s)
    assert r["id"] == "ork-000001" and r["hesap"]["var"] and not r["hesap"]["sifre_belirlendi"]
    assert r["abonelik"]["plan"] == "baslamadi" and r["giris_bilgisi"]["durum"] == "bekliyor" and r["lisans_kaynagi"] == "manager"
    d = s.main.kok_depo.firma("ork-000001")
    assert d.urunler() == [] and d.bayiler() == [] and d.ayarlar()["firma_adi"] == "Özdemir Gıda" and d.mesaj_metinleri()
    k = s.main.kok_depo.kullanici_eposta("ali@ozdemir.test")
    assert k["firma_id"] == "ork-000001" and k["rol"] == "firma" and k["sifre_degismeli"] and k["ad"] == "Ali Özdemir"
    assert s.main.kok_depo.firma_al("ork-000001")["deneme_baslangic"] is None and s.posta.giden == []
    b = iste(s, "firma-bul", {"anahtar": K1})
    assert b["durum"] == "bulundu" and b["firma"]["id"] == "ork-000001"


def test_tekrar_istek_ayni_firmayi_doner(s):
    n = _firma_sayisi(s)
    assert {ac(s)["id"] for _ in range(3)} == {"ork-000001"}
    assert ac(s, eposta="baska@x.test", ad="Başka")["ad"] == "Özdemir Gıda"      # var olana dokunulmaz
    assert _firma_sayisi(s) == n + 1 and s.main.kok_depo.kullanici_eposta("baska@x.test") is None


def test_kimlik_doluysa_siradaki(s):
    s.main.kok_depo.firma_ekle("ork-000001", "Eski elle açılmış")
    s.main.kok_depo._calistir("INSERT INTO silinen_firmalar (id, ad, silindi) VALUES ('ork-000001-2', 'x', '2026')")
    assert ac(s)["id"] == "ork-000001-3"
    assert s.main.kok_depo.firma_al("ork-000001")["ad"] == "Eski elle açılmış"


def test_silinen_firma_ayni_anahtarla_yeniden_acilmaz(s):
    ac(s)
    s.main.kok_depo.firma_guncelle("ork-000001", durum="durduruldu")
    s.main.kok_depo.firma_sil("ork-000001", "test")
    assert iste(s, "firma-bul", {"anahtar": K1}) == {"durum": "silinmis"}
    ac(s, beklenen=410)
    assert ac(s, K2)["id"] == "ork-000001-2"


def test_baska_firmanin_epostasina_dokunulmaz(s):
    once = s.main.kok_depo.kullanici_eposta("patron@g.test")
    n = _firma_sayisi(s)
    r = ac(s, beklenen=422, eposta="Patron@G.test")
    assert "başka bir" in r["hatalar"]["eposta"] and "Güneş" not in str(r)
    assert _firma_sayisi(s) == n and s.main.kok_depo.kullanici_eposta("patron@g.test") == once
    assert iste(s, "firma-bul", {"anahtar": K1}) == {"durum": "yok"}


@pytest.mark.parametrize("ek,alan", [({"eposta": ""}, "eposta"), ({"eposta": "bozuk"}, "eposta"), ({"ad": "x"}, "ad"), ({"kod": "../x"}, "kod"),
                                     ({"anahtar": "yanlis"}, "anahtar")])
def test_gecersiz_bilgi_reddedilir(s, ek, alan):
    n = _firma_sayisi(s)
    assert alan in ac(s, **{"beklenen": 422, **ek})["hatalar"]
    assert _firma_sayisi(s) == n


def test_yarida_kalirsa_hicbir_sey_kalmaz(s, monkeypatch):
    depo_tipi, n = type(s.main.kok_depo), _firma_sayisi(s)
    asil = depo_tipi.kullanici_ekle
    monkeypatch.setattr(depo_tipi, "kullanici_ekle", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        _imzali(s, "POST", YOL + "firma-olustur", {"anahtar": K1, "ad": "Özdemir", "eposta": "a@b.test", "kod": "ORK-000001"})
    assert _firma_sayisi(s) == n
    monkeypatch.setattr(depo_tipi, "kullanici_ekle", asil)
    assert ac(s)["id"] == "ork-000001"


def test_ayni_anda_istekler_tek_firma(s):
    sonuc, n = [], _firma_sayisi(s)
    t = [threading.Thread(target=lambda: sonuc.append(ac(s)["id"])) for _ in range(8)]
    [x.start() for x in t]; [x.join() for x in t]
    assert sonuc == ["ork-000001"] * 8 and _firma_sayisi(s) == n + 1


# --------------------------------------------------------------- giriş bilgisi
def test_giris_bilgisi_gider_sifre_hicbir_yerde_gorunmez(s):
    ac(s)
    r = _imzali(s, "POST", YOL + "giris-bilgisi", {"anahtar": K1})
    assert r.status_code == 200 and r.json()["giris_bilgisi"]["durum"] == "gonderildi" and r.json()["giris_bilgisi"]["tarih"]
    alici, konu, metin = s.posta.giden[0]
    sifre = s.posta.sifre()
    assert alici == "ali@ozdemir.test" and "WhatsApp" not in metin and "https://test/giris" in metin
    assert sifre not in r.text
    assert sifre not in str(s.main.kok_depo._calistir("SELECT * FROM islem_log", getir="hepsi"))
    assert sifre not in str(s.main.kok_depo.firma_al("ork-000001")) + str(s.tg.cagrilar)
    _sifre_belirle(s)


def test_cevap_kaybolunca_ikinci_mail_gitmez_istenince_gider(s):
    ac(s)
    iste(s, "giris-bilgisi", {"anahtar": K1}); iste(s, "giris-bilgisi", {"anahtar": K1})
    assert len(s.posta.giden) == 1
    r = iste(s, "giris-bilgisi", {"anahtar": K1, "yeniden": True}, 429)     # hemen ardından yeniden: beklemeli
    assert "dakika" in r["hata"] and len(s.posta.giden) == 1
    ilk = s.posta.sifre()
    s.main.kok_depo.firma_guncelle("ork-000001", giris_bilgisi_tarihi="2026-01-01T00:00:00")
    iste(s, "giris-bilgisi", {"anahtar": K1, "yeniden": True})
    assert len(s.posta.giden) == 2 and _gir(s, "ali@ozdemir.test", ilk)[1].headers.get("location") != "/sifre"
    _sifre_belirle(s)


def test_mail_hatasi_ve_yeniden_deneme(s):
    ac(s)
    s.posta.hata = RuntimeError("Gmail kapalı")
    r = iste(s, "giris-bilgisi", {"anahtar": K1})
    assert r["giris_bilgisi"]["durum"] == "hata" and "gecici_sifre" not in str(r)
    s.posta.hata, s.posta.hazir = None, False
    assert iste(s, "giris-bilgisi", {"anahtar": K1})["giris_bilgisi"]["durum"] == "hata"
    s.posta.hazir = True
    assert iste(s, "giris-bilgisi", {"anahtar": K1})["giris_bilgisi"]["durum"] == "gonderildi" and len(s.posta.giden) == 1


def test_suren_gonderim_varken_ikincisi_baslamaz(s):
    ac(s)
    s.main.kok_depo.firma_guncelle("ork-000001", giris_bilgisi="gonderiliyor", giris_bilgisi_tarihi=s.main._tr_simdi().isoformat(timespec="seconds"))
    iste(s, "giris-bilgisi", {"anahtar": K1}, 429)
    s.main.kok_depo.firma_guncelle("ork-000001", giris_bilgisi_tarihi="2026-01-01T00:00:00")     # yarıda kalmış
    assert iste(s, "giris-bilgisi", {"anahtar": K1})["giris_bilgisi"]["durum"] == "gonderildi"


def test_kendi_sifresini_belirleyenin_sifresi_sifirlanmaz(s):
    ac(s)
    iste(s, "giris-bilgisi", {"anahtar": K1})
    _sifre_belirle(s)
    s.main.kok_depo.firma_guncelle("ork-000001", giris_bilgisi="hata", giris_bilgisi_tarihi=None)
    r = iste(s, "giris-bilgisi", {"anahtar": K1, "yeniden": True, "eposta": "baska@x.test"})
    assert r["giris_bilgisi"]["durum"] == "gonderildi" and r["hesap"]["sifre_belirlendi"] and len(s.posta.giden) == 1
    assert _gir(s, "ali@ozdemir.test", "yeni-Sifrem-2026")[1].headers["location"] == "/panel"


def test_yanlis_yazilan_eposta_ilk_giristen_once_duzelir(s):
    ac(s)
    iste(s, "giris-bilgisi", {"anahtar": K1})
    s.main.kok_depo.firma_guncelle("ork-000001", giris_bilgisi_tarihi="2026-01-01T00:00:00")
    assert "eposta" in iste(s, "giris-bilgisi", {"anahtar": K1, "yeniden": True, "eposta": "patron@g.test"}, 422)["hatalar"]
    iste(s, "giris-bilgisi", {"anahtar": K1, "yeniden": True, "eposta": "dogru@ozdemir.test"})
    assert s.posta.giden[-1][0] == "dogru@ozdemir.test" and s.main.kok_depo.kullanici_eposta("ali@ozdemir.test") is None
    _sifre_belirle(s, "dogru@ozdemir.test")


# --------------------------------------------------------------- var olan firmayla eşleştirme
def test_var_olan_firma_eslesir_hicbir_seyi_degismez(s):
    kok = s.main.kok_depo
    once, kul = kok.firma_al("gunes"), kok.kullanicilar(firma_id="gunes")
    r = iste(s, "eslestir", {"anahtar": K1, "firma_id": "gunes"})
    assert r["id"] == "gunes" and r["giris_bilgisi"]["durum"] == "gerekmez" and r["lisans_kaynagi"] is None
    sonra = kok.firma_al("gunes")
    assert {a: v for a, v in sonra.items() if a != "manager_anahtari"} == {a: v for a, v in once.items() if a != "manager_anahtari"}
    iste(s, "eslestir", {"anahtar": K1, "firma_id": "gunes"})
    assert "başka" in iste(s, "eslestir", {"anahtar": K2, "firma_id": "gunes"}, 422)["hata"]
    ac(s, K2)
    iste(s, "eslestir", {"anahtar": K2, "firma_id": "gunes"}, 422)
    iste(s, "eslestir", {"anahtar": "m-3:tezgah_yazili", "firma_id": "yok"}, 404)
    assert ac(s)["id"] == "gunes"                                             # anahtar artık bu firma
    iste(s, "giris-bilgisi", {"anahtar": K1, "yeniden": True})                # var olan hesaba şifre gönderilmez
    assert s.posta.giden == [] and kok.kullanicilar(firma_id="gunes") == kul


def test_eslestirme_kaldirma(s):
    iste(s, "eslestir", {"anahtar": K1, "firma_id": "gunes"})
    iste(s, "eslestirme-kaldir", {"anahtar": K1})
    iste(s, "eslestirme-kaldir", {"anahtar": K1})
    assert iste(s, "firma-bul", {"anahtar": K1}) == {"durum": "yok"}
    ac(s)
    assert "Manager" in iste(s, "eslestirme-kaldir", {"anahtar": K1}, 422)["hata"]


def test_managerda_silinen_firma_durur_veri_kalir_yeniden_eslesir(s):
    ac(s)
    hizmet(s, 7, lis=lisans("deneme", 14))
    for _ in range(2):
        iste(s, "eslestirme-kaldir", {"anahtar": K1, "birak": True})
    f = s.main.kok_depo.firma_al("ork-000001")
    assert f["hizmet_durumu"] == "durduruldu" and f["deneme_baslangic"] and s.main.kok_depo.kullanici_eposta("ali@ozdemir.test")
    ac(s, K2, 422)                                                            # e-posta eski kayıtta: elle eşleştirilir
    iste(s, "eslestir", {"anahtar": K2, "firma_id": "ork-000001"})
    assert "deneme" in hizmet(s, 1, lis=lisans("deneme", 15, 1), anahtar=K2, beklenen=422)["hata"].lower()   # ikinci deneme yok
    assert hizmet(s, 1, lis=lisans("yillik", 365), anahtar=K2)["firma"]["abonelik"]["aktif"]


# --------------------------------------------------------------- lisans ve hizmet
def test_denetle_hicbir_sey_yazmaz(s):
    ac(s)
    once = s.main.kok_depo.firma_al("ork-000001")
    g = {"anahtar": K1, "denetle": True}
    assert iste(s, "hizmet", {**g, "lisans": lisans("deneme", 14)}) == {"uygun": True}
    s.main.kok_depo.firma_guncelle("gunes", plan="suresiz")
    iste(s, "eslestir", {"anahtar": K2, "firma_id": "gunes"})
    iste(s, "hizmet", {**g, "anahtar": K2, "lisans": lisans("aylik", 30)}, 422)
    assert s.main.kok_depo.firma_al("ork-000001") == once


def hizmet(s, surum, hizmet="aktif", lis=None, anahtar=K1, beklenen=200):
    return iste(s, "hizmet", {"anahtar": anahtar, "surum": surum, "hizmet": hizmet, "lisans": lis}, beklenen)


def test_deneme_utc_saati_turkiye_saatine_cevrilir(s):
    ac(s)
    l = {"tur": "deneme", "baslangic": "2026-12-24T21:30:00+00:00", "bitis": "2027-01-07T21:30:00+00:00"}
    r = hizmet(s, 1, lis=l)
    f = s.main.kok_depo.firma_al("ork-000001")
    assert r["uygulandi"] and r["surum"] == 1 and r["firma"]["abonelik"]["plan"] == "deneme"
    assert (f["deneme_baslangic"], f["deneme_bitis"]) == ("2026-12-25T00:30:00", "2027-01-08T00:30:00")
    assert hizmet(s, 1, lis=l)["uygulandi"] and hizmet(s, 2, lis=l)["uygulandi"]      # tekrar güvenli
    uzun = {**l, "bitis": "2027-03-01T00:00:00+00:00"}                                # deneme uzamaz
    hizmet(s, 3, lis=uzun)
    assert s.main.kok_depo.firma_al("ork-000001")["deneme_bitis"] == "2027-01-08T00:30:00"
    assert "deneme" in hizmet(s, 4, lis=lisans("deneme", 14), beklenen=422)["hata"].lower()   # ikinci deneme


@pytest.mark.parametrize("tur,plan", [("aylik", "aktif"), ("yillik", "aktif"), ("ozel", "aktif"), ("suresiz", "suresiz")])
def test_ucretli_lisans(s, tur, plan):
    ac(s)
    a = hizmet(s, 1, lis=lisans(tur, None if tur == "suresiz" else 30))["firma"]["abonelik"]
    assert a["plan"] == plan and a["aktif"] and a["kalan_gun"] in (None, 29, 30)


def test_denemeden_ucretliye_ve_sure_bitince(s):
    ac(s)
    hizmet(s, 1, lis=lisans("deneme", 14))
    assert hizmet(s, 2, lis=lisans("yillik", 365))["firma"]["abonelik"]["plan"] == "aktif"
    assert "deneme" in hizmet(s, 3, lis=lisans("deneme", 14), beklenen=422)["hata"].lower()
    a = hizmet(s, 4, lis=lisans("aylik", -1, bas=-31))["firma"]["abonelik"]
    assert not a["aktif"] and not a["yazilir"]


def test_eski_surum_yeniyi_ezmez(s):
    ac(s)
    hizmet(s, 5, "durduruldu", lisans("yillik", 365))
    r = hizmet(s, 4, "aktif", lisans("yillik", 365))
    assert r["uygulandi"] is False and r["surum"] == 5 and r["firma"]["hizmet_durumu"] == "durduruldu"


@pytest.mark.parametrize("bozuk", [{"surum": 0}, {"surum": "x"}, {"hizmet": "silindi"}, {"lisans": {"tur": "bilinmez"}}, {"lisans": {"tur": "aylik"}},
                                   {"lisans": {"tur": "aylik", "baslangic": "2026-12-24T10:00:00", "bitis": "2027-01-24T10:00:00"}}])
def test_bozuk_hizmet_istegi(s, bozuk):
    ac(s)
    iste(s, "hizmet", {"anahtar": K1, "surum": 1, "hizmet": "aktif", "lisans": None, **bozuk}, 422)
    assert s.main.kok_depo.firma_al("ork-000001")["manager_surum"] == 0
    iste(s, "hizmet", {"anahtar": K2, "surum": 1, "hizmet": "aktif", "lisans": None}, 404)


def test_durdurulunca_siparis_durur_panel_salt_okunur_sonra_acilir(s):
    ac(s)
    iste(s, "giris-bilgisi", {"anahtar": K1})
    c = _sifre_belirle(s)
    l = lisans("yillik", 365)
    hizmet(s, 1, lis=l)
    f = lambda: s.main.kok_depo.firma_al("ork-000001")   # noqa: E731
    assert s.main._firma_baglami(f(), "m1") is not None
    hizmet(s, 2, "durduruldu", l)
    assert s.main._firma_baglami(f(), "m2") is None
    v = c.get("/panel/veri")
    assert v.status_code == 200 and v.json()["abonelik"]["durduruldu"] and not v.json()["abonelik"]["yazilir"]
    r = c.post("/panel/bayiler", json={"telefon": "905301112233", "bayi_adi": "X"})
    assert r.status_code == 403 and "durduruldu" in r.json()["hata"]
    assert s.main.kok_depo.firma("ork-000001").ayarlar()["firma_adi"] == "Özdemir Gıda"
    a = hizmet(s, 3, "aktif", l)["firma"]["abonelik"]
    assert a["aktif"] and a["yazilir"] and s.main._firma_baglami(f(), "m3") is not None


def test_eslesen_firmanin_suresi_kisalmaz(s):
    kok = s.main.kok_depo
    iste(s, "eslestir", {"anahtar": K1, "firma_id": "gunes"})                  # denemesi süren firma
    assert "deneme" in hizmet(s, 1, lis=lisans("deneme", 14), beklenen=422)["hata"].lower()
    kok.firma_guncelle("gunes", plan="aktif", abonelik_bitis="2028-06-01")
    r = hizmet(s, 1, lis=lisans("yillik", 365), beklenen=422)
    assert "01.06.2028" in r["hata"].replace("02.06.2028 00:00", "01.06.2028") and kok.firma_al("gunes")["lisans_kaynagi"] is None
    kok.firma_guncelle("gunes", plan="suresiz")
    hizmet(s, 1, lis=lisans("yillik", 365), beklenen=422)
    assert hizmet(s, 1, lis=lisans("suresiz", None))["firma"]["lisans_kaynagi"] == "manager"
    assert hizmet(s, 2, lis=lisans("yillik", 365))["firma"]["abonelik"]["plan"] == "aktif"    # devirden sonra Manager belirler


def test_lisans_yokken_yalniz_hizmet_degisir(s):
    iste(s, "eslestir", {"anahtar": K1, "firma_id": "gunes"})
    once = s.main.kok_depo.firma_al("gunes")
    r = hizmet(s, 1, "durduruldu")["firma"]
    assert not r["abonelik"]["aktif"] and r["abonelik"]["plan"] == "deneme" and r["lisans_kaynagi"] is None
    hizmet(s, 2, "aktif")
    assert {**s.main.kok_depo.firma_al("gunes"), "manager_surum": 0} == once


def test_test_firmasi_hep_suresiz(s):
    s.main.kok_depo.firma_ekle("orkeflow-test", "Test")
    iste(s, "eslestir", {"anahtar": K1, "firma_id": "orkeflow-test"})
    once = s.main.kok_depo.firma_al("orkeflow-test")
    assert hizmet(s, 1, lis=lisans("aylik", -1, bas=-31))["firma"]["abonelik"]["aktif"]
    assert s.main.kok_depo.firma_al("orkeflow-test")["plan"] == once["plan"]


def test_manager_lisansinda_elle_islem_ve_hatirlatma_yok(s, monkeypatch):
    ac(s)
    for yol, g in (("deneme-baslat", {}), ("abonelik", {"islem": "suresiz"})):
        r = s.yon.post(f"/yonetim/firmalar/ork-000001/{yol}", json=g)
        assert r.status_code == 409 and "Manager" in r.json()["hata"]
    hizmet(s, 1, lis=lisans("aylik", 1))
    s.main.abonelik_hatirlatma_hepsi(datetime.now().replace(hour=12))
    assert not s.main.kok_depo._calistir("SELECT 1 AS v FROM islem_log WHERE adim = 'abonelik_hatirlatma'", getir="hepsi")
    assert s.yon.post("/yonetim/firmalar/gunes/abonelik", json={"islem": "suresiz"}).status_code == 200


def test_ozet_ve_teknik_yonetim_listesi(s):
    ac(s)
    r = _imzali(s, "GET", YOL + "firma/ork-000001").json()
    assert r["manager_anahtari"] == K1 and r["hizmet_durumu"] == "aktif" and r["surum"] == 0 and "ali@" not in str(r)
    f = next(x for x in s.yon.get("/yonetim/firmalar").json()["firmalar"] if x["id"] == "ork-000001")
    assert f["manager"] == {"bagli": True, "lisans": True, "hizmet": "aktif", "giris_bilgisi": "bekliyor"}


def test_durdurulan_hizmet_teknik_yonetimde_sorun_sayilmaz(s):
    ac(s)
    hizmet(s, 1, "durduruldu", lisans("yillik", 365))
    d = next(f for f in s.yon.get("/yonetim/firma-listesi").json()["firmalar"] if f["id"] == "ork-000001")["sistem"]
    assert d["durum"] == "durduruldu" and "Manager'dan durduruldu" in d["nedenler"][0]
    k = {x["islem"] for x in s.yon.get("/yonetim/islemler").json()["islemler"]}
    assert "Lisans ya da hizmet Manager'dan değişti" in k
