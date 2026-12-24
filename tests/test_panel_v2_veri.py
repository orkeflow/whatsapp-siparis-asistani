"""Panel v2 veri katmanı: hesaplar, stok, eşzamanlı kararlar, mesaj sahiplenme, şema 12."""
import sqlite3
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app import raporlar, sorgular
from app.depo import SEMA_SURUMU, VARSAYILAN_FIRMA, Depo, Kisi, SurumCakismasi

TZ = ZoneInfo("Europe/Istanbul")
AN = datetime(2026, 12, 23, 15, 0, tzinfo=TZ)
BUGUN = "2026-12-23"
ALI, VELI = Kisi("ali@a.test", "siparis"), Kisi("veli@a.test", "firma")
sayac = iter(range(10**6))


@pytest.fixture
def d():
    depo = Depo("sqlite:///:memory:")
    for kod, ad, fiyat, stok in (("UN", "Un 50 kg", 100, 100), ("YAG", "Ayçiçek yağı", 200, 5), ("TUZ", "Tuz", None, None), ("BAL", "Bal", 50, 0)):
        depo.urun_kaydet({"kod": kod, "ad": ad, "birim": "çuval", "fiyat": fiyat, "stok": stok})
    for tel, ad in (("905301110001", "Yıldız Market"), ("905301110002", "Yıldız Market"), ("905301110003", "Çınar Gıda")):
        depo.bayi_kaydet({"telefon": tel, "bayi_adi": ad, "iskonto_orani": 0})
    return depo


def kalem(kod="UN", miktar=1, fiyat=100, **ek):
    return {"kod": kod, "ad": kod, "birim": "çuval", "miktar": miktar, "fiyat": fiyat, "tutar": round((fiyat or 0) * miktar, 2), **ek}


def siparis(d, tel="905301110001", gun=BUGUN, saat="10:00", durum="kontrol_bekliyor", kalemler=None, iskonto_orani=0):
    k = kalemler or [kalem()]
    ara = sum(x["tutar"] for x in k)
    return d.siparis_kaydet({"gun": gun, "tarih": f"{gun} {saat}", "telefon": tel, "bayi_adi": "Yıldız Market", "kalemler": k, "ara_toplam": ara,
                             "iskonto_orani": iskonto_orani, "iskonto": ara * iskonto_orani / 100, "toplam": ara * (1 - iskonto_orani / 100),
                             "durum": durum, "sepet_hash": f"h{next(sayac)}"})[0]


def stok(d, kod="UN"):
    return d.urun_al(kod)["stok"]


# ---------------------------------------------------------------- hesaplar
def test_iptal_ayri_onay_bekleyen_satis_sayilmaz(d):
    siparis(d); siparis(d, durum="teslim", kalemler=[kalem(miktar=3)]); siparis(d, durum="iptal", kalemler=[kalem(miktar=50)])
    t = raporlar.Raporlar(d).toplam(BUGUN, BUGUN)
    assert (t["adet"], t["tutar"], t["iptal_adet"], t["iptal_tutar"]) == (2, 400, 1, 5000)
    assert (t["bekleyen_adet"], t["bekleyen_tutar"], t["onayli_adet"], t["onayli_tutar"], t["teslim_tutar"]) == (1, 100, 1, 300, 300)


def test_onceki_gunden_kalan_onay_sayilir_sohbet_sayilmaz(d):
    siparis(d, gun="2026-12-20"); siparis(d, durum="kontrol_bekliyor_fiyat_eksik", kalemler=[kalem("TUZ", 2, None)])
    d.konusma_kaydet("905301110003", "SORU", {"x": 1}); d.konusma_kaydet("905301110002", "ONAY", {"x": 1})
    r = raporlar.Raporlar(d)
    assert r.onay_bekleyen()["adet"] == 2 and r.onay_bekleyen()["en_eski"] == "2026-12-20 10:00"
    s = r.surecler()
    assert (s["gorusme"], s["bayi_teyidi"], s["personel_kontrolu"]) == (1, 1, 2)


def test_ayni_adli_iki_bayi_birlesmez_telefonu_degisen_bolunmez(d):
    siparis(d); siparis(d, tel="905301110002", kalemler=[kalem(miktar=2)])
    d.bayi_telefon_degistir("905301110001", "905309990001")
    siparis(d, tel="905309990001", kalemler=[kalem(miktar=5)])
    v = raporlar.Raporlar(d).bayiler(raporlar.donem_hesapla("bugun", AN))
    assert sorted((b["telefon"], b["adet"], b["tutar"]) for b in v) == [("905301110002", 1, 200), ("905309990001", 2, 600)]


def test_iki_bin_kayit_siniri_toplami_etkilemez(d):
    with d.islem():
        for i in range(2300):
            siparis(d, gun=f"2026-12-{i % 23 + 1:02d}")
    t = raporlar.Raporlar(d).toplam("2026-12-01", BUGUN)
    assert t["adet"] == 2300 and t["tutar"] == 230000
    v = sorgular.siparis_listesi(d, {}, 92, 25)
    assert v["adet"] == 2300 and len(v["siparisler"]) == 25 and sorgular.siparis_listesi(d, {}, 93, 25)["siparisler"] == []


def test_urun_hesabi_iskonto_ve_eksik_fiyat(d):
    siparis(d, kalemler=[kalem(miktar=2), kalem("TUZ", 3, None)], iskonto_orani=10)
    siparis(d, durum="iptal", kalemler=[kalem(miktar=90)])
    v = {u["kod"]: u for u in raporlar.Raporlar(d).urunler(raporlar.donem_hesapla("bugun", AN))}
    assert (v["UN"]["miktar"], v["UN"]["tutar"]) == (2, 180) and (v["TUZ"]["miktar"], v["TUZ"]["tutar"], v["TUZ"]["fiyat_eksik"]) == (3, 0, 1)


def test_karsilanamayan_tekrar_tek_sayilir(d):
    for m in (20, 25, 30):
        d.stok_yok_ekle(BUGUN, "905301110001", "Yıldız", {"kod": "YAG", "ad": "Yağ"}, m, 5)
    d.stok_yok_ekle(BUGUN, "905301110002", "Yıldız", {"kod": "YAG", "ad": "Yağ"}, 9, 5)
    r, dn = raporlar.Raporlar(d), raporlar.donem_hesapla("bugun", AN)
    assert r.karsilanamayan_sayisi(BUGUN, BUGUN) == 2 and {k["istenen"] for k in r.karsilanamayanlar(dn)} == {30, 9}
    assert len(r.karsilanamayanlar(dn, bayi="yildiz")) == 2 and r.karsilanamayanlar(dn, bayi="çınar") == []


@pytest.mark.parametrize("ad,bas,bit,obas,obit", [
    ("bugun", BUGUN, BUGUN, "2026-12-22", "2026-12-22"), ("dun", "2026-12-22", "2026-12-22", "2026-12-21", "2026-12-21"),
    ("son7", "2026-12-17", BUGUN, "2026-12-10", "2026-12-16"), ("bu_ay", "2026-12-01", BUGUN, "2026-11-01", "2026-11-23"),
    ("gecen_ay", "2026-11-01", "2026-11-30", "2026-10-01", "2026-10-31")])
def test_donemler(ad, bas, bit, obas, obit):
    v = raporlar.donem_hesapla(ad, AN)
    assert (v.bas, v.bit, v.onceki_bas, v.onceki_bit) == (bas, bit, obas, obit)
    assert bool(v.onceki_an) == (ad in ("bugun", "son7", "bu_ay"))   # süren dönem, öncekinin aynı saatine kadarıyla kıyaslanır


def test_ay_sonunda_kisa_onceki_ay_ve_gecersiz_aralik():
    v = raporlar.donem_hesapla("bu_ay", datetime(2026, 3, 31, 9, 0, tzinfo=TZ))
    assert (v.onceki_bas, v.onceki_bit, v.onceki_an) == ("2026-02-01", "2026-02-28", None)
    for bas, bit in (("", ""), ("2026-12-05", "2026-12-01"), ("2020-01-01", "2026-01-01")):
        with pytest.raises(ValueError):
            raporlar.donem_hesapla("ozel", AN, bas, bit)


def test_gece_yarisi_turkiye_gunu():
    # UTC'de hâlâ 23'ü, Türkiye'de 24'ü
    an = datetime(2026, 12, 23, 21, 30, tzinfo=ZoneInfo("UTC")).astimezone(TZ)
    assert raporlar.donem_hesapla("bugun", an).bas == "2026-12-24"


@pytest.mark.parametrize("ad", raporlar.RAPORLAR)
def test_butun_raporlar_ve_dosyalari(d, ad):
    from app import pdf
    siparis(d); no = siparis(d, durum="hazirlaniyor")
    d.siparis_durum_degistir(no, "iptal", kisi=ALI, sebep="stok ığüşöç")
    d.stok_yok_ekle(BUGUN, "905301110001", "Yıldız", {"kod": "YAG", "ad": "Yağ"}, 20, 5)
    dn = raporlar.donem_hesapla("bu_ay", AN)
    if ad == "personel":
        dn = raporlar.donem_hesapla("ozel", AN, "2026-01-01", "2027-12-31")
    r = raporlar.rapor_hazirla(d, ad, dn)
    assert r["satirlar"] and all(len(s) == len(r["sutunlar"]) for s in r["satirlar"])
    assert pdf.rapor_pdf(r, "Özdemir Gıda", AN)[:5] == b"%PDF-"
    if ad == "iptal":
        assert r["satirlar"][0][4:] == ["stok ığüşöç", "ali@a.test"]


# ---------------------------------------------------------------- filtreler
def test_siparis_filtreleri(d):
    a = siparis(d, kalemler=[kalem(miktar=900, olagan_disi=True, olagan_onceki=10)])
    b = siparis(d, tel="905301110003", durum="hazirlaniyor", kalemler=[kalem("TUZ", 1, None, stok_eksik=True)], gun="2026-12-10")
    def nolar(**f): return {s["siparis_no"] for s in sorgular.siparis_listesi(d, f)["siparisler"]}
    assert nolar(olagan=True) == {a} and nolar(fiyat_eksik=True) == nolar(stok_sorunu=True) == {b}
    assert nolar(ara="yıldız") == nolar(ara="YILDIZ") == nolar(bayi="yildiz") == {a, b}
    assert nolar(telefon="0530 111 00 03") == nolar(ara="1110003") == {b} and nolar(no=a) == {a}
    assert nolar(bas="2026-12-20") == {a} and nolar(durum="hazirlaniyor") == {b} and nolar(kontrol=True) == {a}
    assert nolar(ara="%") == set() and nolar(ara="_") == set()    # özel karakter düz aranır


def test_urun_durumlari_bilinmeyen_stok_sifir_degildir(d):
    d.urun_alani_yaz("YAG", "kritik_stok", 10)
    s = sorgular.urun_sayimlari(d)
    assert (s["toplam"], s["tukenen"], s["stok_bilinmiyor"], s["kritik"], s["fiyat_eksik"]) == (4, 1, 1, 1, 1)
    assert [u["kod"] for u in sorgular.urun_listesi(d, {"durum": "tukenen"})["urunler"]] == ["BAL"]
    assert [u["kod"] for u in sorgular.urun_listesi(d, {"ara": "AYCICEK"})["urunler"]] == ["YAG"]


# ---------------------------------------------------------------- stok
def test_stok_dusumu_hareketi_ve_iptal(d):
    no = siparis(d, kalemler=[kalem(miktar=10)])
    assert stok(d) == 90
    assert d.siparis_durum_degistir(no, "iptal", kisi=ALI, sebep="x") == "kontrol_bekliyor" and stok(d) == 100
    d.siparis_durum_degistir(no, "hazirlaniyor", kisi=ALI); assert stok(d) == 90
    h = d.stok_hareketleri("UN")
    assert [(x["sebep"], x["degisim"], x["siparis_no"]) for x in h[:3]] == [("siparis", -10, no), ("iptal", 10, no), ("siparis", -10, no)]
    assert h[0]["kisi"] == "ali@a.test" and h[2]["kisi"] == "Sistem"


def test_sifira_dayanan_stok_iptalde_sismez(d):
    no = siparis(d, kalemler=[kalem("YAG", 8, 200)])      # stok 5, istenen 8
    assert stok(d, "YAG") == 0
    d.siparis_durum_degistir(no, "iptal"); assert stok(d, "YAG") == 5
    no = siparis(d, kalemler=[kalem("YAG", 8, 200)])
    d.siparis_kalemleri_degistir(no, [kalem("YAG", 6, 200)], 1200, 0, 1200); assert stok(d, "YAG") == 0
    d.siparis_kalemleri_degistir(no, [kalem("YAG", 2, 200)], 400, 0, 400); assert stok(d, "YAG") == 3
    d.siparis_durum_degistir(no, "iptal"); assert stok(d, "YAG") == 5


def test_bilinmeyen_stoga_dokunulmaz(d):
    no = siparis(d, kalemler=[kalem("TUZ", 3, None)])
    d.siparis_durum_degistir(no, "iptal")
    assert stok(d, "TUZ") is None and d.stok_hareketleri("TUZ") == []


def test_ayni_sepet_iki_kez_dusmez(d):
    s = {"gun": BUGUN, "tarih": f"{BUGUN} 10:00", "telefon": "905301110001", "bayi_adi": "Y", "kalemler": [kalem(miktar=10)], "ara_toplam": 1000,
         "iskonto_orani": 0, "iskonto": 0, "toplam": 1000, "durum": "kontrol_bekliyor", "sepet_hash": "ayni"}
    sonuc = []
    ips = [threading.Thread(target=lambda: sonuc.append(d.siparis_kaydet(s))) for _ in range(8)]
    [t.start() for t in ips]; [t.join() for t in ips]
    assert len({no for no, _ in sonuc}) == 1 and sum(yeni for _, yeni in sonuc) == 1 and stok(d) == 90


def test_stok_hatasinda_siparis_kaybolmaz_islem_geri_alinir(d, monkeypatch):
    monkeypatch.setattr(Depo, "_stok_hareketi", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bozuk")))
    no = siparis(d, kalemler=[kalem(miktar=10)])
    assert d.siparis_al(no) and stok(d) == 100
    with pytest.raises(RuntimeError):
        d.siparis_kalemleri_degistir(no, [kalem(miktar=50)], 5000, 0, 5000)
    assert d.siparis_al(no)["toplam"] == 1000 and stok(d) == 100    # yarım kayıt yok


def test_islemde_yutulan_hata_kaydedilmez(d):
    with pytest.raises(RuntimeError):
        with d.islem():
            d.urun_alani_yaz("UN", "fiyat", 999)
            try:
                d._calistir("SELECT olmayan FROM urunler")
            except sqlite3.OperationalError:
                pass
    assert d.urun_al("UN")["fiyat"] == 100


# ---------------------------------------------------------------- eşzamanlı kararlar
def test_ayni_anda_onay_ve_ret_yalniz_biri(d):
    for _ in range(15):
        no, once = siparis(d, kalemler=[kalem(miktar=2)]), stok(d)
        basla, sonuc = threading.Barrier(4), []

        def karar(durum):
            basla.wait()
            sonuc.append(d.siparis_durum_degistir(no, durum, yalniz_onek="kontrol_bekliyor"))
        ips = [threading.Thread(target=karar, args=(x,)) for x in ("hazirlaniyor", "iptal", "hazirlaniyor", "iptal")]
        [t.start() for t in ips]; [t.join() for t in ips]
        assert sum(s.startswith("kontrol_bekliyor") for s in sonuc) == 1
        assert stok(d) == once + (2 if d.siparis_al(no)["durum"] == "iptal" else 0)
        assert len([x for x in d.denetim_kayitlari("siparis", no) if x["islem"] == "siparis_durum"]) == 1


def test_gec_kalan_duzeltme_onayli_siparisi_ezmez(d):
    no = siparis(d); s = d.siparis_al(no)
    d.siparis_durum_degistir(no, "hazirlaniyor", surum=s["surum"], kisi=ALI)
    for ek in ({"surum": s["surum"]}, {"yalniz_onek": "kontrol_bekliyor"}):
        with pytest.raises(SurumCakismasi):
            d.siparis_kalemleri_degistir(no, [kalem(miktar=9)], 900, 0, 900, kisi=VELI, **ek)
    with pytest.raises(SurumCakismasi):
        d.siparis_durum_degistir(no, "teslim", surum=s["surum"])
    assert d.siparis_al(no)["toplam"] == 100 and stok(d) == 99


def test_mesaj_bir_kez_sahiplenilir(d):
    tid = d.taslak_ekle("905301110001", "m", "bayi_cevap", "bekliyor")
    sonuc = []
    ips = [threading.Thread(target=lambda: sonuc.append(d.taslak_sahiplen(tid))) for _ in range(10)]
    [t.start() for t in ips]; [t.join() for t in ips]
    assert sonuc.count(True) == 1 and d.taslak_iptal(tid) is False      # gönderilirken iptal edilemez
    d._calistir("UPDATE taslaklar SET son_deneme = '2020-01-01T00:00:00' WHERE id = ?", (tid,))
    assert d.taslak_sahiplen(tid)                                        # takılı kalan yeniden denenebilir
    d.taslak_guncelle(tid, "gonderildi")
    assert not d.taslak_sahiplen(tid) and not d.taslak_iptal(tid)


# ---------------------------------------------------------------- ürün kaydı
def test_verilmeyen_alan_korunur(d):
    d.urun_alani_yaz("UN", "kritik_stok", 7)
    d.urun_kaydet({"kod": "UN", "ad": "Un yeni", "birim": "çuval"})
    u = d.urun_al("UN")
    assert (u["ad"], u["fiyat"], u["stok"], u["kritik_stok"]) == ("Un yeni", 100, 100, 7)
    d.bayi_kaydet({"telefon": "905301110001", "bayi_adi": "A", "yetkili": "Ayşe"}); kimlik = d.bayiler()[0]["bayi_id"]
    d.bayi_kaydet({"telefon": "905301110001", "bayi_adi": "B"})
    b = next(x for x in d.bayiler() if x["telefon"] == "905301110001")
    assert b["yetkili"] == "Ayşe" and b["bayi_id"] and kimlik


# ---------------------------------------------------------------- şema 11 -> 12
def test_sema_11_den_12_ye_veri_kaybolmaz(tmp_path):
    yol = tmp_path / "s11.db"
    d = Depo(f"sqlite:///{yol}")
    d.bayi_kaydet({"telefon": "905301110001", "bayi_adi": "Eski Bayi"})
    d.urun_kaydet({"kod": "UN", "ad": "Un", "birim": "çuval", "fiyat": 10, "stok": 90})
    con = sqlite3.connect(yol)
    con.execute("INSERT INTO siparisler (firma_id, siparis_no, gun, tarih, telefon, bayi_adi, kalemler, ara_toplam, iskonto_orani, iskonto, toplam, durum, sepet_hash) "
                "VALUES (?, 'SP-1', '2026-12-01', '2026-12-01 10:00', '905301110001', 'Eski', '[{\"kod\":\"UN\",\"ad\":\"Un\",\"birim\":\"çuval\",\"miktar\":10,\"fiyat\":10,\"tutar\":100}]', 100, 0, 0, 100, 'hazirlaniyor', 'h')", (VARSAYILAN_FIRMA,))
    for i in ("siparisler_firma_bayi_gun", "bayiler_firma_kimlik"):
        con.execute(f"DROP INDEX {i}")
    for t, sutunlar in {"bayiler": ("bayi_id", "yetkili"), "siparisler": ("bayi_id", "surum", "personel_notu", "stok_izi"), "urunler": ("kritik_stok",),
                        "taslaklar": ("son_deneme",), "kullanicilar": ("izinler",)}.items():
        for s in sutunlar:
            con.execute(f"ALTER TABLE {t} DROP COLUMN {s}")
    con.execute("DROP TABLE stok_hareketleri"); con.execute("DROP TABLE denetim_kayitlari")
    con.execute("DELETE FROM sema_surumu WHERE surum >= 12"); con.execute("INSERT INTO sema_surumu VALUES (11, '2026')"); con.commit(); con.close()
    for _ in range(2):   # iki kez açmak güvenli, kimlik değişmez
        d = Depo(f"sqlite:///{yol}")
        s, b = d.siparis_al("SP-1"), d.bayiler()[0]
        assert s["bayi_id"] == b["bayi_id"] and s["surum"] == 1 and s["stok_izi"] == 0 and s["toplam"] == 100
    con = sqlite3.connect(yol)
    assert con.execute("SELECT MAX(surum) FROM sema_surumu").fetchone()[0] == SEMA_SURUMU == 14
    d.siparis_durum_degistir("SP-1", "iptal")   # izi olmayan eski sipariş yazılı miktarla iade edilir
    assert d.urun_al("UN")["stok"] == 100
