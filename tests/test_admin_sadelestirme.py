"""Süper admin sadeleştirme: firma silme, WhatsApp bağlantı yönetimi penceresi, yöneticinin link ucu, sade düğmeler.

Kapso'ya gerçek istek atılmaz. Silme yalnız SQLite test veritabanında yapılır.
"""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app import kapso
from app.depo import VERI_TABLOLARI
from tests.test_cok_firma import A_NUMARA, SIR, _giris, _kapso, _veri_ekle, sistem  # noqa: F401
from tests.test_super_admin import KapsoTaklit, _cevaplar, _firma_ac, _loglar


def _sayim(s, fid):
    return s.main.kok_depo.firma_sayimlari(fid)


def _hazirla(s, fid="a-gida", numara=A_NUMARA):
    c = _giris(s, fid)
    _veri_ekle(c, fid[0].upper())
    _kapso(s, numara, "merhaba", f"wamid.{fid}")
    return c


# ------------------------------------------------------------------ firma silme
def test_firma_silme_adimlari_ve_yalniz_o_firma_silinir(sistem):
    yon = sistem.yon
    c = _hazirla(sistem, "a-gida")
    _hazirla(sistem, "b-gida", "2220002")
    b_once = _sayim(sistem, "b-gida")
    assert c.post("/yonetim/firmalar/a-gida/sil", json={"onay_adi": "A Gıda", "onay": "KALICI"}).status_code == 403
    assert c.get("/yonetim/firmalar/a-gida/disa-aktar").status_code == 403

    o = yon.get("/yonetim/firmalar/a-gida/silme-onizleme").json()
    assert o["ad"] == "A Gıda" and o["sayimlar"]["urunler"] == 1 and o["sayimlar"]["kullanicilar"] == 1
    assert "Önce firmayı durdurun." in o["engeller"] and o["disa_aktarildi"] is False
    assert o["kapso"]["numara_id"] == A_NUMARA

    tam = {"onay_adi": "A Gıda", "onay": "KALICI"}
    assert yon.post("/yonetim/firmalar/a-gida/sil", json=tam).status_code == 409  # aktif firma silinmez
    yon.post("/yonetim/firmalar/a-gida/durum", json={"durum": "durduruldu"})
    r = yon.post("/yonetim/firmalar/a-gida/sil", json=tam)
    assert r.status_code == 409 and "indirin" in r.json()["hata"]  # önce dışa aktarma

    d = yon.get("/yonetim/firmalar/a-gida/disa-aktar")
    assert d.status_code == 200 and "attachment" in d.headers["content-disposition"]
    veri = d.json()
    assert veri["firma"]["id"] == "a-gida" and len(veri["tablolar"]["urunler"]) == 1 and len(veri["kullanicilar"]) == 1
    assert "sifre_ozeti" not in d.text and "kurtarma_kodlari" not in d.text
    assert yon.get("/yonetim/firmalar/a-gida/silme-onizleme").json()["disa_aktarildi"] is True

    assert yon.post("/yonetim/firmalar/a-gida/sil", json={"onay_adi": "a gıda", "onay": "KALICI"}).status_code == 422
    assert yon.post("/yonetim/firmalar/a-gida/sil", json={"onay_adi": "A Gıda"}).status_code == 422
    assert sistem.main.kok_depo.firma_al("a-gida") is not None

    r = yon.post("/yonetim/firmalar/a-gida/sil", json=tam)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["silindi"] is True and v["sayimlar"]["urunler"] == 1 and v["kapso"]["numara_id"] == A_NUMARA
    assert sistem.main.kok_depo.firma_al("a-gida") is None
    assert all(n == 0 for n in _sayim(sistem, "a-gida").values())
    assert _sayim(sistem, "b-gida") == b_once  # diğer firmanın hiçbir satırı değişmedi
    assert sistem.main.kok_depo.silinmis_mi("a-gida")
    log = [r for r in _loglar(sistem, "firma_silindi") if "a-gida" in r["girdi"]]
    assert len(log) == 1 and "905301110001" not in (log[0]["girdi"] + log[0]["cikti"])  # denetimde bayi verisi yok
    assert "a-gida" not in [f["id"] for f in yon.get("/yonetim/firmalar").json()["firmalar"]]

    # kullanıcının oturumu düşer, kısa ad yeniden açılamaz, numaraya gelen mesaja cevap gitmez
    assert c.get("/panel/veri").status_code == 401
    r = yon.post("/yonetim/firmalar", json={"id": "a-gida", "ad": "Yeni A", "eposta": "yeni@a.test"})
    assert r.status_code == 422 and "silinmiş" in r.json()["hatalar"]["id"]
    sistem.kayit.giden.clear()
    _kapso(sistem, A_NUMARA, "merhaba", "wamid.silindi")
    assert sistem.kayit.giden == [] and any(A_NUMARA in (r["girdi"] or "") for r in _loglar(sistem, "bilinmeyen_numara"))
    # B çalışmaya devam eder
    _kapso(sistem, "2220002", "merhaba", "wamid.b-sonra")
    assert _cevaplar(sistem, "b-gida") >= 1


def test_test_firmasi_hicbir_kosulda_silinmez(sistem, monkeypatch):
    KapsoTaklit(monkeypatch)
    _firma_ac(sistem, "orkeflow-test", "test@orkeflow.test")
    yon = sistem.yon
    yon.post("/yonetim/firmalar/orkeflow-test/durum", json={"durum": "durduruldu"})
    yon.get("/yonetim/firmalar/orkeflow-test/disa-aktar")
    r = yon.post("/yonetim/firmalar/orkeflow-test/sil", json={"onay_adi": "ORKEFLOW-TEST", "onay": "KALICI"})
    assert r.status_code == 409 and "Test firması" in r.json()["hata"]
    # sunucu kontrolü atlansa bile veritabanı reddeder
    try:
        sistem.main.kok_depo.firma_sil("orkeflow-test", "deneme")
        assert False, "silinmemeliydi"
    except Exception:
        pass
    assert sistem.main.kok_depo.firma_al("orkeflow-test") is not None
    assert _sayim(sistem, "orkeflow-test")["mesaj_metinleri"] > 0


def test_veritabani_aktif_firmanin_silinmesini_reddeder(sistem):
    try:
        sistem.main.kok_depo._calistir("DELETE FROM firmalar WHERE id = 'b-gida'")
        assert False, "silinmemeliydi"
    except Exception:
        pass
    assert sistem.main.kok_depo.firma_al("b-gida") is not None


def test_yarida_kalan_silme_hicbir_seyi_silmez(sistem):
    yon = sistem.yon
    _hazirla(sistem, "b-gida", "2220002")
    once = _sayim(sistem, "b-gida")
    yon.post("/yonetim/firmalar/b-gida/durum", json={"durum": "durduruldu"})
    yon.get("/yonetim/firmalar/b-gida/disa-aktar")
    # mezar kaydı yazılırken çakışma: silmeler yapılmış olsa bile işlem geri alınmalı
    sistem.main.kok_depo._calistir("INSERT INTO silinen_firmalar (id, ad, silindi) VALUES ('b-gida', 'x', 'x')")
    r = yon.post("/yonetim/firmalar/b-gida/sil", json={"onay_adi": "B Gıda", "onay": "KALICI"})
    assert r.status_code == 500 and "Hiçbir veri silinmedi" in r.json()["hata"]
    assert sistem.main.kok_depo.firma_al("b-gida") is not None
    sonra = _sayim(sistem, "b-gida")
    assert {t: sonra[t] for t in once if t != "islem_log"} == {t: once[t] for t in once if t != "islem_log"}
    assert sonra["islem_log"] >= once["islem_log"]
    assert set(VERI_TABLOLARI) <= set(once)


# ------------------------------------------------------------------ WhatsApp Bağlantısını Yönet
def test_whatsapp_yonetim_penceresi_gizli_bilgi_dondurmez(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    monkeypatch.setattr(kapso, "musteri_denetle", lambda anahtar, kisa, mid: {
        "kayit_var": True, "external_id": kisa, "external_tutuyor": True, "ayni_external": 1})
    monkeypatch.setattr(kapso, "numara_webhook_var", lambda anahtar, pid, adres: adres == "https://test/webhook/kapso")
    sistem.main.kok_depo.firma_guncelle("a-gida", kapso_musteri_id="mus-a-gida", kapso_waba_id="999", baglanti_turu="dedicated")
    taklit.numaralar = [{"customer_id": "mus-a-gida", "phone_number_id": A_NUMARA, "display_phone_number": "+90 530 000 00 01",
                         "business_account_id": "999"}]
    sistem.main.kok_depo.log("numara_esle", {"firma": "a-gida", "kim": "x"}, {"numara_id": A_NUMARA})
    sistem.main.kok_depo.log("numara_esle", {"firma": "a-gida-2", "kim": "x"}, {"numara_id": "1"})  # benzer adlı başka firma
    r = sistem.yon.get("/yonetim/firmalar/a-gida/whatsapp")
    assert r.status_code == 200
    v = r.json()
    assert v["durum"] == "bagli" and v["sorunlar"] == [] and v["kapso"]["webhook_var"] is True
    assert v["kapso_musteri_id"] == "mus-a-gida" and v["kapso_numara_id"] == A_NUMARA and v["waba"] == "999"
    assert [n["phone_number_id"] for n in v["kapso"]["numaralar"]] == [A_NUMARA]
    assert [o["adim"] for o in v["olaylar"]] == ["numara_esle", "firma_numara"]  # a-gida-2'nin kaydı karışmaz
    assert "kapso-anahtar" not in r.text and SIR not in r.text
    assert _giris(sistem, "a-gida").get("/yonetim/firmalar/a-gida/whatsapp").status_code == 403


def test_whatsapp_yonetim_uyusmazliklari_gosterir(sistem, monkeypatch):
    KapsoTaklit(monkeypatch)
    monkeypatch.setattr(kapso, "musteri_denetle", lambda anahtar, kisa, mid: {
        "kayit_var": True, "external_id": "baska", "external_tutuyor": False, "ayni_external": 2})
    monkeypatch.setattr(kapso, "numara_webhook_var", lambda anahtar, pid, adres: False)
    sistem.main.kok_depo.firma_guncelle("a-gida", kapso_musteri_id="mus-a-gida")
    v = sistem.yon.get("/yonetim/firmalar/a-gida/whatsapp").json()
    metin = " ".join(v["sorunlar"])
    assert "External ID" in metin and "2 müşteri kaydı" in metin and "mesaj adresi" in metin and "müşteri kaydında görünmüyor" in metin

    def kopuk(*a, **k):
        raise kapso.KapsoHatasi("Kapso 500")
    monkeypatch.setattr(kapso, "musteri_denetle", kopuk)
    v = sistem.yon.get("/yonetim/firmalar/a-gida/whatsapp").json()
    assert "ulaşılamadı" in v["kapso"]["hata"] and v["kapso_numara_id"] == A_NUMARA  # kayıtlarımız yine görünür


def test_yonetici_linki_bagli_firmada_acilmaz_koparsa_yeniden_baglar(sistem, monkeypatch):
    taklit = KapsoTaklit(monkeypatch)
    r = sistem.yon.post("/yonetim/firmalar/a-gida/baglanti-linki")
    assert r.status_code == 409 and taklit.linkler == []
    sistem.main.kok_depo.firma_guncelle("a-gida", baglanti_durumu="koptu", whatsapp_numara="+90 530 000 00 01")
    r = sistem.yon.post("/yonetim/firmalar/a-gida/baglanti-linki")
    assert r.status_code == 200 and taklit.yeniden == ["+905300000001"]
    _firma_ac(sistem, "c-gida", "patron@c.test")
    assert sistem.yon.post("/yonetim/firmalar/c-gida/baglanti-linki").status_code == 200 and taklit.yeniden[-1] is None


# ------------------------------------------------------------------ sade düğmeler
def test_admin_ekraninda_kaldirilan_dugmeler_yok(sistem):
    kok = Path(__file__).resolve().parent.parent / "app" / "varlik" / "yonetim"
    assert "/yonetim/uygulama.js" in sistem.yon.get("/admin").text
    sayfa = "\n".join(p.read_text(encoding="utf-8") for p in kok.glob("*.js"))
    for yok in ("Aboneliği başlat", "Süresiz yap", "Numarayı elle bağla", "Numarayı otomatik eşle",
                "+14 gün", "WhatsApp bağlantı linki", "WhatsApp Bağlantısını Yönet", "WhatsApp'a geç"):
        assert yok not in sayfa, yok
    for var in ("Yeni Firma", "14 günlük denemeyi başlat", "Kullanıcı ekle", "Firmayı durdur", "Geçici şifre", "Girişi kapat", "Firmayı sil"):
        assert var in sayfa, var
    assert json.loads(json.dumps(sistem.yon.get("/yonetim/firmalar").json()))["firmalar"]
    assert TestClient(sistem.main.app, base_url="https://test").get("/yonetim/firmalar/a-gida/whatsapp").status_code == 401
