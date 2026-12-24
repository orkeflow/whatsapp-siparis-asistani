"""Teknisyen: uygulamanın içinde, Railway'de çalışan bakım görevlisi.

Beş dakikada bir (ve açılışta) kontrol eder, basit sorunları kendisi düzeltir, gerisini Telegram'dan sade dille
haber verir. Programın koduna dokunmaz, GitHub'a gitmez. Yapay zekayı yalnız firmanın hata bildirimini anlamak için
çağırır (bkz. teshis.py): onarımı sabit listeden seçer, her onarım kayıtlardaki gerçekle ön koşullu ve doğrulamalıdır.

- Kontroller: veritabanı, firmaların mesaj hattı (Telegram botu ya da WhatsApp), firma eksikleri (boş fiyat/stok, geçersiz rapor numarası,
  24 saat penceresi kapalı alıcıya gidemeyen mesaj, onay modunda uzun bekleyen taslak), kaçan gün sonu raporu,
  sistem kaydına düşen hatalar, hata yüzünden cevapsız kalan bayi mesajları.
- Sınıflar (kuralla): gecici_dis (dış servis/bağlantı), firma_eksigi (firmanın düzelteceği), kod_hatasi (geri kalan),
  sistem (teknisyenin kendi bulguları: kaçan rapor, işlenemeyen mesaj).
- Firma eksiği yalnız o firmanın panelinde uyarıdır (WhatsApp kopması ayrıca Telegram'a gider), düzelince kalkar.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import traceback
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


from .telegram import TelegramGonderici, webhook_durumu as telegram_webhook_durumu

# ------------------------------------------------------------------ maskeleme
_EPOSTA = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_ANAHTAR = re.compile(r"(?i)\b(?:bearer\s+|sk-|pk-|rk-|key[-_=:]\s*|token[-_=:]\s*)[A-Za-z0-9_\-.]{8,}|\b[A-Za-z0-9_\-]{32,}\b")
_TELEFON = re.compile(r"(?<![\d.])\+?\d(?:[ ]?\d){9,14}(?![\d.])")


def maskele(metin) -> str:
    """Dışarı giden metinde e-posta, anahtar benzeri dizi ve telefon (son 4 hane hariç) gizlenir."""
    if metin is None:
        return ""
    s = _EPOSTA.sub("***@***", str(metin))
    s = _ANAHTAR.sub("***", s)
    return _TELEFON.sub(lambda m: "•••" + re.sub(r"\D", "", m.group())[-4:], s)


# ------------------------------------------------------------------ sınıflama
GECICI_TURLER = {"ConnectError", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException",
                 "RemoteProtocolError", "ReadError", "WriteError", "NetworkError", "InterfaceError", "TimeoutError",
                 "ConnectionError", "ConnectionResetError", "ConnectionRefusedError", "BrokenPipeError"}
_GECICI_DURUM = re.compile(r"\b(?:Kapso|Meta|OpenAI|Telegram) (?:429|50[0-4])\b")
_PENCERE = re.compile(r"131047|24-hour|Telegram botunu henüz başlatmadı")


def siniflandir(tur: str, mesaj: str) -> str:
    """Önce kural; kural tutmazsa kod hatası. Yapay zeka kullanılmaz."""
    mesaj = mesaj or ""
    if tur in GECICI_TURLER or _GECICI_DURUM.search(mesaj):
        return "gecici_dis"
    if tur == "GonderimHatasi" and _PENCERE.search(mesaj):
        return "firma_eksigi"
    return "kod_hatasi"


_CERCEVE = re.compile(r'File "([^"]*?[\\/]app[\\/][^"]+?\.py)", line \d+, in (\S+)')


def konum(iz_metni: str) -> str | None:
    """Uygulama içinde hatanın çıktığı en derin çağrı: "dosya.py:fonksiyon"."""
    cerceveler = _CERCEVE.findall(iz_metni or "")
    if not cerceveler:
        return None
    yol, fonk = cerceveler[-1]
    dosya = re.split(r"[\\/]", yol)[-1]
    yer = f"{dosya}:{fonk}"
    return ESDEGER_YER.get(yer, yer)


# yeniden işleme, ilk işlemeyle aynı yer sayılır (aynı hata iki iz açmasın)
ESDEGER_YER = {"akis.py:yeniden_isle": "akis.py:mesaj_isle"}


def parmak_izi(tur: str, yer: str) -> str:
    return hashlib.sha1(f"{tur}|{yer}".encode()).hexdigest()[:12]


NEREDE = {"mesaj_isle": "bayi mesajını işlerken", "icmal": "gün sonu raporunu hazırlarken",
          "taslak_gonder": "mesaj gönderirken", "sunucu": "panelde ya da yönetimde bir işlem yapılırken",
          "teknisyen": "teknisyenin kendi kontrolünde"}


def _sade(sinif: str, nerede: str) -> str:
    yer = NEREDE.get(nerede) or (f"'{nerede}' adımında" if nerede else "sunucuda")
    if sinif == "gecici_dis":
        return f"Mesaj (Telegram/WhatsApp) ya da yapay zeka servisi üç denemede de cevap vermedi ({yer})."
    if sinif == "firma_eksigi":
        return f"Alıcı son 24 saatte yazmadığı için mesaj gönderilemedi ({yer})."
    return f"Programda beklenmeyen bir hata oldu ({yer})."


def _an_yazi(an) -> str:
    if isinstance(an, str):
        return an
    return an.replace(tzinfo=None).isoformat(timespec="seconds")


def hata_kaydet(depo, an=None, exc: BaseException | None = None, iz_metni: str | None = None, nerede: str = "",
                tur: str | None = None, mesaj: str | None = None, artir: bool = True) -> dict | None:
    """Hatayı sınıflar, parmak iziyle bulgu kaydına yazar (aynı iz birikir). Hiçbir zaman hata atmaz.
    artir=False: yeniden deneme hatası; kayıt açık tutulur ama sayı artmaz (aynı olay iki kez sayılmasın).
    Döner: {"iz", "sinif", "yeni"} ya da yazılamadıysa None."""
    try:
        tur = tur or (type(exc).__name__ if exc else "Hata")
        mesaj = mesaj if mesaj is not None else (str(exc) if exc else "")
        if exc is not None and not iz_metni:
            iz_metni = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        yer = konum(iz_metni or "") or f"log:{nerede or '?'}"
        sinif = siniflandir(tur, mesaj)
        iz = parmak_izi(tur, yer)
        if an is None:
            from .depo import _simdi
            an = _simdi()
        ornek = maskele(f"{tur}: {mesaj}\nYer: {yer}\n{iz_metni or ''}")[:8000]
        r = depo.bulgu_yaz(iz, sinif, tur, _sade(sinif, nerede), _an_yazi(an), ornek_iz=ornek, artir=artir)
        return {"iz": iz, "sinif": sinif, "yeni": r.get("yeni", False)}
    except Exception as e:  # kayıt yazılamazsa asıl iş durmasın
        print(f"[teknisyen] hata kaydı yazılamadı: {type(e).__name__}: {e}", flush=True)
        return None


def surum_kimligi() -> str:
    """Railway her yayında yeni kimlik verir; değişmesi 'yeni sürüm açıldı' demektir."""
    return os.getenv("RAILWAY_DEPLOYMENT_ID", "") or "yerel"


# ------------------------------------------------------------------ firma eksikleri
RAPOR_NUMARASI = re.compile(r"90\d{10}")


def _urun_eksik(t, b, an):
    eksik = [u for u in b.depo.urunler() if u["aktif"] and (u["fiyat"] is None or u["stok"] is None)]
    if not eksik:
        return None
    adlar = ", ".join(u["ad"] for u in eksik[:3]) + (f" ve {len(eksik) - 3} ürün daha" if len(eksik) > 3 else "")
    return (f"{len(eksik)} üründe fiyat ya da stok boş: {adlar}. Bayiye giden özette bu ürünler eksik görünür, "
            "toplam kesin çıkmaz.")


def _rapor_numarasi(t, b, an):
    ayarlar = b.depo.ayarlar()
    if ayarlar.get("kurulum_tamam") != "evet":
        return None  # ilk kurulum penceresi zaten panelde açılır
    if RAPOR_NUMARASI.fullmatch(ayarlar.get("toptanci_telefon", "") or ""):
        return None
    return "Rapor numarası boş ya da hatalı. Gün sonu raporu ve yeni sipariş bildirimleri size ulaşmaz."


BAGLANTI_ESKI = timedelta(minutes=30)   # bundan eski denetim sonucu "çalışıyor" sayılmaz
WEBHOOK_HATASI_SN = 30 * 60


def baglanti_sonucu(d: dict | None, beklenen: str | None, an, hata: Exception | None = None) -> tuple[str, str]:
    """Botun mesaj adresi bilgisinden yönetim ekranının göreceği sonuç: (calisiyor | sorunlu | ulasilamadi, sade açıklama)."""
    if hata is not None:
        if getattr(hata, "durum_kodu", None) in (401, 404):
            return "sorunlu", "Telegram bu botun anahtarını kabul etmiyor."
        return "ulasilamadi", "Telegram'a ulaşılamadı, durum doğrulanamadı."
    d = d if isinstance(d, dict) else {}
    if not d.get("url"):
        return "sorunlu", "Botun mesaj adresi kurulu değil. Bayi mesajları sisteme gelmez."
    if beklenen and d["url"] != beklenen:
        return "sorunlu", "Bot başka bir adrese bağlı. Bayi mesajları bu sisteme gelmez."
    son = d.get("last_error_date")
    if son and an.timestamp() - float(son) < WEBHOOK_HATASI_SN:
        return "sorunlu", "Son yarım saatte bota gelen mesajlar sisteme ulaşmadı."
    return "calisiyor", "Bağlantı sağlıklı."


def _whatsapp_koptu(t, b, an):
    """Kanalın kopukluğu: WhatsApp'ta Kapso'nun bildirdiği kopma, Telegram'da botun mesaj adresindeki son hata."""
    if not t.baglamlar.cok_firma:
        return None
    f = t.kok.firma_al(b.firma_id) or {}
    if (f.get("kanal") or "telegram") == "telegram":
        g = b.postaci.gonderici
        if not isinstance(g, TelegramGonderici):
            return None
        try:
            d = telegram_webhook_durumu(g.anahtar)
        except Exception as e:
            t.baglanti_yaz(f, *baglanti_sonucu(None, None, an, e), an=an)
            return None  # Telegram'a ulaşılamadı: bir sonraki turda yeniden bakılır
        t.baglanti_yaz(f, *baglanti_sonucu(d, t.webhook_adresi(f) if t.webhook_adresi else None, an), an=an)
        son = d.get("last_error_date")
        if son and an.timestamp() - float(son) < WEBHOOK_HATASI_SN:
            return "Telegram botunuza gelen mesajlar sisteme ulaşmıyor. Bayi mesajları cevapsız kalabilir."
        return None
    if f.get("kapso_numara_id") and f.get("baglanti_durumu") == "koptu":
        return "WhatsApp numaranızın bağlantısı koptu. Bayi mesajları size ulaşmıyor, cevaplar gitmiyor."
    return None


def _rapor_botu(t, b, an):
    """Telegram'da rapor alıcısı botu bir kez başlatmadıysa gün sonu raporu ve yeni sipariş bildirimi ona gidemez."""
    if not isinstance(b.postaci.gonderici, TelegramGonderici):
        return None
    ayarlar = b.depo.ayarlar()
    if ayarlar.get("kurulum_tamam") != "evet":
        return None
    from .katalog import telefon_normalize
    numara = telefon_normalize(ayarlar.get("toptanci_telefon", "") or "")
    if not RAPOR_NUMARASI.fullmatch(numara) or numara in b.depo.telegram_telefonlari():
        return None
    return ("Gün sonu raporunun gideceği kişi Telegram botunu henüz başlatmadı. Botu açıp \"Numaramı paylaş\" "
            "düğmesine basana kadar rapor ve yeni sipariş bildirimleri ona ulaşmaz.")


def _pencere_kapali(t, b, an):
    from .mesajlasma import PENCERE_UYARISI
    from .telegram import BOT_BASLATILMADI
    son = [r for r in b.depo.taslaklar_sonra("hata", _an_yazi(an - timedelta(hours=24))) if PENCERE_UYARISI in (r["hata"] or "")]
    bot = [r for r in b.depo.taslaklar_sonra("hata", _an_yazi(an - timedelta(hours=24))) if BOT_BASLATILMADI in (r["hata"] or "")]
    if bot:
        return (f"{len(bot)} mesaj, alıcı Telegram botunu henüz başlatmadığı için gönderilemedi. Alıcı botu açıp numarasını "
                "paylaşınca \"Gönder\" ile tekrar deneyebilirsiniz.")
    if not son:
        return None
    return (f"{len(son)} mesaj, alıcı son 24 saatte yazmadığı için gönderilemedi. Alıcı yeniden yazınca "
            "\"Gönder\" ile tekrar deneyebilirsiniz.")


def _bekleyen_taslak(t, b, an):
    if b.postaci.mod() != "onay":
        return None
    eski = b.depo.taslaklar_eski("bekliyor", _an_yazi(an - timedelta(hours=2)))
    if not eski:
        return None
    return f"{len(eski)} mesaj 2 saatten uzun süredir onayınızı bekliyor. Bayiler cevap bekliyor olabilir."


# tür: (denetim, panelde düzeltme yeri, düzeltme yerinin adı)
FIRMA_EKSIKLERI = {
    "urun_eksik": (_urun_eksik, "urunler", "Ürünler sekmesi"),
    "rapor_numarasi": (_rapor_numarasi, "firma", "Firma bilgileri"),
    "whatsapp_koptu": (_whatsapp_koptu, "whatsapp", "Mesaj hattınız"),
    "rapor_botu": (_rapor_botu, "firma", "Firma bilgileri"),
    "pencere_kapali": (_pencere_kapali, "taslaklar", "Gönderilmeyi bekleyen mesajlar"),
    "bekleyen_taslak": (_bekleyen_taslak, "taslaklar", "Gönderilmeyi bekleyen mesajlar"),
}
TELEGRAMA_GIDEN_EKSIK = {"whatsapp_koptu"}


def _eksik_izi(tur: str) -> str:
    return f"eksik:{tur}"


# ------------------------------------------------------------------ sahibe haber
class SahipPostasi:
    """Orkeflow sahibine haber maili (2026-12-21'den beri Telegram yok). Teknisyen bunu `telegram` adıyla tutar:
    yalnız `hazir` ve `gonder(metin)` kullanılır. Gönderim info@ Gmail izniyle (eposta.Postane)."""

    def __init__(self, postane, alici: str):
        self.postane, self.alici = postane, (alici or "").strip()

    @property
    def hazir(self) -> bool:
        return bool(self.alici and self.postane is not None and self.postane.hazir)

    @staticmethod
    def konu(metin: str) -> str:
        satirlar = [s.strip() for s in metin.strip().splitlines() if s.strip()] or [""]
        baslik = satirlar[1] if satirlar[0] == "Teknisyen" and len(satirlar) > 1 else satirlar[0]
        return f"[Tezgah] {baslik}"[:120]

    def gonder(self, metin: str) -> None:
        self.postane.gonder(self.alici, self.konu(metin), metin)


# ------------------------------------------------------------------ teknisyen
BILINEN_ADIMLAR = {
    # kendi yolundan bulguya yazılanlar (çift sayılmasın)
    "mesaj_isle", "mesaj_yeniden_isle", "sunucu_hatasi", "icmal", "mesaj_gonder", "teknisyen", "teknisyen_telegram",
    # hata sayılmayan, akışın bildiği durumlar
    "panel_giris", "iki_asama", "webhook_imza", "kapso_imza", "telegram_imza", "bilinmeyen_numara",
}
BILDIRILEN_SISTEM = {"icmal_gonderilemedi", "takilan_onarilamadi"}

YAPILAN = {
    "kod_hatasi": "Kaydettim.",
    "gecici_dis": "Üç kez denedim, olmadı.",
    "whatsapp_koptu": "Firmanın panelinde uyarı gösteriyorum.",
    "icmal_gonderilemedi": "Bir kez daha göndermeyi denedim, yine olmadı.",
    "takilan_onarilamadi": "Üç denemede işlenemedi. Yeni sürüm yayına çıkarsa bir kez daha deneyeceğim.",
}
BEKLENEN = {
    "kod_hatasi": "Programda düzeltme gerekiyor. Ayrıntı yönetim ekranında, Teknisyen bölümünde.",
    "gecici_dis": "Sürerse servisin durumuna bak. Çoğu zaman kendiliğinden geçer.",
    "whatsapp_koptu": "Firmayla görüşüp numarayı yeniden bağlatın.",
    "icmal_gonderilemedi": "Firmanın panelinden \"Gün sonu icmalini şimdi hazırla\" ile elle göndermeyi dene.",
    "takilan_onarilamadi": "Programda düzeltme gerekiyor. Ayrıntı yönetim ekranında, Teknisyen bölümünde.",
}


class Teknisyen:
    KILIT = 7241001            # Postgres advisory lock anahtarı
    TUR_SINIRI_SN = 60
    DENEME_DAKIKA = (5, 30, 120)   # takılan mesaj: ilk yazılıştan bu kadar dakika sonra yeniden denenir
    EN_COK_DENEME = 4
    BEKLEME_SAAT = 24
    BILDIRIM_ARALIGI = timedelta(hours=6)
    SESSIZ = (23, 8)

    INCELEME_TAKILMA = timedelta(minutes=10)   # bu kadar süredir "sürüyor" görünen inceleme takılmış sayılır
    HABER_BEKLEME = timedelta(minutes=2)       # Telegram haberi incelemeyi en çok bu kadar bekler

    def __init__(self, kok, baglamlar, ayar, telegram: Telegram | None = None, simdi=None, icmal=None,
                 surum: str | None = None, saat=time.monotonic, yz=None):
        self.kok, self.baglamlar, self.ayar = kok, baglamlar, ayar
        self.telegram = telegram
        self.tz = ZoneInfo(ayar.SAAT_DILIMI)
        self._simdi = simdi or (lambda: datetime.now(self.tz))
        self.icmal = icmal          # gün sonu raporunu bir kez daha deneyen işlev: icmal(baglam)
        self.yz = yz                # hata bildirimi teşhisi (yapay zeka; yoksa kural)
        self.webhook_adresi = None  # firmanın botunun olması gereken mesaj adresi: webhook_adresi(firma)
        self.webhook_yenile = None  # botun mesaj adresini yeniden kuran onarım: webhook_yenile(firma)
        self.cevap_ilet = None      # yeniden işlenen mesajın cevabını kanala göre gönderen işlev: cevap_ilet(b, tel, cevaplar)
        self.surum = surum if surum is not None else surum_kimligi()
        self._saat = saat
        self._kilit = threading.Lock()
        self._haber_kilidi = threading.Lock()
        self._acilis = self._simdi()
        self._log_son_id: dict = {}
        self._sessizdi = False
        self._db_bildirim = None
        self.son_tur: dict | None = None
        self.son_basarili_tur: str | None = None   # bütün kontrolleri tamamlanan son tur
        self._baglantilar: dict[str, dict] = {}    # firma -> botun son denetim sonucu (bellekte; açılışta ilk tur doldurur)

    # ------------------------------------------------------------ yardımcılar
    def sessiz_mi(self, an: datetime) -> bool:
        bas, bit = self.SESSIZ
        return an.hour >= bas or an.hour < bit

    def _tarih(self, yazi: str) -> datetime:
        return datetime.fromisoformat(yazi).replace(tzinfo=self.tz)

    def _depolar(self) -> list:
        """Sistem görünümü + bütün aktif firmaların görünümleri."""
        depolar = [self.kok] if not self.kok.firma_id else []   # tek firmalı kurulumda kök, firmanın kendisidir
        return depolar + [self.baglamlar.al(fid).depo for fid in self.baglamlar.aktif_firmalar()]

    def _kendi_hatasi(self, ad: str, e: Exception, an) -> None:
        hata_kaydet(self.kok, an, exc=e, nerede="teknisyen")
        self.kok.log("teknisyen", {"kontrol": ad}, None, hata=f"{type(e).__name__}: {e}")

    # ------------------------------------------------------------ bot bağlantısının son denetim sonucu
    def baglanti_yaz(self, f: dict, durum: str, aciklama: str, an=None) -> dict:
        """Tur ve yönetim ekranındaki elle kontrol aynı kaydı günceller. Bulgu ve bildirimleri etkilemez."""
        an = an or self._simdi()
        eski = self._baglantilar.get(f["id"]) or {}
        if eski.get("bot") != f.get("telegram_bot_adi"):
            eski = {}
        yazi = _an_yazi(an)
        self._baglantilar[f["id"]] = {"bot": f.get("telegram_bot_adi"), "durum": durum, "aciklama": aciklama, "zaman": yazi,
                                      "son_basarili": yazi if durum == "calisiyor" else eski.get("son_basarili")}
        return self.baglanti(f)

    def baglanti(self, f: dict, an=None) -> dict:
        """Firmanın bot bağlantısı: bagli_degil | denetlenmedi | calisiyor | sorunlu | ulasilamadi. Hiç bakılmamış ya da
        eskimiş sonuç "çalışıyor" görünmez."""
        bos = {"zaman": None, "son_basarili": None}
        if not (f.get("telegram_bot_adi") and f.get("telegram_bot_gizli")):
            return {"durum": "bagli_degil", "aciklama": "Bağlı bir Telegram botu yok.", **bos}
        r = self._baglantilar.get(f["id"])
        if not r or r["bot"] != f["telegram_bot_adi"]:
            return {"durum": "denetlenmedi", "aciklama": "Bu bot henüz denetlenmedi.", **bos}
        v = {a: r[a] for a in ("durum", "aciklama", "zaman", "son_basarili")}
        if (an or self._simdi()) - self._tarih(r["zaman"]) > BAGLANTI_ESKI:
            v.update(durum="denetlenmedi", aciklama="Son kontrolün üzerinden yarım saatten fazla geçti.")
        return v

    # ------------------------------------------------------------ tur
    def tur(self) -> dict:
        if not self._kilit.acquire(blocking=False):
            return {"atlandi": "tur zaten sürüyor"}
        try:
            return self._tur()
        finally:
            self._kilit.release()

    def _tur(self) -> dict:
        an = self._simdi()
        bas = self._saat()
        sonuc = {"tarih": _an_yazi(an), "kontroller": {}, "yarim": False}
        try:
            self.kok.saglik()
        except Exception as e:
            sonuc["kontroller"]["veritabani"] = "yanıt yok"
            self._veritabani_yanitsiz(an, e)
            self.son_tur = sonuc
            return sonuc
        self._veritabani_dondu(an)
        sonuc["kontroller"]["veritabani"] = "tamam"
        try:
            kilit = self.kok.tur_kilidi_al(self.KILIT)
        except Exception as e:   # kilit alınamadıysa tur yine koşar (normalde tek örnek var); hata kayda düşer
            self._kendi_hatasi("tur_kilidi", e, an)
            kilit = True
        if not kilit:
            sonuc["atlandi"] = "başka bir örnek turda"
            self.son_tur = sonuc
            return sonuc
        try:
            gorevler = [("sistem_kaydi", lambda: self._log_tara(self.kok, an))]
            for fid in self.baglamlar.aktif_firmalar():
                gorevler += [(f"{fid}:eksikler", lambda fid=fid: self.eksikleri_denetle(self.baglamlar.al(fid), an)),
                             (f"{fid}:kayit", lambda fid=fid: self._log_tara(self.baglamlar.al(fid).depo, an)),
                             (f"{fid}:icmal", lambda fid=fid: self._icmal_denetle(self.baglamlar.al(fid), an)),
                             (f"{fid}:takilan", lambda fid=fid: self._takilanlari_isle(self.baglamlar.al(fid), an, bas)),
                             (f"{fid}:bildirim", lambda fid=fid: self.bildirimleri_incele(self.baglamlar.al(fid), an))]
            gorevler.append(("eskiyen", lambda: self._eskiyenleri_kapat(an)))
            for ad, is_ in gorevler:
                if self._saat() - bas > self.TUR_SINIRI_SN:
                    sonuc["yarim"] = True  # kalanlar sonraki tura
                    break
                try:
                    is_()
                    sonuc["kontroller"][ad] = "tamam"
                except Exception as e:
                    sonuc["kontroller"][ad] = "hata"
                    self._kendi_hatasi(ad, e, an)
            try:
                self._bildir(an)
            except Exception as e:
                self._kendi_hatasi("bildirim", e, an)
            try:
                self.hata_haberleri(an)
            except Exception as e:
                self._kendi_hatasi("hata_haberleri", e, an)
        finally:
            try:
                self.kok.tur_kilidi_birak(self.KILIT)
            except Exception:
                pass
        sonuc["sure_ms"] = int((self._saat() - bas) * 1000)
        self.son_tur = sonuc
        if not sonuc["yarim"] and all(x == "tamam" for x in sonuc["kontroller"].values()):
            self.son_basarili_tur = sonuc["tarih"]
        return sonuc

    # ------------------------------------------------------------ veritabanı
    def _veritabani_yanitsiz(self, an, e) -> None:
        print(f"[teknisyen] veritabanı yanıt vermiyor: {type(e).__name__}", flush=True)
        if not (self.telegram and self.telegram.hazir) or self.sessiz_mi(an):
            return
        if self._db_bildirim and an - self._db_bildirim < self.BILDIRIM_ARALIGI:
            return
        try:
            self.telegram.gonder("Teknisyen\nSipariş asistanının veritabanı cevap vermiyor. Bayi mesajları işlenemiyor.\n"
                                 "Senden: Railway'de veritabanının durumuna bak.")
            self._db_bildirim = an
        except Exception as e2:
            print(f"[teknisyen] Telegram gönderilemedi: {type(e2).__name__}", flush=True)

    def _veritabani_dondu(self, an) -> None:
        if self._db_bildirim is None:
            return
        self._db_bildirim = None
        if self.telegram and self.telegram.hazir and not self.sessiz_mi(an):
            try:
                self.telegram.gonder("Teknisyen\nVeritabanı yeniden cevap veriyor. Sipariş hattı çalışıyor.")
            except Exception:
                pass

    # ------------------------------------------------------------ firma eksikleri
    def eksikleri_denetle(self, b, an=None) -> list[dict]:
        """Firmanın eksiklerini denetler, bulguları günceller (düzelen kalkar). Açık eksikleri döner."""
        an = an or self._simdi()
        yazi = _an_yazi(an)
        acik = {r["iz"]: r for r in b.depo.bulgular(durum="acik", sinif="firma_eksigi")}
        sonuc = []
        for tur, (denetim, yer, yer_adi) in FIRMA_EKSIKLERI.items():
            iz = _eksik_izi(tur)
            try:
                aciklama = denetim(self, b, an)
            except Exception as e:
                self._kendi_hatasi(f"{b.firma_id}:{tur}", e, an)
                continue
            if aciklama:
                r = b.depo.bulgu_yaz(iz, "firma_eksigi", tur, aciklama, yazi, duzeltme_yeri=yer, artir=False)
                sonuc.append({"tur": tur, "aciklama": aciklama, "yer": yer, "yer_adi": yer_adi, "ilk": r["ilk_gorulme"]})
            elif iz in acik:
                if b.depo.bulgu_kapat(acik[iz]["id"], yazi):
                    b.depo.log("teknisyen_onarim", {"tur": "eksik_kalkti", "eksik": tur}, "uyarı kalktı")
        return sonuc

    def firma_uyarilari(self, b) -> list[dict]:
        """Panel açıldığında: denetimi o an koşar, firmanın açık eksiklerini döner."""
        return self.eksikleri_denetle(b, self._simdi())

    # ------------------------------------------------------------ sistem kaydındaki hatalar
    def _log_tara(self, depo, an) -> None:
        anahtar = depo.firma_id
        alt = _an_yazi(self._acilis - timedelta(minutes=10))
        for r in depo.log_hatalari(self._log_son_id.get(anahtar, 0), alt):
            self._log_son_id[anahtar] = max(self._log_son_id.get(anahtar, 0), int(r["id"]))
            if r["adim"] in BILINEN_ADIMLAR:
                continue
            ilk = str(r["hata"] or "").splitlines()[0] if r["hata"] else ""
            tur, _, mesaj = ilk.partition(":")
            if not re.fullmatch(r"[A-Za-z_][\w.]{0,60}", tur.strip()):
                tur, mesaj = "Hata", ilk
            hata_kaydet(depo, an, tur=tur.strip(), mesaj=mesaj.strip(), nerede=r["adim"])

    # ------------------------------------------------------------ kaçan gün sonu raporu
    def _icmal_denetle(self, b, an) -> None:
        if not self.icmal:
            return
        gun = an.strftime("%Y-%m-%d")
        saat = b.katalog.ayar_degeri("icmal_saati", "18:30")
        try:
            hh, mm = (int(x) for x in saat.split(":")[:2])
        except ValueError:
            return
        if an < an.replace(hour=hh, minute=mm, second=0, microsecond=0) + timedelta(minutes=10):
            return
        iz = "icmal_kacti"
        if b.depo.log_var_mi("icmal", gun):
            return
        if not [s for s in b.depo.siparisler(gun=gun) if not s["durum"].startswith("iptal")]:
            return
        aciklama = "Bugünün gün sonu raporu gönderilemedi."
        if b.depo.log_var_mi("teknisyen_icmal", gun):
            b.depo.bulgu_yaz(iz, "sistem", "icmal_gonderilemedi", aciklama, _an_yazi(an), artir=False)
            return
        b.depo.log("teknisyen_icmal", gun, "yeniden deneniyor")
        try:
            self.icmal(b)
        except Exception as e:
            hata_kaydet(b.depo, an, exc=e, nerede="icmal")
        if b.depo.log_var_mi("icmal", gun):
            b.depo.log("teknisyen_onarim", {"tur": "icmal", "gun": gun}, "rapor gönderildi")
        else:
            b.depo.bulgu_yaz(iz, "sistem", "icmal_gonderilemedi", aciklama, _an_yazi(an), artir=False)

    # ------------------------------------------------------------ takılan mesajlar
    def _takilanlari_isle(self, b, an, bas) -> None:
        yazi = _an_yazi(an)
        for t in b.depo.takilanlar("bekliyor"):
            if self._saat() - bas > self.TUR_SINIRI_SN:
                return
            tarih = self._tarih(t["tarih"])
            if an - tarih > timedelta(hours=self.BEKLEME_SAAT):
                b.depo.takilan_guncelle(t["id"], yazi, durum="atlandi", sebep="süre doldu")
                continue
            vakit = bool(t["sonraki_deneme"]) and t["sonraki_deneme"] <= yazi
            yeni_surum = bool(t["son_surum"]) and t["son_surum"] != self.surum and t["deneme_sayisi"] < self.EN_COK_DENEME
            if not (vakit or yeni_surum) or not b.depo.takilan_sahiplen(t["id"], yazi):
                continue
            n = t["deneme_sayisi"] + 1
            try:
                cevaplar = b.asistan.yeniden_isle(t["telefon"], t["metin"])
            except Exception as e:
                hata_kaydet(b.depo, an, exc=e, nerede="mesaj_isle", artir=False)
                if n >= self.EN_COK_DENEME:
                    b.depo.takilan_guncelle(t["id"], yazi, durum="atlandi", sebep="onarılamadı", deneme_sayisi=n,
                                            sonraki_deneme=None, son_surum=self.surum)
                    continue
                sonraki = (_an_yazi(tarih + timedelta(minutes=self.DENEME_DAKIKA[n])) if n < len(self.DENEME_DAKIKA) else None)
                b.depo.takilan_guncelle(t["id"], yazi, durum="bekliyor", deneme_sayisi=n, sonraki_deneme=sonraki,
                                        son_surum=self.surum)
                if sonraki is None:
                    b.depo.bulgu_yaz(f"takilan:{t['iz']}", "sistem", "takilan_onarilamadi",
                                     "Hata yüzünden cevapsız kalan bayi mesajı üç denemede de işlenemedi.", yazi)
                continue
            b.depo.takilan_guncelle(t["id"], yazi, durum="yeniden_islendi", deneme_sayisi=n, sonraki_deneme=None,
                                    son_surum=self.surum)
            b.depo.log("teknisyen_onarim", {"tur": "takilan_mesaj", "takilan": t["id"]}, "yeniden işlendi")
            for r in b.depo.bulgular(durum="acik"):
                if r["iz"] in (t["iz"], f"takilan:{t['iz']}"):
                    b.depo.bulgu_kapat(r["id"], yazi)
            try:
                if self.cevap_ilet:
                    self.cevap_ilet(b, t["telefon"], cevaplar)
                else:
                    b.postaci.ilet(cevaplar)
            except Exception as e:
                hata_kaydet(b.depo, an, exc=e, nerede="taslak_gonder")

    # ------------------------------------------------------------ eskiyen bulgular
    def _eskiyenleri_kapat(self, an) -> None:
        """24 saattir görülmeyen hata bulgusu düzelmiş sayılır (eksikler kendi denetimiyle kapanır)."""
        sinir = _an_yazi(an - timedelta(hours=24))
        yazi = _an_yazi(an)
        for depo in self._depolar():
            for r in depo.bulgular(durum="acik"):
                if r["sinif"] != "firma_eksigi" and r["son_gorulme"] < sinir:
                    depo.bulgu_kapat(r["id"], yazi)

    # ------------------------------------------------------------ Telegram
    @staticmethod
    def bildirilecek_mi(r: dict) -> bool:
        if r["sinif"] in ("kod_hatasi", "gecici_dis"):
            return True
        return r["tur"] in TELEGRAMA_GIDEN_EKSIK or r["tur"] in BILDIRILEN_SISTEM

    def _bildir(self, an) -> None:
        if not (self.telegram and self.telegram.hazir):
            return
        if self.sessiz_mi(an):
            self._sessizdi = True
            return
        ogeler = []
        for depo in self._depolar():
            for r in depo.bulgular(durum="acik"):
                if not self.bildirilecek_mi(r):
                    continue
                if r["son_bildirim"] is None or (r["sayi"] > r["bildirilen_sayi"]
                                                 and an - self._tarih(r["son_bildirim"]) >= self.BILDIRIM_ARALIGI):
                    ogeler.append((depo, r))
        if not ogeler:
            self._sessizdi = False
            return
        metin = self._metin(ogeler, sabah=self._sessizdi)
        try:
            self.telegram.gonder(metin)
        except Exception as e:
            self.kok.log("teknisyen_telegram", {"oge": len(ogeler)}, None, hata=f"{type(e).__name__}: {e}")
            return
        yazi = _an_yazi(an)
        for depo, r in ogeler:
            depo.bulgu_bildirildi(r["id"], yazi, r["sayi"])
        self._sessizdi = False

    # ------------------------------------------------------------ firmaların panelden yazdığı hata bildirimleri
    def hata_haberleri(self, an=None) -> int:
        """Haberi henüz gitmemiş firma hata bildirimlerini Telegram'dan tek mesajda yollar; gidenlerin sayısını döner.
        Sessiz saatte bekler, ilk sessiz olmayan tur toplu yollar. Telegram ayarlı değilse bir şey yapmaz (bildirimler
        yönetim ekranında durur). Her bildirim veritabanında koşullu sahiplenilir: iki örnek aynı anda çalışsa da haber bir kez gider."""
        from .hata_bildirimi import haber_metni
        if not (self.telegram and self.telegram.hazir):
            return 0
        an = an or self._simdi()
        if self.sessiz_mi(an):
            return 0
        with self._haber_kilidi:
            ogeler = []
            for depo in self._depolar():
                if not depo.firma_id:
                    continue
                for r in depo.hata_haberi_bekleyenler():
                    incelendi = r.get("inceleme_durumu") not in (None, "suruyor")
                    if not incelendi and an - self._tarih(r["olusturma"]) < self.HABER_BEKLEME:
                        continue   # teknisyen inceliyor: haber sonucuyla birlikte gider
                    if depo.hata_haberi_sahiplen(r["id"]):
                        ogeler.append((depo, r))
            if not ogeler:
                return 0
            sabah = any(self.sessiz_mi(self._tarih(r["olusturma"])) for _, r in ogeler)
            metin = haber_metni([(self._firma_adi(d), r) for d, r in ogeler], getattr(self.ayar, "PANEL_ADRESI", ""), sabah=sabah)
            try:
                self.telegram.gonder(metin)
            except Exception as e:
                for d, r in ogeler:
                    d.hata_haberi_geri_al(r["id"])   # sonraki tur yeniden dener
                self.kok.log("teknisyen_telegram", {"hata_bildirimi": len(ogeler)}, None, hata=f"{type(e).__name__}: {e}")
                return 0
            return len(ogeler)

    # ------------------------------------------------------------ hata bildirimini anla, onar, kapat
    def bildirimleri_incele(self, b, an=None) -> int:
        """Firmanın incelenmemiş (ya da incelemesi takılmış) yeni bildirimleri."""
        an = an or self._simdi()
        n = 0
        for r in b.depo.incelenecek_bildirimler(_an_yazi(an - self.INCELEME_TAKILMA)):
            if self.bildirimi_incele(b, r["id"], an):
                n += 1
        return n

    def bildirimi_incele(self, b, bildirim_id: int, an=None) -> dict | None:
        """Gerçekleri toplar, yapay zekayla (yoksa kuralla) teşhis koyar, ön koşulu tutan onarımları yapar ve doğrular.
        Onarımlar tuttuysa ya da gerçekle doğrulanan firma tarafı sebepse bildirimi kapatır ve firmaya yazar; değilse
        "inceleniyor"a alıp cevap önerisini yöneticiye bırakır. Sahiplenme koşulludur: iki örnekte bir kez."""
        from . import hata_bildirimi, teshis
        an = an or self._simdi()
        yazi = _an_yazi(an)
        if not b.depo.inceleme_sahiplen(bildirim_id, yazi, _an_yazi(an - self.INCELEME_TAKILMA)):
            return None
        bas = self._saat()
        inc: dict = {}
        try:
            r = b.depo.hata_bildirimi_al(bildirim_id)
            if not r or r["durum"] != "yeni":
                b.depo.inceleme_yaz(bildirim_id, "atlandi", {"neden": "bildirim artık yeni değil"}, yazi)
                return None
            top = teshis.gercekleri_topla(self, b, r, an)
            g, ic = top["gercekler"], top["ic"]
            t = None
            if self.yz is not None and getattr(self.yz, "hazir", False):
                try:
                    t = teshis.yz_teshisi(self.yz, r, g)
                    inc["kaynak"] = "yapay_zeka"
                except Exception as e:
                    inc["yz_hatasi"] = type(e).__name__
            if t is None:
                t = teshis.kural_teshisi(g)
                inc["kaynak"] = "kural"
            inc.update(teshis=t, gercekler=g)
            sonuclar = []
            for e in dict.fromkeys(t.get("eylemler") or []):
                neden = teshis.on_kosul(e, g)
                if neden:
                    sonuclar.append({"eylem": e, "sonuc": "atlandi", "neden": neden})
                    continue
                try:
                    tamam, ayrinti = self._onar(e, b, ic, an)
                except Exception as ex:
                    hata_kaydet(b.depo, an, exc=ex, nerede="teknisyen")
                    tamam, ayrinti = False, type(ex).__name__
                sonuclar.append({"eylem": e, "sonuc": "tamam" if tamam else "olmadi", "ayrinti": ayrinti})
            inc["eylemler"] = sonuclar
            yapilan = [s for s in sonuclar if s["sonuc"] != "atlandi"]
            if yapilan:
                kapat = all(s["sonuc"] == "tamam" for s in yapilan)
            else:
                kapat = (t["sebep"] in teshis.FIRMA_TARAFI and t.get("guven") == "yuksek"
                         and teshis.firma_tarafi_dogru(t["sebep"], g))
            cevap = " ".join(str(t.get("firmaya_cevap") or "").split())[:hata_bildirimi.NOT_SINIRI] \
                or "Bildiriminizi inceledik ve gereğini yaptık."
            yazi2 = _an_yazi(self._simdi())
            if kapat:
                y = b.depo.hata_bildirimi_guncelle(bildirim_id, yazi2, eski_durum="yeni", durum="cozuldu", firmaya_cevap=cevap,
                                                   firma_okudu=0, cozum_tarihi=yazi2)
                inc["karar"] = "kapatti" if y else "yonetici_ilgilendi"
                if y:
                    b.depo.log("hata_bildirimi_islem", {"id": bildirim_id, "yonetici": "teknisyen", "eski": "yeni"},
                               {"durum": "cozuldu", "cevap": True, "not": False})
                    try:
                        inc["firmaya_mesaj"] = hata_bildirimi.cevabi_gonder(b, y)
                    except Exception as e:
                        hata_kaydet(b.depo, an, exc=e, nerede="taslak_gonder")
                        inc["firmaya_mesaj"] = "hata"
            else:
                y = b.depo.hata_bildirimi_guncelle(bildirim_id, yazi2, eski_durum="yeni", durum="inceleniyor")
                inc["karar"] = "birakti" if y else "yonetici_ilgilendi"
                inc["oneri"] = cevap
                if y:
                    b.depo.log("hata_bildirimi_islem", {"id": bildirim_id, "yonetici": "teknisyen", "eski": "yeni"},
                               {"durum": "inceleniyor", "cevap": False, "not": False})
            inc["sure_ms"] = int((self._saat() - bas) * 1000)
            b.depo.inceleme_yaz(bildirim_id, "tamam", inc, yazi2)
            return inc
        except Exception as e:
            hata_kaydet(b.depo, an, exc=e, nerede="teknisyen")
            inc["hata"] = type(e).__name__
            b.depo.inceleme_yaz(bildirim_id, "hata", inc, yazi)
            return inc

    def _onar(self, eylem: str, b, ic: dict, an) -> tuple[bool, str]:
        """Tek onarım ve doğrulaması. (tuttu mu, kısa ayrıntı)."""
        if eylem == "webhook_yenile":
            if not (self.webhook_yenile and isinstance(b.postaci.gonderici, TelegramGonderici)):
                return False, "onarım yolu yok"
            f = self.kok.firma_al(b.firma_id) or {}
            once = an.timestamp()
            self.webhook_yenile(f)
            d = telegram_webhook_durumu(b.postaci.gonderici.anahtar)
            beklenen = self.webhook_adresi(f) if self.webhook_adresi else d.get("url")
            son = d.get("last_error_date")
            tuttu = bool(d.get("url")) and d.get("url") == beklenen and (not son or float(son) < once)
            return tuttu, "adres yerinde" if tuttu else "adres yenilendi ama hata sürüyor"
        if eylem == "gonderilemeyenleri_yeniden_gonder":
            ids = ic.get("taslaklar") or []
            gitti = sum(1 for i in ids if b.postaci.taslak_gonder(i).get("durum") == "gonderildi")
            return bool(ids) and gitti == len(ids), f"{gitti}/{len(ids)} mesaj gitti"
        if eylem == "takilanlari_yeniden_isle":
            ids = ic.get("takilanlar") or []
            yazi = _an_yazi(an)
            for i in ids:
                b.depo.takilan_guncelle(i, yazi, sonraki_deneme=yazi)
            self._takilanlari_isle(b, an, self._saat())
            durum = {x["id"]: x["durum"] for x in b.depo.takilanlar()}
            tamam = sum(1 for i in ids if durum.get(i) == "yeniden_islendi")
            return bool(ids) and tamam == len(ids), f"{tamam}/{len(ids)} mesaj işlendi"
        return False, "bilinmeyen onarım"

    def _firma_adi(self, depo) -> str:
        if not depo.firma_id:
            return "Sistem"
        try:
            return self.baglamlar.al(depo.firma_id).katalog.ayar_degeri("firma_adi", "") or depo.firma_id
        except Exception:
            return depo.firma_id

    def _metin(self, ogeler, sabah: bool) -> str:
        satirlar = ["Teknisyen" + (" · sabah özeti (gece biriktirdiklerim)" if sabah else "")]
        for i, (depo, r) in enumerate(ogeler, 1):
            anahtar = r["tur"] if r["tur"] in YAPILAN else r["sinif"]
            satirlar.append(f"\n{i}) {self._firma_adi(depo)}: {r['sade_aciklama']}")
            if r["son_bildirim"] is None:
                if r["sayi"] > 1:
                    satirlar.append(f"{r['sayi']} kez oldu.")
            else:
                satirlar.append(f"Son haberden beri {r['sayi'] - r['bildirilen_sayi']} kez daha oldu (toplam {r['sayi']}).")
            if depo.firma_id and r["sinif"] in ("kod_hatasi", "gecici_dis"):
                bekleyen = [t for t in depo.takilanlar() if t["iz"] == r["iz"]]
                bayi = len({t["telefon"] for t in bekleyen})
                if bayi:
                    satirlar.append(f"Etkilenen bayi: {bayi}.")
                if any(t["durum"] == "bekliyor" for t in bekleyen):
                    satirlar.append("Yaptığım: Cevapsız kalan mesajları bekletiyorum; 5 dakika, 30 dakika ve 2 saat sonra yeniden deneyeceğim.")
                else:
                    satirlar.append("Yaptığım: " + YAPILAN[anahtar])
            else:
                satirlar.append("Yaptığım: " + YAPILAN.get(anahtar, "Kaydettim."))
            satirlar.append("Senden: " + BEKLENEN.get(anahtar, BEKLENEN["kod_hatasi"]))
        return maskele("\n".join(satirlar))

    # ------------------------------------------------------------ yönetim ekranı
    def ozet(self) -> dict:
        an = self._simdi()
        alt = _an_yazi(an - timedelta(hours=24))
        bulgular, takilan, duzeltilen = [], [], []
        for depo in self._depolar():
            ad = self._firma_adi(depo)
            for r in depo.bulgular(limit=100):
                if r["durum"] == "acik" or (r["kapandi"] or "") >= alt:
                    bulgular.append({"firma": ad, "firma_id": depo.firma_id, "sinif": r["sinif"], "tur": r["tur"],
                                     "aciklama": r["sade_aciklama"], "sayi": r["sayi"], "ilk": r["ilk_gorulme"],
                                     "son": r["son_gorulme"], "durum": r["durum"], "bildirildi": r["son_bildirim"],
                                     "ayrinti": r["ornek_iz"]})
            if depo.firma_id:
                sayim = depo.takilan_sayilari()
                if sayim:
                    takilan.append({"firma": ad, **sayim})
                for r in depo.log_kayitlari("teknisyen_onarim", alt):
                    duzeltilen.append({"firma": ad, "tarih": r["tarih"], "ne": r["girdi"], "sonuc": r["cikti"]})
        bulgular.sort(key=lambda x: x["son"], reverse=True)
        bulgular.sort(key=lambda x: x["durum"] != "acik")  # önce açıklar, her grupta en yeni üstte
        return {"son_tur": self.son_tur, "son_basarili_tur": self.son_basarili_tur, "telegram": bool(self.telegram and self.telegram.hazir),
                "bulgular": bulgular, "takilan": takilan, "duzeltilen": sorted(duzeltilen, key=lambda x: x["tarih"], reverse=True)}
