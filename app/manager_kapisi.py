"""Orkeflow Manager'ın firma kapısı: firmayı bulur ya da açar, giriş bilgisini yollar, var olan firmayla eşleştirir, lisansı
ve hizmeti eşitler. Her istek main.bot_yoneticisi_yetki ile imzalıdır; imza anahtarı yoksa kapı da yoktur.

Üç kural: (1) firma yalnız sabit anahtarla bulunur ("{Manager firma kimliği}:{otomasyon kodu}"), ad ya da e-posta benzerliğine
bakılmaz; (2) geçici şifre hiçbir cevapta ve kayıtta yoktur, yalnız e-postayla gider; (3) hiçbir istek veri silmez.
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from . import kimlik
from .eposta import giris_bilgisi_metni
from .katalog import ornek_veri_yukle
from .yonetim import DogrulamaHatasi

ANAHTAR = re.compile(r"^[A-Za-z0-9_-]{1,64}:[a-z0-9_]{1,40}$")
KOD = re.compile(r"^ORK-\d{1,12}$")
EN_COK_SIRA = 50            # ork-000001, ork-000001-2, ...
TAKILI_SN, BEKLEME_SN = 120, 60
KIM = "bot-yoneticisi"
UCRETLI = ("aylik", "yillik", "ozel")


class Ret(Exception):
    """İstek yapılmadı ve hiçbir şey değişmedi. Manager 4xx'i kesin ret sayar (408, 409, 425 ve 429 dışında)."""

    def __init__(self, mesaj: str, kod: int = 422, alan: str | None = None):
        super().__init__(mesaj)
        self.kod, self.alan = kod, alan

    def cevap(self) -> JSONResponse:
        return JSONResponse({"hata": str(self), **({"hatalar": {self.alan: str(self)}} if self.alan else {})}, status_code=self.kod)


@dataclass
class Baglanti:
    yetki: Callable
    ayar: object
    kok_depo: object
    postane: object
    baglamlar: object
    abonelik: Callable
    bitis_ani: Callable
    simdi: Callable
    govde: Callable
    test_firmasi: str
    deneme_saat: int


def hesap(kok, firma_id: str) -> dict | None:
    """Firmanın ilk yönetici hesabı."""
    return next((k for k in kok.kullanicilar(firma_id=firma_id, rol="firma")), None)


def ozet(kok, f: dict, abonelik: Callable) -> dict:
    """Manager'ın gördüğü özet. Şifre, e-posta adresi ve bot anahtarı yoktur."""
    k = hesap(kok, f["id"])
    return {"id": f["id"], "ad": f["ad"], "durum": f.get("durum"), "kanal": f.get("kanal") or "telegram",
            "telegram_bot": f.get("telegram_bot_adi") if f.get("telegram_bot_gizli") else None, "abonelik": abonelik(f),
            "manager_anahtari": f.get("manager_anahtari"), "hizmet_durumu": f.get("hizmet_durumu") or "aktif",
            "lisans_kaynagi": f.get("lisans_kaynagi"), "surum": int(f.get("manager_surum") or 0),
            "hesap": {"var": bool(k), "sifre_belirlendi": bool(k) and not k["sifre_degismeli"], "son_giris": k["son_giris"] if k else None},
            "giris_bilgisi": {"durum": f.get("giris_bilgisi") or "gerekmez", "tarih": f.get("giris_bilgisi_tarihi")}}


def _metin(v: dict, alan: str) -> str:
    return " ".join(str(v.get(alan) or "").split())


def yonlendirici(m: Baglanti) -> APIRouter:
    kok = m.kok_depo
    y = APIRouter(prefix="/ic/bot-yoneticisi", dependencies=[Depends(m.yetki)])

    async def govde(request: Request) -> dict:
        try:
            return await m.govde(request)
        except DogrulamaHatasi:
            return {}

    def goster(f: dict) -> dict:
        return ozet(kok, f, m.abonelik)

    def anahtar_al(v: dict) -> str:
        a = str(v.get("anahtar") or "")
        if not ANAHTAR.match(a):
            raise Ret("Firma anahtarı geçersiz.", alan="anahtar")
        return a

    def firma_al(v: dict) -> dict:
        f = kok.firma_manager(anahtar_al(v))
        if not f:
            raise Ret("Bu anahtarla eşleşmiş firma yok.", 404)
        return f

    def uc(yol: str):
        """Ret'i cevaba çevirir. Uçlar eşzamanlıdır (async değil): veritabanı ve e-posta beklerken sunucu durmaz."""
        def sar(is_):
            def calis(v: dict = Depends(govde)):
                try:
                    return is_(v)
                except Ret as e:
                    return e.cevap()
            calis.__name__ = is_.__name__
            y.post(yol)(calis)
            return is_
        return sar

    # ------------------------------------------------------------- bul ve aç
    @uc("/firma-bul")
    def firma_bul(v: dict):
        a = anahtar_al(v)
        f = kok.firma_manager(a)
        if f:
            return {"durum": "bulundu", "firma": goster(f)}
        return {"durum": "silinmis" if kok.manager_silinmis_mi(a) else "yok"}

    @uc("/firma-olustur")
    def firma_olustur(v: dict):
        """Firma, yönetici hesabı, varsayılan ayar ve mesajlar tek işlemde yazılır; biri olmazsa hiçbiri kalmaz. Deneme
        başlamaz, örnek ürün ve bayi yüklenmez. Hesap kimsenin bilmediği bir şifreyle açılır (bkz. giris-bilgisi)."""
        a = anahtar_al(v)
        if f := kok.firma_manager(a):
            return goster(f)
        if kok.manager_silinmis_mi(a):
            raise Ret("Bu firma Tezgah'ta kalıcı silinmiş, kendiliğinden yeniden açılmaz.", 410)
        ad, yetkili, eposta, kod = _metin(v, "ad"), _metin(v, "yetkili")[:80], kimlik.eposta_temizle(v.get("eposta")), _metin(v, "kod")
        if not 2 <= len(ad) <= 80:
            raise Ret("Firma adı 2 ile 80 karakter arasında olmalı.", alan="ad")
        if not KOD.match(kod):
            raise Ret("Firma kodu geçersiz.", alan="kod")
        if not kimlik.eposta_gecerli(eposta):
            raise Ret("Geçerli bir e-posta adresi yazın.", alan="eposta")
        ozeti = kimlik.sifre_ozeti(secrets.token_urlsafe(32))
        for sira in range(1, EN_COK_SIRA + 1):
            fid = kod.lower() + (f"-{sira}" if sira > 1 else "")
            if kok.silinmis_mi(fid):
                continue
            d = kok.firma(fid)
            try:
                with d.islem():
                    acildi = kok.manager_firma_ekle(fid, ad, a)
                    if acildi:
                        if kok.kullanici_eposta(eposta):
                            raise _eposta_dolu()
                        ornek_veri_yukle(d, sadece_ayar_ve_mesaj=True)
                        d.ayar_kaydet({"firma_adi": ad, "yetkili_adi": yetkili})
                        kok.kullanici_ekle(fid, eposta, ozeti, "firma", ad=yetkili)
            except Ret:
                raise
            except Exception:
                if kok.kullanici_eposta(eposta) and not kok.firma_manager(a):   # aynı anda başka hesap bu adresi aldı
                    raise _eposta_dolu()
                raise
            if acildi:
                kok.log("firma_acildi", {"firma": fid, "yonetici": KIM}, ad)
                return goster(kok.firma_al(fid))
            if f := kok.firma_manager(a):       # aynı istek aynı anda iki kez geldi; ilki açtı
                return goster(f)
        raise Ret("Firma için boş kimlik bulunamadı.")

    def _eposta_dolu() -> Ret:
        return Ret("Bu e-posta başka bir panel hesabında kayıtlı. Firmaya ait başka bir adres yazın.", alan="eposta")

    # ------------------------------------------------------------- giriş bilgisi
    @uc("/giris-bilgisi")
    def giris_bilgisi(v: dict):
        """Geçici şifreyi üretip e-postayla yollar. Gönderilmişse yeniden göndermez (yeniden: true istenmedikçe). Müşteri
        kendi şifresini belirlediyse ona hiç dokunulmaz. eposta: yalnız ilk girişten önce yanlış adresi düzeltir."""
        f = firma_al(v)
        k = hesap(kok, f["id"])
        if not f.get("giris_bilgisi"):          # eşleştirilmiş eski firma: hesapları zaten var
            return goster(f)
        if not k:
            raise Ret("Firmanın yönetici hesabı yok. Tezgah Teknik Yönetim ekranından kullanıcı ekleyin.")
        if not k["sifre_degismeli"]:
            if f["giris_bilgisi"] != "gonderildi":
                kok.firma_guncelle(f["id"], giris_bilgisi="gonderildi", giris_bilgisi_tarihi=k["son_giris"])
            return goster(kok.firma_al(f["id"]))
        if f["giris_bilgisi"] == "gonderildi" and v.get("yeniden") is not True:
            return goster(f)
        if not k["aktif"]:
            raise Ret("Firmanın yönetici hesabı kapalı. Önce Tezgah'tan açın.")
        eposta = kimlik.eposta_temizle(v.get("eposta")) or k["eposta"]
        if not kimlik.eposta_gecerli(eposta):
            raise Ret("Geçerli bir e-posta adresi yazın.", alan="eposta")
        an = m.simdi()
        once = lambda sn: (an - timedelta(seconds=sn)).isoformat(timespec="seconds")   # noqa: E731
        if not kok.giris_gonderimi_al(f["id"], once(TAKILI_SN), once(BEKLEME_SN)):
            raise Ret("Giriş bilgileri az önce gönderildi ya da şu an gönderiliyor. Bir dakika sonra yeniden deneyin.", 429)
        durum, hata = "hata", None
        try:
            if eposta != k["eposta"] and not kok.kullanici_eposta_duzelt(k["id"], eposta):
                raise _eposta_dolu() if kok.kullanici_eposta(eposta) else Ret("Müşteri giriş yaptığı için e-posta buradan değişmez.", alan="eposta")
            if not m.postane.hazir:
                raise RuntimeError("e-posta gönderimi kurulmadı")
            sifre = kimlik.gecici_sifre()
            bitis = (an + timedelta(days=kimlik.GECICI_SIFRE_GUN)).isoformat(timespec="seconds")
            kok.kullanici_sifre_yaz(k["id"], kimlik.sifre_ozeti(sifre), sifre_degismeli=True, gecici_bitis=bitis)
            konu, metin = giris_bilgisi_metni(k["ad"], f["ad"], eposta, sifre, m.ayar.PANEL_ADRESI or "", kimlik.GECICI_SIFRE_GUN, True)
            m.postane.gonder(eposta, konu, metin)
            durum = "gonderildi"
        except Ret:
            raise
        except Exception as e:                  # ayrıntı yalnız kayıtta; servisin cevap gövdesi kayda da yazılmaz
            hata = f"{type(e).__name__}: {str(e).split(':')[0][:120]}"
        finally:
            kok.firma_guncelle(f["id"], giris_bilgisi=durum, giris_bilgisi_tarihi=m.simdi().isoformat(timespec="seconds"))
        kok.log("gecici_sifre", {"kullanici": k["id"], "firma": f["id"], "yonetici": KIM}, "eposta" if durum == "gonderildi" else None, hata=hata)
        return goster(kok.firma_al(f["id"]))

    # ------------------------------------------------------------- eşleştirme
    @uc("/eslestir")
    def eslestir(v: dict):
        """Var olan firmaya anahtarı yazar; bot, ürün, bayi, sipariş, kullanıcı ve süre değişmez."""
        a, fid = anahtar_al(v), str(v.get("firma_id") or "").strip().lower()
        if not kok.firma_al(fid):
            raise Ret("Bu kimlikle bir Tezgah firması yok.", 404)
        if not kok.manager_esle(fid, a):
            raise Ret("Bu Tezgah firması ya da Manager firması başka bir kayıtla eşleşmiş.")
        kok.log("manager_esle", {"firma": fid, "yonetici": KIM}, "eslesti")
        return goster(kok.firma_al(fid))

    @uc("/eslestirme-kaldir")
    def eslestirme_kaldir(v: dict):
        """Yanlış eşleştirmeyi geri alır. Manager'ın açtığı ya da lisansını yönettiği firmada yapılamaz (kayıt sahipsiz kalmasın).
        birak: Manager'da firma kalıcı siliniyor. Buradaki veri silinmez; hizmet durur, firma ileride yeniden eşleştirilebilir."""
        birak = v.get("birak") is True
        with kok.islem():
            f = kok.firma_manager(anahtar_al(v), kilitle=True)
            if not f:
                return {"kaldirildi": True}
            if f.get("lisans_kaynagi") == "manager" and not birak:
                raise Ret("Bu firmayı Orkeflow Manager yönetiyor, eşleştirmesi kaldırılamaz.")
            kok.firma_guncelle(f["id"], manager_anahtari=None, hizmet_durumu="durduruldu" if birak else "aktif", manager_surum=0)
        m.baglamlar.unut(f["id"])
        kok.log("manager_esle", {"firma": f["id"], "yonetici": KIM}, "birakildi" if birak else "kaldirildi")
        return {"kaldirildi": True}

    # ------------------------------------------------------------- lisans ve hizmet
    def _yerel(ham) -> datetime:
        """Manager UTC yollar; Tezgah kayıtları saat dilimsiz Türkiye saatidir."""
        try:
            t = datetime.fromisoformat(str(ham))
        except ValueError:
            t = None
        if t is None or t.tzinfo is None:
            raise Ret("Lisans tarihi geçersiz.", alan="lisans")
        return t.astimezone(ZoneInfo(m.ayar.SAAT_DILIMI)).replace(tzinfo=None, microsecond=0)

    def _lisans_alanlari(f: dict, l: dict) -> dict:
        tur = l.get("tur") if isinstance(l, dict) else None
        if tur not in ("deneme", "suresiz", *UCRETLI):
            raise Ret("Lisans türü tanınmadı.", alan="lisans")
        if f["id"] == m.test_firmasi:           # test firması her zaman süresizdir
            return {}
        if tur == "suresiz":
            return {"plan": "suresiz", "lisans_kaynagi": "manager"}
        bas, bitis = _yerel(l.get("baslangic")), _yerel(l.get("bitis"))
        if bitis <= bas:
            raise Ret("Lisans bitişi başlangıçtan sonra olmalı.", alan="lisans")
        plan = f.get("plan") or "suresiz"
        if tur == "deneme":
            if plan == "deneme" and f.get("lisans_kaynagi") == "manager" and f.get("deneme_baslangic") == bas.isoformat():
                return {}                       # aynı denemenin tekrarı; süre uzamaz
            if plan != "baslamadi" or f.get("deneme_baslangic"):
                raise Ret("Bu firma deneme hakkını kullanmış ya da ücretli üye olmuş. İkinci deneme başlatılamaz.")
            return {"plan": "deneme", "lisans_kaynagi": "manager", "_bas": bas.isoformat(),
                    "deneme_bitis": min(bitis, bas + timedelta(hours=m.deneme_saat)).isoformat()}
        if f.get("lisans_kaynagi") != "manager":    # yönetim ilk kez Manager'a geçiyor: geçerli süre kısalmasın
            if plan == "suresiz":
                raise Ret("Firma Tezgah'ta süresiz üye. Bu lisans süresini kısaltır, süresiz lisans verin.")
            var = m.bitis_ani(f.get("deneme_bitis") if plan == "deneme" else f.get("abonelik_bitis")) if plan in ("deneme", "aktif") else None
            if var and var > m.simdi() and bitis < var:
                raise Ret(f"Firmanın Tezgah'taki süresi {(var - timedelta(seconds=1)).strftime('%d.%m.%Y')} gününe kadar geçerli. Bu lisans onu kısaltır.")
        return {"plan": "aktif", "abonelik_bitis": bitis.isoformat(), "lisans_kaynagi": "manager"}

    @uc("/hizmet")
    def hizmet(v: dict):
        """Manager'ın istediği son hal. surum her değişiklikte büyür; geç gelen eski istek yeniyi ezmez. lisans boşsa yalnız
        hizmet durumu yazılır. Durdurmada sipariş alımı kapanır, panel salt okunur açık kalır, veri silinmez.
        denetle: hiçbir şey yazmadan bu lisansın kabul edilip edilmeyeceğini söyler (sürüme bakılmaz)."""
        if v.get("denetle") is True:
            if v.get("lisans"):
                _lisans_alanlari(firma_al(v), v["lisans"])
            return {"uygun": True}
        surum, durum = v.get("surum"), v.get("hizmet")
        if type(surum) is not int or not 1 <= surum < 2 ** 31:
            raise Ret("Sürüm geçersiz.", alan="surum")
        if durum not in ("aktif", "durduruldu"):
            raise Ret("Hizmet durumu geçersiz.", alan="hizmet")
        a, uygulandi = anahtar_al(v), False
        with kok.islem():
            f = kok.firma_manager(a, kilitle=True)
            if not f:
                raise Ret("Bu anahtarla eşleşmiş firma yok.", 404)
            if surum >= int(f.get("manager_surum") or 0):
                yeni = {"hizmet_durumu": durum, **(_lisans_alanlari(f, v["lisans"]) if v.get("lisans") else {})}
                bas = yeni.pop("_bas", None)
                degisen = {x: d for x, d in yeni.items() if f.get(x) != d}
                if bas:
                    if not kok.deneme_baslat(f["id"], bas, yeni.pop("deneme_bitis")):
                        raise Ret("Bu firmanın deneme hakkı kullanılmış. İkinci deneme başlatılamaz.")
                    yeni.pop("plan")
                kok.firma_guncelle(f["id"], manager_surum=surum, **yeni)
                uygulandi = True
        f = kok.firma_al(f["id"])
        if uygulandi and degisen:
            m.baglamlar.unut(f["id"])
            kok.log("manager_hizmet", {"firma": f["id"], "yonetici": KIM}, degisen)
        return {"uygulandi": uygulandi, "surum": int(f["manager_surum"]), "firma": goster(f)}

    return y
