"""Herkese açık demo: tarayıcıdan, WhatsApp'sız, asıl sistemle aynı sipariş motoru.

Yalnız DEMO_MODU=evet iken bağlanır. Demo ayrı bir Railway servisinde, kendi veritabanıyla ve
hiçbir WhatsApp anahtarı olmadan çalışır; buradan kimseye mesaj gidemez.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from .katalog import ornek_veri_yukle
from .oturum import sunucu_sirri

DEMO_AYARLARI = {"firma_adi": "Akdeniz Gıda (Demo)", "kurulum_tamam": "evet", "gonderim_modu": "onay",
                 "toptanci_telefon": ""}
MESAJ_SINIRI = 500


# Adres başlığı ziyaretçi tarafından değiştirilebilir; bu yüzden adres sınırının yanında herkes için ortak üst sınır var.
GENEL_OTURUM_SINIRI = 300   # 10 dakikada açılabilecek toplam demo oturumu
GENEL_MESAJ_SINIRI = 3000   # 10 dakikada toplam demo mesajı


class HizSiniri:
    """Anahtar (IP) başına kayan pencere sayacı (tek süreç için yeterli). Kayıt sayısı sınırlı tutulur."""
    EN_COK_ANAHTAR = 10000

    def __init__(self, adet: int, pencere_sn: int):
        self.adet, self.pencere = adet, pencere_sn
        self._kayit: dict[str, list[float]] = {}
        self._kilit = threading.Lock()

    def izin(self, anahtar: str, adet: int | None = None) -> bool:
        adet = self.adet if adet is None else adet
        with self._kilit:
            simdi = time.time()
            if len(self._kayit) >= self.EN_COK_ANAHTAR:  # süresi geçmiş anahtarları at
                self._kayit = {a: l for a, l in self._kayit.items() if l and simdi - l[-1] < self.pencere}
            liste = [t for t in self._kayit.get(anahtar, []) if simdi - t < self.pencere]
            if len(liste) >= adet:
                self._kayit[anahtar] = liste
                return False
            liste.append(simdi)
            self._kayit[anahtar] = liste
            return True


def demo_sifirla(depo, katalog) -> None:
    """Bütün demo verisini siler, örnek ürün, bayi, mesaj ve ayarları yeniden yükler."""
    depo.tum_verileri_sil()
    ornek_veri_yukle(depo)
    depo.ayar_kaydet(DEMO_AYARLARI)
    katalog.yenile()
    depo.log("demo_sifirla", None, "örnek veriler yüklendi")


def demo_kur(app: FastAPI, ayar, depo, katalog, asistan, istemci_adresi) -> None:
    klasor = Path(__file__).parent
    amblem = "data:image/png;base64," + base64.b64encode((klasor / "orkeflow-emblem-128.png").read_bytes()).decode()
    html = (klasor / "demo.html").read_text(encoding="utf-8").replace("{{AMBLEM}}", amblem)
    anahtar = sunucu_sirri(ayar.OTURUM_ANAHTARI, "demo")
    mesaj_siniri, oturum_siniri, sifirlama_siniri = HizSiniri(60, 600), HizSiniri(15, 600), HizSiniri(1, 60)
    genel_siniri = HizSiniri(0, 600)  # adet her çağrıda verilir (GENEL_*_SINIRI; testte değiştirilebilir)

    # ilk açılışta firma formu çıkmasın, demo adı görünsün
    if katalog.ayar_degeri("kurulum_tamam") != "evet":
        depo.ayar_kaydet(DEMO_AYARLARI)
        katalog.yenile()

    def imza(tel: str) -> str:
        return hmac.new(anahtar, tel.encode(), hashlib.sha256).hexdigest()[:24]

    def oturum_coz(belirtec: str) -> str | None:
        tel, _, imz = str(belirtec or "").partition(".")
        if len(tel) == 12 and tel.isdigit() and hmac.compare_digest(imza(tel), imz):
            return tel
        return None

    @app.get("/demo", response_class=HTMLResponse)
    def demo_sayfa():
        return html.replace("{{MUSTERI_SIFRE}}", ayar.MUSTERI_SIFRE or "")

    @app.post("/demo/oturum")
    def demo_oturum(request: Request):
        if not oturum_siniri.izin(istemci_adresi(request)) or not genel_siniri.izin("oturum", GENEL_OTURUM_SINIRI):
            return JSONResponse({"hata": "Çok fazla deneme açıldı, lütfen birkaç dakika sonra tekrar deneyin."}, status_code=429)
        tel = "90555" + "".join(secrets.choice("0123456789") for _ in range(7))
        ad = "Demo Bayi " + tel[-4:]
        depo.bayi_kaydet({"telefon": tel, "bayi_adi": ad, "iskonto_orani": 5, "aktif": True})
        katalog.yenile()
        depo.log("demo_oturum", {"bayi": ad}, None)
        return {"oturum": f"{tel}.{imza(tel)}", "bayi": ad, "iskonto": 5}

    @app.post("/demo/mesaj")
    async def demo_mesaj(request: Request):
        if not mesaj_siniri.izin(istemci_adresi(request)) or not genel_siniri.izin("mesaj", GENEL_MESAJ_SINIRI):
            return JSONResponse({"hata": "Çok hızlı mesaj gönderildi, lütfen biraz bekleyin."}, status_code=429)
        try:
            g = await request.json()
        except ValueError:
            g = None
        if not isinstance(g, dict):
            return JSONResponse({"hata": "Mesaj okunamadı."}, status_code=400)
        tel = oturum_coz(g.get("oturum"))
        if not tel:
            return JSONResponse({"hata": "Demo oturumu bulunamadı, sayfayı yenileyin."}, status_code=401)
        metin = str(g.get("metin") or "").strip()[:MESAJ_SINIRI]
        if not metin:
            return JSONResponse({"hata": "Boş mesaj gönderilemez."}, status_code=422)
        # demo sıfırlandıysa ziyaretçinin bayi kaydı silinmiştir: sessizce yeniden aç
        if not g.get("kayitsiz") and not katalog.bayi(tel):
            depo.bayi_kaydet({"telefon": tel, "bayi_adi": "Demo Bayi " + tel[-4:], "iskonto_orani": 5, "aktif": True})
            katalog.yenile()
        # "kayıtsız numara" denemesi: ziyaretçiye ait ama hiç kaydedilmemiş bir numara
        gonderen = "90539" + tel[-7:] if g.get("kayitsiz") else tel
        cevaplar = [c for c in asistan.mesaj_isle(gonderen, metin) if c["tur"] == "bayi_cevap"]
        return {"cevaplar": [c["metin"] for c in cevaplar], "butonlar": [c.get("butonlar") for c in cevaplar]}

    @app.get("/demo/ozet")
    def demo_ozet():
        an = asistan._simdi()
        gun = an.strftime("%Y-%m-%d")
        siparisler = depo.siparisler(gun=gun, limit=50)
        return {
            "firma": katalog.ayar_degeri("firma_adi", "Demo"),
            "mesai": asistan.mesai_icinde(an),
            "siparisler": [{k: s[k] for k in ("siparis_no", "tarih", "bayi_adi", "kalemler", "toplam", "durum")} for s in siparisler[:8]],
            "siparis_sayisi": len(siparisler),
            "tutar": round(sum(s["toplam"] for s in siparisler if not s["durum"].startswith("iptal")), 2),
            "stok_yok": [{"urun_adi": s["urun_adi"], "bayi_adi": s["bayi_adi"], "tarih": s["tarih"]} for s in depo.stok_yok_talepler(gun)[:6]],
        }

    @app.post("/demo/sifirla")
    def demo_sifirla_uc(request: Request):
        if not sifirlama_siniri.izin("genel"):
            return JSONResponse({"hata": "Demo az önce sıfırlandı, bir dakika sonra tekrar deneyin."}, status_code=429)
        demo_sifirla(depo, katalog)
        return {"ok": True}
