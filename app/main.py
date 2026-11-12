"""Sunucu: WhatsApp webhook'u, test ucu, panel ve gün sonu icmali zamanlayıcısı."""
from __future__ import annotations

import html
import json
import os
import re
import secrets
import time
from urllib.parse import parse_qs
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from .akis import Asistan, miktar_yaz, para
from .ayarlar import Ayar
from .depo import Depo
from .katalog import Katalog, ornek_veri_yukle, telefon_normalize, varsayilan_mesajlar
from . import yonetim
from .yonetim import DogrulamaHatasi
from .oturum import CEREZ, SURE_SN, Oturum
from .yapay_zeka import YapayZeka
from .muhasebe import PROGRAMLAR, Kasa, baglanti_dogrula, maskele
from .mesajlasma import Postaci, gelen_mesajlar, gonderici_olustur, imza_dogru, kapso_gelen_mesajlar, kapso_imza_dogru

ayar = Ayar()
depo = Depo(ayar.DATABASE_URL)
if depo.katalog_bos_mu():
    # ilk açılış: mesaj metinleri ve ayarlar her zaman, örnek ürün/bayi yalnız ORNEK_VERI=evet ise
    ornek_veri_yukle(depo, sadece_ayar_ve_mesaj=os.getenv("ORNEK_VERI", "").lower() != "evet")
katalog = Katalog(depo)
asistan = Asistan(katalog, depo, ayar.SAAT_DILIMI,
                  yz=YapayZeka(ayar.OPENAI_API_KEY, ayar.OPENAI_MODEL) if ayar.yapay_zeka_acik else None)
kasa = Kasa(ayar.SIFRELEME_ANAHTARI)
postaci = Postaci(ayar, katalog, depo, gonderici_olustur(ayar))
zamanlayici = BackgroundScheduler(timezone=ayar.SAAT_DILIMI)
PANEL_HTML = (Path(__file__).parent / "panel.html").read_text(encoding="utf-8")
GIRIS_HTML = (Path(__file__).parent / "giris.html").read_text(encoding="utf-8")
oturum = Oturum(ayar.PANEL_SIFRE, ayar.MUSTERI_SIFRE)


def icmal_kontrol(zorla: bool = False) -> dict | None:
    """Her dakika çalışır; icmal saati geldiyse ve bugün hazırlanmadıysa icmali hazırlar.
    Sipariş olmayan gün rapor gönderilmez (panelden elle istenirse gider)."""
    try:
        an = asistan._simdi()
        gun = an.strftime("%Y-%m-%d")
        saat = katalog.ayar_degeri("icmal_saati", "18:30")
        if not zorla and (an.strftime("%H:%M") < saat or depo.log_var_mi("icmal", gun)):
            return None
        r = asistan.icmal_hazirla(gun)
        if not r["siparis_sayisi"] and not zorla:
            depo.log("icmal", gun, {"atlandi": "sipariş yok"})
            return None
        sonuc = postaci.ilet([{"alici": None, "metin": r["metin"], "tur": "icmal", "ozet": r["ozet"]}])
        depo.log("icmal", gun, {"metin": r["metin"], "sonuc": sonuc})
        return {"metin": r["metin"], "sonuc": sonuc}
    except Exception as e:
        depo.log("icmal", None, None, hata=f"{type(e).__name__}: {e}")
        postaci.ilet([{"alici": None, "metin": f"Gün sonu icmali hazırlanamadı: {e}", "tur": "hata_bildirimi"}])
        return None


@asynccontextmanager
async def omur(app: FastAPI):
    zamanlayici.add_job(icmal_kontrol, "cron", minute="*", id="icmal", max_instances=1, coalesce=True)
    if ayar.DEMO_MODU:
        from .demo import demo_sifirla
        zamanlayici.add_job(lambda: demo_sifirla(depo, katalog), "cron", hour=4, minute=0, id="demo_sifirla", coalesce=True)
    zamanlayici.start()
    depo.log("sunucu_basladi", {"katalog": katalog.kaynak, "whatsapp": ayar.whatsapp_hazir, "mod": postaci.mod(),
                                "yapay_zeka": ayar.OPENAI_MODEL if ayar.yapay_zeka_acik else "kapali"})
    yield
    zamanlayici.shutdown(wait=False)


app = FastAPI(title="WhatsApp Sipariş Asistanı", lifespan=omur, docs_url=None, redoc_url=None)
guvenlik = HTTPBasic(auto_error=False)


class GirisGerekli(Exception):
    pass


def panel_yetki(request: Request, k: HTTPBasicCredentials | None = Depends(guvenlik)) -> str:
    """Panel çerezi (tarayıcı) ya da Basic şifre (yönetim araçları) kabul edilir. Rolü döner."""
    if not oturum.sifreler:
        raise HTTPException(503, "Panel şifresi tanımlı değil (PANEL_SIFRE / MUSTERI_SIFRE).")
    rol = oturum.cerez_coz(request.cookies.get(CEREZ))
    if not rol and k:
        rol = oturum.rol_bul(k.password)
    if not rol:
        raise GirisGerekli()
    return rol


def yonetici_yetki(rol: str = Depends(panel_yetki)) -> str:
    if rol != "yonetici":
        raise HTTPException(403, "Bu işlem yalnız yönetici içindir.")
    return rol


@app.exception_handler(GirisGerekli)
async def giris_gerekli(request: Request, exc: GirisGerekli):
    if request.method == "GET" and request.url.path == "/panel":
        return RedirectResponse("/giris", status_code=303)
    return JSONResponse({"hata": "giriş gerekli"}, status_code=401)


def _istemci_adresi(request: Request) -> str:
    ileri = request.headers.get("x-forwarded-for", "")
    return ileri.split(",")[0].strip() or (request.client.host if request.client else "?")


def _giris_sayfasi(hata: str = "", durum: int = 200) -> HTMLResponse:
    firma = katalog.ayar_degeri("firma_adi", "Sipariş Paneli")
    sayfa = (GIRIS_HTML.replace("{{FIRMA}}", html.escape(firma))
             .replace("{{BAS_HARF}}", html.escape(firma[:1].upper() or "S"))
             .replace("{{HATA}}", f'<div class="hata" role="alert">{html.escape(hata)}</div>' if hata else ""))
    return HTMLResponse(sayfa, status_code=durum)


@app.get("/giris", response_class=HTMLResponse)
def giris_formu(request: Request):
    if oturum.cerez_coz(request.cookies.get(CEREZ)):
        return RedirectResponse("/panel", status_code=303)
    return _giris_sayfasi()


@app.post("/giris")
async def giris_yap(request: Request):
    adres = _istemci_adresi(request)
    if oturum.engelli_mi(adres):
        depo.log("panel_giris", {"adres": adres}, "engellendi", hata="çok fazla hatalı deneme")
        return _giris_sayfasi("Çok fazla hatalı deneme yapıldı. Lütfen 15 dakika sonra tekrar deneyin.", 429)
    alanlar = parse_qs((await request.body()).decode("utf-8", "replace"))
    rol = oturum.rol_bul((alanlar.get("sifre") or [""])[0])
    if not rol:
        oturum.hata_ekle(adres)
        depo.log("panel_giris", {"adres": adres}, "basarisiz")
        return _giris_sayfasi("Şifre yanlış.", 401)
    oturum.hatalari_sil(adres)
    depo.log("panel_giris", {"adres": adres, "rol": rol}, "basarili")
    yanit = RedirectResponse("/panel", status_code=303)
    yanit.set_cookie(CEREZ, oturum.cerez_uret(rol), max_age=SURE_SN, httponly=True,
                     secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
                     samesite="strict", path="/")
    return yanit


@app.get("/cikis")
def cikis():
    yanit = RedirectResponse("/giris", status_code=303)
    yanit.delete_cookie(CEREZ, path="/")
    return yanit


# ------------------------------------------------------------------ genel
@app.get("/")
def kok():
    return RedirectResponse("/demo" if ayar.DEMO_MODU else "/panel")


@app.get("/saglik")
def saglik():
    try:
        depo.log_var_mi("saglik", "x")
        db = "ok"
    except Exception as e:
        db = f"hata: {type(e).__name__}"
    return {"durum": "ok" if db == "ok" else "sorunlu", "veritabani": db, "katalog": katalog.kaynak,
            "whatsapp": ayar.whatsapp_hazir, "gonderim_modu": postaci.mod()}


# ---------------------------------------------------------------- webhook
@app.get("/webhook")
def webhook_dogrula(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and ayar.WHATSAPP_VERIFY_TOKEN and \
            secrets.compare_digest(p.get("hub.verify_token", ""), ayar.WHATSAPP_VERIFY_TOKEN):
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(403, "doğrulama başarısız")


def _mesaji_isle(m: dict) -> None:
    try:
        if m["tur"] not in ("text", "button", "interactive") or not m["metin"]:
            if not depo.mesaj_yeni_mi(m["mesaj_id"]):
                return
            cevap = katalog.mesaj("sadece_metin") if katalog.bayi(m["telefon"]) else katalog.mesaj("kayitsiz")
            postaci.ilet([{"alici": m["telefon"], "metin": cevap, "tur": "bayi_cevap"}])
            return
        postaci.ilet(asistan.mesaj_isle(m["telefon"], m["metin"], m["mesaj_id"]))
    except Exception as e:  # buraya düşmemeli; düşerse yine de sunucu ayakta kalır
        depo.log("webhook_isle", m, None, hata=f"{type(e).__name__}: {e}")
        postaci.ilet([{"alici": None, "metin": f"Webhook işlenemedi: {e}", "tur": "hata_bildirimi"}])


@app.post("/webhook")
async def webhook_al(request: Request, arka: BackgroundTasks):
    govde = await request.body()
    if not imza_dogru(ayar.WHATSAPP_APP_SECRET, govde, request.headers.get("x-hub-signature-256")):
        depo.log("webhook_imza", None, None, hata="imza doğrulanamadı")
        raise HTTPException(401, "imza geçersiz")
    try:
        veri = json.loads(govde or b"{}")
    except ValueError:
        return {"ok": True}
    for m in gelen_mesajlar(veri):
        arka.add_task(_mesaji_isle, m)
    return {"ok": True}


@app.post("/webhook/kapso")
async def kapso_webhook(request: Request, arka: BackgroundTasks):
    govde = await request.body()
    if not kapso_imza_dogru(ayar.KAPSO_WEBHOOK_SECRET, govde, request.headers.get("x-webhook-signature")):
        depo.log("kapso_imza", {"olay": request.headers.get("x-webhook-event")}, None, hata="imza doğrulanamadı")
        raise HTTPException(401, "imza geçersiz")
    try:
        veri = json.loads(govde or b"{}")
    except ValueError:
        return {"ok": True}
    for m in kapso_gelen_mesajlar(veri):
        arka.add_task(_mesaji_isle, m)
    return {"ok": True}


# ------------------------------------------- müşteri bağlantı linki dönüşü
def _bilgi_sayfasi(baslik: str, metin: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{baslik}</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f5f6f8;color:#1d2330;
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;padding:16px}}
@media (prefers-color-scheme:dark){{body{{background:#11151c;color:#e8ebf0}}}}
main{{max-width:440px;text-align:center}}h1{{font-size:22px}}</style></head>
<body><main><h1>{baslik}</h1><p>{metin}</p></main></body></html>""")


@app.get("/baglandi")
def baglandi():
    return _bilgi_sayfasi("WhatsApp numaranız bağlandı",
                          "Teşekkürler. Sipariş hattınız hazırlanıyor, kurulum tamamlanınca size haber vereceğiz. Bu sayfayı kapatabilirsiniz.")


@app.get("/baglanamadi")
def baglanamadi():
    return _bilgi_sayfasi("Bağlantı tamamlanamadı",
                          "WhatsApp numaranız bağlanamadı. Lütfen size gönderilen linki yeniden açın ya da bizimle iletişime geçin.")


# ---------------------------------------------------------------- test ucu
@app.post("/test/mesaj", dependencies=[Depends(yonetici_yetki)])
async def test_mesaj(request: Request):
    """WhatsApp'a gitmeden konuşmayı dener. Cevaplar yalnız ekrana döner."""
    if not ayar.TEST_UCU_ACIK:
        raise HTTPException(404)
    v = await request.json()
    cevaplar = asistan.mesaj_isle(telefon_normalize(v["telefon"]), v["metin"], v.get("mesaj_id"))
    return {"cevaplar": cevaplar}


# ------------------------------------------------------------------- panel
@app.get("/panel", response_class=HTMLResponse, dependencies=[Depends(panel_yetki)])
def panel():
    return PANEL_HTML


@app.get("/panel/veri")
def panel_veri(rol: str = Depends(panel_yetki)):
    an = asistan._simdi()
    gun = an.strftime("%Y-%m-%d")
    bugun = depo.siparisler(gun=gun)
    ay = depo.siparisler(baslangic=an.strftime("%Y-%m-01"))
    bayi_toplam: dict[str, dict] = {}
    for s in ay:
        if s["durum"].startswith("iptal"):
            continue
        b = bayi_toplam.setdefault(s["bayi_adi"], {"bayi": s["bayi_adi"], "bugun_adet": 0, "bugun_tutar": 0.0, "ay_adet": 0, "ay_tutar": 0.0})
        b["ay_adet"] += 1; b["ay_tutar"] += s["toplam"]
        if s["gun"] == gun:
            b["bugun_adet"] += 1; b["bugun_tutar"] += s["toplam"]
    stok_yok = depo.stok_yok_talepler(gun)
    bekleyen = []
    for k in depo.bekleyen_konusmalar():
        bayi = katalog.bayi(k["telefon"]) or {"bayi_adi": "?"}
        bekleyen.append({"telefon": k["telefon"], "bayi": bayi["bayi_adi"], "durum": k["durum"], "guncellendi": k["guncellendi"],
                         "kalem_sayisi": len(k["veri"].get("sepet", [])), "soru_sayisi": len(k["veri"].get("sorular", []))})
    return {
        "rol": rol, "firma": katalog.ayar_degeri("firma_adi", "Sipariş Paneli"),
        "zaman": an.strftime("%d.%m.%Y %H:%M"), "mesai": asistan.mesai_icinde(an), "gonderim_modu": postaci.mod(),
        "whatsapp": ayar.whatsapp_hazir, "katalog": katalog.kaynak,
        "ozet": {"siparis": len(bugun), "tutar": round(sum(s["toplam"] for s in bugun if not s["durum"].startswith("iptal")), 2),
                 "bekleyen": len(bekleyen), "stok_yok": len(stok_yok)},
        "siparisler": bugun, "bekleyen": bekleyen, "stok_yok": stok_yok,
        "bayiler": sorted(bayi_toplam.values(), key=lambda b: -b["ay_tutar"]),
        "taslaklar": depo.taslaklar("bekliyor") + depo.taslaklar("hata", 20) + depo.taslaklar("alici_eksik", 20),
        "hatalar": depo.son_hatalar(10),
    }


FIRMA_ALANLARI = ("firma_adi", "yetkili_adi", "firma_telefon", "toptanci_telefon",
                  "calisma_gunleri", "calisma_baslangic", "calisma_bitis", "icmal_saati", "personel_kontrolu")


def _firma_bilgisi() -> dict:
    v = {a: katalog.ayar_degeri(a, "") for a in FIRMA_ALANLARI}
    v["personel_kontrolu"] = v["personel_kontrolu"] or "acik"
    v["kurulum_tamam"] = katalog.ayar_degeri("kurulum_tamam", "") == "evet"
    return v


def firma_dogrula(g: dict) -> tuple[dict, dict]:
    """Formdan gelen firma bilgisini temizler. (temiz_degerler, hatalar) döner."""
    import re as _re
    temiz, hata = {}, {}
    ad = " ".join(str(g.get("firma_adi", "")).split())
    if not 2 <= len(ad) <= 80:
        hata["firma_adi"] = "Firma adı 2 ile 80 karakter arasında olmalı."
    temiz["firma_adi"] = ad
    yetkili = " ".join(str(g.get("yetkili_adi", "")).split())
    if len(yetkili) > 80:
        hata["yetkili_adi"] = "Yetkili adı en fazla 80 karakter olabilir."
    temiz["yetkili_adi"] = yetkili
    for alan, zorunlu, etiket in (("firma_telefon", False, "İletişim telefonu"), ("toptanci_telefon", True, "Rapor numarası")):
        ham = str(g.get(alan, "")).strip()
        tel = telefon_normalize(ham) if ham else ""
        if (zorunlu or ham) and not _re.fullmatch(r"90\d{10}", tel):
            hata[alan] = f"{etiket} 05XX XXX XX XX biçiminde olmalı."
        temiz[alan] = tel
    gunler = sorted({int(x) for x in _re.findall(r"[1-7]", ",".join(map(str, g.get("calisma_gunleri") or [])))})
    if not gunler:
        hata["calisma_gunleri"] = "En az bir çalışma günü seçin."
    temiz["calisma_gunleri"] = ",".join(map(str, gunler))
    for alan in ("calisma_baslangic", "calisma_bitis", "icmal_saati"):
        s = str(g.get(alan, "")).strip()[:5]
        if not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", s):
            hata[alan] = "Saat SS:DD biçiminde olmalı."
        temiz[alan] = s
    if "calisma_baslangic" not in hata and "calisma_bitis" not in hata and temiz["calisma_baslangic"] >= temiz["calisma_bitis"]:
        hata["calisma_bitis"] = "Bitiş saati başlangıçtan sonra olmalı."
    temiz["personel_kontrolu"] = "kapali" if str(g.get("personel_kontrolu", "")).strip() == "kapali" else "acik"
    return temiz, hata


@app.get("/panel/firma", dependencies=[Depends(panel_yetki)])
def firma_getir():
    return _firma_bilgisi()


@app.post("/panel/firma")
async def firma_kaydet(request: Request, rol: str = Depends(panel_yetki)):
    try:
        gelen = await request.json()
    except ValueError:
        return JSONResponse({"hatalar": {"genel": "Form okunamadı."}}, status_code=400)
    temiz, hatalar = firma_dogrula(gelen if isinstance(gelen, dict) else {})
    if hatalar:
        return JSONResponse({"hatalar": hatalar}, status_code=422)
    eski = _firma_bilgisi()
    try:
        katalog.ayarlari_kaydet({**temiz, "kurulum_tamam": "evet"})
    except Exception as e:
        depo.log("firma_bilgisi", {"rol": rol}, None, hata=f"{type(e).__name__}: {e}")
        return JSONResponse({"hatalar": {"genel": "Bilgiler kaydedilemedi, lütfen biraz sonra tekrar deneyin."}}, status_code=502)
    degisen = {k: v for k, v in temiz.items() if str(eski.get(k, "")) != v}
    depo.log("firma_bilgisi", {"rol": rol}, degisen)
    return _firma_bilgisi()


# ------------------------------------------------- muhasebe bağlantıları
def _muhasebe_listesi() -> dict:
    liste = []
    for b in depo.muhasebe_baglantilari():
        gizli = kasa.coz(b["gizli"]) if kasa.hazir else {}
        liste.append({"program": b["program"], "program_adi": PROGRAMLAR.get(b["program"], b["program"]),
                      "adres": b["adres"], "kullanici": b["kullanici"], "firma_kodu": b["firma_kodu"],
                      "api_anahtari": maskele(gizli.get("api_anahtari", "")), "sifre": "••••" if gizli.get("sifre") else "",
                      "okunamadi": kasa.hazir and not gizli, "guncellendi": b["guncellendi"]})
    return {"hazir": kasa.hazir, "programlar": PROGRAMLAR, "baglantilar": liste}


@app.get("/panel/muhasebe", dependencies=[Depends(panel_yetki)])
def muhasebe_getir():
    return _muhasebe_listesi()


@app.post("/panel/muhasebe")
async def muhasebe_kaydet(request: Request, rol: str = Depends(panel_yetki)):
    if not kasa.hazir:
        return JSONResponse({"hatalar": {"genel": "Sunucuda şifreleme anahtarı tanımlı değil, bilgiler kaydedilemez."}}, status_code=503)
    try:
        gelen = await request.json()
    except ValueError:
        return JSONResponse({"hatalar": {"genel": "Form okunamadı."}}, status_code=400)
    gelen = gelen if isinstance(gelen, dict) else {}
    eski = next((b for b in depo.muhasebe_baglantilari() if b["program"] == gelen.get("program")), None)
    eski_gizli = kasa.coz(eski["gizli"]) if eski else {}
    temiz, hatalar = baglanti_dogrula(gelen, yeni=not eski_gizli)
    if hatalar:
        return JSONResponse({"hatalar": hatalar}, status_code=422)
    # boş bırakılan gizli alan eskisini korur
    gizli = {a: temiz[a] or eski_gizli.get(a, "") for a in ("api_anahtari", "sifre")}
    depo.muhasebe_kaydet({**{a: temiz[a] for a in ("program", "adres", "kullanici", "firma_kodu")}, "gizli": kasa.sifrele(gizli)})
    depo.log("muhasebe_kaydet", {"rol": rol, "program": temiz["program"]}, "kaydedildi")  # değerler loglanmaz
    return _muhasebe_listesi()


@app.post("/panel/muhasebe/{program}/sil")
def muhasebe_sil(program: str, rol: str = Depends(panel_yetki)):
    depo.muhasebe_sil(program)
    depo.log("muhasebe_sil", {"rol": rol, "program": program}, "silindi")
    return _muhasebe_listesi()


@app.post("/panel/taslak/{taslak_id}/gonder", dependencies=[Depends(panel_yetki)])
def taslak_gonder(taslak_id: int):
    return postaci.taslak_gonder(taslak_id)


@app.post("/panel/taslak/{taslak_id}/iptal", dependencies=[Depends(panel_yetki)])
def taslak_iptal(taslak_id: int):
    depo.taslak_guncelle(taslak_id, "iptal")
    return {"id": taslak_id, "durum": "iptal"}


@app.post("/panel/icmal", dependencies=[Depends(panel_yetki)])
def icmal_simdi():
    return icmal_kontrol(zorla=True) or {"hata": "icmal hazırlanamadı"}


@app.post("/panel/yenile", dependencies=[Depends(panel_yetki)])
def katalog_yenile():
    v = katalog.veri(zorla=True)
    return {"urun": len(v["urunler"]), "bayi": len(v["bayiler"]), "mesaj": len(v["mesajlar"])}


@app.post("/panel/siparis/{siparis_no}/durum")
async def siparis_durum(siparis_no: str, request: Request, rol: str = Depends(panel_yetki)):
    v = await request.json()
    durum = str(v.get("durum", ""))
    if durum not in yonetim.SIPARIS_DURUMLARI:
        return JSONResponse({"hata": "Geçersiz durum."}, status_code=422)
    eski = depo.siparis_durum_degistir(siparis_no, durum)
    if eski is None:
        return JSONResponse({"hata": "Sipariş bulunamadı."}, status_code=404)
    katalog.yenile()  # iptalde stok geri eklenir
    depo.log("siparis_durum", {"siparis_no": siparis_no, "rol": rol}, {"eski": eski, "yeni": durum})
    return {"siparis_no": siparis_no, "durum": durum}


@app.post("/panel/siparis/{siparis_no}/duzelt")
async def siparis_duzelt(siparis_no: str, request: Request, rol: str = Depends(panel_yetki)):
    """Personel kontrol bekleyen siparişte miktar düzeltir (0 kalemi çıkarır). Tutarlar ve stok yeniden hesaplanır;
    eski miktar kalemde personel_duzeltti olarak kalır, onay mesajında bayiye gösterilir."""
    try:
        v = await request.json()
    except ValueError:
        v = {}
    s = next((x for x in depo.siparisler(ara=siparis_no, limit=20) if x["siparis_no"] == siparis_no), None)
    if not s:
        return JSONResponse({"hata": "Sipariş bulunamadı."}, status_code=404)
    if not s["durum"].startswith("kontrol_bekliyor"):
        return JSONResponse({"hata": "Yalnız kontrol bekleyen sipariş düzeltilebilir."}, status_code=409)
    istenen = {}
    for k in v.get("kalemler") or []:
        try:
            istenen[str(k["kod"])] = float(str(k["miktar"]).replace(",", "."))
        except (KeyError, TypeError, ValueError):
            return JSONResponse({"hata": "Miktarlar rakam olmalı."}, status_code=422)
    eski = {k["kod"]: k for k in s["kalemler"]}
    if set(istenen) - set(eski):
        return JSONResponse({"hata": "Siparişte olmayan bir ürün gönderildi."}, status_code=422)
    yeni, ara = [], 0.0
    for kod, k in eski.items():
        miktar = istenen.get(kod, float(k["miktar"]))
        if miktar < 0 or miktar > 1_000_000:
            return JSONResponse({"hata": f"{k['ad']}: geçersiz miktar."}, status_code=422)
        if miktar == 0:
            continue
        urun = katalog.urun(kod)
        artis = miktar - float(k["miktar"])
        if urun and urun.get("stok") is not None and artis > urun["stok"]:
            return JSONResponse({"hata": f"{k['ad']}: stokta yalnız {miktar_yaz(urun['stok'])} {k['birim']} daha var."}, status_code=422)
        k2 = dict(k)
        if miktar != float(k["miktar"]) and k.get("personel_duzeltti") is None:
            k2["personel_duzeltti"] = float(k["miktar"])
        if k2.get("personel_duzeltti") == miktar:  # bayinin yazdığına geri döndü
            k2.pop("personel_duzeltti")
        k2["miktar"] = miktar
        k2["tutar"] = None if k.get("fiyat") is None else round(float(k["fiyat"]) * miktar, 2)
        ara += k2["tutar"] or 0
        yeni.append(k2)
    if not yeni:
        return JSONResponse({"hata": "Bütün kalemler çıkarılamaz; siparişi iptal etmek için Reddet'i kullanın."}, status_code=422)
    iskonto = round(ara * float(s["iskonto_orani"]) / 100, 2)
    depo.siparis_kalemleri_degistir(siparis_no, yeni, round(ara, 2), iskonto, round(ara - iskonto, 2))
    katalog.yenile()
    depo.log("siparis_duzelt", {"siparis_no": siparis_no, "rol": rol},
             {"eski": {kod: k["miktar"] for kod, k in eski.items()}, "yeni": {k["kod"]: k["miktar"] for k in yeni}})
    return {"siparis_no": siparis_no, "kalemler": yeni, "toplam": round(ara - iskonto, 2)}


@app.post("/panel/siparis/{siparis_no}/karar")
async def siparis_karar(siparis_no: str, request: Request, rol: str = Depends(panel_yetki)):
    """Personel kontrolü: kontrol bekleyen siparişi onaylar (hazırlanıyor) ya da sebeple reddeder (iptal, stok geri).
    Sonuç bayiye WhatsApp'tan doğrudan gider."""
    try:
        v = await request.json()
    except ValueError:
        v = {}
    karar, sebep = str(v.get("karar", "")), " ".join(str(v.get("sebep", "")).split())
    if karar not in ("onay", "ret"):
        return JSONResponse({"hata": "Geçersiz karar."}, status_code=422)
    if karar == "ret" and not 3 <= len(sebep) <= 300:
        return JSONResponse({"hata": "Ret sebebini yazın (en az 3 karakter)."}, status_code=422)
    s = next((x for x in depo.siparisler(ara=siparis_no, limit=20) if x["siparis_no"] == siparis_no), None)
    if not s:
        return JSONResponse({"hata": "Sipariş bulunamadı."}, status_code=404)
    if not s["durum"].startswith("kontrol_bekliyor"):
        return JSONResponse({"hata": "Bu sipariş kontrol beklemiyor, karar zaten verilmiş."}, status_code=409)
    depo.siparis_durum_degistir(siparis_no, "hazirlaniyor" if karar == "onay" else "iptal")
    katalog.yenile()  # retde stok geri eklenir
    if karar == "onay":
        kalemler = "\n".join(f"- {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']}" + (
            f" (siz {miktar_yaz(k['personel_duzeltti'])} {k['birim']} yazmıştınız)" if k.get("personel_duzeltti") is not None else "")
            for k in s["kalemler"])
        metin = katalog.mesaj("personel_onayladi", siparis_no=siparis_no, kalemler=kalemler, toplam=para(s["toplam"]))
    else:
        metin = katalog.mesaj("personel_reddetti", siparis_no=siparis_no, sebep=sebep)
    gonderim = postaci.ilet([{"alici": s["telefon"], "metin": metin, "tur": "personel_karari"}])
    depo.log("siparis_karar", {"siparis_no": siparis_no, "rol": rol}, {"karar": karar, "sebep": sebep, "gonderim": gonderim})
    return {"siparis_no": siparis_no, "durum": "hazirlaniyor" if karar == "onay" else "iptal", "gonderim": gonderim}


# ------------------------------------------------------------- yönetim
def _xlsx(veri: bytes, ad: str) -> Response:
    return Response(veri, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{ad}"', "Cache-Control": "no-store"})


def _dogrulama_cevabi(e: DogrulamaHatasi) -> JSONResponse:
    return JSONResponse({"hatalar": e.hatalar}, status_code=422)


async def _govde(request: Request) -> dict:
    try:
        v = await request.json()
    except ValueError:
        v = None
    if not isinstance(v, dict):
        raise DogrulamaHatasi({"genel": "Form okunamadı."})
    return v


@app.get("/panel/siparisler")
def siparis_ara(bas: str = "", bit: str = "", ara: str = "", durum: str = "", rol: str = Depends(panel_yetki)):
    liste = depo.siparisler(baslangic=bas[:10] or None, bitis=bit[:10] or None, ara=ara[:60], durum=durum[:30], limit=1000)
    return {"siparisler": liste, "toplam": round(sum(s["toplam"] for s in liste if not s["durum"].startswith("iptal")), 2),
            "durumlar": yonetim.SIPARIS_DURUMLARI}


@app.get("/panel/siparisler.xlsx")
def siparis_excel(bas: str = "", bit: str = "", ara: str = "", durum: str = "", rol: str = Depends(panel_yetki)):
    liste = depo.siparisler(baslangic=bas[:10] or None, bitis=bit[:10] or None, ara=ara[:60], durum=durum[:30], limit=20000)
    return _xlsx(yonetim.siparisler_excel(liste), yonetim.dosya_adi("siparisler"))


@app.get("/panel/urunler")
def urun_listesi(rol: str = Depends(panel_yetki)):
    return {"urunler": depo.urunler(), "birimler": yonetim.BIRIMLER}


@app.post("/panel/urunler")
async def urun_kaydet(request: Request, rol: str = Depends(panel_yetki)):
    """Ekleme ve düzenleme. Düzenlemede 'eski_kod' gelirse kod değiştirilemez (siparişlerle bağı korunur)."""
    try:
        g = await _govde(request)
        u = yonetim.urun_dogrula(g)
        eski_kod = str(g.get("eski_kod") or "").strip().upper()
        if eski_kod and eski_kod != u["kod"]:
            raise DogrulamaHatasi({"kod": "Kayıtlı ürünün kodu değiştirilemez."})
        if not eski_kod and depo.urun_al(u["kod"]):
            raise DogrulamaHatasi({"kod": f"{u['kod']} kodlu bir ürün zaten var."})
        if u["alternatif_kod"] and not depo.urun_al(u["alternatif_kod"]):
            raise DogrulamaHatasi({"alternatif_kod": f"{u['alternatif_kod']} kodlu ürün yok."})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    yeni = depo.urun_kaydet(u)
    katalog.yenile()
    depo.log("urun_kaydet", {"rol": rol, "kod": u["kod"]}, "eklendi" if yeni else "guncellendi")
    return depo.urun_al(u["kod"])


@app.post("/panel/urunler/{kod}/hizli")
async def urun_hizli(kod: str, request: Request, rol: str = Depends(panel_yetki)):
    """Listede fiyat ya da stoğu tek alan olarak değiştirir."""
    u = depo.urun_al(kod)
    if not u:
        return JSONResponse({"hata": "Ürün bulunamadı."}, status_code=404)
    try:
        g = await _govde(request)
        alan = g.get("alan")
        if alan not in ("fiyat", "stok", "aktif"):
            raise DogrulamaHatasi({"alan": "Geçersiz alan."})
        yeni = yonetim.urun_dogrula({**u, alan: g.get("deger")})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    depo.urun_kaydet(yeni)
    katalog.yenile()
    depo.log("urun_hizli", {"rol": rol, "kod": kod, "alan": alan}, {"eski": u[alan], "yeni": yeni[alan]})
    return depo.urun_al(kod)


@app.get("/panel/urunler.xlsx")
def urun_excel(rol: str = Depends(panel_yetki)):
    return _xlsx(yonetim.urunler_excel(depo.urunler()), yonetim.dosya_adi("urunler"))


@app.post("/panel/urunler/yukle")
async def urun_excel_yukle(request: Request, rol: str = Depends(panel_yetki)):
    try:
        urunler = yonetim.excel_urunleri_oku(await request.body(), {u["kod"] for u in depo.urunler()})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    eklenen = sum(depo.urun_kaydet(u) for u in urunler)
    katalog.yenile()
    depo.log("urun_excel", {"rol": rol}, {"eklenen": eklenen, "guncellenen": len(urunler) - eklenen})
    return {"eklenen": eklenen, "guncellenen": len(urunler) - eklenen}


@app.get("/panel/bayiler")
def bayi_listesi(rol: str = Depends(panel_yetki)):
    return {"bayiler": depo.bayiler()}


@app.post("/panel/bayiler")
async def bayi_kaydet(request: Request, rol: str = Depends(panel_yetki)):
    try:
        g = await _govde(request)
        b = yonetim.bayi_dogrula(g)
        eski = telefon_normalize(str(g.get("eski_telefon") or ""))
        mevcut = {x["telefon"] for x in depo.bayiler()}
        if b["telefon"] in mevcut and b["telefon"] != eski:
            raise DogrulamaHatasi({"telefon": "Bu telefonla kayıtlı bir bayi zaten var."})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    if eski and eski != b["telefon"] and eski in mevcut:
        depo.bayi_telefon_degistir(eski, b["telefon"])
    yeni = depo.bayi_kaydet(b)
    katalog.yenile()
    depo.log("bayi_kaydet", {"rol": rol, "telefon": b["telefon"]}, "eklendi" if yeni else "guncellendi")
    return b


@app.get("/panel/bayiler.xlsx")
def bayi_excel(rol: str = Depends(panel_yetki)):
    return _xlsx(yonetim.bayiler_excel(depo.bayiler()), yonetim.dosya_adi("bayiler"))


@app.post("/panel/bayiler/yukle")
async def bayi_excel_yukle(request: Request, rol: str = Depends(panel_yetki)):
    try:
        bayiler = yonetim.excel_bayileri_oku(await request.body())
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    eklenen = sum(depo.bayi_kaydet(b) for b in bayiler)
    katalog.yenile()
    depo.log("bayi_excel", {"rol": rol}, {"eklenen": eklenen, "guncellenen": len(bayiler) - eklenen})
    return {"eklenen": eklenen, "guncellenen": len(bayiler) - eklenen}


@app.get("/panel/mesajlar")
def mesaj_listesi(rol: str = Depends(panel_yetki)):
    metinler, varsayilan = katalog.veri()["mesajlar"], varsayilan_mesajlar()
    return {"mesajlar": [{"anahtar": k, "baslik": bas, "degiskenler": deg, "metin": metinler.get(k, ""),
                          "varsayilan": varsayilan.get(k, ""), "degisti": metinler.get(k, "") != varsayilan.get(k, "")}
                         for k, (bas, deg) in yonetim.MESAJ_ACIKLAMALARI.items()]}


@app.post("/panel/mesajlar/{anahtar}")
async def mesaj_kaydet(anahtar: str, request: Request, rol: str = Depends(panel_yetki)):
    if anahtar not in yonetim.MESAJ_ACIKLAMALARI:
        return JSONResponse({"hata": "Böyle bir mesaj yok."}, status_code=404)
    try:
        g = await _govde(request)
        metin = str(g.get("metin") or "").strip() if not g.get("varsayilana_don") else varsayilan_mesajlar().get(anahtar, "")
        if not 1 <= len(metin) <= 1500:
            raise DogrulamaHatasi({"metin": "Mesaj 1 ile 1500 karakter arasında olmalı."})
        izinli = set(yonetim.MESAJ_ACIKLAMALARI[anahtar][1].split()) | {"{firma}", "{firma_telefon}"}
        bilinmeyen = sorted(set(re.findall(r"\{[^{}]*\}", metin)) - izinli)
        if bilinmeyen:
            raise DogrulamaHatasi({"metin": "Bu mesajda kullanılamayan alan: " + ", ".join(bilinmeyen)})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    depo.mesaj_kaydet(anahtar, metin)
    katalog.yenile()
    depo.log("mesaj_kaydet", {"rol": rol, "anahtar": anahtar}, None)
    return {"anahtar": anahtar, "metin": metin}


@app.post("/panel/gonderim-modu")
async def gonderim_modu(request: Request, rol: str = Depends(yonetici_yetki)):
    g = await request.json()
    mod = "otomatik" if g.get("mod") == "otomatik" else "onay"
    katalog.ayarlari_kaydet({"gonderim_modu": mod})
    depo.log("gonderim_modu", {"rol": rol}, mod)
    return {"gonderim_modu": mod}


if ayar.DEMO_MODU:
    from .demo import demo_kur
    demo_kur(app, ayar, depo, katalog, asistan, _istemci_adresi)


@app.exception_handler(Exception)
async def genel_hata(request: Request, exc: Exception):
    depo.log("sunucu_hatasi", {"yol": str(request.url.path)}, None, hata=f"{type(exc).__name__}: {exc}")
    return JSONResponse({"hata": "beklenmeyen bir sorun oluştu, kaydedildi"}, status_code=500)
