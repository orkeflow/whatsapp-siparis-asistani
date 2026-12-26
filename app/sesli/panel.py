"""Sesli sipariş paneli (/sesli): siparişler listelenir, durum değiştirilir, ürün adı önerileri karara bağlanır.

Giriş, rol ve firma Yazılı'nın oturumundan gelir (main.sesli_yetki): firma kimliği adres, form ya da çerezden alınmaz.
Uçlar bilerek eşzamanlıdır (def): sesli veritabanı beklerken sunucunun geri kalanı durmaz."""
import hmac
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader

from . import bicim, ogrenme, panel_veri
from .db import baglanti
from .siparis import TR_SAATI

log = logging.getLogger("tezgah.panel")

BASLIKLAR = {
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}
sablonlar = Environment(loader=FileSystemLoader(Path(__file__).parent / "sablonlar"), autoescape=True)
sablonlar.filters["tl"] = bicim.tl
sablonlar.globals["DURUMLAR"] = panel_veri.DURUMLAR


@dataclass(frozen=True)
class Oturum:
    """Doğrulanmış istek: sesli firma (sayısal), Yazılı firma kimliği (sekme denetimi için), kişi ve izinleri."""
    firma_id: int
    firma: str
    ad: str
    kim: str
    csrf: str
    izinler: frozenset

    @property
    def oneri_izni(self) -> bool:
        return "urun.duzenle" in self.izinler

    def ilerletebilir(self, durum: str) -> bool:
        return ("siparis.karar" if durum == "iptal" else "siparis.ilerlet") in self.izinler


def _sayfa(ad: str, http_kodu: int = 200, **v) -> HTMLResponse:
    return HTMLResponse(sablonlar.get_template(ad).render(**v), status_code=http_kodu, headers=BASLIKLAR)


def mesaj(baslik: str, metin: str, durum: int, git: str = "/sesli", dugme: str = "Siparişlere dön") -> HTMLResponse:
    return _sayfa("mesaj.html", durum, baslik=baslik, metin=metin, git=git, dugme=dugme)


def _git(adres: str) -> RedirectResponse:
    return RedirectResponse(adres, status_code=303, headers=BASLIKLAR)


def _tarih(metin: str | None, varsayilan: date) -> date:
    try:
        return date.fromisoformat(metin) if metin else varsayilan
    except ValueError:
        return varsayilan


def yonlendirici(yetki: Callable, form: Callable) -> APIRouter:
    """yetki: isteği Oturum'a çevirir ya da reddeder. form: gövdedeki alanları okur."""
    y = APIRouter(prefix="/sesli")

    def _oneri_sayisi(c, o: Oturum) -> int:
        return panel_veri.oneri_sayisi(c, o.firma_id) if o.oneri_izni else 0

    def _eski_form(o: Oturum, alanlar: dict) -> HTMLResponse | None:
        """Form başka firma, başka oturum ya da başka siteden geldiyse hiçbir işlem yapılmaz."""
        if hmac.compare_digest(o.csrf.encode(), alanlar.get("csrf", "").encode()):
            return None
        return mesaj("İşlem yapılmadı", "Bu sayfa güncel değil ya da oturumunuz değişti. Siparişi yeniden açıp deneyin.", 403)

    def _yetkisiz() -> HTMLResponse:
        return mesaj("Yetkiniz yok", "Bu işlemi yapma yetkiniz yok. Firma yöneticinizden isteyebilirsiniz.", 403)

    # --- siparişler ---

    @y.get("")
    def liste(bas: str | None = None, bit: str | None = None, durum: str | None = None, ara: str | None = None,
              o: Oturum = Depends(yetki)):
        bugun = datetime.now(TR_SAATI).date()
        b1, b2 = _tarih(bas, bugun), _tarih(bit, bugun)
        if b2 < b1:
            b1, b2 = b2, b1
        durum = durum if durum in panel_veri.DURUMLAR else ""
        with baglanti() as c:
            hepsi = panel_veri.siparisler(c, o.firma_id, bas=b1, bit=b2, ara=ara)
            oneri = _oneri_sayisi(c, o)
        sayac = {d: sum(1 for s in hepsi if s["durum"] == d) for d in panel_veri.DURUMLAR}
        satirlar = [s for s in hepsi if not durum or s["durum"] == durum]
        hizli = [("Bugün", bugun, bugun), ("Dün", bugun - timedelta(days=1), bugun - timedelta(days=1)),
                 ("Son 7 gün", bugun - timedelta(days=6), bugun), ("Son 30 gün", bugun - timedelta(days=29), bugun)]
        return _sayfa("liste.html", oturum=o, oneri_sayisi=oneri, siparisler=satirlar, sayac=sayac, adet=len(hepsi),
                      bas=b1.isoformat(), bit=b2.isoformat(), durum=durum, ara=ara or "",
                      hizli=[(ad, x.isoformat(), z.isoformat(), x == b1 and z == b2) for ad, x, z in hizli],
                      toplam=sum(s["toplam"] for s in satirlar if s["durum"] != "iptal"))

    @y.get("/siparis/{no}")
    def ayrinti(no: str, o: Oturum = Depends(yetki)):
        with baglanti() as c:
            s = panel_veri.siparis(c, o.firma_id, no)
            oneri = _oneri_sayisi(c, o)
        if not s:
            return mesaj("Sipariş bulunamadı", "Bu numarada bir sipariş yok.", 404)
        s["sonraki"] = [d for d in s["sonraki"] if o.ilerletebilir(d)]
        return _sayfa("siparis.html", oturum=o, oneri_sayisi=oneri, s=s)

    @y.post("/siparis/{no}/durum")
    def durum_degistir(no: str, o: Oturum = Depends(yetki), alanlar: dict = Depends(form)):
        if eski := _eski_form(o, alanlar):
            return eski
        yeni = alanlar.get("durum", "")
        if not o.ilerletebilir(yeni):
            return _yetkisiz()
        try:
            with baglanti() as c:
                d = panel_veri.durum_degistir(c, o.firma_id, no, yeni, o.kim)
        except panel_veri.DurumHatasi as e:
            return mesaj("Durum değiştirilemedi", str(e), 409)
        log.info("panel_durum firma=%s no=%s %s->%s", o.firma_id, no, d["eski"], d["yeni"])
        return _git(f"/sesli/siparis/{quote(no)}")

    @y.get("/durum.json")
    def durum_ozeti(o: Oturum = Depends(yetki)) -> Response:
        """Panel sayfaları 15 saniyede bir sorar: yeni sipariş geldiyse zil çalar."""
        with baglanti() as c:
            v = panel_veri.son_durum(c, o.firma_id)
        return JSONResponse(v if o.oneri_izni else {**v, "oneri": 0}, headers=BASLIKLAR)

    # --- ürün adı önerileri ---

    @y.get("/oneriler")
    def oneriler(o: Oturum = Depends(yetki)):
        if not o.oneri_izni:
            return _yetkisiz()
        with baglanti() as c:
            bekleyen = panel_veri.bekleyen_oneriler(c, o.firma_id)
        return _sayfa("oneriler.html", oturum=o, oneri_sayisi=len(bekleyen), oneriler=bekleyen)

    @y.post("/oneri/{oneri_id}")
    def oneri_karari(oneri_id: int, o: Oturum = Depends(yetki), alanlar: dict = Depends(form)):
        if eski := _eski_form(o, alanlar):
            return eski
        if not o.oneri_izni:
            return _yetkisiz()
        if alanlar.get("karar") not in ("e", "h"):
            return mesaj("Karar anlaşılmadı", "Ekle ya da Ekleme düğmesine basın.", 400)
        with baglanti() as c:
            sonuc = ogrenme.oneri_karari(c, o.firma_id, oneri_id, alanlar["karar"] == "e", o.kim)
        if not sonuc:
            return mesaj("Öneri bulunamadı", "Bu öneri yok ya da başka bir firmaya ait.", 404)
        log.info("panel_oneri firma=%s oneri=%s %s", o.firma_id, oneri_id, sonuc["durum"])
        return _git("/sesli/oneriler")

    return y
