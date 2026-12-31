"""Sunucu: Telegram ve (kenardaki) WhatsApp webhook'ları, test ucu, panel, yönetim ve gün sonu icmali zamanlayıcısı.

İki modda çalışır:
- tek firma (COK_FIRMA boş; demo ve deneme): bütün veri 'varsayilan' firmasında, giriş iki ortak şifreyle.
- çok firma (COK_FIRMA=evet; gerçek müşteriler): her firma yalnız kendi verisini görür (sorgu süzgeci + Postgres RLS),
  giriş e-posta ve şifreyle, gelen WhatsApp mesajı yazıldığı numaraya göre firmaya gider, firmaları Orkeflow
  yöneticisi /yonetim sayfasından açar ve yönetir.
"""
from __future__ import annotations

import functools
import hashlib
import hmac
import html
import json
import math
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.concurrency import run_in_threadpool

from .akis import miktar_yaz, para
from .ayarlar import Ayar
from .baglam import Baglam, Baglamlar
from .depo import FIRMA_KIMLIGI, VARSAYILAN_FIRMA, DegerDegisti, Depo, Kisi, SurumCakismasi, _simdi, sade_durum
from .katalog import gelen_numara, ornek_veri_yukle, telefon_normalize, varsayilan_mesajlar
from . import hata_bildirimi, kapso, kimlik, manager_kapisi, panel_uclari, raporlar, sorgular, teknik_yonetim, telegram, yetki, yonetim
from .menu import Menu
from .siparis_ekranlari import YarimIs
from .siparis_servisi import IslemHatasi, SiparisServisi, toptanci_karar_dugmeleri
from .toptanci_menu import ToptanciMenu
from .bayi_siparisleri import BayiSiparisleri
from .eposta import Postane, giris_bilgisi_metni
from .yonetim import DogrulamaHatasi
from .oturum import CEREZ, SURE_SN, Oturum, sekme_anahtari
from .urun_arama import Gomucu
from .yapay_zeka import YapayZeka
from .kasa import Kasa
from .sesli import db as sesli_db, panel as sesli_panel, panel_veri as sesli_veri, telefon as sesli_telefon
from .mesajlasma import sade_hata
from .mesajlasma import gelen_mesajlar, imza_dogru, kapso_gelen_mesajlar, kapso_imza_dogru
from .teknisyen import SahipPostasi, Teknisyen, hata_kaydet

ayar = Ayar()
COK = ayar.COK_FIRMA
if COK:
    if ayar.DEMO_MODU:
        raise RuntimeError("Demo modu çok firmalı kurulumda açılamaz.")
    if ayar.DATABASE_URL.startswith("postgres") and not ayar.DATABASE_ADMIN_URL:
        raise RuntimeError("Çok firmalı Postgres kurulumu DATABASE_ADMIN_URL (tabloları kuran yönetici) ister.")
    kok_depo = Depo(ayar.DATABASE_URL, firma_id=None, yonetici_url=ayar.DATABASE_ADMIN_URL or None, rls=True)
    if kok_depo.pg:
        kok_depo.rls_dogrula()
    kullanici_cerezi = kimlik.KullaniciCerezi(ayar.OTURUM_ANAHTARI, SURE_SN)
else:
    kok_depo = Depo(ayar.DATABASE_URL)
    kullanici_cerezi = None
kasa = Kasa(ayar.SIFRELEME_ANAHTARI)
baglamlar = Baglamlar(kok_depo, ayar, yz=YapayZeka(ayar.OPENAI_API_KEY, ayar.OPENAI_MODEL) if ayar.yapay_zeka_acik else None,
                      cok_firma=COK,
                      gomucu=Gomucu(ayar.OPENAI_API_KEY, ayar.OPENAI_GOMME_MODELI) if ayar.anlam_aramasi_acik else None, kasa=kasa)
if COK:
    depo = kok_depo                       # yalnız sistem işleri (firma seçilmeden firma verisine erişilemez)
    katalog = asistan = postaci = None
else:
    _b = baglamlar.al(VARSAYILAN_FIRMA)
    depo, katalog, asistan, postaci = _b.depo, _b.katalog, _b.asistan, _b.postaci
postane = Postane(ayar)
zamanlayici = BackgroundScheduler(timezone=ayar.SAAT_DILIMI)
PANEL_HTML = (Path(__file__).parent / "panel.html").read_text(encoding="utf-8").replace("{{V}}", "v-" + panel_uclari.varlik_surumu())
GIRIS_HTML = (Path(__file__).parent / "giris.html").read_text(encoding="utf-8").replace("{{V}}", "v-" + panel_uclari.varlik_surumu())
TANITIM_HTML = (Path(__file__).parent / "tanitim.html").read_text(encoding="utf-8").replace("{{V}}", "v-" + panel_uclari.varlik_surumu())
TANITIM_ADRESI = "https://tezgah.orkeflow.com"
YONETIM_HTML = (Path(__file__).parent / "yonetim.html").read_text(encoding="utf-8").replace("{{V}}", "v-" + panel_uclari.varlik_surumu())
sesli_panel.sablonlar.globals["V"] = "v-" + panel_uclari.varlik_surumu()
SECIM_HTML = sesli_panel.sablonlar.from_string((Path(__file__).parent / "secim.html").read_text(encoding="utf-8"))
SEKME_BETIGI = "<script>\n" + (Path(__file__).parent / "sekme.js").read_text(encoding="utf-8") + "</script>"
oturum = Oturum(ayar.PANEL_SIFRE, ayar.MUSTERI_SIFRE, ayar.OTURUM_ANAHTARI)  # çok firmada yalnız deneme sınırı için kullanılır
TEST_FIRMASI = "orkeflow-test"   # telefon testlerinin firması: süresiz, numarası yeni akışlarla değişmez
MANAGER_YONETIR = "Bu firmanın deneme ve üyeliği Orkeflow Manager'dan yönetilir. Değişikliği orada yapın."
DENEME_SAAT = 336   # 14 gün; firma başına bir kez, yalnız Orkeflow yöneticisi başlatır


def _yonetici_hesabi_kur() -> None:
    """Çok firma: Orkeflow yöneticisi yoksa YONETICI_EPOSTA + PANEL_SIFRE ile bir kez oluşturulur.
    Sonrasında şifre veritabanındadır; PANEL_SIFRE değişse de hesaba dokunulmaz."""
    if not (ayar.YONETICI_EPOSTA and ayar.PANEL_SIFRE) or kok_depo.kullanici_eposta(ayar.YONETICI_EPOSTA):
        return
    if len(ayar.PANEL_SIFRE) < kimlik.SIFRE_EN_AZ:
        raise RuntimeError(f"PANEL_SIFRE en az {kimlik.SIFRE_EN_AZ} karakter olmalı.")
    kok_depo.kullanici_ekle(None, ayar.YONETICI_EPOSTA, kimlik.sifre_ozeti(ayar.PANEL_SIFRE), "orkeflow", ad="Orkeflow",
                            sifre_degismeli=False)
    kok_depo.log("yonetici_hesabi", ayar.YONETICI_EPOSTA, "oluşturuldu")


if COK:
    _yonetici_hesabi_kur()


def icmal_kontrol(b: Baglam | None = None, zorla: bool = False, gun: str | None = None) -> dict | None:
    """Her dakika çalışır; icmal saati geldiyse ve bugün hazırlanmadıysa icmali hazırlar.
    Sipariş olmayan gün rapor gönderilmez (panelden elle istenirse gider). b verilmezse tek firmanın bağlamı."""
    b = b or baglamlar.al(VARSAYILAN_FIRMA)
    try:
        an = b.asistan._simdi()
        gun = gun or an.strftime("%Y-%m-%d")
        saat = b.katalog.ayar_degeri("icmal_saati", "18:30")
        if not zorla and (an.strftime("%H:%M") < saat or b.depo.log_var_mi("icmal", gun)):
            return None
        r = b.asistan.icmal_hazirla(gun)
        if not r["siparis_sayisi"] and not zorla:
            b.depo.log("icmal", gun, {"atlandi": "sipariş yok"})
            return None
        sonuc = _raporu_gonder(b, r, gun)
        b.depo.log("icmal", gun, {"metin": r["metin"], "sonuc": sonuc})
        return {"metin": r["metin"], "sonuc": sonuc}
    except Exception as e:
        b.depo.log("icmal", None, None, hata=f"{type(e).__name__}: {e}")
        hata_kaydet(b.depo, exc=e, nerede="icmal")
        b.postaci.ilet([{"alici": None, "metin": f"Gün sonu icmali hazırlanamadı: {e}", "tur": "hata_bildirimi"}])
        return None


RAPOR_KANALLARI = ("telegram", "eposta", "ikisi")


def _raporu_gonder(b: Baglam, r: dict, gun: str) -> list:
    """Gün sonu raporu firmanın seçtiği yoldan gider: Telegram (rapor numarası), e-posta ya da ikisi.
    E-posta gidemezse rapor kaybolmasın diye Telegram'dan da gönderilir."""
    kanal = b.katalog.ayar_degeri("rapor_kanali", "telegram")
    adres = b.katalog.ayar_degeri("rapor_eposta", "")
    sonuc = []
    eposta_gitti = False
    if kanal in ("eposta", "ikisi") and adres:
        firma = b.katalog.ayar_degeri("firma_adi", "")
        konu = f"{firma} gün sonu raporu · {gun[8:10]}.{gun[5:7]}.{gun[:4]}".strip()
        try:
            postane.gonder(adres, konu, r["metin"] + "\n\nOrkeflow · Tezgah Yazılı Sipariş")
            eposta_gitti = True
            sonuc.append({"durum": "gonderildi", "kanal": "eposta"})
        except Exception as e:
            b.depo.log("icmal_eposta", gun, None, hata=f"{type(e).__name__}: {e}")
            hata_kaydet(b.depo, exc=e, nerede="icmal_eposta")
            sonuc.append({"durum": "hata", "kanal": "eposta"})
    if kanal != "eposta" or not eposta_gitti:
        sonuc += b.postaci.ilet([{"alici": None, "metin": r["metin"], "tur": "icmal", "ozet": r["ozet"]}])
    return sonuc


def icmal_hepsi() -> None:
    """Bütün aktif firmaların icmalini kontrol eder; bir firmanın hatası diğerlerini durdurmaz."""
    try:
        firmalar = baglamlar.aktif_firmalar()
    except Exception as e:
        kok_depo.log("icmal_hepsi", None, None, hata=f"{type(e).__name__}: {e}")
        return
    for fid in firmalar:
        try:
            icmal_kontrol(baglamlar.al(fid))
        except Exception as e:
            kok_depo.log("icmal_hepsi", fid, None, hata=f"{type(e).__name__}: {e}")


HATIRLATMA_SAATLERI = (9, 21)   # gece haber gitmez; saatlik iş gündüz ilk fırsatta yollar


def _tarih_tr(metin: str) -> str:
    an = _bitis_ani(metin)
    return an.strftime("%d.%m.%Y %H:%M") if an else str(metin)


def abonelik_hatirlatma_hepsi(an: datetime | None = None) -> None:
    """Deneme/abonelik bitişi haberi: bitime 3 günden az kalınca ve bitince firma sahibine (rapor numarası) ve
    Orkeflow'a birer kez. Eskiden süre sessizce bitiyor, bayi mesajları kimse fark etmeden düşüyordu (2026-12-07)."""
    an = an or _tr_simdi()
    if not (HATIRLATMA_SAATLERI[0] <= an.hour < HATIRLATMA_SAATLERI[1]):
        return
    try:
        firmalar = kok_depo.firmalar()
    except Exception as e:
        kok_depo.log("abonelik_hatirlatma", None, None, hata=f"{type(e).__name__}: {e}")
        return
    for f in firmalar:
        try:
            if f["durum"] != "aktif" or f["id"] == TEST_FIRMASI or f.get("lisans_kaynagi") == "manager":
                continue   # süreyi Manager yönetiyorsa haberi de o verir; müşteri iki mesaj almasın
            ab = _abonelik(f)
            if ab["plan"] not in ("deneme", "aktif") or ab["kalan_gun"] is None:
                continue
            if ab["aktif"] and ab["kalan_gun"] >= 3:
                continue
            tur = "yaklasiyor" if ab["aktif"] else "bitti"
            anahtar = f"{f['id']}:{tur}:{ab['bitis']}"
            if kok_depo.log_var_mi("abonelik_hatirlatma", anahtar):
                continue
            ne = "Deneme süreniz" if ab["plan"] == "deneme" else "Aboneliğiniz"
            tarih = _tarih_tr(ab["bitis"])
            if tur == "yaklasiyor":
                firmaya = (f"Tezgah Yazılı Sipariş: {ne} {tarih} tarihinde bitiyor. Bayilerinizin siparişleri "
                           "kesilmesin diye devam etmek için bize yazın: info@orkeflow.com")
            else:
                firmaya = (f"Tezgah Yazılı Sipariş: {ne} bitti. Bayilerinizden gelen siparişler artık alınmıyor, "
                           "yazan bayiye hattın kapalı olduğu söyleniyor. Paneliniz ve bilgileriniz yerinde. "
                           "Devam etmek için bize yazın: info@orkeflow.com")
            sonuc = baglamlar.al(f["id"]).postaci.ilet([{"alici": None, "metin": firmaya, "tur": "abonelik_hatirlatma"}])
            neyi = "deneme süresi" if ab["plan"] == "deneme" else "aboneliği"
            durum = ", ".join(str(x.get("durum")) for x in sonuc) or "gönderilemedi"
            orkeflowa = (f"{f['ad']}: {neyi} {'bitiyor' if tur == 'yaklasiyor' else 'bitti'} ({tarih}). "
                         f"Firmaya haber: {durum}.")
            if teknisyen.telegram and teknisyen.telegram.hazir:
                try:
                    teknisyen.telegram.gonder(orkeflowa)
                except Exception as e:
                    kok_depo.log("abonelik_hatirlatma_orkeflow", anahtar, None, hata=f"{type(e).__name__}")
            kok_depo.log("abonelik_hatirlatma", anahtar, {"firma": sonuc})
        except Exception as e:
            kok_depo.log("abonelik_hatirlatma", f.get("id"), None, hata=f"{type(e).__name__}: {e}")


def _hat_kapali_bildir(f: dict, m: dict) -> None:
    """Süresi bitmiş firmaya Telegram'dan yazan bayiye günde bir kez 'hat kapalı' der; mesaj sessizce kaybolmasın."""
    try:
        if f["durum"] != "aktif" or _abonelik(f)["plan"] not in ("deneme", "aktif") or _abonelik(f)["aktif"]:
            return
        b = baglamlar.al(f["id"])
        g = b.postaci.gonderici
        if not isinstance(g, telegram.TelegramGonderici) or not m.get("sohbet_id"):
            return
        if m.get("geri_cagri_id"):
            g.geri_cagri_onayla(m["geri_cagri_id"])
        anahtar = f"{m.get('telegram_id')}:{_tr_simdi():%Y-%m-%d}"
        if b.depo.log_var_mi("hat_kapali", anahtar):
            return
        firma = b.katalog.ayar_degeri("firma_adi", "") or f["ad"]
        g.sohbete_gonder(m["sohbet_id"], f"{firma} sipariş hattı şu an kapalı. Siparişiniz için lütfen firmayla "
                                         "doğrudan iletişime geçin.", telegram.KLAVYEYI_KALDIR)
        b.depo.log("hat_kapali", anahtar, "bildirildi")
    except Exception as e:
        kok_depo.log("hat_kapali", f.get("id"), None, hata=f"{type(e).__name__}: {e}")


def urun_vektorleri_hepsi() -> None:
    """Her firmanın ürün araması vektörlerini günceller (yalnız adı değişen, yeni ya da silinen ürünler)."""
    try:
        firmalar = baglamlar.aktif_firmalar()
    except Exception as e:
        kok_depo.log("urun_vektorleri", None, None, hata=f"{type(e).__name__}: {e}")
        return
    for fid in firmalar:
        try:
            b = baglamlar.al(fid)
            n = b.asistan.arama.guncelle(b.katalog.urunler)
            if n:
                b.depo.log("urun_vektorleri", None, {"uretilen": n})
        except Exception as e:
            kok_depo.log("urun_vektorleri", fid, None, hata=f"{type(e).__name__}: {e}")


teknisyen = Teknisyen(kok_depo, baglamlar, ayar, telegram=SahipPostasi(postane, ayar.SAHIP_EPOSTA),
                      icmal=icmal_kontrol, yz=baglamlar.yz)


def siparis_haberleri_hepsi() -> None:
    """Kesin gidememiş sipariş haberlerini (hazır, yola çıktı, talep...) artan aralıkla yeniden gönderir. İşlem tekrarlanmaz."""
    for firma_id in baglamlar.aktif_firmalar():
        try:
            b = baglamlar.al(firma_id)
            b.postaci.tekrar_dene(_simdi())
        except Exception as e:
            kok_depo.log("siparis_haberleri", {"firma": firma_id}, None, hata=f"{type(e).__name__}: {e}")


def teknisyen_kur(z) -> None:
    """Beş dakikalık teknisyen turu; ilk tur açılışta. Demoda kurulmaz."""
    if ayar.DEMO_MODU:
        return
    z.add_job(teknisyen.tur, "interval", minutes=5, id="teknisyen", max_instances=1, coalesce=True,
              next_run_time=datetime.now(teknisyen.tz))


@asynccontextmanager
async def omur(app: FastAPI):
    zamanlayici.add_job(icmal_hepsi, "cron", minute="*", id="icmal", max_instances=1, coalesce=True)
    if not ayar.DEMO_MODU:
        zamanlayici.add_job(abonelik_hatirlatma_hepsi, "cron", minute=5, id="abonelik_hatirlatma",
                            max_instances=1, coalesce=True)
    if not ayar.DEMO_MODU:
        zamanlayici.add_job(siparis_haberleri_hepsi, "interval", minutes=1, id="siparis_haberleri", max_instances=1, coalesce=True)
    teknisyen_kur(zamanlayici)
    if baglamlar.gomucu and not ayar.DEMO_MODU:
        zamanlayici.add_job(urun_vektorleri_hepsi, "interval", minutes=2, id="urun_vektorleri", max_instances=1,
                            coalesce=True, next_run_time=datetime.now(teknisyen.tz))
    if ayar.DEMO_MODU:
        from .demo import demo_sifirla
        zamanlayici.add_job(lambda: demo_sifirla(depo, katalog), "cron", hour=4, minute=0, id="demo_sifirla", coalesce=True)
    zamanlayici.start()
    kok_depo.log("sunucu_basladi", {"cok_firma": COK, "katalog": "veritabani",
                                    "whatsapp": ayar.whatsapp_hazir, "mod": postaci.mod() if postaci else None,
                                    "yapay_zeka": ayar.OPENAI_MODEL if ayar.yapay_zeka_acik else "kapali"})
    yield
    zamanlayici.shutdown(wait=False)


app = FastAPI(title="Tezgah Yazılı Sipariş", lifespan=omur, docs_url=None, redoc_url=None)
guvenlik = HTTPBasic(auto_error=False)


# ------------------------------------------------------------------ yetki
class GirisGerekli(Exception):
    pass


class SifreDegismeli(Exception):
    pass


class FirmaSecilmeli(Exception):
    pass


class IkiAsamaGerekli(Exception):
    """Orkeflow yöneticisi şifreden sonra doğrulama kodunu henüz girmedi."""


class AbonelikBitti(Exception):
    """Süresi dolan ya da hizmeti durdurulan firmada panel salt okunur."""

    def __init__(self, durduruldu: bool = False):
        super().__init__()
        self.durduruldu = durduruldu


class YaziliKapali(Exception):
    """Firma yalnız Sesli Sipariş kullanıyor; Yazılı panel kapalı."""


class SesliKapali(Exception):
    """Firmanın Sesli Sipariş kaydı yok."""


class SekmeKilidi(Exception):
    """İstek, sekmenin açıldığı firma ya da oturumla uyuşmuyor; hiçbir işlem yapılmaz."""

    def __init__(self, hata: str, kod: int):
        super().__init__(hata)
        self.hata, self.kod = hata, kod


ESKI_SAYFA = "Bu sayfa güncel değil ya da oturumunuz değişti. İşlem yapılmadı, sayfayı yenileyip tekrar deneyin."


def _sekme_anahtari(kul: dict, amac: str, firma: str = "") -> str:
    return sekme_anahtari(ayar.OTURUM_ANAHTARI, kul["id"], kul["oturum_surumu"], amac, firma)


def _anahtar_tutuyor(gelen: str | None, kul: dict, amac: str, firma: str = "") -> bool:
    return secrets.compare_digest((gelen or "").encode(), _sekme_anahtari(kul, amac, firma).encode())


def _sekme_denetle(request: Request, kul: dict, f: dict) -> None:
    """Sekmenin firması oturumdaki firmayla aynı mı? Firma buradan SEÇİLMEZ, yalnız doğrulanır. Yazan her istek anahtar
    da taşır; okuyan istekte firma bilgisi varsa (panel ekranı ve Excel bağlantıları gönderir) eşleşmesi aranır."""
    yazar = request.method not in ("GET", "HEAD")
    sekme = request.headers.get("x-firma") or ("" if yazar else request.query_params.get("sekme_firma") or "")
    if yazar and not (sekme and _anahtar_tutuyor(request.headers.get("x-sekme-anahtari"), kul, "panel", sekme)):
        raise SekmeKilidi(ESKI_SAYFA, 403)
    if sekme and sekme != f["id"]:
        eski = kok_depo.firma_al(sekme) if kul["rol"] == "orkeflow" else None
        raise SekmeKilidi(f"Bu sekme {eski['ad']} firması için açıldı, oturumunuz şu an {f['ad']} firmasında. İşlem yapılmadı."
                          if eski else ESKI_SAYFA, 409)


@dataclass
class Erisim:
    """Panel isteğinin kimliği ve firması. rol panelin anladığı roldür: yonetici (Orkeflow) ya da musteri."""
    rol: str
    baglam: Baglam
    kullanici: dict | None = None

    @property
    def orkeflow(self) -> bool:
        return self.rol == "yonetici"

    @property
    def personel_rolu(self) -> str:
        """İzin tablosundaki rol (bkz. yetki.py). Tek firmalı kurulumda müşteri şifresi firma yöneticisidir."""
        return "orkeflow" if self.orkeflow else (self.kullanici or {}).get("rol") or "firma"

    @property
    def izinler(self) -> set[str]:
        return yetki.izinler(self.personel_rolu, (self.kullanici or {}).get("izinler"))

    @property
    def kisi(self) -> Kisi:
        return Kisi((self.kullanici or {}).get("eposta") or yetki.rol_adi(self.personel_rolu), self.personel_rolu)

    @property
    def depo(self):
        return self.baglam.depo

    @property
    def katalog(self):
        return self.baglam.katalog

    @property
    def asistan(self):
        return self.baglam.asistan

    @property
    def postaci(self):
        return self.baglam.postaci


def _oturum_kullanicisi(request: Request) -> tuple[dict, dict] | None:
    """Çok firma: çerezi çözer, kullanıcının hâlâ aktif olduğunu ve oturum sürümünü doğrular. (kullanici, cerez) döner."""
    v = kullanici_cerezi.coz(request.cookies.get(CEREZ))
    if not v:
        return None
    k = kok_depo.kullanici_al(v["u"])
    if not k or not k["aktif"] or k["oturum_surumu"] != v.get("v"):
        return None
    if k["rol"] != "orkeflow":
        f = kok_depo.firma_al(k["firma_id"]) if k["firma_id"] else None
        if not f or f["durum"] != "aktif" or v.get("f") != k["firma_id"]:
            return None
    return k, v


BASIC_DENEME = "basic-sifre"
GIRIS_GENEL, GIRIS_GENEL_SINIRI = "giris-genel", 100  # tek firma: 15 dakikada herkes için toplam hatalı deneme


def panel_yetki(request: Request, k: HTTPBasicCredentials | None = Depends(guvenlik)) -> Erisim:
    """Tek firma: panel çerezi (tarayıcı) ya da Basic şifre (yönetim araçları). Çok firma: kullanıcı çerezi.
    Firma yalnız sunucu tarafındaki oturumdan gelir; adres ya da formdaki hiçbir bilgi firmayı değiştiremez."""
    if not COK:
        if not oturum.sifreler:
            raise HTTPException(503, "Panel şifresi tanımlı değil (PANEL_SIFRE / MUSTERI_SIFRE).")
        rol = oturum.cerez_coz(request.cookies.get(CEREZ))
        if not rol and k:
            # Basic yolu: adres başlığı değiştirilerek aşılamasın diye tek ortak deneme sınırı
            if oturum.engelli_mi(BASIC_DENEME):
                raise HTTPException(429, "Çok fazla hatalı deneme yapıldı. Lütfen 15 dakika sonra tekrar deneyin.")
            rol = oturum.rol_bul(k.password)
            if not rol:
                oturum.hata_ekle(BASIC_DENEME)
        if not rol:
            raise GirisGerekli()
        return Erisim(rol, baglamlar.al(VARSAYILAN_FIRMA))
    o = _oturum_kullanicisi(request)
    if not o:
        raise GirisGerekli()
    kul, v = o
    if kul["sifre_degismeli"]:
        raise SifreDegismeli()
    if _iki_asama_bekliyor(kul, v):
        raise IkiAsamaGerekli()
    firma_id = v.get("f") if kul["rol"] == "orkeflow" else kul["firma_id"]
    f = kok_depo.firma_al(firma_id) if firma_id else None
    if not f:
        raise FirmaSecilmeli()
    if not f["yazili_acik"]:
        raise YaziliKapali()
    _sekme_denetle(request, kul, f)
    if kul["rol"] != "orkeflow" and request.method not in ("GET", "HEAD") and not (ab := _abonelik(f))["yazilir"]:
        raise AbonelikBitti(ab["durduruldu"])
    return Erisim("yonetici" if kul["rol"] == "orkeflow" else "musteri", baglamlar.al(firma_id), kul)


class IzinYok(Exception):
    pass


@functools.lru_cache(maxsize=None)
def izin(*adlar: str):
    """Panel adresinin izni: Depends(izin("siparis.gor")). Birden çok yazılırsa biri yeter. Rolü yetmeyen kullanıcı 403
    alır, hiçbir işlem yapılmaz."""
    if not adlar or not set(adlar) <= yetki.izinler("orkeflow"):
        raise ValueError(f"tanımsız izin: {adlar}")

    def _denetle(er: Erisim = Depends(panel_yetki)) -> Erisim:
        if not er.izinler & set(adlar):
            raise IzinYok()
        return er
    _denetle.izin_adi = adlar
    return _denetle


def yonetici_yetki(er: Erisim = Depends(panel_yetki)) -> Erisim:
    if er.rol != "yonetici":
        raise HTTPException(403, "Bu işlem yalnız yönetici içindir.")
    return er


def orkeflow_yetki(request: Request) -> dict:
    """Çok firma yönetim ekranı: yalnız Orkeflow yöneticisi, firma seçili olmasa da girer."""
    if not COK:
        raise HTTPException(404)
    o = _oturum_kullanicisi(request)
    if not o:
        raise GirisGerekli()
    kul, v = o
    if kul["sifre_degismeli"]:
        raise SifreDegismeli()
    if kul["rol"] != "orkeflow":
        raise HTTPException(403, "Bu sayfa yalnız Orkeflow yöneticisi içindir.")
    if _iki_asama_bekliyor(kul, v):
        raise IkiAsamaGerekli()
    if request.method not in ("GET", "HEAD") and not _anahtar_tutuyor(request.headers.get("x-sekme-anahtari"), kul, "yonetim"):
        raise SekmeKilidi(ESKI_SAYFA, 403)
    return kul


def _sesli_mi(request: Request) -> bool:
    """Sesli panel düz sayfa ve formlardan oluşur; durum.json dışında cevap okunur bir sayfa olmalı."""
    yol = request.url.path
    return (yol == "/sesli" or yol.startswith("/sesli/")) and not yol.endswith(".json")


def _sayfa_mi(request: Request) -> bool:
    return request.method == "GET" and request.url.path in ("/panel", "/yonetim", "/admin", "/secim") or _sesli_mi(request)


@app.exception_handler(YaziliKapali)
async def yazili_kapali(request: Request, exc: YaziliKapali):
    if _sayfa_mi(request):
        return RedirectResponse("/secim", status_code=303)
    return JSONResponse({"hata": "Yazılı Sipariş paketinizde yok."}, status_code=403)


@app.exception_handler(SesliKapali)
async def sesli_kapali(request: Request, exc: SesliKapali):
    if _sayfa_mi(request):
        return RedirectResponse("/secim", status_code=303)
    return JSONResponse({"hata": "Sesli Sipariş paketinizde yok."}, status_code=403)


@app.exception_handler(sesli_db.Ulasilamiyor)
async def sesli_ulasilamiyor(request: Request, exc: sesli_db.Ulasilamiyor):
    sesli_panel.log.warning("sesli_veritabani_ulasilamiyor yol=%s hata=%s", request.url.path, exc)
    yazi = "Sesli Sipariş şu an ulaşılamıyor. Birazdan yeniden deneyin."
    if _sesli_mi(request):
        return sesli_panel.mesaj("Şu an ulaşılamıyor", yazi, 503, "/secim", "Panel seçimine dön")
    return JSONResponse({"hata": yazi}, status_code=503)


@app.exception_handler(GirisGerekli)
async def giris_gerekli(request: Request, exc: GirisGerekli):
    if _sayfa_mi(request):
        return RedirectResponse("/giris", status_code=303)
    return JSONResponse({"hata": "giriş gerekli"}, status_code=401)


@app.exception_handler(SifreDegismeli)
async def sifre_degismeli(request: Request, exc: SifreDegismeli):
    if _sayfa_mi(request):
        return RedirectResponse("/sifre", status_code=303)
    return JSONResponse({"hata": "Devam etmeden önce şifrenizi değiştirin."}, status_code=403)


@app.exception_handler(FirmaSecilmeli)
async def firma_secilmeli(request: Request, exc: FirmaSecilmeli):
    if _sayfa_mi(request):
        return RedirectResponse("/yonetim", status_code=303)
    # panel bu adrese yönlendirir (seçili firma silindiyse ya da oturumda firma yoksa sessiz kalmasın)
    return JSONResponse({"hata": "Bu firma artık yok ya da seçili değil. Firmalar ekranına yönlendiriliyorsunuz.", "git": "/yonetim"},
                        status_code=409)


@app.exception_handler(IzinYok)
async def izin_yok(request: Request, exc: IzinYok):
    if _sesli_mi(request):
        return sesli_panel.mesaj("Yetkiniz yok", "Bu bölümü görme yetkiniz yok. Firma yöneticinizden isteyebilirsiniz.", 403,
                                 "/secim", "Panel seçimine dön")
    return JSONResponse({"hata": "Bu işlem için yetkiniz yok. Firma yöneticinizden isteyebilirsiniz."}, status_code=403)


@app.exception_handler(SurumCakismasi)
async def surum_cakismasi(request: Request, exc: SurumCakismasi):
    return JSONResponse({"hata": "Bu siparişi az önce başka biri değiştirdi. İşlem yapılmadı, güncel halini kontrol edin.",
                         "guncel_degil": True}, status_code=409)


@app.exception_handler(IslemHatasi)
async def islem_hatasi(request: Request, exc: IslemHatasi):
    return JSONResponse({"hata": exc.metin}, status_code=exc.kod)


@app.exception_handler(SekmeKilidi)
async def sekme_kilidi(request: Request, exc: SekmeKilidi):
    if _sesli_mi(request):
        return sesli_panel.mesaj("İşlem yapılmadı", exc.hata, exc.kod)
    if request.url.path.endswith((".xlsx", ".pdf", ".png")):  # bağlantıya tıklanarak açılır, okunur bir sayfa gerekir
        return HTMLResponse(_bilgi_sayfasi("Dosya indirilmedi", html.escape(exc.hata)).body, status_code=exc.kod)
    return JSONResponse({"hata": exc.hata, "sekme_kilidi": True}, status_code=exc.kod)


@app.exception_handler(IkiAsamaGerekli)
async def iki_asama_gerekli(request: Request, exc: IkiAsamaGerekli):
    if _sayfa_mi(request):
        return RedirectResponse("/iki-asama", status_code=303)
    return JSONResponse({"hata": "Doğrulama kodu gerekli.", "git": "/iki-asama"}, status_code=401)


@app.exception_handler(AbonelikBitti)
async def abonelik_bitti(request: Request, exc: AbonelikBitti):
    neden = "Hizmetiniz durduruldu." if exc.durduruldu else "Deneme süreniz doldu."
    return JSONResponse({"hata": f"{neden} Değişiklik yapmak için Orkeflow ile iletişime geçin."}, status_code=403)


def _kapidan_mi(request: Request) -> bool:
    """İstek tezgah.orkeflow.com'daki Cloudflare kapısından mı geldi (kapi/kapi.js)? Kapı ortak sırrı her istekte yazar."""
    return len(ayar.KAPI_SIRRI) >= 32 and hmac.compare_digest(request.headers.get("x-tezgah-kapi", "").encode(), ayar.KAPI_SIRRI.encode())


def _yeni_adrese(request: Request) -> Response | None:
    """Eski Railway adresini açan kişiyi yeni adrese yollar. Yalnız ana sayfa ve giriş sayfası çağırır: botların, telefon
    hattının ve Manager'ın uçları eski adreste çalışmaya devam eder. Kalıcı (301) değildir, geri alınabilsin."""
    yeni, simdiki = urlsplit(ayar.PANEL_ADRESI).hostname, request.url.hostname or ""
    if not yeni or yeni == simdiki or not simdiki.endswith(".up.railway.app") or _kapidan_mi(request):
        return None
    return RedirectResponse(ayar.PANEL_ADRESI + request.url.path, status_code=302)


def _istemci_adresi(request: Request) -> str:
    # kapıdan gelen bütün istekler Cloudflare'in adresini taşır; gerçek ziyaretçiyi yalnız sırrı bilen kapı söyleyebilir
    if _kapidan_mi(request) and (ip := request.headers.get("x-tezgah-istemci", "").strip()):
        return ip[:64]
    ileri = request.headers.get("x-forwarded-for", "")
    return ileri.split(",")[0].strip() or (request.client.host if request.client else "?")


def _guvenli_baglanti(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def _cerez_yaz(yanit: Response, request: Request, deger: str) -> Response:
    yanit.set_cookie(CEREZ, deger, max_age=SURE_SN, httponly=True, secure=_guvenli_baglanti(request), samesite="strict", path="/")
    return yanit


# Panel bağlantısıyla (/panel/ac/...) gelen ama oturumu olmayan kişinin hedefi, giriş adımları boyunca burada taşınır.
# Yalnız hangi onay ekranının açılacağını söyler; firma değiştirmez, yetki vermez.
HEDEF_CEREZ, HEDEF_SN = "hedef_firma", 900


def _panel_yolu(request: Request) -> str:
    hedef = request.cookies.get(HEDEF_CEREZ) or ""
    return f"/panel/ac/{hedef}" if FIRMA_KIMLIGI.fullmatch(hedef) else "/secim"


# ------------------------------------------------------------------ giriş
_GOSTER = ("<button type=\"button\" class=\"goster\" onclick=\"const i=this.previousElementSibling;"
           "i.type=i.type==='password'?'text':'password';this.textContent=i.type==='password'?'Göster':'Gizle'\">Göster</button>")


def _sifre_alani(ad: str, etiket: str, otomatik: str, odak: bool = False) -> str:
    return (f'<div class="alan"><label for="{ad}">{etiket}</label><div class="sifre"><input id="{ad}" name="{ad}" type="password" '
            f'autocomplete="{otomatik}" required{" autofocus" if odak else ""} maxlength="{kimlik.SIFRE_EN_COK}">{_GOSTER}</div></div>')


def _html_sayfa(baslik: str, alt: str, form: str, not_: str, hata: str = "", durum: int = 200) -> HTMLResponse:
    # "Sipariş Paneli" ürünün genel adıdır, başlığın altında tekrar edilmez; yalnız gerçek firma adı yazılır
    # tek firma ve demo kurulumunda tanıtım sayfası yoktur, dönüş bağlantısı da çıkmaz
    sayfa = (GIRIS_HTML.replace("{{DON}}", '<a href="/">Tanıtım sayfasına dön</a>' if COK else "")
             .replace("{{FIRMA}}", "" if baslik == "Sipariş Paneli" else html.escape(baslik))
             .replace("{{ALT}}", html.escape(alt)).replace("{{NOT}}", html.escape(not_))
             .replace("{{HATA}}", f'<div class="hata" role="alert">{html.escape(hata)}</div>' if hata else "")
             .replace("{{FORM}}", form))
    return HTMLResponse(sayfa, status_code=durum, headers=sesli_panel.BASLIKLAR)


def _giris_sayfasi(hata: str = "", durum: int = 200, eposta: str = "") -> HTMLResponse:
    if COK:
        form = ('<form method="post" action="/giris" autocomplete="on">'
                '<div class="alan"><label for="eposta">E-posta</label><input id="eposta" name="eposta" type="email" '
                f'autocomplete="username" required maxlength="254" value="{html.escape(eposta)}"{"" if eposta else " autofocus"}></div>'
                + _sifre_alani("sifre", "Şifre", "current-password", odak=bool(eposta)) +
                '<button class="gir" type="submit">Giriş yap</button></form>')
        return _html_sayfa("Sipariş Paneli", "Sipariş paneline giriş", form, "Oturum bu cihazda 7 gün açık kalır.", hata, durum)
    firma = katalog.ayar_degeri("firma_adi", "Sipariş Paneli")
    form = ('<form method="post" action="/giris" autocomplete="on">'
            + _sifre_alani("sifre", "Şifre", "current-password", odak=True) +
            '<button class="gir" type="submit">Giriş yap</button></form>')
    return _html_sayfa(firma, "Sipariş paneline giriş", form, "Oturum bu cihazda 7 gün açık kalır.", hata, durum)


async def _form(request: Request) -> dict[str, str]:
    alanlar = parse_qs((await request.body()).decode("utf-8", "replace"))
    return {k: (v or [""])[0] for k, v in alanlar.items()}


@app.get("/giris", response_class=HTMLResponse)
def giris_formu(request: Request):
    if COK:
        o = _oturum_kullanicisi(request)
        if o:   # eski adreste oturumu açık kalan kişi, oturumu bitene kadar orada çalışır
            return RedirectResponse(_giris_sonrasi(*o, panel=_panel_yolu(request)), status_code=303)
        return _yeni_adrese(request) or _giris_sayfasi()
    if oturum.cerez_coz(request.cookies.get(CEREZ)):
        return RedirectResponse("/panel", status_code=303)
    return _giris_sayfasi()


def _giris_sonrasi(kul: dict, cerez: dict | None = None, panel: str = "/panel") -> str:
    # yönetici de panele gider; çerezinde firma yoksa /panel onu firma listesine (/yonetim) yollar.
    # Orkeflow yöneticisi panele geçmeden önce doğrulama kodunu girer.
    if kul["sifre_degismeli"]:
        return "/sifre"
    if _iki_asama_bekliyor(kul, cerez or {}):
        return "/iki-asama"
    return panel


@app.post("/giris")
async def giris_yap(request: Request):
    adres = _istemci_adresi(request)
    if not COK:
        sifre = (await _form(request)).get("sifre", "")  # sınır denetiminden önce: eşzamanlı istek sınırı aşamaz
        # adres başlığı değiştirilebildiği için ortak bir üst sınır da var (Basic yolundaki gibi)
        if oturum.engelli_mi(adres) or oturum.engelli_mi(GIRIS_GENEL, GIRIS_GENEL_SINIRI):
            depo.log("panel_giris", {"adres": adres}, "engellendi", hata="çok fazla hatalı deneme")
            return _giris_sayfasi("Çok fazla hatalı deneme yapıldı. Lütfen 15 dakika sonra tekrar deneyin.", 429)
        rol = oturum.rol_bul(sifre)
        if not rol:
            oturum.hata_ekle(adres)
            oturum.hata_ekle(GIRIS_GENEL)
            depo.log("panel_giris", {"adres": adres}, "basarisiz")
            return _giris_sayfasi("Şifre yanlış.", 401)
        oturum.hatalari_sil(adres)
        depo.log("panel_giris", {"adres": adres, "rol": rol}, "basarili")
        return _cerez_yaz(RedirectResponse("/panel", status_code=303), request, oturum.cerez_uret(rol))

    alanlar = await _form(request)
    # önce kes, sonra temizle: tersinde sona boşluk doldurup harf koyan biri, kesmeden sonra hesabı bulan ama her
    # denemede başka bir sayaç anahtarı üreten e-posta yazabiliyordu (sınırsız şifre denemesi)
    eposta, sifre = kimlik.eposta_temizle(alanlar.get("eposta", "")[:254]), alanlar.get("sifre", "")[:kimlik.SIFRE_EN_COK]
    if oturum.engelli_mi(adres) or oturum.engelli_mi("e:" + eposta):
        kok_depo.log("panel_giris", {"adres": adres, "eposta": eposta}, "engellendi", hata="çok fazla hatalı deneme")
        return _giris_sayfasi("Çok fazla hatalı deneme yapıldı. Lütfen 15 dakika sonra tekrar deneyin.", 429, eposta)
    kul = kok_depo.kullanici_eposta(eposta) if eposta else None
    sifre_tutar = kimlik.sifre_dogru(sifre, kul["sifre_ozeti"] if kul else kimlik.SAHTE_OZET)
    firma_aktif = True
    if kul and kul["rol"] != "orkeflow":
        f = kok_depo.firma_al(kul["firma_id"]) if kul["firma_id"] else None
        firma_aktif = bool(f and f["durum"] == "aktif")
    if not (kul and sifre_tutar and kul["aktif"] and firma_aktif):
        oturum.hata_ekle(adres); oturum.hata_ekle("e:" + eposta)
        kok_depo.log("panel_giris", {"adres": adres, "eposta": eposta}, "basarisiz")
        return _giris_sayfasi("E-posta ya da şifre yanlış.", 401, eposta)
    if kul["sifre_degismeli"] and kul.get("gecici_bitis") and kul["gecici_bitis"] < _tr_simdi().isoformat(timespec="seconds"):
        kok_depo.log("panel_giris", {"adres": adres, "eposta": eposta}, "gecici_sifre_suresi_doldu")
        return _giris_sayfasi("Geçici şifrenizin süresi doldu. Yeni şifre için Orkeflow ile iletişime geçin.", 401, eposta)
    oturum.hatalari_sil(adres); oturum.hatalari_sil("e:" + eposta)
    kok_depo.kullanici_giris_yazildi(kul["id"])
    kok_depo.log("panel_giris", {"adres": adres, "eposta": eposta, "firma": kul["firma_id"]}, "basarili")
    # Orkeflow yöneticisi firma listesine değil, en son girdiği (yoksa ilk aktif) firmanın paneline düşer
    firma_id = kok_depo.yonetici_acilis_firmasi(kul["eposta"]) if kul["rol"] == "orkeflow" else kul["firma_id"]
    deger = kullanici_cerezi.uret(kul["id"], firma_id, kul["oturum_surumu"])
    return _cerez_yaz(RedirectResponse(_giris_sonrasi(kul, panel=_panel_yolu(request)), status_code=303), request, deger)


def _sifre_sayfasi(kul: dict, hata: str = "", durum: int = 200) -> HTMLResponse:
    zorunlu = kul["sifre_degismeli"]
    form = ('<form method="post" action="/sifre" autocomplete="on">'
            + (f'<div class="bilgi">Devam etmeden önce kendinize ait yeni bir şifre belirleyin. En az {kimlik.SIFRE_EN_AZ} karakter.</div>'
               if zorunlu else "")
            + f'<input type="hidden" name="eposta" autocomplete="username" value="{html.escape(kul["eposta"])}">'
            + _sifre_alani("mevcut", "Geçici şifre" if zorunlu else "Mevcut şifre", "current-password", odak=True)
            + _sifre_alani("yeni", "Yeni şifre", "new-password")
            + _sifre_alani("yeni2", "Yeni şifre (tekrar)", "new-password")
            + '<button class="gir" type="submit">Şifreyi kaydet</button></form>')
    return _html_sayfa("Sipariş Paneli", "Şifre belirleme", form, kul["eposta"], hata, durum)


@app.get("/sifre", response_class=HTMLResponse)
def sifre_formu(request: Request):
    if not COK:
        raise HTTPException(404)
    o = _oturum_kullanicisi(request)
    if not o:
        return RedirectResponse("/giris", status_code=303)
    if _iki_asama_bekliyor(*o):
        return RedirectResponse("/iki-asama", status_code=303)
    return _sifre_sayfasi(o[0])


@app.post("/sifre")
async def sifre_degistir(request: Request):
    if not COK:
        raise HTTPException(404)
    o = _oturum_kullanicisi(request)
    if not o:
        return RedirectResponse("/giris", status_code=303)
    kul, v = o
    if _iki_asama_bekliyor(kul, v):
        return RedirectResponse("/iki-asama", status_code=303)
    adres = _istemci_adresi(request)
    alanlar = await _form(request)  # sınır denetiminden önce (bkz. iki_asama_dogrula): eşzamanlı istek sınırı aşamaz
    if oturum.engelli_mi(adres) or oturum.engelli_mi("e:" + kul["eposta"]):
        return _sifre_sayfasi(kul, "Çok fazla hatalı deneme yapıldı. Lütfen 15 dakika sonra tekrar deneyin.", 429)
    mevcut = alanlar.get("mevcut", "")[:kimlik.SIFRE_EN_COK]
    if not kimlik.sifre_dogru(mevcut, kul["sifre_ozeti"]):
        oturum.hata_ekle(adres); oturum.hata_ekle("e:" + kul["eposta"])
        return _sifre_sayfasi(kul, ("Geçici şifre" if kul["sifre_degismeli"] else "Mevcut şifre") + " yanlış.", 401)
    hata = kimlik.yeni_sifre_hatasi(alanlar.get("yeni", ""), alanlar.get("yeni2", ""), kul["eposta"], eski=mevcut)
    if hata:
        return _sifre_sayfasi(kul, hata, 422)
    kok_depo.kullanici_sifre_yaz(kul["id"], kimlik.sifre_ozeti(alanlar["yeni"]), sifre_degismeli=False)
    kok_depo.log("sifre_degisti", {"kullanici": kul["id"], "eposta": kul["eposta"]}, "kaydedildi")
    kul = kok_depo.kullanici_al(kul["id"])
    deger = kullanici_cerezi.uret(kul["id"], v.get("f"), kul["oturum_surumu"], iki_asama=bool(v.get("m")))
    return _cerez_yaz(RedirectResponse(_giris_sonrasi(kul, {"m": v.get("m")}, _panel_yolu(request)), status_code=303), request, deger)


# ------------------------------------------- iki aşamalı doğrulama (Orkeflow yöneticisi)
def _iki_asama_bekliyor(kul: dict, cerez: dict) -> bool:
    """Doğrulama açıkken (IKI_ASAMA) yönetici şifresini kendi belirlemiş ama bu oturumda kodu girmemiş
    (şifre değişimi de kod ister). Kapalıyken yönetici yalnız e-posta ve şifreyle girer."""
    return ayar.IKI_ASAMA and kul["rol"] == "orkeflow" and not kul["sifre_degismeli"] and not cerez.get("m")


def _kod_alani() -> str:
    return ('<div class="alan"><label for="kod">Doğrulama kodu</label><input id="kod" name="kod" inputmode="numeric" '
            'autocomplete="one-time-code" required autofocus maxlength="20" style="padding-right:16px"></div>')


def _iki_asama_sayfasi(kul: dict, gizli: str | None, hata: str = "", durum: int = 200) -> HTMLResponse:
    """gizli verilirse kurulum (ilk kez), verilmezse giriş kodu ekranı."""
    if gizli:
        gruplu = " ".join(gizli[i:i + 4] for i in range(0, len(gizli), 4))
        form = ('<form method="post" action="/iki-asama" autocomplete="off">'
                '<div class="bilgi">Yönetim ekranı ikinci bir kod ister. Telefonunuzdaki doğrulama uygulamasına '
                '(Google Authenticator, Microsoft Authenticator gibi) "anahtar gir" seçeneğiyle aşağıdaki anahtarı ekleyin, '
                'uygulamanın gösterdiği 6 haneli kodu yazın.</div>'
                '<div class="alan"><label>Anahtar</label><div class="anahtar" style="font:700 16px/1.5 monospace;'
                f'letter-spacing:.04em;word-break:break-all;user-select:all">{html.escape(gruplu)}</div>'
                f'<p style="margin:8px 0 0;font-size:13px"><a href="{html.escape(kimlik.totp_linki(gizli, kul["eposta"]))}">'
                'Bu cihazdaki uygulamada aç</a></p></div>'
                + _kod_alani() + '<button class="gir" type="submit">Doğrula ve aç</button></form>')
        return _html_sayfa("Orkeflow", "İki aşamalı doğrulama kurulumu", form, kul["eposta"], hata, durum)
    form = ('<form method="post" action="/iki-asama" autocomplete="off">'
            '<div class="bilgi">Doğrulama uygulamanızdaki 6 haneli kodu yazın. Telefonunuz yanınızda değilse '
            'kurtarma kodlarınızdan birini yazabilirsiniz.</div>'
            + _kod_alani() + '<button class="gir" type="submit">Devam</button></form>')
    return _html_sayfa("Orkeflow", "Doğrulama kodu", form, kul["eposta"], hata, durum)


def _bekleyen_gizli(kul: dict) -> str:
    """Kurulum bitmemişse aynı anahtarı gösterir (sayfa yenilense de değişmez); yoksa yenisini üretip şifreli saklar."""
    gizli = kasa.coz(kul["iki_asama_gizli"]).get("g", "") if kul.get("iki_asama_gizli") else ""
    if not gizli:
        gizli = kimlik.totp_gizli_uret()
        kok_depo.iki_asama_yaz(kul["id"], iki_asama_gizli=kasa.sifrele({"g": gizli}), iki_asama_acik=0)
    return gizli


def _iki_asama_oturumu(request: Request) -> tuple[dict, dict] | Response:
    o = _oturum_kullanicisi(request) if COK else None
    if not o:
        return RedirectResponse("/giris", status_code=303)
    kul, v = o
    if not _iki_asama_bekliyor(kul, v):
        return RedirectResponse(_giris_sonrasi(kul, v, _panel_yolu(request)), status_code=303)
    if not kasa.hazir:
        return _html_sayfa("Orkeflow", "Doğrulama kodu", "", kul["eposta"],
                           "Sunucuda şifreleme anahtarı (SIFRELEME_ANAHTARI) tanımlı olmadığı için iki aşamalı doğrulama kurulamıyor.", 503)
    return kul, v


@app.get("/iki-asama", response_class=HTMLResponse)
def iki_asama_formu(request: Request):
    o = _iki_asama_oturumu(request)
    if isinstance(o, Response):
        return o
    kul, _ = o
    return _iki_asama_sayfasi(kul, None if kul["iki_asama_acik"] else _bekleyen_gizli(kul))


@app.post("/iki-asama")
async def iki_asama_dogrula(request: Request):
    o = _iki_asama_oturumu(request)
    if isinstance(o, Response):
        return o
    kul, v = o
    adres = _istemci_adresi(request)
    kurulum = not kul["iki_asama_acik"]
    gizli = _bekleyen_gizli(kul) if kurulum else kasa.coz(kul["iki_asama_gizli"] or "").get("g", "")
    # kod denemelerinin kendi sayacı: şifreyle giriş "e:" ve adres sayaçlarını siler, bunu silmez;
    # yalnız doğru kod siler (yoksa şifreyi bilen biri her girişte sayacı sıfırlayıp kodu sınırsız dener)
    kod_sayaci = f"iki:{kul['id']}"
    # gövde sınır denetiminden ÖNCE okunur: denetim ile hata kaydı arasında bekleme (await) kalmaz. Tersinde gövdesi
    # bekletilen yüzlerce eşzamanlı istek denetimi birlikte geçip her biri bir kod denemesi oluyordu.
    kod = (await _form(request)).get("kod", "")[:20]
    if oturum.engelli_mi(adres) or oturum.engelli_mi("e:" + kul["eposta"]) or oturum.engelli_mi(kod_sayaci):
        kok_depo.log("iki_asama", {"adres": adres, "eposta": kul["eposta"]}, "engellendi", hata="çok fazla hatalı deneme")
        return _iki_asama_sayfasi(kul, gizli if kurulum else None,
                                  "Çok fazla hatalı deneme yapıldı. Lütfen 15 dakika sonra tekrar deneyin.", 429)
    adim = kimlik.totp_dogrula(gizli, kod, kul.get("iki_asama_son_adim")) if gizli else None
    kurtarma = None
    if adim is None and not kurulum:
        kodlar = json.loads(kul.get("kurtarma_kodlari") or "[]")
        if kimlik.kurtarma_ozeti(kod) in kodlar:
            kurtarma = [k for k in kodlar if k != kimlik.kurtarma_ozeti(kod)]
    if adim is None and kurtarma is None:
        oturum.hata_ekle(adres); oturum.hata_ekle("e:" + kul["eposta"]); oturum.hata_ekle(kod_sayaci)
        kok_depo.log("iki_asama", {"adres": adres, "eposta": kul["eposta"]}, "basarisiz")
        return _iki_asama_sayfasi(kul, gizli if kurulum else None, "Kod tutmadı. Uygulamadaki güncel kodu yazın.", 401)
    oturum.hatalari_sil(adres); oturum.hatalari_sil("e:" + kul["eposta"]); oturum.hatalari_sil(kod_sayaci)
    deger = kullanici_cerezi.uret(kul["id"], v.get("f"), kul["oturum_surumu"], iki_asama=True)
    if kurulum:
        kodlar = kimlik.kurtarma_kodlari()
        kok_depo.iki_asama_yaz(kul["id"], iki_asama_acik=1, iki_asama_son_adim=adim,
                               kurtarma_kodlari=json.dumps([kimlik.kurtarma_ozeti(k) for k in kodlar]))
        kok_depo.log("iki_asama", {"adres": adres, "eposta": kul["eposta"]}, "kuruldu")
        form = ('<div class="bilgi">İki aşamalı doğrulama açıldı. Telefonunuz kaybolursa giriş için bu kodları kullanırsınız. '
                'Her kod bir kez geçer. Şimdi güvenli bir yere kaydedin; bu ekran kapanınca bir daha gösterilmez.</div>'
                '<pre class="kurtarma" style="font:700 15px/1.8 monospace;user-select:all;margin:0 0 16px">'
                + html.escape("\n".join(kodlar)) + '</pre>'
                f'<form method="get" action="{_panel_yolu(request)}"><button class="gir" type="submit">Kaydettim, devam et</button></form>')
        return _cerez_yaz(_html_sayfa("Orkeflow", "Kurtarma kodları", form, kul["eposta"]), request, deger)
    if kurtarma is not None:
        kok_depo.iki_asama_yaz(kul["id"], kurtarma_kodlari=json.dumps(kurtarma))
        kok_depo.log("iki_asama", {"adres": adres, "eposta": kul["eposta"]}, {"kurtarma_kodu": "kullanıldı", "kalan": len(kurtarma)})
    else:
        kok_depo.iki_asama_yaz(kul["id"], iki_asama_son_adim=adim)
        kok_depo.log("iki_asama", {"adres": adres, "eposta": kul["eposta"]}, "basarili")
    return _cerez_yaz(RedirectResponse(_panel_yolu(request), status_code=303), request, deger)


@app.get("/cikis")
def cikis():
    yanit = RedirectResponse("/giris", status_code=303)
    yanit.delete_cookie(CEREZ, path="/")
    return yanit


# ------------------------------------------------------------------ genel
@app.get("/")
def kok(request: Request):
    if not COK:
        return RedirectResponse("/demo" if ayar.DEMO_MODU else "/panel")
    return _yeni_adrese(request) or HTMLResponse(TANITIM_HTML, headers={**sesli_panel.BASLIKLAR, "Cache-Control": "public, max-age=300"})


@app.get("/robots.txt")
def robots():
    if not COK:
        raise HTTPException(404)
    # /giris bilerek yok: taranmazsa sayfadaki noindex görülmez
    kapali = "".join(f"Disallow: {y}\n" for y in ("/panel", "/secim", "/sesli", "/yonetim", "/admin"))
    return PlainTextResponse(f"User-agent: *\n{kapali}\nSitemap: {TANITIM_ADRESI}/sitemap.xml\n")


@app.get("/sitemap.xml")
def site_haritasi():
    if not COK:
        raise HTTPException(404)
    return Response('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    f"<url><loc>{TANITIM_ADRESI}/</loc></url></urlset>\n", media_type="application/xml")


@app.get("/saglik")
def saglik():
    try:
        kok_depo.saglik()
        db = "ok"
    except Exception as e:
        db = f"hata: {type(e).__name__}"
    v = {"durum": "ok" if db == "ok" else "sorunlu", "veritabani": db, "cok_firma": COK}
    if not COK:
        v.update({"katalog": katalog.kaynak, "whatsapp": ayar.whatsapp_hazir, "gonderim_modu": postaci.mod()})
    elif sesli_db.acik():   # sesli tarafın sorunu Yazılı'nın "durum" bilgisini değiştirmez
        v["sesli"] = "ok" if _sesli_oku(lambda c: c.run("select 1")) else "ulasilamiyor"
    else:
        v["sesli"] = "kapali"
    return v


# ------------------------------------------------------------------ kart ekranı ve sesli panel
SESLI_BEKLEME_SN = 2
_sesli_okuyucu = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sesli")


def _sesli_oku(is_):
    """Sesli veritabanından kısa bilgi okur. En fazla iki saniye bekler; cevap gelmezse None döner, ekran beklemez."""
    def calis():
        with sesli_db.baglanti() as c:
            return is_(c)
    gelecek = _sesli_okuyucu.submit(calis)
    try:
        return gelecek.result(SESLI_BEKLEME_SN)
    except Exception:
        gelecek.cancel()
        return None


def sesli_yetki(request: Request) -> sesli_panel.Oturum:
    """Sesli panelin kapısı. Sesli firma yalnız oturumdaki firmanın kaydından bulunur; adres ya da form onu değiştiremez.
    Yazılı'nın deneme ve üyelik süresi burada aranmaz."""
    if not COK:
        raise HTTPException(404)
    kul, f = _oturum_firmasi(request)
    if not f["sesli_firma_id"]:
        raise SesliKapali()
    izinler = frozenset(yetki.izinler(kul["rol"], kul.get("izinler")))
    if "siparis.gor" not in izinler:
        raise IzinYok()
    if (sekme := request.headers.get("x-firma")) and sekme != f["id"]:
        raise SekmeKilidi(ESKI_SAYFA, 409)
    return sesli_panel.Oturum(int(f["sesli_firma_id"]), f["id"], f["ad"], (kul["ad"] or kul["eposta"])[:40],
                              _sekme_anahtari(kul, "sesli", f["id"]), izinler)


def _oturum_firmasi(request: Request) -> tuple[dict, dict]:
    """Girişi tamamlanmış kullanıcı ve oturumundaki firma (çok firma)."""
    o = _oturum_kullanicisi(request)
    if not o:
        raise GirisGerekli()
    kul, v = o
    if kul["sifre_degismeli"]:
        raise SifreDegismeli()
    if _iki_asama_bekliyor(kul, v):
        raise IkiAsamaGerekli()
    f = kok_depo.firma_al(v["f"]) if v.get("f") else None
    if not f:
        raise FirmaSecilmeli()
    return kul, f


@app.get("/secim", response_class=HTMLResponse)
def secim(request: Request):
    """Girişten sonra açılan kart ekranı: Yazılı Sipariş ya da Sesli Sipariş."""
    if not COK:
        return RedirectResponse("/panel", status_code=303)
    kul, f = _oturum_firmasi(request)
    siparis_gorur = "siparis.gor" in yetki.izinler(kul["rol"], kul.get("izinler"))
    yazili = {"acik": bool(f["yazili_acik"]), "not": "Paketinizde yok. Açtırmak için Orkeflow'a yazın.", "sayi": None}
    if yazili["acik"] and siparis_gorur:
        yazili["sayi"] = kok_depo.firma(f["id"]).yeni_siparis_sayisi()
    sesli = {"acik": False, "not": yazili["not"], "sayi": None}
    if f["sesli_firma_id"] and not siparis_gorur:
        sesli["not"] = "Bu paneli görme yetkiniz yok. Firma yöneticinizden isteyebilirsiniz."
    elif f["sesli_firma_id"]:
        sesli["sayi"] = _sesli_oku(lambda c: sesli_veri.yeni_sayisi(c, int(f["sesli_firma_id"])))
        sesli["acik"], sesli["not"] = sesli["sayi"] is not None, "Şu an ulaşılamıyor. Birazdan sayfayı yenileyin."
    return HTMLResponse(SECIM_HTML.render(firma=f["ad"], kim=kul["ad"] or kul["eposta"], orkeflow=kul["rol"] == "orkeflow",
                                          yazili=yazili, sesli=sesli), headers=sesli_panel.BASLIKLAR)


# ---------------------------------------------------------------- webhook
@app.get("/webhook")
def webhook_dogrula(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and ayar.WHATSAPP_VERIFY_TOKEN and \
            secrets.compare_digest(p.get("hub.verify_token", ""), ayar.WHATSAPP_VERIFY_TOKEN):
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(403, "doğrulama başarısız")


def _gelen_baglam(m: dict) -> Baglam | None:
    """Mesajın yazıldığı numaraya göre firmayı bulur. Çok firmada numarası bağlı olmayan ya da durdurulmuş
    firmaya gelen mesaj işlenmez (bayiye cevap gitmez), sistem loguna düşer."""
    if not COK:
        return baglamlar.al(VARSAYILAN_FIRMA)
    f = kok_depo.firma_numaradan(m.get("numara_id", ""))
    if not f:
        kok_depo.log("bilinmeyen_numara", {"numara_id": m.get("numara_id"), "mesaj_id": m.get("mesaj_id")}, None,
                     hata="mesajın geldiği numara hiçbir firmaya bağlı değil")
        return None
    return _firma_baglami(f, m.get("mesaj_id"))


def _firma_baglami(f: dict, mesaj_id: str | None) -> Baglam | None:
    """Durdurulmuş ya da aboneliği bitmiş firmaya gelen mesaj işlenmez (bayiye cevap gitmez), sistem loguna düşer."""
    m = {"mesaj_id": mesaj_id}
    if f["durum"] != "aktif":
        kok_depo.log("durdurulmus_firma", {"firma": f["id"], "mesaj_id": m.get("mesaj_id")}, "işlenmedi")
        return None
    if not _abonelik(f)["aktif"]:
        kok_depo.log("abonelik_pasif", {"firma": f["id"], "mesaj_id": m.get("mesaj_id")}, "işlenmedi")
        return None
    return baglamlar.al(f["id"])


def _mesaji_isle(m: dict, b: Baglam | None = None) -> None:
    try:
        b = b or _gelen_baglam(m)
        if b is None:
            return
        if m["tur"] not in ("text", "button", "interactive") or not m["metin"]:
            if not b.depo.mesaj_yeni_mi(m["mesaj_id"]):
                return
            cevap = b.katalog.mesaj("sadece_metin") if b.katalog.gelen_bayi(m["telefon"]) else b.katalog.mesaj("kayitsiz")
            b.postaci.ilet([{"alici": m["telefon"], "metin": cevap, "tur": "bayi_cevap"}])
            return
        b.postaci.ilet(b.asistan.mesaj_isle(m["telefon"], m["metin"], m["mesaj_id"]))
    except Exception as e:  # buraya düşmemeli; düşerse yine de sunucu ayakta kalır
        (b.depo if b else kok_depo).log("webhook_isle", m, None, hata=f"{type(e).__name__}: {e}")
        if b:
            b.postaci.ilet([{"alici": None, "metin": f"Webhook işlenemedi: {e}", "tur": "hata_bildirimi"}])


@app.post("/webhook")
async def webhook_al(request: Request, arka: BackgroundTasks):
    if COK:
        raise HTTPException(404)  # çok firmalı kurulumda WhatsApp yalnız Kapso üzerinden bağlanır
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
        kok_depo.log("kapso_imza", {"olay": request.headers.get("x-webhook-event")}, None, hata="imza doğrulanamadı")
        raise HTTPException(401, "imza geçersiz")
    try:
        veri = json.loads(govde or b"{}")
    except ValueError:
        return {"ok": True}
    for m in kapso_gelen_mesajlar(veri):
        arka.add_task(_mesaji_isle, m)
    return {"ok": True}


TELEGRAM_ANAHTARI = re.compile(r"^[A-Za-z0-9_-]{20,100}$")


def _telegram_basligi(anahtar: str) -> str:
    """Telegram'ın her istekte yolladığı gizli başlık. Adresteki anahtardan sunucunun şifreleme anahtarıyla türetilir:
    adres bir logda görünse bile başlık tahmin edilemez. Veritabanında saklanmaz."""
    return hmac.new(ayar.SIFRELEME_ANAHTARI.encode(), f"telegram:{anahtar}".encode(), hashlib.sha256).hexdigest()


def _mesaj_tabani() -> str:
    """Botların ve Kapso'nun yazdığı adres. Kişilerin gördüğü PANEL_ADRESI değişse de bu sabit kalabilir: teknisyen botun
    adresini bununla karşılaştırır, farklıysa yeniden kurar."""
    return ayar.WEBHOOK_ADRESI or ayar.PANEL_ADRESI


def _webhook_adresi(f: dict) -> str | None:
    """Firmanın botunun olması gereken mesaj adresi."""
    gizli = f.get("telegram_anahtar")
    return f"{_mesaj_tabani()}/webhook/telegram/{gizli}" if gizli and _mesaj_tabani() else None


def _webhook_yenile(f: dict) -> None:
    """Teknisyenin onarımı: botun mesaj adresini kayıtlı anahtarla yeniden kurar. Bayinin bekleyen mesajları atılmaz."""
    adres = _webhook_adresi(f)
    if not (adres and kasa.hazir and f.get("telegram_bot_gizli")):
        raise RuntimeError("bot anahtarı ya da panel adresi yok")
    telegram.webhook_kur(kasa.coz(f["telegram_bot_gizli"])["t"], adres, _telegram_basligi(f["telegram_anahtar"]), bekleyenleri_at=False)
    kok_depo.log("telegram_onarim", {"firma": f["id"]}, "mesaj adresi yenilendi")


teknisyen.webhook_adresi, teknisyen.webhook_yenile = _webhook_adresi, _webhook_yenile


def _takilan_cevaplarini_ilet(b: Baglam, telefon: str, cevaplar: list[dict]) -> None:
    """Teknisyenin yeniden işlediği mesajın cevabı: Telegram firmasında bayiye doğrudan ve menü düğmeleriyle gider
    (canlı akıştaki gibi); WhatsApp firmasında firmanın gönderim moduna uyar."""
    if isinstance(b.postaci.gonderici, telegram.TelegramGonderici):
        cevaplar = Menu(b.asistan).dugme_ekle(telefon, cevaplar, yazi_kaynakli=True)
        b.postaci.ilet(_bildirim_dugmeleri(b, cevaplar), dogrudan=True)
    else:
        b.postaci.ilet(cevaplar)


teknisyen.cevap_ilet = _takilan_cevaplarini_ilet


@app.post("/webhook/telegram/{anahtar}")
async def telegram_webhook(anahtar: str, request: Request, arka: BackgroundTasks):
    """Firmanın botuna gelen güncelleme. Adres firmaya özel gizli anahtarı taşır; Telegram aynı anahtarı başlıkta da yollar."""
    if not COK:
        raise HTTPException(404)
    f = kok_depo.firma_telegramdan(anahtar) if TELEGRAM_ANAHTARI.match(anahtar) else None
    baslik = request.headers.get("x-telegram-bot-api-secret-token") or ""
    if not f or not secrets.compare_digest(baslik.encode(), _telegram_basligi(anahtar).encode()):
        kok_depo.log("telegram_imza", None, None, hata="bilinmeyen adres ya da gizli başlık tutmadı")
        raise HTTPException(403, "geçersiz")
    try:
        veri = json.loads(await request.body() or b"{}")
    except ValueError:
        return {"ok": True}
    m = telegram.gelen_guncelleme(veri)
    if m and f.get("kanal") == "telegram":
        arka.add_task(_telegram_isle, f["id"], m)
    return {"ok": True}


def _telegram_karsilama(b: Baglam) -> str:
    ad = b.katalog.ayar_degeri("firma_adi", "")
    selam = f"Merhaba, {ad} sipariş hattına hoş geldiniz." if ad else "Merhaba, sipariş hattına hoş geldiniz."
    return f"{selam}\n\nSizi tanıyabilmemiz için aşağıdaki \"{telegram.PAYLAS_DUGMESI}\" düğmesine bir kez basın."


def _panel_dugmesi() -> list:
    return [[{"id": "panel", "baslik": "🖥 Panelde aç", "url": f"{ayar.PANEL_ADRESI}/panel#siparisler"}]] if ayar.PANEL_ADRESI else []


def _bildirim_dugmeleri(b: Baglam, cevaplar: list[dict]) -> list[dict]:
    """"Yeni sipariş" bildirimi: kontrol bekleyen siparişte Onayla / Reddet, her zaman Panelde aç."""
    for c in cevaplar:
        no = (c.get("ozet") or {}).get("siparis_no")
        if c.get("tur") != "yeni_siparis" or not no:
            continue
        s = b.depo.siparis_al(no)
        if not s:
            continue
        satirlar = (toptanci_karar_dugmeleri(no, s["surum"]) if sade_durum(s["durum"]) == "kontrol_bekliyor" else
                    [[{"id": f"p:d:{no}", "baslik": "📋 Detaylar"}]]) + _panel_dugmesi()
        if satirlar:
            c["butonlar"] = {"satirlar": satirlar}
    return cevaplar


def _telegram_yetkisi(b: Baglam, firma_id: str, tel: str) -> tuple[Kisi, set[str]] | None:
    """Bu numaranın toptancı ekranındaki yetkisi. Her mesajda yeniden okunur: numara ya da hesap değişince yetki o anda biter.
    Rapor numarası firma yöneticisidir; panelde telefonu yazılı personel yalnız kendi panel izinlerini kullanır."""
    if tel and tel == telefon_normalize(b.katalog.ayar_degeri("toptanci_telefon", "")):
        return Kisi("Telegram (rapor kişisi)", "telegram"), yetki.izinler("firma")
    k = kok_depo.telefondan_personel(firma_id, tel) if tel else None
    if k:
        izinler = yetki.izinler(k["rol"], k.get("izinler"))
        if "siparis.gor" in izinler:
            return Kisi(k["eposta"], k["rol"]), izinler
    return None


def _ekrani_gonder(g, sohbet: str, ekran: dict, mesaj_no: str | None = None) -> None:
    """Menü ekranı: basılan mesajın yerine yazılır (mesaj_no varsa), yoksa yeni mesaj olarak gider."""
    isaret = telegram.klavye({"satirlar": ekran.get("satirlar") or []})
    if mesaj_no:
        g.duzenle(sohbet, mesaj_no, ekran["metin"], isaret)
    else:
        g.sohbete_gonder(sohbet, ekran["metin"], isaret)


MENU_TARIFI = "Menüye dönmek için sol alttaki \"Menu\" düğmesine basıp /start seçebilirsiniz."
_BAYI_KILITLERI: dict[tuple[str, str], threading.Lock] = {}
_BAYI_KILITLERI_KILIDI = threading.Lock()


def _bayi_kilidi(firma_id: str, tel: str) -> threading.Lock:
    """Firma + bayi başına kilit: aynı bayinin eşzamanlı iki güncellemesi aynı sepeti okuyup birbirini ezmesin."""
    with _BAYI_KILITLERI_KILIDI:
        if len(_BAYI_KILITLERI) > 10_000:   # bellek sınırı: kullanılmayan kilitler atılır
            for anahtar in [a for a, k in _BAYI_KILITLERI.items() if not k.locked()]:
                del _BAYI_KILITLERI[anahtar]
        return _BAYI_KILITLERI.setdefault((firma_id, tel), threading.Lock())


def _toptanci_dugmesi(b: Baglam, g, toptanci: ToptanciMenu, m: dict) -> None:
    e = toptanci.isle(m["metin"])
    if e is None:
        b.depo.log("personel_dugmesi_reddedildi", {"telefon": toptanci.tel, "dugme": m["metin"]}, "bu işlem için izni yok ya da düğme geçersiz")
        e = toptanci.ana("Bu işlem için yetkiniz yok.")
    if toptanci.foto:
        try:
            g.foto_gonder(m["sohbet_id"], toptanci.foto, "Bayinin gönderdiği fotoğraf")
        except Exception as h:
            b.depo.log("sorun_fotografi", {"dugme": m["metin"]}, None, hata=type(h).__name__)
            e["metin"] = "Fotoğraf şu an gösterilemedi.\n\n" + e["metin"]
    _ekrani_gonder(g, m["sohbet_id"], e, m.get("mesaj_no"))


def _telegram_mesaji(b: Baglam, g, m: dict, tel: str, bayi: dict | None, toptanci: ToptanciMenu | None) -> None:
    """Bağlı kullanıcının mesajı. Yetkili kişi /start ile toptancı menüsünü, bayi kendi menüsünü görür."""
    servis = SiparisServisi(b)
    menu = Menu(b.asistan, servis)
    metin = (m.get("metin") or "").strip()
    menu_dugmesi = m["tur"] == "baslat" or (m["tur"] == "text" and metin == telegram.MENU_YAZISI)
    if menu_dugmesi or m["tur"] in ("foto", "diger"):
        if not b.depo.mesaj_yeni_mi(m["mesaj_id"]):
            return
        e = BayiSiparisleri(menu, servis, tel, bayi).yazi(metin, m["foto"]) if bayi and m["tur"] == "foto" else None
        if e is None:
            if menu_dugmesi:
                YarimIs(b.depo, tel).sil()
            if menu_dugmesi and bayi and not toptanci:   # alttaki kalıcı "Menü" düğmesi kaldırıldı (2026-12-20): eskiden kurulmuş olan silinir
                g.sohbete_gonder(m["sohbet_id"], MENU_TARIFI, telegram.KLAVYEYI_KALDIR)
            onek = "" if menu_dugmesi else ("Fotoğraf ve sesli mesajı okuyamıyorum. " + (
                "Siparişinizi yazarak ya da aşağıdaki menüden verebilirsiniz." if bayi and not toptanci else "Aşağıdaki menüyü kullanabilirsiniz."))
            e = toptanci.ana(onek) if toptanci else menu.ana(tel, onek)
        _ekrani_gonder(g, m["sohbet_id"], e)
        return
    yazi, mesaj_id = m["tur"] == "text", m["mesaj_id"]
    if yazi and (not bayi or YarimIs(b.depo, tel).al()):   # yarım cevap, sorun açıklaması ya da düzenleme varsa yazı ona gider, sipariş sayılmaz
        if not b.depo.mesaj_yeni_mi(mesaj_id):   # yazmadan önce: Telegram aynı mesajı iki kez yollarsa açıklama katlanmaz
            return
        mesaj_id = None   # aşağıda sipariş akışına düşerse "zaten işlendi" sayılmasın
        e = (toptanci.yazi(metin) if toptanci else None) or (BayiSiparisleri(menu, servis, tel, bayi).yazi(metin) if bayi else toptanci.ana())
        if e:
            _ekrani_gonder(g, m["sohbet_id"], e)
            return
    if m["tur"] == "interactive" and metin.startswith("m:"):
        if not b.depo.mesaj_yeni_mi(m["mesaj_id"]):
            return
        ekranlar, cevaplar = menu.isle(tel, metin)
        if metin == "m:ana" and toptanci:
            ekranlar[0]["satirlar"].append([{"id": "p:ana", "baslik": "🏪 Sipariş Yönetimi"}])
    else:   # bayinin yazdığı sipariş ya da sipariş akışının kendi düğmeleri (onay, iptal, seçim)
        # mükerrer kontrolü mesaj_isle içinde (burada ayrıca yapılırsa mesaj "zaten işlendi" sayılır)
        ekranlar, cevaplar = [], b.asistan.mesaj_isle(tel, m["metin"], mesaj_id)
    for i, e in enumerate(ekranlar):
        _ekrani_gonder(g, m["sohbet_id"], e, m.get("mesaj_no") if i == 0 else None)
    if cevaplar:
        # yazıyla gelen siparişte de cevap beklemeden gider: sipariş ancak özetten sonra bayinin açık onayıyla
        # (ve firma isterse personel kontrolüyle) kesinleşir
        b.postaci.ilet(_bildirim_dugmeleri(b, menu.dugme_ekle(tel, cevaplar, yazi_kaynakli=yazi)), dogrudan=True)


def _telegram_isle(firma_id: str, m: dict) -> None:
    """Bağlı olmayan kullanıcıdan numara istenir; numara bayi listesindeyse (ya da rapor numarasıysa) Telegram hesabı
    o telefona bağlanır. Bağlı kullanıcının mesajı WhatsApp'takiyle aynı sipariş akışına girer."""
    b = None
    try:
        f = kok_depo.firma_al(firma_id)
        b = _firma_baglami(f, m["mesaj_id"]) if f else None
        if f and b is None:
            _hat_kapali_bildir(f, m)
            return
        g = b.postaci.gonderici if b else None
        if not isinstance(g, telegram.TelegramGonderici):
            return
        if m.get("geri_cagri_id"):
            g.geri_cagri_onayla(m["geri_cagri_id"])
        tel = b.depo.telegram_telefonu(m["telegram_id"])
        if m["tur"] == "contact":
            if not b.depo.mesaj_yeni_mi(m["mesaj_id"]):
                return
            if not m["kisi_id"] or m["kisi_id"] != m["telegram_id"]:
                g.sohbete_gonder(m["sohbet_id"], "Lütfen başkasının değil, kendi numaranızı paylaşın.", telegram.paylas_klavyesi())
                return
            numara = telefon_normalize(gelen_numara(m["kisi_telefonu"]))
            bayi = b.katalog.gelen_bayi(numara)
            yetkili = _telegram_yetkisi(b, firma_id, numara)
            if not (bayi or yetkili):
                b.depo.log("telegram_kayitsiz", {"telegram_id": m["telegram_id"]}, "kayitsiz")
                g.sohbete_gonder(m["sohbet_id"], b.katalog.mesaj("kayitsiz"), telegram.KLAVYEYI_KALDIR)
                return
            b.depo.telegram_bagla(m["telegram_id"], m["sohbet_id"], numara)
            b.depo.log("telegram_baglandi", {"telegram_id": m["telegram_id"], "telefon": numara}, "yetkili" if yetkili else "bayi")
            if yetkili:
                rapor = numara == telefon_normalize(b.katalog.ayar_degeri("toptanci_telefon", ""))
                g.sohbete_gonder(m["sohbet_id"], "Teşekkürler, numaranız eşleşti." + (
                    " Gün sonu raporu ve yeni sipariş bildirimleri buraya gelecek." if rapor else ""), telegram.KLAVYEYI_KALDIR)
                _ekrani_gonder(g, m["sohbet_id"], ToptanciMenu(b, numara, *yetkili, ayar.PANEL_ADRESI, bool(bayi)).ana())
                return
            g.sohbete_gonder(m["sohbet_id"], f"Teşekkürler, {bayi['bayi_adi']}. Numaranız eşleşti.\n\n{MENU_TARIFI}",
                             telegram.KLAVYEYI_KALDIR)
            _ekrani_gonder(g, m["sohbet_id"], Menu(b.asistan).ana(numara))
            return
        if not tel:
            if b.depo.mesaj_yeni_mi(m["mesaj_id"]):
                g.sohbete_gonder(m["sohbet_id"], _telegram_karsilama(b), telegram.paylas_klavyesi())
            return
        yetkili, bayi = _telegram_yetkisi(b, firma_id, tel), b.katalog.gelen_bayi(tel)
        if m["tur"] == "interactive" and m["metin"].startswith("p:") and not yetkili:
            if b.depo.mesaj_yeni_mi(m["mesaj_id"]):
                b.depo.log("personel_dugmesi_reddedildi", {"telefon": tel, "dugme": m["metin"]}, "yetkisi yok")
            return
        if not (bayi or yetkili):   # bayi listesinden çıkarılmış, pasif bayi ya da yetkisi alınmış personel
            if m["tur"] != "interactive" and b.depo.mesaj_yeni_mi(m["mesaj_id"]):
                b.depo.log("telegram_kayitsiz", {"telegram_id": m["telegram_id"]}, "bağlı ama bayi değil")
                g.sohbete_gonder(m["sohbet_id"], b.katalog.mesaj("kayitsiz"), telegram.KLAVYEYI_KALDIR)
            return
        # aynı kişinin art arda gelen mesajları (yazı + düğme) sırayla işlenir: sepet değişikliği kaybolmaz
        with _bayi_kilidi(firma_id, tel):
            toptanci = ToptanciMenu(b, tel, *yetkili, ayar.PANEL_ADRESI, bool(bayi)) if yetkili else None
            if m["tur"] == "interactive" and (m["metin"].startswith("p:") or not bayi):
                if b.depo.mesaj_yeni_mi(m["mesaj_id"]):
                    _toptanci_dugmesi(b, g, toptanci, m)
                return
            _telegram_mesaji(b, g, m, tel, bayi, toptanci)
    except Exception as e:  # sunucu ayakta kalır; hata teknisyene düşer
        (b.depo if b else kok_depo).log("telegram_isle", {"firma": firma_id, "tur": m.get("tur")}, None, hata=f"{type(e).__name__}: {e}")
        if b:
            hata_kaydet(b.depo, exc=e, nerede="telegram_isle")


@app.post("/webhook/kapso/proje")
async def kapso_proje_webhook(request: Request, arka: BackgroundTasks):
    """Kapso proje olayları: numara bağlandı / yeniden bağlandı / koptu. Mesaj taşımaz."""
    govde = await request.body()
    if not kapso_imza_dogru(ayar.KAPSO_WEBHOOK_SECRET, govde, request.headers.get("x-webhook-signature")):
        kok_depo.log("kapso_imza", {"olay": request.headers.get("x-webhook-event")}, None, hata="imza doğrulanamadı")
        raise HTTPException(401, "imza geçersiz")
    try:
        veri = json.loads(govde or b"{}")
    except ValueError:
        return {"ok": True}
    if not isinstance(veri, dict):
        return {"ok": True}
    olay = str(request.headers.get("x-webhook-event") or veri.get("event") or veri.get("type") or "")
    ic = veri.get("data")
    olaylar = ic if isinstance(ic, list) else [ic] if isinstance(ic, dict) and ic.get("phone_number_id") else [veri]
    taban = str(request.base_url).rstrip("/")
    for o in olaylar:
        if isinstance(o, dict):
            arka.add_task(_numara_olayi, olay, o, taban)
    return {"ok": True}


def _numara_olayi(olay: str, o: dict, taban: str) -> None:
    """Firma, olaydaki External ID ile bulunur ve Kapso müşteri kimliği firmadakiyle birebir tutmalıdır;
    tutmazsa hiçbir şey yazılmaz. Aynı olay iki kez gelirse sonuç değişmez."""
    pid = str(o.get("phone_number_id") or "")
    mus = o.get("customer") or {}
    girdi = {"olay": olay, "numara_id": pid, "musteri": mus.get("id"), "external_id": mus.get("external_id")}
    try:
        if olay in ("whatsapp.phone_number.created", "whatsapp.phone_number.reconnected"):
            ext = str(mus.get("external_id") or mus.get("external_customer_id") or "")
            f = kok_depo.firma_al(ext) if ext else None
            if not f or not mus.get("id") or f.get("kapso_musteri_id") != mus.get("id"):
                kok_depo.log("numara_olayi", girdi, None, hata="olay hiçbir firmayla eşleşmedi")
                return
            if f.get("kapso_numara_id") == pid:
                if f.get("baglanti_durumu") != "bagli":
                    kok_depo.firma_guncelle(f["id"], baglanti_durumu="bagli")
                kok_depo.log("numara_olayi", girdi, {"firma": f["id"], "durum": "bagli"})
                return
            sonuc = _numara_esle(f, taban, "kapso", ipucu=pid)
            kok_depo.log("numara_olayi", girdi, {"firma": f["id"], **sonuc})
        elif olay in ("whatsapp.phone_number.disconnected", "whatsapp.phone_number.deleted", "whatsapp.phone_number.offboarded"):
            f = kok_depo.firma_numaradan(pid)
            if not f:
                kok_depo.log("numara_olayi", girdi, {"durum": "firmasiz_numara"})
                return
            kok_depo.firma_guncelle(f["id"], baglanti_durumu="koptu")
            kok_depo.log("numara_olayi", girdi, {"firma": f["id"], "durum": "koptu"})
        else:
            kok_depo.log("numara_olayi", girdi, {"durum": "yok_sayildi"})
    except Exception as e:  # olay işlenemese de sunucu ayakta kalır; müşteri "Bağlantıyı kontrol et" ile yeniden dener
        kok_depo.log("numara_olayi", girdi, None, hata=f"{type(e).__name__}: {e}")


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
    # Kapso'dan dönüş başka siteden gelir; sıkı çerez bu ilk istekte gitmez, sayfanın kendi isteğinde gider.
    # Panel oturumu bu tarayıcıda açıksa numara firmaya kendiliğinden bağlanır; değilse ekibimiz bağlar.
    yanit = _bilgi_sayfasi("WhatsApp numaranız bağlandı",
                           '<span id="sonuc">Teşekkürler. Sipariş hattınız hazırlanıyor, kurulum tamamlanınca size haber vereceğiz. '
                           'Bu sayfayı kapatabilirsiniz.</span>')
    betik = """<script>
const pid = new URLSearchParams(location.search).get("phone_number_id") || "";
fetch("/panel/sekme").then(r => r.ok ? r.json() : Promise.reject()).then(s => fetch("/panel/whatsapp/kontrol", {method: "POST",
  headers: {"content-type": "application/json", "X-Firma": s.firma, "X-Sekme-Anahtari": s.anahtar},
  body: JSON.stringify({phone_number_id: pid})})).then(r => r.ok ? r.json() : null).then(v => {
  if (v && ["baglandi", "bagli"].includes(v.durum))
    document.getElementById("sonuc").textContent = "Numaranız sipariş hattınıza bağlandı. Panelinize dönebilirsiniz.";
}).catch(() => {});
</script>"""
    return HTMLResponse(yanit.body.decode().replace("</body>", betik + "</body>"))


BAGLANTI_HATALARI = {
    "facebook_auth_failed": "Facebook girişi tamamlanamadı.",
    "phone_verification_failed": "Telefonunuza gelen doğrulama kodu onaylanamadı.",
}


@app.get("/baglanamadi")
def baglanamadi(error_code: str = ""):
    kod = re.sub(r"[^a-z0-9_]", "", error_code.lower())[:60]
    if kod:
        kok_depo.log("baglanamadi", {"hata_kodu": kod}, None)
    neden = BAGLANTI_HATALARI.get(kod, "")
    return _bilgi_sayfasi("Bağlantı tamamlanamadı",
                          (neden + " " if neden else "") + "WhatsApp numaranız bağlanamadı. Panelinizde \"WhatsApp numaramı bağla\" "
                          "düğmesine yeniden basarak tekrar deneyebilirsiniz. Sorun sürerse bizimle iletişime geçin.")


# ---------------------------------------------------------------- test ucu
@app.post("/test/mesaj")
async def test_mesaj(request: Request, er: Erisim = Depends(yonetici_yetki)):
    """WhatsApp'a gitmeden konuşmayı dener (çok firmada yöneticinin seçtiği firmada). Cevaplar yalnız ekrana döner."""
    if not ayar.TEST_UCU_ACIK:
        raise HTTPException(404)
    v = await request.json()
    cevaplar = er.asistan.mesaj_isle(telefon_normalize(v["telefon"]), v["metin"], v.get("mesaj_id"))
    return {"cevaplar": cevaplar}


# ------------------------------------------------------------------- panel
@app.get("/panel", response_class=HTMLResponse)
def panel(er: Erisim = Depends(izin("panel"))):
    if not COK:
        return _sekmeli_sayfa(PANEL_HTML)
    f = _er_firmasi(er)
    serit = ""
    if er.orkeflow:
        serit = ('<div id="yonetici-seridi" role="status"><p><b>' + html.escape(f["ad"]) + '</b> firmasının panelini yönetiyorsunuz.</p>'
                 '<a href="/yonetim">Firma değiştir</a></div>')
    return _sekmeli_sayfa(PANEL_HTML, f["id"], _sekme_anahtari(er.kullanici, "panel", f["id"]), serit)


def _sekmeli_sayfa(sayfa: str, firma: str = "", anahtar: str = "", serit: str = "") -> HTMLResponse:
    """Sayfaya açıldığı firmayı ve anahtarını yazar; sekme.js bunları sayfanın her isteğine ekler."""
    govde = f'<body data-firma="{html.escape(firma)}" data-anahtar="{html.escape(anahtar)}">{serit}{SEKME_BETIGI}'
    return HTMLResponse(sayfa.replace("<body>", govde, 1), headers={"Cache-Control": "no-store"})


@app.get("/panel/sekme")
def panel_sekme(er: Erisim = Depends(izin("panel"))):
    """Oturum çerezi ilk istekte gelmeyen dönüş sayfası (/baglandi) içindir."""
    if not COK:
        return {"firma": "", "anahtar": ""}
    fid = _er_firmasi(er)["id"]
    return {"firma": fid, "anahtar": _sekme_anahtari(er.kullanici, "panel", fid)}


def _gecis_oturumu(request: Request, firma_id: str) -> tuple[dict, dict] | Response:
    """Firma paneli bağlantısının ortak kapısı: girişi tamamlanmış Orkeflow yöneticisi değilse gidilecek yeri döner."""
    if not COK or not FIRMA_KIMLIGI.fullmatch(firma_id):
        raise HTTPException(404)
    o = _oturum_kullanicisi(request)
    yol = _giris_sonrasi(*o) if o else "/giris"
    if yol != "/panel":
        yanit = RedirectResponse(yol, status_code=303)
        yanit.set_cookie(HEDEF_CEREZ, firma_id, max_age=HEDEF_SN, httponly=True, secure=_guvenli_baglanti(request),
                         samesite="strict", path="/")
        return yanit
    return o


def _hedefi_unut(yanit: Response) -> Response:
    yanit.delete_cookie(HEDEF_CEREZ, path="/")
    return yanit


@app.get("/panel/ac/{firma_id}", response_class=HTMLResponse)
def panel_ac(firma_id: str, request: Request):
    """Orkeflow Manager'daki "Yönetim Panelini Aç" buraya gelir. Bu istek oturumdaki firmayı DEĞİŞTİRMEZ: firma kullanıcısı
    her zaman kendi paneline gider, yönetici onay ekranı görür."""
    o = _gecis_oturumu(request, firma_id)
    if isinstance(o, Response):
        return o
    kul, v = o
    if kul["rol"] != "orkeflow" or v.get("f") == firma_id:
        return _hedefi_unut(RedirectResponse("/panel", status_code=303))
    f = kok_depo.firma_al(firma_id)
    if not f:
        return _hedefi_unut(RedirectResponse("/yonetim", status_code=303))
    simdiki = kok_depo.firma_al(v["f"]) if v.get("f") else None
    form = (f'<form method="post" action="/panel/ac/{html.escape(firma_id)}"><div class="bilgi">'
            + (f'Şu an <b>{html.escape(simdiki["ad"])}</b> firmasını yönetiyorsunuz. ' if simdiki else "")
            + f'<b>{html.escape(f["ad"])}</b> firmasının paneline geçeceksiniz. Başka sekmelerde açık olan paneller kilitlenir.</div>'
            f'<input type="hidden" name="anahtar" value="{_sekme_anahtari(kul, "gecis", firma_id)}">'
            '<button class="gir" type="submit">Bu firmanın panelini aç</button></form>'
            '<p style="margin:16px 0 0;text-align:center"><a href="/panel">Vazgeç</a></p>')
    return _hedefi_unut(_html_sayfa(f["ad"], "Firma paneline geçiş", form, kul["eposta"]))


@app.post("/panel/ac/{firma_id}")
async def panel_ac_onay(firma_id: str, request: Request):
    o = _gecis_oturumu(request, firma_id)
    if isinstance(o, Response):
        return o
    kul, v = o
    if kul["rol"] != "orkeflow" or not _anahtar_tutuyor((await _form(request)).get("anahtar"), kul, "gecis", firma_id):
        raise SekmeKilidi(ESKI_SAYFA, 403)
    return _firmaya_gec(RedirectResponse("/panel", status_code=303), request, kul, v, _firma_bul(firma_id))


def _firmaya_gec(yanit: Response, request: Request, kul: dict, v: dict, f: dict) -> Response:
    """Yöneticinin oturumuna firmayı yazar. Firma seçimi yalnız imzalı çerezde durur. "Kod girildi" işareti ve bitiş mevcut
    oturumdan taşınır: doğrulama kapalıyken şifreyle açılmış oturum geçişle doğrulanmış sayılmasın (doğrulama sonra
    açılınca kod sorulur), geçiş oturumu da uzatmasın."""
    kok_depo.log("firmaya_gecis", {"firma": f["id"], "yonetici": kul["eposta"]}, None)
    deger = kullanici_cerezi.uret(kul["id"], f["id"], kul["oturum_surumu"], iki_asama=bool(v.get("m")), bitis=v.get("b"))
    return _cerez_yaz(yanit, request, deger)


@app.get("/panel/veri")
def panel_veri(er: Erisim = Depends(izin("panel"))):
    """Panelin çerçevesi: kim, hangi firma, izinler, menü işaretleri ve bildirimler. Ekran bunu düzenli aralıkla yeniler.
    Ham teknik hata dönmez; onlar kayıtta durur, teknisyen ve Orkeflow yönetim ekranı görür."""
    an, izinler = er.asistan._simdi(), er.izinler
    f = _er_firmasi(er) if COK else {}
    abonelik = _abonelik(f) if COK else None
    onay = raporlar.Raporlar(er.depo).onay_bekleyen() if "siparis.gor" in izinler else {"adet": 0}
    mesaj = sorgular.mesaj_sayimlari(er.depo) if "mesaj" in izinler else {}
    uyarilar = _uyarilar(er) if "ayarlar" in izinler else []
    cevap = _hata_cevabi(er)
    return {
        "rol": er.rol, "personel_rolu": er.personel_rolu, "rol_adi": yetki.rol_adi(er.personel_rolu), "izinler": sorted(izinler),
        "firma": er.katalog.ayar_degeri("firma_adi", "Sipariş Paneli"),
        "zaman": an.strftime("%d.%m.%Y %H:%M"), "bugun": an.strftime("%Y-%m-%d"), "mesai": er.asistan.mesai_icinde(an),
        "gonderim_modu": er.postaci.mod(), "mesaj_hatti": er.postaci.gonderici is not None,
        # çok firmalı: Orkeflow yöneticisi bir firmanın panelindeyken üstte uyarı ve Firmalar bağlantısı görünür
        "cok_firma": COK, "yonetim": er.orkeflow, "kullanici": (er.kullanici or {}).get("eposta", ""),
        "kullanici_adi": (er.kullanici or {}).get("ad", ""),
        "abonelik": abonelik, "kanal": (f.get("kanal") or "telegram") if COK else "whatsapp",
        "whatsapp_hat": {a: v for a, v in _whatsapp_durumu(f).items() if a != "waba"} if COK and "telegram" in izinler else None,
        "rozet": {"onay": onay["adet"], "mesaj": mesaj.get("bekleyen", 0) + mesaj.get("basarisiz", 0), "destek": cevap},
        "kurulum_tamam": er.katalog.ayar_degeri("kurulum_tamam", "") == "evet",
        "uyarilar": uyarilar, "bildirimler": _bildirimler(er, onay, mesaj, uyarilar, cevap, abonelik),
        "hata_cevabi": cevap, "durumlar": yonetim.SIPARIS_DURUMLARI, "birimler": yonetim.BIRIMLER,
    }


def _bildirimler(er: Erisim, onay: dict, mesaj: dict, uyarilar: list[dict], cevap: int, abonelik: dict | None) -> list[dict]:
    """Bildirim merkezi: şu an ilgilenilmesi gerekenler. Her satır kaydın kendisinden hesaplanır, düzelince kalkar."""
    b = []
    if abonelik and abonelik["kalan_gun"] is not None and abonelik["kalan_gun"] < 3:
        ne = "Deneme süreniz" if abonelik["plan"] == "deneme" else "Aboneliğiniz"
        b.append({"tur": "abonelik", "onem": "hata" if not abonelik["aktif"] else "uyari", "hedef": "destek",
                  "baslik": f"{ne} {'doldu' if not abonelik['aktif'] else 'bitiyor'}",
                  "metin": f"Bitiş: {_tarih_tr(abonelik['bitis'])}. Devam etmek için Orkeflow ile iletişime geçin."})
    if onay["adet"] and "siparis.karar" in er.izinler:
        b.append({"tur": "onay", "onem": "uyari", "hedef": "onay", "baslik": f"{onay['adet']} sipariş onayınızı bekliyor",
                  "metin": f"En eskisi {onay['en_eski'][8:10]}.{onay['en_eski'][5:7]}.{onay['en_eski'][:4]} {onay['en_eski'][11:16]}"})
    talep = er.depo.acik_talep_sayisi() if "siparis.karar" in er.izinler else 0
    if talep:
        b.append({"tur": "talep", "onem": "uyari", "hedef": "siparisler?talep=1", "baslik": f"{talep} bayi talebi ya da teslimat sorunu bekliyor", "metin": ""})
    if mesaj.get("bekleyen"):
        b.append({"tur": "mesaj", "onem": "bilgi", "hedef": "mesajlar", "baslik": f"{mesaj['bekleyen']} mesaj gönderim onayı bekliyor", "metin": ""})
    if mesaj.get("basarisiz"):
        b.append({"tur": "mesaj_hata", "onem": "hata", "hedef": "mesajlar/basarisiz", "baslik": f"{mesaj['basarisiz']} mesaj gönderilemedi", "metin": ""})
    if "urun.gor" in er.izinler:
        u = sorgular.urun_sayimlari(er.depo)
        for ad, yazi in (("tukenen", "ürünün stoğu tükendi"), ("kritik", "ürün kritik stok seviyesinde")):
            if u[ad]:
                b.append({"tur": "stok", "onem": "uyari", "hedef": f"urunler/{ad}", "baslik": f"{u[ad]} {yazi}", "metin": ""})
    if cevap:
        b.append({"tur": "destek", "onem": "bilgi", "hedef": "destek", "baslik": "Destek talebinize cevap geldi", "metin": ""})
    hedefler = {"urunler": "urunler", "firma": "ayarlar", "whatsapp": "telegram", "taslaklar": "mesajlar"}
    b += [{"tur": u["tur"], "onem": "uyari", "hedef": hedefler.get(u.get("yer") or u.get("duzeltme_yeri") or "", "ayarlar"),
           "baslik": u.get("baslik") or "Tamamlanması gereken bir ayar var", "metin": u["aciklama"]}
          for u in uyarilar if u["tur"] not in ("pencere_kapali", "bekleyen_taslak")]
    return b


def _hata_cevabi(er: Erisim) -> int:
    """Orkeflow'un cevapladığı ve firmanın henüz görmediği hata bildirimi sayısı (paneldeki düğmede işaret)."""
    try:
        return er.depo.hata_cevabi_okunmamis()
    except Exception as e:
        hata_kaydet(er.depo, exc=e, nerede="sunucu")
        return 0


def _uyarilar(er: Erisim) -> list[dict]:
    """Teknisyenin bu firmada bulduğu eksikler (denetim panel açılınca da koşar, düzelen kalkar). Demoda yok."""
    if ayar.DEMO_MODU:
        return []
    try:
        return teknisyen.firma_uyarilari(er.baglam)
    except Exception as e:
        hata_kaydet(er.depo, exc=e, nerede="teknisyen")
        return []


FIRMA_ALANLARI = ("firma_adi", "yetkili_adi", "firma_telefon", "toptanci_telefon",
                  "calisma_gunleri", "calisma_baslangic", "calisma_bitis", "icmal_saati", "personel_kontrolu",
                  "rapor_kanali", "rapor_eposta")


def _firma_bilgisi(er: Erisim) -> dict:
    v = {a: er.katalog.ayar_degeri(a, "") for a in FIRMA_ALANLARI}
    v["personel_kontrolu"] = v["personel_kontrolu"] or "acik"
    v["rapor_kanali"] = v["rapor_kanali"] or "telegram"
    v["kurulum_tamam"] = er.katalog.ayar_degeri("kurulum_tamam", "") == "evet"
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
    kanal = str(g.get("rapor_kanali", "") or "telegram").strip()
    temiz["rapor_kanali"] = kanal if kanal in RAPOR_KANALLARI else "telegram"
    eposta = kimlik.eposta_temizle(str(g.get("rapor_eposta", "") or ""))
    if eposta and not kimlik.eposta_gecerli(eposta):
        hata["rapor_eposta"] = "Geçerli bir e-posta adresi yazın."
    elif temiz["rapor_kanali"] != "telegram" and not eposta:
        hata["rapor_eposta"] = "Rapor e-postayla gidecekse adresi yazın."
    temiz["rapor_eposta"] = eposta
    return temiz, hata


@app.get("/panel/firma")
def firma_getir(er: Erisim = Depends(izin("ayarlar"))):
    return _firma_bilgisi(er)


@app.post("/panel/firma")
async def firma_kaydet(request: Request, er: Erisim = Depends(izin("ayarlar"))):
    try:
        gelen = await request.json()
    except ValueError:
        return JSONResponse({"hatalar": {"genel": "Form okunamadı."}}, status_code=400)
    gelen = gelen if isinstance(gelen, dict) else {}
    eski = _firma_bilgisi(er)
    kismi = bool(gelen.get("kismi"))   # Ayarlar ekranında her sekme yalnız kendi alanlarını gönderir, öbürlerine dokunulmaz
    temiz, hatalar = firma_dogrula({**eski, **gelen} if kismi else gelen)
    tamam = not hatalar
    if kismi:
        temiz, hatalar = ({a: v for a, v in x.items() if a in gelen} for x in (temiz, hatalar))
    if hatalar:
        return JSONResponse({"hatalar": hatalar}, status_code=422)
    try:
        er.katalog.ayarlari_kaydet({**temiz, **({"kurulum_tamam": "evet"} if tamam else {})})
    except Exception as e:
        er.depo.log("firma_bilgisi", {"rol": er.rol}, None, hata=f"{type(e).__name__}: {e}")
        return JSONResponse({"hatalar": {"genel": "Bilgiler kaydedilemedi, lütfen biraz sonra tekrar deneyin."}}, status_code=502)
    degisen = {k: v for k, v in temiz.items() if str(eski.get(k, "")) != v}
    er.depo.log("firma_bilgisi", {"rol": er.rol}, degisen)
    if degisen:
        er.depo.denetim(er.kisi, "ayar_kaydet", "ayar", None, degisen)
    return _firma_bilgisi(er)


# ------------------------------------------------- WhatsApp numarası bağlama (müşteri)
_link_istekleri: dict[str, list[float]] = {}
LINK_SINIRI = 3   # firma başına dakikada en çok bu kadar bağlantı linki


def _cok_firma_gerekli() -> None:
    if not COK:
        raise HTTPException(404)


@app.get("/panel/kanal")
def panel_kanal(er: Erisim = Depends(izin("telegram"))):
    """Firma panelindeki mesaj hattı kutusu: kanal ve botun durumu."""
    _cok_firma_gerekli()
    f = _er_firmasi(er)
    return {"kanal": f.get("kanal") or "telegram", "telegram": _telegram_durumu(f), "whatsapp": _whatsapp_durumu(f)}


@app.get("/panel/whatsapp")
def whatsapp_durumu(er: Erisim = Depends(izin("telegram"))):
    _cok_firma_gerekli()
    return _whatsapp_durumu(_er_firmasi(er))


@app.post("/panel/whatsapp/baglanti-linki")
def whatsapp_baglanti_linki(request: Request, er: Erisim = Depends(izin("telegram"))):
    """Firma her zaman oturumdan gelir. Numarası bağlı firmada (test firması dahil) link üretilmez."""
    _cok_firma_gerekli()
    f = _er_firmasi(er)
    koptu = bool(f.get("kapso_numara_id")) and f.get("baglanti_durumu") == "koptu"
    if f["id"] == TEST_FIRMASI or (f.get("kapso_numara_id") and not koptu):
        return JSONResponse({"hata": "WhatsApp numaranız zaten bağlı."}, status_code=409)
    if not ayar.KAPSO_API_KEY:
        return JSONResponse({"hata": "WhatsApp bağlantısı şu an açılamıyor, lütfen Orkeflow ile iletişime geçin."}, status_code=503)
    an = time.time()
    son = [t for t in _link_istekleri.get(f["id"], []) if an - t < 60]
    if len(son) >= LINK_SINIRI:
        return JSONResponse({"hata": "Çok sık denendi. Bir dakika sonra tekrar deneyin."}, status_code=429)
    _link_istekleri[f["id"]] = son + [an]
    donus = ayar.PANEL_ADRESI or str(request.base_url).rstrip("/")
    try:
        d = kapso.baglanti_linki(ayar.KAPSO_API_KEY, f["ad"], f["id"], donus, musteri_id=f.get("kapso_musteri_id"),
                                 yeniden_numara=_e164(f.get("whatsapp_numara")) if koptu else None)
    except kapso.CiftMusteri as e:
        kok_depo.log("baglanti_linki", {"firma": f["id"], "kim": "musteri"}, None, hata=str(e))
        return JSONResponse({"hata": "Hesabınızda bir kayıt sorunu var. Kurulumu ekibimiz tamamlayacak."}, status_code=409)
    except Exception as e:
        kok_depo.log("baglanti_linki", {"firma": f["id"], "kim": "musteri"}, None, hata=f"{type(e).__name__}: {e}")
        return JSONResponse({"hata": "Bağlantı sayfası açılamadı, lütfen biraz sonra tekrar deneyin."}, status_code=502)
    kok_depo.firma_guncelle(f["id"], kapso_musteri_id=d["musteri_id"])
    kok_depo.log("baglanti_linki", {"firma": f["id"], "kim": (er.kullanici or {}).get("eposta", "")}, {"son": d["son"]})
    return {"url": d["url"]}


@app.post("/panel/whatsapp/kontrol")
async def whatsapp_kontrol(request: Request, er: Erisim = Depends(izin("telegram"))):
    _cok_firma_gerekli()
    f = _er_firmasi(er)
    try:
        ipucu = str((await request.json() or {}).get("phone_number_id") or "")
    except (ValueError, AttributeError):
        ipucu = ""
    sonuc = _numara_esle(f, str(request.base_url).rstrip("/"), (er.kullanici or {}).get("eposta", ""),
                         ipucu=ipucu if re.fullmatch(r"\d{6,25}", ipucu) else None)
    return {**sonuc, **_whatsapp_durumu(kok_depo.firma_al(f["id"]))}


@app.post("/panel/taslak/{taslak_id}/gonder")
def taslak_gonder(taslak_id: int, er: Erisim = Depends(izin("mesaj"))):
    sonuc = er.postaci.taslak_gonder(taslak_id)
    if sonuc.get("durum") == "bulunamadi":
        return JSONResponse({"hata": "Mesaj bulunamadı."}, status_code=404)
    if sonuc.get("durum") in ("gonderiliyor", "iptal"):
        return JSONResponse({"id": taslak_id, "durum": sonuc["durum"], "hata": "Bu mesaj şu an gönderiliyor." if sonuc["durum"] == "gonderiliyor"
                             else "Bu mesaj iptal edilmiş, gönderilemez."}, status_code=409)
    if not sonuc.get("zaten"):
        er.depo.denetim(er.kisi, "mesaj_gonder", "mesaj", taslak_id, {"sonuc": sonuc["durum"]})
    return {**sonuc, "hata": sade_hata(sonuc["hata"])} if sonuc.get("hata") else sonuc


@app.post("/panel/taslak/{taslak_id}/iptal")
def taslak_iptal(taslak_id: int, er: Erisim = Depends(izin("mesaj"))):
    if not er.depo.taslak_iptal(taslak_id):
        t = er.depo.taslak_al(taslak_id)
        if not t:
            return JSONResponse({"hata": "Mesaj bulunamadı."}, status_code=404)
        if t["durum"] != "iptal":
            return JSONResponse({"hata": "Bu mesaj gönderildi ya da şu an gönderiliyor, iptal edilemez.", "durum": t["durum"]}, status_code=409)
        return {"id": taslak_id, "durum": "iptal"}
    er.depo.denetim(er.kisi, "mesaj_iptal", "mesaj", taslak_id)
    return {"id": taslak_id, "durum": "iptal"}


_icmal_gonderimleri: dict[str, float] = {}
_ICMAL_KILIDI = threading.Lock()


@app.post("/panel/icmal")
async def icmal_simdi(request: Request, er: Erisim = Depends(izin("icmal.gonder"))):
    """Gün sonu raporunu GÖNDERİR. Önizleme için /panel/icmal/onizleme kullanılır; o hiçbir şey göndermez."""
    try:
        g = await request.json()
    except ValueError:
        g = {}
    try:
        gun = panel_uclari.gun_oku((g if isinstance(g, dict) else {}).get("gun"), er.asistan._simdi())
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    anahtar = f"{er.depo.firma_id}:{gun}"
    with _ICMAL_KILIDI:   # çift basış aynı raporu iki kez göndermesin
        if time.time() - _icmal_gonderimleri.get(anahtar, 0) < 60:
            return JSONResponse({"hata": "Bu rapor az önce gönderildi. Yeniden göndermek için bir dakika bekleyin."}, status_code=409)
        _icmal_gonderimleri[anahtar] = time.time()
    r = await run_in_threadpool(icmal_kontrol, er.baglam, True, gun)
    if not r:
        _icmal_gonderimleri.pop(anahtar, None)
        return JSONResponse({"hata": "Rapor hazırlanamadı. Kaydettik, ekibimiz inceleyecek."}, status_code=502)
    er.depo.denetim(er.kisi, "icmal_gonder", "rapor", gun, {"sonuc": [x.get("durum") for x in r["sonuc"]]})
    return {**r, "sonuc": [{**x, "hata": sade_hata(x["hata"])} if x.get("hata") else x for x in r["sonuc"]]}


@app.post("/panel/yenile")
def katalog_yenile(er: Erisim = Depends(izin("ayarlar"))):
    v = er.katalog.veri(zorla=True)
    return {"urun": len(v["urunler"]), "bayi": len(v["bayiler"]), "mesaj": len(v["mesajlar"])}


@app.post("/panel/siparis/{siparis_no}/durum")
async def siparis_durum(siparis_no: str, request: Request, er: Erisim = Depends(izin("siparis.ilerlet"))):
    """Onaylanmış siparişin yolculuğu: Hazırlanıyor → Hazır → Yolda → Teslim. Personel onayı bekleyen sipariş buradan geçemez,
    kararı yalnız /karar verir (bayiye haber de oradan gider). İptal sebep ve sipariş yetkisi ister."""
    v = await _govde_ya_bos(request)
    durum, sebep = str(v.get("durum", "")), " ".join(str(v.get("sebep") or "").split())
    # Telegram yavaşsa sunucu beklemesin: gönderim ayrı iş parçacığında
    return await run_in_threadpool(SiparisServisi(er).ilerlet, siparis_no, durum, _surum(v), er.kisi, "siparis.karar" in er.izinler, sebep, rol=er.rol)


def _surum(v: dict) -> int | None:
    try:
        return int(v["surum"])
    except (KeyError, TypeError, ValueError):
        return None


async def _govde_ya_bos(request: Request) -> dict:
    try:
        v = await request.json()
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


@app.post("/panel/siparis/{siparis_no}/duzelt")
async def siparis_duzelt(siparis_no: str, request: Request, er: Erisim = Depends(izin("siparis.karar"))):
    """Personel kontrol bekleyen siparişte miktar düzeltir (0 kalemi çıkarır). Tutarlar ve stok yeniden hesaplanır;
    eski miktar kalemde personel_duzeltti olarak kalır, onay mesajında bayiye gösterilir."""
    v = await _govde_ya_bos(request)
    istenen = {}
    for k in v.get("kalemler") or []:
        try:
            m = yonetim._sayi(k["miktar"])
            if m is None:
                raise ValueError("boş")
            istenen[str(k["kod"])] = m
        except (KeyError, TypeError, ValueError):
            return JSONResponse({"hata": "Miktarlar rakam olmalı."}, status_code=422)
        if not math.isfinite(istenen[str(k["kod"])]):
            return JSONResponse({"hata": "Miktarlar rakam olmalı."}, status_code=422)
    return await run_in_threadpool(SiparisServisi(er).duzelt, siparis_no, istenen, _surum(v), er.kisi, er.rol)


@app.post("/panel/siparis/{siparis_no}/karar")
async def siparis_karar(siparis_no: str, request: Request, er: Erisim = Depends(izin("siparis.karar"))):
    """Personel kontrolü: kontrol bekleyen siparişi onaylar (hazırlanıyor) ya da sebeple reddeder (iptal, stok geri).
    Sonuç bayiye WhatsApp'tan doğrudan gider."""
    v = await _govde_ya_bos(request)
    karar, sebep = str(v.get("karar", "")), " ".join(str(v.get("sebep", "")).split())
    if karar not in ("onay", "ret"):
        return JSONResponse({"hata": "Geçersiz karar."}, status_code=422)
    if karar == "ret" and not 3 <= len(sebep) <= 300:
        return JSONResponse({"hata": "Ret sebebini yazın (en az 3 karakter)."}, status_code=422)
    sonuc, hata, kod = await run_in_threadpool(_karar_ver, er.depo, er.katalog, er.postaci, siparis_no, karar, sebep, er.rol, er.kisi, _surum(v))
    if hata:
        return JSONResponse({"hata": hata}, status_code=kod)
    return sonuc


@dataclass
class _Parcalar:
    depo: Depo
    katalog: object
    postaci: object


def _karar_ver(depo, katalog, postaci, siparis_no: str, karar: str, sebep: str, kim: str, kisi: Kisi | None = None,
               surum: int | None = None) -> tuple[dict | None, str | None, int]:
    """Personel kararı (panelden ya da Telegram bildirimindeki düğmeden): (sonuç, hata, http kodu)."""
    try:
        return SiparisServisi(_Parcalar(depo, katalog, postaci)).karar(siparis_no, karar, sebep, kisi or Kisi("Telegram (rapor kişisi)", "telegram"), surum, kim), None, 200
    except IslemHatasi as e:
        return None, e.metin, e.kod


# ------------------------------------------------------------- yönetim
def _xlsx(veri: bytes, ad: str) -> Response:
    return Response(veri, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{ad}"', "Cache-Control": "no-store"})


def _dogrulama_cevabi(e: DogrulamaHatasi) -> JSONResponse:
    return JSONResponse({"hatalar": e.hatalar}, status_code=422)


async def _excel_govdesi(request: Request) -> bytes:
    """Yüklenen Excel'i parça parça okur; sınırı aşınca belleğe almayı keser."""
    if int(request.headers.get("content-length") or 0) > yonetim.EXCEL_SINIRI:
        raise DogrulamaHatasi({"dosya": "Dosya 5 MB'tan büyük olamaz."})
    parcalar, toplam = [], 0
    async for p in request.stream():
        toplam += len(p)
        if toplam > yonetim.EXCEL_SINIRI:
            raise DogrulamaHatasi({"dosya": "Dosya 5 MB'tan büyük olamaz."})
        parcalar.append(p)
    return b"".join(parcalar)


async def _govde(request: Request) -> dict:
    try:
        v = await request.json()
    except ValueError:
        v = None
    if not isinstance(v, dict):
        raise DogrulamaHatasi({"genel": "Form okunamadı."})
    return v


def _siparis_filtresi(request: Request) -> dict:
    q = request.query_params
    f = {a: q.get(a, "")[:80] for a in ("ara", "no", "bayi", "telefon", "bas", "bit", "durum", "bayi_id")}
    return f | {a: q.get(a) in ("1", "evet", "true") for a in ("olagan", "fiyat_eksik", "stok_sorunu", "kontrol", "gecerli", "talep")}


@app.get("/panel/siparisler")
def siparis_ara(request: Request, sayfa: int = 1, boyut: int = sorgular.SAYFA_BOYU, sirala: str = "tarih", artan: bool = False,
                er: Erisim = Depends(izin("siparis.gor"))):
    v = sorgular.siparis_listesi(er.depo, _siparis_filtresi(request), sayfa, boyut, sirala, artan)
    return {**v, "toplam": v["tutar"], "durumlar": yonetim.SIPARIS_DURUMLARI}


@app.get("/panel/siparisler.xlsx")
def siparis_excel(request: Request, er: Erisim = Depends(izin("siparis.gor"))):
    kosul, p = sorgular.siparis_kosulu(er.depo._f(), _siparis_filtresi(request))
    liste = [sorgular.siparis_satiri(r) for r in er.depo._calistir(
        f"SELECT s.* FROM siparisler s WHERE {kosul} ORDER BY s.tarih DESC LIMIT 20000", tuple(p), getir="hepsi")]
    return _xlsx(yonetim.siparisler_excel(liste), yonetim.dosya_adi("siparisler"))


@app.get("/panel/urunler")
def urun_listesi(sayfa: int = 1, boyut: int = sorgular.SAYFA_BOYU, ara: str = "", grup: str = "", durum: str = "", sirala: str = "ad",
                 artan: bool = True, er: Erisim = Depends(izin("urun.gor"))):
    return {**sorgular.urun_listesi(er.depo, {"ara": ara, "grup": grup, "durum": durum}, sayfa, boyut, sirala, artan),
            "sayimlar": sorgular.urun_sayimlari(er.depo), "gruplar": sorgular.urun_gruplari(er.depo), "birimler": yonetim.BIRIMLER}


@app.post("/panel/urunler")
async def urun_kaydet(request: Request, er: Erisim = Depends(izin("urun.duzenle"))):
    """Ekleme ve düzenleme. Düzenlemede 'eski_kod' gelirse kod değiştirilemez (siparişlerle bağı korunur)."""
    try:
        g = await _govde(request)
        u = yonetim.urun_dogrula(g)
        eski_kod = str(g.get("eski_kod") or "").strip().upper()
        if eski_kod and eski_kod != u["kod"]:
            raise DogrulamaHatasi({"kod": "Kayıtlı ürünün kodu değiştirilemez."})
        if not eski_kod and er.depo.urun_al(u["kod"]):
            raise DogrulamaHatasi({"kod": f"{u['kod']} kodlu bir ürün zaten var."})
        if u["alternatif_kod"] and not er.depo.urun_al(u["alternatif_kod"]):
            raise DogrulamaHatasi({"alternatif_kod": f"{u['alternatif_kod']} kodlu ürün yok."})
        _fiyat_yetkisi(er, g, u, er.depo.urun_al(u["kod"]))
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    # form açıkken sipariş stoktan düşmüş olabilir: dokunulmayan alan güncel haliyle kalır, dokunulan alan bu arada
    # değiştiyse kayıt durur
    beklenen = {}
    for a in ("stok", "fiyat"):
        if eski_kod and a in u and "onceki_" + a in g:
            if _ayni_sayi(g["onceki_" + a], u[a]):
                u.pop(a)
            else:
                beklenen[a] = _sayi_ya_da_bos(g["onceki_" + a])
    try:
        with er.depo.islem():
            yeni = er.depo.urun_kaydet(u, er.kisi, beklenen=beklenen)
            er.depo.denetim(er.kisi, "urun_ekle" if yeni else "urun_duzenle", "urun", u["kod"], {a: u[a] for a in ("ad", "fiyat", "stok", "aktif") if a in u})
    except DegerDegisti as e:
        return _deger_degisti(er, u["kod"], e)
    er.katalog.yenile()
    er.depo.log("urun_kaydet", {"rol": er.rol, "kod": u["kod"]}, "eklendi" if yeni else "guncellendi")
    return er.depo.urun_al(u["kod"])


def _sayi_ya_da_bos(a) -> float | None:
    try:
        return yonetim._sayi(a)
    except ValueError:
        return None


def _deger_degisti(er: Erisim, kod: str, e: DegerDegisti) -> JSONResponse:
    u = er.depo.urun_al(kod)
    return JSONResponse({"hata": f"{u['ad']}: {'stok' if e.alan == 'stok' else 'fiyat'} siz yazarken değişti (şimdi "
                                 f"{'boş' if e.simdi is None else para(e.simdi)}). Kontrol edip yeniden kaydedin.", "urun": u}, status_code=409)


def _ayni_sayi(a, b) -> bool:
    try:
        return yonetim._sayi(a) == b
    except ValueError:
        return False


def _fiyat_yetkisi(er: Erisim, g: dict, u: dict, mevcut: dict | None) -> None:
    """Fiyat yetkisi olmayan personel (depo) kayıtlı fiyatı değiştiremez, yeni ürüne fiyat yazamaz. Aynı fiyatı geri
    göndermek (form ya da indirilen Excel) serbesttir; fiyat hiç yazılmaz, kayıtlı hali korunur."""
    if "urun.fiyat" in er.izinler or "fiyat" not in u:
        return
    if "fiyat" in g and u["fiyat"] != (mevcut or {}).get("fiyat"):
        raise DogrulamaHatasi({"fiyat": f"{u['kod']}: satış fiyatını değiştirme yetkiniz yok. Fiyatı firma yöneticisi değiştirir."})
    u.pop("fiyat")


@app.post("/panel/urunler/{kod}/hizli")
async def urun_hizli(kod: str, request: Request, er: Erisim = Depends(izin("urun.duzenle"))):
    """Listede fiyat ya da stoğu tek alan olarak değiştirir."""
    u = er.depo.urun_al(kod)
    if not u:
        return JSONResponse({"hata": "Ürün bulunamadı."}, status_code=404)
    try:
        g = await _govde(request)
        alan = g.get("alan")
        if alan not in ("fiyat", "stok", "kritik_stok", "aktif"):
            raise DogrulamaHatasi({"alan": "Geçersiz alan."})
        if alan == "fiyat" and "urun.fiyat" not in er.izinler:
            return JSONResponse({"hata": "Satış fiyatını değiştirme yetkiniz yok."}, status_code=403)
        yeni = yonetim.urun_dogrula({**u, alan: g.get("deger")})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    try:
        er.depo.urun_alani_yaz(kod, alan, yeni[alan], er.kisi,
                               {alan: _sayi_ya_da_bos(g["onceki"])} if alan in ("fiyat", "stok") and "onceki" in g else None)
    except DegerDegisti as e:
        return _deger_degisti(er, kod, e)
    er.katalog.yenile()
    er.depo.log("urun_hizli", {"rol": er.rol, "kod": kod, "alan": alan}, {"eski": u[alan], "yeni": yeni[alan]})
    return er.depo.urun_al(kod)


@app.get("/panel/urunler.xlsx")
def urun_excel(er: Erisim = Depends(izin("urun.gor"))):
    return _xlsx(yonetim.urunler_excel(er.depo.urunler()), yonetim.dosya_adi("urunler"))


def _toplu_kaydet(er: Erisim, satirlar: list[dict], yaz, islem: str, tur: str) -> int:
    """Excel satırları tek işlemde yazılır: ya hepsi kaydolur ya hiçbiri. Yeni eklenen sayısını döner."""
    with er.depo.islem():
        eklenen = yaz(satirlar)
        er.depo.denetim(er.kisi, islem, tur, None, {"eklenen": eklenen, "guncellenen": len(satirlar) - eklenen})
    return eklenen


@app.post("/panel/urunler/yukle")
async def urun_excel_yukle(request: Request, er: Erisim = Depends(izin("urun.duzenle"))):
    try:
        # okuma ayrı iş parçacığında: büyük dosya diğer firmaların isteklerini ve webhook'ları bekletmesin
        mevcut = {u["kod"]: u for u in er.depo.urunler()}
        urunler = await run_in_threadpool(yonetim.excel_urunleri_oku, await _excel_govdesi(request), set(mevcut))
        hatalar = {}
        for u in urunler:
            try:
                _fiyat_yetkisi(er, u, u, mevcut.get(u["kod"]))
            except DogrulamaHatasi as e:
                hatalar[f"Kod {u['kod']}"] = e.hatalar["fiyat"]
        if hatalar:
            raise DogrulamaHatasi(hatalar)
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    eklenen = await run_in_threadpool(_toplu_kaydet, er, urunler, lambda l: er.depo.urunler_toplu(l, er.kisi), "urun_excel", "urun")
    er.katalog.yenile()
    er.depo.log("urun_excel", {"rol": er.rol}, {"eklenen": eklenen, "guncellenen": len(urunler) - eklenen})
    return {"eklenen": eklenen, "guncellenen": len(urunler) - eklenen}


@app.get("/panel/bayiler")
def bayi_listesi(sayfa: int = 1, boyut: int = sorgular.SAYFA_BOYU, ara: str = "", durum: str = "", telegram: str = "", sirala: str = "ad",
                 artan: bool = True, er: Erisim = Depends(izin("bayi.gor"))):
    ay_basi, gor = er.asistan._simdi().strftime("%Y-%m-01"), "siparis.gor" in er.izinler
    v = sorgular.bayi_listesi(er.depo, {"ara": ara, "durum": durum, "telegram": telegram}, ay_basi, sayfa, boyut,
                              sirala if gor else "ad", artan)
    if not gor:   # sipariş bölümünü göremeyen, bayinin sipariş tutarını da göremez
        v["bayiler"] = [sorgular.siparissiz(b) for b in v["bayiler"]]
    return {**v,
            "sayimlar": sorgular.bayi_sayimlari(er.depo)}


@app.post("/panel/bayiler")
async def bayi_kaydet(request: Request, er: Erisim = Depends(izin("bayi.duzenle"))):
    try:
        g = await _govde(request)
        b = yonetim.bayi_dogrula(g)
        eski = telefon_normalize(str(g.get("eski_telefon") or ""))
        mevcut = {x["telefon"] for x in er.depo.bayiler()}
        if b["telefon"] in mevcut and b["telefon"] != eski:
            raise DogrulamaHatasi({"telefon": "Bu telefonla kayıtlı bir bayi zaten var."})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    with er.depo.islem():
        if eski and eski != b["telefon"] and eski in mevcut:
            er.depo.bayi_telefon_degistir(eski, b["telefon"])   # sipariş geçmişi bayi kimliğinde durur, kopmaz
        yeni = er.depo.bayi_kaydet(b)
        er.depo.denetim(er.kisi, "bayi_ekle" if yeni else "bayi_duzenle", "bayi", b["telefon"], {k: b[k] for k in ("bayi_adi", "iskonto_orani", "aktif")})
    er.katalog.yenile()
    er.depo.log("bayi_kaydet", {"rol": er.rol, "telefon": b["telefon"]}, "eklendi" if yeni else "guncellendi")
    return b


@app.get("/panel/bayiler.xlsx")
def bayi_excel(er: Erisim = Depends(izin("bayi.gor"))):
    return _xlsx(yonetim.bayiler_excel(er.depo.bayiler()), yonetim.dosya_adi("bayiler"))


@app.post("/panel/bayiler/yukle")
async def bayi_excel_yukle(request: Request, er: Erisim = Depends(izin("bayi.duzenle"))):
    try:
        bayiler = await run_in_threadpool(yonetim.excel_bayileri_oku, await _excel_govdesi(request))
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    eklenen = await run_in_threadpool(_toplu_kaydet, er, bayiler, er.depo.bayiler_toplu, "bayi_excel", "bayi")
    er.katalog.yenile()
    er.depo.log("bayi_excel", {"rol": er.rol}, {"eklenen": eklenen, "guncellenen": len(bayiler) - eklenen})
    return {"eklenen": eklenen, "guncellenen": len(bayiler) - eklenen}


# ------------------------------------------------------------------ hata bildirimi (firma → Orkeflow)
def _an_yazi(an: datetime) -> str:
    return an.replace(tzinfo=None).isoformat(timespec="seconds")


def _hata_haberi_gonder(firma_id: str | None = None, bildirim_id: int | None = None) -> None:
    """Arka planda: teknisyen bildirimi inceler (anlar, onarır, gerekirse kapatır), sonra Telegram haberi gider
    (sessiz saatteyse teknisyenin sonraki turu yollar)."""
    if firma_id and bildirim_id:
        try:
            teknisyen.bildirimi_incele(baglamlar.al(firma_id), bildirim_id)
        except Exception as e:
            hata_kaydet(kok_depo, exc=e, nerede="teknisyen")
    try:
        teknisyen.hata_haberleri()
    except Exception as e:
        hata_kaydet(kok_depo, exc=e, nerede="teknisyen")


@app.post("/panel/hata-bildir")
async def hata_bildir(request: Request, arka: BackgroundTasks, er: Erisim = Depends(izin("destek"))):
    an_dt = er.asistan._simdi()
    an = _an_yazi(an_dt)
    try:
        g = await _govde(request)
        bayiler = er.depo.bayiler()
        temiz = hata_bildirimi.dogrula(g, {b["telefon"] for b in bayiler}, an_dt)
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    ayni = er.depo.hata_bildirimi_ayni(temiz["aciklama"], _an_yazi(an_dt - timedelta(minutes=hata_bildirimi.MUKERRER_DAKIKA)))
    if ayni:   # çift basış: ikinci kayıt açılmaz
        return {"bildirim": hata_bildirimi.firmaya_gorunen(ayni), "mukerrer": True}
    if er.depo.hata_bildirimi_sayisi(an[:10]) >= hata_bildirimi.GUNLUK_SINIR:
        return JSONResponse({"hatalar": {"genel": f"Bugün en fazla {hata_bildirimi.GUNLUK_SINIR} bildirim gönderilebilir. "
                                                  "Acil bir durumsa Orkeflow'u arayın."}}, status_code=429)
    f = _er_firmasi(er) if COK else {}
    kanal = (f.get("kanal") or "telegram") if COK else "whatsapp"
    bot = _telegram_durumu(f) if COK and kanal == "telegram" else None
    baglam = await run_in_threadpool(hata_bildirimi.baglam_topla, er.depo, bayiler, bot, kanal, temiz["bayi"], an)
    r = er.depo.hata_bildirimi_ekle((er.kullanici or {}).get("eposta") or er.rol, temiz["konu"], temiz["bayi"],
                                    temiz["aciklama"], temiz["olay_zamani"], baglam, an)
    er.depo.log("hata_bildirimi", {"id": r["id"], "konu": r["konu"], "rol": er.rol}, "alındı")
    if not ayar.DEMO_MODU:
        arka.add_task(_hata_haberi_gonder, er.depo.firma_id, r["id"])
    return {"bildirim": hata_bildirimi.firmaya_gorunen(r), "mukerrer": False}


@app.get("/panel/hata-bildirimleri")
def hata_bildirimleri_firma(er: Erisim = Depends(izin("destek"))):
    liste = [hata_bildirimi.firmaya_gorunen(r) for r in er.depo.hata_bildirimleri(limit=500)]
    return {"bildirimler": liste, "konular": hata_bildirimi.KONULAR, "okunmamis": sum(1 for r in liste if r["yeni_cevap"]),
            "sinirlar": {"en_az": hata_bildirimi.EN_AZ, "en_cok": hata_bildirimi.EN_COK}}


@app.post("/panel/hata-bildirimleri/okundu")
def hata_cevaplari_okundu(er: Erisim = Depends(izin("ayarlar"))):   # okundu işareti firmaya aittir: yöneticinin rozeti başkasınca silinmesin
    return {"okundu": er.depo.hata_cevaplari_okundu()}


@app.get("/panel/mesajlar")
def mesaj_listesi(er: Erisim = Depends(izin("ayarlar"))):
    metinler, varsayilan = er.katalog.veri()["mesajlar"], varsayilan_mesajlar()
    return {"mesajlar": [{"anahtar": k, "baslik": bas, "degiskenler": deg, "metin": metinler.get(k, ""),
                          "varsayilan": varsayilan.get(k, ""), "degisti": metinler.get(k, "") != varsayilan.get(k, "")}
                         for k, (bas, deg) in yonetim.MESAJ_ACIKLAMALARI.items()]}


@app.post("/panel/mesajlar/{anahtar}")
async def mesaj_kaydet(anahtar: str, request: Request, er: Erisim = Depends(izin("ayarlar"))):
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
        if re.search(r"[{}]", re.sub(r"\{\w+\}", "", metin)):  # iç içe ya da yarım süslü parantez
            raise DogrulamaHatasi({"metin": "Süslü parantez yalnız {alan} biçiminde kullanılabilir."})
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    er.depo.mesaj_kaydet(anahtar, metin)
    er.depo.denetim(er.kisi, "sablon_kaydet", "ayar", anahtar)
    er.katalog.yenile()
    er.depo.log("mesaj_kaydet", {"rol": er.rol, "anahtar": anahtar}, None)
    return {"anahtar": anahtar, "metin": metin}


@app.post("/panel/gonderim-modu")
async def gonderim_modu(request: Request, er: Erisim = Depends(yonetici_yetki)):
    g = await request.json()
    mod = "otomatik" if g.get("mod") == "otomatik" else "onay"
    er.katalog.ayarlari_kaydet({"gonderim_modu": mod})
    er.depo.log("gonderim_modu", {"rol": er.rol}, mod)
    return {"gonderim_modu": mod}


# ------------------------------------------------- Orkeflow yönetimi (çok firma)
def _tr_simdi() -> datetime:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(ayar.SAAT_DILIMI)).replace(tzinfo=None)


def _bitis_ani(bitis) -> datetime | None:
    """Bitiş anı. Saatli değer olduğu gibi; yalnız tarih ise o günün sonu (eski kayıtlar ve ücretli üyelik)."""
    b = str(bitis or "")
    try:
        return datetime.fromisoformat(b) if len(b) > 10 else datetime.combine(date.fromisoformat(b) + timedelta(days=1), datetime.min.time())
    except ValueError:
        return None


def _abonelik(f: dict) -> dict:
    """Firmanın planı ve süresi. Süre her okumada kayıttaki bitiş anından hesaplanır; sayfa yenilemesi ya da sunucunun
    yeniden başlaması etkilemez. Planlar: baslamadi (deneme başlatılmadı: panel açık, asistan cevap vermez), deneme,
    aktif (ücretli, bitiş tarihli), suresiz. aktif: asistan çalışır; yazilir: müşteri panelde değişiklik yapabilir.
    Plan yoksa (eski firma) ya da tarih okunamıyorsa firma kesilmez."""
    plan = f.get("plan") or "suresiz"
    if f.get("id") == TEST_FIRMASI:
        plan = "suresiz"
    bitis = f.get("deneme_bitis") if plan == "deneme" else f.get("abonelik_bitis") if plan == "aktif" else None
    kalan_gun = kalan_saat = None
    an = _bitis_ani(bitis) if bitis else None
    if an:
        sn = (an - _tr_simdi()).total_seconds()
        kalan_gun = int(sn // 86400)
        kalan_saat = int(sn % 86400 // 3600) if sn > 0 else 0
    durduruldu = (f.get("hizmet_durumu") or "aktif") != "aktif"   # Orkeflow Manager'dan
    aktif = plan != "baslamadi" and (kalan_gun is None or kalan_gun >= 0) and not durduruldu
    return {"plan": plan, "baslangic": f.get("deneme_baslangic") if plan == "deneme" else None,
            "bitis": str(bitis) if bitis else None, "kalan_gun": kalan_gun, "kalan_saat": kalan_saat,
            "aktif": aktif, "yazilir": aktif or (plan == "baslamadi" and not durduruldu), "durduruldu": durduruldu,
            "deneme_kullanildi": bool(f.get("deneme_baslangic")) or plan == "deneme"}


def _whatsapp_durumu(f: dict) -> dict:
    bagli = bool(f.get("kapso_numara_id"))
    return {"bagli": bagli, "numara": f.get("whatsapp_numara") or None,
            "baglanti": ("koptu" if f.get("baglanti_durumu") == "koptu" else "bagli") if bagli else None,
            "tur": f.get("baglanti_turu") if bagli else None, "waba": f.get("kapso_waba_id") if bagli else None,
            "tarih": (str(f.get("baglanti_tarihi") or "")[:10] or None) if bagli else None,
            "test_firmasi": f.get("id") == TEST_FIRMASI, "link_uretildi": bool(f.get("kapso_musteri_id")),
            "kapso_hazir": bool(ayar.KAPSO_API_KEY)}


def _telegram_durumu(f: dict) -> dict:
    bot = f.get("telegram_bot_adi")
    bagli = bool(bot and f.get("telegram_bot_gizli"))
    v = {"bagli": bagli, "bot": bot if bagli else None, "link": f"https://t.me/{bot}" if bagli else None}
    if bagli:
        try:
            d = kok_depo.firma(f["id"])
            tel = d.telegram_telefonlari()
            bayiler = [x["telefon"] for x in d.bayiler() if x["aktif"]]
            rapor = telefon_normalize(d.ayarlar().get("toptanci_telefon", "") or "")
            v.update(bagli_bayi=sum(1 for t in bayiler if t in tel), bayi=len(bayiler), rapor_bagli=bool(rapor) and rapor in tel)
        except Exception as e:  # sayım bozulsa da durum görünsün
            hata_kaydet(kok_depo, exc=e, nerede="sunucu")
            v["hata"] = "Bayi sayıları şu an okunamadı."
    return v


def _e164(numara: str | None) -> str | None:
    rakam = re.sub(r"\D", "", numara or "")
    return f"+{rakam}" if len(rakam) >= 8 else None


def _baglanti_alanlari(n: dict) -> dict:
    o = kapso.numara_ozeti(n)
    return {"kapso_waba_id": o["waba"], "baglanti_turu": o["tur"], "baglanti_durumu": "bagli",
            "baglanti_tarihi": _tr_simdi().isoformat(timespec="seconds")}


def _bilgi_tamamla(f: dict, ipucu: str | None) -> None:
    """Bağlı firmada eksik WABA kimliği/türü Kapso'dan tamamlanır. Kopmuş bağlantı, dönüş adresindeki numara firmanınkiyle
    aynıysa ve Kapso'da o firmanın müşterisine (ya da hiçbir müşteriye) aitse yeniden 'bagli' sayılır. Hata yutulur."""
    eksik = not f.get("kapso_waba_id") or not f.get("baglanti_turu")
    yeniden = f.get("baglanti_durumu") == "koptu" and ipucu == f["kapso_numara_id"]
    if not (eksik or yeniden) or not ayar.KAPSO_API_KEY or f.get("kanal") != "whatsapp":  # Telegram firmasında WhatsApp kenarda
        return
    try:
        n = kapso.numara_bul(ayar.KAPSO_API_KEY, f["kapso_numara_id"])
    except Exception as e:
        kok_depo.log("numara_bilgisi", {"firma": f["id"]}, None, hata=f"{type(e).__name__}: {e}")
        return
    sahip = kapso.numara_musterisi(n) if n else None
    if not n or (sahip and sahip != f.get("kapso_musteri_id")):
        return
    o, alanlar = kapso.numara_ozeti(n), {}
    if eksik:
        alanlar.update(kapso_waba_id=f.get("kapso_waba_id") or o["waba"], baglanti_turu=f.get("baglanti_turu") or o["tur"])
    if yeniden:
        alanlar["baglanti_durumu"] = "bagli"
    if alanlar:
        kok_depo.firma_guncelle(f["id"], **alanlar)


def _er_firmasi(er: Erisim) -> dict:
    return kok_depo.firma_al(er.depo.firma_id) or {"id": er.depo.firma_id}


def _numara_esle(f: dict, taban_adres: str, kim: str, ipucu: str | None = None) -> dict:
    """Müşterinin Kapso kaydına bağlı numarayı firmaya bağlar. Tam bir numara varsa ve başka firmaya ait değilse:
    önce numaraya mesaj webhook'u kurulur, sonra numara, WABA kimliği ve bağlantı türü firmaya yazılır. Belirsizse
    hiçbir şey yazılmaz. ipucu (dönüş adresi ya da Kapso olayındaki numara) yalnız müşterinin kendi numaraları
    arasından seçim yapar; tek başına hiçbir şey yazdırmaz. Tekrar çağırmak güvenlidir."""
    if f.get("kapso_numara_id"):
        _bilgi_tamamla(f, ipucu)
        g = kok_depo.firma_al(f["id"]) or f
        return {"durum": "bagli", "numara": g.get("whatsapp_numara")}
    if not f.get("kapso_musteri_id"):
        return {"durum": "link_yok"}
    try:
        uygun = kapso.musteri_numaralari(ayar.KAPSO_API_KEY, f["kapso_musteri_id"])
    except Exception as e:
        kok_depo.log("numara_esle", {"firma": f["id"], "kim": kim}, None, hata=f"{type(e).__name__}: {e}")
        return {"durum": "kapso_hatasi"}
    if not uygun:
        return {"durum": "bekliyor"}
    if len(uygun) > 1 and ipucu:
        uygun = [n for n in uygun if str(n.get("phone_number_id") or "") == ipucu] or uygun
    if len(uygun) > 1:
        kok_depo.log("numara_esle", {"firma": f["id"], "kim": kim}, None, hata=f"müşteri kaydında {len(uygun)} numara var, yönetici seçmeli")
        return {"durum": "coklu"}
    n = uygun[0]
    pid, numara = str(n.get("phone_number_id") or ""), n.get("display_phone_number") or n.get("phone_number") or ""
    sahibi = kok_depo.firma_numaradan(pid) if pid else None
    if not pid or (sahibi and sahibi["id"] != f["id"]):
        kok_depo.log("numara_esle", {"firma": f["id"], "kim": kim, "numara_id": pid}, None, hata="numara başka bir firmaya bağlı")
        return {"durum": "baska_firmada"}
    try:
        w = kapso.webhook_kur(ayar.KAPSO_API_KEY, pid, f"{_mesaj_tabani() or taban_adres}/webhook/kapso", ayar.KAPSO_WEBHOOK_SECRET)
    except Exception as e:
        kok_depo.log("numara_esle", {"firma": f["id"], "kim": kim, "numara_id": pid}, None, hata=f"webhook kurulamadı: {type(e).__name__}: {e}")
        return {"durum": "webhook_hatasi"}
    alanlar = _baglanti_alanlari(n)
    kok_depo.firma_guncelle(f["id"], kapso_numara_id=pid, whatsapp_numara=numara or None, kanal="whatsapp", **alanlar)
    baglamlar.unut(f["id"])
    kok_depo.log("numara_esle", {"firma": f["id"], "kim": kim},
                 {"numara_id": pid, "waba": alanlar["kapso_waba_id"], "tur": alanlar["baglanti_turu"], "webhook": w})
    return {"durum": "baglandi", "numara": numara}


def _firma_ozeti(f: dict) -> dict:
    v = {a: f[a] for a in ("id", "ad", "durum", "kapso_numara_id", "olusturuldu")}
    v["abonelik"] = _abonelik(f)
    v["manager"] = {"bagli": bool(f.get("manager_anahtari")), "lisans": f.get("lisans_kaynagi") == "manager",
                    "hizmet": f.get("hizmet_durumu") or "aktif", "giris_bilgisi": f.get("giris_bilgisi")}
    v["paneller"] = {"yazili": bool(f["yazili_acik"]), "sesli_firma_id": f["sesli_firma_id"]}
    v["kanal"] = f.get("kanal") or "telegram"
    v["whatsapp"] = _whatsapp_durumu(f)
    v["telegram"] = _telegram_durumu(f)
    try:
        d = kok_depo.firma(f["id"])
        bugun = _tr_simdi().strftime("%Y-%m-%d")
        v["bugun_siparis"] = raporlar.Raporlar(d).toplam(bugun, bugun)["adet"]
        v["bayi_sayisi"] = len(d.bayiler())
        v["aktif_bayi"] = sorgular.bayi_sayimlari(d)["aktif"]
        v["urun_sayisi"] = len(d.urunler())
    except Exception as e:  # tek firmanın sorunu listeyi bozmasın
        v["hata"] = type(e).__name__
    v["baglanti"] = teknisyen.baglanti(f)
    v["kullanicilar"] = [{**{a: k[a] for a in ("id", "eposta", "ad", "aktif", "sifre_degismeli", "son_giris", "rol")},
                          "rol_adi": yetki.rol_adi(k["rol"]), "bolumler": yetki.bolumleri_oku(k.get("izinler"))}
                         for k in kok_depo.kullanicilar(firma_id=f["id"])]
    return v


def _gecici_sifre_ver(kul_id: int | None, firma: dict, eposta: str, ad: str, yeni_hesap: bool, rol: str = "firma",
                      izinler: str | None = None, yapan: str | None = None) -> dict:
    """Geçici şifre üretir, yazar, e-postayla gönderir. E-posta gitmezse şifre yalnız bu cevapta (bir kez) döner.
    yapan: yönetim ekranındaki yönetici (işlem kaydına yazılır)."""
    sifre = kimlik.gecici_sifre()
    bitis = (_tr_simdi() + timedelta(days=kimlik.GECICI_SIFRE_GUN)).isoformat(timespec="seconds")
    if kul_id is None:
        kul_id = kok_depo.kullanici_ekle(firma["id"], eposta, kimlik.sifre_ozeti(sifre), rol, ad=ad, gecici_bitis=bitis, izinler=izinler)
    else:
        kok_depo.kullanici_sifre_yaz(kul_id, kimlik.sifre_ozeti(sifre), sifre_degismeli=True, gecici_bitis=bitis)
    sonuc = {"kullanici_id": kul_id, "eposta": eposta, "eposta_gonderildi": False}
    if postane.hazir:
        adres = ayar.PANEL_ADRESI or ""
        konu, metin = giris_bilgisi_metni(ad, firma["ad"], eposta, sifre, adres, kimlik.GECICI_SIFRE_GUN, yeni_hesap)
        try:
            postane.gonder(eposta, konu, metin)
            sonuc["eposta_gonderildi"] = True
        except Exception as e:
            kok_depo.log("gecici_sifre_epostasi", {"kullanici": kul_id}, None, hata=f"{type(e).__name__}: {e}")
            sonuc["eposta_hatasi"] = "E-posta gönderilemedi."
    if not sonuc["eposta_gonderildi"]:
        sonuc["gecici_sifre"] = sifre  # yalnız bu cevapta görünür, hiçbir yere yazılmaz
    kok_depo.log("gecici_sifre", {"kullanici": kul_id, "firma": firma["id"], **({"yonetici": yapan} if yapan else {})},
                 "eposta" if sonuc["eposta_gonderildi"] else "ekranda gösterildi")
    return sonuc


def _yeni_kullanici_dogrula(g: dict) -> tuple[str, str]:
    eposta = kimlik.eposta_temizle(g.get("eposta", ""))
    ad = " ".join(str(g.get("yetkili_adi") or g.get("ad") or "").split())[:80]
    hatalar = {}
    if not kimlik.eposta_gecerli(eposta):
        hatalar["eposta"] = "Geçerli bir e-posta adresi yazın."
    elif kok_depo.kullanici_eposta(eposta):
        hatalar["eposta"] = "Bu e-posta ile kayıtlı bir kullanıcı zaten var."
    if hatalar:
        raise DogrulamaHatasi(hatalar)
    return eposta, ad


def _firma_bul(firma_id: str) -> dict:
    f = kok_depo.firma_al(firma_id)
    if not f:
        raise HTTPException(404, "Firma bulunamadı.")
    return f


@app.get("/yonetim", response_class=HTMLResponse)
@app.get("/admin", response_class=HTMLResponse)
def yonetim_sayfasi(kul: dict = Depends(orkeflow_yetki)):
    return _sekmeli_sayfa(YONETIM_HTML, anahtar=_sekme_anahtari(kul, "yonetim"))


@app.get("/yonetim/firmalar")
def yonetim_firmalar(kul: dict = Depends(orkeflow_yetki)):
    return {"firmalar": [_firma_ozeti(f) for f in kok_depo.firmalar()], "eposta_hazir": postane.hazir,
            "kapso_hazir": bool(ayar.KAPSO_API_KEY), "yonetici": kul["eposta"], "hatalar": kok_depo.son_hatalar(10)}


@app.get("/yonetim/teknisyen")
def yonetim_teknisyen(kul: dict = Depends(orkeflow_yetki)):
    return teknisyen.ozet()


_ACIK_DURUMLAR = ("yeni", "inceleniyor")


def _yonetim_bildirimi(f: dict, r: dict) -> dict:
    return {**r, "firma_id": f["id"], "firma": f["ad"], "konu_adi": hata_bildirimi.KONULAR.get(r["konu"], r["konu"]),
            "durum_adi": hata_bildirimi.DURUMLAR.get(r["durum"], r["durum"])}


@app.get("/yonetim/hata-bildirimleri")
def yonetim_hata_bildirimleri(durum: str = "", firma: str = "", kul: dict = Depends(orkeflow_yetki)):
    """Bütün firmaların hata bildirimleri: önce açıklar (en eski üstte), sonra kapananlar (en yeni üstte)."""
    acik, kapali, sayim = [], [], {d: 0 for d in hata_bildirimi.DURUMLAR}
    for f in kok_depo.firmalar():
        if firma and f["id"] != firma:
            continue
        try:
            rows = kok_depo.firma(f["id"]).hata_bildirimleri(limit=200)
        except Exception as e:   # tek firmanın sorunu listeyi bozmasın
            hata_kaydet(kok_depo, exc=e, nerede="sunucu")
            continue
        for r in rows:
            sayim[r["durum"]] = sayim.get(r["durum"], 0) + 1
            if durum and r["durum"] != durum:
                continue
            (acik if r["durum"] in _ACIK_DURUMLAR else kapali).append(_yonetim_bildirimi(f, r))
    acik.sort(key=lambda x: (x["durum"] != "yeni", x["olusturma"]))
    kapali.sort(key=lambda x: x["guncelleme"], reverse=True)
    return {"bildirimler": acik + kapali, "sayim": sayim, "konular": hata_bildirimi.KONULAR,
            "durumlar": hata_bildirimi.DURUMLAR, "gecisler": {k: sorted(v) for k, v in hata_bildirimi.GECISLER.items()}}


@app.post("/yonetim/hata-bildirimleri/{firma_id}/{bildirim_id}")
async def yonetim_hata_bildirimi_isle(firma_id: str, bildirim_id: int, request: Request, kul: dict = Depends(orkeflow_yetki)):
    f = _firma_bul(firma_id)
    d = kok_depo.firma(f["id"])
    eski = d.hata_bildirimi_al(bildirim_id)
    if not eski:
        raise HTTPException(404, "Bildirim bulunamadı.")
    try:
        alanlar = hata_bildirimi.gecis_dogrula(eski, await _govde(request))
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    if not alanlar:
        return {"bildirim": _yonetim_bildirimi(f, eski)}
    an = _an_yazi(_tr_simdi())
    if "durum" in alanlar:
        alanlar["cozum_tarihi"] = an if alanlar["durum"] in ("cozuldu", "reddedildi") else None
    r = d.hata_bildirimi_guncelle(bildirim_id, an, **alanlar)
    d.log("hata_bildirimi_islem", {"id": bildirim_id, "yonetici": kul["eposta"], "eski": eski["durum"]},
          {"durum": r["durum"], "cevap": "firmaya_cevap" in alanlar, "not": "yonetici_notu" in alanlar})
    mesaj = None
    if alanlar.get("durum") in ("cozuldu", "reddedildi") and r["firmaya_cevap"]:
        mesaj = await run_in_threadpool(_hata_cevabini_gonder, f["id"], r)
    return {"bildirim": _yonetim_bildirimi(f, r), "firmaya_mesaj": mesaj}


def _hata_cevabini_gonder(firma_id: str, r: dict) -> str:
    """Kapanan bildirimin cevabı rapor kişisine (bkz. hata_bildirimi.cevabi_gonder). Demoda gitmez."""
    if ayar.DEMO_MODU:
        return "demo"
    try:
        return hata_bildirimi.cevabi_gonder(baglamlar.al(firma_id), r)
    except Exception as e:
        hata_kaydet(kok_depo, exc=e, nerede="taslak_gonder")
        return "hata"


@app.post("/yonetim/firmalar")
async def yonetim_firma_ac(request: Request, kul: dict = Depends(orkeflow_yetki)):
    """Yeni firma: kısa ad (değişmez), ad, yetkili e-postası. Mesaj metinleri ve ayarlar varsayılanla gelir."""
    try:
        g = await _govde(request)
        fid = str(g.get("id", "")).strip().lower()
        ad = " ".join(str(g.get("ad", "")).split())
        hatalar = {}
        if not FIRMA_KIMLIGI.match(fid) or fid == VARSAYILAN_FIRMA:
            hatalar["id"] = "Kısa ad 2-40 karakter; küçük harf, rakam ve tire olmalı (örnek: akdeniz-gida)."
        elif kok_depo.firma_al(fid):
            hatalar["id"] = "Bu kısa adla bir firma zaten var."
        elif kok_depo.silinmis_mi(fid):
            # Kapso'daki eski müşteri kaydının External ID'si bu kısa ad; yeni firma o kaydı ve numarasını devralmasın
            hatalar["id"] = "Bu kısa ad silinmiş bir firmaya aitti, yeniden kullanılamaz. Başka bir kısa ad seçin."
        if not 2 <= len(ad) <= 80:
            hatalar["ad"] = "Firma adı 2 ile 80 karakter arasında olmalı."
        if hatalar:
            raise DogrulamaHatasi(hatalar)
        eposta, yetkili = _yeni_kullanici_dogrula(g)
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    kok_depo.firma_ekle(fid, ad, plan="baslamadi")  # deneme kendiliğinden başlamaz; yönetici başlatır
    d = kok_depo.firma(fid)
    ornek_veri_yukle(d, sadece_ayar_ve_mesaj=True)
    d.ayar_kaydet({"firma_adi": ad, "yetkili_adi": yetkili})
    kok_depo.log("firma_acildi", {"firma": fid, "yonetici": kul["eposta"]}, ad)
    sonuc = _gecici_sifre_ver(None, kok_depo.firma_al(fid), eposta, yetkili, yeni_hesap=True, yapan=kul["eposta"])
    f = kok_depo.firma_al(fid)
    return {"firma": _firma_ozeti(f), **sonuc, "panel_adresi": f"{ayar.PANEL_ADRESI}/panel" if ayar.PANEL_ADRESI else "/panel"}


@app.post("/yonetim/firmalar/{firma_id}/kullanici")
async def yonetim_kullanici_ekle(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """rol verilmezse firma yöneticisi. Orkeflow yöneticisi rolü buradan verilemez (bkz. panel_uclari.rol_dogrula)."""
    f = _firma_bul(firma_id)
    try:
        g = await _govde(request)
        rol, izinler = panel_uclari.rol_dogrula(g) if "rol" in g else ("firma", None)
        eposta, ad = _yeni_kullanici_dogrula(g)
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    sonuc = _gecici_sifre_ver(None, f, eposta, ad, yeni_hesap=True, rol=rol, izinler=izinler, yapan=kul["eposta"])
    kok_depo.log("kullanici_ekle", {"firma": f["id"], "kullanici": sonuc["kullanici_id"], "yonetici": kul["eposta"]}, {"rol": rol})
    return sonuc


@app.post("/yonetim/kullanicilar/{kullanici_id}/sifre-sifirla")
def yonetim_sifre_sifirla(kullanici_id: int, kul: dict = Depends(orkeflow_yetki)):
    k = kok_depo.kullanici_al(kullanici_id)
    if not k or k["rol"] not in yetki.ROLLER:
        raise HTTPException(404, "Kullanıcı bulunamadı.")
    return _gecici_sifre_ver(k["id"], _firma_bul(k["firma_id"]), k["eposta"], k["ad"], yeni_hesap=False, yapan=kul["eposta"])


@app.post("/yonetim/kullanicilar/{kullanici_id}/durum")
async def yonetim_kullanici_durum(kullanici_id: int, request: Request, kul: dict = Depends(orkeflow_yetki)):
    k = kok_depo.kullanici_al(kullanici_id)
    if not k or k["rol"] not in yetki.ROLLER:
        raise HTTPException(404, "Kullanıcı bulunamadı.")
    aktif = bool((await _govde(request)).get("aktif"))
    kok_depo.kullanici_aktif_yap(k["id"], aktif)
    kok_depo.log("kullanici_durum", {"firma": k["firma_id"], "kullanici": k["id"], "yonetici": kul["eposta"]}, "aktif" if aktif else "kapatildi")
    return {"id": k["id"], "aktif": aktif}


@app.post("/yonetim/firmalar/{firma_id}/durum")
async def yonetim_firma_durum(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """Durdurulan firmanın mesajları işlenmez, kullanıcıları giremez; verisi silinmez."""
    f = _firma_bul(firma_id)
    durum = "aktif" if (await _govde(request)).get("durum") == "aktif" else "durduruldu"
    kok_depo.firma_guncelle(f["id"], durum=durum)
    baglamlar.unut(f["id"])
    kok_depo.log("firma_durum", {"firma": f["id"], "yonetici": kul["eposta"]}, durum)
    return _firma_ozeti(kok_depo.firma_al(f["id"]))


@app.get("/yonetim/sesli-firmalar")
def yonetim_sesli_firmalar(kul: dict = Depends(orkeflow_yetki)):
    """Sesli veritabanındaki firmalar ve hangisinin hangi firmaya bağlı olduğu (eşleştirme penceresi)."""
    bagli = {f["sesli_firma_id"]: f["id"] for f in kok_depo.firmalar() if f["sesli_firma_id"]}
    with sesli_db.baglanti() as c:
        return {"firmalar": [{**s, "bagli": bagli.get(s["id"])} for s in sesli_veri.firmalar(c)]}


@app.post("/yonetim/firmalar/{firma_id}/paneller")
def yonetim_paneller(firma_id: str, kul: dict = Depends(orkeflow_yetki), g: dict = Depends(_govde)):
    """Firmanın kullandığı paneller: Yazılı açık mı, Sesli hangi kayda bağlı. İki veritabanındaki siparişlere dokunmaz."""
    f = _firma_bul(firma_id)
    yazili, ham = g.get("yazili") is True, str(g.get("sesli_firma_id") or "").strip()
    if ham and not re.fullmatch(r"\d{1,18}", ham):
        return _dogrulama_cevabi(DogrulamaHatasi({"sesli_firma_id": "Listeden bir sesli firma seçin."}))
    sesli = int(ham) if ham else None
    if not yazili and not sesli:
        return _dogrulama_cevabi(DogrulamaHatasi({"yazili": "En az bir panel açık olmalı."}))
    if not yazili and (f.get("telegram_bot_gizli") or f.get("kapso_numara_id")):
        return _dogrulama_cevabi(DogrulamaHatasi({"yazili": "Önce firmanın botunu kaldırın. Yoksa gelen siparişleri kimse göremez."}))
    if sesli and sesli != f["sesli_firma_id"]:
        sahibi = next((d for d in kok_depo.firmalar() if d["sesli_firma_id"] == sesli), None)
        if sahibi:
            return _dogrulama_cevabi(DogrulamaHatasi({"sesli_firma_id": f"Bu sesli kayıt {sahibi['ad']} firmasına bağlı."}))
        with sesli_db.baglanti() as c:
            if not any(s["id"] == sesli for s in sesli_veri.firmalar(c)):
                return _dogrulama_cevabi(DogrulamaHatasi({"sesli_firma_id": "Bu sesli kayıt bulunamadı."}))
    kok_depo.firma_guncelle(f["id"], yazili_acik=int(yazili), sesli_firma_id=sesli)
    kok_depo.log("firma_paneller", {"firma": f["id"], "yonetici": kul["eposta"]}, {"yazili": yazili, "sesli_firma_id": sesli})
    return _firma_ozeti(kok_depo.firma_al(f["id"]))


@app.post("/yonetim/firmalar/{firma_id}/numara")
async def yonetim_firma_numara(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """Firmanın WhatsApp numarasının Kapso kimliği (phone_number_id). Boş gönderilirse bağ kaldırılır."""
    f = _firma_bul(firma_id)
    numara = str((await _govde(request)).get("kapso_numara_id") or "").strip()
    if numara and not f["yazili_acik"]:
        return JSONResponse({"hata": "Bu firmada Yazılı Sipariş kapalı. Önce Teknik ayarlar'dan açın."}, status_code=409)
    if numara and not re.fullmatch(r"\d{6,25}", numara):
        return _dogrulama_cevabi(DogrulamaHatasi({"kapso_numara_id": "Numara kimliği yalnız rakamlardan oluşur."}))
    sahibi = kok_depo.firma_numaradan(numara) if numara else None
    if sahibi and sahibi["id"] != f["id"]:
        return _dogrulama_cevabi(DogrulamaHatasi({"kapso_numara_id": f"Bu numara {sahibi['ad']} firmasına bağlı."}))
    if f["id"] == TEST_FIRMASI and f.get("kapso_numara_id") and numara != f["kapso_numara_id"]:
        return JSONResponse({"hata": "Test firmasının numarası değiştirilemez."}, status_code=409)
    alanlar = {"kapso_waba_id": None, "baglanti_turu": None, "baglanti_durumu": None, "baglanti_tarihi": None, "whatsapp_numara": None}
    if numara and numara == f.get("kapso_numara_id"):
        alanlar = {}  # aynı numara: değişiklik yok
    elif numara and ayar.KAPSO_API_KEY:
        # numara Kapso projesinde olmalı, başka bir firmanın Kapso müşterisine ait olmamalı; mesaj webhook'u kurulmadan yazılmaz
        try:
            n = kapso.numara_bul(ayar.KAPSO_API_KEY, numara)
        except Exception as e:
            return JSONResponse({"hata": f"Kapso'ya ulaşılamadı: {type(e).__name__}. Numara bağlanmadı."}, status_code=502)
        if not n:
            return _dogrulama_cevabi(DogrulamaHatasi({"kapso_numara_id": "Bu numara Kapso projesinde bulunamadı."}))
        sahip_musteri = kapso.numara_musterisi(n)
        if sahip_musteri and sahip_musteri != f.get("kapso_musteri_id"):
            return _dogrulama_cevabi(DogrulamaHatasi({"kapso_numara_id": "Bu numara Kapso'da başka bir müşteri kaydına bağlı."}))
        try:
            kapso.webhook_kur(ayar.KAPSO_API_KEY, numara, f"{_mesaj_tabani() or str(request.base_url).rstrip('/')}/webhook/kapso",
                              ayar.KAPSO_WEBHOOK_SECRET)
        except Exception as e:
            kok_depo.log("firma_numara", {"firma": f["id"], "yonetici": kul["eposta"]}, None, hata=f"webhook kurulamadı: {e}")
            return JSONResponse({"hata": "Numaraya mesaj adresi kurulamadı, numara bağlanmadı. Biraz sonra tekrar deneyin."}, status_code=502)
        alanlar = {**_baglanti_alanlari(n), "whatsapp_numara": kapso.numara_ozeti(n)["numara"] or None}
    elif numara:
        alanlar = {"baglanti_durumu": "bagli", "baglanti_tarihi": _tr_simdi().isoformat(timespec="seconds")}
    if numara:
        alanlar["kanal"] = "whatsapp"   # numara bağlamak WhatsApp kanalını seçmektir
    kok_depo.firma_guncelle(f["id"], kapso_numara_id=numara or None, **alanlar)
    baglamlar.unut(f["id"])
    kok_depo.log("firma_numara", {"firma": f["id"], "yonetici": kul["eposta"]}, numara or "kaldirildi")
    return _firma_ozeti(kok_depo.firma_al(f["id"]))


@app.post("/yonetim/firmalar/{firma_id}/telegram")
async def yonetim_telegram_bagla(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """BotFather'ın verdiği bot anahtarıyla firmanın botunu bağlar: bot doğrulanır, mesaj adresi kurulur, anahtar şifreli
    saklanır ve firmanın kanalı Telegram olur. Anahtar hiçbir cevapta ya da logda geri dönmez."""
    f = _firma_bul(firma_id)
    anahtar = str((await _govde(request)).get("anahtar") or "").strip()
    sonuc = _telegram_bagla(f, anahtar, kul["eposta"], str(request.base_url).rstrip("/"))
    return sonuc if isinstance(sonuc, JSONResponse) else _firma_ozeti(sonuc)


def _telegram_bagla(f: dict, anahtar: str, kim: str, taban_adres: str, mevcudu_koru: bool = False) -> dict | JSONResponse:
    """Panel ve Bot Manager iç kapısı ortak yolu. Başarılıysa güncel firma kaydı, değilse hata cevabı döner.
    mevcudu_koru: firmaya zaten başka bir bot bağlıysa üzerine yazma (Bot Manager kendi kendine bot değiştiremez)."""
    if not telegram.ANAHTAR_BICIMI.match(anahtar):
        return _dogrulama_cevabi(DogrulamaHatasi({"anahtar": "Bot anahtarı 123456789:AA... biçiminde olmalı. BotFather'ın verdiği metni olduğu gibi yapıştırın."}))
    if not f["yazili_acik"]:
        return JSONResponse({"hata": "Bu firmada Yazılı Sipariş kapalı. Önce Teknik ayarlar'dan açın."}, status_code=409)
    if not kasa.hazir:
        return JSONResponse({"hata": "Sunucuda şifreleme anahtarı (SIFRELEME_ANAHTARI) tanımlı değil, bot bağlanamaz."}, status_code=503)
    try:
        bot = telegram.bot_bilgisi(anahtar)
    except Exception as e:
        kok_depo.log("telegram_bagla", {"firma": f["id"], "yonetici": kim}, None, hata=f"{type(e).__name__}: {e}")
        return _dogrulama_cevabi(DogrulamaHatasi({"anahtar": "Telegram bu anahtarı tanımadı. Anahtarı BotFather'dan yeniden kopyalayın."}))
    ad = str(bot.get("username") or "")
    if not ad:
        return JSONResponse({"hata": "Bot bilgisi alınamadı."}, status_code=502)
    if mevcudu_koru and f.get("telegram_bot_gizli") and (f.get("telegram_bot_adi") or "").lower() != ad.lower():
        return JSONResponse({"hata": f"Firmaya zaten @{f.get('telegram_bot_adi')} botu bağlı. Önce panelden kaldırın."},
                            status_code=409)
    for d in kok_depo.firmalar():
        if d["id"] != f["id"] and (d.get("telegram_bot_adi") or "").lower() == ad.lower() and d.get("telegram_bot_gizli"):
            return _dogrulama_cevabi(DogrulamaHatasi({"anahtar": f"@{ad} botu {d['ad']} firmasına bağlı."}))
    gizli = f.get("telegram_anahtar") or secrets.token_urlsafe(32)
    adres = f"{_mesaj_tabani() or taban_adres}/webhook/telegram/{gizli}"
    try:
        telegram.webhook_kur(anahtar, adres, _telegram_basligi(gizli))
    except Exception as e:
        kok_depo.log("telegram_bagla", {"firma": f["id"], "yonetici": kim}, None, hata=f"webhook kurulamadı: {type(e).__name__}: {e}")
        return JSONResponse({"hata": "Botun mesaj adresi kurulamadı. Biraz sonra tekrar deneyin."}, status_code=502)
    try:
        telegram.komutlari_kur(anahtar)
    except Exception as e:  # yalnız Telegram'ın menü listesi; bağlantıyı engellemez
        kok_depo.log("telegram_bagla", {"firma": f["id"]}, None, hata=f"komutlar kurulamadı: {type(e).__name__}")
    kok_depo.firma_guncelle(f["id"], kanal="telegram", telegram_bot_adi=ad, telegram_bot_gizli=kasa.sifrele({"t": anahtar}),
                            telegram_anahtar=gizli)
    baglamlar.unut(f["id"])
    kok_depo.log("telegram_bagla", {"firma": f["id"], "yonetici": kim}, {"bot": ad})
    return kok_depo.firma_al(f["id"])


@app.post("/yonetim/firmalar/{firma_id}/telegram/kaldir")
def yonetim_telegram_kaldir(firma_id: str, kul: dict = Depends(orkeflow_yetki)):
    """Botun mesaj adresi kaldırılır, anahtar silinir. Bayi eşleşmeleri kalır (aynı bot yeniden bağlanırsa işe yarar)."""
    return _firma_ozeti(_telegram_kaldir(_firma_bul(firma_id), kul["eposta"]))


def _telegram_kaldir(f: dict, kim: str) -> dict:
    eski = kasa.coz(f["telegram_bot_gizli"]).get("t") if f.get("telegram_bot_gizli") and kasa.hazir else None
    if eski:
        try:
            telegram.webhook_kaldir(eski)
        except Exception as e:
            kok_depo.log("telegram_kaldir", {"firma": f["id"]}, None, hata=f"{type(e).__name__}: {e}")
    kok_depo.firma_guncelle(f["id"], telegram_bot_adi=None, telegram_bot_gizli=None, telegram_anahtar=None)
    baglamlar.unut(f["id"])
    kok_depo.log("telegram_kaldir", {"firma": f["id"], "yonetici": kim}, "kaldirildi")
    return kok_depo.firma_al(f["id"])


# ------------------------------------------------------------- Orkeflow Bot Manager iç kapısı
# Bot Manager, müşterinin Telegram'da kendi oluşturduğu botu (Managed Bots) firmaya bağlar. Her istek
# HMAC-SHA256(BOT_YONETICISI_ANAHTARI, "{zaman}.{YÖNTEM}.{yol}.{sha256(gövde)}") imzası taşır; 5 dakikadan eski imza
# reddedilir. Anahtar tanımlı değilse kapı yoktur (404). Bot anahtarı hiçbir cevapta ya da logda dönmez.
IC_ZAMAN_PENCERESI = 300


async def bot_yoneticisi_yetki(request: Request) -> None:
    gizli = ayar.BOT_YONETICISI_ANAHTARI
    if len(gizli) < 32:
        raise HTTPException(404)
    zaman = request.headers.get("x-orkeflow-zaman") or ""
    imza = request.headers.get("x-orkeflow-imza") or ""
    if not zaman.isdigit() or abs(time.time() - int(zaman)) > IC_ZAMAN_PENCERESI:
        raise HTTPException(403, "geçersiz")
    govde = await request.body()
    beklenen = hmac.new(gizli.encode(), f"{zaman}.{request.method.upper()}.{request.url.path}.{hashlib.sha256(govde).hexdigest()}".encode(),
                        hashlib.sha256).hexdigest()
    if not secrets.compare_digest(imza.encode(), beklenen.encode()):
        kok_depo.log("bot_yoneticisi_imza", None, None, hata="imza tutmadı")
        raise HTTPException(403, "geçersiz")


def _ic_firma_ozeti(f: dict) -> dict:
    return manager_kapisi.ozet(kok_depo, f, _abonelik)


@app.get("/ic/bot-yoneticisi/firma/{firma_id}", dependencies=[Depends(bot_yoneticisi_yetki)])
def ic_firma(firma_id: str):
    return _ic_firma_ozeti(_firma_bul(firma_id))


@app.post("/ic/bot-yoneticisi/telegram-bagla", dependencies=[Depends(bot_yoneticisi_yetki)])
async def ic_telegram_bagla(request: Request):
    v = await _govde(request)
    f = _firma_bul(str(v.get("firma_id") or ""))
    sonuc = _telegram_bagla(f, str(v.get("anahtar") or "").strip(), "bot-yoneticisi",
                            str(request.base_url).rstrip("/"), mevcudu_koru=True)
    if isinstance(sonuc, JSONResponse):
        return sonuc
    return _ic_firma_ozeti(sonuc)


@app.post("/ic/bot-yoneticisi/telegram-kaldir", dependencies=[Depends(bot_yoneticisi_yetki)])
async def ic_telegram_kaldir(request: Request):
    v = await _govde(request)
    return _ic_firma_ozeti(_telegram_kaldir(_firma_bul(str(v.get("firma_id") or "")), "bot-yoneticisi"))


@app.post("/yonetim/firmalar/{firma_id}/kanal")
async def yonetim_kanal(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """Firmanın mesaj kanalı: telegram (varsayılan) ya da whatsapp (kenarda; Kapso numarası bağlıysa çalışır)."""
    f = _firma_bul(firma_id)
    kanal = str((await _govde(request)).get("kanal") or "")
    if kanal not in ("telegram", "whatsapp"):
        return _dogrulama_cevabi(DogrulamaHatasi({"kanal": "Kanal telegram ya da whatsapp olmalı."}))
    kok_depo.firma_guncelle(f["id"], kanal=kanal)
    baglamlar.unut(f["id"])
    kok_depo.log("firma_kanal", {"firma": f["id"], "yonetici": kul["eposta"]}, kanal)
    return _firma_ozeti(kok_depo.firma_al(f["id"]))


@app.post("/yonetim/firmalar/{firma_id}/abonelik")
async def yonetim_abonelik(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """islem: baslat (bitis tarihine kadar ücretli üyelik), suresiz. Deneme burada uzatılamaz (bkz. deneme-baslat).
    Veri hiçbir durumda silinmez."""
    f = _firma_bul(firma_id)
    if f["id"] == TEST_FIRMASI:
        return JSONResponse({"hata": "Test firması her zaman süresizdir."}, status_code=409)
    try:
        g = await _govde(request)
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    if f.get("lisans_kaynagi") == "manager":
        return JSONResponse({"hata": MANAGER_YONETIR}, status_code=409)
    islem, bugun = str(g.get("islem") or ""), _tr_simdi().date()
    if islem == "uzat":
        return JSONResponse({"hata": "Deneme süresi uzatılamaz. Her firmanın tek bir 14 günlük deneme hakkı vardır."}, status_code=409)
    if islem == "baslat":
        try:
            bitis = date.fromisoformat(str(g.get("bitis") or "")[:10])
        except ValueError:
            return _dogrulama_cevabi(DogrulamaHatasi({"bitis": "Bitiş tarihini seçin."}))
        if bitis < bugun:
            return _dogrulama_cevabi(DogrulamaHatasi({"bitis": "Bitiş tarihi bugünden önce olamaz."}))
        alanlar = {"plan": "aktif", "abonelik_bitis": bitis.isoformat()}
    elif islem == "suresiz":
        alanlar = {"plan": "suresiz"}
    else:
        return _dogrulama_cevabi(DogrulamaHatasi({"islem": "Geçersiz işlem."}))
    kok_depo.firma_guncelle(f["id"], **alanlar)
    kok_depo.log("abonelik", {"firma": f["id"], "yonetici": kul["eposta"]}, alanlar)
    return _firma_ozeti(kok_depo.firma_al(f["id"]))


@app.post("/yonetim/firmalar/{firma_id}/deneme-baslat")
def yonetim_deneme_baslat(firma_id: str, kul: dict = Depends(orkeflow_yetki)):
    """14 günlük (336 saat) denemeyi başlatır. Firma başına bir kez: koşullu tek sorgu + veritabanı tetikleyicisi;
    aynı anda gelen iki istekten yalnız biri yazar. Süre uzatılamaz, yeniden açılamaz."""
    f = _firma_bul(firma_id)
    if f["id"] == TEST_FIRMASI:
        return JSONResponse({"hata": "Test firması her zaman süresizdir."}, status_code=409)
    if f.get("lisans_kaynagi") == "manager":
        return JSONResponse({"hata": MANAGER_YONETIR}, status_code=409)
    if (f.get("plan") or "suresiz") in ("suresiz", "aktif"):
        return JSONResponse({"hata": "Bu firma ücretli ya da süresiz planda; deneme başlatılamaz."}, status_code=409)
    baslangic = _tr_simdi().replace(microsecond=0)
    bitis = baslangic + timedelta(hours=DENEME_SAAT)
    try:
        yazildi = kok_depo.deneme_baslat(f["id"], baslangic.isoformat(), bitis.isoformat())
    except Exception as e:  # tetikleyici reddetti
        kok_depo.log("deneme_baslat", {"firma": f["id"], "yonetici": kul["eposta"]}, None, hata=f"{type(e).__name__}: {e}")
        yazildi = False
    if not yazildi:
        return JSONResponse({"hata": "Bu firmanın deneme hakkı kullanılmış. İkinci deneme başlatılamaz."}, status_code=409)
    baglamlar.unut(f["id"])
    kok_depo.log("deneme_baslat", {"firma": f["id"], "yonetici": kul["eposta"]},
                 {"baslangic": baslangic.isoformat(), "bitis": bitis.isoformat()})
    return _firma_ozeti(kok_depo.firma_al(f["id"]))


BAGLANTI_OLAYLARI = ("baglanti_linki", "numara_esle", "numara_olayi", "firma_numara")


@app.get("/yonetim/firmalar/{firma_id}/whatsapp")
def yonetim_whatsapp(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """WhatsApp bağlantısının tam görünümü: veritabanındaki eşleşme, Kapso'daki kayıt (salt okuma) ve son bağlantı olayları.
    Kapso'da hiçbir şey değiştirmez; anahtar ve webhook sırrı dönmez."""
    f = _firma_bul(firma_id)
    w = _whatsapp_durumu(f)
    taban = ayar.PANEL_ADRESI or str(request.base_url).rstrip("/")
    v = {"firma_id": f["id"], "ad": f["ad"], "kapso_musteri_id": f.get("kapso_musteri_id"), "kapso_numara_id": f.get("kapso_numara_id"),
         "numara": w["numara"], "waba": f.get("kapso_waba_id"), "tur": f.get("baglanti_turu"), "baglanti": w["baglanti"],
         "tarih": f.get("baglanti_tarihi"), "test_firmasi": w["test_firmasi"], "kapso_hazir": w["kapso_hazir"]}
    sorunlar, kb = [], {}
    if ayar.KAPSO_API_KEY:
        try:
            kb = kapso.musteri_denetle(ayar.KAPSO_API_KEY, f["id"], f.get("kapso_musteri_id"))
            if f.get("kapso_musteri_id") and not kb["kayit_var"]:
                sorunlar.append("Firmadaki Kapso müşteri kaydı Kapso'da bulunamadı.")
            if kb["external_tutuyor"] is False:
                sorunlar.append(f"Kapso kaydının External ID'si firma kimliğiyle tutmuyor ({kb['external_id']}).")
            if kb["ayni_external"] > 1:
                sorunlar.append(f"Kapso'da bu firma kimliğiyle {kb['ayni_external']} müşteri kaydı var. Fazlası Kapso panelinden silinmeli.")
            numaralar = kapso.musteri_numaralari(ayar.KAPSO_API_KEY, f["kapso_musteri_id"]) if kb["kayit_var"] else []
            kb["numaralar"] = [{"phone_number_id": str(n.get("phone_number_id") or ""), **kapso.numara_ozeti(n)} for n in numaralar]
            if f.get("kapso_numara_id"):
                kb["webhook_var"] = kapso.numara_webhook_var(ayar.KAPSO_API_KEY, f["kapso_numara_id"], f"{taban}/webhook/kapso")
                if not kb["webhook_var"]:
                    sorunlar.append("Numarada mesaj adresi kurulu değil; bayi mesajları bu sisteme düşmez.")
                if not w["test_firmasi"] and f["kapso_numara_id"] not in {n["phone_number_id"] for n in kb["numaralar"]}:
                    sorunlar.append("Bağlı numara Kapso'da bu firmanın müşteri kaydında görünmüyor.")
            elif len(numaralar) > 1:
                sorunlar.append("Kapso'da bu firmaya ait birden çok numara var; hangisinin bağlanacağına karar verilmeli.")
        except Exception as e:
            kb["hata"] = f"Kapso'ya ulaşılamadı ({type(e).__name__}). Bilgiler yalnız kayıtlarımızdan."
    v["kapso"] = kb
    v["sorunlar"] = sorunlar
    v["durum"] = ("koptu" if w["baglanti"] == "koptu" else "bagli") if w["bagli"] else "bekliyor" if f.get("kapso_musteri_id") else "baslanmadi"
    v["olaylar"] = [{"tarih": r["tarih"], "adim": r["adim"], "hata": r["hata"], "cikti": (r["cikti"] or "")[:200] if not r["hata"] else ""}
                    for r in kok_depo.sistem_olaylari(BAGLANTI_OLAYLARI, f["id"])]
    return v


DISA_AKTARMA_DK = 30   # silmeden önce verilerin en geç bu kadar dakika önce indirilmiş olması gerekir


def _silme_engelleri(f: dict) -> list[str]:
    e = []
    if f["id"] == TEST_FIRMASI:
        e.append("Test firması silinemez.")
    if f["durum"] != "durduruldu":
        e.append("Önce firmayı durdurun.")
    if f["sesli_firma_id"]:
        e.append("Önce Sesli Sipariş eşleşmesini kaldırın. Sesli kayıtlar ayrı veritabanındadır, buradan silinmez.")
    return e


def _disa_aktarildi(firma_id: str) -> bool:
    sinir = (_tr_simdi() - timedelta(minutes=DISA_AKTARMA_DK)).isoformat(timespec="seconds")
    return any(str(r["tarih"]) >= sinir for r in kok_depo.sistem_olaylari(("firma_disa_aktarildi",), firma_id, limit=5))


def _kapso_kalanlar(f: dict) -> dict:
    return {"musteri_id": f.get("kapso_musteri_id"), "numara_id": f.get("kapso_numara_id"), "numara": f.get("whatsapp_numara")}


@app.get("/yonetim/firmalar/{firma_id}/silme-onizleme")
def yonetim_silme_onizleme(firma_id: str, kul: dict = Depends(orkeflow_yetki)):
    f = _firma_bul(firma_id)
    return {"id": f["id"], "ad": f["ad"], "sayimlar": kok_depo.firma_sayimlari(f["id"]), "engeller": _silme_engelleri(f),
            "disa_aktarildi": _disa_aktarildi(f["id"]), "kapso": _kapso_kalanlar(f)}


@app.get("/yonetim/firmalar/{firma_id}/disa-aktar")
def yonetim_disa_aktar(firma_id: str, kul: dict = Depends(orkeflow_yetki)):
    """Firmanın bütün verisi tek dosyada (müşteriye teslim ve silmeden önceki güvence). Şifreler ve sırlar dosyada yok."""
    f = _firma_bul(firma_id)
    govde = json.dumps(kok_depo.firma_disa_aktar(f["id"]), ensure_ascii=False, default=str, indent=1)
    kok_depo.log("firma_disa_aktarildi", {"firma": f["id"], "yonetici": kul["eposta"]}, {"bayt": len(govde)})
    ad = f"{f['id']}_veriler_{_tr_simdi().strftime('%Y-%m-%d')}.json"
    return Response(govde, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{ad}"',
                                                                   "Cache-Control": "no-store"})


@app.post("/yonetim/firmalar/{firma_id}/sil")
async def yonetim_firma_sil(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """Firmayı ve bütün verisini kalıcı siler. Engeller sunucuda: test firması değil, durdurulmuş, son 30 dakikada
    verileri indirilmiş, adı birebir yazılmış, KALICI onayı verilmiş. Silme tek işlemdir; yarıda kalırsa hiçbir şey silinmez.
    Kapso'daki müşteri kaydına ve numaraya dokunulmaz."""
    f = _firma_bul(firma_id)
    try:
        g = await _govde(request)
    except DogrulamaHatasi as e:
        return _dogrulama_cevabi(e)
    engeller = _silme_engelleri(f)
    if engeller:
        return JSONResponse({"hata": " ".join(engeller)}, status_code=409)
    if not _disa_aktarildi(f["id"]):
        return JSONResponse({"hata": f"Önce firmanın verilerini indirin (son {DISA_AKTARMA_DK} dakika içinde)."}, status_code=409)
    if str(g.get("onay_adi") or "").strip() != f["ad"]:
        return _dogrulama_cevabi(DogrulamaHatasi({"onay_adi": "Firma adını birebir yazın."}))
    if g.get("onay") != "KALICI":
        return _dogrulama_cevabi(DogrulamaHatasi({"onay": "Kalıcı silme onaylanmadı."}))
    try:
        sayim = kok_depo.firma_sil(f["id"], kul["eposta"])
    except Exception as e:
        kok_depo.log("firma_sil", {"firma": f["id"], "yonetici": kul["eposta"]}, None, hata=f"{type(e).__name__}: {e}")
        return JSONResponse({"hata": "Silme tamamlanamadı. Hiçbir veri silinmedi."}, status_code=500)
    baglamlar.unut(f["id"])
    _link_istekleri.pop(f["id"], None)
    if kok_depo.firma_al(f["id"]):
        return JSONResponse({"hata": "Silme doğrulanamadı: firma kaydı hala duruyor."}, status_code=500)
    return {"silindi": True, "id": f["id"], "ad": f["ad"], "sayimlar": sayim, "kapso": _kapso_kalanlar(f)}


@app.post("/yonetim/firmalar/{firma_id}/numara-esle")
def yonetim_numara_esle(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    f = _firma_bul(firma_id)
    sonuc = _numara_esle(f, str(request.base_url).rstrip("/"), kul["eposta"])
    return {**sonuc, "firma": _firma_ozeti(kok_depo.firma_al(f["id"]))}


@app.post("/yonetim/firmalar/{firma_id}/baglanti-linki")
def yonetim_baglanti_linki(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    f = _firma_bul(firma_id)
    koptu = bool(f.get("kapso_numara_id")) and f.get("baglanti_durumu") == "koptu"
    if f["id"] == TEST_FIRMASI or (f.get("kapso_numara_id") and not koptu):
        return JSONResponse({"hata": "Bu firmanın numarası bağlı. Yeni kurulum linki yalnız bağlantı koparsa açılır."}, status_code=409)
    donus = ayar.PANEL_ADRESI or str(request.base_url).rstrip("/")
    try:
        d = kapso.baglanti_linki(ayar.KAPSO_API_KEY, f["ad"], f["id"], donus, musteri_id=f.get("kapso_musteri_id"),
                                 yeniden_numara=_e164(f.get("whatsapp_numara")) if koptu else None)
    except kapso.CiftMusteri as e:
        kok_depo.log("baglanti_linki", {"firma": f["id"]}, None, hata=str(e))
        return JSONResponse({"hata": f"{e} Fazla kaydı Kapso panelinden silin, sonra tekrar deneyin."}, status_code=409)
    except Exception as e:
        kok_depo.log("baglanti_linki", {"firma": f["id"]}, None, hata=f"{type(e).__name__}: {e}")
        return JSONResponse({"hata": "Bağlantı linki üretilemedi. Kapso anahtarını kontrol edin."}, status_code=502)
    kok_depo.firma_guncelle(f["id"], kapso_musteri_id=d["musteri_id"])
    kok_depo.log("baglanti_linki", {"firma": f["id"], "yonetici": kul["eposta"]}, {"son": d["son"]})
    return d


@app.get("/yonetim/firmalar/{firma_id}/numaralar")
def yonetim_kapso_numaralari(firma_id: str, kul: dict = Depends(orkeflow_yetki)):
    """Kapso'da bu firmanın müşteri kaydına bağlanmış numaralar (bağlantı linkinden sonra numarayı seçmek için)."""
    f = _firma_bul(firma_id)
    try:
        liste = kapso.numaralar(ayar.KAPSO_API_KEY)
    except Exception as e:
        return JSONResponse({"hata": f"Kapso'ya ulaşılamadı: {type(e).__name__}"}, status_code=502)
    def _musteri(n):
        return n.get("customer_id") or (n.get("customer") or {}).get("id")
    uygun = [n for n in liste if f["kapso_musteri_id"] and _musteri(n) == f["kapso_musteri_id"]]
    return {"numaralar": [{"phone_number_id": n.get("phone_number_id"), "numara": n.get("display_phone_number") or n.get("phone_number"),
                           "tur": n.get("kind")} for n in uygun]}


@app.post("/yonetim/kapso/olay-bildirimi")
def yonetim_kapso_olay_bildirimi(request: Request, kul: dict = Depends(orkeflow_yetki)):
    """Kapso'da proje düzeyinde webhook: numara bağlanınca/kopunca /webhook/kapso/proje'ye haber gelir. Bir kez kurulur;
    tekrar basmak yeni kayıt açmaz."""
    adres = f"{_mesaj_tabani() or str(request.base_url).rstrip('/')}/webhook/kapso/proje"
    try:
        d = kapso.proje_webhook_kur(ayar.KAPSO_API_KEY, adres, ayar.KAPSO_WEBHOOK_SECRET)
    except Exception as e:
        kok_depo.log("kapso_olay_bildirimi", {"yonetici": kul["eposta"]}, None, hata=f"{type(e).__name__}: {e}")
        return JSONResponse({"hata": f"Kapso'da kurulamadı: {e}"}, status_code=502)
    kok_depo.log("kapso_olay_bildirimi", {"yonetici": kul["eposta"]}, {**d, "adres": adres})
    return {**d, "adres": adres}


@app.post("/yonetim/firmalar/{firma_id}/gec")
def yonetim_firmaya_gec(firma_id: str, request: Request, kul: dict = Depends(orkeflow_yetki)):
    """Firmalar ekranındaki geçiş; anahtar orkeflow_yetki'de denetlenir."""
    _, v = _oturum_kullanicisi(request)
    return _firmaya_gec(JSONResponse({"git": "/panel"}), request, kul, v, _firma_bul(firma_id))


app.include_router(panel_uclari.yonlendirici(panel_uclari.Baglanti(
    izin=izin, ayar=ayar, cok=COK, kok_depo=kok_depo, kasa=kasa, postane=postane, er_firmasi=_er_firmasi, telegram_durumu=_telegram_durumu,
    whatsapp_durumu=_whatsapp_durumu, firma_bilgisi=_firma_bilgisi, firma_dogrula=firma_dogrula, gecici_sifre_ver=_gecici_sifre_ver,
    yeni_kullanici_dogrula=_yeni_kullanici_dogrula, siparis_filtresi=_siparis_filtresi)))
app.include_router(sesli_telefon.yonlendirici)
app.include_router(sesli_panel.yonlendirici(sesli_yetki, _form))
app.include_router(teknik_yonetim.yonlendirici(teknik_yonetim.Baglanti(
    yetki=orkeflow_yetki, ayar=ayar, kok_depo=kok_depo, kasa=kasa, postane=postane, teknisyen=teknisyen, telegram=telegram,
    firma_bul=_firma_bul, firma_ozeti=_firma_ozeti, abonelik=_abonelik, webhook_adresi=_webhook_adresi, simdi=_tr_simdi)))
app.include_router(manager_kapisi.yonlendirici(manager_kapisi.Baglanti(
    yetki=bot_yoneticisi_yetki, ayar=ayar, kok_depo=kok_depo, postane=postane, baglamlar=baglamlar, abonelik=_abonelik, bitis_ani=_bitis_ani,
    simdi=_tr_simdi, govde=_govde, test_firmasi=TEST_FIRMASI, deneme_saat=DENEME_SAAT)))
panel_uclari.varliklari_bagla(app)


if ayar.DEMO_MODU:
    from .demo import demo_kur
    demo_kur(app, ayar, depo, katalog, asistan, _istemci_adresi)


@app.exception_handler(Exception)
async def genel_hata(request: Request, exc: Exception):
    kok_depo.log("sunucu_hatasi", {"yol": str(request.url.path)}, None, hata=f"{type(exc).__name__}: {exc}")
    hata_kaydet(kok_depo, exc=exc, nerede="sunucu")
    return JSONResponse({"hata": "beklenmeyen bir sorun oluştu, kaydedildi"}, status_code=500)
