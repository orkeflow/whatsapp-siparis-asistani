"""Sipariş konuşması: kayıt kontrolü, kalem çözme, soru sorma, stok, özet, onay, kayıt.

Bu sınıf mesaj göndermez; gönderilecek cevapları liste olarak döner. Gönderme (otomatik ya da
taslak) kararını çağıran taraf verir.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import traceback
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .duzenleme import Komut
from .duzenleme import coz as komut_coz
from .eslestirme import (DOLGU_KELIMELERI, ESIK_ADAY, OLCU_BIRIMLERI, birim_bul, ek_at, normalize, satirlara_bol, satiri_coz,
                         urun_birimi, urun_eslestir)
from .katalog import gelen_numara, telefon_normalize
from .urun_arama import UrunArama
from .yonetim import SIPARIS_DURUMLARI

ONAY_KELIMELERI = {"onay", "onayla", "onayliyorum", "onaylandi", "onaylarim", "onayladim", "onayliyoruz", "onaylayin",
                   "onaylansin", "onaylayabilirsiniz"}
# onay kelimesiyle birlikte geçerse onay sayılmaz ("onay değil", "iptal etme onayla")
OLUMSUZ_KELIMELER = {"degil", "etme", "etmeyin", "onaylamiyorum", "onaylamam", "onaylama", "onaylamayin", "hayir",
                     "istemiyorum", "iptal", "vazgectim", "vazgec", "bekle", "beklet", "dur", "durdur"}
# tek başına onay sayılmayan kabul sözleri: özet ve "Onayla'ya basın" hatırlatması yeniden gösterilir
TEYIT_KELIMELERI = {"tamam", "evet", "ok", "okey", "olur", "peki", "tmm", "uygun", "dogru", "tamamdir", "gonder",
                    "gonderin", "abi", "hocam", "aynen", "evt"}
IPTAL_KELIMELERI = {"iptal", "vazgec", "vazgectim", "iptal et"}   # eski ad; iptal artık duzenleme.coz ile çözülür
MESAJ_SINIRI = 1000          # bu uzunluğun üstündeki mesaj işlenmez (yapay zekaya da gitmez)
ESKI_SEPET_SAAT = 12         # bu kadar saat dokunulmamış sepete yeni ürün eklenirken bayiye not düşülür
OLAGAN_DISI_MUTLAK = 1000    # hiç alınmamış üründe bu miktar ve üstü teyit edilir
# hazır mesaj tablosunda olmayan, kodla gelen metinler
METIN = {
    "uzun": "Mesajınız çok uzun olduğu için işleyemedim. Lütfen siparişinizi daha kısa yazın ya da birkaç mesaja bölün.",
    "selam": "Merhaba{ad}, hoş geldiniz. Siparişinizi yazabilirsiniz. Örnek: 5 koli spagetti, 2 çuval şeker",
    "selam_kisa": "Merhaba{ad}.",
    "ucretsiz": "Fiyat ve indirimleri yalnız firmamız belirler, listedeki güncel fiyatlar geçerlidir. İndirim talebiniz "
                "varsa satış ekibimizle görüşebilirsiniz.",
    "sepet_bos": "Sepetinizde ürün yok.",
    "beklet": "Tamam, sepetinizi sakladım. Devam etmek istediğinizde yazmanız yeterli. Onaylamadığınız sürece sipariş "
              "kesinleşmez.",
    "beklet_bos": "Bekletilecek açık bir siparişiniz yok. Yeni sipariş için ürünleri yazabilirsiniz.",
    "iptal_bos": "İptal edilecek açık bir siparişiniz yok. Yeni sipariş için ürünleri yazabilirsiniz.",
    "onay_olumsuz": "Siparişi onaylamadım. Onaylamak için Onayla düğmesine basın ya da \"onaylıyorum\" yazın. Vazgeçmek "
                    "için \"iptal\" yazın.",
    "miktar_pozitif": "{urun} için miktar sıfırdan büyük olmalı. Kaç {birim} istiyorsunuz? Sadece rakam yazın.",
    "eksi_cevap": "Miktar eksi olamaz.",
    "ondalik": "{urun} {birim} olarak satılıyor, buçuklu miktar verilemiyor. Kaç {birim} istiyorsunuz? Sadece tam sayı yazın.",
    "birim_teyit": "{urun} {urun_birim} olarak satılıyor, siz {miktar} {yazilan_birim} yazdınız. {miktar} {urun_birim} mi "
                   "istiyorsunuz?\n{secenekler}\n0) Bu kalemi çıkar",
    "eski_sepet": "Not: Önceki sepetiniz duruyordu, yeni ürünleri ona ekledim. Sepeti boşaltmak için \"hepsini iptal et\" "
                  "yazabilirsiniz.",
    "fiyat_hangi": "Hangi ürünün fiyatını öğrenmek istiyorsunuz? Ürün adını yazın. Örnek: spagetti fiyatı",
    "fiyat_yok": "\"{hedef}\" ürün listemizde bulunamadı.",
    "kalem_yok": "Sepetinizde \"{hedef}\" bulamadım.",
    "hangi_kalem": "Sepetinizde birden fazla uyan ürün var:\n{liste}\nHangisi olduğunu ürün adını tam yazarak belirtin.",
    "eklenecek_yok": "Sepetinizde henüz ürün yok. Ürünü adı ve miktarıyla yazın. Örnek: 5 koli spagetti",
    "degisecek_yok": "Sepetinizde değiştirilecek kalemi bulamadım. Ürün adıyla yazın. Örnek: spagetti 10 koli olsun",
    "cikarildi": "✔ {urun} sepetten çıkarıldı.",
    "gecmis_siparis_yok": "Daha önce verilmiş bir siparişiniz bulunamadı, tekrarlanacak sipariş yok. Ürünleri yazarak yeni "
                          "sipariş verebilirsiniz.",
    "soru_kaldirildi": "✔ Bu kalemi çıkardım.",
    "guncellendi": "✔ {urun} miktarı {miktar} {birim} olarak güncellendi.",
    "eklendi": "✔ {urun} için {miktar} {birim} daha eklendi.",
}
_EKSI = re.compile(r"(?:^|[\s(:])-\s?\d")
MIKTAR_UST_SINIRI = 999_999  # menüdeki tuş takımının 6 hanesi; sunucu da uygular (sahte düğme verisi, yazılı miktar)
# WhatsApp düğmesinin kimliği: "onay:<jeton>" ya da "iptal:<jeton>" (eski özetin düğmesini ayırt eder)
DUGME = re.compile(r"(onay|iptal):([0-9a-f]{1,32})")
DETAY = re.compile(r"detay:(\d{1,12})")  # toptancı şablonundaki "Detayı göster" düğmesi
BUTON_SINIRI, LISTE_SINIRI = 3, 10  # WhatsApp: en fazla 3 yanıt düğmesi, listede en fazla 10 satır
# "geçen seferki yağdan", "her zamanki undan": ürün bayinin geçmiş siparişinden aranır (normalize edilmiş metinde)
GECMIS_ATIF = re.compile(r"\b(?:gecen\s*(?:sefer|hafta|ay|gun|sipari)\w*|gecenki\w*|gcn\s*sefer\w*|her\s*zamanki\w*"
                         r"|hep\s*aldigim\w*|son\s*aldigim\w*|onceki\s*sipari\w*|aynisi\w*)")
# "fiyatı geçen seferki gibi yap", "eski fiyattan": asistan fiyat değiştirmez, talebi toptancıya iletir
FIYAT_TALEBI = re.compile(r"\bfiyat\w*.*\b(?:gecen|eski|onceki|ayni)\b|\b(?:eski|ayni|onceki)\s+fiyat|\bindirim\w*")
GECMIS_SIPARIS_GUN, GECMIS_SIPARIS_ADET = 180, 10
# "geçen siparişimin aynısını istiyorum": atıftan sonra ürün sanılmayacak kelimeler
_TEKRAR_DOLGU = {"aynisi", "aynisini", "ayni", "aynisindan", "tekrar", "tekrarla", "tekrarlayin", "gibi", "olsun", "istiyorum",
                 "siparis", "siparisi", "siparisimin", "siparisin", "siparisimi", "siparisim", "bir", "onceki", "gecen",
                 "seferki", "seferkinin", "sefer", "yolla", "gonder", "gonderin", "hepsi", "hepsini", "tamami", "tamamini",
                 "son", "verdigim", "verdigimin"}
# bayi bir üründe daha önce aldığının bu kadar katını (ve en az bu kadar fazlasını) isterse onaydan önce sorulur
OLAGAN_DISI_KAT, OLAGAN_DISI_FARK = 3.0, 5
# yapay zekaya bu kadar ürüne kadar bütün liste gider (önbellek tutar); fazlasında yalnız mesaja yakın ürünler
YZ_TAM_LISTE_SINIRI, YZ_ADAY_SAYISI = 300, 60


def para(x: float | None) -> str:
    if x is None:
        return "eksik"
    s = f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s[:-3] if s.endswith(",00") else s


def tl(x: float | None) -> str:
    """Kuruşu her zaman yazılan tutar: 24.500,00 TL (sipariş ekranları ve listeleri)."""
    return "fiyat eksik" if x is None else f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def miktar_yaz(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def kisalt(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n - 1] + "…"


def tarih_yaz(tarih: str) -> str:
    return f"{tarih[8:10]}.{tarih[5:7]}"  # "2026-11-05 11:00" -> "05.11"


def tarih_saat(tarih: str | None) -> tuple[str, str]:
    """"2026-11-05 11:00" ya da "2026-11-05T11:00:00" -> ("05.11.2026", "11:00")"""
    t = tarih or ""
    return f"{t[8:10]}.{t[5:7]}.{t[:4]}", t[11:16]


def durum_adi(durum: str) -> str:
    return SIPARIS_DURUMLARI.get(durum.removesuffix("_fiyat_eksik"), durum)


def kalem_satirlari(kalemler: list[dict], sinir: int = 0) -> str:
    """"- Ayçiçek Yağı: 5 koli x 100,00 TL = 500,00 TL"; sinir: ekranda en çok bu kadar satır (Telegram metin sınırı)."""
    satirlar = [f"- {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']}" + (
        " (fiyat eksik)" if k.get("fiyat") is None else f" x {tl(k['fiyat'])} = {tl(k.get('tutar'))}")
        + (f" (önce {miktar_yaz(k['personel_duzeltti'])} {k['birim']})" if k.get("personel_duzeltti") is not None else "") for k in kalemler]
    if sinir and len(satirlar) > sinir:
        satirlar = satirlar[:sinir] + [f"... ve {len(satirlar) - sinir} ürün daha"]
    return "\n".join(satirlar)


def siparis_metni(s: dict, bayi_yaz: bool = False, sinir: int = 0) -> str:
    """Siparişin bayi ve toptancı ekranında görünen tam dökümü."""
    gun, saat = tarih_saat(s["tarih"])
    satirlar = [f"📦 Sipariş No: {s['siparis_no']}"] + ([f"Bayi: {s['bayi_adi']}"] if bayi_yaz else [])
    satirlar += [f"Tarih: {gun}", f"Saat: {saat}", "", "Ürünler:", kalem_satirlari(s["kalemler"], sinir), ""]
    if s["iskonto"]:
        satirlar += [f"Ara toplam: {tl(s['ara_toplam'])}", f"İskonto (%{miktar_yaz(float(s['iskonto_orani']))}): -{tl(s['iskonto'])}"]
    satirlar += [f"Genel toplam: {tl(s['toplam'])}", f"Durum: {durum_adi(s['durum'])}"]
    for alan, ad in (("yola_cikis_tarihi", "Yola çıkış"), ("teslim_tarihi", "Teslim")):
        if s.get(alan):
            satirlar.append(f"{ad}: {' '.join(tarih_saat(s[alan]))}")
    if s.get("teslim_kaynagi"):
        satirlar.append("Teslimatı bayi doğruladı." if s["teslim_kaynagi"] == "bayi" else "Teslimat firma tarafından kaydedildi.")
    if any(k.get("fiyat") is None for k in s["kalemler"]):
        satirlar.append("Fiyatı eksik ürün var, toplam kesin değil.")
    return "\n".join(satirlar)


def _yalin(k: str) -> str:
    """Ayrılma ekini atar: "yagdan" -> "yag", "undan" -> "un"."""
    return re.sub(r"(?<=\w{2})(?:dan|den|tan|ten)$", "", k) if len(k) >= 5 else k


def _kok(k: str) -> str:
    return k[:4] if len(k) >= 5 else k


def _kelime_uyar(t: str, w: str) -> bool:
    if t == w:
        return True
    if len(t) < 3 or len(w) < 3:
        return False
    return t.startswith(_kok(w)) or w.startswith(_kok(t))


def _urun_kelimeleri(urun: dict) -> set[str]:
    return set(normalize(f"{urun.get('ad', '')} {urun.get('es_anlamlilar', '')}").split())


_YASAK_CEVAP = {"ucretsiz", "bedava", "beles", "indirim", "indirimli", "iskonto", "fiyat", "fiyati", "fiyatlar", "fiyatlari",
                "tl", "lira", "kampanya", "hediye", "promosyon", "parasiz", "stok", "stokta", "garanti", "sifir"}


class Asistan:
    def __init__(self, katalog, depo, saat_dilimi: str = "Europe/Istanbul", simdi=None, yz=None, arama=None):
        self.k = katalog
        self.depo = depo
        self.yz = yz  # YapayZeka ya da None (yalnız kural yolu)
        self.arama = arama or UrunArama(depo)  # anlam araması yoksa yalnız yazım benzerliği
        self.tz = ZoneInfo(saat_dilimi)
        self._simdi = simdi or (lambda: datetime.now(self.tz))

    # ------------------------------------------------------------------ giriş
    def mesaj_isle(self, telefon: str, metin: str, mesaj_id: str | None = None) -> list[dict]:
        """Bir bayi mesajını işler. Dönen liste: [{"alici", "metin", "tur"}]."""
        bas = time.perf_counter()
        cevaplar: list = []
        hata = None
        anlik = None
        try:
            if mesaj_id and not self.depo.mesaj_yeni_mi(mesaj_id):
                self.depo.log("mukerrer_mesaj", {"telefon": telefon, "mesaj_id": mesaj_id}, "atlandı")
                return []
            self._takilanlari_atla(telefon)
            anlik = self._konusma_anligi(telefon)
            cevaplar = self._isle(telefon, (metin or "").strip())
        except Exception as e:
            hata = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=4)}"
            tam_iz = traceback.format_exc()
            cevaplar = [self.k.mesaj("hata")]
            self._konusma_geri_yukle(anlik)
            self._takildi(telefon, metin, mesaj_id, e, tam_iz)
        finally:
            self.depo.log("mesaj_isle", {"telefon": telefon, "metin": metin, "mesaj_id": mesaj_id},
                          cevaplar, int((time.perf_counter() - bas) * 1000), hata)
        return self._bicimle(telefon, metin, cevaplar, hata)

    def yeniden_isle(self, telefon: str, metin: str) -> list[dict]:
        """Hata yüzünden cevapsız kalmış mesajı teknisyen için yeniden işler. Mükerrer engeline (mesaj zaten işaretli)
        uğramaz; hata olursa konuşma eski haline döner ve hata çağırana atılır (bayiye ikinci hata mesajı gitmez)."""
        bas = time.perf_counter()
        anlik = self._konusma_anligi(telefon)
        try:
            cevaplar = self._isle(telefon, (metin or "").strip())
        except Exception as e:
            self._konusma_geri_yukle(anlik)
            self.depo.log("mesaj_yeniden_isle", {"telefon": telefon, "metin": metin}, None,
                          int((time.perf_counter() - bas) * 1000), f"{type(e).__name__}: {e}")
            raise
        self.depo.log("mesaj_yeniden_isle", {"telefon": telefon, "metin": metin}, cevaplar, int((time.perf_counter() - bas) * 1000))
        return self._bicimle(telefon, metin, cevaplar, None)

    # ------------------------------------------------------ teknisyen yardımcıları
    def _an(self) -> str:
        return self._simdi().replace(tzinfo=None).isoformat(timespec="seconds")

    def _takilanlari_atla(self, telefon: str) -> None:
        """Bayi yeniden yazdı: hata yüzünden bekleyen eski mesajı yeniden işlenmez (çift sipariş olmasın)."""
        try:
            self.depo.takilanlari_atla(telefon, "bayi yeniden yazdı", self._an())
        except Exception as e:
            print(f"[akis] takılan mesaj güncellenemedi: {type(e).__name__}", flush=True)

    def _konusma_anligi(self, telefon: str):
        bayi = self.k.gelen_bayi(telefon)
        if not bayi:
            return None
        durum, veri = self.depo.konusma_al(bayi["telefon"])
        return bayi["telefon"], durum, veri

    def _konusma_geri_yukle(self, anlik) -> None:
        """Yarıda kalan mesaj konuşmayı yarım bırakmasın: mesajdan önceki hal geri yazılır (yeniden işleme temiz başlar)."""
        if not anlik:
            return
        try:
            self.depo.konusma_kaydet(*anlik)
        except Exception as e:
            print(f"[akis] konuşma geri yüklenemedi: {type(e).__name__}", flush=True)

    def _takildi(self, telefon, metin, mesaj_id, e, tam_iz) -> None:
        from .teknisyen import hata_kaydet, surum_kimligi
        an = self._simdi()
        kayit = hata_kaydet(self.depo, an, exc=e, iz_metni=tam_iz, nerede="mesaj_isle")
        try:
            self.depo.takilan_ekle(telefon, metin, mesaj_id, kayit["iz"] if kayit else "bilinmiyor", self._an(),
                                   (an + timedelta(minutes=5)).replace(tzinfo=None).isoformat(timespec="seconds"), surum_kimligi())
        except Exception as e2:
            print(f"[akis] takılan mesaj yazılamadı: {type(e2).__name__}", flush=True)

    def _bicimle(self, telefon, metin, cevaplar, hata) -> list[dict]:
        sonuc = []
        for c in cevaplar:  # cevap düz metin ya da {"metin", "butonlar", "tur"}
            c = c if isinstance(c, dict) else {"metin": c}
            if c["metin"]:
                tur = c.get("tur", "bayi_cevap")  # bayi_cevap dışındakinin alıcısı verilmediyse Postacı bulur
                sonuc.append({"alici": c.get("alici") or (telefon if tur == "bayi_cevap" else None), "metin": c["metin"],
                              "tur": tur, "butonlar": c.get("butonlar"), "ozet": c.get("ozet")})
        if hata:
            sonuc.append({"alici": None, "metin": f"Sipariş hattında hata: {hata.splitlines()[0]}\nBayi: {telefon}\nMesaj: {metin[:200]}", "tur": "hata_bildirimi"})
        return sonuc

    # ------------------------------------------------------------ yardımcılar
    def mesai_icinde(self, an: datetime | None = None) -> bool:
        an = an or self._simdi()
        gunler = {int(g) for g in re.findall(r"\d", self.k.ayar_degeri("calisma_gunleri", "1,2,3,4,5"))}
        bas = self.k.ayar_degeri("calisma_baslangic", "08:30")
        bit = self.k.ayar_degeri("calisma_bitis", "18:00")
        saat = an.strftime("%H:%M")
        return an.isoweekday() in gunler and bas <= saat < bit

    def _gun(self) -> str:
        return self._simdi().strftime("%Y-%m-%d")

    # --------------------------------------------------------------- ana akış
    def _isle(self, telefon: str, metin: str) -> list:
        detay = DETAY.fullmatch(metin)
        if detay:
            return self._detay(telefon, int(detay.group(1)))
        bayi = self.k.gelen_bayi(telefon)
        if not bayi:
            self.depo.log("kayitsiz_numara", {"telefon": telefon, "metin": metin}, "kayitsiz")
            return [self.k.mesaj("kayitsiz")]
        tel = bayi["telefon"]
        durum, veri = self.depo.konusma_al(tel)
        veri.setdefault("sepet", []); veri.setdefault("sorular", [])
        dugme = DUGME.fullmatch(metin)
        if dugme:
            return self._dugme(tel, bayi, durum, veri, *dugme.groups())

        if len(metin) > MESAJ_SINIRI:   # çok uzun ya da anlamsız yığın: işlenmez, yapay zekaya da gitmez
            self.depo.log("uzun_mesaj", {"telefon": tel, "uzunluk": len(metin)}, "reddedildi")
            return self._durumla([METIN["uzun"]], tel, bayi, durum, veri)

        n = normalize(metin)
        kelimeler = set(n.split())
        onay_kelimesi = bool(kelimeler & ONAY_KELIMELERI) and len(kelimeler) <= 4
        olumsuz = bool(kelimeler & OLUMSUZ_KELIMELER)

        if onay_kelimesi and not olumsuz:
            if durum == "ONAY":
                return self._onayla(tel, bayi, veri)
            if durum != "SORU":
                return [self.k.mesaj("onay_bekleyen_yok", son_siparis=self._son_siparis(tel))]
        elif onay_kelimesi and durum == "ONAY" and veri["sepet"]:   # "onay değil", "iptal etme onayla": kesinleşmez
            return [self._ozet_mesaji(tel, bayi, veri, [METIN["onay_olumsuz"]])]

        if durum == "ONAY" and veri["sepet"] and kelimeler and kelimeler <= TEYIT_KELIMELERI:
            return [self._ozet_mesaji(tel, bayi, veri, [self.k.mesaj("onay_hatirlat")])]

        komut = komut_coz(metin)
        if komut:
            sonuc = self._komut_uygula(tel, bayi, durum, veri, komut)
            if sonuc is not None:
                return sonuc

        if durum == "SORU" and veri["sorular"]:
            return self._soru_cevabi(tel, bayi, veri, metin)

        # yeni ya da ek sipariş metni
        notlar = self._eski_sepet_notu(durum, veri)
        if durum == "BOS":
            veri = {"sepet": [], "sorular": [], "sepet_id": uuid.uuid4().hex}
        yorum = self._yorumla(tel, bayi, durum, veri, metin)
        if yorum is not None:
            return self._yorum_uygula(tel, bayi, durum, veri, yorum, notlar)
        bilgiler = self._metni_isle(tel, bayi, veri, metin)
        return self._devam(tel, bayi, veri, notlar + bilgiler if bilgiler or veri["sepet"] or veri["sorular"] else bilgiler,
                           bos_mesaj="anlasilmadi")

    # ------------------------------------------------------- düzenleme komutları
    def _durumla(self, onek: list[str], tel, bayi, durum, veri) -> list:
        """Bilgi mesajı + konuşmanın kaldığı yer (bekleyen soru ya da sepet özeti); konuşma değişmez."""
        onek = [o for o in onek if o]
        if durum == "SORU" and veri.get("sorular"):
            return [self._soru_mesaji(veri["sorular"][0], onek)]
        if durum == "ONAY" and veri.get("sepet"):
            return [self._ozet_mesaji(tel, bayi, veri, onek)]
        return ["\n\n".join(onek)]

    def _eski_sepet_notu(self, durum, veri) -> list[str]:
        if durum == "BOS" or not veri.get("sepet") or not veri.get("son"):
            return []
        try:
            eski = datetime.fromisoformat(veri["son"])
        except (TypeError, ValueError):
            return []
        return [METIN["eski_sepet"]] if self._simdi().replace(tzinfo=None) - eski >= timedelta(hours=ESKI_SEPET_SAAT) else []

    def _sepette_bul(self, veri, hedef: str) -> tuple[dict | None, list[dict]]:
        """Tarife uyan sepet kalemi: (kalem, None) ya da birden çok aday varsa (None, adaylar). "son" = son eklenen."""
        sepet = veri.get("sepet") or []
        if not sepet:
            return None, []
        if hedef == "son":
            return sepet[-1], []
        urunler = [{**k, **(self.k.urun(k["kod"]) or {}), "aktif": "evet"} for k in sepet]
        e = urun_eslestir(hedef, urunler)
        if e.durum == "kesin":
            return next(k for k in sepet if k["kod"] == e.urun["kod"]), []
        adaylar = [next(k for k in sepet if k["kod"] == u["kod"]) for u in e.adaylar]
        if len(adaylar) == 1 and e.skor >= ESIK_ADAY:
            return adaylar[0], []
        return None, adaylar if e.durum == "belirsiz" else []

    @staticmethod
    def _soru_hedefi_mi(soru, hedef: str) -> bool:
        satir = normalize(soru.get("satir", ""))
        return bool(hedef) and any(len(w) >= 2 and ek_at(w) in satir for w in normalize(hedef).split())

    def _hangi_kalem(self, adaylar, tel, bayi, durum, veri) -> list:
        liste = "\n".join(f"- {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']}" for k in adaylar)
        return self._durumla([METIN["hangi_kalem"].format(liste=liste)], tel, bayi, durum, veri)

    def _fiyat_cevabi(self, bayi, hedef: str) -> str:
        """Fiyat yalnız ürün listesinden, kodla yazılır (yapay zeka fiyat söylemez)."""
        if not hedef:
            return METIN["fiyat_hangi"]
        e = urun_eslestir(hedef, self.k.urunler)
        urunler = [e.urun] if e.durum == "kesin" else e.adaylar[:5]
        if not urunler:
            return METIN["fiyat_yok"].format(hedef=hedef)
        satirlar = []
        for u in urunler:
            stok = u.get("stok")
            satirlar.append(f"- {u['ad']}: {para(u.get('fiyat'))} TL / {u.get('birim', '')}"
                            + (" (şu an stokta yok)" if stok is not None and stok <= 0 else ""))
        oran = float(bayi.get("iskonto_orani") or 0)
        ek = f"\nİskontonuz (%{miktar_yaz(oran)}) sipariş özetinde düşülür." if oran else ""
        return "Güncel liste fiyatı:\n" + "\n".join(satirlar) + ek

    def _komut_uygula(self, tel, bayi, durum, veri, km: Komut):
        """Düzenleme/sohbet komutunu uygular. None dönerse mesaj normal sipariş metni olarak işlenir."""
        t = km.tur
        acik = bool(veri.get("sepet") or veri.get("sorular")) and durum != "BOS"
        if t == "selam":
            if self.yz and self.yz.hazir:
                return None   # yapay zeka açıkken selamı o cevaplar (cevabı yine süzgeçten geçer)
            ad = f" {bayi['bayi_adi']}" if bayi.get("bayi_adi") else ""
            return self._durumla([METIN["selam_kisa" if acik else "selam"].format(ad=ad)], tel, bayi, durum, veri)
        if t == "ucretsiz":
            self.depo.log("talimat_reddedildi", {"telefon": tel}, "ücretsiz/bedava isteği")
            return self._durumla([METIN["ucretsiz"]], tel, bayi, durum, veri)
        if t == "fiyat_sor":
            return self._durumla([self._fiyat_cevabi(bayi, km.hedef)], tel, bayi, durum, veri)
        if t == "sepet_goster":
            if durum == "SORU" and veri["sorular"]:
                return [self._soru_mesaji(veri["sorular"][0], [self._sepet_kisa(veri)] if veri["sepet"] else [])]
            if veri["sepet"] and durum != "BOS":
                self._kaydet(tel, "ONAY", veri)
                return [self._ozet_mesaji(tel, bayi, veri)]
            return [METIN["sepet_bos"] + "\n\n" + self._siparis_durumu(tel)]
        if t == "beklet":
            if not acik:
                return [METIN["beklet_bos"]]
            self._kaydet(tel, durum, veri)
            return [METIN["beklet"]]
        if t == "tumunu_iptal":
            if not acik:
                return [METIN["iptal_bos"]]
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.k.mesaj("iptal")]
        if t == "kalem_cikar":
            if not acik:
                return [METIN["iptal_bos"]]
            kalem, adaylar = self._sepette_bul(veri, km.hedef)
            if adaylar:
                return self._hangi_kalem(adaylar, tel, bayi, durum, veri)
            if kalem:
                veri["sepet"].remove(kalem)
                veri["sorular"] = [s for s in veri["sorular"] if s.get("kod") != kalem["kod"]]
                bilgiler = [METIN["cikarildi"].format(urun=kalem["ad"])]
            elif durum == "SORU" and veri["sorular"] and self._soru_hedefi_mi(veri["sorular"][0], km.hedef):
                veri["sorular"].pop(0)
                bilgiler = [METIN["soru_kaldirildi"]]
            else:
                return self._durumla([METIN["kalem_yok"].format(hedef=km.hedef)], tel, bayi, durum, veri)
            self.depo.log("kalem_cikarildi", {"telefon": tel, "hedef": km.hedef}, kalem["kod"] if kalem else "soru")
            if km.kalan:   # "... yerine 3 koli süt ekle"
                bilgiler += self._metni_isle(tel, bayi, veri, km.kalan)
            return self._devam(tel, bayi, veri, bilgiler)
        if t == "miktar_ayarla":
            if durum == "SORU" and veri["sorular"]:
                soru = veri["sorular"][0]
                if soru.get("kod") and (not km.hedef or self._soru_hedefi_mi(soru, km.hedef)):
                    return self._yeni_miktar(tel, bayi, veri, km.miktar)   # bekleyen kalemin miktarı düzeltildi
            kalem, adaylar = self._sepette_bul(veri, km.hedef) if km.hedef and acik else (None, [])
            if kalem is None and not adaylar and km.eski_miktar is not None and acik:
                uyan = [k for k in veri["sepet"] if abs(k["miktar"] - km.eski_miktar) < 1e-9]
                kalem, adaylar = (uyan[0], []) if len(uyan) == 1 else (None, uyan)
            if adaylar:
                return self._hangi_kalem(adaylar, tel, bayi, durum, veri)
            if kalem is None:
                if km.hedef and km.eski_miktar is None:
                    return None   # "yağ 5 koli olsun" sepette yağ yokken: yeni sipariş satırı
                return self._durumla([METIN["degisecek_yok"]], tel, bayi, durum, veri)
            urun = self.k.urun(kalem["kod"])
            veri["sepet"].remove(kalem)
            if not urun or not urun.get("aktif", True):
                return self._devam(tel, bayi, veri, [f"{kalem['ad']} artık satışta değil, sepetten çıkarıldı."])
            b = self._kalem_degerlendir(tel, bayi, veri, urun, km.miktar, km.birim, kalem["ad"], kalem.get("kaynak"))
            bilgiler = [b] if b else []
            if any(k["kod"] == urun["kod"] for k in veri["sepet"]):
                bilgiler.insert(0, METIN["guncellendi"].format(urun=urun["ad"], miktar=miktar_yaz(km.miktar),
                                                                birim=urun.get("birim", "")))
            self.depo.log("miktar_degisti", {"telefon": tel, "kod": urun["kod"]}, {"eski": kalem["miktar"], "yeni": km.miktar})
            return self._devam(tel, bayi, veri, bilgiler)
        if t == "kaleme_ekle":
            kalem, adaylar = self._sepette_bul(veri, km.hedef) if acik else (None, [])
            if adaylar:
                return self._hangi_kalem(adaylar, tel, bayi, durum, veri)
            if kalem is None:
                if km.hedef != "son":
                    return None   # "yağdan 2 koli daha" sepette yağ yokken: yeni sipariş satırı
                return self._durumla([METIN["eklenecek_yok"]], tel, bayi, durum, veri)
            urun = self.k.urun(kalem["kod"])
            if not urun or not urun.get("aktif", True):
                return self._durumla([f"{kalem['ad']} artık satışta değil."], tel, bayi, durum, veri)
            once = kalem["miktar"]
            b = self._kalem_degerlendir(tel, bayi, veri, urun, km.miktar, km.birim, kalem["ad"], kalem.get("kaynak"))
            bilgiler = [b] if b else []
            if kalem["miktar"] > once:
                bilgiler.insert(0, METIN["eklendi"].format(urun=urun["ad"], miktar=miktar_yaz(km.miktar),
                                                            birim=urun.get("birim", "")))
            return self._devam(tel, bayi, veri, bilgiler)
        return None

    def _sepet_kisa(self, veri) -> str:
        return "Sepetiniz:\n" + "\n".join(f"- {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']}" for k in veri["sepet"])

    def _kaydet(self, tel, durum, veri) -> None:
        veri["son"] = self._an()
        self.depo.konusma_kaydet(tel, durum, veri)

    def _son_siparis(self, tel) -> str:
        return next((s["siparis_no"] for s in self.depo.siparisler(gun=self._gun()) if s["telefon"] == tel), None) or "yok"

    def _devam(self, tel, bayi, veri, bilgiler: list[str], bos_mesaj: str = "bos_sepet") -> list:
        """Bekleyen soru varsa sor, yoksa özet gönder."""
        if veri["sorular"]:
            self._kaydet(tel, "SORU", veri)
            return [self._soru_mesaji(veri["sorular"][0], bilgiler)]
        if veri["sepet"]:
            self._kaydet(tel, "ONAY", veri)
            return [self._ozet_mesaji(tel, bayi, veri, bilgiler)]
        self.depo.konusma_kaydet(tel, "BOS", {})
        return ["\n\n".join(bilgiler + [self.k.mesaj(bos_mesaj)])]

    # ----------------------------------------------------------- düğmeler
    @staticmethod
    def _soru_mesaji(soru, onek=()) -> dict:
        """Soru metni; seçenekli sorularda düğme (3 seçeneğe kadar, adlar sığarsa) ya da liste (10'a kadar, tam ad açıklamada)."""
        metin = "\n\n".join([*onek, soru["metin"]])
        secenekler = [(str(i), s["etiket"]) for i, s in enumerate(soru.get("secenekler") or [], 1)]
        if not secenekler:
            return {"metin": metin}
        secenekler.append(("0", "Bu kalemi çıkar"))
        if len(secenekler) <= BUTON_SINIRI and all(len(f"{i}) {e}") <= 20 for i, e in secenekler):
            return {"metin": metin, "butonlar": {"tur": "buton", "secenekler": [
                {"id": i, "baslik": f"{i}) {e}"} for i, e in secenekler]}}
        if len(secenekler) <= LISTE_SINIRI:
            return {"metin": metin, "butonlar": {"tur": "liste", "secenekler": [
                {"id": i, "baslik": kisalt(f"{i}) {e}", 24), "aciklama": kisalt(e, 72)} for i, e in secenekler]}}
        return {"metin": metin}

    def _onay_jetonu(self, veri) -> str:
        # sepetin içeriği değişince jeton da değişir: eski özetin "Onayla"sı yeni sepeti onaylayamaz
        imza = f"{veri.get('sepet_id')}|{self._icerik_imzasi(veri.get('sepet', []))}"
        return hashlib.sha256(imza.encode()).hexdigest()[:12]

    def _ozet_mesaji(self, tel, bayi, veri, onek=()) -> dict:
        return {"metin": "\n\n".join([*onek, self._ozet(tel, bayi, veri)]),
                "butonlar": {"tur": "buton", "secenekler": [
                    {"id": f"onay:{self._onay_jetonu(veri)}", "baslik": "Onayla"},
                    {"id": f"iptal:{(veri.get('sepet_id') or '')[:12]}", "baslik": "İptal"}]}}

    def _detay(self, telefon: str, taslak_id: int) -> list:
        """Şablonla giden özetin tam metni; yalnız o özeti alan numaraya gider."""
        t = self.depo.taslak_al(taslak_id)
        if not t or t["tur"] not in ("icmal", "yeni_siparis") or telefon_normalize(t["alici"]) != gelen_numara(telefon):
            self.depo.log("detay_reddedildi", {"telefon": telefon, "taslak": taslak_id}, "yetkisiz ya da yok")
            return []
        return [{"tur": t["tur"], "metin": t["metin"], "alici": t["alici"]}]

    def _dugme(self, tel, bayi, durum, veri, eylem: str, jeton: str) -> list:
        if eylem == "onay" and durum == "ONAY" and jeton == self._onay_jetonu(veri):
            return self._onayla(tel, bayi, veri)
        if eylem == "iptal" and durum != "BOS" and jeton == (veri.get("sepet_id") or "")[:12]:
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.k.mesaj("iptal")]
        # eski bir özetin düğmesi: işlem yapma, güncel durumu yeniden göster
        self.depo.log("eski_dugme", {"telefon": tel, "dugme": f"{eylem}:{jeton}"}, durum)
        onek = [self.k.mesaj("ozet_gecersiz")]
        if durum == "SORU" and veri["sorular"]:
            return [self._soru_mesaji(veri["sorular"][0], onek)]
        if durum == "ONAY" and veri["sepet"]:
            return [self._ozet_mesaji(tel, bayi, veri, onek)]
        return ["\n\n".join(onek + [self.k.mesaj("onay_bekleyen_yok", son_siparis=self._son_siparis(tel))])]

    def _metni_isle(self, tel, bayi, veri, metin) -> list[str]:
        """Kural yolu: mesajı satır satır çözer (yapay zeka kapalıyken ya da hata verince)."""
        bilgiler: list[str] = []
        for ham in satirlara_bol(metin):
            s = satiri_coz(ham)
            if FIYAT_TALEBI.search(normalize(ham)):
                veri["fiyat_talebi"] = True
                if s.miktar is None:
                    continue
            atif = bool(GECMIS_ATIF.search(s.urun_metni))
            aranan = " ".join(_yalin(k) for k in GECMIS_ATIF.sub(" ", s.urun_metni).split()) if atif else s.urun_metni
            if atif:
                aranan = " ".join(k for k in aranan.split() if k not in _TEKRAR_DOLGU)
            if not aranan and not atif:
                continue
            if atif and not aranan:   # "geçen siparişimin aynısı olsun": ürün söylenmedi, son siparişin tamamı
                bilgiler += self._siparisi_tekrarla(tel, bayi, veri)
                continue
            miktar, birim = s.miktar, s.birim
            if birim in OLCU_BIRIMLERI and miktar and not atif:
                # "ayçiçek yağı 5 lt": ölçü ürünün boyutu olabilir (ürün koliyle satılıyorsa miktar ayrıca sorulur)
                boyutlu = f"{aranan} {miktar:g} {birim}"
                e = urun_eslestir(boyutlu, self.k.urunler)
                if e.durum == "kesin" and urun_birimi(e.urun) != birim and f"{miktar:g}" in normalize(e.urun["ad"]).split():
                    aranan, miktar, birim = boyutlu, None, None
            bilgiler += self._kalem_isle(tel, bayi, veri, aranan, miktar, birim, ham, atif, sohbet_atla=True)
        return bilgiler

    def _kalem_isle(self, tel, bayi, veri, aranan, miktar, birim, satir, gecmise_atif=False, sohbet_atla=False) -> list[str]:
        """Tek kalemi ürüne bağlar: geçmişe atıfsa önce bayinin geçmiş siparişleri, sonra ürün listesi."""
        bilgiler: list[str] = []
        if gecmise_atif:
            adaylar = []
            for kalem, siparis in self._gecmisten_coz(tel, aranan):
                u = self.k.urun(kalem["kod"])
                if u and u.get("aktif", True):
                    adaylar.append((u, {"siparis_no": siparis["siparis_no"], "tarih": siparis["tarih"]}))
            if len(adaylar) == 1:
                b = self._kalem_degerlendir(tel, bayi, veri, adaylar[0][0], miktar, birim, satir, kaynak=adaylar[0][1])
                return [b] if b else []
            if adaylar:
                secenekler = [{"etiket": f"{u['ad']} ({u.get('birim', '')}), son: {tarih_yaz(kay['tarih'])}",
                               "eylem": {"urun": u["kod"], "miktar": miktar, "birim": birim, "satir": satir, "kaynak": kay}}
                              for u, kay in adaylar]
                self._soru_ekle(veri, "gecmis_secim_sorusu", secenekler, satir=satir)
                return []
            bilgiler.append(self.k.mesaj("gecmiste_yok", satir=satir))
            gerekli = self._onemli_kelimeler(aranan)
            if not gerekli:
                return bilgiler
            # tarif kısa ("yağ"): yalnız tarife uyan ürünleri seçenek yap, alakasız ürün önerme
            uyan = [u for u in self.k.urunler if u.get("aktif", True)
                    and all(any(_kelime_uyar(t, w) for w in _urun_kelimeleri(u)) for t in gerekli)]
            if 1 <= len(uyan) <= LISTE_SINIRI - 1:
                self._secim_sorusu_ekle(tel, veri, "secim_sorusu", uyan, miktar, birim, satir)
                return bilgiler
        e = urun_eslestir(aranan, self.k.urunler, birim)
        if e.durum != "kesin" and miktar is None and birim is None and sohbet_atla and not gecmise_atif and (
                e.durum == "bulunamadi" or e.skor < 80):
            # miktarı da birimi de olmayan, ürüne benzemeyen satır: sohbet sayılır, sorulmaz
            self.depo.log("satir_atlandi", {"telefon": tel, "satir": satir}, e.durum)
            return bilgiler
        if e.durum == "kesin":
            b = self._kalem_degerlendir(tel, bayi, veri, e.urun, miktar, birim, satir)
            if b:
                bilgiler.append(b)
        elif e.adaylar:
            # tarif ürün adında geçiyorsa ("makarna", "yağ") hangisi sorulur; geçmiyorsa ("zeytin" -> Zeytinyağı) ürünün
            # listede olmadığı söylenir ve yakın ürünler önerilir (uydurma eşleşme yapılmaz)
            sorgu = {ek_at(k) for k in normalize(aranan).split()} | set(normalize(aranan).split())
            adda = any(sorgu & {x for w in normalize(u.get("ad", "")).split() for x in (w, ek_at(w))} for u in e.adaylar)
            anahtar = "secim_sorusu" if e.durum == "belirsiz" and (e.guclu or adda) else "bulunamadi_sorusu"
            self._secim_sorusu_ekle(tel, veri, anahtar, e.adaylar, miktar, birim, satir)
        else:
            self.depo.log("urun_bulunamadi", {"telefon": tel, "satir": satir}, None)
            bilgiler.append(self.k.mesaj("bulunamadi_adaysiz", satir=satir))
        return bilgiler

    def _secim_sorusu_ekle(self, tel, veri, anahtar, adaylar, miktar, birim, satir):
        """Seçenekli soru; bayinin daha önce aldığı ürünler üstte ve işaretli (seçimi yine bayi yapar)."""
        alinan = {k["kod"] for s in self._gecmis_siparisler(tel) for k in s["kalemler"]}
        adaylar = sorted(adaylar, key=lambda u: u["kod"] not in alinan)
        secenekler = [{"etiket": f"{u['ad']} ({u.get('birim', '')})" + (" (geçen sefer aldınız)" if u["kod"] in alinan else ""),
                       "eylem": {"urun": u["kod"], "miktar": miktar, "birim": birim, "satir": satir}} for u in adaylar]
        self._soru_ekle(veri, anahtar, secenekler, satir=satir)

    # ------------------------------------------------------- geçmiş siparişler
    def _gecmis_siparisler(self, tel, adet: int = GECMIS_SIPARIS_ADET) -> list[dict]:
        """Bayinin son siparişleri (iptaller hariç), en yeni önce."""
        bas = (self._simdi() - timedelta(days=GECMIS_SIPARIS_GUN)).strftime("%Y-%m-%d")
        liste = [s for s in self.depo.siparisler(baslangic=bas, ara=tel, limit=200)
                 if s["telefon"] == tel and not s["durum"].startswith("iptal")]
        return sorted(liste, key=lambda s: (s["tarih"], s["siparis_no"]), reverse=True)[:adet]

    def _onemli_kelimeler(self, aranan: str) -> list[str]:
        """Tariften ürün listesinde karşılığı olan kelimeler (kişi adı, hitap, birim elenir)."""
        tum = set().union(*(_urun_kelimeleri(u) for u in self.k.urunler)) if self.k.urunler else set()
        sonuc = []
        for t in (_yalin(k) for k in normalize(aranan).split()):
            if t in DOLGU_KELIMELERI or birim_bul(t):
                continue
            if any(_kelime_uyar(t, w) for w in tum):
                sonuc.append(t)
        return sonuc

    def _gecmisten_coz(self, tel, aranan) -> list[tuple[dict, dict]]:
        """Tarife uyan ürünleri, onları içeren EN SON siparişten döner: [(kalem, sipariş)]."""
        gerekli = self._onemli_kelimeler(aranan)
        for s in self._gecmis_siparisler(tel):
            bulunan, kodlar = [], set()
            for k in s["kalemler"]:
                kelimeler = _urun_kelimeleri(self.k.urun(k["kod"]) or k)
                if k["kod"] not in kodlar and all(any(_kelime_uyar(t, w) for w in kelimeler) for t in gerekli):
                    bulunan.append((k, s))
                    kodlar.add(k["kod"])
            if bulunan:
                return bulunan
        return []

    # ------------------------------------------------- olağan dışı miktar
    def _onceki_en_fazla(self, tel, kod) -> tuple[float | None, bool]:
        """Bayinin bu üründe aldığı en büyük miktar; hiç almadıysa bütün bayilerinki; hiç yoksa None.
        İkinci değer: miktar bayinin kendi geçmişinden mi (yalnız o zaman bayiye gösterilir)."""
        miktarlar = [k["miktar"] for s in self._gecmis_siparisler(tel, 1000) for k in s["kalemler"] if k["kod"] == kod]
        if miktarlar:
            return max(miktarlar), True
        bas = (self._simdi() - timedelta(days=GECMIS_SIPARIS_GUN)).strftime("%Y-%m-%d")
        miktarlar = [k["miktar"] for s in self.depo.siparisler(baslangic=bas, limit=2000)
                     if not s["durum"].startswith("iptal") for k in s["kalemler"] if k["kod"] == kod]
        return (max(miktarlar) if miktarlar else None), False

    def _olagan_disi_mi(self, tel, kod, miktar) -> tuple[float | None, bool]:
        """Miktar alışılmadıksa (önceki en büyük miktar, bayinin kendi geçmişi mi) döner, değilse (None, False)."""
        try:
            kat = float(self.k.ayar_degeri("olagan_disi_kat", str(OLAGAN_DISI_KAT)).replace(",", "."))
        except ValueError:
            kat = OLAGAN_DISI_KAT
        onceki, kendi = self._onceki_en_fazla(tel, kod)
        if onceki and miktar > kat * onceki and miktar - onceki >= OLAGAN_DISI_FARK:
            return onceki, kendi
        if onceki is None and miktar >= OLAGAN_DISI_MUTLAK:   # hiç alınmamış üründe çok büyük miktar
            return 0.0, False
        return None, False

    def _yeni_miktar(self, tel, bayi, veri, yeni) -> list:
        """Bekleyen teyit ya da stok sorusuna bayi doğrudan yeni miktar yazdı ("50 koli"): kalem o miktarla yeniden
        değerlendirilir (eski istek sepete hiç girmemişti, yerine geçer)."""
        soru = veri["sorular"].pop(0)
        urun = self.k.urun(soru["kod"])
        bilgiler = []
        if urun and yeni is not None:
            b = self._kalem_degerlendir(tel, bayi, veri, urun, float(yeni), None, soru.get("satir", ""), soru.get("kaynak"))
            if b:
                bilgiler.append(b)
        return self._devam(tel, bayi, veri, bilgiler)

    def _son_fiyat(self, tel, kod) -> float | None:
        for s in self._gecmis_siparisler(tel):
            for k in s["kalemler"]:
                if k["kod"] == kod and k.get("fiyat") is not None:
                    return float(k["fiyat"])
        return None

    def _siparisi_tekrarla(self, tel, bayi, veri, s: dict | None = None) -> list[str]:
        """Siparişi (verilmezse sonuncusunu) sepete yeniden koyar: stok, fiyat ve iskonto bugünkü değerdir, onay yine bayidedir."""
        if s is None:
            gecmis = self._gecmis_siparisler(tel, 1)
            if not gecmis:
                return [METIN["gecmis_siparis_yok"]]
            s = gecmis[0]
        kaynak = {"siparis_no": s["siparis_no"], "tarih": s["tarih"]}
        bilgiler = []
        for k in s["kalemler"]:
            u = self.k.urun(k["kod"])
            if not u or not u.get("aktif", True):
                bilgiler.append(f"{k['ad']} artık listemizde yok, bu kalemi eklemedim.")
                continue
            b = self._kalem_degerlendir(tel, bayi, veri, u, k["miktar"], None, k["ad"], kaynak=kaynak)
            if b:
                bilgiler.append(b)
        return bilgiler

    def _siparis_durumu(self, tel) -> str:
        son = [s for s in self.depo.siparisler(ara=tel, limit=50) if s["telefon"] == tel][:3]
        if not son:
            return self.k.mesaj("siparis_durumu_yok")
        satirlar = []
        for s in son:
            durum = SIPARIS_DURUMLARI.get(s["durum"].replace("_fiyat_eksik", ""), s["durum"])
            satirlar.append(f"- {s['siparis_no']} ({tarih_yaz(s['tarih'])}): {durum}, {para(s['toplam'])} TL")
        return self.k.mesaj("siparis_durumu", siparisler="\n".join(satirlar))

    # ------------------------------------------------------------ yapay zeka
    def _yz_katalog(self, tel, veri, metin) -> str:
        urunler = sorted((u for u in self.k.urunler if u.get("aktif", True)), key=lambda u: u["kod"])
        if len(urunler) <= YZ_TAM_LISTE_SINIRI:
            return "ÜRÜN LİSTESİ (ad | birim):\n" + "\n".join(f"{u['ad']} | {u.get('birim', '')}" for u in urunler)
        # büyük liste: mesaja yakın ürünler + bayinin son siparişleri, sepeti ve bekleyen sorunun seçenekleri
        ek = [k["kod"] for k in veri.get("sepet", [])]
        ek += [s["eylem"]["urun"] for q in veri.get("sorular", [])[:1] for s in q.get("secenekler", [])
               if (s.get("eylem") or {}).get("urun")]
        ek += [k["kod"] for s in self._gecmis_siparisler(tel, 5) for k in s["kalemler"]]
        secilen = self.arama.adaylar(metin, urunler, ek, k=YZ_ADAY_SAYISI)
        return ("ÜRÜN LİSTESİ (bu mesaja en yakın ürünler; istenen ürün listede yoksa aranan'a bayinin yazdığını aynen yaz)"
                " (ad | birim):\n" + "\n".join(f"{u['ad']} | {u.get('birim', '')}" for u in secilen))

    def _yz_baglam(self, tel, bayi, durum, veri) -> str:
        parcalar = [f"BAYİ: {bayi['bayi_adi']}",
                    "KONUŞMA DURUMU: " + {"SORU": "bayiye bir soru soruldu, cevap bekleniyor",
                                          "ONAY": "sepet özeti gönderildi, onay bekleniyor"}.get(durum, "yeni mesaj")]
        if durum == "SORU" and veri.get("sorular"):
            parcalar.append("BEKLEYEN SORU:\n" + veri["sorular"][0]["metin"])
        if veri.get("sepet"):
            parcalar.append("SEPET:\n" + "\n".join(f"- {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']}" for k in veri["sepet"]))
        gecmis = self._gecmis_siparisler(tel, 5)
        parcalar.append("SON SİPARİŞLER:\n" + ("\n".join(
            f"- {s['siparis_no']} ({tarih_yaz(s['tarih'])}): "
            + ", ".join(f"{k['ad']} {miktar_yaz(k['miktar'])} {k['birim']}" for k in s["kalemler"])
            for s in gecmis) or "yok"))
        return "\n\n".join(parcalar)

    def _yorumla(self, tel, bayi, durum, veri, metin):
        """Yapay zeka yorumu; kapalıysa ya da hata verirse None (kural yolu çalışır)."""
        if not (self.yz and self.yz.hazir):
            return None
        bas = time.perf_counter()
        try:
            yorum = self.yz.yorumla(self._yz_katalog(tel, veri, metin), self._yz_baglam(tel, bayi, durum, veri), metin)
        except Exception as e:
            self.depo.log("yapay_zeka", {"telefon": tel, "metin": metin}, None,
                          int((time.perf_counter() - bas) * 1000), f"{type(e).__name__}: {e}")
            return None
        self.depo.log("yapay_zeka", {"telefon": tel, "metin": metin},
                      {"yorum": yorum.model_dump(), **(self.yz.son_olcum or {})}, int((time.perf_counter() - bas) * 1000))
        return yorum

    @staticmethod
    def _guvenli_cevap(cevap: str) -> str | None:
        """Yapay zekanın serbest cevabı yalnız rakamsız, kısa ve linksizse gider (fiyat, saat, teslim sözü veremez)."""
        c = (cevap or "").strip()
        if not c or len(c) > 400 or re.search(r"\d", c) or "http" in c.lower() or "www" in c.lower():
            return None
        if set(normalize(c).split()) & _YASAK_CEVAP:   # fiyat, indirim, bedava, stok sözü yapay zekadan gitmez
            return None
        return c

    def _yorum_uygula(self, tel, bayi, durum, veri, y, notlar=()) -> list:
        d = getattr(y, "duzenleme", None)
        if d is not None and not y.kalemler:
            tur = {"cikar": "kalem_cikar", "miktar_ayarla": "miktar_ayarla", "sepet_goster": "sepet_goster",
                   "beklet": "beklet", "fiyat_sor": "fiyat_sor", "daha_ekle": "kaleme_ekle"}.get(d.islem)
            if tur and not (tur in ("miktar_ayarla", "kaleme_ekle") and not d.miktar):
                sonuc = self._komut_uygula(tel, bayi, durum, veri, Komut(tur, hedef=d.hedef or ("son" if tur != "fiyat_sor" else ""),
                                                                         miktar=d.miktar))
                if sonuc is not None:
                    return sonuc
        if y.niyet == "iptal" and not y.kalemler:
            if durum == "BOS":
                return [METIN["iptal_bos"]]
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.k.mesaj("iptal")]
        if y.fiyat_talebi:
            veri["fiyat_talebi"] = True
        if y.kalemler or y.tum_siparisi_tekrarla:
            bilgiler = self._siparisi_tekrarla(tel, bayi, veri) if y.tum_siparisi_tekrarla else []
            for k in y.kalemler:
                birim = birim_bul(normalize(k.birim)) if k.birim else None
                miktar = k.miktar
                if miktar is not None and _EKSI.search(k.satir or ""):   # yapay zeka eksiyi atmış olabilir
                    miktar = -abs(miktar)
                bilgiler += self._kalem_isle(tel, bayi, veri, k.aranan, miktar, birim, k.satir or k.aranan, k.gecmise_atif)
            return self._devam(tel, bayi, veri, list(notlar) + bilgiler)
        if y.niyet == "siparis_durumu":
            yanit = self._siparis_durumu(tel)
        elif y.niyet == "onay" and durum == "ONAY":
            yanit = self.k.mesaj("onay_hatirlat")
        else:
            yanit = self._guvenli_cevap(y.cevap) if y.niyet in ("sohbet", "diger") else None
        if durum == "SORU" and veri.get("sorular"):
            self.depo.konusma_kaydet(tel, "SORU", veri)
            return [self._soru_mesaji(veri["sorular"][0], [yanit or self.k.mesaj("gecersiz_secim")])]
        if durum == "ONAY" and veri.get("sepet") and (y.niyet == "onay" or y.fiyat_talebi or not yanit):
            self.depo.konusma_kaydet(tel, "ONAY", veri)
            return [self._ozet_mesaji(tel, bayi, veri, [yanit] if yanit else [])]
        return [yanit or self.k.mesaj("anlasilmadi")]

    def _soru_ekle(self, veri, anahtar, secenekler=None, tur="secim", ozel_metin=None, **alanlar):
        liste = "\n".join(f"{i}) {s['etiket']}" for i, s in enumerate(secenekler or [], 1))
        metin = ozel_metin.format(secenekler=liste, **alanlar) if ozel_metin else self.k.mesaj(anahtar, secenekler=liste, **alanlar)
        veri["sorular"].append({"tur": tur, "metin": metin,
                                "secenekler": secenekler or [], **{k: v for k, v in alanlar.items() if k in ("kod", "satir", "birim", "kaynak")}})

    def _kalem_degerlendir(self, tel, bayi, veri, urun, miktar, yazilan_birim, satir, kaynak=None, teyitli=None) -> str | None:
        """Kalemi sepete koyar ya da gerekli soruyu kuyruğa ekler. Bilgi mesajı dönebilir.
        kaynak: ürün bayinin geçmiş siparişinden bulunduysa {"siparis_no", "tarih"} (özette gösterilir).
        teyitli: bayi alışılmadık miktarı teyit ettiyse önceki en büyük miktar (kalem işaretlenir, yeniden sorulmaz)."""
        birim = urun_birimi(urun)
        if miktar is None:
            self._soru_ekle(veri, "miktar_sorusu", tur="miktar", urun=urun["ad"], birim=urun.get("birim", ""), kod=urun["kod"],
                            satir=satir, kaynak=kaynak)
            return None
        if miktar <= 0:   # eksi ya da sıfır miktar kabul edilmez, doğru miktar sorulur
            self._soru_ekle(veri, "miktar_sorusu", tur="miktar", ozel_metin=METIN["miktar_pozitif"], urun=urun["ad"],
                            birim=urun.get("birim", ""), kod=urun["kod"], satir=satir, kaynak=kaynak)
            return None
        if yazilan_birim and yazilan_birim != birim:
            if (yazilan_birim not in OLCU_BIRIMLERI and birim not in OLCU_BIRIMLERI and math.isfinite(miktar)
                    and float(miktar).is_integer() and miktar <= MIKTAR_UST_SINIRI):
                # ambalaj farkı ("10 adet" ama ürün koliyle satılıyor): yazılan sayı atılmaz, aynı sayıda satış birimi sorulur
                b, m = urun.get("birim", ""), miktar_yaz(miktar)
                self._soru_ekle(veri, "birim_uyumsuz", [
                    {"etiket": f"Evet, {m} {b}", "eylem": {"urun": urun["kod"], "miktar": miktar, "satir": satir,
                                                           "kaynak": kaynak, "teyitli": None}},
                    {"etiket": "Miktarı değiştireceğim", "eylem": {"yeniden": True}}],
                    tur="teyit", ozel_metin=METIN["birim_teyit"], urun=urun["ad"], urun_birim=b, miktar=m,
                    yazilan_birim=yazilan_birim, kod=urun["kod"], satir=satir, kaynak=kaynak)
            else:
                self._soru_ekle(veri, "birim_uyumsuz", tur="miktar", urun=urun["ad"], urun_birim=urun.get("birim", ""),
                                yazilan_birim=yazilan_birim, kod=urun["kod"], satir=satir, kaynak=kaynak)
            return None
        if not math.isfinite(miktar) or miktar > MIKTAR_UST_SINIRI:  # 309+ hane sonsuz sayı olur, toplam NaN çıkar
            return f"{urun['ad']} için yazılan miktar çok büyük. Lütfen miktarı kontrol edip yeniden yazın."
        if birim not in OLCU_BIRIMLERI and not float(miktar).is_integer():   # "2,5 koli" olmaz; kg/l olur
            self._soru_ekle(veri, "miktar_sorusu", tur="miktar", ozel_metin=METIN["ondalik"], urun=urun["ad"],
                            birim=urun.get("birim", ""), kod=urun["kod"], satir=satir, kaynak=kaynak)
            return None
        sepetteki = sum(k["miktar"] for k in veri["sepet"] if k["kod"] == urun["kod"])
        onceki, kendi = (None, False) if teyitli is not None else self._olagan_disi_mi(tel, urun["kod"], sepetteki + miktar)
        if onceki is not None:
            # yanlış yazılmış olabilir ("50" yerine "500"): stok ve özetten önce bayiye sorulur.
            # Ölçü başka bayilerin alımından geliyorsa miktar bayiye söylenmez (başka bayinin bilgisi).
            toplam, b = miktar_yaz(sepetteki + miktar), urun.get("birim", "")
            self._soru_ekle(veri, "miktar_teyit_sorusu" if kendi else "miktar_teyit_sorusu_genel", [
                {"etiket": f"Evet, {toplam} {b} doğru", "eylem": {"urun": urun["kod"], "miktar": miktar, "satir": satir,
                                                                   "kaynak": kaynak, "teyitli": onceki}},
                {"etiket": "Miktarı değiştireceğim", "eylem": {"yeniden": True}}],
                tur="teyit", urun=urun["ad"], miktar=toplam, birim=b, onceki=miktar_yaz(onceki),
                kod=urun["kod"], satir=satir, kaynak=kaynak)
            return None
        stok = urun.get("stok")
        if stok is not None and sepetteki + miktar > stok:
            kalan = max(0.0, stok - sepetteki)
            self.depo.stok_yok_ekle(self._gun(), tel, bayi["bayi_adi"], urun, sepetteki + miktar, stok)
            alt = self.k.alternatif(urun)
            secenekler = []
            if kalan > 0:
                secenekler.append({"etiket": f"Stoktaki {miktar_yaz(kalan)} {urun.get('birim', '')} kadarını ekle",
                                   "eylem": {"urun": urun["kod"], "miktar": kalan, "kaynak": kaynak}})
            if alt:
                alt_miktar = min(miktar, alt["stok"]) if alt.get("stok") is not None else miktar
                secenekler.append({"etiket": f"Yerine {miktar_yaz(alt_miktar)} {alt.get('birim', '')} {alt['ad']} ({para(alt.get('fiyat'))} TL)",
                                   "eylem": {"urun": alt["kod"], "miktar": alt_miktar}})
            if not secenekler:
                return f"{urun['ad']} şu an stokta yok ve uygun alternatif bulunamadı, bu kalemi çıkardım."
            # kod/satir: bayi seçmek yerine yeni miktar yazarsa ("50 koli") kalem o miktarla yeniden değerlendirilir
            if kalan > 0:
                self._soru_ekle(veri, "stok_az", secenekler, urun=urun["ad"], stok=miktar_yaz(kalan), miktar=miktar_yaz(miktar),
                                birim=urun.get("birim", ""), kod=urun["kod"], satir=satir, kaynak=kaynak)
            else:
                self._soru_ekle(veri, "stok_yok", secenekler, urun=urun["ad"], kod=urun["kod"], satir=satir, kaynak=kaynak)
            return None
        isaret = {"olagan_disi": True, "olagan_onceki": teyitli} if teyitli is not None else {}
        for k in veri["sepet"]:
            if k["kod"] == urun["kod"]:
                k["miktar"] += miktar
                if kaynak and not k.get("kaynak"):
                    k["kaynak"] = kaynak
                k.update(isaret)
                break
        else:
            veri["sepet"].append({"kod": urun["kod"], "ad": urun["ad"], "birim": urun.get("birim", ""),
                                  "miktar": miktar, "fiyat": urun.get("fiyat"), "stok_eksik": stok is None,
                                  **({"kaynak": kaynak} if kaynak else {}), **isaret})
        return None

    def _soru_cevabi(self, tel, bayi, veri, metin) -> list:
        soru = veri["sorular"][0]
        n = normalize(metin)
        if _EKSI.search(metin or "") and len(n.split()) <= 3:   # "-5": normalize eksiyi siler, ayrıca bakılır
            return [self._soru_mesaji(soru, [METIN["eksi_cevap"]])]
        if soru["tur"] == "teyit" and n and set(n.split()) <= TEYIT_KELIMELERI:   # "evet doğru" = 1. seçenek
            n = "1"
        sayi = re.fullmatch(r"\d+(?:\.\d+)?", n)
        yeni_miktar_olur = soru["tur"] == "teyit" or (soru["tur"] == "secim" and soru.get("kod"))  # teyit ya da stok sorusu
        if not sayi and (soru["tur"] == "miktar" or yeni_miktar_olur):
            s = satiri_coz(metin)  # "10 koli"
            if s.miktar is not None and not s.urun_metni:
                if yeni_miktar_olur:
                    return self._yeni_miktar(tel, bayi, veri, s.miktar)
                n, sayi = f"{s.miktar:g}", True
        if not sayi:
            yorum = self._yorumla(tel, bayi, "SORU", veri, metin)
            if yorum is not None and yeni_miktar_olur and not yorum.kalemler and (
                    yorum.miktar_duzeltme is not None or (yorum.secim_veya_miktar or 0) > len(soru["secenekler"])):
                return self._yeni_miktar(tel, bayi, veri, yorum.miktar_duzeltme or yorum.secim_veya_miktar)
            if yorum is not None:
                if yorum.secim_veya_miktar is not None and yorum.secim_veya_miktar >= 0 and not yorum.kalemler \
                        and not yorum.tum_siparisi_tekrarla:
                    n, sayi = f"{yorum.secim_veya_miktar:g}", True
                else:
                    return self._yorum_uygula(tel, bayi, "SORU", veri, yorum)
        if not sayi:
            # rakam değilse ek sipariş olabilir: kalemleri işle, mevcut soruyu tekrar sor
            ek_var = any(satiri_coz(h).urun_metni for h in satirlara_bol(metin))
            if ek_var and not (set(n.split()) & ONAY_KELIMELERI):
                bilgiler = self._metni_isle(tel, bayi, veri, metin)
                return self._devam(tel, bayi, veri, bilgiler)
            return [self._soru_mesaji(soru, [self.k.mesaj("gecersiz_secim")])]
        deger = float(n)
        if soru["tur"] != "miktar" and not deger.is_integer():   # seçim numarası buçuklu olmaz ("1.9" -> 1 değil)
            return [self._soru_mesaji(soru, [self.k.mesaj("gecersiz_secim")])]
        veri["sorular"].pop(0)
        bilgiler: list[str] = []
        if soru["tur"] == "teyit":
            secim = int(deger)
            if secim == 1:
                e = soru["secenekler"][0]["eylem"]
                urun = self.k.urun(e["urun"])
                if urun:
                    b = self._kalem_degerlendir(tel, bayi, veri, urun, e["miktar"], None, e.get("satir", ""), e.get("kaynak"),
                                                teyitli=e["teyitli"])
                    if b:
                        bilgiler.append(b)
            elif secim == 2:
                urun = self.k.urun(soru["kod"]) or {}
                self._soru_ekle(veri, "miktar_sorusu", tur="miktar", urun=urun.get("ad", ""), birim=urun.get("birim", ""),
                                kod=soru["kod"], satir=soru.get("satir", ""), kaynak=soru.get("kaynak"))
                veri["sorular"].insert(0, veri["sorular"].pop())  # yeni miktar sorusu sıranın başına
            elif secim != 0:
                veri["sorular"].insert(0, soru)
                return [self._soru_mesaji(soru, [self.k.mesaj("gecersiz_secim")])]
        elif soru["tur"] == "miktar":
            if deger > 0:
                urun = self.k.urun(soru["kod"])
                if urun:
                    b = self._kalem_degerlendir(tel, bayi, veri, urun, deger, None, soru.get("satir", ""), soru.get("kaynak"))
                    if b:
                        bilgiler.append(b)
        else:
            secim = int(deger)
            if secim == 0:
                pass
            elif 1 <= secim <= len(soru["secenekler"]):
                eylem = soru["secenekler"][secim - 1]["eylem"]
                urun = self.k.urun(eylem["urun"])
                if urun:
                    b = self._kalem_degerlendir(tel, bayi, veri, urun, eylem.get("miktar"), eylem.get("birim"), eylem.get("satir", ""),
                                                eylem.get("kaynak"))
                    if b:
                        bilgiler.append(b)
            else:
                veri["sorular"].insert(0, soru)
                return [self._soru_mesaji(soru, [self.k.mesaj("gecersiz_secim")])]
        return self._devam(tel, bayi, veri, bilgiler)

    # ------------------------------------------------------------- özet/onay
    def _hesapla(self, bayi, veri) -> dict:
        kalemler, ara, eksik = [], 0.0, False
        for k in veri["sepet"]:
            tutar = None if k["fiyat"] is None else round(k["fiyat"] * k["miktar"], 2)
            if tutar is None:
                eksik = True
            else:
                ara += tutar
            kalemler.append({**k, "tutar": tutar})
        oran = float(bayi.get("iskonto_orani") or 0)
        iskonto = round(ara * oran / 100, 2)
        return {"kalemler": kalemler, "ara_toplam": round(ara, 2), "iskonto_orani": oran,
                "iskonto": iskonto, "toplam": round(ara - iskonto, 2), "fiyat_eksik": eksik}

    def _ozet(self, tel, bayi, veri) -> str:
        h = self._hesapla(bayi, veri)
        satirlar = []
        for i, k in enumerate(h["kalemler"], 1):
            not_ = " (stok bilgisi eksik)" if k.get("stok_eksik") else ""
            if k.get("kaynak"):
                not_ += f" (geçen siparişinizden: {k['kaynak']['siparis_no']})"
            satirlar.append(f"{i}. {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']} x {para(k['fiyat'])} = {para(k['tutar'])} TL{not_}")
        metin = self.k.mesaj("ozet", bayi=bayi["bayi_adi"], kalemler="\n".join(satirlar), ara_toplam=para(h["ara_toplam"]),
                             iskonto_orani=miktar_yaz(h["iskonto_orani"]), iskonto=para(h["iskonto"]), toplam=para(h["toplam"]))
        if veri.get("fiyat_talebi"):
            notlar = []
            for k in h["kalemler"]:
                eski = self._son_fiyat(tel, k["kod"])
                if eski is not None and k["fiyat"] is not None and abs(eski - k["fiyat"]) > 0.005:
                    notlar.append(f"{k['ad']}: geçen siparişinizde {para(eski)} TL, bugün {para(k['fiyat'])} TL.")
            metin += "\n\n" + "\n".join(notlar + [self.k.mesaj("fiyat_talebi_notu")])
        if h["fiyat_eksik"]:
            metin += "\n\nDikkat: bazı ürünlerin fiyatı listede eksik, toplam kesin değil. Fiyatı satış ekibi teyit edecek."
        ayni = self._ayni_icerik_bugun(tel, h["kalemler"])
        if ayni:
            metin += f"\n\nDikkat: aynı içerikli bir sipariş bugün {ayni} numarasıyla zaten kaydedildi. Yeniden ONAY yazarsanız ikinci bir sipariş açılır."
        if not self.mesai_icinde():
            metin += "\n\n" + self.k.mesaj("mesai_disi_notu")
        return metin

    @staticmethod
    def _icerik_imzasi(kalemler) -> str:
        return json.dumps(sorted((k["kod"], k["miktar"]) for k in kalemler))

    def _ayni_icerik_bugun(self, tel, kalemler) -> str | None:
        imza = self._icerik_imzasi(kalemler)
        for s in self.depo.siparisler(gun=self._gun()):
            if s["telefon"] == tel and not s["durum"].startswith("iptal") and self._icerik_imzasi(s["kalemler"]) == imza:
                return s["siparis_no"]
        return None

    def _sepeti_tazele(self, tel, bayi, veri) -> list[str]:
        """Özetten sonra fiyat, stok ya da satış durumu değiştiyse sepeti günceller; değişiklik notlarını döner.
        Not dönerse sipariş kaydedilmez, bayiye yeni özet (ya da stok sorusu) gider ve yeniden onay beklenir."""
        notlar, kalan = [], []
        for k in veri["sepet"]:
            urun = self.k.urun(k["kod"])
            if not urun or not urun.get("aktif", True):
                notlar.append(f"{k['ad']} artık satışta değil, sepetten çıkarıldı.")
                continue
            if urun.get("fiyat") != k["fiyat"]:
                notlar.append(f"{k['ad']} fiyatı {para(k['fiyat'])} TL iken {para(urun.get('fiyat'))} TL oldu.")
                k["fiyat"] = urun.get("fiyat")
            stok = urun.get("stok")
            k["stok_eksik"] = stok is None
            if stok is not None and k["miktar"] > stok:
                notlar.append(f"{k['ad']} için stok azaldı.")
                # kalem yeniden değerlendirilir: stok sorusu kuyruğa girer (teyit edilmiş miktar yeniden sorulmaz)
                veri["sepet"] = kalan
                self._kalem_degerlendir(tel, bayi, veri, urun, k["miktar"], None, "", k.get("kaynak"), k.get("olagan_onceki"))
                kalan = veri["sepet"]
                continue
            kalan.append(k)
        veri["sepet"] = kalan
        return notlar

    def _onayla(self, tel, bayi, veri) -> list[str]:
        if not veri.get("sepet"):
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.k.mesaj("bos_sepet")]
        notlar = self._sepeti_tazele(tel, bayi, veri)
        if notlar:
            self.depo.log("sepet_tazelendi", {"telefon": tel}, notlar)
            return self._devam(tel, bayi, veri, notlar)
        h = self._hesapla(bayi, veri)
        an = self._simdi()
        mesai = self.mesai_icinde(an)
        # sepet_id her sepet için tekildir: aynı onay iki kez gelirse ikinci kayıt açılmaz
        sepet_hash = hashlib.sha256(f"{tel}|{veri.get('sepet_id')}".encode()).hexdigest()
        siparis = {"gun": an.strftime("%Y-%m-%d"), "tarih": an.strftime("%Y-%m-%d %H:%M"), "telefon": tel,
                   "bayi_adi": bayi["bayi_adi"], "kalemler": h["kalemler"], "ara_toplam": h["ara_toplam"],
                   "iskonto_orani": h["iskonto_orani"], "iskonto": h["iskonto"], "toplam": h["toplam"],
                   "durum": ("yeni" if mesai else "sabah_islenecek") + ("_fiyat_eksik" if h["fiyat_eksik"] else ""),
                   "sepet_hash": sepet_hash}
        kontrol = self.k.ayar_degeri("personel_kontrolu", "acik") != "kapali"
        if kontrol:  # son kontrol toptancının personelinde: onaylayana kadar hazırlığa geçmez
            siparis["durum"] = "kontrol_bekliyor" + ("_fiyat_eksik" if h["fiyat_eksik"] else "")
        no, yeni = self.depo.siparis_kaydet(siparis)   # kayıt başarısızsa hata atar: başarı mesajı gitmez
        try:
            self.depo.konusma_kaydet(tel, "BOS", {})
        except Exception as e:   # sipariş kayıtlı; sepet açık kalırsa yeniden onay "zaten kayıtlı" der
            self.depo.log("konusma_kapatilamadi", {"telefon": tel, "siparis_no": no}, None, hata=f"{type(e).__name__}: {e}")
        if not yeni:
            self.depo.log("mukerrer_siparis", {"telefon": tel, "siparis_no": no}, "engellendi")
            return [self.k.mesaj("mukerrer", siparis_no=no)]
        self.depo.log("siparis_kaydedildi", {"telefon": tel},
                      {"siparis_no": no, "toplam": h["toplam"], "fiyat_talebi": bool(veri.get("fiyat_talebi"))})
        try:
            self.k.yenile()  # stok düştü
        except Exception as e:
            self.depo.log("katalog_yenilenemedi", {"siparis_no": no}, None, hata=f"{type(e).__name__}: {e}")
        anahtar = "onaylandi" if mesai else "onaylandi_mesai_disi"
        kalemler = "\n".join(f"- {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']}" for k in h["kalemler"])
        bildirim = self.k.mesaj("yeni_siparis", siparis_no=no, bayi=bayi["bayi_adi"], kalemler=kalemler, toplam=para(h["toplam"]),
                                 tarih=an.strftime("%d.%m.%Y"), saat=an.strftime("%H:%M"))
        if veri.get("fiyat_talebi"):
            bildirim += "\n" + self.k.mesaj("yeni_siparis_fiyat_notu")
        olagan = [k for k in h["kalemler"] if k.get("olagan_disi")]
        if olagan:
            bildirim += "\n" + self.k.mesaj("yeni_siparis_olagan_disi", kalemler="\n".join(
                f"- {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']} "
                + (f"(daha önce en fazla {miktar_yaz(k['olagan_onceki'])})" if k.get("olagan_onceki") else "(daha önce alınmamış)")
                for k in olagan))
        bayiye = self.k.mesaj(anahtar, siparis_no=no, toplam=para(h["toplam"]))
        if kontrol:
            bildirim += "\n" + self.k.mesaj("yeni_siparis_kontrol_notu")
            bayiye += "\n\n" + self.k.mesaj("kontrol_notu")
        bayiye += "\n\n" + siparis_metni({**siparis, "siparis_no": no})
        # satır düğmeleri yalnız Telegram'da görünür, WhatsApp gövdesine girmez
        return [{"metin": bayiye, "butonlar": {"satirlar": [[{"id": f"m:od:{no}:a:0", "baslik": "📋 Sipariş Detayı"},
                                                              {"id": "m:siparis", "baslik": "🛒 Yeni Sipariş"}]]}}, {"tur": "yeni_siparis", "metin": bildirim,
                         "ozet": {"siparis_no": no, "bayi": bayi["bayi_adi"], "toplam": para(h["toplam"])}}]

    # ------------------------------------------------------------------ icmal
    def icmal(self, gun: str | None = None) -> str:
        return self.icmal_hazirla(gun)["metin"]

    def icmal_hazirla(self, gun: str | None = None) -> dict:
        """Gün sonu raporu: tam metin + şablonla gidecek özet."""
        gun = gun or self._gun()
        from .raporlar import Raporlar, donem_hesapla
        r = Raporlar(self.depo)
        d = donem_hesapla("ozel", self._simdi(), gun, gun)
        t = r.toplam(gun, gun)
        urunler = r.urunler(d, limit=100_000)
        if urunler:
            u = max(urunler, key=lambda x: (x["adet"], x["miktar"]))
            en_cok = f"{u['ad']} ({u['adet']} siparişte, toplam {miktar_yaz(u['miktar'])} {u['birim']})"
        else:
            en_cok = "yok"
        liste = [b for b in r.bayiler(d, limit=100_000) if b["adet"]]   # bayi kimliğine göre: aynı adlı iki bayi birleşmez
        adlar = [b["bayi"] for b in liste]
        bayiler = "\n".join(f"- {b['bayi']}{' (' + b['telefon'][-4:] + ')' if adlar.count(b['bayi']) > 1 else ''}: "
                            f"{b['adet']} sipariş, {para(b['tutar'])} TL" for b in liste) or "- sipariş yok"
        ozet = {"tarih": f"{gun[8:10]}.{gun[5:7]}.{gun[:4]}", "siparis_sayisi": str(t["adet"]), "toplam": para(t["tutar"])}
        ek = (f"\n\nPersonel onayı bekleyen: {t['bekleyen_adet']} sipariş, {para(t['bekleyen_tutar'])} TL (toplama dahildir, henüz kesinleşmedi)"
              if t["bekleyen_adet"] else "")
        return {"metin": self.k.mesaj("icmal", en_cok_urun=en_cok, bayiler=bayiler, **ozet) + ek, "ozet": ozet,
                "siparis_sayisi": t["adet"]}
