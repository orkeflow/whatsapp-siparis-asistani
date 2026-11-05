"""Sipariş konuşması: kayıt kontrolü, kalem çözme, soru sorma, stok, özet, onay, kayıt.

Bu sınıf mesaj göndermez; gönderilecek cevapları liste olarak döner. Gönderme (otomatik ya da
taslak) kararını çağıran taraf verir.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import traceback
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from .eslestirme import normalize, satirlara_bol, satiri_coz, urun_birimi, urun_eslestir

ONAY_KELIMELERI = {"onay", "onayla", "onayliyorum", "onaylandi", "onaylarim"}
IPTAL_KELIMELERI = {"iptal", "vazgec", "vazgectim", "iptal et"}


def para(x: float | None) -> str:
    if x is None:
        return "eksik"
    s = f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s[:-3] if s.endswith(",00") else s


def miktar_yaz(x: float) -> str:
    return f"{x:g}".replace(".", ",")


class Asistan:
    def __init__(self, katalog, depo, saat_dilimi: str = "Europe/Istanbul", simdi=None):
        self.k = katalog
        self.depo = depo
        self.tz = ZoneInfo(saat_dilimi)
        self._simdi = simdi or (lambda: datetime.now(self.tz))

    # ------------------------------------------------------------------ giriş
    def mesaj_isle(self, telefon: str, metin: str, mesaj_id: str | None = None) -> list[dict]:
        """Bir bayi mesajını işler. Dönen liste: [{"alici", "metin", "tur"}]."""
        bas = time.perf_counter()
        cevaplar: list[str] = []
        hata = None
        try:
            if mesaj_id and not self.depo.mesaj_yeni_mi(mesaj_id):
                self.depo.log("mukerrer_mesaj", {"telefon": telefon, "mesaj_id": mesaj_id}, "atlandı")
                return []
            cevaplar = self._isle(telefon, (metin or "").strip())
        except Exception as e:
            hata = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=4)}"
            cevaplar = [self.k.mesaj("hata")]
        finally:
            self.depo.log("mesaj_isle", {"telefon": telefon, "metin": metin, "mesaj_id": mesaj_id},
                          cevaplar, int((time.perf_counter() - bas) * 1000), hata)
        sonuc = [{"alici": telefon, "metin": c, "tur": "bayi_cevap"} for c in cevaplar if c]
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
    def _isle(self, telefon: str, metin: str) -> list[str]:
        bayi = self.k.bayi(telefon)
        if not bayi:
            self.depo.log("kayitsiz_numara", {"telefon": telefon, "metin": metin}, "kayitsiz")
            return [self.k.mesaj("kayitsiz")]
        tel = bayi["telefon"]
        durum, veri = self.depo.konusma_al(tel)
        veri.setdefault("sepet", []); veri.setdefault("sorular", [])
        n = normalize(metin)
        kelimeler = set(n.split())

        if kelimeler & IPTAL_KELIMELERI and len(kelimeler) <= 3:
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.k.mesaj("iptal")]

        if durum == "ONAY" and kelimeler & ONAY_KELIMELERI and len(kelimeler) <= 4:
            return self._onayla(tel, bayi, veri)

        if durum != "ONAY" and kelimeler & ONAY_KELIMELERI and len(kelimeler) <= 4 and durum != "SORU":
            son = next((s["siparis_no"] for s in self.depo.siparisler(gun=self._gun()) if s["telefon"] == tel), None)
            return [self.k.mesaj("onay_bekleyen_yok", son_siparis=son or "yok")]

        if durum == "SORU" and veri["sorular"]:
            return self._soru_cevabi(tel, bayi, veri, metin)

        # yeni ya da ek sipariş metni
        if durum == "BOS":
            veri = {"sepet": [], "sorular": [], "sepet_id": uuid.uuid4().hex}
        bilgiler = self._metni_isle(tel, bayi, veri, metin)
        return self._devam(tel, bayi, veri, bilgiler, bos_mesaj="anlasilmadi")

    def _devam(self, tel, bayi, veri, bilgiler: list[str], bos_mesaj: str = "bos_sepet") -> list[str]:
        """Bekleyen soru varsa sor, yoksa özet gönder."""
        if veri["sorular"]:
            self.depo.konusma_kaydet(tel, "SORU", veri)
            return ["\n\n".join(bilgiler + [veri["sorular"][0]["metin"]])]
        if veri["sepet"]:
            self.depo.konusma_kaydet(tel, "ONAY", veri)
            return ["\n\n".join(bilgiler + [self._ozet(tel, bayi, veri)])]
        self.depo.konusma_kaydet(tel, "BOS", {})
        return ["\n\n".join(bilgiler + [self.k.mesaj(bos_mesaj)])]

    def _metni_isle(self, tel, bayi, veri, metin) -> list[str]:
        bilgiler: list[str] = []
        for ham in satirlara_bol(metin):
            s = satiri_coz(ham)
            if not s.urun_metni:
                continue
            e = urun_eslestir(s.urun_metni, self.k.urunler, s.birim)
            if e.durum != "kesin" and s.miktar is None and s.birim is None:
                # miktarı da birimi de olmayan, ürüne benzemeyen satır: sohbet sayılır, sorulmaz
                self.depo.log("satir_atlandi", {"telefon": tel, "satir": ham}, e.durum)
                continue
            if e.durum == "kesin":
                bilgi = self._kalem_degerlendir(tel, bayi, veri, e.urun, s.miktar, s.birim, ham)
                if bilgi:
                    bilgiler.append(bilgi)
            elif e.adaylar:
                anahtar = "secim_sorusu" if e.durum == "belirsiz" else "bulunamadi_sorusu"
                secenekler = [{"etiket": f"{u['ad']} ({u.get('birim', '')})", "eylem": {"urun": u["kod"], "miktar": s.miktar, "birim": s.birim, "satir": ham}} for u in e.adaylar]
                self._soru_ekle(veri, anahtar, secenekler, satir=ham)
            else:
                self.depo.log("urun_bulunamadi", {"telefon": tel, "satir": ham}, None)
                bilgiler.append(self.k.mesaj("bulunamadi_adaysiz", satir=ham))
        return bilgiler

    def _soru_ekle(self, veri, anahtar, secenekler=None, tur="secim", **alanlar):
        liste = "\n".join(f"{i}) {s['etiket']}" for i, s in enumerate(secenekler or [], 1))
        veri["sorular"].append({"tur": tur, "metin": self.k.mesaj(anahtar, secenekler=liste, **alanlar),
                                "secenekler": secenekler or [], **{k: v for k, v in alanlar.items() if k in ("kod", "satir", "birim")}})

    def _kalem_degerlendir(self, tel, bayi, veri, urun, miktar, yazilan_birim, satir) -> str | None:
        """Kalemi sepete koyar ya da gerekli soruyu kuyruğa ekler. Bilgi mesajı dönebilir."""
        birim = urun_birimi(urun)
        if miktar is None:
            self._soru_ekle(veri, "miktar_sorusu", tur="miktar", urun=urun["ad"], birim=urun.get("birim", ""), kod=urun["kod"], satir=satir)
            return None
        if yazilan_birim and yazilan_birim != birim:
            self._soru_ekle(veri, "birim_uyumsuz", tur="miktar", urun=urun["ad"], urun_birim=urun.get("birim", ""),
                            yazilan_birim=yazilan_birim, kod=urun["kod"], satir=satir)
            return None
        if miktar <= 0:
            return None
        sepetteki = sum(k["miktar"] for k in veri["sepet"] if k["kod"] == urun["kod"])
        stok = urun.get("stok")
        if stok is not None and sepetteki + miktar > stok:
            kalan = max(0.0, stok - sepetteki)
            self.depo.stok_yok_ekle(self._gun(), tel, bayi["bayi_adi"], urun, sepetteki + miktar, stok)
            alt = self.k.alternatif(urun)
            secenekler = []
            if kalan > 0:
                secenekler.append({"etiket": f"Stoktaki {miktar_yaz(kalan)} {urun.get('birim', '')} kadarını ekle",
                                   "eylem": {"urun": urun["kod"], "miktar": kalan}})
            if alt:
                alt_miktar = min(miktar, alt["stok"]) if alt.get("stok") is not None else miktar
                secenekler.append({"etiket": f"Yerine {miktar_yaz(alt_miktar)} {alt.get('birim', '')} {alt['ad']} ({para(alt.get('fiyat'))} TL)",
                                   "eylem": {"urun": alt["kod"], "miktar": alt_miktar}})
            if not secenekler:
                return f"{urun['ad']} şu an stokta yok ve uygun alternatif bulunamadı, bu kalemi çıkardım."
            if kalan > 0:
                self._soru_ekle(veri, "stok_az", secenekler, urun=urun["ad"], stok=miktar_yaz(kalan), miktar=miktar_yaz(miktar), birim=urun.get("birim", ""))
            else:
                self._soru_ekle(veri, "stok_yok", secenekler, urun=urun["ad"])
            return None
        for k in veri["sepet"]:
            if k["kod"] == urun["kod"]:
                k["miktar"] += miktar
                break
        else:
            veri["sepet"].append({"kod": urun["kod"], "ad": urun["ad"], "birim": urun.get("birim", ""),
                                  "miktar": miktar, "fiyat": urun.get("fiyat"), "stok_eksik": stok is None})
        return None

    def _soru_cevabi(self, tel, bayi, veri, metin) -> list[str]:
        soru = veri["sorular"][0]
        n = normalize(metin)
        sayi = re.fullmatch(r"\d+(?:\.\d+)?", n)
        if not sayi:
            # rakam değilse ek sipariş olabilir: kalemleri işle, mevcut soruyu tekrar sor
            ek_var = any(satiri_coz(h).urun_metni for h in satirlara_bol(metin))
            if ek_var and not (set(n.split()) & ONAY_KELIMELERI):
                bilgiler = self._metni_isle(tel, bayi, veri, metin)
                return self._devam(tel, bayi, veri, bilgiler)
            return [self.k.mesaj("gecersiz_secim") + "\n\n" + soru["metin"]]
        deger = float(n)
        veri["sorular"].pop(0)
        bilgiler: list[str] = []
        if soru["tur"] == "miktar":
            if deger > 0:
                urun = self.k.urun(soru["kod"])
                if urun:
                    b = self._kalem_degerlendir(tel, bayi, veri, urun, deger, None, soru.get("satir", ""))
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
                    b = self._kalem_degerlendir(tel, bayi, veri, urun, eylem.get("miktar"), eylem.get("birim"), eylem.get("satir", ""))
                    if b:
                        bilgiler.append(b)
            else:
                veri["sorular"].insert(0, soru)
                return [self.k.mesaj("gecersiz_secim") + "\n\n" + soru["metin"]]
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
            satirlar.append(f"{i}. {k['ad']}: {miktar_yaz(k['miktar'])} {k['birim']} x {para(k['fiyat'])} = {para(k['tutar'])} TL{not_}")
        metin = self.k.mesaj("ozet", bayi=bayi["bayi_adi"], kalemler="\n".join(satirlar), ara_toplam=para(h["ara_toplam"]),
                             iskonto_orani=miktar_yaz(h["iskonto_orani"]), iskonto=para(h["iskonto"]), toplam=para(h["toplam"]))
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
            if s["telefon"] == tel and self._icerik_imzasi(s["kalemler"]) == imza:
                return s["siparis_no"]
        return None

    def _onayla(self, tel, bayi, veri) -> list[str]:
        if not veri.get("sepet"):
            self.depo.konusma_kaydet(tel, "BOS", {})
            return [self.k.mesaj("bos_sepet")]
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
        no, yeni = self.depo.siparis_kaydet(siparis)
        self.depo.konusma_kaydet(tel, "BOS", {})
        if not yeni:
            self.depo.log("mukerrer_siparis", {"telefon": tel, "siparis_no": no}, "engellendi")
            return [self.k.mesaj("mukerrer", siparis_no=no)]
        self.depo.log("siparis_kaydedildi", {"telefon": tel}, {"siparis_no": no, "toplam": h["toplam"]})
        self.k.yenile()  # stok düştü
        anahtar = "onaylandi" if mesai else "onaylandi_mesai_disi"
        return [self.k.mesaj(anahtar, siparis_no=no, toplam=para(h["toplam"]))]

    # ------------------------------------------------------------------ icmal
    def icmal(self, gun: str | None = None) -> str:
        gun = gun or self._gun()
        siparisler = self.depo.siparisler(gun=gun)
        bayi_toplam: dict[str, list] = {}
        urun_sayac: dict[str, list] = {}
        for s in siparisler:
            b = bayi_toplam.setdefault(s["bayi_adi"], [0, 0.0])
            b[0] += 1; b[1] += s["toplam"]
            for k in s["kalemler"]:
                u = urun_sayac.setdefault(k["ad"], [0, 0.0, k["birim"]])
                u[0] += 1; u[1] += k["miktar"]
        if urun_sayac:
            ad, (adet, miktar, birim) = max(urun_sayac.items(), key=lambda x: (x[1][0], x[1][1]))
            en_cok = f"{ad} ({adet} siparişte, toplam {miktar_yaz(miktar)} {birim})"
        else:
            en_cok = "yok"
        bayiler = "\n".join(f"- {ad}: {v[0]} sipariş, {para(v[1])} TL" for ad, v in sorted(bayi_toplam.items(), key=lambda x: -x[1][1])) or "- sipariş yok"
        return self.k.mesaj("icmal", tarih=gun, siparis_sayisi=len(siparisler), toplam=para(sum(s["toplam"] for s in siparisler)),
                            en_cok_urun=en_cok, bayiler=bayiler)
