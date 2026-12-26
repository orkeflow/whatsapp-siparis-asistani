from app.sesli.metin import sade, telefon
from app.sesli.arama import eslesme_turu


def test_sade_turkce_ve_birim():
    assert sade("Ayçiçek Yağı 5 LT") == "aycicek yagi 5 l"
    assert sade("İSPANAK 1,5 Kilo") == "ispanak 1.5 kg"
    assert sade("ŞEKER 5kg") == "seker 5 kg"
    assert sade("Pet Su 500 Mililitre") == "pet su 500 ml"


def test_sade_soylenen_sayilar():
    assert sade("beş litrelik yağ") == "5 l yag"
    assert sade("litrelik sıvı yağ") == "1 l sivi yag"
    assert sade("yirmi beş kiloluk un") == "25 kg un"
    assert sade("bir buçuk litrelik su") == "1.5 l su"
    assert sade("yarım litre su") == "0.5 l su"
    assert sade("otuzlu yumurta") == "30 yumurta"
    assert sade("beşlik yağ") == "5 yag"
    assert sade("Ayçiçek Yağı 5 L") == "aycicek yagi 5 l"
    assert sade("on iki koli kola") == "12 koli kola"


def test_telefon():
    assert telefon("0555 000 00 01") == "+905550000001"
    assert telefon("+90 555 000 00 01") == "+905550000001"
    assert telefon("5550000001") == "+905550000001"
    assert telefon("00905550000001") == "+905550000001"
    assert telefon("12345") is None
    assert telefon(None) is None


def test_eslesme_turu():
    assert eslesme_turu([]) == "bulunamadi"
    assert eslesme_turu([0.3, 0.2]) == "bulunamadi"
    assert eslesme_turu([0.8, 0.5]) == "kesin"
    assert eslesme_turu([0.8, 0.72]) == "belirsiz"
    assert eslesme_turu([0.5, 0.3]) == "belirsiz"
