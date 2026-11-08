import sqlite3

from app.ayarlar import Ayar
from app.depo import Depo
from app.mesajlasma import Postaci, gelen_mesajlar, govdeler, kapso_gelen_mesajlar
from tests.test_akis import BAYI, ortam, yaz  # noqa: F401  (ortam fikstürü)


def ozet_dugmeleri(asistan, metin):
    c = asistan.mesaj_isle(BAYI, metin)[0]
    assert c["butonlar"]["tur"] == "buton"
    onay, iptal = (s["id"] for s in c["butonlar"]["secenekler"])
    assert onay.startswith("onay:") and iptal.startswith("iptal:")
    return onay, iptal


def test_ozet_dugmesiyle_onay_ve_ikinci_basista_siparis_acilmaz(ortam):
    asistan, depo, *_ = ortam
    onay, _ = ozet_dugmeleri(asistan, "10 koli spagetti")
    assert "Sipariş numaranız" in yaz(asistan, onay)[0]
    ikinci = yaz(asistan, onay)[0]
    assert "eski bir mesaja" in ikinci and "Onay bekleyen" in ikinci
    assert len(depo.siparisler(gun="2026-11-05")) == 1


def test_sepet_degisince_eski_ozetin_onayi_gecmez(ortam):
    asistan, depo, *_ = ortam
    eski, _ = ozet_dugmeleri(asistan, "10 koli spagetti")
    yeni, _ = ozet_dugmeleri(asistan, "2 koli nohut")
    assert eski != yeni
    c = asistan.mesaj_isle(BAYI, eski)[0]
    assert "eski bir mesaja" in c["metin"] and "Nohut" in c["metin"]
    assert c["butonlar"]["secenekler"][0]["id"] == yeni  # güncel özet yeniden, güncel düğmeyle gelir
    assert depo.siparisler(gun="2026-11-05") == []
    yaz(asistan, yeni)
    assert len(depo.siparisler(gun="2026-11-05")[0]["kalemler"]) == 2


def test_iptal_dugmesi_sepeti_siler(ortam):
    asistan, depo, *_ = ortam
    _, iptal = ozet_dugmeleri(asistan, "10 koli spagetti")
    assert "iptal edildi" in yaz(asistan, iptal)[0]
    assert depo.konusma_al(BAYI)[0] == "BOS"
    assert "eski bir mesaja" in yaz(asistan, iptal)[0]  # sepet yokken ikinci basış bir şey silmez


def test_secim_sorusu_liste_ile_cevaplanir(ortam):
    asistan, depo, *_ = ortam
    c = asistan.mesaj_isle(BAYI, "10 koli makarna")[0]
    assert c["butonlar"]["tur"] == "liste"
    assert [s["id"] for s in c["butonlar"]["secenekler"]] == ["1", "2", "3", "0"]
    assert all(len(s["baslik"]) <= 24 and len(s["aciklama"]) <= 72 for s in c["butonlar"]["secenekler"])
    assert c["butonlar"]["secenekler"][0]["aciklama"] == "Makarna Burgu 500 g (koli)"
    yaz(asistan, "1")  # liste seçimi rakam olarak işlenir
    assert depo.konusma_al(BAYI)[0] == "ONAY"


def test_kisa_secenekler_dugme_uzunlar_liste():
    from app.akis import Asistan
    kisa = Asistan._soru_mesaji({"metin": "?", "secenekler": [{"etiket": "Un (çuval)"}]})
    assert kisa["butonlar"] == {"tur": "buton", "secenekler": [{"id": "1", "baslik": "1) Un (çuval)"},
                                                               {"id": "0", "baslik": "0) Bu kalemi çıkar"}]}
    uzun = Asistan._soru_mesaji({"metin": "?", "secenekler": [{"etiket": "Yerine 5 koli Nohut 1 kg (780 TL)"}]})
    assert uzun["butonlar"]["tur"] == "liste"
    assert "butonlar" not in Asistan._soru_mesaji({"metin": "?", "secenekler": [{"etiket": "x"}] * 10})


def test_miktar_sorusunda_dugme_yok(ortam):
    asistan, *_ = ortam
    c = asistan.mesaj_isle(BAYI, "spagetti")[0]
    assert c["butonlar"] is None


def test_gonderim_govdeleri():
    assert govdeler("90", "merhaba") == [{"messaging_product": "whatsapp", "to": "90", "type": "text",
                                          "text": {"preview_url": False, "body": "merhaba"}}]
    b = {"tur": "buton", "secenekler": [{"id": "onay:ab", "baslik": "Onayla"}, {"id": "iptal:ab", "baslik": "İptal"}]}
    g, = govdeler("90", "özet", b)
    assert g["type"] == "interactive" and g["interactive"]["type"] == "button"
    assert g["interactive"]["action"]["buttons"][0]["reply"] == {"id": "onay:ab", "title": "Onayla"}
    l = {"tur": "liste", "secenekler": [{"id": str(i), "baslik": f"{i}) ürün", "aciklama": "uzun ad"} for i in range(5)]}
    g, = govdeler("90", "soru", l)
    assert g["interactive"]["type"] == "list" and len(g["interactive"]["action"]["sections"][0]["rows"]) == 5
    uzun = govdeler("90", "x" * 1500, b)
    assert [g["type"] for g in uzun] == ["text", "interactive"]
    assert uzun[0]["text"]["body"] == "x" * 1500 and len(uzun[1]["interactive"]["body"]["text"]) < 1024


def test_gelen_dugme_cevabi_kimligiyle_okunur():
    m = {"from": "905301110001", "id": "wamid.B", "type": "interactive",
         "interactive": {"type": "button_reply", "button_reply": {"id": "onay:abc123", "title": "Onayla"}}}
    assert gelen_mesajlar({"entry": [{"changes": [{"value": {"messages": [m]}}]}]})[0]["metin"] == "onay:abc123"
    k = {**m, "interactive": {"type": "list_reply", "list_reply": {"id": "2", "title": "2) Burgu"}}, "kapso": {"direction": "inbound"}}
    assert kapso_gelen_mesajlar({"message": k})[0]["metin"] == "2"


class SahteGonderici:
    def __init__(self):
        self.giden = []

    def gonder(self, alici, metin, butonlar=None):
        self.giden.append((alici, metin, butonlar))
        return "wamid.sahte"


def test_taslak_dugmeleri_saklar_ve_gonderirken_iletir(ortam):
    asistan, depo, katalog, _ = ortam
    g = SahteGonderici()
    p = Postaci(Ayar(), katalog, depo, g)
    tid = p.ilet(asistan.mesaj_isle(BAYI, "10 koli spagetti"))[0]["id"]
    t = depo.taslaklar("bekliyor")[0]
    assert t["butonlar"]["secenekler"][0]["baslik"] == "Onayla"
    assert p.taslak_gonder(tid)["durum"] == "gonderildi"
    assert g.giden[0][2] == t["butonlar"]


def test_icmal_iptal_siparisi_saymaz(ortam):
    asistan, depo, *_ = ortam
    yaz(asistan, "10 koli spagetti"); yaz(asistan, "onay")
    yaz(asistan, "3 koli spagetti", tel="905301110002"); yaz(asistan, "onay", tel="905301110002")
    depo.siparis_durum_degistir(depo.siparisler(gun="2026-11-05")[0]["siparis_no"], "iptal")
    assert "Sipariş sayısı: 1" in asistan.icmal("2026-11-05")


def test_eski_veritabanina_dugme_sutunu_eklenir(tmp_path):
    yol = tmp_path / "eski.db"
    con = sqlite3.connect(yol)
    con.execute("CREATE TABLE taslaklar (id INTEGER PRIMARY KEY AUTOINCREMENT, tarih TEXT NOT NULL, alici TEXT NOT NULL,"
                " metin TEXT NOT NULL, tur TEXT NOT NULL, durum TEXT NOT NULL, hata TEXT)")
    con.commit(); con.close()
    depo = Depo(f"sqlite:///{yol}")
    tid = depo.taslak_ekle("90", "m", "bayi_cevap", "bekliyor", {"tur": "buton", "secenekler": []})
    assert depo.taslak_al(tid)["butonlar"] == {"tur": "buton", "secenekler": []}


def test_onaylanan_siparis_toptanciya_bildirilir_ve_onay_beklemez(ortam):
    asistan, depo, katalog, _ = ortam
    katalog.ayarlari_kaydet({"toptanci_telefon": "905309990000"})
    g = SahteGonderici()
    p = Postaci(Ayar(), katalog, depo, g)
    yaz(asistan, "10 koli spagetti")
    cevaplar = asistan.mesaj_isle(BAYI, "onay")
    bildirim = [c for c in cevaplar if c["tur"] == "yeni_siparis"][0]
    assert bildirim["alici"] is None and "Spagetti" in bildirim["metin"] and "SP-" in bildirim["metin"]
    p.ilet(cevaplar)
    assert [a for a, *_ in g.giden] == ["905309990000"]  # bayi cevabı "onay" modunda taslakta bekler
    assert [t["tur"] for t in depo.taslaklar("bekliyor")] == ["bayi_cevap"]


def test_icmal_onay_modunda_dogrudan_gider(ortam):
    _, depo, katalog, _ = ortam
    katalog.ayarlari_kaydet({"toptanci_telefon": "905309990000"})
    g = SahteGonderici()
    Postaci(Ayar(), katalog, depo, g).ilet([{"alici": None, "metin": "rapor", "tur": "icmal"}])
    assert g.giden[0][:2] == ("905309990000", "rapor")


def test_rapor_numarasi_yoksa_siparis_bildirimi_atlanir(ortam):
    asistan, depo, katalog, _ = ortam
    p = Postaci(Ayar(YONETICI_TELEFON=""), katalog, depo, SahteGonderici())
    yaz(asistan, "10 koli spagetti")
    p.ilet(asistan.mesaj_isle(BAYI, "onay"))
    assert all(t["tur"] == "bayi_cevap" for t in depo.taslaklar())
