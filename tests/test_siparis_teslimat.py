"""Siparişten teslimata uçtan uca (2026-12-24 isteğindeki 20 senaryo). Telegram sahtedir, kimseye mesaj gitmez."""
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.test_telegram import (BAYI, RAPOR, _bagla, _dugme, _dugmeler, _kisi, _metin, _siparis_ver, _son_ekran, _uid, _veri,  # noqa: F401
                                 _yolla, sistem)

BAYI2, PERSONEL = "905301110002", "905301110009"


@pytest.fixture
def s(sistem):
    _bagla(sistem)
    sistem.depo.bayi_kaydet({"telefon": BAYI2, "bayi_adi": "Komşu Market", "iskonto_orani": 0, "aktif": True})
    _kisi(sistem, 77, "+" + BAYI)
    _kisi(sistem, 88, "+" + RAPOR)
    _kisi(sistem, 79, "+" + BAYI2)
    return sistem


def _sip(s, no):
    return s.depo.siparis_al(no)


def _stok(s, kod="YAG5"):
    return s.depo.urun_al(kod)["stok"]


def _giden(s, sohbet, n=None):
    m = [g for g in s.tg.mesajlar() if g["chat_id"] == str(sohbet)]
    return m if n is None else m[n]


def _verileri(m):
    return {b.get("callback_data") for b in _dugmeler(m)}


def _bas(s, kisi, on_ek):
    """Son ekranda ön ekle başlayan düğmeye basar (gerçek kullanıcı gibi: yalnız görünen düğme)."""
    _dugme(s, kisi, _veri(_son_ekran(s), on_ek))
    return _son_ekran(s)


def _onayla(s, no):
    _dugme(s, 88, f"p:o:{no}:{_sip(s, no)['surum']}")


def _yola(s, no):
    _dugme(s, 88, f"p:ye:{no}:{_sip(s, no)['surum']}")


def _olustur(s, miktar=5):
    return _siparis_ver(s, miktar)["siparis_no"]


# ---------------------------------------------------------------- menüler ve roller
def test_bayi_menusu(s):
    _metin(s, 77, "/start")
    e = _giden(s, 77, -1)
    assert e["text"] == ("🏪 Güneş Gıda\n\nHoş geldiniz, Yıldız Market.\n\nSiparişlerinizi aşağıdaki düğmelerden oluşturabilir veya doğrudan "
                         "mesaj yazarak iletebilirsiniz.")
    assert [[b["text"] for b in x] for x in e["reply_markup"]["inline_keyboard"]] == [
        ["🛒 Sipariş Ver", "🧺 Sepetim"], ["📦 Siparişlerim", "🚚 Teslimat Takibi"], ["🔄 Tekrar Sipariş", "💬 Destek"]]


def test_toptanci_menusu_gercek_sayilarla(s):
    _olustur(s)
    _metin(s, 88, "/start")
    e = _giden(s, 88, -1)
    assert e["text"].startswith("🏪 Güneş Gıda – Sipariş Yönetimi") and "Bugünkü siparişler: 1" in e["text"] and "Onay bekleyen: 1" in e["text"]
    yazilar = [b["text"] for b in _dugmeler(e)]
    for ad in ("📥 Yeni Siparişler", "⏳ Onay Bekleyenler (1)", "📦 Hazırlananlar", "🚚 Yoldakiler", "✅ Teslim Edilenler", "📊 Gün Sonu Raporu",
               "🖥 Yönetim Paneli", "🔔 Talepler"):
        assert ad in yazilar
    for veri in ("p:l:y:0", "p:l:o:0", "p:l:h:0", "p:l:v:0", "p:l:t:0", "p:tl:0", "p:rapor"):
        _dugme(s, 88, veri)
        assert "p:ana" in _verileri(_son_ekran(s)), veri


def test_bayi_yonetici_dugmelerini_ne_gorur_ne_kullanir(s):
    no = _olustur(s)
    assert not any("p:" in str(x) for m in _giden(s, 77) for x in _verileri(m))
    once = len(s.tg.cagrilar)
    for veri in (f"p:o:{no}", f"p:o:{no}:1", f"p:ye:{no}:1", f"p:is:{no}:1:0", "p:ana", "p:l:o:0", "p:rapor", f"p:d:{no}"):
        _dugme(s, 77, veri)
    assert {y for _, y, _ in s.tg.cagrilar[once:]} == {"answerCallbackQuery"}
    assert _sip(s, no)["durum"] == "kontrol_bekliyor" and _sip(s, no)["surum"] == 1


def test_personel_kendi_izniyle_calisir_hesabi_kapaninca_yetki_biter(s):
    kok = s.main.kok_depo
    kid = kok.kullanici_ekle("gunes", "depo@g.test", "x", "depo")
    kok.personel_telefonu_yaz(kid, "gunes", PERSONEL)
    _kisi(s, 80, "+" + PERSONEL)
    assert "Sipariş Yönetimi" in _giden(s, 80, -1)["text"] and "p:rapor" not in _verileri(_giden(s, 80, -1))
    no = _olustur(s)
    _dugme(s, 80, f"p:o:{no}:1")
    assert _sip(s, no)["durum"] == "kontrol_bekliyor" and "yetkiniz yok" in _son_ekran(s)["text"]
    _onayla(s, no)
    _dugme(s, 80, f"p:d:{no}")
    assert not any(str(v).startswith(("p:i:", "p:o:")) for v in _verileri(_son_ekran(s)))
    _dugme(s, 80, f"p:h:{no}:2")
    assert _sip(s, no)["durum"] == "hazir"
    kok.personel_guncelle(kid, "gunes", "Depocu", "depo", None, False)
    _dugme(s, 80, f"p:ye:{no}:3")
    assert _sip(s, no)["durum"] == "hazir"


def test_ayni_numara_hem_bayi_hem_toptanci(s):
    s.depo.ayar_kaydet({"toptanci_telefon": BAYI})
    s.main.baglamlar.al("gunes").katalog.yenile()
    _metin(s, 77, "/start")
    assert "Sipariş Yönetimi" in _son_ekran(s)["text"] and "m:ana" in _verileri(_son_ekran(s))
    _dugme(s, 77, "m:ana")
    assert "Hoş geldiniz" in _son_ekran(s)["text"] and "p:ana" in _verileri(_son_ekran(s))
    _metin(s, 77, "5 koli spagetti")
    assert _veri(_son_ekran(s), "onay:")
    _dugme(s, 88, "p:ana")   # eski rapor numarasının yetkisi o anda biter
    assert "Hoş geldiniz" in _son_ekran(s)["text"] or "onay:" in str(_son_ekran(s))


# ---------------------------------------------------------------- 1, 2, 3: sipariş ve sepet
def test_01_dugmeyle_siparis_ve_bildirim(s):
    no = _olustur(s)
    son = _giden(s, 77, -1)
    for y in (f"Sipariş No: {no}", "Tarih: ", "Saat: ", "Ayçiçek Yağı 5 L: 5 koli x 100,00 TL = 500,00 TL", "Genel toplam: 500,00 TL", "Durum: Kontrol bekliyor"):
        assert y in son["text"]
    b = _giden(s, 88, -1)
    assert b["text"].startswith(f"📥 Yeni Sipariş #{no}") and all(y in b["text"] for y in ("Bayi: Yıldız Market", "Tarih:", "Saat:", "Ürünler:", "Genel Toplam: 500"))
    assert [x["text"] for x in _dugmeler(b)][:4] == ["✅ Onayla", "❌ Reddet", "✏️ Düzenle", "📋 Detaylar"]


def test_02_yazarak_siparis(s):
    _metin(s, 77, "3 koli spagetti")
    _dugme(s, 77, _veri(_giden(s, 77, -1), "onay:"))
    x = s.depo.siparisler(limit=1)[0]
    assert x["kalemler"][0]["kod"] == "MAK1" and x["toplam"] == 120 and _stok(s, "MAK1") == 97


def test_03_sepet_duzenleme_acik_siparis_duzenlemesine_karismaz(s):
    no = _olustur(s)
    _dugme(s, 77, "m:a:MAK1:4")
    _dugme(s, 77, f"m:eb:{no}")
    _dugme(s, 77, _veri(_son_ekran(s), "m:e:").rsplit(":", 2)[0] + ":s:YAG5:7")
    assert [k["miktar"] for k in s.depo.konusma_al(BAYI)[1]["sepet"]] == [4]   # sepet olduğu gibi
    _dugme(s, 77, "m:s:MAK1:6")
    assert [k["miktar"] for k in s.depo.konusma_al(BAYI)[1]["sepet"]] == [6] and _sip(s, no)["kalemler"][0]["miktar"] == 5


# ---------------------------------------------------------------- 4, 5: düzenleme ve iptal
def _duzenle(s, no, *islemler, kaydet=True):
    _dugme(s, 77, f"m:eb:{no}")
    kid = _veri(_son_ekran(s), "m:e:").split(":")[2]
    for i in islemler:
        _dugme(s, 77, f"m:e:{kid}:{i}")
    if kaydet:
        _dugme(s, 77, f"m:e:{kid}:k")
    return kid


def test_04_siparis_duzenleme_numara_ayni_stok_farkla(s):
    s.depo.bayi_kaydet({"telefon": BAYI, "bayi_adi": "Yıldız Market", "iskonto_orani": 10, "aktif": True})
    s.main.baglamlar.al("gunes").katalog.yenile()
    no = _olustur(s)
    assert _stok(s) == 45
    s.depo.urun_kaydet({"kod": "YAG5", "ad": "Ayçiçek Yağı 5 L", "birim": "koli", "fiyat": 110, "stok": 45, "grup": "Yağ", "aktif": True})
    _duzenle(s, no, "s:YAG5:8", "s:MAK1:2")
    x = _sip(s, no)
    assert {k["kod"]: k["miktar"] for k in x["kalemler"]} == {"YAG5": 8, "MAK1": 2} and x["durum"] == "kontrol_bekliyor"
    assert x["ara_toplam"] == 960 and x["iskonto"] == 96 and x["toplam"] == 864   # güncel fiyat ve iskonto
    assert _stok(s) == 42 and _stok(s, "MAK1") == 98 and len(s.depo.siparisler(limit=10)) == 1
    b = _giden(s, 88, -1)
    assert "Bayi siparişini değiştirdi" in b["text"] and "5 yerine 8 koli" in b["text"] and f"p:o:{no}:2" in _verileri(b)
    assert any(g["islem"] == "siparis_duzelt" and g["rol"] == "bayi" for g in s.depo.denetim_kayitlari("siparis", no))
    _dugme(s, 88, f"p:o:{no}:1")   # toptancı eski bildirimdeki düğmeye bastı: görmediği hali onaylanmaz
    assert _sip(s, no)["durum"] == "kontrol_bekliyor" and "değişti" in _son_ekran(s)["text"]


def test_04b_duzenlemeden_vazgec_urun_cikar_ve_stok_siniri(s):
    no = _olustur(s)
    _duzenle(s, no, "s:YAG5:9", "v", kaydet=False)
    assert _sip(s, no)["surum"] == 1 and _stok(s) == 45
    _duzenle(s, no, "s:YAG5:51", kaydet=False)
    assert "Stok yetersiz" in _son_ekran(s)["text"] and "50 koli" in _son_ekran(s)["text"]
    _duzenle(s, no, "c:YAG5")
    assert "en az bir ürün" in _son_ekran(s)["text"] and _sip(s, no)["surum"] == 1
    _duzenle(s, no, "s:MAK1:1", "c:YAG5")
    assert [k["kod"] for k in _sip(s, no)["kalemler"]] == ["MAK1"] and _stok(s) == 50 and _stok(s, "MAK1") == 99


def test_05_siparis_iptali_onayli_ve_stok_bir_kez_doner(s):
    no = _olustur(s)
    _dugme(s, 77, f"m:od:{no}:a:0")
    e = _bas(s, 77, "m:ip:")
    assert "emin misiniz?" in e["text"] and _sip(s, no)["durum"] == "kontrol_bekliyor" and "Vazgeç" in [b["text"] for b in _dugmeler(e)]
    evet = _veri(e, "m:ie:")
    _dugme(s, 77, evet)
    _dugme(s, 77, evet)
    assert _sip(s, no)["durum"] == "iptal" and _stok(s) == 50
    assert sum("iptal etti" in m["text"] for m in _giden(s, 88)) == 1


# ---------------------------------------------------------------- 6, 7: toptancı kararı
def test_06_toptanci_onayi(s):
    no = _olustur(s)
    _dugme(s, 88, _veri(_giden(s, 88, -1), "p:o:"))
    assert _sip(s, no)["durum"] == "hazirlaniyor"
    assert _giden(s, 77, -1)["text"].startswith("✅ Siparişiniz onaylandı.\nÜrünleriniz hazırlanmaya başlandı.")
    assert {"📦 Sipariş Hazır", "🚚 Yola Çıktı", "❌ İptal Et"} <= {b["text"] for b in _dugmeler(_son_ekran(s) if "Onaylandı" in _son_ekran(s)["text"] else [
        g for _, y, g in s.tg.cagrilar if y == "editMessageText"][-1])}


def test_07_toptanci_reddi(s):
    no = _olustur(s)
    _dugme(s, 88, f"p:r:{no}:1")
    _dugme(s, 88, _veri(_son_ekran(s), "p:s:"))
    assert _sip(s, no)["durum"] == "iptal" and _stok(s) == 50 and "Stokta yok" in _giden(s, 77, -1)["text"]


def test_07b_toptanci_telegramdan_miktar_duzeltir(s):
    no = _olustur(s)
    _dugme(s, 88, f"p:e:{no}")
    kid = _veri(_son_ekran(s), "p:x:").split(":")[2]
    assert f"p:x:{kid}:g" not in _verileri(_son_ekran(s))   # toptancı ürün ekleyemez (paneldeki kural)
    _dugme(s, 88, f"p:x:{kid}:s:MAK1:3")
    _dugme(s, 88, f"p:x:{kid}:s:YAG5:3")
    _dugme(s, 88, f"p:x:{kid}:k")
    assert _sip(s, no)["kalemler"][0]["miktar"] == 3 and _sip(s, no)["kalemler"][0]["personel_duzeltti"] == 5 and _stok(s) == 47
    _onayla(s, no)
    assert "siz 5 koli yazmıştınız" in _giden(s, 77, -1)["text"]


# ---------------------------------------------------------------- 8, 9: talepler
def test_08_duzenleme_talebi_karara_kadar_degismez(s):
    no = _olustur(s)
    _onayla(s, no)
    _duzenle(s, no, "s:YAG5:8")
    x = _sip(s, no)
    assert x["kalemler"][0]["miktar"] == 5 and _stok(s) == 45 and x["surum"] == 2
    t = s.depo.talepler(no)[0]
    b = _giden(s, 88, -1)
    assert t["tur"] == "duzenleme" and "5 yerine 8 koli" in b["text"] and {f"p:to:{t['id']}", f"p:tr:{t['id']}"} <= _verileri(b)
    _dugme(s, 88, f"p:ye:{no}:2")   # bekleyen talep varken yola çıkmaz
    assert _sip(s, no)["durum"] == "hazirlaniyor" and "bekleyen" in _son_ekran(s)["text"]
    _dugme(s, 88, f"p:to:{t['id']}")
    _dugme(s, 88, f"p:to:{t['id']}")
    assert _sip(s, no)["kalemler"][0]["miktar"] == 8 and _stok(s) == 42 and _sip(s, no)["surum"] == 3
    assert "Düzenleme talebiniz onaylandı" in _giden(s, 77, -1)["text"]
    _duzenle(s, no, "s:YAG5:2")
    t = s.depo.talepler(no)[0]
    _dugme(s, 88, f"p:ts:{t['id']}:0")
    assert _sip(s, no)["kalemler"][0]["miktar"] == 8 and _stok(s) == 42 and "kabul edilmedi" in _giden(s, 77, -1)["text"]


def test_09_iptal_talebi(s):
    no = _olustur(s)
    _onayla(s, no)
    _dugme(s, 88, f"p:h:{no}:2")
    _dugme(s, 77, f"m:ip:{no}:3")
    _dugme(s, 77, f"m:ie:{no}:3")
    _dugme(s, 77, f"m:ie:{no}:3")   # ikinci basış ikinci talep açmaz
    assert _sip(s, no)["durum"] == "hazir" and _stok(s) == 45 and len(s.depo.talepler(no)) == 1
    _dugme(s, 88, f"p:to:{s.depo.talepler(no)[0]['id']}")
    assert _sip(s, no)["durum"] == "iptal" and _stok(s) == 50 and "İptal talebiniz onaylandı" in _giden(s, 77, -1)["text"]


# ---------------------------------------------------------------- 10, 11, 12: yolculuk
def test_10_11_12_hazir_yola_cikti_teslim(s):
    no = _olustur(s)
    _onayla(s, no)
    _dugme(s, 88, f"p:h:{no}:2")
    assert _sip(s, no)["durum"] == "hazir" and _sip(s, no)["hazir_tarihi"] and "hazır" in _giden(s, 77, -1)["text"]
    _dugme(s, 77, f"m:te:{no}:3")   # yola çıkmamış sipariş teslim alınamaz
    assert _sip(s, no)["durum"] == "hazir"
    _dugme(s, 88, f"p:y:{no}:3")
    assert _son_ekran(s)["text"].endswith("Bu siparişin sevkiyata çıktığını onaylıyor musunuz?") and _sip(s, no)["durum"] == "hazir"
    _bas(s, 88, "p:ye:")
    x = _sip(s, no)
    assert x["durum"] == "yolda" and x["yola_cikis_tarihi"]
    h = _giden(s, 77, -1)
    assert h["text"].startswith("🚚 Siparişiniz yola çıktı!") and all(y in h["text"] for y in (no, "Firma: Güneş Gıda", "Toplam: 500"))
    assert [b["text"] for b in _dugmeler(h)] == ["✅ Teslim Aldım", "⚠️ Sorun Bildir", "📋 Sipariş Detayı"]
    for veri in (f"m:ie:{no}:4", f"m:eb:{no}"):   # yolda: bayi düzenleme ve iptal kapalı
        _dugme(s, 77, veri)
    assert _sip(s, no)["surum"] == 4 and not s.depo.talepler(no)
    _dugme(s, 77, _veri(h, "m:ta:"))
    e = _son_ekran(s)
    assert "eksiksiz teslim aldığınızı onaylıyor musunuz?" in e["text"] and _sip(s, no)["durum"] == "yolda"
    evet, stok = _veri(e, "m:te:"), _stok(s)
    _dugme(s, 77, evet)
    _dugme(s, 77, evet)
    x = _sip(s, no)
    assert x["durum"] == "teslim" and x["teslim_kaynagi"] == "bayi" and x["teslim_eden"] == "Yıldız Market" and x["teslim_tarihi"]
    assert _stok(s) == stok == 45
    t = [m["text"] for m in _giden(s, 88) if "Teslimat doğrulandı" in m["text"]]
    assert len(t) == 1 and all(y in t[0] for y in ("Bayi: Yıldız Market", no, "Teslim tarihi:", "Teslim saati:"))


def test_elle_teslim_bayi_dogrulamasindan_ayirt_edilir(s):
    no = _olustur(s)
    _onayla(s, no); _yola(s, no)
    _dugme(s, 88, f"p:k:{no}:3")
    _bas(s, 88, "p:ke:")
    x = _sip(s, no)
    assert x["durum"] == "teslim" and x["teslim_kaynagi"] == "telegram" and x["teslim_eden"] != "Yıldız Market"


# ---------------------------------------------------------------- 13: teslimat sorunu
def test_13_eksik_urun_bildirimi_fotograf_cevap_cozum(s):
    no = _olustur(s)
    _onayla(s, no); _yola(s, no)
    _dugme(s, 77, f"m:sb:{no}")
    assert [b["text"] for b in _dugmeler(_son_ekran(s))][:5] == ["Eksik ürün geldi", "Yanlış ürün geldi", "Hasarlı ürün geldi", "Siparişim ulaşmadı", "Diğer"]
    _dugme(s, 77, f"m:ss:{no}:0")
    _metin(s, 77, "2 koli yağ eksik")   # açıklama sipariş sayılmaz
    assert not s.depo.konusma_al(BAYI)[1].get("sepet")
    _yolla(s, {"update_id": next(_uid), "message": {"message_id": 1, "from": {"id": 77}, "chat": {"id": 77, "type": "private"},
                                                    "photo": [{"file_id": "kucuk"}, {"file_id": "BUYUK"}], "caption": "koli açık"}})
    assert not s.depo.talepler(no)   # Gönder'e basılmadan gitmez
    gonder = _veri(_son_ekran(s), "m:sg:")
    _dugme(s, 77, gonder)
    _dugme(s, 77, gonder)
    t = s.depo.talepler(no)
    assert len(t) == 1 and t[0]["foto"] == "BUYUK" and t[0]["aciklama"] == "2 koli yağ eksik\nkoli açık" and _sip(s, no)["durum"] == "yolda"
    b = _giden(s, 88, -1)
    assert no in b["text"] and "Eksik ürün geldi" in b["text"] and "2 koli yağ eksik" in b["text"]
    tid = t[0]["id"]
    _dugme(s, 88, f"p:sf:{tid}")
    assert [g for _, y, g in s.tg.cagrilar if y == "sendPhoto"][-1]["photo"] == "BUYUK"
    _dugme(s, 88, f"p:si:{tid}")
    assert "incelemeye alındı" in _giden(s, 77, -1)["text"]
    _dugme(s, 88, f"p:sc:{tid}")
    _metin(s, 88, "Yarın 2 koli gönderiyoruz")
    _bas(s, 88, "p:sg:")
    assert "Yarın 2 koli gönderiyoruz" in _giden(s, 77, -1)["text"]
    _dugme(s, 88, f"p:sz:{tid}")
    assert s.depo.talep_al(tid)["durum"] == "cozuldu" and "çözüldü" in _giden(s, 77, -1)["text"] and _sip(s, no)["durum"] == "yolda"


def test_diger_sorunda_aciklama_zorunlu_ve_baska_ekrana_gecince_kapanir(s):
    no = _olustur(s)
    _onayla(s, no); _yola(s, no)
    _dugme(s, 77, f"m:ss:{no}:4")
    assert not any(str(v).startswith("m:sg") for v in _verileri(_son_ekran(s)))
    _dugme(s, 77, "m:ana")
    _metin(s, 77, "2 koli spagetti")
    assert _veri(_son_ekran(s), "onay:")   # yazı yeniden sipariş akışında


# ---------------------------------------------------------------- 14: tekrar sipariş
def test_14_tekrar_siparis_guncel_fiyatla_ve_onaysiz_acilmaz(s):
    no = _olustur(s)
    s.depo.urun_kaydet({"kod": "YAG5", "ad": "Ayçiçek Yağı 5 L", "birim": "koli", "fiyat": 120, "stok": 45, "grup": "Yağ", "aktif": True})
    s.main.baglamlar.al("gunes").katalog.yenile()
    _dugme(s, 77, "m:tl:0")
    _bas(s, 77, "m:tk:")
    ozet = _giden(s, 77, -1)
    assert "600" in ozet["text"] and len(s.depo.siparisler(limit=10)) == 1
    _dugme(s, 77, f"m:tk:{no}")   # ikinci basış miktarı katlamaz, sorar
    assert "boşaltılsın mı" in _son_ekran(s)["text"] and s.depo.konusma_al(BAYI)[1]["sepet"][0]["miktar"] == 5
    _dugme(s, 77, _veri(ozet, "onay:"))
    assert sorted(x["toplam"] for x in s.depo.siparisler(limit=10)) == [500, 600]


# ---------------------------------------------------------------- 15: stok
def test_15_stok_yolculuk_boyunca_dogru(s):
    no = _olustur(s)
    assert _stok(s) == 45
    _duzenle(s, no, "s:YAG5:7"); assert _stok(s) == 43
    _onayla(s, no); _dugme(s, 88, f"p:h:{no}:{_sip(s, no)['surum']}"); _yola(s, no); assert _stok(s) == 43
    _dugme(s, 88, f"p:is:{no}:{_sip(s, no)['surum']}:2")   # yoldaki sipariş iptal: yalnız düşülen döner
    assert _sip(s, no)["durum"] == "iptal" and _stok(s) == 50 and "Teslimat yapılamıyor" in _giden(s, 77, -1)["text"]


# ---------------------------------------------------------------- 16: izolasyon
def test_16_baska_bayinin_siparisine_erisemez(s):
    no = _olustur(s)
    _onayla(s, no); _yola(s, no)
    for veri in (f"m:od:{no}:a:0", f"m:eb:{no}", f"m:ip:{no}:3", f"m:ie:{no}:3", f"m:ta:{no}:3", f"m:te:{no}:3", f"m:sb:{no}", f"m:ss:{no}:0", f"m:tk:{no}"):
        _dugme(s, 79, veri)
        assert "Sipariş bulunamadı" in _son_ekran(s)["text"] and "500" not in _son_ekran(s)["text"], veri
    _dugme(s, 79, "m:ol:a:0")
    assert no not in str(_son_ekran(s))
    assert _sip(s, no)["durum"] == "yolda" and not s.depo.talepler(no)


def test_16b_baska_firmanin_verisi_gorunmez(s):
    no = _olustur(s)
    _onayla(s, no)
    s.main.kok_depo.firma_ekle("ay", "Ay Gıda")
    ay = s.main.kok_depo.firma("ay")
    t = s.depo.talep_ekle(_sip(s, no), "iptal")
    assert ay.siparis_al(no) is None and ay.talep_al(t["id"]) is None and ay.acik_talep_sayisi() == 0
    assert ay.talep_guncelle(t["id"], "onaylandi", None) is None and ay.siparis_sayfasi(("hazirlaniyor",), 5) == ([], 0)
    assert s.main.kok_depo.telefondan_personel("ay", PERSONEL) is None


# ---------------------------------------------------------------- 17, 18: çift basış ve panel
def test_17_iki_kez_basis_tek_islem_tek_haber(s):
    no = _olustur(s)
    for _ in range(2):
        _dugme(s, 88, f"p:o:{no}:1")
    for _ in range(2):
        _dugme(s, 88, f"p:ye:{no}:2")
    m = [x["text"] for x in _giden(s, 77)]
    assert sum("Siparişiniz onaylandı" in x for x in m) == 1 and sum("yola çıktı!" in x for x in m) == 1
    assert _sip(s, no)["surum"] == 3
    adimlar = [g["ayrinti"]["yeni"] for g in s.depo.denetim_kayitlari("siparis", no) if g["islem"] == "siparis_durum"]
    assert adimlar == ["hazirlaniyor", "yolda"]


def _panel(s, yol, govde=None):
    s_ = s.main
    from app.main import Erisim
    er = Erisim("musteri", s_.baglamlar.al("gunes"), {"eposta": "patron@g.test", "rol": "firma", "ad": "Patron", "izinler": None, "firma_id": "gunes", "id": 1})
    s_.app.dependency_overrides[s_.panel_yetki] = lambda: er
    try:
        c = TestClient(s_.app, base_url="https://test")
        return c.post(yol, json=govde) if govde is not None else c.get(yol)
    finally:
        s_.app.dependency_overrides.clear()


def test_18_panel_ve_telegram_ayni_kayit(s):
    no = _olustur(s)
    assert _panel(s, f"/panel/siparis/{no}/karar", {"karar": "onay", "surum": 1}).status_code == 200
    _dugme(s, 88, f"p:o:{no}:1")   # panelde onaylandı: Telegram'daki eski düğme ikinci işlem yapmaz
    assert _sip(s, no)["surum"] == 2
    assert _panel(s, f"/panel/siparis/{no}/durum", {"durum": "hazir", "surum": 2}).status_code == 200
    r = _panel(s, f"/panel/siparis/{no}/durum", {"durum": "yolda", "surum": 2})   # eski sayfa
    assert r.status_code == 409 and _sip(s, no)["durum"] == "hazir"
    assert _panel(s, f"/panel/siparis/{no}/durum", {"durum": "yolda", "surum": 3}).status_code == 200
    h = _giden(s, 77, -1)
    assert "yola çıktı" in h["text"]
    _dugme(s, 77, _veri(h, "m:ta:").replace("m:ta", "m:te"))
    d = _panel(s, f"/panel/siparis/{no}").json()
    assert d["durum"] == "teslim" and d["teslim_kaynagi"] == "bayi" and d["gecmis"][-1]["rol"] == "Bayi"


# ---------------------------------------------------------------- 19: personel kontrolü kapalı
def test_19_kontrol_kapali_firma_otomatik_akis(s):
    s.depo.ayar_kaydet({"personel_kontrolu": "kapali"})
    s.main.baglamlar.al("gunes").katalog.yenile()
    no = _olustur(s)
    assert _sip(s, no)["durum"] in ("yeni", "sabah_islenecek")
    b = _giden(s, 88, -1)
    assert not any(str(v).startswith("p:o:") for v in _verileri(b)) and f"p:d:{no}" in _verileri(b)
    _duzenle(s, no, "s:YAG5:6")
    assert _sip(s, no)["kalemler"][0]["miktar"] == 6 and _sip(s, no)["durum"] in ("yeni", "sabah_islenecek")
    _dugme(s, 88, f"p:b:{no}:2")
    assert _sip(s, no)["durum"] == "hazirlaniyor"


# ---------------------------------------------------------------- 20: gönderim başarısız
def _kopuk(s, monkeypatch, hata):
    from app import mesajlasma, telegram
    monkeypatch.setattr(mesajlasma, "_uyku", lambda sn: None)

    def istek(anahtar, yontem, govde=None, zaman=20):
        if yontem == "sendMessage" and str((govde or {}).get("chat_id")) == "77":
            raise hata
        return s.tg(anahtar, yontem, govde, zaman)
    monkeypatch.setattr(telegram, "_istek", istek)
    return lambda: monkeypatch.setattr(telegram, "_istek", s.tg)


def _haber_kaydi(s, olay):
    return s.depo._calistir("SELECT * FROM taslaklar WHERE firma_id = 'gunes' AND olay = ?", (olay,), getir="bir")


def test_20_gidemeyen_haber_yeniden_denenir_islem_tekrarlanmaz(s, monkeypatch):
    no = _olustur(s)
    _onayla(s, no)
    duzelt = _kopuk(s, monkeypatch, httpx.ConnectError("ağ yok"))
    _yola(s, no)
    assert _sip(s, no)["durum"] == "yolda" and "gönderilemedi" in _son_ekran(s)["text"]
    t = _haber_kaydi(s, f"{no}:3:yolda")
    assert t["durum"] == "hata" and t["sonraki_deneme"]
    p = s.main.baglamlar.al("gunes").postaci
    assert p.tekrar_dene("2000-01-01T00:00:00") == 0   # zamanı gelmedi
    duzelt()
    assert p.tekrar_dene("2099-01-01T00:00:00") == 1 and p.tekrar_dene("2099-01-01T00:00:00") == 0
    assert sum("yola çıktı!" in m["text"] for m in _giden(s, 77)) == 1 and _sip(s, no)["surum"] == 3


def test_20b_en_cok_uc_deneme_ve_belirsiz_hata_denenmez(s, monkeypatch):
    no = _olustur(s)
    _onayla(s, no)
    _kopuk(s, monkeypatch, httpx.ConnectError("ağ yok"))
    _yola(s, no)
    p = s.main.baglamlar.al("gunes").postaci
    for _ in range(6):
        p.tekrar_dene("2099-01-01T00:00:00")
    t = _haber_kaydi(s, f"{no}:3:yolda")
    assert t["deneme_sayisi"] == 3 and t["sonraki_deneme"] is None
    _kopuk(s, monkeypatch, httpx.ReadTimeout("cevap gelmedi"))   # gitmiş olabilir: çift haber riski alınmaz
    _dugme(s, 88, f"p:ke:{no}:3")
    t = _haber_kaydi(s, f"{no}:4:teslim")
    assert t["durum"] == "hata" and t["sonraki_deneme"] is None


# ---------------------------------------------------------------- biçim ve sınırlar
def test_butun_dugmeler_telegram_sinirinda(s):
    uzun = "K" * 30
    s.depo.urun_kaydet({"kod": uzun, "ad": "Uzun " * 12, "birim": "koli", "fiyat": 5, "stok": 999999, "grup": "Yağ", "aktif": True})
    s.main.baglamlar.al("gunes").katalog.yenile()
    no = _olustur(s)
    kid = _duzenle(s, no, f"u:{uzun}", f"t:{uzun}:99999", f"s:{uzun}:123456", kaydet=False)
    from app import telegram
    assert len(f"m:e:{kid}:s:{uzun}:123456.123".encode()) <= telegram.DUGME_VERISI_SINIRI
    assert uzun in str(_son_ekran(s)["reply_markup"])


def test_listelerde_sayfalama(s):
    for _ in range(8):
        _olustur(s, 1)
    _dugme(s, 77, "m:ol:a:0")
    e = _son_ekran(s)
    assert sum(str(v).startswith("m:od:") for v in _verileri(e)) == 6 and "m:ol:a:1" in _verileri(e)
    assert re.fullmatch(r"📦 #SP-\d{6}-\d{3} \| 100,00 TL \| Kontrol bekliyor", _dugmeler(e)[0]["text"])
    _dugme(s, 77, "m:ol:a:1")
    assert sum(str(v).startswith("m:od:") for v in _verileri(_son_ekran(s))) == 2


def test_bozuk_dugmeler_hata_uretmez(s):
    no = _olustur(s)
    for v in ("m:", "m:od", "m:od:", "m:e", "m:e:x", f"m:ie:{no}", f"m:ie:{no}:abc", f"m:ss:{no}:99", "m:ol:zz:-1", "m:tl:9999999999", "m:ol:a:99999999"):
        _dugme(s, 77, v)
    for v in ("p:", "p", "p:l", "p:to", "p:to:x", "p:ts:1:99", f"p:is:{no}:1:77", f"p:ye:{no}", f"p:s:{no}:99", "p:x", "p:zz", "p:sg:5"):
        _dugme(s, 88, v)
    assert _sip(s, no)["surum"] == 1
    hatalar = s.depo._calistir("SELECT * FROM islem_log WHERE firma_id = 'gunes' AND hata IS NOT NULL", getir="hepsi")
    assert not hatalar, json.dumps(hatalar, default=str)[:500]


# ---------------------------------------------------------------- panel: talepler, fotoğraf, personel telefonu
def test_panelden_talep_karari_ve_sorun_cevabi(s, monkeypatch):
    no = _olustur(s)
    _onayla(s, no)
    _duzenle(s, no, "s:YAG5:8")
    t = _panel(s, f"/panel/siparis/{no}").json()["talepler"][0]
    assert t["durum"] == "bekliyor" and "5 yerine 8 koli" in t["fark"]
    v = _panel(s, "/panel/veri").json()
    assert any(b["tur"] == "talep" for b in v["bildirimler"])
    assert [x["siparis_no"] for x in _panel(s, "/panel/siparisler?talep=1").json()["siparisler"]] == [no]
    assert _panel(s, f"/panel/talep/{t['id']}", {"islem": "onay"}).status_code == 200
    _dugme(s, 88, f"p:tr:{t['id']}"); _dugme(s, 88, f"p:ts:{t['id']}:0")   # Telegram'daki eski düğme kararı bozmaz
    assert _sip(s, no)["kalemler"][0]["miktar"] == 8 and s.depo.talep_al(t["id"])["durum"] == "onaylandi"
    assert _panel(s, f"/panel/talep/{t['id']}", {"islem": "ret"}).status_code == 409
    _yola(s, no)
    _dugme(s, 77, f"m:ss:{no}:2"); _dugme(s, 77, f"m:sg:{no}")
    sid = s.depo.talepler(no)[0]["id"]
    assert _panel(s, f"/panel/talep/{sid}", {"islem": "cevap", "metin": ""}).status_code == 422
    assert _panel(s, f"/panel/talep/{sid}", {"islem": "coz", "metin": "Yenisi gönderildi"}).status_code == 200
    assert "Yenisi gönderildi" in _giden(s, 77, -1)["text"]
    assert _panel(s, f"/panel/talep/{sid}/foto").status_code == 404


def test_sorun_fotografi_panelde_anahtar_sizmaz(s, monkeypatch):
    from app import telegram
    no = _olustur(s)
    _onayla(s, no); _yola(s, no)
    t = s.depo.talep_ekle(_sip(s, no), "sorun", sorun_turu="Diğer", aciklama="x", foto="F1")
    monkeypatch.setattr(telegram, "foto_indir", lambda anahtar, dosya: b"\xff\xd8resim")
    r = _panel(s, f"/panel/talep/{t['id']}/foto")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.headers["cache-control"] == "private, no-store"

    def patla(*a):
        raise telegram.GonderimHatasi("bot123:GIZLI")
    monkeypatch.setattr(telegram, "foto_indir", patla)
    r = _panel(s, f"/panel/talep/{t['id']}/foto")
    assert r.status_code == 502 and "GIZLI" not in r.text


def test_personel_telefonu_panelden(s):
    kok = s.main.kok_depo
    a, b = kok.kullanici_ekle("gunes", "a@g.test", "x", "siparis", "Ayşe"), kok.kullanici_ekle("gunes", "b@g.test", "x", "depo", "Bora")
    assert _panel(s, f"/panel/personel/{a}", {"telefon": "0530 111 00 09"}).json()["personel"]["telefon"] == PERSONEL
    assert _panel(s, f"/panel/personel/{b}", {"telefon": "05301110009"}).status_code == 422
    assert _panel(s, f"/panel/personel/{b}", {"telefon": "12"}).status_code == 422
    assert _panel(s, f"/panel/personel/{a}", {"ad": "Ayşe K"}).json()["personel"]["telefon"] == PERSONEL   # telefon yollanmadıysa durur
    assert kok.telefondan_personel("gunes", PERSONEL)["id"] == a
    assert _panel(s, f"/panel/personel/{a}", {"telefon": ""}).json()["personel"]["telefon"] == ""


def test_panelden_yetkisiz_talep_karari_yok(s):
    from app.main import Erisim
    er = Erisim("musteri", s.main.baglamlar.al("gunes"), {"eposta": "d@g.test", "rol": "depo", "ad": "D", "izinler": None, "firma_id": "gunes", "id": 9})
    s.main.app.dependency_overrides[s.main.panel_yetki] = lambda: er
    try:
        assert TestClient(s.main.app, base_url="https://test").post("/panel/talep/1", json={"islem": "onay"}).status_code == 403
    finally:
        s.main.app.dependency_overrides.clear()


# ---------------------------------------------------------------- bağımsız inceleme (2026-12-24) bulguları
def test_duzenlerken_yazilan_miktar_sepete_degil_siparise_gider(s):
    no = _olustur(s)
    _metin(s, 77, "spagetti")   # sepet "kaç koli?" cevabını bekliyor
    once = s.depo.konusma_al(BAYI)
    _duzenle(s, no, "t:YAG5:", kaydet=False)
    _metin(s, 77, "8")
    assert s.depo.konusma_al(BAYI) == once and "8 koli" in _son_ekran(s)["text"] and "önce 5" in _son_ekran(s)["text"]
    assert _sip(s, no)["kalemler"][0]["miktar"] == 5        # Kaydet'e basılmadı
    _metin(s, 77, "5 koli spagetti")                        # düzenleme açıkken yazı sepete karışmaz, ekran yol gösterir
    assert s.depo.konusma_al(BAYI) == once and "Vazgeç" in _son_ekran(s)["text"]
    _dugme(s, 77, _veri(_son_ekran(s), "m:e:").rsplit(":", 2)[0].split(":u")[0].split(":y")[0] + ":v")
    _metin(s, 77, "8")                                      # düzenleme kapandı: yazı yine sepetin cevabıdır
    assert s.depo.konusma_al(BAYI) != once


def test_gec_kalan_haber_siparis_ilerlediyse_gitmez(s, monkeypatch):
    no = _olustur(s)
    _onayla(s, no)
    ac = _kopuk(s, monkeypatch, httpx.ConnectError("x"))
    _dugme(s, 88, f"p:h:{no}:2")
    ac()
    _yola(s, no)
    n = len(_giden(s, 77))
    p = s.main.baglamlar.al("gunes").postaci
    p.tekrar_dene("2099-01-01T00:00:00")
    assert len(_giden(s, 77)) == n and _haber_kaydi(s, f"{no}:3:hazir")["durum"] == "iptal"
    p.tekrar_dene("2099-01-01T00:00:00")
    assert len(_giden(s, 77)) == n


def test_panel_durum_ve_karar_sunucuyu_bekletmez(s, monkeypatch):
    import asyncio
    from app import telegram
    asil, dongude = telegram._istek, []

    def istek(*a, **k):
        try:
            asyncio.get_running_loop()
            dongude.append(a[1])
        except RuntimeError:
            pass
        return asil(*a, **k)
    monkeypatch.setattr(telegram, "_istek", istek)
    no = _olustur(s)
    assert _panel(s, f"/panel/siparis/{no}/karar", {"karar": "onay"}).status_code == 200
    assert _panel(s, f"/panel/siparis/{no}/durum", {"durum": "yolda"}).status_code == 200
    assert dongude == []


def _yag_stogu(s, stok):
    u = s.depo.urun_al("YAG5")
    s.depo.urun_kaydet({**{a: u[a] for a in ("kod", "ad", "birim", "fiyat", "grup")}, "stok": stok})
    s.main.baglamlar.al("gunes").katalog.yenile()


def test_miktar_azaltmak_stok_yuzunden_engellenmez(s):
    _yag_stogu(s, None)
    no = _olustur(s)            # stok boşken verildi: stoktan bir şey düşülmedi
    _yag_stogu(s, 2)
    _duzenle(s, no, "s:YAG5:4")
    assert _sip(s, no)["kalemler"][0]["miktar"] == 4 and _stok(s) == 0   # eksiye inmez


def test_cok_kalemli_siparis_sayfali_duzenlenir(s):
    ks = []
    for i in range(60):
        k = {"kod": f"URUN{i}", "ad": f"Uzunca bir ürün adı numara {i}", "birim": "koli", "fiyat": 10}
        s.depo.urun_kaydet({**k, "stok": 100, "grup": "A"})
        ks.append({**k, "miktar": 2, "tutar": 20})
    b = s.depo.bayiler()[0]
    no, _ = s.depo.siparis_kaydet({"gun": "2026-12-24", "tarih": "2026-12-24 10:00", "telefon": BAYI, "bayi_adi": b["bayi_adi"], "kalemler": ks,
                                   "ara_toplam": 1200, "iskonto_orani": 0, "iskonto": 0, "toplam": 1200, "durum": "yeni", "sepet_hash": "q"})
    _dugme(s, 77, f"m:eb:{no}")
    gorulen = set()
    for _ in range(20):
        e = _son_ekran(s)
        v = _verileri(e)
        assert len(v) <= 40 and len(e["text"]) < 4000
        gorulen |= {x.split(":")[4] for x in v if x.split(":")[3:4] == ["u"]}
        ileri = [b2["callback_data"] for r in e["reply_markup"]["inline_keyboard"] for b2 in r if "Sonraki" in b2["text"]]
        if not ileri:
            break
        _dugme(s, 77, ileri[0])
    assert len(gorulen) == 60


def test_bayi_islemi_personel_raporuna_girmez(s):
    from app.raporlar import Raporlar, donem_hesapla
    no = _olustur(s)
    _dugme(s, 77, f"m:ie:{no}:1")
    b = s.main.baglamlar.al("gunes")
    assert _sip(s, no)["durum"] == "iptal"
    assert not [x for x in Raporlar(b.depo).personel(donem_hesapla("bugun", b.asistan._simdi(), "", "")) if x["rol"] in ("bayi", "Bayi")]


def test_iptal_edilen_siparis_tekrarinda_yanlis_uyari_yok(s):
    no = _olustur(s)
    _dugme(s, 77, f"m:ie:{no}:1")
    _dugme(s, 77, f"m:tk:{no}")
    assert "zaten kaydedildi" not in _son_ekran(s)["text"]


def test_duzenleme_talebinde_olagan_disi_miktar_gorunur(s):
    no = _olustur(s)
    _onayla(s, no)
    _duzenle(s, no, "s:YAG5:45", "w:YAG5:45")
    assert "Olağan dışı miktar" in _giden(s, 88, -1)["text"]
    t = s.depo.talepler(no)[0]
    _dugme(s, 88, f"p:to:{t['id']}")
    from app.depo import Kisi
    from app.siparis_servisi import SiparisServisi
    if s.depo.talep_al(t["id"])["durum"] == "bekliyor":
        SiparisServisi(s.main.baglamlar.al("gunes")).talep_karari(t["id"], True, Kisi("A", "firma"))
    assert _sip(s, no)["kalemler"][0]["olagan_disi"] is True


def test_teknisyen_siparis_haberini_yeniden_gondermez(s, monkeypatch):
    no = _olustur(s)
    _onayla(s, no)
    ac = _kopuk(s, monkeypatch, httpx.ReadTimeout("belirsiz"))
    _yola(s, no)
    ac()
    h = s.depo.taslaklar_sonra("hata", "2000")
    assert h and all(x["olay"] for x in h)
    from app import teshis
    assert teshis.yeniden_gonderilebilir(h) == []


def test_ayni_yazi_iki_kez_gelirse_aciklama_katlanmaz(s):
    no = _olustur(s)
    _onayla(s, no); _yola(s, no)
    _dugme(s, 77, f"m:ss:{no}:0")
    u = {"update_id": 555555, "message": {"message_id": 1, "from": {"id": 77}, "chat": {"id": 77, "type": "private"}, "text": "2 koli eksik"}}
    _yolla(s, u); _yolla(s, u)
    _dugme(s, 77, f"m:sg:{no}")
    assert s.depo.talepler(no)[0]["aciklama"] == "2 koli eksik"


def test_uzun_mesajin_yarisi_gittiyse_bastan_gonderilmez(s, monkeypatch):
    from app import mesajlasma, telegram
    monkeypatch.setattr(mesajlasma, "_uyku", lambda x: None)
    p, giden, kopuk = s.main.baglamlar.al("gunes").postaci, [], [True]
    tid = s.depo.taslak_ekle(BAYI, ("a" * 79 + "\n") * 80, "siparis_haberi", "bekliyor", olay="z")

    def istek(a, y, g=None, zaman=20):
        if giden and kopuk[0]:
            raise httpx.ConnectError("x")
        giden.append(g["text"])
        return {"message_id": 1}
    monkeypatch.setattr(telegram, "_istek", istek)
    assert p.taslak_gonder(tid)["durum"] == "hata"
    kopuk[0] = False
    p.tekrar_dene("2099-01-01T00:00:00")
    assert len(giden) == 1
