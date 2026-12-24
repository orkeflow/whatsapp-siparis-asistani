"""Telegram kanalı: her firmanın kendi botu (BotFather'dan açılır, firmanın adını taşır).

Bayi botu bir kez başlatır ve "Numaramı paylaş" düğmesiyle kendi numarasını paylaşır. Numara firmanın bayi
listesindeyse (ya da gün sonu raporunun gittiği numaraysa) Telegram hesabı o telefona bağlanır. Sonrası WhatsApp'takiyle
aynıdır: sipariş akışı bayiyi yine telefon numarasıyla tanır, düğmeler Telegram'ın mesaj altı düğmeleriyle gelir.

Bot anahtarı hiçbir log satırına, hata metnine ya da cevaba yazılmaz (adres içinde geçtiği için hata metninden silinir).
"""
from __future__ import annotations

import re

import httpx

from . import mesajlasma
from .mesajlasma import GonderimHatasi

API = "https://api.telegram.org"
METIN_SINIRI = 4096
DUGME_VERISI_SINIRI = 64            # callback_data en fazla 64 bayt
ANAHTAR_BICIMI = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,60}$")
GUNCELLEME_TURLERI = ["message", "callback_query"]

BOT_BASLATILMADI = "Alıcı Telegram botunu henüz başlatmadı"
BOT_UYARISI = (f"{BOT_BASLATILMADI}. Alıcı botu açıp numarasını paylaşınca \"Gönder\" ile yeniden gönderebilirsiniz.")
PAYLAS_DUGMESI = "📱 Numaramı paylaş"


class BotBaslatilmadi(GonderimHatasi):
    def __init__(self):
        super().__init__(BOT_UYARISI)
        self.bot_baslatilmadi = True


def _istek(anahtar: str, yontem: str, govde: dict | None = None, zaman: float = 20) -> object:
    try:
        r = httpx.post(f"{API}/bot{anahtar}/{yontem}", json=govde or {}, timeout=zaman)
    except httpx.HTTPError as e:
        # httpx hata metni adresi (dolayısıyla anahtarı) içerebilir; tür korunur (geçici hata yeniden denenir)
        metin = str(e).replace(anahtar, "***")
        try:
            yeni = type(e)(metin)
        except TypeError:
            yeni = GonderimHatasi(f"Telegram bağlantı hatası: {type(e).__name__}")
        raise yeni from None
    try:
        v = r.json()
    except ValueError:
        v = {}
    if r.status_code >= 300 or not v.get("ok"):
        aciklama = str(v.get("description") or "").replace(anahtar, "***")[:200]
        raise GonderimHatasi(f"Telegram {r.status_code}: {aciklama}", r.status_code)
    return v.get("result")


def parcala(metin: str, sinir: int = METIN_SINIRI) -> list[str]:
    """Uzun metni satır sonlarından bölerek parçalar."""
    metin = metin or ""
    parcalar = []
    while len(metin) > sinir:
        kes = metin.rfind("\n", 0, sinir)
        kes = kes if kes > sinir // 2 else sinir
        parcalar.append(metin[:kes].rstrip())
        metin = metin[kes:].lstrip("\n")
    parcalar.append(metin)
    return parcalar


def klavye(butonlar: dict | None) -> dict | None:
    """Asistanın düğmelerini (WhatsApp'taki düğme/liste) Telegram'ın mesaj altı düğmelerine çevirir.
    Düğmenin kimliği aynen geri gelir; sipariş akışı aynı cevabı alır."""
    sigar = lambda s: len(str(s.get("id", "")).encode()) <= DUGME_VERISI_SINIRI
    secenekler = [s for s in (butonlar or {}).get("secenekler") or [] if sigar(s)]
    # menü satırları (yalnız Telegram): [[{"id", "baslik"}, ...], ...] seçeneklerin altına eklenir
    def menu_dugmesi(d):
        if d.get("url"):   # bağlantı düğmesi (ör. "Panelde aç")
            return {"text": d["baslik"][:64], "url": d["url"]}
        return {"text": d["baslik"][:64], "callback_data": str(d["id"])}
    ek = [[menu_dugmesi(d) for d in satir if d.get("url") or sigar(d)]
          for satir in (butonlar or {}).get("satirlar") or []]
    ek = [satir for satir in ek if satir]
    if not secenekler:
        return {"inline_keyboard": ek} if ek else None
    def yazi(s):
        # WhatsApp listesinde başlık 24 harfe kısaltılır, tam ad açıklamadadır; Telegram'da tam ad gösterilir
        a = (s.get("aciklama") or "").strip()
        return (f"{s['id']}) {a}" if a and str(s["id"]).isdigit() else s["baslik"])[:64]
    if butonlar.get("tur") == "liste" or len(secenekler) > 3:
        satirlar = [[{"text": yazi(s), "callback_data": str(s["id"])}] for s in secenekler]
    else:
        satirlar = [[{"text": yazi(s), "callback_data": str(s["id"])} for s in secenekler]]
    return {"inline_keyboard": satirlar + ek}


def paylas_klavyesi() -> dict:
    return {"keyboard": [[{"text": PAYLAS_DUGMESI, "request_contact": True}]], "resize_keyboard": True, "one_time_keyboard": True}


KLAVYEYI_KALDIR = {"remove_keyboard": True}
MENU_YAZISI = "🏠 Menü"
# ekranın altında hep duran tek düğme: bayi hangi mesajın altında olursa olsun menüye döner
KALICI_KLAVYE = {"keyboard": [[{"text": MENU_YAZISI}]], "resize_keyboard": True, "is_persistent": True}


class TelegramGonderici:
    """Firmanın botundan gönderir. alici = bayinin (ya da rapor alıcısının) telefonu; sohbet eşleşmeden bulunur."""

    def __init__(self, anahtar: str, depo):
        self.anahtar, self.depo = anahtar, depo

    def gonder(self, alici: str, metin: str, butonlar: dict | None = None) -> str:
        from .katalog import telefon_normalize
        sohbet = self.depo.telegram_sohbeti(telefon_normalize(alici))
        if not sohbet:
            raise BotBaslatilmadi()
        return self.sohbete_gonder(sohbet, metin, klavye(butonlar))

    def sohbete_gonder(self, sohbet: str, metin: str, isaret: dict | None = None) -> str:
        """Mesajı (gerekirse parçalara bölerek) gönderir; düğmeler son parçaya eklenir. İlk parçanın kimliğini döner."""
        parcalar = parcala(metin)
        kimlikler = []
        for i, p in enumerate(parcalar):
            govde = {"chat_id": sohbet, "text": p, "disable_web_page_preview": True}
            if isaret and i == len(parcalar) - 1:
                govde["reply_markup"] = isaret
            try:
                kimlikler.append(self._dene("sendMessage", govde))
            except Exception as e:
                if i == 0:
                    raise
                # baştaki parça gitti: geçici hata sayılmaz, yoksa yeniden denemede baştan gönderilir
                raise GonderimHatasi(f"Mesajın yalnız bir kısmı gitti: {type(e).__name__}") from e
        return kimlikler[0]

    def foto_gonder(self, sohbet: str, dosya: str, metin: str = "") -> str:
        """Aynı bota gelmiş fotoğrafı kimliğiyle iletir (dosya indirilmez)."""
        return self._dene("sendPhoto", {"chat_id": sohbet, "photo": dosya, "caption": metin[:1000]})

    def duzenle(self, sohbet: str, mesaj_no: str, metin: str, isaret: dict | None = None) -> None:
        """Düğmeye basılan mesajın yerine yeni ekranı yazar (sohbet menüyle dolmaz). Yazılamazsa yeni mesaj gönderilir."""
        govde = {"chat_id": sohbet, "message_id": int(mesaj_no), "text": parcala(metin)[0], "disable_web_page_preview": True}
        if isaret:
            govde["reply_markup"] = isaret
        try:
            self._gonder("editMessageText", govde)
        except GonderimHatasi as e:
            if "not modified" in str(e):
                return   # aynı ekran: değişecek bir şey yok
            self.sohbete_gonder(sohbet, metin, isaret)

    def sablon_gonder(self, alici: str, tur: str, ozet: dict, yuk: str) -> str:
        raise GonderimHatasi("Telegram'da onaylı şablon yoktur")

    def geri_cagri_onayla(self, kimlik: str) -> None:
        """Düğmeye basılınca Telegram'daki bekleme işaretini kapatır. Hata önemsizdir."""
        try:
            self._gonder("answerCallbackQuery", {"callback_query_id": kimlik})
        except Exception:
            pass

    def _dene(self, yontem: str, govde: dict) -> str:
        bekle = mesajlasma.DENEME_BEKLEME_SN
        for deneme in range(len(bekle) + 1):
            try:
                return self._gonder(yontem, govde)
            except Exception as e:
                if deneme == len(bekle) or not mesajlasma.gecici_mi(e):
                    raise
                mesajlasma._uyku(bekle[deneme])

    def _gonder(self, yontem: str, govde: dict) -> str:
        r = _istek(self.anahtar, yontem, govde)
        return str((r or {}).get("message_id", "")) if isinstance(r, dict) else ""


# ------------------------------------------------------------------ bot kurulumu
def bot_bilgisi(anahtar: str) -> dict:
    """getMe: {"id", "username", "first_name"}."""
    return _istek(anahtar, "getMe", zaman=10) or {}


def webhook_kur(anahtar: str, adres: str, gizli: str, bekleyenleri_at: bool = True) -> None:
    """Botun mesaj adresini kurar. İlk bağlamada eski bekleyen mesajlar atılır; onarımda (bekleyenleri_at=False) bayinin
    cevapsız kalan mesajları korunur ve adres düzelince işlenir."""
    _istek(anahtar, "setWebhook", {"url": adres, "secret_token": gizli, "allowed_updates": GUNCELLEME_TURLERI,
                                   "drop_pending_updates": bekleyenleri_at}, zaman=15)


def komutlari_kur(anahtar: str) -> None:
    """Telegram'ın "Menü" listesinde /start = Ana menü görünür."""
    _istek(anahtar, "setMyCommands", {"commands": [{"command": "start", "description": "Ana menü"}]}, zaman=10)


def webhook_kaldir(anahtar: str) -> None:
    _istek(anahtar, "deleteWebhook", {"drop_pending_updates": False}, zaman=15)


def webhook_durumu(anahtar: str) -> dict:
    return _istek(anahtar, "getWebhookInfo", zaman=10) or {}


FOTO_SINIRI = 10 * 1024 * 1024


def foto_indir(anahtar: str, dosya: str) -> bytes:
    """Bota gelen fotoğrafın kendisi (panelde göstermek için). Adres anahtarı taşıdığından hata metnine yazılmaz."""
    yol = str((_istek(anahtar, "getFile", {"file_id": dosya}, zaman=15) or {}).get("file_path") or "")
    if not re.fullmatch(r"[\w./-]{1,200}", yol) or ".." in yol:
        raise GonderimHatasi("Fotoğraf bulunamadı")
    try:
        r = httpx.get(f"{API}/file/bot{anahtar}/{yol}", timeout=20)
    except httpx.HTTPError as e:
        raise GonderimHatasi(f"Fotoğraf indirilemedi: {type(e).__name__}") from None
    if r.status_code != 200 or len(r.content) > FOTO_SINIRI or not r.content.startswith((b"\xff\xd8", b"\x89PNG")):
        raise GonderimHatasi("Fotoğraf indirilemedi")
    return r.content


# ------------------------------------------------------------------ gelen
def gelen_guncelleme(u: dict) -> dict | None:
    """Telegram güncellemesini sade sözlüğe çevirir. Yalnız birebir (özel) sohbetler işlenir.
    tur: text | baslat | contact | interactive (düğme) | foto | diger (ses, belge...)."""
    if not isinstance(u, dict):
        return None
    mesaj_id = f"tg:{u.get('update_id', '')}"
    cq = u.get("callback_query")
    if isinstance(cq, dict):
        m = cq.get("message") or {}
        sohbet = m.get("chat") or {}
        if sohbet.get("type") != "private" or not cq.get("data"):
            return None
        return {"tur": "interactive", "metin": str(cq["data"]), "telegram_id": str((cq.get("from") or {}).get("id", "")),
                "sohbet_id": str(sohbet.get("id", "")), "mesaj_id": mesaj_id, "geri_cagri_id": str(cq.get("id", "")),
                "mesaj_no": str(m.get("message_id", "")), "mesaj_metni": str(m.get("text") or "")}
    m = u.get("message")
    if not isinstance(m, dict):
        return None
    sohbet = m.get("chat") or {}
    if sohbet.get("type") != "private":
        return None
    v = {"telegram_id": str((m.get("from") or {}).get("id", "")), "sohbet_id": str(sohbet.get("id", "")), "mesaj_id": mesaj_id,
         "metin": ""}
    if isinstance(m.get("contact"), dict):
        c = m["contact"]
        return {**v, "tur": "contact", "kisi_telefonu": str(c.get("phone_number") or ""), "kisi_id": str(c.get("user_id") or "")}
    metin = m.get("text")
    if isinstance(metin, str) and metin.strip():
        if metin.strip().split()[0].split("@")[0] == "/start":
            return {**v, "tur": "baslat"}
        return {**v, "tur": "text", "metin": metin}
    foto = m.get("photo")
    if isinstance(foto, list) and foto and isinstance(foto[-1], dict) and foto[-1].get("file_id"):   # sonuncusu en büyük boy
        return {**v, "tur": "foto", "foto": str(foto[-1]["file_id"]), "metin": str(m.get("caption") or "")}
    return {**v, "tur": "diger"}
