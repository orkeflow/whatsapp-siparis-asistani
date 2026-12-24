"""Mesaj gönderimi (WhatsApp; Telegram için bkz. telegram.py), gelen webhook'u çözme ve giden mesajların taslak/otomatik yönetimi."""
from __future__ import annotations

import hashlib
import hmac
import time

import httpx

from .sablonlar import SABLONLAR, sablon_govdesi


class GonderimHatasi(Exception):
    def __init__(self, mesaj: str, durum_kodu: int | None = None):
        super().__init__(mesaj)
        self.durum_kodu = durum_kodu
        # Meta 24 saat kuralı: alıcı son 24 saatte yazmadıysa yalnız onaylı şablon gider (Meta kodu 131047)
        self.pencere_kapali = "24-hour" in mesaj or "131047" in mesaj
        self.bot_baslatilmadi = False   # Telegram: alıcı botu henüz başlatmadı (bkz. telegram.BotBaslatilmadi)


# Geçici dış hata: bağlantı kurulamadı ya da servis "meşgulüm" dedi. Bu durumda mesaj karşıya ulaşmamıştır,
# yeniden denemek çift mesaj üretmez. Okuma zaman aşımı yeniden denenmez (mesaj gitmiş olabilir).
GECICI_KODLAR = (429, 502, 503, 504)
DENEME_BEKLEME_SN = (1.0, 2.0)   # en çok 3 deneme, artan bekleme
_uyku = time.sleep


def gecici_mi(e: Exception) -> bool:
    if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return True
    return isinstance(e, GonderimHatasi) and e.durum_kodu in GECICI_KODLAR


BAGLANTI_YOK = "Mesaj hattı (Telegram botu) henüz kurulmadı"
PENCERE_UYARISI = "Alıcı son 24 saatte hatta yazmadığı için WhatsApp düz mesaja izin vermedi"


DUGMELI_GOVDE_SINIRI = 1024  # WhatsApp: düğmeli mesajın gövdesi en fazla 1024 harf


def govdeler(alici: str, metin: str, butonlar: dict | None = None) -> list[dict]:
    """Gönderilecek Meta Cloud API gövdeleri. Düğmeli mesajın metni sığmazsa önce düz metin, ardından kısa düğmeli mesaj."""
    def duz(m):
        return {"messaging_product": "whatsapp", "to": alici, "type": "text", "text": {"preview_url": False, "body": m[:4000]}}

    secenekler = (butonlar or {}).get("secenekler") or []
    if not secenekler:
        return [duz(metin)]
    sonuc = []
    if len(metin) > DUGMELI_GOVDE_SINIRI:
        sonuc.append(duz(metin))
        metin = "Seçiminizi aşağıdan yapabilirsiniz."
    if butonlar.get("tur") == "liste":
        etkilesim = {"type": "list", "body": {"text": metin}, "action": {"button": "Seçenekler", "sections": [{
            "title": "Seçenekler", "rows": [{"id": s["id"], "title": s["baslik"][:24], "description": s.get("aciklama", "")[:72]}
                                            for s in secenekler[:10]]}]}}
    else:
        etkilesim = {"type": "button", "body": {"text": metin}, "action": {"buttons": [
            {"type": "reply", "reply": {"id": s["id"], "title": s["baslik"][:20]}} for s in secenekler[:3]]}}
    sonuc.append({"messaging_product": "whatsapp", "to": alici, "type": "interactive", "interactive": etkilesim})
    return sonuc


class _Gonderici:
    def __init__(self, ayar):
        self.ayar = ayar

    def gonder(self, alici: str, metin: str, butonlar: dict | None = None) -> str:
        """Mesajı (gerekirse iki parça) gönderir, ilk parçanın WhatsApp kimliğini döner."""
        return [self._dene(g) for g in govdeler(alici, metin, butonlar)][0]

    def sablon_gonder(self, alici: str, tur: str, ozet: dict, yuk: str) -> str:
        """Onaylı şablonla özet + "Detayı göster" düğmesi gönderir."""
        return self._dene(sablon_govdesi(alici, tur, ozet, yuk))

    def _dene(self, govde: dict) -> str:
        for deneme in range(len(DENEME_BEKLEME_SN) + 1):
            try:
                return self._gonder(govde)
            except Exception as e:
                if deneme == len(DENEME_BEKLEME_SN) or not gecici_mi(e):
                    raise
                _uyku(DENEME_BEKLEME_SN[deneme])


class MetaGonderici(_Gonderici):
    """Meta WhatsApp Cloud API ile metin ve düğmeli mesaj gönderir."""

    def _gonder(self, govde: dict) -> str:
        url = f"https://graph.facebook.com/{self.ayar.WHATSAPP_API_SURUM}/{self.ayar.WHATSAPP_PHONE_NUMBER_ID}/messages"
        r = httpx.post(url, timeout=20, headers={"Authorization": f"Bearer {self.ayar.WHATSAPP_TOKEN}"}, json=govde)
        if r.status_code >= 300:
            raise GonderimHatasi(f"Meta {r.status_code}: {r.text[:300]}", r.status_code)
        return r.json().get("messages", [{}])[0].get("id", "")


class KapsoGonderici(_Gonderici):
    """Kapso'nun Meta uyumlu kapısı: gövde Meta Cloud API ile aynı, kimlik X-API-Key başlığında.
    Çok firmalı yapıda her firma kendi numarasından gönderir (numara_id)."""

    ADRES = "https://api.kapso.ai/meta/whatsapp/v24.0"

    def __init__(self, ayar, numara_id: str | None = None):
        super().__init__(ayar)
        self.numara_id = numara_id or ayar.KAPSO_PHONE_NUMBER_ID

    def _gonder(self, govde: dict) -> str:
        r = httpx.post(f"{self.ADRES}/{self.numara_id}/messages", timeout=20,
                       headers={"X-API-Key": self.ayar.KAPSO_API_KEY}, json=govde)
        if r.status_code >= 300:
            raise GonderimHatasi(f"Kapso {r.status_code}: {r.text[:300]}", r.status_code)
        return r.json().get("messages", [{}])[0].get("id", "")


def gonderici_olustur(ayar, numara_id: str | None = None):
    """numara_id verilirse o firmanın Kapso numarasından gönderen (çok firmalı yapı)."""
    if numara_id:
        return KapsoGonderici(ayar, numara_id) if ayar.KAPSO_API_KEY else None
    if not ayar.whatsapp_hazir:
        return None
    return KapsoGonderici(ayar) if ayar.GONDERIM_YOLU == "kapso" else MetaGonderici(ayar)


# --- gelen mesaj --------------------------------------------------------------

def imza_dogru(app_secret: str, govde: bytes, imza_basligi: str | None) -> bool:
    if not app_secret:
        return False  # sır tanımlı değilse kimden geldiği bilinemez: kabul edilmez (WHATSAPP_APP_SECRET verilmeli)
    if not imza_basligi or not imza_basligi.startswith("sha256="):
        return False
    beklenen = hmac.new(app_secret.encode(), govde, hashlib.sha256).hexdigest()
    return hmac.compare_digest(beklenen, imza_basligi.split("=", 1)[1])


def kapso_imza_dogru(sir: str, govde: bytes, imza: str | None) -> bool:
    """Kapso: X-Webhook-Signature = ham gövdenin HMAC-SHA256'sı (hex)."""
    if not sir or not imza:
        return False
    beklenen = hmac.new(sir.encode(), govde, hashlib.sha256).hexdigest()
    return hmac.compare_digest(beklenen, imza.removeprefix("sha256="))


def _metin_cikar(m: dict) -> str:
    tur = m.get("type")
    if tur == "text":
        return (m.get("text") or {}).get("body", "")
    if tur == "button":
        b = m.get("button") or {}
        return b.get("payload") or b.get("text", "")
    if tur == "interactive":
        # düğme kimliği ("onay:...", "1", "0") asistanın beklediği cevaptır; başlık yalnız ekranda görünen yazı
        i = m.get("interactive") or {}
        c = i.get("button_reply") or i.get("list_reply") or {}
        return c.get("id") or c.get("title", "")
    return ""


def kapso_gelen_mesajlar(govde: dict) -> list[dict]:
    """Kapso v2 olayı (tek ya da toplu) ya da Kapso'nun ilettiği ham Meta gövdesi."""
    if "entry" in govde:
        return gelen_mesajlar(govde)
    olaylar = govde.get("data", []) if govde.get("batch") else [govde]
    sonuc = []
    for o in olaylar:
        m = (o or {}).get("message") or {}
        if not m or (m.get("kapso") or {}).get("direction", "inbound") != "inbound":
            continue
        sonuc.append({"telefon": m.get("from") or (o.get("conversation") or {}).get("phone_number", ""),
                      "metin": _metin_cikar(m), "mesaj_id": m.get("id", ""), "tur": m.get("type"),
                      # mesajın yazıldığı numara: çok firmalı yapıda firmayı belirler
                      "numara_id": str(o.get("phone_number_id") or (o.get("conversation") or {}).get("phone_number_id") or "")})
    return sonuc


def gelen_mesajlar(govde: dict) -> list[dict]:
    """Meta webhook gövdesinden [{telefon, metin, mesaj_id, tur}] çıkarır. Durum bildirimlerini atlar."""
    sonuc = []
    for entry in govde.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            numara_id = str((value.get("metadata") or {}).get("phone_number_id") or "")
            for m in value.get("messages", []) or []:
                sonuc.append({"telefon": m.get("from", ""), "metin": _metin_cikar(m), "mesaj_id": m.get("id", ""), "tur": m.get("type"),
                              "numara_id": numara_id})
    return sonuc


# --- giden mesaj yönetimi -----------------------------------------------------

TOPTANCIYA = ("icmal", "yeni_siparis", "abonelik_hatirlatma", "siparis_olayi")   # siparis_olayi: bayinin düzenleme, iptal, teslim, sorun haberi
# personelin bilinçli kararı (sipariş onay/ret) bayiye taslak beklemeden gider
DOGRUDAN = ("personel_karari", "hata_cevabi", "siparis_haberi")   # hata_cevabi: Orkeflow'un hata bildirimine cevabı, rapor kişisine


ALICI_YOK = "Alıcı numarası tanımlı değil. Ayarlar bölümünden rapor numarasını yazın."


def sade_hata(hata: str | None) -> str | None:
    """Gönderim hatasının panelde görünen hali. Kullanıcının çözebileceği uyarılar aynen, teknik metin sade cümleyle."""
    if not hata:
        return None
    if hata.startswith(PENCERE_UYARISI):
        return f"{PENCERE_UYARISI}. Alıcı yazınca yeniden gönderebilirsiniz."
    if hata.startswith("Alıcı Telegram botunu henüz başlatmadı") or hata in (BAGLANTI_YOK, ALICI_YOK):
        return hata
    return "Mesaj şu an gönderilemedi. Biraz sonra yeniden deneyin; sürerse Destek Merkezi'nden bize yazın."


class Postaci:
    """Asistanın ürettiği cevapları gönderim moduna göre taslağa koyar ya da gönderir.

    gonderim_modu = "onay"     -> bayiye giden her mesaj panelde taslak bekler, insan "Gönder"e basar
    gonderim_modu = "otomatik" -> doğrudan gönderilir (kayıt yine tutulur)
    Toptancının kendisine giden icmal ve sipariş bildirimi onay beklemez.
    Hata bildirimleri yöneticiye (sana) gider; müşteri adına sayılmaz.
    Çok firmalı yapıda hata bildirimi firmanın numarasından değil Orkeflow'un numarasından (sistem göndericisi)
    gider, firmanın taslaklarına yazılmaz; sistem göndericisi yoksa yalnız sistem loguna düşer.
    """

    def __init__(self, ayar, katalog, depo, gonderici, sistem: tuple | None = None):
        self.ayar, self.k, self.depo, self.gonderici = ayar, katalog, depo, gonderici
        self.sistem = sistem  # (sistem_gonderici | None, sistem_depo) ya da None (tek firma: eski davranış)

    def mod(self) -> str:
        m = (self.k.ayar_degeri("gonderim_modu", "onay") or "onay").lower()
        return "otomatik" if m.startswith("oto") else "onay"

    def ilet(self, cevaplar: list[dict], dogrudan: bool = False) -> list[dict]:
        """dogrudan=True: bayiye giden cevaplar onay modunda da taslak beklemeden gider (Telegram'da düğmeli akış:
        bayi her adımı kendisi seçti, cevaplar yazılı yorum içermez)."""
        sonuc = []
        for c in cevaplar:
            tur = c["tur"]
            alici = c.get("alici")
            if tur == "hata_bildirimi" and getattr(self.ayar, "teknisyen_bildirim_hazir", False):
                # teknisyen hatayı zaten kaydetti; sana mail ile sade dille o haber verir (WhatsApp gitmez)
                sonuc.append({"durum": "teknisyene"})
                continue
            if tur == "hata_bildirimi" and self.sistem is not None:
                sonuc.append(self._sisteme_bildir(c["metin"]))
                continue
            if tur == "hata_bildirimi":
                alici = alici or self.ayar.YONETICI_TELEFON
                if not alici:
                    continue  # hata zaten log tablosunda ve panelde
                sonuc.append(self._gonder_ve_kaydet(alici, c["metin"], tur))
                continue
            if tur in TOPTANCIYA:
                alici = alici or self.k.ayar_degeri("toptanci_telefon") or self.ayar.YONETICI_TELEFON
                if not alici and tur == "yeni_siparis":
                    continue  # sipariş zaten panelde
            butonlar = c.get("butonlar")
            if alici and tur in TOPTANCIYA:
                no = (c.get("ozet") or {}).get("siparis_no") if tur == "yeni_siparis" else None
                sonuc.append(self._gonder_ve_kaydet(alici, c["metin"], tur, butonlar, ek=c.get("ozet"), olay=f"{no}:yeni" if no else None))
            elif alici and tur in DOGRUDAN:
                sonuc.append(self._gonder_ve_kaydet(alici, c["metin"], tur, butonlar))
            elif not alici:
                tid = self.depo.taslak_ekle("eksik", c["metin"], tur, "alici_eksik", butonlar)
                sonuc.append({"id": tid, "durum": "alici_eksik"})
            elif dogrudan or self.mod() == "otomatik":
                sonuc.append(self._gonder_ve_kaydet(alici, c["metin"], tur, butonlar))
            else:
                tid = self.depo.taslak_ekle(alici, c["metin"], tur, "bekliyor", butonlar)
                sonuc.append({"id": tid, "durum": "bekliyor"})
        return sonuc

    def _sisteme_bildir(self, metin: str) -> dict:
        gonderici, sistem_depo = self.sistem
        alici = self.ayar.YONETICI_TELEFON
        metin = f"[{self.k.ayar_degeri('firma_adi', self.depo.firma_id)}] {metin}"
        if not (gonderici and alici):
            return {"durum": "atlandi"}
        try:
            gonderici.gonder(alici, metin)
            return {"durum": "gonderildi"}
        except Exception as e:
            sistem_depo.log("hata_bildirimi", {"firma": self.depo.firma_id}, None, hata=f"{type(e).__name__}: {e}")
            return {"durum": "hata"}

    def _gonder_ve_kaydet(self, alici: str, metin: str, tur: str, butonlar: dict | None = None, ek: dict | None = None,
                          olay: str | None = None) -> dict:
        tid = self.depo.taslak_ekle(alici, metin, tur, "gonderiliyor", butonlar, ek, olay=olay)
        if tid is None:   # bu olayın haberi zaten yazılmış
            return {"id": None, "durum": "zaten"}
        return self.taslak_gonder(tid, sahipli=True)

    def tekrar_dene(self, an: str) -> int:
        """Zamanı gelen sipariş haberlerini yeniden gönderir. Yalnız mesajı yineler; sipariş işlemi tekrarlanmaz."""
        gitti = 0
        for i in self.depo.tekrar_denenecekler(an):
            if self._gecikmis_mi(self.depo.taslak_al(i)):
                if self.depo.taslak_sahiplen(i):
                    self.depo.taslak_guncelle(i, "iptal", "Sipariş bu arada ilerlediği için gönderilmedi")
                continue
            gitti += self.taslak_gonder(i).get("durum") == "gonderildi"
        return gitti

    def _gecikmis_mi(self, t: dict | None) -> bool:
        """Haber beklerken sipariş ilerlediyse eski haber yanıltır ("hazır" haberi iptalden sonra gitmesin)."""
        from .depo import sade_durum
        from .telegram import TelegramGonderici
        p = str((t or {}).get("olay") or "").split(":")
        if p[0] == "talep" and len(p) == 3 and p[2] == "yeni":
            x = self.depo.talep_al(int(p[1]))
            return not x or x["durum"] not in ("bekliyor", "inceleniyor")
        s = self.depo.siparis_al(p[0]) if len(p) > 1 and p[0] != "talep" else None
        if not s:
            return False
        durum = sade_durum(s["durum"])
        if p[1] == "yeni":
            return durum == "iptal"
        if not p[1].isdigit() or int(s["surum"]) <= int(p[1]):
            return False
        # onay haberi, sonraki adımların haberi gitmeyen kanalda (WhatsApp) sipariş ilerlese de geçerlidir
        return p[-1] != "karar" or durum == "iptal" or isinstance(self.gonderici, TelegramGonderici)

    def taslak_gonder(self, taslak_id: int, sahipli: bool = False) -> dict:
        """Kayıtlı mesajı gönderir. Önce koşullu tek sorguyla sahiplenir: aynı anda iki istek (panel + panel ya da panel +
        teknisyen) gelirse yalnız biri gönderir. sahipli: mesajı az önce bu akış oluşturdu, başkası göremez."""
        if not sahipli and not self.depo.taslak_sahiplen(taslak_id):
            t = self.depo.taslak_al(taslak_id)
            return {"id": taslak_id, "durum": t["durum"], "zaten": True} if t else {"id": taslak_id, "durum": "bulunamadi"}
        t = self.depo.taslak_al(taslak_id)
        if not t:
            return {"id": taslak_id, "durum": "bulunamadi"}
        if t["alici"] == "eksik":   # rapor numarası yokken hazırlanmıştı; şimdi yazıldıysa ona gider
            alici = (self.k.ayar_degeri("toptanci_telefon") or self.ayar.YONETICI_TELEFON) if t["tur"] in TOPTANCIYA else ""
            if not alici:
                self.depo.taslak_guncelle(taslak_id, "alici_eksik", ALICI_YOK)
                return {"id": taslak_id, "durum": "alici_eksik", "hata": ALICI_YOK}
            self.depo.taslak_alici_yaz(taslak_id, alici)
            t["alici"] = alici
        if not self.gonderici:
            self.depo.taslak_guncelle(taslak_id, "bekliyor", BAGLANTI_YOK)
            if t.get("olay"):
                self.depo.taslak_tekrar_planla(taslak_id)
            return {"id": taslak_id, "durum": "bekliyor", "hata": BAGLANTI_YOK}
        bas = time.perf_counter()
        try:
            wa_id = self.gonderici.gonder(t["alici"], t["metin"], t.get("butonlar"))
            self.depo.taslak_guncelle(taslak_id, "gonderildi")
            self.depo.log("mesaj_gonder", {"taslak": taslak_id, "alici": t["alici"]}, wa_id, int((time.perf_counter() - bas) * 1000))
            return {"id": taslak_id, "durum": "gonderildi"}
        except Exception as e:
            hata = str(e)
            if getattr(e, "pencere_kapali", False):
                if t["tur"] in SABLONLAR and t.get("ek"):
                    try:
                        wa_id = self.gonderici.sablon_gonder(t["alici"], t["tur"], t["ek"], f"detay:{taslak_id}")
                        self.depo.taslak_guncelle(taslak_id, "gonderildi")
                        self.depo.log("mesaj_gonder", {"taslak": taslak_id, "alici": t["alici"], "sablon": SABLONLAR[t["tur"]][0]},
                                      wa_id, int((time.perf_counter() - bas) * 1000))
                        return {"id": taslak_id, "durum": "gonderildi", "sablon": True}
                    except Exception as e2:
                        hata = f"{PENCERE_UYARISI}; onaylı şablon da gönderilemedi: {e2}"
                else:
                    hata = f"{PENCERE_UYARISI}. Alıcı yazınca yeniden gönderebilirsiniz."
            self.depo.taslak_guncelle(taslak_id, "hata", hata[:500])
            if t.get("olay"):   # yalnız kesin gitmemiş haber kendiliğinden yeniden denenir; belirsizde çift mesaj riski alınmaz
                self.depo.taslak_tekrar_planla(taslak_id) if gecici_mi(e) else self.depo.taslak_tekrar_yok(taslak_id)
            firma_eksigi = getattr(e, "pencere_kapali", False) or getattr(e, "bot_baslatilmadi", False)
            if not firma_eksigi:  # pencere kapalı / bot başlatılmadı: firma eksiği, teknisyen denetimi bulur
                from .teknisyen import hata_kaydet
                hata_kaydet(self.depo, exc=e, nerede="taslak_gonder")
            self.depo.log("mesaj_gonder", {"taslak": taslak_id, "alici": t["alici"]}, None,
                          int((time.perf_counter() - bas) * 1000), f"{type(e).__name__}: {e}")
            return {"id": taslak_id, "durum": "hata", "hata": hata[:300]}
