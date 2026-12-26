from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.sesli import denetci, telefon as main
from app.sesli.ogrenme import ifade_temizle

uygulama = FastAPI()
uygulama.include_router(main.yonlendirici)


def test_ifade_temizle():
    assert ifade_temizle("iki koli beşlik yağ istiyorum") == "5 yag"
    assert ifade_temizle("iki koli kutu kola") == "kutu kola"
    assert ifade_temizle("beşlik yağ") == "5 yag"
    assert ifade_temizle("bir de üç koli küçük ayran") == "kucuk ayran"
    assert ifade_temizle("kola") == "kola"
    assert ifade_temizle(None) == ""


def test_dokum():
    m = [{"role": "system", "message": "gizli talimat"},
         {"role": "bot", "message": "Merhaba"}, {"role": "user", "message": "Kola"},
         {"role": "tool_calls", "toolCalls": [{"function": {"name": "urun_ara", "arguments": '{"sorgu":"kola"}'}}]},
         {"role": "tool_call_result", "result": '{"eslesme":"belirsiz"}'}]
    d = denetci.dokum(m)
    assert "gizli talimat" not in d
    assert d.splitlines() == ["TEZGAH: Merhaba", "BAYI: Kola", '[ARAC urun_ara {"sorgu":"kola"}]',
                              '[SONUC {"eslesme":"belirsiz"}]']


def test_telegram_ucu_kaldirildi():
    assert TestClient(uygulama).post("/telegram/guncelleme", json={}).status_code == 404


def test_denetim_sorunu_eposta_ile_gider(monkeypatch):
    giden = []
    monkeypatch.setattr(main.denetci, "denetle", lambda metin: {
        "puan": 4, "kisa_ozet": "Yanlis urun", "sorunlar": [{"onem": "yuksek", "tur": "yanlis_urun", "aciklama": "x"}]})
    monkeypatch.setattr(main.eposta, "gonder", lambda konu, metin, *a, **k: giden.append((konu, metin)))

    class Bag:
        def run(self, *a, **k):
            return []

    class Baglanti:
        def __enter__(self):
            return Bag()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(main, "baglanti", lambda: Baglanti())
    main.denetle_ve_bildir({"kisa_ad": "a", "ad": "A Gıda"}, "cagri-1", [{"role": "user", "message": "Kola"}])
    assert len(giden) == 1 and "A Gıda" in giden[0][0] and "4/10" in giden[0][0] and "cagri-1" in giden[0][1]


def test_eposta_ayarsizsa_sessizce_vazgecer(monkeypatch):
    from app.sesli import eposta
    for k in ("GMAIL_ISTEMCI_ID", "GMAIL_ISTEMCI_SIRRI", "GMAIL_YENILEME_JETONU", "GMAIL_GONDEREN"):
        monkeypatch.delenv(k, raising=False)
    assert eposta.gonder("konu", "metin") is False


def test_eposta_iletisi_turkce_konu_tasir():
    import base64
    from email import message_from_bytes
    from email.header import decode_header, make_header
    from app.sesli import eposta
    m = message_from_bytes(base64.urlsafe_b64decode(eposta.ileti("a@orkeflow.com", "info@orkeflow.com", "Tezgah denetimi: Ege Gıda", "Görüşme")))
    assert str(make_header(decode_header(m["Subject"]))) == "Tezgah denetimi: Ege Gıda" and m["To"] == "info@orkeflow.com"


# --- iptalde ogrenilen ad geri alinir, stok urun basina toplamla doner (guvenlik taramasi X-dfb3774798, X-649bd3c516) ---

class _IptalBag:
    def __init__(self):
        self.sorgular, self.columns = [], None

    def run(self, sql, **p):
        s = " ".join(sql.split())
        self.sorgular.append((s, p))
        self.columns = None
        if s.startswith("select id, durum from siparisler"):
            self.columns = [{"name": "id"}, {"name": "durum"}]
            return [[5, "yeni"]]
        if s.startswith("update siparisler set durum"):
            return [[5]]
        if "bayinin_soyledigi" in s and s.startswith("select"):
            assert "numara_dogrulandi" in s           # dogrulanmamis siparis zaten ogretmedi, geri alinacak bir sey yok
            self.columns = [{"name": "bayi_id"}, {"name": "urun_id"}, {"name": "bayinin_soyledigi"}]
            return [[3, 9, "iki koli beşlik yağ"]]
        return []


def test_iptal_ogrenilen_adi_geri_alir():
    from app.sesli import panel_veri
    c = _IptalBag()
    panel_veri.durum_degistir(c, 7, "TZ-1", "iptal", "Ahmet")
    ad = [(s, p) for s, p in c.sorgular if "bayi_urun_adlari" in s]
    assert any(s.startswith("update bayi_urun_adlari set sayac = sayac - 1") and p["i"] == "5 yag" and p["b"] == 3
               and p["u"] == 9 and p["f"] == 7 for s, p in ad)
    assert any(s.startswith("delete from bayi_urun_adlari") and "sayac <= 0" in s for s, p in ad)


def test_iptal_stogu_urun_basina_toplamla_geri_koyar():
    from app.sesli import panel_veri
    c = _IptalBag()
    panel_veri.durum_degistir(c, 7, "TZ-1", "iptal", "Ahmet")
    stok = [s for s, p in c.sorgular if s.startswith("update urunler")]
    assert len(stok) == 1 and "sum(miktar)" in stok[0] and "group by urun_id" in stok[0]
