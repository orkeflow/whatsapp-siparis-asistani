"""Firma panelinden Orkeflow'a hata bildirimi: doğrulama, firma ayrımı, maskeli bağlam, yönetici akışı, Telegram haberi."""
import json
import sqlite3
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import hata_bildirimi
from app.depo import SEMA_SURUMU, VERI_TABLOLARI, Depo
from tests.test_cok_firma import BAYI, TZ, _giris, _veri_ekle, sistem  # noqa: F401
from tests.test_teknisyen import SahteTelegram, Saat

GUN = datetime(2026, 11, 5, 11, 0, tzinfo=TZ)


def _hazirla(sistem, an=GUN, incele=True):
    """incele=False: teknisyenin bildirimi kendiliğinden incelemesi kapalı (yalnız elle yönetim akışını sınayan testler)."""
    if not incele:
        sistem.main.teknisyen.bildirimi_incele = lambda *a, **k: None
        sistem.main.teknisyen.bildirimleri_incele = lambda *a, **k: 0
    saat = Saat(an)
    for fid in ("a-gida", "b-gida"):
        sistem.main.baglamlar.al(fid).asistan._simdi = saat
    sistem.main.teknisyen._simdi = saat
    sistem.main.teknisyen.telegram = SahteTelegram()
    return saat


def _bildir(c, **ek):
    g = {"konu": "bot_cevap_vermiyor", "aciklama": "Bayi sipariş verdi ama bot onay mesajı göndermedi.", **ek}
    return c.post("/panel/hata-bildir", json=g)


def test_sema_ve_tablo_rls_listesinde():
    assert SEMA_SURUMU >= 11 and "hata_bildirimleri" in VERI_TABLOLARI
    d = Depo("sqlite:///:memory:")
    r = d.hata_bildirimi_ekle("x@y.z", "diger", None, "bir şey oldu burada", None, {"a": 1}, "2026-11-05T11:00:00")
    assert r["durum"] == "yeni" and r["baglam"] == {"a": 1} and r["firma_okudu"] is True and r["bildirim_gitti"] is False


def test_dolu_veritabaninda_goc_iki_kez_guvenli(tmp_path):
    yol = tmp_path / "eski.db"
    d = Depo(f"sqlite:///{yol}")
    d.bayi_kaydet({"telefon": "905551112233", "bayi_adi": "Eski Bayi", "iskonto_orani": 0, "aktif": True})
    con = sqlite3.connect(yol)   # sürüm 9 veritabanı: tablo yok, sürüm 9
    con.execute("DROP TABLE hata_bildirimleri"); con.execute("DELETE FROM sema_surumu WHERE surum >= 10"); con.commit(); con.close()
    for _ in range(2):
        d = Depo(f"sqlite:///{yol}")
    assert [b["bayi_adi"] for b in d.bayiler()] == ["Eski Bayi"] and d.hata_bildirimleri() == []
    con = sqlite3.connect(yol)
    assert con.execute("SELECT MAX(surum) FROM sema_surumu").fetchone()[0] == SEMA_SURUMU
    con.close()


def test_panelden_bildirim_ve_maskeli_baglam(sistem):
    _hazirla(sistem)
    a = _giris(sistem, "a-gida")
    _veri_ekle(a, "A")
    m = sistem.main
    m.baglamlar.al("a-gida").depo.log("mesaj_isle", {"telefon": BAYI, "metin": "2 un"}, None,
                                      hata="KeyError: patron@a.test 905321234567 sk-abcdefghijklmnop")
    r = _bildir(a, bayi=BAYI, olay_zamani="2026-11-05T09:30")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["mukerrer"] is False and v["bildirim"]["durum"] == "yeni" and "baglam" not in v["bildirim"]
    kayit = m.kok_depo.firma("a-gida").hata_bildirimleri()[0]
    assert kayit["bildiren"] == "patron@a.test" and kayit["bayi"] == BAYI and kayit["olay_zamani"] == "2026-11-05T09:30"
    b = kayit["baglam"]
    assert b["kanal"] == "whatsapp" and b["bayi"]["ad"] == "A Bayisi" and b["son_hatalar"]
    metin = json.dumps(b, ensure_ascii=False)
    assert "patron@a.test" not in metin and "905321234567" not in metin and "sk-abcdefghijklmnop" not in metin
    assert BAYI not in metin and BAYI[-4:] in metin    # telefonun yalnız son 4 hanesi
    # panel listesi: iç not ve bağlam görünmez
    liste = a.get("/panel/hata-bildirimleri").json()
    assert len(liste["bildirimler"]) == 1 and "baglam" not in liste["bildirimler"][0] and "yonetici_notu" not in liste["bildirimler"][0]
    assert liste["konular"] == hata_bildirimi.KONULAR


def test_dogrulama_sinir_ve_mukerrer(sistem):
    saat = _hazirla(sistem)
    a = _giris(sistem, "a-gida")
    _veri_ekle(a, "A")
    assert _bildir(a, konu="yok").json()["hatalar"]["konu"]
    assert _bildir(a, aciklama="kısa").json()["hatalar"]["aciklama"]
    assert _bildir(a, aciklama="x" * 2001).json()["hatalar"]["aciklama"]
    assert _bildir(a, bayi="05009990000").json()["hatalar"]["bayi"]       # başka firmanın ya da listede olmayan bayi
    assert _bildir(a, olay_zamani="dün").json()["hatalar"]["olay_zamani"]
    assert _bildir(a, olay_zamani="2026-11-09T10:00").json()["hatalar"]["olay_zamani"]   # ileri tarih
    assert a.post("/panel/hata-bildir", content=b"bozuk", headers={"content-type": "application/json"}).status_code == 422
    # aynı metin 10 dakika içinde ikinci kez: yeni kayıt açılmaz
    ilk = _bildir(a).json()
    ikinci = _bildir(a).json()
    assert ikinci["mukerrer"] is True and ikinci["bildirim"]["id"] == ilk["bildirim"]["id"]
    saat.ileri(minutes=11)
    assert _bildir(a).json()["mukerrer"] is False
    # günde en fazla 10
    for i in range(8):
        assert _bildir(a, aciklama=f"Sorun numarası {i} yaşandı").status_code == 200
    r = _bildir(a, aciklama="On birinci bildirim metni")
    assert r.status_code == 429 and "10" in r.json()["hatalar"]["genel"]
    saat.ileri(days=1)
    assert _bildir(a, aciklama="Ertesi gün yeni bildirim").status_code == 200


def test_firma_baskasinin_bildirimini_goremez(sistem):
    _hazirla(sistem, incele=False)
    a, b = _giris(sistem, "a-gida"), _giris(sistem, "b-gida", "b-sifresi-123")
    _bildir(a)
    assert b.get("/panel/hata-bildirimleri").json()["bildirimler"] == []
    assert sistem.main.kok_depo.firma("b-gida").hata_bildirimleri() == []
    # firma kullanıcısı yönetici uçlarına erişemez
    rid = sistem.main.kok_depo.firma("a-gida").hata_bildirimleri()[0]["id"]
    assert a.get("/yonetim/hata-bildirimleri", follow_redirects=False).status_code in (303, 401, 403)
    assert b.post(f"/yonetim/hata-bildirimleri/a-gida/{rid}", json={"durum": "cozuldu", "firmaya_cevap": "tamam"},
                  follow_redirects=False).status_code in (303, 401, 403)
    assert TestClient(sistem.main.app, base_url="https://test").get("/yonetim/hata-bildirimleri",
                                                                    follow_redirects=False).status_code in (303, 401, 403)
    # yanlış firmayla id eşleşmez
    assert sistem.yon.post(f"/yonetim/hata-bildirimleri/b-gida/{rid}", json={"durum": "inceleniyor"}).status_code == 404


def test_yonetici_akisi_ve_firma_cevabi_gorur(sistem):
    _hazirla(sistem, incele=False)
    a = _giris(sistem, "a-gida")
    _bildir(a)
    yon = sistem.yon
    v = yon.get("/yonetim/hata-bildirimleri").json()
    assert v["sayim"]["yeni"] == 1 and v["bildirimler"][0]["firma"] == "A Gıda" and "baglam" in v["bildirimler"][0]
    rid = v["bildirimler"][0]["id"]
    adres = f"/yonetim/hata-bildirimleri/a-gida/{rid}"
    r = yon.post(adres, json={"durum": "cozuldu", "firmaya_cevap": " "})
    assert r.status_code == 422 and "firmaya_cevap" in r.json()["hatalar"]
    assert yon.post(adres, json={"durum": "reddedildi"}).status_code == 422
    r = yon.post(adres, json={"durum": "inceleniyor", "yonetici_notu": "Kapso kaydına bak"})
    assert r.status_code == 200 and r.json()["bildirim"]["durum"] == "inceleniyor"
    assert a.get("/panel/veri").json()["hata_cevabi"] == 0
    r = yon.post(adres, json={"durum": "cozuldu", "firmaya_cevap": "Botu yeniden bağladık, deneyebilirsiniz."})
    assert r.status_code == 200 and r.json()["bildirim"]["cozum_tarihi"]
    assert yon.post(adres, json={"durum": "yeni"}).status_code == 422   # geri "yeni"ye dönülmez
    # firma cevabı görür, iç notu görmez; okununca işaret kalkar
    assert a.get("/panel/veri").json()["hata_cevabi"] == 1
    liste = a.get("/panel/hata-bildirimleri").json()
    x = liste["bildirimler"][0]
    assert liste["okunmamis"] == 1 and x["yeni_cevap"] and x["firmaya_cevap"].startswith("Botu yeniden") and x["durum"] == "cozuldu"
    assert "Kapso kaydına bak" not in json.dumps(liste, ensure_ascii=False)
    assert a.post("/panel/hata-bildirimleri/okundu").json()["okundu"] == 1
    assert a.get("/panel/veri").json()["hata_cevabi"] == 0
    # süzgeç ve iz
    assert yon.get("/yonetim/hata-bildirimleri?durum=yeni").json()["bildirimler"] == []
    assert len(yon.get("/yonetim/hata-bildirimleri?durum=cozuldu&firma=a-gida").json()["bildirimler"]) == 1
    izler = sistem.main.kok_depo.firma("a-gida").log_kayitlari("hata_bildirimi_islem", "2000")
    assert len(izler) == 2 and json.loads(izler[0]["cikti"])["durum"] == "cozuldu"
    # yeniden açma
    assert yon.post(adres, json={"durum": "inceleniyor"}).json()["bildirim"]["cozum_tarihi"] is None


def test_telegram_haberi_bir_kez_gider(sistem):
    _hazirla(sistem)
    tg = sistem.main.teknisyen.telegram
    a = _giris(sistem, "a-gida")
    _bildir(a, aciklama="Bot cevap vermiyor, bayi 05321234567 aradı.")
    assert len(tg.giden) == 1
    assert "Yeni hata bildirimi" in tg.giden[0] and "A Gıda" in tg.giden[0] and "Bot cevap vermiyor" in tg.giden[0]
    assert "05321234567" not in tg.giden[0] and "https://test/admin#hata-bildirimleri" in tg.giden[0]
    sistem.main.teknisyen.tur()
    assert len(tg.giden) == 1      # turda ikinci kez gitmez


def test_sessiz_saatte_bekler_sonraki_turda_gider(sistem):
    saat = _hazirla(sistem, datetime(2026, 11, 5, 23, 30, tzinfo=TZ))
    tg = sistem.main.teknisyen.telegram
    a = _giris(sistem, "a-gida")
    _bildir(a)
    sistem.main.teknisyen.tur()
    assert tg.giden == []
    saat.ileri(hours=9)     # 08:30
    sistem.main.teknisyen.tur()
    assert len(tg.giden) == 1 and "gece gelenler" in tg.giden[0]


def test_telegram_yokken_ya_da_hata_verirken_kayit_saglam(sistem):
    _hazirla(sistem)
    m = sistem.main
    m.teknisyen.telegram = SahteTelegram(hata=True)
    a = _giris(sistem, "a-gida")
    assert _bildir(a).status_code == 200
    r = m.kok_depo.firma("a-gida").hata_bildirimleri()[0]
    assert r["bildirim_gitti"] is False      # sonraki tur yeniden dener
    m.teknisyen.telegram = SahteTelegram()
    m.teknisyen.tur()
    assert len(m.teknisyen.telegram.giden) == 1
    m.teknisyen.telegram = None
    assert _bildir(a, aciklama="Telegram yokken gelen bildirim").status_code == 200


def test_firma_silinince_bildirimleri_de_gider(sistem):
    _hazirla(sistem)
    a = _giris(sistem, "a-gida")
    _bildir(a)
    sayim = sistem.main.kok_depo.firma_sayimlari("a-gida")
    assert sayim["hata_bildirimleri"] == 1


def test_kapanan_bildirimin_cevabi_rapor_kisisine_gider(sistem):
    _hazirla(sistem, incele=False)
    m = sistem.main
    a = _giris(sistem, "a-gida")
    _bildir(a)
    rid = m.kok_depo.firma("a-gida").hata_bildirimleri()[0]["id"]
    adres = f"/yonetim/hata-bildirimleri/a-gida/{rid}"
    # rapor kişisi yokken gitmez, cevap yine panelde
    m.baglamlar.al("a-gida").depo.ayar_kaydet({"toptanci_telefon": ""}); m.baglamlar.al("a-gida").katalog.yenile()
    sistem.kayit.giden.clear()
    v = sistem.yon.post(adres, json={"durum": "cozuldu", "firmaya_cevap": "Bağlantıyı yeniledik."}).json()
    assert v["firmaya_mesaj"] == "rapor_kisisi_yok" and sistem.kayit.giden == []
    # rapor kişisi varken: onay modunda da beklemeden gider, bir kez
    m.baglamlar.al("a-gida").depo.ayar_kaydet({"toptanci_telefon": "905009998877"}); m.baglamlar.al("a-gida").katalog.yenile()
    assert sistem.yon.post(adres, json={"durum": "inceleniyor"}).json()["firmaya_mesaj"] is None
    v = sistem.yon.post(adres, json={"durum": "reddedildi", "firmaya_cevap": "Sorun bizde görünmüyor, bayi numarasını kontrol edin."}).json()
    assert v["firmaya_mesaj"] == "gonderildi" and len(sistem.kayit.giden) == 1
    govde = json.dumps(sistem.kayit.giden[0][1], ensure_ascii=False)
    assert "905009998877" in govde and "kapatıldı" in govde and "bayi numarasını kontrol edin" in govde
    # yalnız not ya da cevap düzeltmesi yeniden mesaj göndermez
    assert sistem.yon.post(adres, json={"yonetici_notu": "tamam"}).json()["firmaya_mesaj"] is None
    assert len(sistem.kayit.giden) == 1
    assert a.get("/panel/mesaj-merkezi").json()["mesajlar"] == []    # gönderildi, bekleyenlerde görünmez


def test_sema_10_dan_11_e_sutunlar_eklenir(tmp_path):
    yol = tmp_path / "s10.db"
    d = Depo(f"sqlite:///{yol}")
    d.hata_bildirimi_ekle("x@y.z", "diger", None, "eski sürümdeki bildirim", None, {}, "2026-11-05T11:00:00")
    con = sqlite3.connect(yol)
    for c in ("inceleme_durumu", "inceleme", "inceleme_tarihi", "inceleme_deneme"):
        con.execute(f"ALTER TABLE hata_bildirimleri DROP COLUMN {c}")
    con.execute("DELETE FROM sema_surumu WHERE surum >= 11"); con.execute("INSERT INTO sema_surumu VALUES (10, '2026')"); con.commit(); con.close()
    d = Depo(f"sqlite:///{yol}")
    r = d.hata_bildirimleri()[0]
    assert r["aciklama"] == "eski sürümdeki bildirim" and r["inceleme"] == {} and r["inceleme_deneme"] == 0
