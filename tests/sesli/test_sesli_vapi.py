"""Vapi ucunun veritabanisiz denemesi: firma ve isleyiciler sahte."""
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.sesli import telefon as main

uygulama = FastAPI()
uygulama.include_router(main.yonlendirici)


def _hazirla(monkeypatch, numara_bayileri=()):
    """numara_bayileri: arayan numaranin eslestigi aktif bayiler (sahte)."""
    gorulen = {}
    uygulama.dependency_overrides[main.firma] = lambda: {"id": 1, "kisa_ad": "x"}

    def sahte_numara(f, arayan):
        gorulen["numara"] = arayan
        return [dict(b) for b in numara_bayileri]

    def sahte_bayi(g, f):
        gorulen["bayi"] = g.model_dump()
        return {"bulundu": True, "kaynak": "ad", "bayiler": [
            {"kod": "B002", "ad": "Baska Market", "yetkili": "Ali Veli", "bolge": "Merkez", "skor": 0.95}]}

    def sahte_gecen(g, f):
        gorulen["gecen"] = g.model_dump()
        return {"bulundu": True, "kalemler": []}

    def sahte_urun(g, f):
        gorulen["urun"] = g.model_dump()
        return {"eslesme": "kesin", "adaylar": []}

    def sahte_kaydet(g, arka, f, numara_dogrulandi=True):
        gorulen["kaydet"] = g.model_dump() | {"numara_dogrulandi": numara_dogrulandi}
        return {"kaydedildi": True}

    monkeypatch.setattr(main, "_numara_bayileri", sahte_numara)
    monkeypatch.setitem(main._VAPI_ARACLAR, "bayi_bul", (main.BayiBul, sahte_bayi))
    monkeypatch.setitem(main._VAPI_ARACLAR, "gecen_siparis", (main.GecenSiparis, sahte_gecen))
    monkeypatch.setitem(main._VAPI_ARACLAR, "urun_ara", (main.UrunAra, sahte_urun))
    monkeypatch.setitem(main._VAPI_ARACLAR, "siparis_kaydet", (main.SiparisKaydet, sahte_kaydet))
    return gorulen


def _cagir(*araclar):
    """araclar: (ad, arguman) ciftleri. Arayan +905550000001. Arac sonuclarini sirayla doner."""
    govde = {"message": {"type": "tool-calls", "call": {"id": "c1", "customer": {"number": "+905550000001"}},
                         "toolCallList": [{"id": f"t{i}", "function": {"name": ad, "arguments": arg}}
                                          for i, (ad, arg) in enumerate(araclar)]}}
    r = TestClient(uygulama).post("/vapi/x", json=govde)
    uygulama.dependency_overrides.clear()
    return [json.loads(s["result"]) for s in r.json()["results"]]


YILDIZ = {"kod": "B001", "ad": "Yildiz Market", "yetkili": "Ayse", "bolge": "Kuzey"}
SIPARIS = {"bayi_kodu": "B002", "kalemler": [{"urun_kodu": "YAG-001", "miktar": 2}], "bayi_onay_sozu": "evet"}


def test_arac_cagrisi_arayan_ve_cagri_id_eklenir(monkeypatch):
    gorulen = _hazirla(monkeypatch)
    govde = {"message": {"type": "tool-calls", "call": {"id": "c1", "customer": {"number": "+905550000001"}},
                         "toolCallList": [
                             {"id": "t1", "function": {"name": "bayi_bul", "arguments": {}}},
                             {"id": "t2", "function": {"name": "siparis_kaydet", "arguments": json.dumps(
                                 {"bayi_kodu": "B001", "kalemler": [{"urun_kodu": "YAG-001", "miktar": 2}]})}},
                             {"id": "t3", "function": {"name": "siparis_kaydet", "arguments": {"bayi_kodu": "B001"}}},
                             {"id": "t4", "function": {"name": "yok_boyle", "arguments": {}}},
                         ]}}
    r = TestClient(uygulama).post("/vapi/x", json=govde)
    uygulama.dependency_overrides.clear()
    sonuc = {s["toolCallId"]: json.loads(s["result"]) for s in r.json()["results"]}
    assert gorulen["numara"] == "+905550000001"     # kimlik arayan numaradan, sunucuda
    assert gorulen["kaydet"]["cagri_id"] == "c1"
    assert sonuc["t2"] == {"kaydedildi": True}
    assert sonuc["t3"]["hata"] == "eksik ya da hatali bilgi"
    assert "bilinmeyen" in sonuc["t4"]["hata"]


def test_onay_kilidi():
    for evet in ["Evet", "Evet, onaylıyorum.", "Tamam kaydet", "Hı hı", "Evet başka bir şey yok", "Aynen öyle", "Olur"]:
        assert main.onay_var_mi(evet), evet
    for hayir in ["Kolay istiyorum.", "Kola istiyorum", "", "Hayır", "Bekle bir düşüneyim",
                  "Evet ama bir de su ekle", "Vazgeçtim", "Beş koli daha"]:
        assert not main.onay_var_mi(hayir), hayir


def test_onaysiz_siparis_kaydedilmez():
    uygulama.dependency_overrides[main.firma] = lambda: {"id": 1, "kisa_ad": "x"}
    r = TestClient(uygulama).post("/f/x/arac/siparis_kaydet", json={
        "bayi_kodu": "B001", "kalemler": [{"urun_kodu": "YAG-001", "miktar": 2}], "bayi_onay_sozu": "Kolay istiyorum."})
    uygulama.dependency_overrides.clear()
    assert r.json()["kaydedildi"] is False and r.json()["sorunlar"][0]["sorun"] == "onay_yok"


def test_diger_mesajlar_bos_doner(monkeypatch):
    _hazirla(monkeypatch)
    r = TestClient(uygulama).post("/vapi/x", json={"message": {"type": "status-update"}})
    uygulama.dependency_overrides.clear()
    assert r.json() == {}


# --- bayi kimligi arayan numaraya bagli (guvenlik taramasi F-e6ee6b9a27) ---

def test_kayitli_numara_baska_bayi_adina_siparis_veremez(monkeypatch):
    gorulen = _hazirla(monkeypatch, [YILDIZ])
    sonuc = _cagir(("siparis_kaydet", SIPARIS))[0]
    assert sonuc["kaydedildi"] is False and sonuc["sorunlar"][0]["sorun"] == "bayi_numarasi_eslesmiyor"
    assert "kaydet" not in gorulen


def test_kayitli_numara_kendi_bayisi_adina_dogrulanmis_kaydeder(monkeypatch):
    gorulen = _hazirla(monkeypatch, [YILDIZ])
    assert _cagir(("siparis_kaydet", SIPARIS | {"bayi_kodu": "b001"}))[0] == {"kaydedildi": True}
    assert gorulen["kaydet"]["numara_dogrulandi"] is True


def test_kayitli_numara_bayi_bul_yalniz_kendi_bayisini_doner(monkeypatch):
    gorulen = _hazirla(monkeypatch, [YILDIZ])
    sonuc = _cagir(("bayi_bul", {"ad_veya_kod": "Baska Market"}))[0]
    assert [b["kod"] for b in sonuc["bayiler"]] == ["B001"] and "bayi" not in gorulen


def test_kayitli_numara_baska_bayinin_gecmis_siparisini_okuyamaz(monkeypatch):
    gorulen = _hazirla(monkeypatch, [YILDIZ])
    assert _cagir(("gecen_siparis", {"bayi_kodu": "B002"}))[0] == {"bulundu": False, "neden": "bayi_numarasi_eslesmiyor"}
    assert "gecen" not in gorulen


def test_bilinmeyen_numaraya_gecmis_siparis_okunmaz(monkeypatch):
    gorulen = _hazirla(monkeypatch)
    assert _cagir(("gecen_siparis", {"bayi_kodu": "B002"}))[0] == {"bulundu": False, "neden": "numara_dogrulanmadi"}
    assert "gecen" not in gorulen


def test_bilinmeyen_numaraya_bayinin_iletisim_bilgisi_okunmaz(monkeypatch):
    _hazirla(monkeypatch)
    sonuc = _cagir(("bayi_bul", {"ad_veya_kod": "Baska Market"}))[0]
    assert sonuc["bayiler"] == [{"kod": "B002", "ad": "Baska Market"}] and sonuc["dogrulanmadi"] is True


def test_bilinmeyen_numaranin_urun_aramasi_bayi_aliskanligi_getirmez(monkeypatch):
    gorulen = _hazirla(monkeypatch)
    _cagir(("urun_ara", {"sorgu": "besli yag", "bayi_kodu": "B002"}))
    assert gorulen["urun"]["bayi_kodu"] is None


def test_bilinmeyen_numaradan_siparis_dogrulanmamis_kaydedilir(monkeypatch):
    gorulen = _hazirla(monkeypatch)
    _cagir(("siparis_kaydet", SIPARIS))
    assert gorulen["kaydet"]["numara_dogrulandi"] is False


def test_dogrulanmamis_siparis_urun_adi_ogretmez(monkeypatch):
    """Gercek kayit isleyicisi: dogrulanmamis sipariste ogrenme calismaz, cevap ajana bunu soyler."""
    from contextlib import contextmanager
    kayit, ogrenilen = {}, []

    @contextmanager
    def bos():
        yield object()

    def sahte_kaydet(c, firma_id, bayi_kodu, kalemler, notu, cagri_id, numara_dogrulandi=True):
        kayit["dogrulandi"] = numara_dogrulandi
        return {"siparis_no": "TZ-1", "bayi": {"id": 3}, "kalemler": [], "toplam": 0}

    monkeypatch.setattr(main, "baglanti", bos)
    monkeypatch.setattr(main.siparis, "kaydet", sahte_kaydet)
    monkeypatch.setattr(main, "siparisten_ogren", lambda *a: ogrenilen.append(a))
    monkeypatch.setattr(main, "_numara_bayileri", lambda f, arayan: [])
    uygulama.dependency_overrides[main.firma] = lambda: {"id": 1, "kisa_ad": "x"}
    kalem = {"urun_kodu": "YAG-001", "miktar": 2, "bayinin_soyledigi": "besli yag"}
    sonuc = _cagir(("siparis_kaydet", SIPARIS | {"kalemler": [kalem]}))[0]
    assert kayit["dogrulandi"] is False and ogrenilen == [] and sonuc["numara_dogrulanmadi"] is True


def test_ayni_urunun_iki_adi_tek_ad_ogretir(monkeypatch):
    """Siparis ayni urunu tek satira indirir ve ilk sozu saklar; ogrenme de yalniz o sozu ogrenir
    (iptalde geri alinan ile ogrenilen ayni olsun)."""
    from contextlib import contextmanager
    ogrenilen = []

    @contextmanager
    def bos():
        yield object()

    monkeypatch.setattr(main, "baglanti", bos)
    monkeypatch.setattr(main.siparis, "kaydet", lambda *a, **k: {"siparis_no": "TZ-1", "bayi": {"id": 3},
                                                               "kalemler": [], "toplam": 0})
    monkeypatch.setattr(main, "siparisten_ogren", lambda f, bayi_id, eslesme: ogrenilen.append(eslesme))
    monkeypatch.setattr(main, "_numara_bayileri", lambda f, arayan: [YILDIZ])
    uygulama.dependency_overrides[main.firma] = lambda: {"id": 1, "kisa_ad": "x"}
    kalemler = [{"urun_kodu": "YAG-001", "miktar": 1, "bayinin_soyledigi": "besli yag"},
                {"urun_kodu": "yag-001", "miktar": 1, "bayinin_soyledigi": "yag"}]
    _cagir(("siparis_kaydet", SIPARIS | {"bayi_kodu": "B001", "kalemler": kalemler}))
    assert ogrenilen == [[("besli yag", "YAG-001")]]
