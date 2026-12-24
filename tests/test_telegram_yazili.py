"""Telegram'da yazılı sipariş (2026-12-20): webhook üstünden uçtan uca, mükerrer güncelleme, eşzamanlı mesajlar,
yetkisiz kullanıcı, teknisyenin yeniden işlediği mesaj ve personel kararının çift basılması. Gerçek Telegram'a
mesaj gitmez (SahteTelegram), veritabanı bellekte (SQLite)."""
import threading
import time

from app import telegram
from tests.test_telegram import (BAYI, RAPOR, _bagla, _dugme, _kisi, _metin, _uid, _veri, _yolla,  # noqa: F401
                                 sistem)


def _guncelleme_metin(kullanici, metin, uid=None):
    return {"update_id": uid or next(_uid), "message": {"message_id": 1, "from": {"id": kullanici},
                                                        "chat": {"id": kullanici, "type": "private"}, "text": metin}}


def _sepet(s, tel=BAYI):
    return {k["kod"]: k["miktar"] for k in s.depo.konusma_al(tel)[1].get("sepet", [])}


def _baglam(s):
    return s.main.baglamlar.al("gunes")


def test_yaziyla_siparis_ve_yaziyla_onay(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _metin(sistem, 77, "slm abi 3 kl spagetti 2 koli ayçiçek yağı 5 lt")
    assert _sepet(sistem) == {"MAK1": 3, "YAG5": 2}
    _metin(sistem, 77, "tamam onaylıyorum")
    son = sistem.tg.mesajlar()[-1]["text"]
    assert "Sipariş numaranız" in son or any("Sipariş numaranız" in m["text"] for m in sistem.tg.mesajlar()[-3:])
    s = sistem.depo.siparisler(limit=5)
    assert len(s) == 1 and {k["kod"]: k["miktar"] for k in s[0]["kalemler"]} == {"MAK1": 3, "YAG5": 2}


def test_yazi_cevabi_onay_modunda_taslakta_beklemez_ve_yonlendirme_kalir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _metin(sistem, 77, "asdf qwer")
    m = sistem.tg.mesajlar()[-1]
    assert "Örnek: 5 koli spagetti" in m["text"]          # yazı kaynaklı cevapta "yazın" yönlendirmesi silinmez
    assert sistem.depo.taslaklar(durum="bekliyor") == []  # firma onay modunda da bayi cevap beklemez


def test_ayni_guncelleme_iki_kez_gelirse_bir_kez_islenir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    g = _guncelleme_metin(77, "5 koli spagetti", uid=555_001)
    _yolla(sistem, g)
    _yolla(sistem, g)   # Telegram aynı güncellemeyi yeniden gönderdi
    assert _sepet(sistem) == {"MAK1": 5}


def test_bagli_olmayan_kullanici_yazisi_siparis_acmaz(sistem):
    _bagla(sistem)
    _metin(sistem, 99, "5 koli spagetti")
    m = sistem.tg.mesajlar()[-1]
    assert "keyboard" in (m.get("reply_markup") or {})    # numara paylaş düğmesi
    assert sistem.depo.konusma_al(BAYI)[0] == "BOS"


def test_bayi_listesinden_cikarilan_kayitsiz_cevabi_alir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    sistem.depo.bayi_kaydet({"telefon": BAYI, "bayi_adi": "Yıldız Market", "iskonto_orani": 0, "aktif": False})
    _baglam(sistem).katalog.yenile()
    _metin(sistem, 77, "5 koli spagetti")
    assert "kayıtlı değil" in sistem.tg.mesajlar()[-1]["text"]
    assert sistem.depo.konusma_al(BAYI)[0] == "BOS"


def _paralel(isler):
    hatalar = []

    def calis(f):
        try:
            f()
        except Exception as e:   # pragma: no cover - hata testi düşürsün
            hatalar.append(e)
    ipler = [threading.Thread(target=calis, args=(f,)) for f in isler]
    for t in ipler:
        t.start()
    for t in ipler:
        t.join(10)
    assert not hatalar, hatalar


def _yavaslat(monkeypatch, b):
    """Konuşmayı okuduktan sonra bekler: kilitsiz iki eşzamanlı mesaj aynı sepeti okuyup birbirini ezerdi."""
    orijinal = b.depo.konusma_al

    def yavas(tel):
        r = orijinal(tel)
        time.sleep(0.05)
        return r
    monkeypatch.setattr(b.depo, "konusma_al", yavas)


def test_eszamanli_iki_yazi_sepeti_ezmez(sistem, monkeypatch):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _metin(sistem, 77, "1 koli spagetti")   # sepet açık
    b = _baglam(sistem)
    _yavaslat(monkeypatch, b)
    m1 = telegram.gelen_guncelleme(_guncelleme_metin(77, "2 koli ayçiçek yağı 5 lt"))
    m2 = telegram.gelen_guncelleme(_guncelleme_metin(77, "spagettiden 3 koli daha"))
    _paralel([lambda: sistem.main._telegram_isle("gunes", m1), lambda: sistem.main._telegram_isle("gunes", m2)])
    assert _sepet(sistem) == {"MAK1": 4, "YAG5": 2}


def test_eszamanli_iki_onay_tek_siparis(sistem, monkeypatch):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _metin(sistem, 77, "5 koli spagetti")
    jeton = _veri(sistem.tg.mesajlar()[-1], "onay:")
    b = _baglam(sistem)
    _yavaslat(monkeypatch, b)
    guncelleme = lambda: {"update_id": next(_uid), "callback_query": {
        "id": "cb", "from": {"id": 77}, "data": jeton, "message": {"message_id": 5, "chat": {"id": 77, "type": "private"}}}}
    m1, m2 = telegram.gelen_guncelleme(guncelleme()), telegram.gelen_guncelleme(guncelleme())
    _paralel([lambda: sistem.main._telegram_isle("gunes", m1), lambda: sistem.main._telegram_isle("gunes", m2)])
    assert len(sistem.depo.siparisler(limit=10)) == 1


def test_yazi_ve_dugme_ayni_sepeti_kullanir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:2")
    _metin(sistem, 77, "3 koli spagetti")
    assert _sepet(sistem) == {"YAG5": 2, "MAK1": 3}
    _metin(sistem, 77, "yağı çıkar")
    assert _sepet(sistem) == {"MAK1": 3}


def test_teknisyenin_yeniden_isledigi_mesaj_telegramda_dogrudan_ve_dugmeli_gider(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    b = _baglam(sistem)
    once = len(sistem.tg.mesajlar())
    cevaplar = b.asistan.yeniden_isle(BAYI, "5 koli spagetti")
    sistem.main._takilan_cevaplarini_ilet(b, BAYI, cevaplar)
    yeni = sistem.tg.mesajlar()[once:]
    assert yeni and "Spagetti 500 g: 5 koli" in yeni[-1]["text"]
    assert _veri(yeni[-1], "onay:")                       # özetin Onayla düğmesi
    assert sistem.depo.taslaklar(durum="bekliyor") == []  # onay modunda taslağa düşmedi


def test_personel_karari_iki_kez_uygulanmaz(sistem, monkeypatch):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _metin(sistem, 77, "5 koli spagetti")
    _metin(sistem, 77, "onaylıyorum")
    no = sistem.depo.siparisler(limit=1)[0]["siparis_no"]
    b = _baglam(sistem)
    eski = b.depo.siparis_al(no)
    monkeypatch.setattr(b.depo, "siparis_al", lambda n: eski)   # iki karar da eski "kontrol bekliyor" kaydını görür
    s1, h1, _ = sistem.main._karar_ver(b.depo, b.katalog, b.postaci, no, "onay", "", "test")
    s2, h2, kod = sistem.main._karar_ver(b.depo, b.katalog, b.postaci, no, "ret", "Stok yok", "test")
    assert s1 and not h1
    assert s2 is None and kod == 409
    monkeypatch.undo()
    assert sistem.depo.siparis_al(no)["durum"] == "hazirlaniyor"


# ------------------------------------------------------------------ düğmeyle miktar değiştirme (2026-12-20)
def _son_ekran(s):
    return [g for _, y, g in s.tg.cagrilar if y in ("sendMessage", "editMessageText")][-1]


def _dugme_verileri(m):
    return {b["callback_data"] for satir in (m.get("reply_markup") or {}).get("inline_keyboard", []) for b in satir}


def test_sepette_miktar_degistir_dugmesi_var(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:2")
    _dugme(sistem, 77, "m:sepet")
    assert {"m:d:YAG5", "m:c:YAG5"} <= _dugme_verileri(_son_ekran(sistem))


def test_hazir_miktarla_degistirince_yerine_gecer(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:2")
    _dugme(sistem, 77, "m:d:YAG5")
    e = _son_ekran(sistem)
    assert "Sepette: 2 koli" in e["text"] and {"m:s:YAG5:1", "m:s:YAG5:3", "m:s:YAG5:10", "m:t:YAG5:"} <= _dugme_verileri(e)
    _dugme(sistem, 77, "m:s:YAG5:10")
    assert _sepet(sistem) == {"YAG5": 10}                 # 2 + 10 değil, 10
    assert "miktarı 10 koli oldu" in _son_ekran(sistem)["text"]


def test_arti_eksi_ile_degistir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:3")
    _dugme(sistem, 77, "m:d:YAG5")
    _dugme(sistem, 77, "m:s:YAG5:4")
    _dugme(sistem, 77, "m:d:YAG5")
    _dugme(sistem, 77, "m:s:YAG5:3")
    assert _sepet(sistem) == {"YAG5": 3}


def test_tus_takimiyla_degistir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:MAK1:5")
    _dugme(sistem, 77, "m:t:MAK1:1")
    _dugme(sistem, 77, "m:t:MAK1:12")
    e = _son_ekran(sistem)
    assert "Miktar: 12 koli" in e["text"] and "m:s:MAK1:12" in _dugme_verileri(e)
    _dugme(sistem, 77, "m:s:MAK1:12")
    assert _sepet(sistem) == {"MAK1": 12}


def test_stoktan_fazlasina_degistirince_soru_gelir(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:2")
    _dugme(sistem, 77, "m:s:YAG5:60")   # stok 50
    assert "stok" in sistem.tg.mesajlar()[-1]["text"].lower()
    assert sistem.depo.konusma_al(BAYI)[0] == "SORU"


def test_gecersiz_miktar_dugmesi_islenmez(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:2")
    for veri in ("m:s:YAG5:0", "m:s:YAG5:-3", "m:s:YAG5:abc"):
        _dugme(sistem, 77, veri)
    assert _sepet(sistem) == {"YAG5": 2}


def test_urun_ekraninda_sepetteyse_degistir_dugmesi(sistem):
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    _dugme(sistem, 77, "m:a:YAG5:2")
    _dugme(sistem, 77, "m:u:YAG5:0")
    e = _son_ekran(sistem)
    assert "m:d:YAG5" in _dugme_verileri(e) and "sepettekine eklenir" in e["text"]


def test_ana_menu_dugmesi_her_alt_ekranda_var(sistem):
    # 2026-12-24 kullanıcı isteği: her alt ekranda Ana Menü (2026-12-20'deki "hiçbir ekranda yok" kararının yerine)
    _bagla(sistem)
    _kisi(sistem, 77, "+" + BAYI)
    for veri in ("m:siparis", "m:g:0:0", "m:u:YAG5:0", "m:k:YAG5:1", "m:a:YAG5:2", "m:sepet", "m:d:YAG5", "m:t:YAG5:3",
                 "m:durum", "m:ol:a:0", "m:ol:t:0", "m:tl:0", "m:destek"):
        _dugme(sistem, 77, veri)
        assert "m:ana" in _dugme_verileri(_son_ekran(sistem)), veri
    for yazi in ("3 koli spagetti", "asdf"):
        _metin(sistem, 77, yazi)
        assert "m:ana" in _dugme_verileri(_son_ekran(sistem)), yazi
    _dugme(sistem, 77, "m:ana")
    e = _son_ekran(sistem)
    assert "Hoş geldiniz" in e["text"] and _dugme_verileri(e) == {"m:siparis", "m:sepet", "m:durum", "m:ol:t:0", "m:tl:0", "m:destek"}
