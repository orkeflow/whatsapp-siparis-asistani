"""Panel v2 adresleri: yetki matrisi, firma izolasyonu, personel, önizleme, dosyalar."""
import io
import json
import threading

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import yetki
from tests.test_cok_firma import BAYI, _giris, _veri_ekle, sistem  # noqa: F401


def _siparis(s, fid, no_eki="1", durum="kontrol_bekliyor", miktar=2):
    k = [{"kod": "UN-50", "ad": "Un", "birim": "çuval", "miktar": miktar, "fiyat": 100, "tutar": 100 * miktar}]
    an = s.main._tr_simdi()
    return s.main.kok_depo.firma(fid).siparis_kaydet({"gun": f"{an:%Y-%m-%d}", "tarih": f"{an:%Y-%m-%d %H:%M}", "telefon": BAYI, "bayi_adi": fid.upper() + " Bayisi",
        "kalemler": k, "ara_toplam": 100 * miktar, "iskonto_orani": 0, "iskonto": 0, "toplam": 100 * miktar, "durum": durum, "sepet_hash": fid + no_eki})[0]


@pytest.fixture
def firma(sistem):
    """A firması: ürün, bayi, bir bekleyen sipariş ve her rolden bir personel."""
    a = _giris(sistem, "a-gida")
    _veri_ekle(a, "AAA")
    sistem.a, sistem.no, sistem.roller = a, _siparis(sistem, "a-gida"), {"firma": a}
    for rol, ek in (("siparis", {}), ("depo", {}), ("izleyici", {"bolumler": ["urunler"]})):
        r = a.post("/panel/personel", json={"ad": rol.title(), "eposta": f"{rol}@a.test", "rol": rol, **ek})
        assert r.status_code == 200, r.text
        sistem.sifreler[rol] = (f"{rol}@a.test", r.json()["gecici_sifre"])
        sistem.roller[rol] = _giris(sistem, rol)
    return sistem


# ---------------------------------------------------------------- yetki
def _panel_adresleri(app):
    def ac(liste):   # sonradan eklenen yönlendiriciler iç içe durabilir
        for r in liste:
            ic = getattr(r, "original_router", None) or (getattr(r, "router", None) if not hasattr(r, "dependant") else None)
            if ic is not None:
                yield from ac(ic.routes)
            else:
                yield r
    for r in ac(app.routes):
        yol = getattr(r, "path", "")
        if not yol.startswith("/panel") or yol.startswith("/panel/ac/"):
            continue
        adlar = [getattr(b.call, "izin_adi", None) for b in r.dependant.dependencies]
        for yontem in r.methods - {"HEAD"}:
            yield yontem, yol, next((x for x in adlar if x), None)


def test_her_panel_adresinin_izni_var(firma):
    liste = list(_panel_adresleri(firma.main.app))
    izinsiz = {yol for _, yol, i in liste if not i}
    assert len(liste) > 45 and izinsiz == {"/panel/gonderim-modu"}     # o adres yalnız Orkeflow yöneticisine açık


def test_her_rol_her_adres(firma):
    """İzni olmayan rol 403 alır ve hiçbir şey değişmez; izni olan 403 almaz."""
    denenen = 0
    for rol, c in firma.roller.items():
        izinler = yetki.izinler(rol, json.dumps(["urunler"]))
        for yontem, yol, gereken in _panel_adresleri(firma.main.app):
            if yontem != "GET" and gereken and izinler & set(gereken):
                continue   # izinli yazma işlemleri kendi testlerinde
            adres = yol.format(siparis_no=firma.no, bayi_id="x", kod="UN-50", ad="gunluk", taslak_id=1, kullanici_id=1, talep_id=1, anahtar="icmal")
            r = c.request(yontem, adres, **({"json": {}} if yontem == "POST" else {}))
            if gereken and izinler & set(gereken):
                assert r.status_code != 403 or "rapor" in yol, (rol, yontem, yol, r.text[:100])
            else:
                assert r.status_code == 403, (rol, yontem, yol, r.status_code)
            denenen += 1
    assert denenen > 100
    assert firma.main.kok_depo.firma("a-gida").siparis_al(firma.no)["durum"] == "kontrol_bekliyor"


def test_depo_fiyat_degistiremez_excelde_de(firma):
    c = firma.roller["depo"]
    assert c.post("/panel/urunler/UN-50/hizli", json={"alan": "fiyat", "deger": "1"}).status_code == 403
    assert c.post("/panel/urunler/UN-50/hizli", json={"alan": "stok", "deger": "77"}).json()["stok"] == 77
    form = {"kod": "UN-50", "ad": "AAA Un 50 kg", "birim": "çuval", "stok": "70", "eski_kod": "UN-50"}
    assert "fiyat" in c.post("/panel/urunler", json={**form, "fiyat": "5"}).json()["hatalar"]
    assert c.post("/panel/urunler", json=form).status_code == 200
    assert "fiyat" in c.post("/panel/urunler", json={"kod": "YENI", "ad": "Yeni ürün", "birim": "koli", "fiyat": "5"}).json()["hatalar"]
    dosya = c.get("/panel/urunler.xlsx").content
    assert c.post("/panel/urunler/yukle", content=dosya).status_code == 200      # fiyatı değişmemiş dosya geçer
    wb = load_workbook(io.BytesIO(dosya)); wb.active["E2"] = 1
    b = io.BytesIO(); wb.save(b)
    r = c.post("/panel/urunler/yukle", content=b.getvalue())
    assert r.status_code == 422 and "yetkiniz yok" in r.text
    u = firma.a.get("/panel/urun?kod=UN-50").json()
    assert u["fiyat"] == 100 and u["stok"] == 70


def test_depo_siparisi_yalniz_ileri_goturur(firma):
    c, a = firma.roller["depo"], firma.a
    yol = f"/panel/siparis/{firma.no}/durum"
    assert c.post(yol, json={"durum": "hazirlaniyor"}).status_code == 409       # onay bekleyen
    assert c.post(f"/panel/siparis/{firma.no}/karar", json={"karar": "onay"}).status_code == 403
    assert a.post(f"/panel/siparis/{firma.no}/karar", json={"karar": "onay"}).status_code == 200
    assert c.post(yol, json={"durum": "yolda"}).status_code == 200
    assert c.post(yol, json={"durum": "hazirlaniyor"}).status_code == 403
    assert c.post(yol, json={"durum": "iptal", "sebep": "deneme"}).status_code == 403
    assert c.post(yol, json={"durum": "teslim"}).status_code == 200


def test_izleyici_yalniz_secilen_bolumu_gorur(firma):
    c = firma.roller["izleyici"]
    v = c.get("/panel/genel").json()
    assert "stok_sayim" in v and "toplam" not in v and "son_siparisler" not in v
    assert c.get("/panel/urunler").status_code == 200 and c.get("/panel/siparisler").status_code == 403
    pid = next(p["id"] for p in firma.a.get("/panel/personel").json()["personel"] if p["rol"] == "izleyici")
    assert firma.a.post(f"/panel/personel/{pid}", json={"bolumler": []}).status_code == 422
    assert firma.a.post(f"/panel/personel/{pid}", json={"bolumler": ["siparisler"]}).status_code == 200
    assert c.get("/panel/veri").status_code == 401                              # izin değişince açık oturum düşer


# ---------------------------------------------------------------- personel
def test_orkeflow_rolu_firmadan_verilemez(firma):
    for rol in ("orkeflow", "yonetici", "", None, ["firma"]):
        assert firma.a.post("/panel/personel", json={"ad": "Kötü", "eposta": "k@a.test", "rol": rol}).status_code == 422
    pid = next(p["id"] for p in firma.a.get("/panel/personel").json()["personel"] if p["rol"] == "depo")
    assert firma.a.post(f"/panel/personel/{pid}", json={"rol": "orkeflow"}).status_code == 422
    assert firma.main.kok_depo.kullanici_eposta("k@a.test") is None


def test_personel_baska_firmaya_kapali_ve_son_yonetici_kalir(firma):
    b = _giris(firma, "b-gida")
    v = firma.a.get("/panel/personel").json()["personel"]
    assert {p["eposta"] for p in v} == {"patron@a.test", "siparis@a.test", "depo@a.test", "izleyici@a.test"}
    for p in v:
        assert b.post(f"/panel/personel/{p['id']}", json={"ad": "Ele geçirildi"}).status_code == 404
        assert b.post(f"/panel/personel/{p['id']}/sifre").status_code == 404
    ben = next(p for p in v if p["kendisi"])
    assert firma.a.post(f"/panel/personel/{ben['id']}", json={"rol": "depo"}).status_code == 409
    assert firma.a.post(f"/panel/personel/{ben['id']}", json={"aktif": False}).status_code == 409
    d = firma.main.kok_depo
    assert d.personel_guncelle(ben["id"], "a-gida", "X", "depo", None, True) is False     # son yönetici düşürülemez
    ork = d.kullanici_eposta("ops@orkeflow.test")
    assert firma.a.post(f"/panel/personel/{ork['id']}/sifre").status_code == 404


def test_yonetim_ekrani_yeni_rolleri_tanir(firma):
    pid = next(p["id"] for p in firma.a.get("/panel/personel").json()["personel"] if p["rol"] == "depo")
    assert firma.yon.post(f"/yonetim/kullanicilar/{pid}/durum", json={"aktif": False}).status_code == 200
    assert firma.roller["depo"].get("/panel/veri").status_code == 401


# ---------------------------------------------------------------- izolasyon ve müşteriye dönen cevaplar
def test_b_firmasi_a_nin_hicbir_yeni_adresini_goremez(firma):
    b = _giris(firma, "b-gida")
    bayi_id = firma.a.get("/panel/bayiler").json()["bayiler"][0]["bayi_id"]
    for yol in (f"/panel/siparis/{firma.no}", f"/panel/siparis/{firma.no}.pdf", f"/panel/bayi/{bayi_id}", "/panel/urun?kod=UN-50"):
        assert firma.a.get(yol).status_code == 200 and b.get(yol).status_code == 404, yol
    assert b.post(f"/panel/siparis/{firma.no}/not", json={"not": "x"}).status_code == 404
    for yol in ("/panel/genel", "/panel/onay", "/panel/siparisler", "/panel/mesaj-merkezi", "/panel/raporlar", "/panel/telegram", "/panel/personel",
                "/panel/icmal/onizleme") + tuple(f"/panel/rapor/{r}?donem=son30" for r in ("gunluk", "bayi", "urun", "iptal", "personel", "icmal")):
        r = b.get(yol)
        assert r.status_code == 200 and "AAA" not in r.text and "A-GIDA" not in r.text and "a.test" not in r.text, yol


def test_ham_hata_ve_gizli_bilgi_donmez(firma):
    d = firma.main.kok_depo.firma("a-gida")
    d.log("x", None, None, hata="OperationalError: gizli_tablo host=10.0.0.1")
    tid = d.taslak_ekle(BAYI, "selam", "bayi_cevap", "bekliyor"); d.taslak_guncelle(tid, "hata", hata="HTTPStatusError 500 api.telegram.org/bot123:ABC")
    firma.main.kok_depo.firma_guncelle("a-gida", telegram_bot_adi="deneme_bot", telegram_bot_gizli="sifreli-deger", telegram_anahtar="webhook-gizli")
    for yol in ("/panel/veri", "/panel/mesaj-merkezi?sekme=basarisiz", "/panel/telegram", "/panel/kanal", "/panel/genel"):
        t = firma.a.get(yol).text
        for kotu in ("OperationalError", "HTTPStatusError", "api.telegram.org", "sifreli-deger", "webhook-gizli", "waba\""):
            assert kotu not in t or (kotu == "waba\"" and yol == "/panel/kanal"), (yol, kotu)
    assert any("OperationalError" in r["hata"] for r in d.son_hatalar(10))        # teknik kayıt silinmez
    assert firma.a.get("/panel/telegram/qr.png").content[:4] == b"\x89PNG"


# ---------------------------------------------------------------- önizleme, gönderim, karar
def test_onizleme_hicbir_sey_gondermez_ve_yazmaz(firma):
    d = firma.main.kok_depo.firma("a-gida")
    firma.a.post("/panel/firma", json={"kismi": 1, "toptanci_telefon": "0530 999 88 77"})
    once, log = len(d.taslaklar()), d._calistir("SELECT COUNT(*) AS n FROM islem_log WHERE firma_id = 'a-gida'", getir="bir")["n"]
    v = firma.a.get("/panel/icmal/onizleme").json()
    for yol in ("/panel/rapor/icmal", "/panel/rapor/icmal.pdf", "/panel/rapor/icmal.xlsx"):
        assert firma.a.get(yol).status_code == 200
    assert v["siparis_sayisi"] == 1 and v["alicilar"] == [{"kanal": "WhatsApp", "alici": "05309998877"}] and v["son_gonderim"] is None
    assert firma.kayit.giden == [] and len(d.taslaklar()) == once
    assert d._calistir("SELECT COUNT(*) AS n FROM islem_log WHERE firma_id = 'a-gida'", getir="bir")["n"] == log
    assert firma.a.get("/panel/icmal/onizleme?gun=2099-01-01").status_code == 422
    assert firma.a.post("/panel/icmal", json={}).status_code == 200
    assert firma.a.post("/panel/icmal", json={}).status_code == 409               # çift basış ikinci raporu göndermez
    assert firma.a.get("/panel/icmal/onizleme").json()["son_gonderim"]
    assert firma.roller["siparis"].post("/panel/icmal", json={}).status_code == 403


def test_es_zamanli_kararda_tek_haber(firma):
    basla, kodlar, oncesi = threading.Barrier(4), [], len(firma.main.kok_depo.firma("a-gida").taslaklar())

    def bas(g):
        basla.wait()
        kodlar.append(firma.a.post(f"/panel/siparis/{firma.no}/karar", json=g).status_code)
    ips = [threading.Thread(target=bas, args=(g,)) for g in ({"karar": "onay"}, {"karar": "ret", "sebep": "stok yok"}) * 2]
    [t.start() for t in ips]; [t.join() for t in ips]
    assert sorted(kodlar) == [200, 409, 409, 409]
    assert len(firma.main.kok_depo.firma("a-gida").taslaklar()) == oncesi + 1


def test_eski_ekranla_karar_reddedilir(firma):
    s = firma.a.get(f"/panel/siparis/{firma.no}").json()
    g = {"kalemler": [{"kod": "UN-50", "miktar": 5}], "surum": s["surum"]}
    assert firma.a.post(f"/panel/siparis/{firma.no}/duzelt", json=g).status_code == 200
    r = firma.roller["siparis"].post(f"/panel/siparis/{firma.no}/karar", json={"karar": "onay", "surum": s["surum"]})
    assert r.status_code == 409 and r.json()["guncel_degil"]
    s = firma.a.get(f"/panel/siparis/{firma.no}").json()
    assert s["toplam"] == 500 and s["gecmis"][-1]["kisi"] == "patron@a.test" and s["gecmis"][-1]["degisen"]
    assert firma.a.post(f"/panel/siparis/{firma.no}/duzelt", json={"kalemler": [{"kod": "UN-50", "miktar": "nan"}]}).status_code == 422


def test_ayni_mesaj_iki_kez_gonderilmez(firma):
    d = firma.main.kok_depo.firma("a-gida")
    firma.main.kok_depo.firma_guncelle("a-gida", kanal="whatsapp")
    tid = d.taslak_ekle(BAYI, "tek sefer", "bayi_cevap", "bekliyor")
    kodlar, basla = [], threading.Barrier(5)

    def bas():
        basla.wait(); kodlar.append(firma.a.post(f"/panel/taslak/{tid}/gonder").status_code)
    ips = [threading.Thread(target=bas) for _ in range(5)]
    [t.start() for t in ips]; [t.join() for t in ips]
    assert sum("tek sefer" in json.dumps(g) for _, g in firma.kayit.giden) == 1
    assert firma.a.post(f"/panel/taslak/{tid}/iptal").status_code == 409          # gönderilmiş mesaj iptal edilemez


def test_form_acikken_dusen_stok_ezilmez(firma):
    form = {"kod": "UN-50", "ad": "AAA Un 50 kg", "birim": "çuval", "fiyat": "100", "stok": "98", "onceki_stok": 98, "eski_kod": "UN-50"}
    _siparis(firma, "a-gida", "2", miktar=8)                                       # form açıkken stok 98 -> 90
    assert firma.a.post("/panel/urunler", json={**form, "ad": "Yeni ad"}).json()["stok"] == 90
    assert firma.a.post("/panel/urunler/UN-50/hizli", json={"alan": "stok", "deger": 50, "onceki": 98}).status_code == 409


def test_ayar_sekmesi_yalniz_kendi_alanini_yazar(firma):
    firma.a.post("/panel/firma", json={"kismi": 1, "firma_adi": "A Gıda Ltd", "toptanci_telefon": "05309998877"})
    r = firma.a.post("/panel/firma", json={"kismi": 1, "calisma_baslangic": "08:30", "calisma_bitis": "17:00", "calisma_gunleri": [1, 2]})
    assert r.status_code == 200 and r.json()["firma_adi"] == "A Gıda Ltd" and r.json()["calisma_gunleri"] == "1,2"
    assert "calisma_bitis" in firma.a.post("/panel/firma", json={"kismi": 1, "calisma_bitis": "07:00"}).json()["hatalar"]


def test_excel_on_bin_urun(firma):
    wb = Workbook(write_only=True); ws = wb.create_sheet()
    ws.append(["Kod", "Ürün adı", "Birim", "Fiyat (TL)", "Stok"])
    for i in range(10000):
        ws.append([f"K{i:05d}", f"Ürün {i} çeşidi", "koli", 10 + i / 100, i])
    b = io.BytesIO(); wb.save(b)
    r = firma.a.post("/panel/urunler/yukle", content=b.getvalue())
    assert r.status_code == 200 and r.json()["eklenen"] == 10000, r.text[:300]
    assert firma.a.get("/panel/urunler").json()["adet"] == 10001


def test_pdf_ve_excel_dosyalari(firma):
    for yol in ("/panel/siparisler.pdf", f"/panel/siparis/{firma.no}.pdf", "/panel/rapor/bayi.pdf"):
        r = firma.a.get(yol)
        assert r.content[:5] == b"%PDF-" and "attachment" in r.headers["content-disposition"], yol
    ws = load_workbook(io.BytesIO(firma.a.get("/panel/rapor/bayi.xlsx").content)).active
    assert ws["A1"].value == "Bayi" and ws["D2"].value == 200


def test_varliklar_acik_panel_kapali(firma):
    yeni = TestClient(firma.main.app, base_url="https://test")
    assert yeni.get("/varlik/font/inter.woff2").status_code == 200
    assert yeni.get("/varlik/../main.py").status_code == 404 and yeni.get("/varlik/%2e%2e/main.py").status_code == 404
    assert yeni.get("/panel/genel").status_code == 401


def test_duzeltmede_binlik_nokta_bin_sayilir(firma):
    """Panel miktarı 1.500 diye gösterir; aynen geri gelince bin beş yüz kalmalı, boş miktar reddedilmeli."""
    assert firma.a.post("/panel/urunler/UN-50/hizli", json={"alan": "stok", "deger": "5.000"}).json()["stok"] == 5000
    r = firma.a.post(f"/panel/siparis/{firma.no}/duzelt", json={"kalemler": [{"kod": "UN-50", "miktar": "1.500"}]})
    assert r.status_code == 200, r.text
    assert firma.a.get(f"/panel/siparis/{firma.no}").json()["kalemler"][0]["miktar"] == 1500
    assert firma.a.post(f"/panel/siparis/{firma.no}/duzelt", json={"kalemler": [{"kod": "UN-50", "miktar": ""}]}).status_code == 422


def test_formda_degisen_stok_ve_fiyat_cakisirsa_durur(firma):
    u = firma.a.get("/panel/urun?kod=UN-50").json()
    form = {"kod": "UN-50", "eski_kod": "UN-50", "ad": u["ad"], "birim": u["birim"], "fiyat": u["fiyat"], "aktif": "evet",
            "onceki_stok": u["stok"], "onceki_fiyat": u["fiyat"]}
    d = firma.main.kok_depo.firma("a-gida")
    d.urun_alani_yaz("UN-50", "stok", 7)          # form açıkken bot sipariş aldı
    r = firma.a.post("/panel/urunler", json={**form, "stok": 150})
    assert r.status_code == 409 and "stok" in r.json()["hata"] and d.urun_al("UN-50")["stok"] == 7
    d.urun_alani_yaz("UN-50", "fiyat", 321)       # başka yönetici fiyatı değiştirdi: dokunulmayan fiyat eskiye dönmez
    r = firma.a.post("/panel/urunler", json={**form, "stok": u["stok"], "ad": "Yeni ad"})
    son = d.urun_al("UN-50")
    assert r.status_code == 200 and (son["ad"], son["stok"], son["fiyat"]) == ("Yeni ad", 7, 321)
    assert firma.a.post("/panel/urunler", json={**form, "stok": u["stok"], "fiyat": 5}).status_code == 409
    r = firma.a.post("/panel/urunler/UN-50/hizli", json={"alan": "stok", "deger": "9", "onceki": "8"})
    assert r.status_code == 409 and r.json()["urun"]["stok"] == 7


def test_stogu_bilinmezken_alinan_siparis_duzeltilince_stok_uydurulmaz(firma):
    d = firma.main.kok_depo.firma("a-gida")
    d.urun_alani_yaz("UN-50", "stok", None)
    no = _siparis(firma, "a-gida", "stoksuz", miktar=10)
    d.urun_alani_yaz("UN-50", "stok", 50)
    assert firma.a.post(f"/panel/siparis/{no}/duzelt", json={"kalemler": [{"kod": "UN-50", "miktar": "4"}]}).status_code == 200
    assert d.urun_al("UN-50")["stok"] == 46       # 56 değil
    assert firma.a.post(f"/panel/siparis/{no}/karar", json={"karar": "ret", "sebep": "deneme"}).status_code == 200
    assert d.urun_al("UN-50")["stok"] == 50


def test_excelde_kullanici_metni_formul_olmaz(firma):
    d = firma.main.kok_depo.firma("a-gida")
    d.urun_kaydet({"kod": "F1", "ad": '=HYPERLINK("http://x","y")', "birim": "adet"})
    ws = load_workbook(io.BytesIO(firma.a.get("/panel/urunler.xlsx").content)).active
    h = next(r[1] for r in ws.iter_rows(min_row=2) if r[0].value == "F1")
    assert h.data_type == "s" and h.value.startswith("=")


def test_siparis_goremeyen_bayi_tutarini_gormez(firma):
    r = firma.a.post("/panel/personel", json={"ad": "Bayici", "eposta": "bayici@a.test", "rol": "izleyici", "bolumler": ["bayiler"]})
    firma.sifreler["bayici"] = ("bayici@a.test", r.json()["gecici_sifre"])
    c = _giris(firma, "bayici")
    b = c.get("/panel/bayiler?sirala=ay").json()["bayiler"][0]
    tek = c.get("/panel/bayi/" + b["bayi_id"]).json()["bayi"]
    assert not {"ay_tutar", "ay_adet", "son"} & (set(b) | set(tek))
    assert "ay_tutar" in firma.a.get("/panel/bayiler").json()["bayiler"][0]
    assert "ay_tutar" not in firma.roller["depo"].get(f"/panel/siparis/{firma.no}").json()["bayi"]
    assert firma.roller["depo"].post("/panel/hata-bildirimleri/okundu", json={}).status_code == 403
