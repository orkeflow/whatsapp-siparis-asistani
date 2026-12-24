"""Olağan dışı miktar teyidi ve personel kontrolü (son kontrol toptancının personelinde)."""
import importlib
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.akis import Asistan
from app.depo import Depo
from app.katalog import Katalog, ornek_veri_yukle
from tests.test_gecmis_yz import SahteYZ, yorum

TZ = ZoneInfo("Europe/Istanbul")
BAYI = "905301110004"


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
    saat = Saat(datetime(2026, 11, 5, 11, 0, tzinfo=TZ))
    urun = dict(katalog.urun("MAK-SPG")); urun["stok"] = 5000  # stok sorusu teyidin önüne geçmesin
    depo.urun_kaydet(urun); katalog.yenile()
    return Asistan(katalog, depo, simdi=saat), depo, katalog, saat


def yaz(a, metin):
    return "\n".join(c["metin"] for c in a.mesaj_isle(BAYI, metin) if c["tur"] == "bayi_cevap")


def gecmis_50(a, saat):
    yaz(a, "50 koli spagetti")
    yaz(a, "ONAY")
    saat.an = datetime(2026, 11, 6, 11, 0, tzinfo=TZ)


def test_fazla_miktarda_onaydan_once_sorulur(ortam):
    a, depo, katalog, saat = ortam
    gecmis_50(a, saat)
    cevap = yaz(a, "500 koli spagetti")
    assert "500 koli" in cevap and "50 koli" in cevap
    assert "Toplam" not in cevap  # özet değil, teyit sorusu
    cevap = yaz(a, "1")
    assert "Spagetti" in cevap and "500 koli" in cevap and "Toplam" in cevap


def test_ikinci_secenek_miktari_yeniden_sorar_ve_yerine_koyar(ortam):
    a, _, _, saat = ortam
    gecmis_50(a, saat)
    yaz(a, "500 koli spagetti")
    yaz(a, "2")
    cevap = yaz(a, "50")
    assert ": 50 koli" in cevap and ": 500 koli" not in cevap and ": 550 koli" not in cevap


def test_bayi_yeni_miktari_dogrudan_yazabilir(ortam):
    a, _, _, saat = ortam
    gecmis_50(a, saat)
    yaz(a, "500 koli spagetti")
    cevap = yaz(a, "50 koli")
    assert "Toplam" in cevap and "500 koli" not in cevap and ": 50 koli" in cevap


def test_sifir_kalemi_cikarir(ortam):
    a, _, _, saat = ortam
    gecmis_50(a, saat)
    yaz(a, "500 koli spagetti, 2 koli çay")
    cevap = yaz(a, "0")
    assert "Toplam" in cevap and "Çay" in cevap and "Spagetti" not in cevap


def test_normal_miktar_sorulmaz_ve_gecmis_yoksa_sorulmaz(ortam):
    a, _, _, saat = ortam
    assert "Toplam" in yaz(a, "500 koli spagetti")  # hiç geçmiş yok
    yaz(a, "İPTAL")
    gecmis_50(a, saat)
    assert "Toplam" in yaz(a, "120 koli spagetti")  # 3 katı geçmiyor


def test_yapay_zeka_teyit_cevabini_anlar(ortam):
    a, depo, katalog, saat = ortam
    gecmis_50(a, saat)
    b = Asistan(katalog, depo, simdi=saat, yz=SahteYZ({
        "500 koli spagetti": yorum(kalemler=[{"aranan": "spagetti", "miktar": 500, "birim": "koli"}]),
        "yok abi 50 olacaktı": yorum(niyet="soru_cevabi", miktar_duzeltme=50),
    }))
    assert "Toplam" not in yaz(b, "500 koli spagetti")
    cevap = yaz(b, "yok abi 50 olacaktı")
    assert ": 50 koli" in cevap and ": 500 koli" not in cevap


def test_teyitli_siparis_kontrole_duser_bildirimde_isaretli(ortam):
    a, depo, _, saat = ortam
    gecmis_50(a, saat)
    yaz(a, "500 koli spagetti")
    yaz(a, "1")
    hepsi = a.mesaj_isle(BAYI, "ONAY")
    bayiye = next(c["metin"] for c in hepsi if c["tur"] == "bayi_cevap")
    bildirim = next(c["metin"] for c in hepsi if c["tur"] == "yeni_siparis")
    assert "kontrol" in bayiye.lower()
    assert "Olağan dışı miktar" in bildirim and "500 koli" in bildirim
    s = depo.siparisler(gun="2026-11-06")[0]
    assert s["durum"].startswith("kontrol_bekliyor")
    assert s["kalemler"][0].get("olagan_disi")


def test_kontrol_kapaliyken_eski_davranis(ortam):
    a, depo, katalog, _ = ortam
    katalog.ayarlari_kaydet({"personel_kontrolu": "kapali"})
    yaz(a, "5 koli spagetti")
    yaz(a, "ONAY")
    assert depo.siparisler(gun="2026-11-05")[0]["durum"] == "yeni"


# ------------------------------------------------------------- panel kararı
@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ORNEK_VERI", "evet")
    monkeypatch.setenv("PANEL_SIFRE", "yonetici-sifre")
    monkeypatch.setenv("MUSTERI_SIFRE", "musteri-sifre")
    monkeypatch.setenv("TEST_UCU_ACIK", "evet")
    import app.main as main
    main = importlib.reload(main)
    giden = []
    monkeypatch.setattr(main.postaci, "_gonder_ve_kaydet", lambda alici, metin, tur, *a, **k: giden.append((alici, metin, tur)) or {})
    # personel kararı haberi sipariş işlemiyle birlikte taslağa yazılır, işlem bitince buradan gönderilir
    monkeypatch.setattr(main.postaci, "taslak_gonder", lambda tid: (lambda t: giden.append((t["alici"], t["metin"], t["tur"])) or {})(main.depo.taslak_al(tid)))
    c = TestClient(main.app, base_url="https://test")
    c.post("/giris", data={"sifre": "musteri-sifre"})
    return c, main, giden


def siparis_ac(main):
    main.asistan.mesaj_isle(BAYI, "5 koli spagetti")
    main.asistan.mesaj_isle(BAYI, "ONAY")
    return main.depo.siparisler()[0]["siparis_no"]


def test_personel_onaylar_bayiye_dogrudan_haber_gider(istemci):
    c, main, giden = istemci
    no = siparis_ac(main)
    r = c.post(f"/panel/siparis/{no}/karar", json={"karar": "onay"})
    assert r.status_code == 200, r.text
    assert main.depo.siparisler()[0]["durum"].startswith("hazirlaniyor")
    assert any(a == BAYI and no in m and t == "personel_karari" for a, m, t in giden)
    assert c.post(f"/panel/siparis/{no}/karar", json={"karar": "onay"}).status_code == 409  # ikinci karar yok


def test_personel_reddeder_sebep_zorunlu_stok_geri(istemci):
    c, main, giden = istemci
    stok = main.katalog.urun("MAK-SPG")["stok"] if main.katalog.urun("MAK-SPG") else None
    no = siparis_ac(main)
    assert c.post(f"/panel/siparis/{no}/karar", json={"karar": "ret", "sebep": ""}).status_code == 422
    assert c.post(f"/panel/siparis/{no}/karar", json={"karar": "ret", "sebep": "500 değil 50 olacaktı herhalde"}).status_code == 200
    assert main.depo.siparisler()[0]["durum"] == "iptal"
    assert any(a == BAYI and "500 değil 50" in m for a, m, t in giden)
    if stok is not None:
        main.katalog.yenile()
        assert main.katalog.urun("MAK-SPG")["stok"] == stok


def test_stok_sorusuna_yeni_miktar_yazilabilir(ortam):
    a, depo, katalog, _ = ortam
    urun = dict(katalog.urun("MAK-SPG")); urun["stok"] = 200
    depo.urun_kaydet(urun); katalog.yenile()
    assert "stokta" in yaz(a, "300 koli spagetti")  # geçmiş yok: teyit değil stok sorusu
    cevap = yaz(a, "100 koli")
    assert ": 100 koli" in cevap and "Toplam" in cevap


# --------------------------------------------------------- personel düzeltmesi
def test_personel_miktari_duzeltir_toplam_stok_ve_bildirim(istemci):
    c, main, giden = istemci
    stok = main.katalog.urun("MAK-SPG")["stok"]
    no = siparis_ac(main)  # 5 koli spagetti
    s = main.depo.siparisler()[0]
    r = c.post(f"/panel/siparis/{no}/duzelt", json={"kalemler": [{"kod": "MAK-SPG", "miktar": 3}]})
    assert r.status_code == 200, r.text
    s2 = main.depo.siparisler()[0]
    k = s2["kalemler"][0]
    assert k["miktar"] == 3 and k["personel_duzeltti"] == 5
    assert abs(s2["ara_toplam"] - s["ara_toplam"] * 3 / 5) < 0.01
    assert abs(s2["toplam"] - round(s2["ara_toplam"] - s2["ara_toplam"] * s["iskonto_orani"] / 100, 2)) < 0.01
    main.katalog.yenile()
    assert main.katalog.urun("MAK-SPG")["stok"] == stok - 3  # 2 koli stoğa döndü
    c.post(f"/panel/siparis/{no}/karar", json={"karar": "onay"})
    mesaj = next(m for a, m, t in giden if t == "personel_karari")
    assert "3 koli" in mesaj and "5 koli yazmıştınız" in mesaj


def test_duzeltme_sinirlari(istemci):
    c, main, _ = istemci
    no = siparis_ac(main)
    assert c.post(f"/panel/siparis/{no}/duzelt", json={"kalemler": [{"kod": "MAK-SPG", "miktar": 999999}]}).status_code == 422
    assert c.post(f"/panel/siparis/{no}/duzelt", json={"kalemler": [{"kod": "MAK-SPG", "miktar": 0}]}).status_code == 422
    assert c.post(f"/panel/siparis/{no}/duzelt", json={"kalemler": [{"kod": "YOK-KOD", "miktar": 1}]}).status_code == 422
    c.post(f"/panel/siparis/{no}/karar", json={"karar": "onay"})
    assert c.post(f"/panel/siparis/{no}/duzelt", json={"kalemler": [{"kod": "MAK-SPG", "miktar": 2}]}).status_code == 409
