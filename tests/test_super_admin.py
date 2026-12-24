"""Süper yönetici: /admin, iki aşamalı doğrulama, deneme/abonelik, müşterinin WhatsApp bağlama düğmesi, sürüm 2 → 3 göçü.

Kapso'ya gerçek istek atılmaz; bağlantı linki, numara listesi ve webhook kurma taklit edilir.
"""
import sqlite3
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import kapso
from app.depo import SEMA_SURUMU, Depo
from tests.test_cok_firma import (A_NUMARA, SIR, YONETICI, _giris, _kapso, _veri_ekle, iki_asama_kur,  # noqa: F401
                                  sistem, totp)


def _loglar(s, adim):
    return s.main.kok_depo._calistir("SELECT girdi, cikti, hata FROM islem_log WHERE adim = ?", (adim,), getir="hepsi")


def _cevaplar(s, fid):
    """Firmanın bayiye ürettiği cevaplar: gönderilenler ve onay bekleyen taslaklar."""
    return len(s.kayit.giden) + len(s.main.baglamlar.al(fid).depo.taslaklar("bekliyor"))


def _firma_ac(s, fid, eposta, deneme=True):
    r = s.yon.post("/yonetim/firmalar", json={"id": fid, "ad": fid.upper(), "eposta": eposta, "yetkili_adi": "Patron"})
    assert r.status_code == 200, r.text
    s.sifreler[fid] = (eposta, r.json()["gecici_sifre"])
    if deneme and fid != "orkeflow-test":
        assert s.yon.post(f"/yonetim/firmalar/{fid}/deneme-baslat").status_code == 200
    return r.json()


class KapsoTaklit:
    def __init__(self, monkeypatch):
        self.linkler, self.webhooklar, self.numaralar, self.webhook_hatasi = [], [], [], False
        monkeypatch.setattr(kapso, "baglanti_linki", self._link)
        monkeypatch.setattr(kapso, "musteri_numaralari", lambda anahtar, musteri: [n for n in self.numaralar if n["customer_id"] == musteri])
        monkeypatch.setattr(kapso, "webhook_kur", self._webhook)
        monkeypatch.setattr(kapso, "numara_bul", lambda anahtar, pid: next(
            (n for n in self.numaralar if n["phone_number_id"] == pid), None))
        self.yeniden = []

    def _link(self, anahtar, ad, kisa_ad, donus, musteri_id=None, yeniden_numara=None):
        self.linkler.append((kisa_ad, donus))
        self.yeniden.append(yeniden_numara)
        return {"musteri_id": musteri_id or "mus-" + kisa_ad, "url": f"https://kapso.test/kur/{kisa_ad}", "son": "2026-12-16T00:00:00Z"}

    def _webhook(self, anahtar, numara_id, adres, gizli):
        if self.webhook_hatasi:
            raise kapso.KapsoHatasi("Kapso 500")
        self.webhooklar.append((numara_id, adres, gizli))
        return {"id": "wh-1", "yeni": True}


# ------------------------------------------------------------------ /admin ve iki aşamalı doğrulama
def test_admin_adresi_yalniz_dogrulanmis_yoneticiye(sistem):
    assert sistem.yon.get("/admin").status_code == 200 and "Teknik Yönetim" in sistem.yon.get("/admin").text
    assert sistem.yon.get("/yonetim").status_code == 200  # eski adres de çalışır
    musteri = _giris(sistem, "a-gida")
    assert musteri.get("/admin", follow_redirects=False).status_code == 403
    assert musteri.get("/yonetim/firmalar").status_code == 403
    assert musteri.post("/yonetim/firmalar/a-gida/abonelik", json={"islem": "suresiz"}).status_code == 403
    assert musteri.post("/yonetim/firmalar/b-gida/numara-esle").status_code == 403
    assert musteri.get("/iki-asama", follow_redirects=False).headers["location"] == "/panel"  # müşteriye kod sorulmaz
    anonim = TestClient(sistem.main.app, base_url="https://test")
    assert anonim.get("/admin", follow_redirects=False).headers["location"] == "/giris"


def test_kodsuz_yonetici_hicbir_yere_giremez(sistem):
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False).headers["location"] == "/iki-asama"
    assert c.get("/giris", follow_redirects=False).headers["location"] == "/iki-asama"
    assert c.get("/admin", follow_redirects=False).headers["location"] == "/iki-asama"
    assert c.get("/panel", follow_redirects=False).headers["location"] == "/iki-asama"
    assert c.get("/yonetim/firmalar").status_code == 401
    assert c.get("/panel/veri").status_code == 401
    assert c.post("/yonetim/firmalar/a-gida/gec").status_code == 401
    assert c.get("/sifre", follow_redirects=False).headers["location"] == "/iki-asama"
    assert c.post("/sifre", data={"mevcut": YONETICI[1], "yeni": "x" * 12, "yeni2": "x" * 12},
                  follow_redirects=False).headers["location"] == "/iki-asama"
    sayfa = c.get("/iki-asama").text
    assert "Doğrulama kodu" in sayfa and "secret=" not in sayfa  # kurulmuş hesapta anahtar bir daha gösterilmez


def test_kod_tekrar_kullanilamaz_kurtarma_kodu_bir_kez_gecer(sistem):
    def yeni():
        c = TestClient(sistem.main.app, base_url="https://test")
        c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]})
        return c
    c = yeni()
    assert c.post("/iki-asama", data={"kod": "000000"}).status_code == 401
    assert c.post("/iki-asama", data={"kod": totp(sistem.gizli)}).status_code == 401  # kurulumda kullanılan kod tekrar geçmez
    assert c.post("/iki-asama", data={"kod": totp(sistem.gizli, 1)}, follow_redirects=False).headers["location"] == "/panel"
    assert c.get("/yonetim/firmalar").status_code == 200
    kod = sistem.kurtarma[0]
    c2 = yeni()
    assert c2.post("/iki-asama", data={"kod": kod.upper()}, follow_redirects=False).headers["location"] == "/panel"
    c3 = yeni()
    assert c3.post("/iki-asama", data={"kod": kod}).status_code == 401
    assert any("kurtarma_kodu" in (r["cikti"] or "") for r in _loglar(sistem, "iki_asama"))


def test_hatali_kod_kilide_sayilir(sistem):
    c = TestClient(sistem.main.app, base_url="https://test")
    c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]})
    durumlar = [c.post("/iki-asama", data={"kod": "123456"}).status_code for _ in range(10)]
    assert 429 in durumlar
    assert c.post("/iki-asama", data={"kod": totp(sistem.gizli, 1)}).status_code == 429  # kilitliyken doğru kod da geçmez


def test_eszamanli_kod_denemeleri_siniri_asamaz(sistem):
    """Güvenlik taraması X-e23664ac52: sınır gövdeden önce denetlenince bekletilen 12 istek 12 kod denemesi olurdu."""
    from tests.eszamanli import gecikmeli_istekler
    c = TestClient(sistem.main.app, base_url="https://test")
    c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]})
    cerez = f"{sistem.main.CEREZ}={c.cookies.get(sistem.main.CEREZ)}"
    kodlar = gecikmeli_istekler(sistem.main.app, "/iki-asama", [f"kod={100000 + i}".encode() for i in range(12)], cerez)
    assert kodlar.count(401) <= 8 and kodlar.count(429) >= 4, kodlar


def test_eszamanli_mevcut_sifre_denemeleri_siniri_asamaz(sistem):
    """Aynı kalıp /sifre'de: oturumu ele geçiren biri mevcut şifreyi sınırın ötesinde deneyemesin."""
    from tests.eszamanli import gecikmeli_istekler
    c = _giris(sistem, "a-gida")
    cerez = f"{sistem.main.CEREZ}={c.cookies.get(sistem.main.CEREZ)}"
    govdeler = [f"mevcut=yanlis-{i}&yeni=baska-sifre-123&yeni2=baska-sifre-123".encode() for i in range(12)]
    kodlar = gecikmeli_istekler(sistem.main.app, "/sifre", govdeler, cerez)
    assert kodlar.count(401) <= 8 and kodlar.count(429) >= 4, kodlar


def test_firmaya_gecis_kodsuz_oturumu_dogrulanmis_saymaz(sistem, monkeypatch):
    """Güvenlik taraması X-d7cbf5f158 / X-2cb20935b4: doğrulama kapalıyken şifreyle açılmış oturum firmaya geçince
    "kod girildi" işareti alıyordu; doğrulama sonradan açılınca kod hiç sorulmuyordu."""
    monkeypatch.setattr(sistem.main.ayar, "IKI_ASAMA", False)
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False).status_code == 303
    assert c.post("/yonetim/firmalar/a-gida/gec").status_code == 200
    monkeypatch.setattr(sistem.main.ayar, "IKI_ASAMA", True)
    assert c.get("/admin", follow_redirects=False).headers["location"] == "/iki-asama"


def test_firmaya_gecis_oturum_suresini_uzatmaz(sistem, monkeypatch):
    """Firmaya her geçiş yeni 7 günlük çerez veriyordu; oturum kendini sonsuza kadar uzatabiliyordu."""
    def coz(deger):  # çerez değeri tırnaklı gelir (base64 '=' içerir)
        return sistem.main.kullanici_cerezi.coz(deger.strip('"'))
    once = coz(sistem.yon.cookies.get(sistem.main.CEREZ))
    simdi = time.time()
    monkeypatch.setattr(time, "time", lambda: simdi + 3600)  # bir saat sonra geçiş
    r = sistem.yon.post("/yonetim/firmalar/a-gida/gec")
    assert r.status_code == 200
    sonra = coz(r.cookies.get(sistem.main.CEREZ))
    assert sonra["f"] == "a-gida" and sonra["m"] == 1 and sonra["b"] == once["b"]


def test_eposta_sonuna_bosluk_eklemek_hesap_siniri_atlatmaz(sistem):
    """Güvenlik taraması X-57dbdbea60: e-postanın sonuna boşluk doldurup en sona bir harf koyan biri, kesme
    işleminden sonra her denemede başka bir sayaç anahtarı elde ediyordu. Hesabın sınırı tek sayaçta sayılmalı."""
    c = TestClient(sistem.main.app, base_url="https://test")
    n = 254 - len(YONETICI[0])
    for i in range(8):
        dolgu = " " * i + "\t" + " " * (n - i - 1)  # her denemede farklı boşluk dizisi
        r = c.post("/giris", data={"eposta": YONETICI[0] + dolgu + "x", "sifre": "yanlis-sifre"},
                   headers={"x-forwarded-for": f"10.1.0.{i}"}, follow_redirects=False)
        assert r.status_code == 401
    r = c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]},
               headers={"x-forwarded-for": "10.1.9.9"}, follow_redirects=False)
    assert r.status_code == 429


def test_dogru_sifreyle_giris_kod_hata_sayacini_sifirlamaz(sistem):
    """Güvenlik taraması X-22248deead: şifreyi bilen biri her 7 yanlış koddan sonra yeniden giriş yapıp
    sayacı sıfırlayarak doğrulama kodunu sınırsız deneyemesin. Kod sayacını yalnız doğru kod siler."""
    c = TestClient(sistem.main.app, base_url="https://test")
    c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]})
    assert [c.post("/iki-asama", data={"kod": "123456"}).status_code for _ in range(7)] == [401] * 7
    assert c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]},
                  follow_redirects=False).headers["location"] == "/iki-asama"
    assert c.post("/iki-asama", data={"kod": "123456"}).status_code == 401
    assert c.post("/iki-asama", data={"kod": totp(sistem.gizli, 1)}).status_code == 429


def test_firmaya_gecis_ve_sifre_degisimi_dogrulamayi_korur(sistem):
    assert sistem.yon.post("/yonetim/firmalar/a-gida/gec").status_code == 200
    assert sistem.yon.get("/panel/veri").json()["firma"] == "A Gıda"
    assert sistem.yon.get("/yonetim/firmalar").status_code == 200


# ------------------------------------------------------------------ deneme ve abonelik
def test_yeni_firmada_deneme_kendiliginden_baslamaz(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    v = _firma_ac(sistem, "c-gida", "patron@c.test", deneme=False)
    assert v["panel_adresi"] == "https://test/panel"
    a = v["firma"]["abonelik"]
    assert a["plan"] == "baslamadi" and a["aktif"] is False and a["yazilir"] is True and a["deneme_kullanildi"] is False
    k = sistem.main.kok_depo.kullanici_eposta("patron@c.test")
    assert k["firma_id"] == "c-gida" and k["rol"] == "firma"  # yetkili hesabı firmaya bağlı açıldı
    # müşteri girer, ürün/bayi girer, numarasını bağlar: deneme yine başlamaz, asistan cevap vermez
    c = _giris(sistem, "c-gida")
    _veri_ekle(c, "C")
    c.post("/panel/whatsapp/baglanti-linki")
    taklit.numaralar = [{"customer_id": "mus-c-gida", "phone_number_id": "3330003", "display_phone_number": "+90 530 000 00 03"}]
    assert c.post("/panel/whatsapp/kontrol").json()["durum"] == "baglandi"
    f = sistem.main.kok_depo.firma_al("c-gida")
    assert f["plan"] == "baslamadi" and f["deneme_baslangic"] is None and f["deneme_bitis"] is None
    sistem.kayit.giden.clear()
    _kapso(sistem, "3330003", "merhaba", "wamid.bas1")
    assert _cevaplar(sistem, "c-gida") == 0
    assert c.get("/panel/veri").json()["abonelik"]["plan"] == "baslamadi"


def test_deneme_bir_kez_336_saat_baslar(sistem):
    _firma_ac(sistem, "c-gida", "patron@c.test", deneme=False)
    c = _giris(sistem, "c-gida")
    _veri_ekle(c, "C")
    assert sistem.yon.post("/yonetim/firmalar/c-gida/numara", json={"kapso_numara_id": "3330003"}).status_code == 200
    assert c.post("/yonetim/firmalar/c-gida/deneme-baslat").status_code == 403  # müşteri başlatamaz
    a = sistem.yon.post("/yonetim/firmalar/c-gida/deneme-baslat").json()["abonelik"]
    f = sistem.main.kok_depo.firma_al("c-gida")
    from datetime import datetime
    assert datetime.fromisoformat(f["deneme_bitis"]) - datetime.fromisoformat(f["deneme_baslangic"]) == timedelta(hours=336)
    assert a["plan"] == "deneme" and a["aktif"] is True and a["deneme_kullanildi"] is True
    assert (a["kalan_gun"], a["kalan_saat"]) in ((13, 23), (14, 0)) and a["baslangic"] == f["deneme_baslangic"]
    # ikinci kez, uzatma, aynı anda iki istek: hiçbiri süreyi değiştirmez
    r = sistem.yon.post("/yonetim/firmalar/c-gida/deneme-baslat")
    assert r.status_code == 409 and "kullanılmış" in r.json()["hata"]
    assert sistem.yon.post("/yonetim/firmalar/c-gida/abonelik", json={"islem": "uzat"}).status_code == 409
    assert sistem.main.kok_depo.deneme_baslat("c-gida", "2030-01-01T00:00:00", "2030-01-15T00:00:00") is False
    assert sistem.main.kok_depo.firma_al("c-gida")["deneme_bitis"] == f["deneme_bitis"]
    # veritabanı da başlangıcın değişmesine izin vermez (tetikleyici)
    with pytest.raises(Exception):
        sistem.main.kok_depo._calistir("UPDATE firmalar SET deneme_baslangic = NULL WHERE id = 'c-gida'")
    assert sistem.main.kok_depo.firma_al("c-gida")["deneme_baslangic"] == f["deneme_baslangic"]
    assert any("c-gida" in r["girdi"] for r in _loglar(sistem, "deneme_baslat"))
    sistem.kayit.giden.clear()
    _kapso(sistem, "3330003", "merhaba", "wamid.den1")
    assert _cevaplar(sistem, "c-gida") == 1  # deneme başlayınca asistan çalışır
    # süre dolduktan sonra da ikinci hak yok
    sistem.main.kok_depo.firma_guncelle("c-gida", deneme_bitis="2020-01-01T00:00:00")
    assert sistem.yon.post("/yonetim/firmalar/c-gida/deneme-baslat").status_code == 409


def test_eszamanli_iki_istekten_yalniz_biri_deneme_baslatir(sistem):
    from concurrent.futures import ThreadPoolExecutor
    _firma_ac(sistem, "c-gida", "patron@c.test", deneme=False)
    with ThreadPoolExecutor(8) as h:
        kodlar = list(h.map(lambda _: sistem.yon.post("/yonetim/firmalar/c-gida/deneme-baslat").status_code, range(8)))
    assert sorted(kodlar) == [200] + [409] * 7
    assert sum(1 for r in _loglar(sistem, "deneme_baslat") if "c-gida" in r["girdi"] and not r["hata"]) == 1


def test_ucretli_ve_suresiz_firmada_deneme_baslamaz(sistem):
    _firma_ac(sistem, "c-gida", "patron@c.test", deneme=False)
    sistem.yon.post("/yonetim/firmalar/c-gida/abonelik", json={"islem": "suresiz"})
    assert sistem.yon.post("/yonetim/firmalar/c-gida/deneme-baslat").status_code == 409
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-yok/deneme-baslat").status_code == 404


def test_suresi_dolan_firma_cevap_vermez_panel_salt_okunur(sistem):
    c = _giris(sistem, "a-gida")
    _veri_ekle(c, "A")
    once = sistem.main.kok_depo.firma_al("a-gida")
    bitti = (sistem.main._tr_simdi() - timedelta(minutes=5)).isoformat(timespec="seconds")
    sistem.main.kok_depo.firma_guncelle("a-gida", deneme_bitis=bitti)
    sistem.kayit.giden.clear()
    r = _kapso(sistem, A_NUMARA, "merhaba", "wamid.sure1")
    assert r.status_code == 200 and _cevaplar(sistem, "a-gida") == 0
    assert any("a-gida" in r["girdi"] for r in _loglar(sistem, "abonelik_pasif"))
    v = c.get("/panel/veri").json()
    assert v["abonelik"]["aktif"] is False and v["abonelik"]["kalan_gun"] == -1
    assert c.get("/panel/urunler").status_code == 200 and c.get("/panel/siparisler.xlsx").status_code == 200
    r = c.post("/panel/urunler", json={"kod": "UN-25", "ad": "Un 25 kg", "birim": "çuval", "fiyat": "1", "stok": "1"})
    assert r.status_code == 403 and "Deneme süreniz doldu" in r.json()["hata"]
    assert len(c.get("/panel/urunler").json()["urunler"]) == 1  # veri yerinde
    # süre otomatik uzamaz, ikinci deneme yok; WhatsApp bağlantısı ve kullanıcılar aynı kalır
    assert sistem.yon.post("/yonetim/firmalar/a-gida/deneme-baslat").status_code == 409
    assert sistem.yon.post("/yonetim/firmalar/a-gida/abonelik", json={"islem": "uzat"}).status_code == 409
    sonra = sistem.main.kok_depo.firma_al("a-gida")
    for alan in ("kapso_numara_id", "baglanti_durumu", "durum", "deneme_baslangic"):
        assert sonra[alan] == once[alan], alan
    assert v["abonelik"]["deneme_kullanildi"] is True
    # ücretli üyelik başlayınca her şey geri gelir
    bitis = (sistem.main._tr_simdi().date() + timedelta(days=30)).isoformat()
    ozet = sistem.yon.post("/yonetim/firmalar/a-gida/abonelik", json={"islem": "baslat", "bitis": bitis}).json()
    assert ozet["abonelik"]["plan"] == "aktif" and ozet["abonelik"]["aktif"] is True
    assert c.post("/panel/urunler", json={"kod": "UN-25", "ad": "Un 25 kg", "birim": "çuval", "fiyat": "1", "stok": "1"}).status_code == 200
    _kapso(sistem, A_NUMARA, "merhaba", "wamid.sure2")
    assert _cevaplar(sistem, "a-gida") == 1


def test_abonelik_islemleri(sistem):
    yon = sistem.yon
    bugun = sistem.main._tr_simdi().date()
    assert yon.post("/yonetim/firmalar/b-gida/abonelik", json={"islem": "baslat", "bitis": "2020-01-01"}).status_code == 422
    assert yon.post("/yonetim/firmalar/b-gida/abonelik", json={"islem": "baslat"}).status_code == 422
    assert yon.post("/yonetim/firmalar/b-gida/abonelik", json={"islem": "sil"}).status_code == 422
    bitis = (bugun + timedelta(days=30)).isoformat()
    a = yon.post("/yonetim/firmalar/b-gida/abonelik", json={"islem": "baslat", "bitis": bitis}).json()["abonelik"]
    assert (a["plan"], a["bitis"], a["kalan_gun"], a["aktif"]) == ("aktif", bitis, 30, True)
    a = yon.post("/yonetim/firmalar/b-gida/abonelik", json={"islem": "suresiz"}).json()["abonelik"]
    assert a["plan"] == "suresiz" and a["aktif"] is True and a["kalan_gun"] is None
    assert any(r["girdi"] and "b-gida" in r["girdi"] for r in _loglar(sistem, "abonelik"))


def test_test_firmasi_suresiz_ve_numarasi_degismez(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "orkeflow-test", "test@orkeflow.test")
    # Kapso'daki deneme hattı: hiçbir müşteriye bağlı değil
    taklit.numaralar = [{"customer_id": None, "phone_number_id": "597907523413541", "kind": "sandbox", "business_account_id": "2102230076919824"}]
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-test/numara", json={"kapso_numara_id": "597907523413541"}).status_code == 200
    w = sistem.main.kok_depo.firma_al("orkeflow-test")
    assert (w["kapso_waba_id"], w["baglanti_turu"], w["baglanti_durumu"]) == ("2102230076919824", "sandbox", "bagli")
    taklit.webhooklar.clear()
    # test firmasının numarası elle de değiştirilemez ya da kaldırılamaz
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-test/numara", json={"kapso_numara_id": "1234567"}).status_code == 409
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-test/numara", json={"kapso_numara_id": ""}).status_code == 409
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-test/numara", json={"kapso_numara_id": "597907523413541"}).status_code == 200
    # planı yanlışlıkla deneme olsa ve süresi geçse bile test firması süresizdir
    sistem.main.kok_depo.firma_guncelle("orkeflow-test", plan="deneme", deneme_bitis="2020-01-01")
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-test/abonelik", json={"islem": "uzat"}).status_code == 409
    c = _giris(sistem, "orkeflow-test")
    v = c.get("/panel/veri").json()
    assert v["abonelik"]["plan"] == "suresiz" and v["abonelik"]["aktif"] is True
    assert v["whatsapp_hat"]["test_firmasi"] is True and v["whatsapp_hat"]["bagli"] is True
    assert c.post("/panel/whatsapp/baglanti-linki").status_code == 409 and taklit.linkler == []
    assert c.post("/panel/whatsapp/kontrol").json()["durum"] == "bagli"
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-test/numara-esle").json()["durum"] == "bagli"
    assert sistem.main.kok_depo.firma_al("orkeflow-test")["kapso_numara_id"] == "597907523413541" and taklit.webhooklar == []
    sistem.kayit.giden.clear()
    _kapso(sistem, "597907523413541", "merhaba", "wamid.test1")
    assert _cevaplar(sistem, "orkeflow-test") == 1  # test hattı cevap vermeye devam eder


# ------------------------------------------------------------------ müşterinin WhatsApp bağlama düğmesi
def test_musteri_numarasini_baglar(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "c-gida", "patron@c.test")
    c = _giris(sistem, "c-gida")
    assert c.get("/panel/whatsapp").json()["bagli"] is False
    r = c.post("/panel/whatsapp/baglanti-linki", json={"firma_id": "a-gida"})  # gövdedeki firma yok sayılır
    assert r.status_code == 200 and r.json()["url"] == "https://kapso.test/kur/c-gida"
    assert taklit.linkler == [("c-gida", "https://test")]
    assert sistem.main.kok_depo.firma_al("c-gida")["kapso_musteri_id"] == "mus-c-gida"
    # numara henüz yok
    assert c.post("/panel/whatsapp/kontrol").json()["durum"] == "bekliyor"
    # iki numara: belirsiz, yazılmaz
    taklit.numaralar = [{"customer_id": "mus-c-gida", "phone_number_id": "3330003", "display_phone_number": "+90 530 000 00 03"},
                        {"customer_id": "mus-c-gida", "phone_number_id": "3330004", "display_phone_number": "+90 530 000 00 04"}]
    assert c.post("/panel/whatsapp/kontrol").json()["durum"] == "coklu"
    # başka firmanın numarası: yazılmaz
    taklit.numaralar = [{"customer_id": "mus-c-gida", "phone_number_id": A_NUMARA, "display_phone_number": "+90 530 000 00 01"}]
    assert c.post("/panel/whatsapp/kontrol").json()["durum"] == "baska_firmada"
    # webhook kurulamazsa numara yazılmaz
    taklit.numaralar = [{"customer_id": "mus-c-gida", "phone_number_id": "3330003", "display_phone_number": "+90 530 000 00 03"}]
    taklit.webhook_hatasi = True
    assert c.post("/panel/whatsapp/kontrol").json()["durum"] == "webhook_hatasi"
    assert sistem.main.kok_depo.firma_al("c-gida")["kapso_numara_id"] is None
    taklit.webhook_hatasi = False
    v = c.post("/panel/whatsapp/kontrol").json()
    assert v["durum"] == "baglandi" and v["bagli"] is True and v["numara"] == "+90 530 000 00 03"
    assert taklit.webhooklar == [("3330003", "https://test/webhook/kapso", SIR)]
    assert sistem.main.kok_depo.firma_al("c-gida")["kapso_numara_id"] == "3330003"
    assert sistem.main.kok_depo.firma_al("a-gida")["kapso_numara_id"] == A_NUMARA  # diğer firmalar aynı
    # bağlı firmada yeni link yok; müşteri numarayı değiştiremez
    assert c.post("/panel/whatsapp/baglanti-linki").status_code == 409
    assert c.post("/yonetim/firmalar/c-gida/numara", json={"kapso_numara_id": ""}).status_code == 403
    # gelen mesaj artık bu firmaya gider
    _veri_ekle(c, "C")
    sistem.kayit.giden.clear()
    _kapso(sistem, "3330003", "merhaba", "wamid.c1")
    assert _cevaplar(sistem, "c-gida") == 1 and _cevaplar(sistem, "a-gida") == 0


def test_link_siniri_ve_bitmis_deneme(sistem, monkeypatch):
    KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "c-gida", "patron@c.test")
    c = _giris(sistem, "c-gida")
    assert [c.post("/panel/whatsapp/baglanti-linki").status_code for _ in range(4)] == [200, 200, 200, 429]
    sistem.main.kok_depo.firma_guncelle("c-gida", deneme_bitis="2020-01-01")
    sistem.main._link_istekleri.clear()
    assert c.post("/panel/whatsapp/baglanti-linki").status_code == 403


def test_yonetici_otomatik_esler(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "c-gida", "patron@c.test")
    assert sistem.yon.post("/yonetim/firmalar/c-gida/numara-esle").json()["durum"] == "link_yok"
    sistem.main.kok_depo.firma_guncelle("c-gida", kapso_musteri_id="mus-c-gida")
    taklit.numaralar = [{"customer_id": "mus-c-gida", "phone_number_id": "3330003", "display_phone_number": "+90 530 000 00 03"}]
    v = sistem.yon.post("/yonetim/firmalar/c-gida/numara-esle").json()
    assert v["durum"] == "baglandi" and v["firma"]["whatsapp"]["numara"] == "+90 530 000 00 03"


def test_baglandi_sayfasi_kendiliginden_kontrol_eder(sistem):
    r = TestClient(sistem.main.app, base_url="https://test").get("/baglandi")
    assert r.status_code == 200 and "/panel/whatsapp/kontrol" in r.text and "bağlandı" in r.text
    # oturumsuz kontrol: giriş ister, hiçbir şey yazmaz
    assert TestClient(sistem.main.app, base_url="https://test").post("/panel/whatsapp/kontrol").status_code == 401


# ------------------------------------------------------------------ göç
_ESKI_SEMA = """
CREATE TABLE firmalar (id TEXT PRIMARY KEY, ad TEXT NOT NULL, durum TEXT NOT NULL DEFAULT 'aktif',
    kapso_numara_id TEXT UNIQUE, kapso_musteri_id TEXT, olusturuldu TEXT NOT NULL);
CREATE TABLE kullanicilar (id INTEGER PRIMARY KEY AUTOINCREMENT, firma_id TEXT REFERENCES firmalar(id), eposta TEXT NOT NULL UNIQUE,
    ad TEXT NOT NULL DEFAULT '', sifre_ozeti TEXT NOT NULL, rol TEXT NOT NULL, sifre_degismeli INTEGER NOT NULL DEFAULT 1,
    gecici_bitis TEXT, oturum_surumu INTEGER NOT NULL DEFAULT 1, aktif INTEGER NOT NULL DEFAULT 1, olusturuldu TEXT NOT NULL, son_giris TEXT);
CREATE TABLE sema_surumu (surum INTEGER PRIMARY KEY, uygulandi TEXT NOT NULL);
INSERT INTO sema_surumu VALUES (2, '2026-11-15T10:00:00');
INSERT INTO firmalar VALUES ('orkeflow-test', 'Orkeflow Test', 'aktif', '597907523413541', 'mus-test', '2026-11-15T10:00:00');
INSERT INTO firmalar VALUES ('baska', 'Başka', 'durduruldu', NULL, NULL, '2026-11-15T10:00:00');
INSERT INTO kullanicilar (firma_id, eposta, sifre_ozeti, rol, sifre_degismeli, olusturuldu)
    VALUES ('orkeflow-test', 'test@orkeflow.test', 'ozet', 'firma', 0, '2026-11-15T10:00:00');
INSERT INTO kullanicilar (firma_id, eposta, sifre_ozeti, rol, sifre_degismeli, olusturuldu)
    VALUES (NULL, 'info@orkeflow.test', 'ozet2', 'orkeflow', 0, '2026-11-15T10:00:00');
"""


def test_surum_2_den_3_e_goc_yalniz_ekler(tmp_path):
    yol = tmp_path / "eski.db"
    con = sqlite3.connect(yol)
    con.executescript(_ESKI_SEMA)
    con.close()
    d = Depo(f"sqlite:///{yol}", firma_id=None)
    Depo(f"sqlite:///{yol}", firma_id=None)  # ikinci açılış da güvenli
    test = d.firma_al("orkeflow-test")
    assert test["kapso_numara_id"] == "597907523413541" and test["kapso_musteri_id"] == "mus-test" and test["plan"] == "suresiz"
    assert d.firma_al("baska")["plan"] == "suresiz" and d.firma_al("baska")["durum"] == "durduruldu"
    assert len(d.firmalar()) == 2 and len(d.kullanicilar()) == 2
    k = d.kullanici_eposta("test@orkeflow.test")
    assert k["sifre_ozeti"] == "ozet" and k["iki_asama_acik"] is False and k["firma_id"] == "orkeflow-test"
    con = sqlite3.connect(yol)
    assert [r[0] for r in con.execute("SELECT surum FROM sema_surumu ORDER BY surum")] == [2, SEMA_SURUMU]
    assert test["deneme_baslangic"] is None  # süresiz firmanın deneme hakkı açık kalır ama süresizken başlatılamaz
    assert test["baglanti_durumu"] == "bagli" and d.firma_al("baska")["baglanti_durumu"] is None
    con.close()


_SEMA_4 = """
CREATE TABLE firmalar (id TEXT PRIMARY KEY, ad TEXT NOT NULL, durum TEXT NOT NULL DEFAULT 'aktif',
    kapso_numara_id TEXT UNIQUE, kapso_musteri_id TEXT, olusturuldu TEXT NOT NULL, plan TEXT, deneme_bitis TEXT,
    abonelik_bitis TEXT, whatsapp_numara TEXT, kapso_waba_id TEXT, baglanti_turu TEXT, baglanti_durumu TEXT, baglanti_tarihi TEXT);
CREATE TABLE sema_surumu (surum INTEGER PRIMARY KEY, uygulandi TEXT NOT NULL);
INSERT INTO sema_surumu VALUES (4, '2026-11-17T12:00:00');
INSERT INTO firmalar (id, ad, olusturuldu, plan, deneme_bitis, kapso_musteri_id)
    VALUES ('aygun-gida', 'Aygün Gıda', '2026-11-17T04:54:53', 'deneme', '2026-12-29', 'mus-aygun');
INSERT INTO firmalar (id, ad, olusturuldu, plan, kapso_numara_id, baglanti_durumu)
    VALUES ('orkeflow-test', 'Orkeflow Test', '2026-11-15T16:17:05', 'suresiz', '597907523413541', 'bagli');
"""


def test_surum_4_ten_5_e_goc_deneme_hakkini_kullanilmis_sayar(tmp_path):
    """Denemedeki firmanın bitişi aynen kalır, hakkı kullanılmış sayılır; süresiz firma ve numaralar değişmez."""
    yol = tmp_path / "s4.db"
    con = sqlite3.connect(yol)
    con.executescript(_SEMA_4)
    con.close()
    d = Depo(f"sqlite:///{yol}", firma_id=None)
    Depo(f"sqlite:///{yol}", firma_id=None)
    a = d.firma_al("aygun-gida")
    assert (a["plan"], a["deneme_bitis"], a["deneme_baslangic"], a["kapso_musteri_id"]) == ("deneme", "2026-12-29", "2026-11-17T04:54:53", "mus-aygun")
    t = d.firma_al("orkeflow-test")
    assert (t["plan"], t["deneme_baslangic"], t["kapso_numara_id"], t["baglanti_durumu"]) == ("suresiz", None, "597907523413541", "bagli")
    assert d.deneme_baslat("aygun-gida", "2026-11-18T00:00:00", "2026-12-02T00:00:00") is False
    assert len(d.firmalar()) == 2


def test_kapso_musteri_numaralari_suzer(monkeypatch):
    istekler = []

    def sahte(yontem, yol, anahtar, **kw):
        istekler.append((yontem, yol, kw.get("params")))
        return {"data": [{"customer_id": "m1", "phone_number_id": "1"}, {"customer_id": "m2", "phone_number_id": "2"}]}
    monkeypatch.setattr(kapso, "_istek", sahte)
    assert [n["phone_number_id"] for n in kapso.musteri_numaralari("k", "m1")] == ["1"]
    assert istekler == [("GET", "/whatsapp/phone_numbers", {"customer_id": "m1", "per_page": 100})]
    assert kapso.musteri_numaralari("k", "") == []


def test_kapso_webhook_ayni_adreste_ikinci_kez_acilmaz(monkeypatch):
    istekler = []

    def sahte(yontem, yol, anahtar, **kw):
        istekler.append((yontem, yol, kw.get("json")))
        if yontem == "GET":
            return {"data": [{"id": "w0", "url": "https://baska/webhook/kapso"}] + ([{"id": "w1", "url": "https://test/webhook/kapso"}] if len(istekler) > 2 else [])}
        return {"data": {"id": "w1"}}
    monkeypatch.setattr(kapso, "_istek", sahte)
    assert kapso.webhook_kur("k", "333", "https://test/webhook/kapso", "sir") == {"id": "w1", "yeni": True}
    govde = istekler[1][2]["whatsapp_webhook"]
    assert istekler[1][:2] == ("POST", "/whatsapp/phone_numbers/333/webhooks")
    assert govde == {"url": "https://test/webhook/kapso", "secret_key": "sir", "kind": "kapso",
                     "events": ["whatsapp.message.received"], "payload_version": "v2", "active": True}
    assert kapso.webhook_kur("k", "333", "https://test/webhook/kapso", "sir") == {"id": "w1", "yeni": False}
    assert len(istekler) == 3  # ikinci çağrıda yalnız okundu
    with pytest.raises(kapso.KapsoHatasi):
        kapso.webhook_kur("k", "333", "https://test/webhook/kapso", "")


def test_dogrulama_kapaliyken_yonetici_yalniz_sifreyle_girer(sistem, monkeypatch):
    """IKI_ASAMA kapalı (canlının varsayılanı): kod sorulmaz, /admin ve paneller şifreyle açılır; müşteri yine giremez."""
    monkeypatch.setattr(sistem.main.ayar, "IKI_ASAMA", False)
    c = TestClient(sistem.main.app, base_url="https://test")
    assert c.post("/giris", data={"eposta": YONETICI[0], "sifre": YONETICI[1]}, follow_redirects=False).headers["location"] == "/panel"
    assert c.get("/admin").status_code == 200 and c.get("/yonetim/firmalar").status_code == 200
    assert c.get("/panel/veri").status_code == 200
    assert c.get("/iki-asama", follow_redirects=False).headers["location"] == "/panel"
    assert c.get("/sifre").status_code == 200
    assert _giris(sistem, "a-gida").get("/admin", follow_redirects=False).status_code == 403
    anonim = TestClient(sistem.main.app, base_url="https://test")
    assert anonim.get("/admin", follow_redirects=False).headers["location"] == "/giris"


def test_dogrulama_varsayilan_kapali(monkeypatch):
    monkeypatch.delenv("IKI_ASAMA", raising=False)
    from app.ayarlar import Ayar
    assert Ayar().IKI_ASAMA is False
