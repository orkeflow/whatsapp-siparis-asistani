"""Süper yönetici: /admin, iki aşamalı doğrulama, deneme/abonelik, müşterinin WhatsApp bağlama düğmesi, sürüm 2 → 3 göçü.

Kapso'ya gerçek istek atılmaz; bağlantı linki, numara listesi ve webhook kurma taklit edilir.
"""
import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import kapso
from app.depo import Depo
from tests.test_cok_firma import (A_NUMARA, SIR, YONETICI, _giris, _kapso, _veri_ekle, iki_asama_kur,  # noqa: F401
                                  sistem, totp)


def _loglar(s, adim):
    return s.main.kok_depo._calistir("SELECT girdi, cikti, hata FROM islem_log WHERE adim = ?", (adim,), getir="hepsi")


def _cevaplar(s, fid):
    """Firmanın bayiye ürettiği cevaplar: gönderilenler ve onay bekleyen taslaklar."""
    return len(s.kayit.giden) + len(s.main.baglamlar.al(fid).depo.taslaklar("bekliyor"))


def _firma_ac(s, fid, eposta):
    r = s.yon.post("/yonetim/firmalar", json={"id": fid, "ad": fid.upper(), "eposta": eposta, "yetkili_adi": "Patron"})
    assert r.status_code == 200, r.text
    s.sifreler[fid] = (eposta, r.json()["gecici_sifre"])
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
    assert sistem.yon.get("/admin").status_code == 200 and "Firmalar" in sistem.yon.get("/admin").text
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


def test_firmaya_gecis_ve_sifre_degisimi_dogrulamayi_korur(sistem):
    assert sistem.yon.post("/yonetim/firmalar/a-gida/gec").status_code == 200
    assert sistem.yon.get("/panel/veri").json()["firma"] == "A Gıda"
    assert sistem.yon.get("/yonetim/firmalar").status_code == 200


# ------------------------------------------------------------------ deneme ve abonelik
def test_yeni_firma_14_gun_deneme_ile_acilir(sistem):
    v = _firma_ac(sistem, "c-gida", "patron@c.test")
    assert v["kalan_gun"] == 14 and v["panel_adresi"] == "https://test/panel"
    assert v["firma"]["abonelik"]["plan"] == "deneme" and v["firma"]["abonelik"]["aktif"] is True
    k = sistem.main.kok_depo.kullanici_eposta("patron@c.test")
    assert k["firma_id"] == "c-gida" and k["rol"] == "firma"  # yetkili hesabı firmaya bağlı açıldı
    assert _giris(sistem, "c-gida").get("/panel/veri").json()["abonelik"]["kalan_gun"] == 14


def test_suresi_dolan_firma_cevap_vermez_panel_salt_okunur(sistem):
    c = _giris(sistem, "a-gida")
    _veri_ekle(c, "A")
    dun = (sistem.main._tr_simdi() - timedelta(days=1)).strftime("%Y-%m-%d")
    sistem.main.kok_depo.firma_guncelle("a-gida", plan="deneme", deneme_bitis=dun)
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
    # yönetici paneli düzenleyebilir; süre uzayınca her şey geri gelir
    ozet = sistem.yon.post("/yonetim/firmalar/a-gida/abonelik", json={"islem": "uzat"}).json()
    assert ozet["abonelik"]["kalan_gun"] == 14 and ozet["abonelik"]["aktif"] is True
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
    assert a == {"plan": "aktif", "bitis": bitis, "kalan_gun": 30, "aktif": True}
    a = yon.post("/yonetim/firmalar/b-gida/abonelik", json={"islem": "suresiz"}).json()["abonelik"]
    assert a["plan"] == "suresiz" and a["aktif"] is True and a["kalan_gun"] is None
    # deneme uzatma bitişin üstüne eklenir
    sistem.main.kok_depo.firma_guncelle("b-gida", plan="deneme", deneme_bitis=(bugun + timedelta(days=3)).isoformat())
    assert yon.post("/yonetim/firmalar/b-gida/abonelik", json={"islem": "uzat"}).json()["abonelik"]["kalan_gun"] == 17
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
    assert [r[0] for r in con.execute("SELECT surum FROM sema_surumu ORDER BY surum")] == [2, 4]
    assert test["baglanti_durumu"] == "bagli" and d.firma_al("baska")["baglanti_durumu"] is None
    con.close()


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
