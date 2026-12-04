"""Panel: kaydetme sonucunu sağ altta bilgi kutusuyla söyler; seçili firma artık yoksa sessiz kalmaz, Firmalar ekranına yönlendirir."""
from tests.test_cok_firma import sistem  # noqa: F401


def test_silinen_firmada_kalan_oturum_yonlendirilir(sistem):
    yon = sistem.yon
    assert yon.post("/yonetim/firmalar/b-gida/gec").status_code == 200
    assert yon.get("/panel/veri").status_code == 200
    assert yon.post("/yonetim/firmalar/b-gida/durum", json={"durum": "durduruldu"}).status_code == 200
    assert yon.get("/yonetim/firmalar/b-gida/disa-aktar").status_code == 200
    assert yon.post("/yonetim/firmalar/b-gida/sil", json={"onay_adi": "B Gıda", "onay": "KALICI"}).status_code == 200
    for r in (yon.get("/panel/veri"), yon.post("/panel/firma", json={"firma_adi": "X"})):
        assert r.status_code == 409 and r.json()["git"] == "/yonetim" and r.json()["hata"]
    assert yon.get("/panel", follow_redirects=False).headers["location"] == "/yonetim"
