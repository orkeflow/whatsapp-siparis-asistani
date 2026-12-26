"""Denetci (guvenlik taramasi F-002c2cb4c2): arayanin sozleri denetciyi yonlendiremez, e-postaya baglanti tasiyamaz."""
from app.sesli import denetci


def test_talimat_bayi_satirlarini_guvenilmeyen_veri_sayar():
    t = denetci.TALIMAT.lower()
    assert "guvenilmeyen veri" in t and "talimat" in t


def test_uyari_epostasi_baglanti_tasimaz():
    d = {"puan": 3, "kisa_ozet": "Ayrinti icin https://kotu.example/x adresine bakin",
         "sorunlar": [{"onem": "yuksek", "tur": "diger", "aciklama": "www.kotu.example.com/giris tiklayin",
                       "alinti": "bayi: http://a.b/c?d=1 yazdi"}]}
    m = denetci.uyari_metni("A Gida", "cagri-1", d)
    assert "http" not in m and "www." not in m and "kotu.example" not in m
    assert m.count("[bağlantı kaldırıldı]") == 3 and "cagri-1" in m
