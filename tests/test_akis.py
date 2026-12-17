from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.akis import Asistan
from app.ayarlar import Ayar
from app.depo import Depo
from app.eslestirme import satirlara_bol, satiri_coz, urun_eslestir
from app.katalog import Katalog, ornek_veri_yukle
from app.mesajlasma import Postaci, gelen_mesajlar, imza_dogru

TZ = ZoneInfo("Europe/Istanbul")
BAYI = "905301110001"


class Saat:
    def __init__(self, an):
        self.an = an

    def __call__(self):
        return self.an


@pytest.fixture
def ortam():
    depo = Depo("sqlite:///:memory:")
    ornek_veri_yukle(depo)
    katalog = Katalog(depo)
    saat = Saat(datetime(2026, 11, 5, 11, 0, tzinfo=TZ))  # perşembe, mesai içi
    return Asistan(katalog, depo, simdi=saat), depo, katalog, saat


def yaz(asistan, metin, tel=BAYI, mid=None):
    return [c["metin"] for c in asistan.mesaj_isle(tel, metin, mid) if c["tur"] == "bayi_cevap"]


def test_satir_bolme_ve_cozme():
    assert satirlara_bol("5 koli a, 2 kasa b\n3 adet c") == ["5 koli a", "2 kasa b", "3 adet c"]
    assert satirlara_bol("Merhaba 10 koli spagetti 5 çuval un") == ["Merhaba 10 koli spagetti", "5 çuval un"]
    assert satirlara_bol("5 çuval un 50 kg") == ["5 çuval un 50 kg"]
    s = satiri_coz("2,5 kg patates")
    assert (s.miktar, s.birim, s.urun_metni) == (2.5, "kg", "patates")


def test_belirsizde_tahmin_yok(ortam):
    asistan, *_ = ortam
    e = urun_eslestir("makarna", asistan.k.urunler, "koli")
    assert e.durum == "belirsiz" and len(e.adaylar) == 3


def test_kayitsiz_numara_siparis_acmaz(ortam):
    asistan, depo, *_ = ortam
    c = yaz(asistan, "10 koli spagetti", tel="905000000000")
    assert "kayıtlı değil" in c[0]
    assert depo.bekleyen_konusmalar() == []


def test_onay_yazilmadan_kayit_yok_ve_mukerrer_engeli(ortam):
    asistan, depo, *_ = ortam
    c = yaz(asistan, "10 koli spagetti")
    assert "ONAY" in c[0] and depo.siparisler(gun="2026-11-05") == []
    c = yaz(asistan, "tamam", mid="m1")           # "tamam" onay sayılmaz
    assert depo.siparisler(gun="2026-11-05") == []
    c = yaz(asistan, "onay", mid="m2")
    assert "SP-261105-001" in c[0]
    assert yaz(asistan, "onay", mid="m2") == []    # aynı mesaj iki kez gelirse işlenmez
    c = yaz(asistan, "onay", mid="m3")
    assert "Onay bekleyen bir siparişiniz yok" in c[0]
    assert len(depo.siparisler(gun="2026-11-05")) == 1


def test_iskonto_ve_toplam(ortam):
    asistan, depo, *_ = ortam
    yaz(asistan, "10 koli spagetti")               # 3900, %5 iskonto
    yaz(asistan, "onay")
    s = depo.siparisler(gun="2026-11-05")[0]
    assert (s["ara_toplam"], s["iskonto"], s["toplam"]) == (3900, 195, 3705)


def test_stok_yok_alternatif_ve_kayit(ortam):
    asistan, depo, *_ = ortam
    c = yaz(asistan, "2 koli fiyonk")
    assert "stokta yok" in c[0] and "Burgu" in c[0]
    assert depo.stok_yok_talepler("2026-11-05")[0]["urun_kodu"] == "MAK-FYG"
    c = yaz(asistan, "1")
    assert "Makarna Burgu" in c[0] and "ONAY" in c[0]


def test_stok_yetersiz_kismi_secenek(ortam):
    asistan, *_ = ortam
    c = yaz(asistan, "30 teneke peynir")            # stok 20
    assert "stokta 20" in c[0]
    c = yaz(asistan, "1")
    assert "20 teneke" in c[0]


def test_mesai_disi_not_ve_durum(ortam):
    asistan, depo, _, saat = ortam
    asistan.k.ayarlari_kaydet({"personel_kontrolu": "kapali"})  # kontrol açıkken durum kontrol_bekliyor olur
    saat.an = datetime(2026, 11, 5, 22, 10, tzinfo=TZ)
    c = yaz(asistan, "5 koli spagetti")
    assert "sabah işleme alınacak" in c[0]
    c = yaz(asistan, "onay")
    assert "sabah işleme alınacak" in c[0]
    assert depo.siparisler(gun="2026-11-05")[0]["durum"] == "sabah_islenecek"


def test_iptal(ortam):
    asistan, depo, *_ = ortam
    yaz(asistan, "5 koli spagetti")
    assert "iptal" in yaz(asistan, "iptal")[0]
    assert depo.bekleyen_konusmalar() == []


def test_hata_yakalanir_loglanir_bildirilir(ortam, monkeypatch):
    asistan, depo, *_ = ortam
    monkeypatch.setattr(asistan, "_isle", lambda *a: 1 / 0)
    cevaplar = asistan.mesaj_isle(BAYI, "5 koli spagetti", "hata-1")
    turler = [c["tur"] for c in cevaplar]
    assert turler == ["bayi_cevap", "hata_bildirimi"]
    assert "ZeroDivisionError" in depo.son_hatalar()[0]["hata"]


def test_dev_miktar_sepete_girmez(ortam):
    """Güvenlik taraması X-33c1df2f97: stoğu takip edilmeyen ürüne yazılan dev miktar (309 haneden fazlası
    sonsuz sayı olur) sepete giriyor, toplam NaN çıkıyordu. Sunucu da menüdeki 6 hane sınırını uygular."""
    asistan, depo, katalog, _ = ortam
    depo.urun_kaydet({**depo.urun_al("MAK-SPG"), "stok": None})
    katalog.yenile()
    for miktar in ("1000000", "9" * 400):
        c = yaz(asistan, f"{miktar} koli spagetti")
        assert "ONAY" not in c[0] and "büyük" in c[0], c[0]
    yaz(asistan, "onay")
    assert depo.siparisler(gun="2026-11-05") == []


def test_numara_cakismasi_disindaki_kayit_hatasi_donguye_girmez(ortam):
    """Kayıt hatası metninde 'siparis' geçiyor diye numara çakışması sanılıp sonsuza kadar yeniden deneniyordu
    (ortak veritabanı kilidi tutulurken). Yalnız gerçek çakışma yeniden denenir."""
    import threading
    _, depo, *_ = ortam
    s = {"gun": "2026-11-05", "tarih": "2026-11-05T11:00:00", "telefon": BAYI, "bayi_adi": "X", "kalemler": [],
         "ara_toplam": 0, "iskonto_orani": 0, "iskonto": 0, "toplam": None, "durum": "yeni", "sepet_hash": "h1"}
    sonuc = []

    def kaydet():
        try:
            depo.siparis_kaydet(s)
        except Exception as e:
            sonuc.append(e)
    t = threading.Thread(target=kaydet, daemon=True)
    t.start()
    t.join(timeout=5)
    assert not t.is_alive() and sonuc, "kayıt hatası yükselmeli, döngüde kalmamalı"


def test_eksik_fiyat_uydurulmaz(ortam):
    asistan, depo, katalog, _ = ortam
    depo.urun_kaydet({**depo.urun_al("NHT-1"), "fiyat": None})
    katalog.yenile()
    c = yaz(asistan, "2 koli nohut")
    assert "eksik" in c[0]
    yaz(asistan, "onay")
    assert depo.siparisler(gun="2026-11-05")[0]["durum"].endswith("fiyat_eksik")


def test_icmal(ortam):
    asistan, *_ = ortam
    yaz(asistan, "10 koli spagetti"); yaz(asistan, "onay")
    yaz(asistan, "3 koli spagetti", tel="905301110002"); yaz(asistan, "onay", tel="905301110002")
    m = asistan.icmal("2026-11-05")
    assert "Sipariş sayısı: 2" in m and "Spagetti" in m and "Yıldız Market" in m


def test_onay_modunda_taslak_bekler(ortam):
    asistan, depo, katalog, _ = ortam
    p = Postaci(Ayar(), katalog, depo, gonderici=None)
    sonuc = p.ilet(asistan.mesaj_isle(BAYI, "5 koli spagetti"))
    assert sonuc[0]["durum"] == "bekliyor"
    assert depo.taslaklar("bekliyor")[0]["alici"] == BAYI


def test_webhook_cozme_ve_imza():
    govde = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "555"},
                                               "messages": [{"from": "905301110001", "id": "wamid.X", "type": "text", "text": {"body": "5 koli spagetti"}}]}}]}]}
    assert gelen_mesajlar(govde) == [{"telefon": "905301110001", "metin": "5 koli spagetti", "mesaj_id": "wamid.X", "tur": "text",
                                      "numara_id": "555"}]
    import hashlib, hmac
    imza = "sha256=" + hmac.new(b"sir", b"abc", hashlib.sha256).hexdigest()
    assert imza_dogru("sir", b"abc", imza) and not imza_dogru("sir", b"abd", imza)


def test_kapso_webhook_cozme_ve_imza():
    from app.mesajlasma import kapso_gelen_mesajlar, kapso_imza_dogru
    import hashlib, hmac
    tek = {"message": {"id": "wamid.1", "type": "text", "from": "905441089676", "text": {"body": "5 koli spagetti"},
                       "kapso": {"direction": "inbound"}}, "phone_number_id": "123"}
    # mesajın yazıldığı numara (phone_number_id) çok firmalı yapıda firmayı belirler
    beklenen = [{"telefon": "905441089676", "metin": "5 koli spagetti", "mesaj_id": "wamid.1", "tur": "text", "numara_id": "123"}]
    assert kapso_gelen_mesajlar(tek) == beklenen
    assert kapso_gelen_mesajlar({"type": "whatsapp.message.received", "batch": True, "data": [tek, tek]}) == beklenen * 2
    giden = {"message": {"id": "wamid.2", "type": "text", "from": "x", "text": {"body": "a"}, "kapso": {"direction": "outbound"}}}
    assert kapso_gelen_mesajlar(giden) == []
    govde = b'{"a":1}'
    imza = hmac.new(b"sir", govde, hashlib.sha256).hexdigest()
    assert kapso_imza_dogru("sir", govde, imza) and not kapso_imza_dogru("sir", b'{"a":2}', imza)
    assert not kapso_imza_dogru("", govde, imza)
