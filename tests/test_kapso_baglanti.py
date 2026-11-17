"""Kapso bağlantısı: External ID = firma kimliği, numara bağlanınca/kopunca gelen proje olayları, WABA kimliği ve bağlantı
türü kaydı, yöneticinin elle bağlamasında Kapso denetimi, firmalar arası ayrım.

Kapso'ya gerçek istek atılmaz.
"""
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import kapso
from tests.test_cok_firma import A_NUMARA, SIR, _giris, _kapso, _veri_ekle, sistem  # noqa: F401
from tests.test_super_admin import KapsoTaklit, _cevaplar, _firma_ac, _loglar

AYGUN_NUMARA = "4440004"


def _olay(s, olay, govde, imzali=True):
    b = json.dumps(govde).encode()
    h = {"x-webhook-event": olay, "content-type": "application/json"}
    if imzali:
        h["x-webhook-signature"] = hmac.new(SIR.encode(), b, hashlib.sha256).hexdigest()
    return TestClient(s.main.app, base_url="https://test").post("/webhook/kapso/proje", content=b, headers=h)


def _aygun(s, taklit):
    _firma_ac(s, "aygun-gida", "patron@aygun.test")
    s.main.kok_depo.firma_guncelle("aygun-gida", kapso_musteri_id="mus-aygun")
    taklit.numaralar = [{"customer_id": "mus-aygun", "phone_number_id": AYGUN_NUMARA, "display_phone_number": "+90 532 000 00 04",
                         "business_account_id": "waba-4", "is_coexistence": True, "kind": "production"}]


def _bagli(s, fid):
    f = s.main.kok_depo.firma_al(fid)
    return f["kapso_numara_id"], f["kapso_waba_id"], f["baglanti_turu"], f["baglanti_durumu"]


# ------------------------------------------------------------------ proje olayları
def test_numara_olayi_yalniz_external_id_ve_musteri_tutarsa_baglar(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _aygun(sistem, taklit)
    olusan = "whatsapp.phone_number.created"
    # imzasız olay reddedilir
    assert _olay(sistem, olusan, {"phone_number_id": AYGUN_NUMARA, "customer": {"id": "mus-aygun", "external_id": "aygun-gida"}},
                 imzali=False).status_code == 401
    # External ID başka firmanın: o firmanın Kapso müşterisi tutmadığı için hiçbir şey yazılmaz
    assert _olay(sistem, olusan, {"phone_number_id": AYGUN_NUMARA, "customer": {"id": "mus-aygun", "external_id": "a-gida"}}).status_code == 200
    # External ID doğru ama müşteri kimliği başka
    assert _olay(sistem, olusan, {"phone_number_id": AYGUN_NUMARA, "customer": {"id": "mus-baska", "external_id": "aygun-gida"}}).status_code == 200
    # bilinmeyen firma
    assert _olay(sistem, olusan, {"phone_number_id": AYGUN_NUMARA, "customer": {"id": "x", "external_id": "yok-boyle"}}).status_code == 200
    assert _bagli(sistem, "aygun-gida") == (None, None, None, None)
    assert sistem.main.kok_depo.firma_al("a-gida")["kapso_numara_id"] == A_NUMARA and taklit.webhooklar == []
    assert sum(1 for r in _loglar(sistem, "numara_olayi") if r["hata"]) == 3
    # doğru olay: önce mesaj webhook'u, sonra numara + WABA + tür
    dogru = {"phone_number_id": AYGUN_NUMARA, "project": {"id": "p"}, "customer": {"id": "mus-aygun", "external_id": "aygun-gida"}}
    assert _olay(sistem, olusan, dogru).status_code == 200
    assert _bagli(sistem, "aygun-gida") == (AYGUN_NUMARA, "waba-4", "coexistence", "bagli")
    assert taklit.webhooklar == [(AYGUN_NUMARA, "https://test/webhook/kapso", SIR)]
    # aynı olay ikinci kez: sonuç aynı, yeni webhook yok
    assert _olay(sistem, olusan, dogru).status_code == 200
    assert _bagli(sistem, "aygun-gida") == (AYGUN_NUMARA, "waba-4", "coexistence", "bagli") and len(taklit.webhooklar) == 1
    c = _giris(sistem, "aygun-gida")
    w = c.get("/panel/whatsapp").json()
    assert w["bagli"] and w["baglanti"] == "bagli" and w["tur"] == "coexistence" and w["numara"] == "+90 532 000 00 04" and w["tarih"]


def test_kopma_ve_yeniden_baglanma(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _aygun(sistem, taklit)
    c = _giris(sistem, "aygun-gida")
    assert c.post("/panel/whatsapp/kontrol").json()["durum"] == "baglandi"
    assert c.post("/panel/whatsapp/baglanti-linki").status_code == 409  # bağlıyken link yok
    # Kapso "koptu" der (gövde data içinde de gelebilir)
    assert _olay(sistem, "whatsapp.phone_number.disconnected", {"data": {"phone_number_id": AYGUN_NUMARA}}).status_code == 200
    assert _bagli(sistem, "aygun-gida") == (AYGUN_NUMARA, "waba-4", "coexistence", "koptu")  # numara silinmez
    assert c.get("/panel/whatsapp").json()["baglanti"] == "koptu"
    # müşteri aynı numarayla yeniden bağlanır
    r = c.post("/panel/whatsapp/baglanti-linki")
    assert r.status_code == 200 and taklit.yeniden[-1] == "+905320000004"
    # dönüş adresindeki numara firmanınki: Kapso'dan doğrulanıp yeniden bağlı sayılır
    assert c.post("/panel/whatsapp/kontrol", json={"phone_number_id": AYGUN_NUMARA}).json()["durum"] == "bagli"
    assert _bagli(sistem, "aygun-gida")[3] == "bagli"
    # Kapso olayıyla da: koptu → yeniden bağlandı
    _olay(sistem, "whatsapp.phone_number.deleted", {"phone_number_id": AYGUN_NUMARA})
    assert _bagli(sistem, "aygun-gida")[3] == "koptu"
    _olay(sistem, "whatsapp.phone_number.reconnected", {"phone_number_id": AYGUN_NUMARA,
                                                         "customer": {"id": "mus-aygun", "external_id": "aygun-gida"}})
    assert _bagli(sistem, "aygun-gida")[3] == "bagli"
    # tanınmayan numaranın kopması hiçbir firmayı etkilemez
    _olay(sistem, "whatsapp.phone_number.disconnected", {"phone_number_id": "9999999"})
    assert sistem.main.kok_depo.firma_al("a-gida")["baglanti_durumu"] == "bagli"


def test_test_firmasi_koptu_olayinda_bile_link_uretmez(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "orkeflow-test", "test@orkeflow.test")
    taklit.numaralar = [{"customer_id": None, "phone_number_id": "597907523413541", "kind": "sandbox", "business_account_id": "w"}]
    assert sistem.yon.post("/yonetim/firmalar/orkeflow-test/numara", json={"kapso_numara_id": "597907523413541"}).status_code == 200
    _olay(sistem, "whatsapp.phone_number.disconnected", {"phone_number_id": "597907523413541"})
    c = _giris(sistem, "orkeflow-test")
    assert c.post("/panel/whatsapp/baglanti-linki").status_code == 409 and taklit.linkler == []
    assert sistem.main.kok_depo.firma_al("orkeflow-test")["kapso_numara_id"] == "597907523413541"


# ------------------------------------------------------------------ firmalar arası ayrım
def test_mesajlar_yalniz_kendi_firmasina_duser(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "orkeflow-test", "test@orkeflow.test")
    taklit.numaralar = [{"customer_id": None, "phone_number_id": "597907523413541", "kind": "sandbox"}]
    sistem.yon.post("/yonetim/firmalar/orkeflow-test/numara", json={"kapso_numara_id": "597907523413541"})
    _aygun(sistem, taklit)
    _olay(sistem, "whatsapp.phone_number.created", {"phone_number_id": AYGUN_NUMARA,
                                                     "customer": {"id": "mus-aygun", "external_id": "aygun-gida"}})
    t, a = _giris(sistem, "orkeflow-test"), _giris(sistem, "aygun-gida")
    _veri_ekle(t, "T")
    _veri_ekle(a, "AY")
    sistem.kayit.giden.clear()
    _kapso(sistem, AYGUN_NUMARA, "merhaba", "wamid.ay1")
    assert _cevaplar(sistem, "aygun-gida") == 1 and _cevaplar(sistem, "orkeflow-test") == 0
    _kapso(sistem, "597907523413541", "merhaba", "wamid.t1")
    assert _cevaplar(sistem, "orkeflow-test") == 1
    # her firma yalnız kendi bayisini ve WhatsApp bilgisini görür
    assert [b["bayi_adi"] for b in a.get("/panel/bayiler").json()["bayiler"]] == ["AY Bayisi"]
    assert [b["bayi_adi"] for b in t.get("/panel/bayiler").json()["bayiler"]] == ["T Bayisi"]
    assert a.get("/panel/whatsapp").json()["numara"] == "+90 532 000 00 04"
    assert t.get("/panel/whatsapp").json()["test_firmasi"] is True


# ------------------------------------------------------------------ dönüş adresi ve kontrol
def test_donus_adresindeki_numara_yalniz_musterinin_numaralari_arasindan_secer(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "c-gida", "patron@c.test")
    sistem.main.kok_depo.firma_guncelle("c-gida", kapso_musteri_id="mus-c-gida")
    taklit.numaralar = [{"customer_id": "mus-c-gida", "phone_number_id": "3330003"},
                        {"customer_id": "mus-c-gida", "phone_number_id": "3330004", "business_account_id": "w4"}]
    c = _giris(sistem, "c-gida")
    # müşteriye ait olmayan numara ipucu olarak verilirse hiçbir şey yazılmaz
    assert c.post("/panel/whatsapp/kontrol", json={"phone_number_id": A_NUMARA}).json()["durum"] == "coklu"
    assert c.post("/panel/whatsapp/kontrol", json={"phone_number_id": "abc"}).json()["durum"] == "coklu"
    assert sistem.main.kok_depo.firma_al("c-gida")["kapso_numara_id"] is None
    v = c.post("/panel/whatsapp/kontrol", json={"phone_number_id": "3330004"}).json()
    assert v["durum"] == "baglandi" and _bagli(sistem, "c-gida") == ("3330004", "w4", "dedicated", "bagli")


def test_baglanti_sayfalari(sistem):
    c = TestClient(sistem.main.app, base_url="https://test")
    r = c.get("/baglandi?phone_number_id=3330004&business_account_id=w4")
    assert r.status_code == 200 and "phone_number_id" in r.text and "/panel/whatsapp/kontrol" in r.text
    r = c.get("/baglanamadi?error_code=facebook_auth_failed")
    assert "Facebook girişi tamamlanamadı" in r.text and "tekrar deneyebilirsiniz" in r.text
    r = c.get("/baglanamadi?error_code=<script>alert(1)</script>")
    assert "<script>alert" not in r.text and r.status_code == 200
    assert any(r["girdi"] and "facebook_auth_failed" in r["girdi"] for r in _loglar(sistem, "baglanamadi"))


# ------------------------------------------------------------------ yöneticinin elle bağlaması
def test_yonetici_elle_baglamada_kapso_denetimi(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "c-gida", "patron@c.test")
    sistem.main.kok_depo.firma_guncelle("c-gida", kapso_musteri_id="mus-c-gida")
    taklit.numaralar = [{"customer_id": "mus-baska", "phone_number_id": "5550005"},
                        {"customer_id": None, "phone_number_id": "5550006", "display_phone_number": "+90 555 000 00 06",
                         "business_account_id": "w6"}]
    y = sistem.yon
    assert y.post("/yonetim/firmalar/c-gida/numara", json={"kapso_numara_id": "9999999"}).status_code == 422  # Kapso'da yok
    assert y.post("/yonetim/firmalar/c-gida/numara", json={"kapso_numara_id": "5550005"}).status_code == 422  # başka müşterinin
    taklit.webhook_hatasi = True
    assert y.post("/yonetim/firmalar/c-gida/numara", json={"kapso_numara_id": "5550006"}).status_code == 502
    assert sistem.main.kok_depo.firma_al("c-gida")["kapso_numara_id"] is None
    taklit.webhook_hatasi = False
    r = y.post("/yonetim/firmalar/c-gida/numara", json={"kapso_numara_id": "5550006"})
    assert r.status_code == 200 and r.json()["whatsapp"]["waba"] == "w6" and r.json()["whatsapp"]["numara"] == "+90 555 000 00 06"
    assert taklit.webhooklar == [("5550006", "https://test/webhook/kapso", SIR)]
    # kaldırınca bağlantı bilgisi de temizlenir
    assert y.post("/yonetim/firmalar/c-gida/numara", json={"kapso_numara_id": ""}).status_code == 200
    assert _bagli(sistem, "c-gida") == (None, None, None, None)


def test_cift_musteri_kaydinda_link_uretilmez(sistem, monkeypatch):
    def cift(*a, **k):
        raise kapso.CiftMusteri("Kapso'da External ID 'c-gida' ile 2 müşteri kaydı var.")
    monkeypatch.setattr(kapso, "baglanti_linki", cift)
    _firma_ac(sistem, "c-gida", "patron@c.test")
    c = _giris(sistem, "c-gida")
    r = c.post("/panel/whatsapp/baglanti-linki")
    assert r.status_code == 409 and "ekibimiz" in r.json()["hata"]
    r = sistem.yon.post("/yonetim/firmalar/c-gida/baglanti-linki")
    assert r.status_code == 409 and "2 müşteri" in r.json()["hata"]
    assert sistem.main.kok_depo.firma_al("c-gida")["kapso_musteri_id"] is None


# ------------------------------------------------------------------ kapso.py (taklit HTTP)
class SahteKapso:
    def __init__(self, monkeypatch, cevaplar):
        self.istekler, self.cevaplar = [], cevaplar
        monkeypatch.setattr(kapso, "_istek", self)

    def __call__(self, yontem, yol, anahtar, **kw):
        self.istekler.append((yontem, yol, kw.get("params"), kw.get("json")))
        c = self.cevaplar(yontem, yol, kw)
        if isinstance(c, Exception):
            raise c
        return c


def test_musteri_bul_kurallari(monkeypatch):
    k = SahteKapso(monkeypatch, lambda y, yol, kw: {"data": {"id": "m1", "external_customer_id": "aygun-gida"}})
    assert kapso.musteri_bul("k", "aygun-gida", "m1") == "m1"
    assert k.istekler == [("GET", "/customers/m1", None, None)]  # kayıtlı müşteri yeniden aranmaz
    with pytest.raises(kapso.KapsoHatasi):
        kapso.musteri_bul("k", "baska-firma", "m1")  # External ID tutmuyor: kullanılmaz
    # kayıtlı müşteri Kapso'da silinmiş: External ID ile aranır
    SahteKapso(monkeypatch, lambda y, yol, kw: kapso.KapsoHatasi("Kapso 404", 404) if yol == "/customers/m1" else {"data": []})
    assert kapso.musteri_bul("k", "aygun-gida", "m1") is None
    SahteKapso(monkeypatch, lambda y, yol, kw: {"data": [{"id": "a", "external_customer_id": "aygun-gida"},
                                                        {"id": "b", "external_customer_id": "aygun-gida"},
                                                        {"id": "c", "external_customer_id": "aygun"}]})
    with pytest.raises(kapso.CiftMusteri):
        kapso.musteri_bul("k", "aygun-gida")
    SahteKapso(monkeypatch, lambda y, yol, kw: kapso.KapsoHatasi("Kapso 500", 500))
    with pytest.raises(kapso.KapsoHatasi):
        kapso.musteri_bul("k", "aygun-gida", "m1")


def test_baglanti_linki_yeni_musteri_iki_tur_ve_yeniden_baglama(monkeypatch):
    def cevap(y, yol, kw):
        if y == "GET":
            return {"data": []}
        if yol == "/customers":
            return {"data": {"id": "yeni"}}
        return {"data": {"url": "https://kapso/kur", "expires_at": "2026-12-17"}}
    k = SahteKapso(monkeypatch, cevap)
    assert kapso.baglanti_linki("k", "Aygun Gıda", "aygun-gida", "https://p", yeniden_numara="+905320000004") == \
        {"musteri_id": "yeni", "url": "https://kapso/kur", "son": "2026-12-17"}
    assert k.istekler[0] == ("GET", "/customers", {"external_customer_id": "aygun-gida", "per_page": 100}, None)
    assert k.istekler[1][3] == {"customer": {"name": "Aygun Gıda", "external_customer_id": "aygun-gida"}}
    link = k.istekler[2][3]["setup_link"]
    assert k.istekler[2][1] == "/customers/yeni/setup_links"
    assert link["allowed_connection_types"] == ["coexistence", "dedicated"]
    assert link["success_redirect_url"] == "https://p/baglandi" and link["reconnect_phone_number"] == "+905320000004"


def test_proje_webhook_bir_kez_kurulur(monkeypatch):
    adres = "https://p/webhook/kapso/proje"
    var = []

    def cevap(y, yol, kw):
        if y == "GET":
            return {"data": [{"id": "n", "url": adres, "phone_number_id": "1"}] + var}  # numara webhook'u sayılmaz
        var.append({"id": "pw", "url": adres, "phone_number_id": None})
        return {"data": {"id": "pw"}}
    k = SahteKapso(monkeypatch, cevap)
    assert kapso.proje_webhook_kur("k", adres, "sir") == {"id": "pw", "yeni": True}
    assert k.istekler[1][:2] == ("POST", "/whatsapp/webhooks")
    assert k.istekler[1][3] == {"whatsapp_webhook": {"url": adres, "secret_key": "sir", "kind": "kapso",
                                                     "events": kapso.NUMARA_OLAYLARI, "active": True}}
    assert kapso.proje_webhook_kur("k", adres, "sir") == {"id": "pw", "yeni": False} and len(k.istekler) == 3
    with pytest.raises(kapso.KapsoHatasi):
        kapso.proje_webhook_kur("k", adres, "")


def test_numara_ozeti():
    assert kapso.numara_ozeti({"kind": "sandbox", "business_account_id": 21})["tur"] == "sandbox"
    o = kapso.numara_ozeti({"is_coexistence": True, "business_account_id": "w", "display_phone_number": "+90 1"})
    assert o == {"waba": "w", "tur": "coexistence", "numara": "+90 1"}
    assert kapso.numara_ozeti({})["tur"] == "dedicated" and kapso.numara_ozeti({})["waba"] is None


def test_yonetici_kapso_haberlerini_acar(sistem, monkeypatch):
    kurulan = []
    monkeypatch.setattr(kapso, "proje_webhook_kur", lambda anahtar, adres, gizli: kurulan.append((adres, gizli)) or {"id": "pw", "yeni": True})
    r = sistem.yon.post("/yonetim/kapso/olay-bildirimi")
    assert r.status_code == 200 and r.json()["adres"] == "https://test/webhook/kapso/proje"
    assert kurulan == [("https://test/webhook/kapso/proje", SIR)]
    musteri = _giris(sistem, "a-gida")
    assert musteri.post("/yonetim/kapso/olay-bildirimi").status_code == 403 and len(kurulan) == 1
