"""Tek giriş, iki panel: kart ekranı, sesli panelin kapısı ve sesli veritabanı kapalıyken Yazılı'nın çalışması.

Sesli veri katmanı sahte (iki firmanın siparişi bellekte); giriş, rol, firma eşleştirmesi ve form anahtarı gerçek."""
import re
import time
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.sesli import db, panel, panel_veri, telefon
from tests.test_cok_firma import _giris, sistem  # noqa: F401 (sistem: fixture)
from tests.test_panel_v2_uclar import _panel_adresleri

YOK = "Paketinizde yok. Açtırmak için Orkeflow&#39;a yazın."
A, B = 11, 22   # sesli veritabanındaki firma numaraları


def _satir(no, durum="yeni"):
    return {"no": no, "saat": "10:05", "tarih": "26.12", "bayi_ad": "Market " + no, "bayi_kod": "B1", "kalem_sayisi": 1, "toplam": 10,
            "durum": durum, "numara_dogrulandi": True}


@pytest.fixture
def sesli(monkeypatch):
    """A'nın ve B'nin birer sesli siparişi."""
    kayit = {A: {"TZ-A": "yeni"}, B: {"TZ-B": "yeni"}}
    gecmis = []

    @contextmanager
    def baglanti():
        yield object()

    def siparis(c, f, no):
        if no not in kayit[f]:
            return None
        d = kayit[f][no]
        return _satir(no, d) | {"id": 1, "notu": None, "cagri_id": None, "yetkili": None, "telefon": None, "adres": None, "bolge": None,
                                "kalemler": [], "ozet": None, "hareketler": [], "sonraki": panel_veri.GECISLER.get(d, ())}

    def degistir(c, f, no, yeni, kim):
        if no not in kayit[f]:
            raise panel_veri.DurumHatasi("Sipariş bulunamadı.")
        eski, kayit[f][no] = kayit[f][no], yeni
        gecmis.append((f, no, yeni, kim))
        return {"no": no, "eski": eski, "yeni": yeni}

    for m in (db, panel):
        monkeypatch.setattr(m, "baglanti", baglanti)
    for ad, is_ in {"firmalar": lambda c: [{"id": A, "kisa_ad": "a", "ad": "A Sesli"}, {"id": B, "kisa_ad": "b", "ad": "B Sesli"}],
                    "yeni_sayisi": lambda c, f: list(kayit[f].values()).count("yeni"),
                    "siparisler": lambda c, f, **k: [_satir(n, d) for n, d in kayit[f].items()],
                    "siparis": siparis, "durum_degistir": degistir, "oneri_sayisi": lambda c, f: 1,
                    "bekleyen_oneriler": lambda c, f: [],
                    "son_durum": lambda c, f: {"son_no": next(iter(kayit[f])), "yeni_sayisi": 1, "oneri": 1}}.items():
        monkeypatch.setattr(panel_veri, ad, is_)
    monkeypatch.setattr(panel.ogrenme, "oneri_karari", lambda c, f, i, onay, kim: gecmis.append((f, i, onay, kim)) or {"durum": "onaylandi"})
    return type("Sesli", (), {"kayit": kayit, "gecmis": gecmis})()


def _paneller(s, firma, yazili=True, sesli_id=None):
    return s.yon.post(f"/yonetim/firmalar/{firma}/paneller", json={"yazili": yazili, "sesli_firma_id": sesli_id})


def _kart(sayfa, ad):
    """Kartın kendisi: (tıklanır mı, içindeki yazı)."""
    e = re.search(r'<(a|div) class="secenek"(?: href="([^"]+)")?>((?:(?!</\1>).)*?<h2>' + ad + r'</h2>.*?)</\1>', sayfa, re.S)
    return e.group(2), e.group(3)


def _csrf(c, no="TZ-A"):
    return re.search(r'name="csrf" value="([^"]+)"', c.get(f"/sesli/siparis/{no}").text).group(1)


def _personel(s, rol, bolumler=()):
    """A firmasına personel ekler, geçici şifresini değiştirip girmiş istemci döner."""
    r = s.patron.post("/panel/personel", json={"ad": "Personel " + rol, "eposta": f"{rol}@a.test", "rol": rol,
                                               "bolumler": list(bolumler)})
    assert r.status_code == 200, r.text
    s.sifreler["p"] = (f"{rol}@a.test", r.json()["gecici_sifre"])
    return _giris(s, "p")


# --- dört kart durumu ---

def test_iki_urun_acik(sistem, sesli):
    assert _paneller(sistem, "a-gida", sesli_id=A).status_code == 200
    s = _giris(sistem, "a-gida").get("/secim").text
    adres, yazi = _kart(s, "Yazılı Sipariş")
    assert adres == "/panel" and "Yeni sipariş yok" in yazi
    adres, yazi = _kart(s, "Sesli Sipariş")
    assert adres == "/sesli" and "1 yeni sipariş" in yazi
    assert "A Gıda" in s and "Firma değiştir" not in s


def test_yalniz_yazili(sistem, sesli):
    c = _giris(sistem, "a-gida")
    s = c.get("/secim").text
    assert _kart(s, "Yazılı Sipariş")[0] == "/panel"
    adres, yazi = _kart(s, "Sesli Sipariş")
    assert adres is None and YOK in yazi
    assert c.get("/sesli", follow_redirects=False).headers["location"] == "/secim"
    assert c.get("/sesli/durum.json").status_code == 403


def test_yalniz_sesli_yazili_paneli_butunuyle_kapatir(sistem, sesli):
    s = sistem
    c = _giris(s, "a-gida")
    s.main.kok_depo.firma_guncelle("a-gida", kapso_numara_id=None)
    assert _paneller(s, "a-gida", yazili=False, sesli_id=A).status_code == 200
    kart = c.get("/secim").text
    assert _kart(kart, "Yazılı Sipariş")[0] is None and YOK in _kart(kart, "Yazılı Sipariş")[1]
    assert _kart(kart, "Sesli Sipariş")[0] == "/sesli" and c.get("/sesli").status_code == 200
    assert c.get("/panel", follow_redirects=False).headers["location"] == "/secim"
    denenen = 0
    for y, yol, _ in _panel_adresleri(s.main.app):
        if yol != "/panel":
            r = c.request(y, re.sub(r"\{[^}]+\}", "1", yol), follow_redirects=False)
            assert r.status_code == 403 and r.json()["hata"] == "Yazılı Sipariş paketinizde yok.", (y, yol, r.status_code, r.text[:200])
            denenen += 1
    assert denenen > 45


@pytest.mark.parametrize("bekleyen", [False, True])
def test_sesli_ulasilamiyor_yazili_calisir(sistem, sesli, monkeypatch, bekleyen):
    """Veritabanı kapalı ya da hiç cevap vermiyor: yalnız sesli kart kapanır, ekran en fazla iki saniye bekler."""
    _paneller(sistem, "a-gida", sesli_id=A)
    c = _giris(sistem, "a-gida")

    @contextmanager
    def kotu():
        if bekleyen:
            time.sleep(4)
        raise db.Ulasilamiyor("kapali")
        yield

    for m in (db, panel):
        monkeypatch.setattr(m, "baglanti", kotu)
    bas = time.monotonic()
    s = c.get("/secim").text
    assert time.monotonic() - bas < 3
    adres, yazi = _kart(s, "Sesli Sipariş")
    assert adres is None and "Şu an ulaşılamıyor" in yazi
    assert _kart(s, "Yazılı Sipariş")[0] == "/panel" and c.get("/panel").status_code == 200 and c.get("/panel/veri").status_code == 200
    if not bekleyen:
        r = c.get("/sesli")
        assert r.status_code == 503 and "ulaşılamıyor" in r.text and 'href="/secim"' in r.text
        assert c.get("/sesli/durum.json").status_code == 503


def test_saglik_sesliyi_ayri_alanda_soyler(sistem, sesli, monkeypatch):
    eski = {"durum": "ok", "veritabani": "ok", "cok_firma": True}
    ist = TestClient(sistem.main.app)
    assert ist.get("/saglik").json() == eski | {"sesli": "kapali"}
    monkeypatch.setenv("TEZGAH_DATABASE_URL", "postgresql://yok")

    @contextmanager
    def acik():
        yield type("C", (), {"run": lambda self, q: [[1]]})()
    monkeypatch.setattr(db, "baglanti", acik)
    assert ist.get("/saglik").json() == eski | {"sesli": "ok"}

    @contextmanager
    def kotu():
        raise db.Ulasilamiyor("kapali")
        yield
    monkeypatch.setattr(db, "baglanti", kotu)
    assert ist.get("/saglik").json() == eski | {"sesli": "ulasilamiyor"}


# --- giriş ve firma ---

def test_oturumsuz_giris_ister(sistem, sesli):
    c = TestClient(sistem.main.app, base_url="https://test")
    for yol in ("/secim", "/sesli", "/sesli/siparis/TZ-A", "/sesli/oneriler"):
        assert c.get(yol, follow_redirects=False).headers["location"] == "/giris", yol
    assert c.get("/sesli/durum.json").status_code == 401


def test_sifre_degismeden_kart_ve_sesli_acilmaz(sistem, sesli):
    _paneller(sistem, "a-gida", sesli_id=A)
    eposta, gecici = sistem.sifreler["a-gida"]
    c = TestClient(sistem.main.app, base_url="https://test")
    c.post("/giris", data={"eposta": eposta, "sifre": gecici})
    for yol in ("/secim", "/sesli"):
        assert c.get(yol, follow_redirects=False).headers["location"] == "/sifre"


def test_firma_digerinin_siparisini_goremez_ve_degistiremez(sistem, sesli):
    _paneller(sistem, "a-gida", sesli_id=A)
    _paneller(sistem, "b-gida", sesli_id=B)
    a, b = _giris(sistem, "a-gida"), _giris(sistem, "b-gida")
    assert "TZ-A" in a.get("/sesli").text and "TZ-B" not in a.get("/sesli").text
    assert "TZ-B" in b.get("/sesli").text
    assert a.get("/sesli/siparis/TZ-B").status_code == 404
    # adres, form ve başlıkla başka firma istemek işe yaramaz
    assert "TZ-B" not in a.get("/sesli", params={"firma_id": B, "f": "b-gida"}).text
    r = a.post("/sesli/siparis/TZ-B/durum", data={"durum": "hazirlaniyor", "csrf": _csrf(a), "firma_id": B}, follow_redirects=False)
    assert r.status_code == 409 and sesli.kayit[B]["TZ-B"] == "yeni"
    assert a.get("/sesli/durum.json", headers={"X-Firma": "b-gida"}).status_code == 409
    # B'nin form anahtarı A'da geçmez
    assert a.post("/sesli/siparis/TZ-A/durum", data={"durum": "hazirlaniyor", "csrf": _csrf(b, "TZ-B")}).status_code == 403
    assert sesli.gecmis == []


def test_yonetici_firma_degistirince_eski_sekme_islem_yapamaz(sistem, sesli):
    _paneller(sistem, "a-gida", sesli_id=A)
    _paneller(sistem, "b-gida", sesli_id=B)
    y = sistem.yon
    y.post("/yonetim/firmalar/a-gida/gec")
    s = y.get("/secim").text
    assert "A Gıda" in s and "Firma değiştir" in s
    eski = _csrf(y)
    y.post("/yonetim/firmalar/b-gida/gec")
    assert "TZ-B" in y.get("/sesli").text
    r = y.post("/sesli/siparis/TZ-B/durum", data={"durum": "iptal", "csrf": eski})
    assert r.status_code == 403 and "İşlem yapılmadı" in r.text and sesli.gecmis == []


def test_anahtarsiz_istek_reddedilir(sistem, sesli):
    _paneller(sistem, "a-gida", sesli_id=A)
    c = _giris(sistem, "a-gida")
    assert c.post("/sesli/siparis/TZ-A/durum", data={"durum": "hazirlaniyor"}).status_code == 403
    assert c.post("/sesli/oneri/3", data={"karar": "e"}).status_code == 403
    # Yazılı panelin sekme anahtarı burada geçmez
    kul = sistem.main.kok_depo.kullanici_eposta(sistem.sifreler["a-gida"][0])
    assert c.post("/sesli/oneri/3", data={"karar": "e", "csrf": sistem.main._sekme_anahtari(kul, "panel", "a-gida")}).status_code == 403
    assert sesli.gecmis == []


def test_durdurulan_firma_iki_panele_de_giremez(sistem, sesli):
    _paneller(sistem, "a-gida", sesli_id=A)
    c = _giris(sistem, "a-gida")
    assert sistem.yon.post("/yonetim/firmalar/a-gida/durum", json={"durum": "durduruldu"}).status_code == 200
    for yol in ("/secim", "/panel", "/sesli"):
        assert c.get(yol, follow_redirects=False).headers["location"] == "/giris"


def test_biten_deneme_sesliyi_kilitlemez(sistem, sesli):
    _paneller(sistem, "a-gida", sesli_id=A)
    c = _giris(sistem, "a-gida")
    sistem.main.kok_depo.firma_guncelle("a-gida", deneme_bitis="2020-01-01")
    r = c.post("/panel/firma", json={})
    assert r.status_code == 403 and "Deneme süreniz doldu" in r.json()["hata"]   # Yazılı salt okunur
    r = c.post("/sesli/siparis/TZ-A/durum", data={"durum": "hazirlaniyor", "csrf": _csrf(c)}, follow_redirects=False)
    assert r.status_code == 303 and sesli.kayit[A]["TZ-A"] == "hazirlaniyor"


# --- roller ---

@pytest.mark.parametrize("rol,bolumler,gorur,ilerletir,iptal,oneri", [
    ("firma", (), True, True, True, True),
    ("siparis", (), True, True, True, False),
    ("depo", (), True, True, False, True),
    ("izleyici", ("siparisler",), True, False, False, False),
    ("izleyici", ("urunler",), False, False, False, False),
])
def test_rollerin_izinleri(sistem, sesli, rol, bolumler, gorur, ilerletir, iptal, oneri):
    s = sistem
    _paneller(s, "a-gida", sesli_id=A)
    s.patron = _giris(s, "a-gida")
    c = _personel(s, rol, bolumler)
    liste = c.get("/sesli")
    assert liste.status_code == (200 if gorur else 403)
    assert (_kart(c.get("/secim").text, "Sesli Sipariş")[0] == "/sesli") is gorur
    assert c.get("/sesli/oneriler").status_code == (200 if oneri else 403)
    if not gorur:
        assert "yetkiniz yok" in liste.text and c.get("/sesli/durum.json").status_code == 403
        return
    assert c.get("/sesli/durum.json").json()["oneri"] == (1 if oneri else 0)
    sayfa = c.get("/sesli/siparis/TZ-A").text
    assert ('value="hazirlaniyor"' in sayfa) is ilerletir and ('value="iptal"' in sayfa) is iptal
    kul = s.main.kok_depo.kullanici_eposta(s.sifreler["p"][0])
    anahtar = s.main._sekme_anahtari(kul, "sesli", "a-gida")   # düğmeyi görmeyen de elle deneyebilir
    dene = lambda yol, **v: c.post(yol, data=v | {"csrf": anahtar}, follow_redirects=False).status_code
    assert dene("/sesli/oneri/3", karar="e") == (303 if oneri else 403)
    assert dene("/sesli/siparis/TZ-A/durum", durum="hazirlaniyor") == (303 if ilerletir else 403)
    assert dene("/sesli/siparis/TZ-A/durum", durum="iptal") == (303 if iptal else 403)
    assert all(k[-1] == "Personel " + rol for k in sesli.gecmis)   # geçmişe kişinin adı yazılır


# --- yönetim: eşleştirme ---

def test_eslestirme_kurallari(sistem, sesli):
    s = sistem
    r = s.yon.get("/yonetim/sesli-firmalar").json()["firmalar"]
    assert [(f["id"], f["bagli"]) for f in r] == [(A, None), (B, None)]
    assert _paneller(s, "a-gida", sesli_id=A).json()["paneller"] == {"yazili": True, "sesli_firma_id": A}
    assert _paneller(s, "b-gida", sesli_id=A).status_code == 422          # bir kayıt tek firmaya
    assert _paneller(s, "b-gida", sesli_id=99).status_code == 422         # olmayan kayıt
    assert _paneller(s, "b-gida", sesli_id="1 or 1").status_code == 422
    assert _paneller(s, "b-gida", yazili=False).status_code == 422        # ikisi birden kapanmaz
    assert _paneller(s, "a-gida", yazili=False, sesli_id=A).status_code == 422   # bağlı hat varken yazılı kapanmaz
    assert s.main.kok_depo.firma_al("b-gida")["sesli_firma_id"] is None
    with pytest.raises(Exception):   # kural veritabanında da var
        s.main.kok_depo.firma_guncelle("b-gida", sesli_firma_id=A)
    assert s.yon.get("/yonetim/firmalar/a-gida/detay").json()["paneller"]["sesli_firma_id"] == A
    assert any("Sesli" in e for e in s.yon.get("/yonetim/firmalar/a-gida/silme-onizleme").json()["engeller"])


def test_eslestirme_yalniz_orkeflow_yoneticisine(sistem, sesli):
    c = _giris(sistem, "a-gida")
    assert c.post("/yonetim/firmalar/a-gida/paneller", json={"yazili": True, "sesli_firma_id": B}).status_code == 403
    assert c.get("/yonetim/sesli-firmalar").status_code == 403


# --- telefon uçları aynı adreste ---

def test_telefon_uclari_bagli_ve_anahtar_ister(sistem, monkeypatch):
    @contextmanager
    def baglanti():
        yield object()
    monkeypatch.setattr(telefon, "baglanti", baglanti)
    monkeypatch.setattr(telefon, "satirlar", lambda c, q, **p: [{"id": 1, "kisa_ad": "x", "ad": "X", "arac_anahtari_ozet": telefon.anahtar_ozeti("dogru")}])
    c = TestClient(sistem.main.app)
    govde = {"message": {"type": "status-update"}}
    assert c.post("/vapi/x", json=govde).status_code == 401
    assert c.post("/vapi/x", json=govde, headers={"X-Tezgah-Anahtar": "yanlis"}).status_code == 401
    r = c.post("/vapi/x", json=govde, headers={"X-Tezgah-Anahtar": "dogru"})
    assert r.status_code == 200 and r.json() == {}
    assert c.post("/elevenlabs/cagri-sonu", json={}).status_code == 404


def test_tek_firmali_kurulumda_kart_yok(monkeypatch):
    import importlib
    for ad, d in {"COK_FIRMA": "", "DEMO_MODU": "", "PANEL_SIFRE": "p" * 20, "MUSTERI_SIFRE": "", "OTURUM_ANAHTARI": "t" * 40, "ORNEK_VERI": ""}.items():
        monkeypatch.setenv(ad, d)
    import app.main as main
    main = importlib.reload(main)
    c = TestClient(main.app, base_url="https://test")
    assert c.post("/giris", data={"sifre": "p" * 20}, follow_redirects=False).headers["location"] == "/panel"
    assert c.get("/secim", follow_redirects=False).headers["location"] == "/panel"
    assert c.get("/sesli").status_code == 404
    assert "sesli" not in c.get("/saglik").json()
