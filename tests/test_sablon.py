import importlib
import json
from datetime import datetime

from app.ayarlar import Ayar
from app.mesajlasma import GonderimHatasi, Postaci
from app.sablonlar import olusturma_govdeleri, sablon_govdesi
from tests.test_akis import BAYI, TZ, ortam, yaz  # noqa: F401  (ortam fikstürü)

TOPTANCI = "905309990000"
PENCERE = 'Kapso 422: {"error":"Cannot send non-template messages outside the 24-hour window."}'


class PencereKapali:
    """Düz mesajı 24 saat kuralıyla reddeden, şablonu kabul eden sahte gönderici."""

    def __init__(self, sablon_hatasi: str | None = None):
        self.duz, self.sablon, self.sablon_hatasi = [], [], sablon_hatasi

    def gonder(self, alici, metin, butonlar=None):
        self.duz.append((alici, metin))
        raise GonderimHatasi(PENCERE)

    def sablon_gonder(self, alici, tur, ozet, yuk):
        if self.sablon_hatasi:
            raise GonderimHatasi(self.sablon_hatasi)
        self.sablon.append((alici, tur, ozet, yuk))
        return "wamid.sablon"


class PencereAcik(PencereKapali):
    def gonder(self, alici, metin, butonlar=None):
        self.duz.append((alici, metin))
        return "wamid.duz"


def siparis_ver(asistan):
    yaz(asistan, "10 koli spagetti")
    return asistan.mesaj_isle(BAYI, "onay")


def test_pencere_kapaliysa_siparis_bildirimi_sablonla_gider_detay_dugmesi_tam_metni_getirir(ortam):
    asistan, depo, katalog, _ = ortam
    katalog.ayarlari_kaydet({"toptanci_telefon": TOPTANCI})
    g = PencereKapali()
    sonuc = Postaci(Ayar(), katalog, depo, g).ilet(siparis_ver(asistan))
    gonderilen = [s for s in sonuc if s["durum"] == "gonderildi"][0]
    assert gonderilen["sablon"] is True
    alici, tur, ozet, yuk = g.sablon[0]
    assert (alici, tur, yuk) == (TOPTANCI, "yeni_siparis", f"detay:{gonderilen['id']}")
    assert ozet["siparis_no"].startswith("SP-") and ozet["toplam"]
    tam = depo.taslak_al(gonderilen["id"])["metin"]
    assert "Spagetti" in tam

    cevap = asistan.mesaj_isle(TOPTANCI, yuk, "wamid.dugme")
    assert cevap == [{"alici": TOPTANCI, "metin": tam, "tur": "yeni_siparis", "butonlar": None, "ozet": None}]
    g2 = PencereAcik()
    Postaci(Ayar(), katalog, depo, g2).ilet(cevap)  # düğmeye basınca pencere açık: tam metin düz gider
    assert g2.duz == [(TOPTANCI, tam)] and g2.sablon == []


def test_detay_yalniz_ozeti_alan_numaraya_gider(ortam):
    asistan, depo, katalog, _ = ortam
    katalog.ayarlari_kaydet({"toptanci_telefon": TOPTANCI})
    tid = Postaci(Ayar(), katalog, depo, PencereKapali()).ilet([{"alici": None, "metin": "rapor", "tur": "icmal",
                                                                   "ozet": {"tarih": "2026-11-05"}}])[0]["id"]
    assert asistan.mesaj_isle(BAYI, f"detay:{tid}") == []
    bayi_taslagi = depo.taslak_ekle(BAYI, "bayiye özel", "bayi_cevap", "gonderildi")
    assert asistan.mesaj_isle(BAYI, f"detay:{bayi_taslagi}") == []
    assert asistan.mesaj_isle(TOPTANCI, "detay:999999") == []


def test_pencere_aciksa_sablon_kullanilmaz(ortam):
    asistan, depo, katalog, _ = ortam
    katalog.ayarlari_kaydet({"toptanci_telefon": TOPTANCI})
    g = PencereAcik()
    Postaci(Ayar(), katalog, depo, g).ilet(siparis_ver(asistan))
    assert len(g.duz) == 1 and g.sablon == []


def test_sablon_da_gitmezse_anlasilir_hata_kalir(ortam):
    _, depo, katalog, _ = ortam
    katalog.ayarlari_kaydet({"toptanci_telefon": TOPTANCI})
    p = Postaci(Ayar(), katalog, depo, PencereKapali("Kapso 403: sandbox"))
    s = p.ilet([{"alici": None, "metin": "rapor", "tur": "icmal", "ozet": {"tarih": "2026-11-05"}}])[0]
    assert s["durum"] == "hata" and s["hata"].startswith("Alıcı son 24 saatte") and "sandbox" in s["hata"]
    # özeti olmayan eski taslak şablona çevrilemez
    eski = depo.taslak_ekle(TOPTANCI, "eski rapor", "icmal", "hata")
    s = p.taslak_gonder(eski)
    assert s["durum"] == "hata" and "yeniden gönderebilirsiniz" in s["hata"]


def test_bayi_cevabi_pencere_kapaliysa_sablona_cevrilmez(ortam):
    _, depo, katalog, _ = ortam
    g = PencereKapali()
    tid = depo.taslak_ekle(BAYI, "merhaba", "bayi_cevap", "bekliyor")
    assert Postaci(Ayar(), katalog, depo, g).taslak_gonder(tid)["durum"] == "hata"
    assert g.sablon == []


def test_sablon_govdesi_satir_sonu_tasimaz_ve_tanimlar_eslesir():
    g = sablon_govdesi(TOPTANCI, "yeni_siparis", {"siparis_no": "SP-1", "bayi": "A\nB\t  C", "toplam": "10,00"}, "detay:7")
    t = g["template"]
    assert t["name"] == "yeni_siparis_ozet" and t["language"] == {"code": "tr"}
    govde, dugme = t["components"]
    assert [p["text"] for p in govde["parameters"]] == ["SP-1", "A B C", "10,00"]
    assert dugme["parameters"] == [{"type": "payload", "payload": "detay:7"}]
    for tanim in olusturma_govdeleri():
        metin = tanim["components"][0]["text"]
        for p in tanim["components"][0]["example"]["body_text_named_params"]:
            assert "{{" + p["param_name"] + "}}" in metin
        assert not metin.startswith("{{") and not metin.endswith("}}")  # Meta: değişkenle başlayıp bitemez


def test_icmal_ozeti_ve_sablon_sutunu_kalici(ortam):
    asistan, depo, *_ = ortam
    siparis_ver(asistan)
    r = asistan.icmal_hazirla("2026-11-05")
    assert r["siparis_sayisi"] == 1 and r["ozet"]["siparis_sayisi"] == "1" and "Sipariş sayısı: 1" in r["metin"]
    tid = depo.taslak_ekle(TOPTANCI, r["metin"], "icmal", "hata", ek=r["ozet"])
    assert depo.taslak_al(tid)["ek"] == r["ozet"]


def test_siparis_yoksa_gun_sonu_raporu_gitmez_elle_istenirse_gider(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("GONDERIM_YOLU", "meta")
    monkeypatch.setenv("WHATSAPP_TOKEN", "")
    import app.main as main
    main = importlib.reload(main)
    main.asistan._simdi = lambda: datetime(2026, 11, 5, 19, 0, tzinfo=TZ)
    giden = []
    monkeypatch.setattr(main.postaci, "ilet", lambda c: giden.append(c) or [])
    assert main.icmal_kontrol() is None and giden == []
    assert main.depo.log_var_mi("icmal", "2026-11-05")  # aynı gün yeniden denemez
    assert main.icmal_kontrol(zorla=True)["metin"]
    assert giden[0][0]["tur"] == "icmal" and giden[0][0]["ozet"]["siparis_sayisi"] == "0"
    assert json.dumps(giden)  # özet JSON'a yazılabilir
