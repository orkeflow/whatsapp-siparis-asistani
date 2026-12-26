"""Manager kapısı gerçek PostgreSQL'de: ayrı bağlantılardan aynı anda gelen istekler ve satır güvenliği (RLS) altında yazma.
TEST_PG_ADMIN_URL yoksa atlanır; yalnız geliştirme sunucusuna yönlendirilir."""
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import manager_kapisi
from app.depo import Depo
from tests.test_rls_postgres import _ham, pytestmark, rls  # noqa: F401  (fikstür ve atlama kuralı)

K = "m-1:tezgah_yazili"


def _istemci(uygulama, posta=None):
    """Kendi veritabanı bağlantısı olan ayrı bir sunucu gibi."""
    kok = Depo.__new__(Depo)
    from app.depo import _Baglanti
    kok._b, kok.firma_id = _Baglanti(uygulama, True), None
    app = FastAPI()

    async def govde(request):
        return await request.json()
    app.include_router(manager_kapisi.yonlendirici(manager_kapisi.Baglanti(
        yetki=lambda: None, ayar=SimpleNamespace(PANEL_ADRESI="https://t", SAAT_DILIMI="Europe/Istanbul"), kok_depo=kok,
        postane=posta, baglamlar=SimpleNamespace(unut=lambda f: None), abonelik=lambda f: {"plan": f["plan"]}, bitis_ani=lambda b: None,
        simdi=datetime.now, govde=govde, test_firmasi="orkeflow-test", deneme_saat=336)))
    return TestClient(app), kok


@pytest.fixture
def sunucular(rls):  # noqa: F811
    _, uygulama, _ = rls
    posta = SimpleNamespace(hazir=True, giden=[])
    posta.gonder = lambda *a: posta.giden.append(a)
    l = [_istemci(uygulama, posta) for _ in range(5)]
    yield SimpleNamespace(c=[c for c, _ in l], kok=l[0][1], posta=posta)
    for _, k in l:
        k._b.con.close()


def _birlikte(s, uc, govdeler):
    sonuc, kapi = [], threading.Barrier(len(govdeler))

    def is_(i, g):
        kapi.wait()
        sonuc.append(s.c[i % len(s.c)].post("/ic/bot-yoneticisi/" + uc, json=g))
    t = [threading.Thread(target=is_, args=x) for x in enumerate(govdeler)]
    [x.start() for x in t]; [x.join() for x in t]
    return sonuc


def test_yirmi_es_zamanli_istek_tek_firma_acar_tek_mail_gider(sunucular):
    s = sunucular
    g = {"anahtar": K, "ad": "Özdemir", "yetkili": "Ali", "eposta": "ali@x.test", "kod": "ORK-000001"}
    r = _birlikte(s, "firma-olustur", [g] * 20)
    assert {x.status_code for x in r} == {200} and {x.json()["id"] for x in r} == {"ork-000001"}
    assert len(s.kok._calistir("SELECT id FROM firmalar WHERE manager_anahtari = ?", (K,), getir="hepsi")) == 1
    assert len(s.kok.kullanicilar(firma_id="ork-000001")) == 1 and s.kok.firma("ork-000001").ayarlar()["firma_adi"] == "Özdemir"
    r = _birlikte(s, "giris-bilgisi", [{"anahtar": K, "yeniden": True}] * 10)
    assert len(s.posta.giden) == 1 and {x.status_code for x in r} <= {200, 429}
    # eşzamanlı sürümler: hangi sırayla gelirse gelsin en yeni hal kalır
    an = datetime.now(timezone.utc).replace(microsecond=0)
    l = {"tur": "yillik", "baslangic": an.isoformat(), "bitis": (an + timedelta(days=365)).isoformat()}
    r = _birlikte(s, "hizmet", [{"anahtar": K, "surum": n, "hizmet": "aktif" if n % 2 else "durduruldu", "lisans": l} for n in range(1, 11)])
    f = s.kok.firma_al("ork-000001")
    assert {x.status_code for x in r} == {200} and f["manager_surum"] == 10 and f["hizmet_durumu"] == "durduruldu" and f["plan"] == "aktif"


def test_farkli_firmalar_ayni_eposta_ya_da_kimlik(sunucular):
    s = sunucular
    ortak = {"ad": "Firma", "eposta": "ortak@x.test", "kod": "ORK-000009"}
    r = _birlikte(s, "firma-olustur", [{**ortak, "anahtar": f"e-{n}:tezgah_yazili"} for n in range(6)])
    assert sorted(x.status_code for x in r) == [200] + [422] * 5
    r = _birlikte(s, "firma-olustur", [{**ortak, "anahtar": f"k-{n}:tezgah_yazili", "eposta": f"k{n}@x.test"} for n in range(6)])
    assert {x.status_code for x in r} == {200} and len({x.json()["id"] for x in r}) == 6


def test_surum_13_veritabani_kayipsiz_yukselir(rls):  # noqa: F811
    """14'ün eklediği sütunlar olmayan veritabanına eski sürümün satırları yazılır; yükseltme onlara dokunmaz."""
    _, uygulama, yonetici = rls
    con = _ham(yonetici); cur = con.cursor()
    cur.execute("DROP INDEX firmalar_manager_anahtari")
    for a in ("manager_anahtari", "hizmet_durumu", "lisans_kaynagi", "manager_surum", "giris_bilgisi", "giris_bilgisi_tarihi"):
        cur.execute(f"ALTER TABLE firmalar DROP COLUMN {a}")
    cur.execute("ALTER TABLE silinen_firmalar DROP COLUMN manager_anahtari")
    cur.execute("DELETE FROM sema_surumu WHERE surum >= 14"); cur.execute("INSERT INTO sema_surumu VALUES (13, '2026') ON CONFLICT DO NOTHING")
    cur.execute("INSERT INTO firmalar (id, ad, durum, olusturuldu, plan) VALUES ('eski', 'Eski Firma', 'aktif', '2026', 'suresiz')")
    con.commit()
    cur.execute("SELECT id, ad, durum, plan FROM firmalar ORDER BY id"); once = cur.fetchall(); con.commit()
    for _ in range(2):      # ikinci kez çalıştırmak da güvenli
        Depo(uygulama, firma_id=None, yonetici_url=yonetici, rls=True)
    cur.execute("SELECT id, ad, durum, plan FROM firmalar ORDER BY id"); assert cur.fetchall() == once
    cur.execute("SELECT manager_anahtari, hizmet_durumu, manager_surum FROM firmalar WHERE id = 'eski'")
    assert list(cur.fetchone()) == [None, "aktif", 0]
    # geri dönüş: eski sürümün yazdığı satır yeni şemada da geçer
    cur.execute("INSERT INTO firmalar (id, ad, durum, olusturuldu, plan, deneme_bitis) VALUES ('e2', 'E', 'aktif', '2026', 'baslamadi', NULL)")
    cur.execute("INSERT INTO silinen_firmalar (id, ad, silindi, yonetici, sayimlar) VALUES ('e3', 'E', '2026', 'x', '{}')")
    con.commit(); con.close()
