"""Siparişin kuralları: onay, düzeltme, hazır, yola çıkış, teslim, iptal, bayinin talepleri ve teslimat sorunları.

Web paneli ve Telegram aynı işlevleri çağırır; durum, stok, talep, denetim kaydı ve gidecek haber TEK veritabanı işleminde
yazılır. Haber işlem bittikten sonra gönderilir: gönderilemezse sipariş işlemi tekrarlanmaz, yalnız haber yeniden denenir
(taslaklar.olay aynı haberin ikinci kez oluşmasını engeller).

Yetki çağıranda denetlenir (panel: izin(), Telegram: toptanci_menu); siparişin sahibi bayi mi, burada denetlenir.
İşlem içinde canlı katalog kullanılmaz (bkz. Katalog.anlik).
"""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta

from .akis import durum_adi, miktar_yaz, para, siparis_metni, tarih_saat, tl
from .depo import Kisi, StokYetersiz, SurumCakismasi, _miktarlar, _simdi, sade_durum
from .katalog import telefon_normalize
from .telegram import TelegramGonderici
from .yonetim import DURUM_SIRASI, SIPARIS_DURUMLARI

BAYI_ACIK = ("kontrol_bekliyor", "yeni", "sabah_islenecek")   # hazırlık başlamadı: bayi doğrudan düzenler ya da iptal eder
TALEPLIK = ("hazirlaniyor", "hazir")                          # hazırlık başladı: yalnız talep açılır
SORUNLU = ("yolda", "teslim")                                 # teslimat sorunu bildirilebilir
SORUN_TURLERI = ("Eksik ürün geldi", "Yanlış ürün geldi", "Hasarlı ürün geldi", "Siparişim ulaşmadı", "Diğer")
TALEP_ADLARI = {"duzenleme": "Düzenleme talebi", "iptal": "İptal talebi", "sorun": "Teslimat sorunu"}
TALEP_DURUMLARI = {"bekliyor": "Bekliyor", "inceleniyor": "İnceleniyor", "onaylandi": "Onaylandı", "reddedildi": "Reddedildi",
                   "cozuldu": "Çözüldü", "gecersiz": "Geçersiz kaldı"}
SEBEP_SINIRI, ACIKLAMA_SINIRI, EN_COK_MIKTAR = 300, 1000, 1_000_000
DEGISTI = "Bu sipariş bu arada değişti, işlem yapılmadı. Güncel hali aşağıda."


class IslemHatasi(Exception):
    """Kullanıcıya aynen gösterilecek sebep; hiçbir şey yazılmadı."""
    def __init__(self, metin: str, kod: int = 409):
        super().__init__(metin)
        self.metin, self.kod = metin, kod


def fark_metni(eski: list[dict], yeni: list[dict]) -> str:
    """İki kalem listesi arasındaki fark, satır satır."""
    e, y = {k["kod"]: k for k in eski}, {k["kod"]: k for k in yeni}
    satirlar = []
    for kod in list(e) + [k for k in y if k not in e]:
        a, b = e.get(kod), y.get(kod)
        if a and not b:
            satirlar.append(f"➖ {a['ad']}: çıkarıldı ({miktar_yaz(a['miktar'])} {a['birim']})")
        elif b and not a:
            satirlar.append(f"➕ {b['ad']}: {miktar_yaz(b['miktar'])} {b['birim']}")
        elif float(a["miktar"]) != float(b["miktar"]):
            satirlar.append(f"✏️ {b['ad']}: {miktar_yaz(a['miktar'])} yerine {miktar_yaz(b['miktar'])} {b['birim']}")
    return "\n".join(satirlar)


def olagan_uyarisi(kalemler: list[dict]) -> str:
    l = [f"- {x['ad']}: {miktar_yaz(x['miktar'])} {x['birim']}" for x in kalemler if x.get("olagan_disi")]
    return "\n\nOlağan dışı miktar:\n" + "\n".join(l) if l else ""


class SiparisServisi:
    def __init__(self, b):
        """b: firmanın bağlamı (depo, katalog, postaci)."""
        self.depo, self.k, self.p = b.depo, b.katalog, b.postaci

    # ------------------------------------------------------------ yardımcılar
    @property
    def telegram_mi(self) -> bool:
        """Yolculuk haberleri düğmelidir, yalnız Telegram botu bağlı firmada gider (kenardaki WhatsApp eskisi gibi kalır)."""
        return isinstance(self.p.gonderici, TelegramGonderici)

    def _kilitli(self, no: str, surum: int | None = None, bayi: dict | None = None) -> dict:
        """İşlem içinde: siparişi kilitleyip okur. Başka bayinin siparişi "yok" sayılır (varlığı da söylenmez)."""
        s = self.depo.siparis_al(no) if self.depo._siparis_kilitle(no) else None
        if not s or (bayi is not None and not self.sahibi_mi(s, bayi)):
            raise IslemHatasi("Sipariş bulunamadı.", 404)
        if surum is not None and int(s["surum"]) != surum:
            raise SurumCakismasi(no)
        return s

    @staticmethod
    def sahibi_mi(s: dict, bayi: dict) -> bool:
        if s.get("bayi_id"):
            return s["bayi_id"] == bayi.get("bayi_id")
        return s["telefon"] == bayi["telefon"]

    def bayinin(self, no: str, bayi: dict) -> dict | None:
        s = self.depo.siparis_al(no)
        return s if s and self.sahibi_mi(s, bayi) else None

    def _bayi_telefonu(self, s: dict) -> str:
        """Haber bayinin bugünkü telefonuna gider (sipariş eski numarasıyla verilmiş olabilir)."""
        b = self.depo.bayi_kimlikten(s["bayi_id"]) if s.get("bayi_id") else None
        return b["telefon"] if b else s["telefon"]

    def _haber(self, kuyruk: list, alici: str, metin: str, tur: str, olay: str, satirlar: list | None = None) -> None:
        """Haberi işlemle birlikte yazar. sonraki_deneme: sunucu tam bu arada kapanırsa haberi zamanlayıcı gönderir."""
        yedek = (datetime.fromisoformat(_simdi()) + timedelta(minutes=2)).isoformat(timespec="seconds")
        tid = self.depo.taslak_ekle(alici, metin, tur, "bekliyor", {"satirlar": satirlar} if satirlar else None, olay=olay, sonraki_deneme=yedek)
        if tid is not None:
            kuyruk.append(tid)

    def _bayiye(self, kuyruk, s, metin, olay, satirlar=None, tur="siparis_haberi") -> None:
        self._haber(kuyruk, self._bayi_telefonu(s), metin, tur, olay, satirlar)

    def _toptanciya(self, kuyruk, k, metin, olay, satirlar=None) -> None:
        alici = telefon_normalize(k.ayar_degeri("toptanci_telefon", "") or getattr(self.p.ayar, "YONETICI_TELEFON", "") or "")
        if alici:   # numara yazılmamışsa panelde görünür
            self._haber(kuyruk, alici, metin, "siparis_olayi", olay, satirlar)

    def _yolla(self, kuyruk: list) -> list[dict]:
        sonuc = []
        for tid in kuyruk:
            try:
                sonuc.append(self.p.taslak_gonder(tid))
            except Exception as e:   # işlem kaydedildi; haber sıradaki turda yeniden denenir
                print(f"[siparis] haber gönderilemedi: {type(e).__name__}", flush=True)
                sonuc.append({"id": tid, "durum": "hata"})
        return sonuc

    def _bitir(self, kuyruk: list) -> list[dict]:
        try:
            self.k.yenile()   # stok değişmiş olabilir
        except Exception as e:
            print(f"[siparis] katalog yenilenemedi: {type(e).__name__}", flush=True)
        return self._yolla(kuyruk)

    def _acik_talep(self, no: str, turler: tuple[str, ...]) -> list[dict]:
        return [t for t in self.depo.talepler(no, acik=True) if t["tur"] in turler]

    # ------------------------------------------------------------ toptancı: onay / ret
    def karar(self, no: str, karar: str, sebep: str, kisi: Kisi, surum: int | None = None, kim: str = "") -> dict:
        """Kontrol bekleyen siparişi onaylar (hazırlanıyor) ya da sebeple reddeder (iptal, stok geri)."""
        k, kuyruk, yeni = self.k.anlik(), [], "hazirlaniyor" if karar == "onay" else "iptal"
        with self.depo.islem():
            s = self._kilitli(no)
            if sade_durum(s["durum"]) != "kontrol_bekliyor":
                raise IslemHatasi("Bu sipariş kontrol beklemiyor, karar zaten verilmiş.")
            eski = self.depo.siparis_durum_degistir(no, yeni, yalniz_onek="kontrol_bekliyor", surum=surum, kisi=kisi, sebep=sebep)
            if not eski or sade_durum(eski) != "kontrol_bekliyor":
                raise IslemHatasi("Bu sipariş kontrol beklemiyor, karar zaten verilmiş.")
            if karar == "onay":
                kalemler = "\n".join(f"- {x['ad']}: {miktar_yaz(x['miktar'])} {x['birim']}" + (
                    f" (siz {miktar_yaz(x['personel_duzeltti'])} {x['birim']} yazmıştınız)" if x.get("personel_duzeltti") is not None else "")
                    for x in s["kalemler"])
                metin = k.mesaj("personel_onayladi", siparis_no=no, kalemler=kalemler, toplam=para(s["toplam"]))
            else:
                metin = k.mesaj("personel_reddetti", siparis_no=no, sebep=sebep)
            self._bayiye(kuyruk, s, metin, f"{no}:{s['surum'] + 1}:karar", self._bayi_dugmeleri(no, yeni, s["surum"] + 1), "personel_karari")
        gonderim = self._bitir(kuyruk)
        self.depo.log("siparis_karar", {"siparis_no": no, "rol": kim or kisi.rol}, {"karar": karar, "sebep": sebep, "gonderim": gonderim})
        return {"siparis_no": no, "durum": yeni, "gonderim": gonderim}

    @staticmethod
    def _bayi_dugmeleri(no: str, durum: str, surum: int) -> list:
        """Bayiye giden haberin altındaki düğmeler."""
        detay = {"id": f"m:od:{no}:a:0", "baslik": "📋 Sipariş Detayı"}
        sorun = {"id": f"m:sb:{no}", "baslik": "⚠️ Sorun Bildir"}
        if durum == "yolda":
            return [[{"id": f"m:ta:{no}:{surum}", "baslik": "✅ Teslim Aldım"}], [sorun, detay]]
        if durum == "teslim":
            return [[sorun, detay]]
        return [[detay, {"id": "m:siparis", "baslik": "🛒 Yeni Sipariş"}]]

    # ------------------------------------------------------------ toptancı: miktar düzeltme (kontrol bekleyen)
    def duzelt(self, no: str, istenen: dict[str, float], surum: int | None, kisi: Kisi, rol: str = "") -> dict:
        """Kontrol bekleyen siparişte miktar düzeltir (0 kalemi çıkarır). Eski miktar kalemde personel_duzeltti olarak
        kalır, onay mesajında bayiye gösterilir. Fiyat ve iskonto siparişteki değerdir."""
        with self.depo.islem():
            s = self._kilitli(no, surum)
            if sade_durum(s["durum"]) != "kontrol_bekliyor":
                raise IslemHatasi("Yalnız kontrol bekleyen sipariş düzeltilebilir.")
            eski = {k["kod"]: k for k in s["kalemler"]}
            if set(istenen) - set(eski):
                raise IslemHatasi("Siparişte olmayan bir ürün gönderildi.", 422)
            yeni, ara = [], 0.0
            for kod, k in eski.items():
                miktar = istenen.get(kod, float(k["miktar"]))
                if not math.isfinite(miktar) or miktar < 0 or miktar > EN_COK_MIKTAR:
                    raise IslemHatasi(f"{k['ad']}: geçersiz miktar.", 422)
                if miktar == 0:
                    continue
                urun = self.depo.urun_al(kod)
                if urun and urun.get("stok") is not None and miktar - float(k["miktar"]) > urun["stok"]:
                    raise IslemHatasi(f"{k['ad']}: stokta yalnız {miktar_yaz(urun['stok'])} {k['birim']} daha var.", 422)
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
                raise IslemHatasi("Bütün kalemler çıkarılamaz; siparişi iptal etmek için Reddet'i kullanın.", 422)
            iskonto = round(ara * float(s["iskonto_orani"]) / 100, 2)
            self.depo.siparis_kalemleri_degistir(no, yeni, round(ara, 2), iskonto, round(ara - iskonto, 2), surum=s["surum"], kisi=kisi)
        self._bitir([])
        self.depo.log("siparis_duzelt", {"siparis_no": no, "rol": rol or kisi.rol},
                      {"eski": {kod: k["miktar"] for kod, k in eski.items()}, "yeni": {k["kod"]: k["miktar"] for k in yeni}})
        return {"siparis_no": no, "kalemler": yeni, "toplam": round(ara - iskonto, 2)}

    # ------------------------------------------------------------ toptancı: yolculuk
    def ilerlet(self, no: str, durum: str, surum: int | None, kisi: Kisi, karar_yetkisi: bool, sebep: str = "", kaynak: str = "panel",
                iptal_haberi: bool = False, rol: str = "") -> dict:
        """Hazırlanıyor → Hazır → Yolda → Teslim (adım atlanabilir). Personel onayı bekleyen sipariş buradan geçemez.
        İptal ve geri alma sipariş yetkisi ister. İptal haberi bayiye Telegram'dan yapılan iptalde ve bayinin iptal
        talebi açıkken gider; panelden iptalde eskisi gibi gitmez."""
        if durum not in SIPARIS_DURUMLARI or durum == "kontrol_bekliyor":
            raise IslemHatasi("Geçersiz durum.", 422)
        k, kuyruk = self.k.anlik(), []
        with self.depo.islem():
            s = self._kilitli(no)
            eski = sade_durum(s["durum"])
            if eski == "kontrol_bekliyor":
                raise IslemHatasi("Bu sipariş personel onayı bekliyor. Önce Onay Merkezi'nden onaylayın ya da reddedin."
                                  if kaynak == "panel" else "Bu sipariş onay bekliyor. Önce onaylayın ya da reddedin.")
            ileri = DURUM_SIRASI.get(durum, 0) > DURUM_SIRASI.get(eski, 0) > 0
            if not karar_yetkisi and not ileri:
                raise IslemHatasi("Siparişi yalnız ileri taşıyabilirsiniz. İptal ve geri alma için sipariş yetkisi gerekir.", 403)
            if durum == "iptal" and not 3 <= len(sebep) <= SEBEP_SINIRI:
                raise IslemHatasi("İptal sebebini yazın (en az 3 karakter).", 422)
            if surum is not None and int(s["surum"]) != surum:
                raise SurumCakismasi(no)
            acik = self._acik_talep(no, ("duzenleme", "iptal"))
            if durum in ("yolda", "teslim") and acik and durum != eski:
                raise IslemHatasi(f"Bayinin bekleyen {TALEP_ADLARI[acik[0]['tur']].lower()} var. Önce talebi onaylayın ya da reddedin.")
            if durum != eski:
                self.depo.siparis_durum_degistir(no, durum, kisi=kisi, sebep=sebep, teslim_kaynagi=kaynak)
                yeni_surum, olay = s["surum"] + 1, f"{no}:{s['surum'] + 1}:{durum}"
                if durum == "iptal":
                    iptal_haberi = iptal_haberi or any(t["tur"] == "iptal" for t in acik)
                    for t in acik:
                        self.depo.talep_guncelle(t["id"], "onaylandi" if t["tur"] == "iptal" else "gecersiz", kisi)
                    if iptal_haberi:
                        self._bayiye(kuyruk, s, k.mesaj("siparis_iptal", siparis_no=no, sebep=sebep), olay, self._bayi_dugmeleri(no, durum, yeni_surum))
                elif ileri and durum in ("hazir", "yolda", "teslim") and self.telegram_mi:
                    self._bayiye(kuyruk, s, k.mesaj(f"siparis_{durum}", siparis_no=no, toplam=para(s["toplam"])), olay,
                                 self._bayi_dugmeleri(no, durum, yeni_surum))
        gonderim = self._bitir(kuyruk)
        self.depo.log("siparis_durum", {"siparis_no": no, "rol": rol or kisi.rol, "kaynak": kaynak}, {"eski": s["durum"], "yeni": durum})
        return {"siparis_no": no, "durum": durum, "gonderim": gonderim}

    # ------------------------------------------------------------ bayi: iptal, düzenleme, teslim
    @staticmethod
    def _bayi_kisi(bayi: dict) -> Kisi:
        return Kisi(bayi["bayi_adi"], "bayi")

    def _acik_mi(self, s: dict) -> None:
        d = sade_durum(s["durum"])
        if d in TALEPLIK:
            raise IslemHatasi("Siparişiniz hazırlanmaya başladı. Doğrudan değiştirilemez, talep oluşturabilirsiniz.")
        if d not in BAYI_ACIK:
            raise IslemHatasi(f"Bu sipariş artık değiştirilemez. Durumu: {durum_adi(d)}.")

    def bayi_iptal(self, no: str, bayi: dict, surum: int) -> dict:
        k, kuyruk = self.k.anlik(), []
        with self.depo.islem():
            s = self._kilitli(no, None, bayi)
            if sade_durum(s["durum"]) == "iptal":
                raise IslemHatasi("Bu sipariş zaten iptal edilmiş.")
            self._acik_mi(s)
            if s["surum"] != surum:
                raise SurumCakismasi(no)
            self.depo.siparis_durum_degistir(no, "iptal", surum=surum, kisi=self._bayi_kisi(bayi), sebep="Bayi iptal etti")
            self._toptanciya(kuyruk, k, f"❌ Bayi siparişini iptal etti\n\nBayi: {s['bayi_adi']}\nSipariş No: {no}\nToplam: {tl(s['toplam'])}\n\n"
                                        "Ürünler stoğa geri eklendi.", f"{no}:{surum + 1}:bayi_iptal", self._toptanci_detay(no))
        self.depo.log("bayi_siparis_iptal", {"telefon": bayi["telefon"], "siparis_no": no}, "iptal")
        return {"siparis_no": no, "durum": "iptal", "gonderim": self._bitir(kuyruk)}

    @staticmethod
    def _toptanci_detay(no: str) -> list:
        return [[{"id": f"p:d:{no}", "baslik": "📋 Detaylar"}]]

    def yeni_kalemler(self, s: dict, miktarlar: dict[str, float], olagan: dict | None = None) -> dict:
        """Siparişin istenen hali: güncel fiyat ve iskontoyla kalemler ve tutarlar. Satıştan kalkan ürün eklenemez ya da
        artırılamaz; azaltılıp çıkarılabilir."""
        eski, kalemler, ara, eksik = {k["kod"]: k for k in s["kalemler"]}, [], 0.0, False
        for kod, miktar in miktarlar.items():
            e, u = eski.get(kod), self.depo.urun_al(kod)
            onceki = float(e["miktar"]) if e else 0.0
            if not math.isfinite(miktar) or miktar < 0 or miktar > EN_COK_MIKTAR:
                raise IslemHatasi("Geçersiz miktar.", 422)
            if miktar == 0:
                continue
            satista = bool(u and u.get("aktif", True))
            if not satista and miktar > onceki:
                raise IslemHatasi(f"{(u or e or {'ad': 'Bu ürün'})['ad']} artık satışta değil.", 422)
            fiyat = u.get("fiyat") if satista else e.get("fiyat")
            k = {"kod": kod, "ad": u["ad"] if u else e["ad"], "birim": u["birim"] if u else e["birim"], "miktar": miktar, "fiyat": fiyat,
                 "stok_eksik": not u or u.get("stok") is None, "tutar": None if fiyat is None else round(float(fiyat) * miktar, 2)}
            if e and miktar == onceki:
                k |= {a: e[a] for a in ("olagan_disi", "olagan_onceki", "personel_duzeltti", "kaynak") if a in e}
            elif olagan and kod in olagan:
                k |= {"olagan_disi": True, "olagan_onceki": olagan[kod]}
            eksik, ara = eksik or fiyat is None, ara + (k["tutar"] or 0)
            kalemler.append(k)
        if not kalemler:
            raise IslemHatasi("Siparişte en az bir ürün kalmalı. Siparişten vazgeçtiyseniz iptal edin.", 422)
        b = self.depo.bayi_kimlikten(s["bayi_id"]) if s.get("bayi_id") else None
        oran = float((b or s)["iskonto_orani"] or 0)
        iskonto = round(ara * oran / 100, 2)
        return {"kalemler": kalemler, "ara_toplam": round(ara, 2), "iskonto_orani": oran, "iskonto": iskonto, "toplam": round(ara - iskonto, 2),
                "fiyat_eksik": eksik}

    def _kalemleri_yaz(self, s: dict, y: dict, durum: str, kisi: Kisi) -> None:
        try:
            self.depo.siparis_kalemleri_degistir(s["siparis_no"], y["kalemler"], y["ara_toplam"], y["iskonto"], y["toplam"], surum=s["surum"], kisi=kisi,
                                                 iskonto_orani=y["iskonto_orani"], durum=durum + ("_fiyat_eksik" if y["fiyat_eksik"] else ""),
                                                 stok_denetle=True)
        except StokYetersiz as e:
            k = next(x for x in y["kalemler"] if x["kod"] == e.kod)
            raise IslemHatasi(f"{k['ad']} için stok yetersiz. Şu an en çok {miktar_yaz(e.kalan)} {k['birim']} daha eklenebilir.", 422) from None

    def bayi_duzenle(self, no: str, bayi: dict, surum: int, miktarlar: dict[str, float], olagan: dict | None = None) -> dict:
        """Hazırlığı başlamamış siparişi bayi doğrudan değiştirir. Numara aynı kalır, fark kadar stok oynar."""
        k, kuyruk = self.k.anlik(), []
        with self.depo.islem():
            s = self._kilitli(no, None, bayi)
            self._acik_mi(s)
            if s["surum"] != surum:
                raise SurumCakismasi(no)
            if _miktarlar(s["kalemler"]) == {a: m for a, m in miktarlar.items() if m}:
                raise IslemHatasi("Siparişte bir değişiklik yapmadınız.", 422)
            y = self.yeni_kalemler(s, miktarlar, olagan)
            self._kalemleri_yaz(s, y, sade_durum(s["durum"]), self._bayi_kisi(bayi))
            yeni = self.depo.siparis_al(no)
            bekliyor = sade_durum(s["durum"]) == "kontrol_bekliyor"
            self._toptanciya(kuyruk, k, f"✏️ Bayi siparişini değiştirdi\n\n{fark_metni(s['kalemler'], yeni['kalemler'])}\n\n{siparis_metni(yeni, True)}"
                             + olagan_uyarisi(y["kalemler"]),
                             f"{no}:{yeni['surum']}:bayi_duzenle", toptanci_karar_dugmeleri(no, yeni['surum']) if bekliyor else self._toptanci_detay(no))
        self.depo.log("bayi_siparis_duzenle", {"telefon": bayi["telefon"], "siparis_no": no}, {"toplam": y["toplam"]})
        return {"siparis": yeni, "gonderim": self._bitir(kuyruk)}

    def teslim_al(self, no: str, bayi: dict, surum: int) -> dict:
        """Bayi teslim aldığını doğrular. Yalnız siparişin sahibi ve yalnız yoldaki sipariş; stok oynamaz."""
        k, kuyruk = self.k.anlik(), []
        with self.depo.islem():
            s = self._kilitli(no, None, bayi)
            d = sade_durum(s["durum"])
            if d == "teslim":
                raise IslemHatasi("Bu siparişin teslimatı zaten kayıtlı.")
            if d != "yolda":
                raise IslemHatasi("Bu sipariş henüz yola çıkmadı, teslim alınamaz." if d != "iptal" else "Bu sipariş iptal edilmiş.")
            if s["surum"] != surum:
                raise SurumCakismasi(no)
            self.depo.siparis_durum_degistir(no, "teslim", surum=surum, kisi=self._bayi_kisi(bayi), teslim_kaynagi="bayi")
            yeni = self.depo.siparis_al(no)
            gun, saat = tarih_saat(yeni["teslim_tarihi"])
            self._toptanciya(kuyruk, k, f"✅ Teslimat doğrulandı\n\nBayi: {s['bayi_adi']}\nSipariş No: {no}\nTeslim tarihi: {gun}\nTeslim saati: {saat}",
                             f"{no}:{yeni['surum']}:teslim_alindi", self._toptanci_detay(no))
        self.depo.log("bayi_teslim_aldi", {"telefon": bayi["telefon"], "siparis_no": no}, "teslim")
        return {"siparis": yeni, "gonderim": self._bitir(kuyruk)}

    # ------------------------------------------------------------ bayi: talep ve sorun
    def talep_ac(self, no: str, bayi: dict, tur: str, surum: int, miktarlar: dict[str, float] | None = None,
                 olagan: dict | None = None) -> dict:
        """Hazırlığı başlamış siparişte düzenleme ya da iptal talebi. Karar verilene kadar sipariş ve stok değişmez."""
        k, kuyruk = self.k.anlik(), []
        with self.depo.islem():
            s = self._kilitli(no, None, bayi)
            d = sade_durum(s["durum"])
            if d not in TALEPLIK:
                raise IslemHatasi("Bu siparişte talep gerekmiyor, doğrudan değiştirebilirsiniz." if d in BAYI_ACIK
                                  else f"Bu sipariş için talep açılamaz. Durumu: {durum_adi(d)}.")
            if s["surum"] != surum:
                raise SurumCakismasi(no)
            yeni = None
            if tur == "duzenleme":
                if _miktarlar(s["kalemler"]) == {a: m for a, m in (miktarlar or {}).items() if m}:
                    raise IslemHatasi("Siparişte bir değişiklik yapmadınız.", 422)
                yeni = self.yeni_kalemler(s, miktarlar or {}, olagan)["kalemler"]
            t = self.depo.talep_ekle(s, tur, eski_kalemler=s["kalemler"], yeni_kalemler=yeni)
            if not t:
                raise IslemHatasi("Bu sipariş için bekleyen bir talebiniz zaten var.")
            self.depo.denetim(self._bayi_kisi(bayi), "siparis_talebi", "siparis", no, {"talep": tur, "yeni": "bekliyor"})
            self._toptanciya(kuyruk, k, self.talep_metni(t, s), f"talep:{t['id']}:yeni", talep_dugmeleri(t))
        return {"talep": t, "gonderim": self._yolla(kuyruk)}

    def talep_metni(self, t: dict, s: dict | None = None) -> str:
        """Talebin toptancıya görünen hali."""
        gun, saat = tarih_saat(t["olusturma"])
        ust = {"duzenleme": "✏️ Düzenleme talebi", "iptal": "❌ İptal talebi", "sorun": "⚠️ Teslimat sorunu"}[t["tur"]]
        m = f"{ust}\n\nBayi: {t['bayi_adi']}\nSipariş No: {t['siparis_no']}\nTarih: {gun} {saat}"
        if s:
            m += f"\nSipariş durumu: {durum_adi(s['durum'])}\nToplam: {tl(s['toplam'])}"
        if t["tur"] == "duzenleme":
            m += "\n\nİstenen değişiklik:\n" + fark_metni(t["eski_kalemler"] or [], t["yeni_kalemler"] or []) + olagan_uyarisi(t["yeni_kalemler"] or [])
        if t.get("sorun_turu"):
            m += f"\n\nSorun: {t['sorun_turu']}"
        if t.get("aciklama"):
            m += f"\nAçıklama: {t['aciklama']}"
        if t.get("foto"):
            m += "\nFotoğraf eklendi."
        if t.get("cevap"):
            m += f"\n\nCevabınız: {t['cevap']}"
        return m + ("" if t["durum"] == "bekliyor" else f"\n\nTalep durumu: {TALEP_DURUMLARI[t['durum']]}")

    def talep_karari(self, talep_id: int, onay: bool, kisi: Kisi, sebep: str = "") -> dict:
        """Toptancı düzenleme ya da iptal talebini sonuçlandırır; onaylanan değişiklik ve stok aynı işlemde yazılır."""
        k, kuyruk, gecersiz = self.k.anlik(), [], False
        with self.depo.islem():
            t = self.depo.talep_al(talep_id)
            if not t or t["tur"] == "sorun":
                raise IslemHatasi("Talep bulunamadı.", 404)
            no = t["siparis_no"]
            s = self._kilitli(no)
            t = self.depo.talep_al(talep_id)   # sipariş kilidi alındıktan sonraki hali
            if t["durum"] != "bekliyor":
                raise IslemHatasi(f"Bu talep zaten sonuçlandı: {TALEP_DURUMLARI[t['durum']]}.")
            ne = "Düzenleme" if t["tur"] == "duzenleme" else "İptal"
            if not onay:
                self.depo.talep_guncelle(talep_id, "reddedildi", kisi, cevap=sebep or None)
                metin = f"❌ {ne} talebiniz kabul edilmedi.\n\nSipariş No: {no}" + (f"\nSebep: {sebep}" if sebep else "") + "\n\nSiparişiniz aynen devam ediyor."
            elif sade_durum(s["durum"]) not in TALEPLIK or (t["tur"] == "duzenleme" and _miktarlar(s["kalemler"]) != _miktarlar(t["eski_kalemler"] or [])):
                self.depo.talep_guncelle(talep_id, "gecersiz", kisi)
                gecersiz, metin = True, f"{ne} talebiniz uygulanamadı, sipariş bu arada değişti.\n\nSipariş No: {no}"
            elif t["tur"] == "iptal":
                self.depo.siparis_durum_degistir(no, "iptal", kisi=kisi, sebep="Bayinin iptal talebi onaylandı")
                self.depo.talep_guncelle(talep_id, "onaylandi", kisi)
                for d in self._acik_talep(no, ("duzenleme",)):
                    self.depo.talep_guncelle(d["id"], "gecersiz", kisi)
                metin = f"✅ İptal talebiniz onaylandı.\n\n{no} numaralı siparişiniz iptal edildi."
            else:
                y = self.yeni_kalemler(s, {x["kod"]: float(x["miktar"]) for x in t["yeni_kalemler"]},
                                       {x["kod"]: x.get("olagan_onceki") for x in t["yeni_kalemler"] if x.get("olagan_disi")})
                self._kalemleri_yaz(s, y, "hazirlaniyor", kisi)   # ürünler değişti: hazır olan sipariş yeniden hazırlanır
                self.depo.talep_guncelle(talep_id, "onaylandi", kisi)
                metin = f"✅ Düzenleme talebiniz onaylandı.\n\n{siparis_metni(self.depo.siparis_al(no))}"
            son = self.depo.siparis_al(no)
            self._bayiye(kuyruk, son, metin, f"talep:{talep_id}:karar", self._bayi_dugmeleri(no, sade_durum(son["durum"]), son["surum"]))
        gonderim = self._bitir(kuyruk)
        if gecersiz:
            raise IslemHatasi("Sipariş bu arada değiştiği için talep uygulanamadı. Bayiye haber verildi.")
        return {"talep": self.depo.talep_al(talep_id), "siparis_no": no, "gonderim": gonderim}

    def sorun_ac(self, no: str, bayi: dict, tur: int, aciklama: str = "", foto: str | None = None) -> dict:
        """Teslimat sorunu bildirir. Siparişin durumu DEĞİŞMEZ (teslim edilmiş sayılmaz)."""
        k, kuyruk = self.k.anlik(), []
        aciklama = aciklama.strip()[:ACIKLAMA_SINIRI]
        if not 0 <= tur < len(SORUN_TURLERI):
            raise IslemHatasi("Sorunu listeden seçin.", 422)
        if tur == len(SORUN_TURLERI) - 1 and len(aciklama) < 3:
            raise IslemHatasi("Lütfen sorunu kısaca yazın.", 422)
        with self.depo.islem():
            s = self._kilitli(no, None, bayi)
            if sade_durum(s["durum"]) not in SORUNLU:
                raise IslemHatasi("Teslimat sorunu, sipariş yola çıktıktan sonra bildirilebilir.")
            t = self.depo.talep_ekle(s, "sorun", sorun_turu=SORUN_TURLERI[tur], aciklama=aciklama or None, foto=foto)
            if not t:
                raise IslemHatasi("Bu sipariş için açık bir sorun bildiriminiz zaten var. Firma size dönecek.")
            self.depo.denetim(self._bayi_kisi(bayi), "siparis_talebi", "siparis", no, {"talep": "sorun", "yeni": "bekliyor", "sebep": SORUN_TURLERI[tur]})
            self._toptanciya(kuyruk, k, self.talep_metni(t, s), f"talep:{t['id']}:yeni", talep_dugmeleri(t))
        return {"talep": t, "gonderim": self._yolla(kuyruk)}

    def sorun_islem(self, talep_id: int, islem: str, kisi: Kisi, cevap: str = "") -> dict:
        """islem: incele | cevap | coz. Her adım bayiye haber verilir."""
        kuyruk, cevap = [], " ".join(cevap.split())[:ACIKLAMA_SINIRI]
        if islem == "cevap" and len(cevap) < 2:
            raise IslemHatasi("Bayiye gidecek cevabı yazın.", 422)
        with self.depo.islem():
            t = self.depo.talep_al(talep_id)
            if not t or t["tur"] != "sorun":
                raise IslemHatasi("Sorun kaydı bulunamadı.", 404)
            if islem == "incele":
                yeni, eski, metin = "inceleniyor", ("bekliyor",), "🔎 Bildirdiğiniz sorun incelemeye alındı."
            elif islem == "cevap":
                yeni, eski, metin = "inceleniyor", ("bekliyor", "inceleniyor"), f"💬 Bildirdiğiniz sorun için cevap:\n\n{cevap}"
            elif islem == "coz":
                yeni, eski, metin = "cozuldu", ("bekliyor", "inceleniyor"), "✅ Bildirdiğiniz sorun çözüldü olarak kaydedildi." + (f"\n\n{cevap}" if cevap else "")
            else:
                raise IslemHatasi("Geçersiz işlem.", 422)
            y = self.depo.talep_guncelle(talep_id, yeni, kisi, eski, cevap or None)
            if not y:
                raise IslemHatasi(f"Bu sorun kaydı zaten işlenmiş: {TALEP_DURUMLARI[t['durum']]}.")
            s = self.depo.siparis_al(t["siparis_no"]) or t
            iz = hashlib.sha256(cevap.encode()).hexdigest()[:10] if cevap else ""   # aynı cevap iki kez gönderilmez
            self._bayiye(kuyruk, s, f"{metin}\n\nSipariş No: {t['siparis_no']}\nSorun: {t['sorun_turu']}", f"talep:{talep_id}:{islem}:{iz}",
                         [[{"id": f"m:od:{t['siparis_no']}:a:0", "baslik": "📋 Sipariş Detayı"}]])
        return {"talep": y, "gonderim": self._yolla(kuyruk)}


# ------------------------------------------------------------ toptancıya giden haberlerin düğmeleri
def toptanci_karar_dugmeleri(no: str, surum: int) -> list:
    """Düğme siparişin sürümünü taşır: bayi bu arada değiştirdiyse görülmemiş hali onaylanmaz."""
    return [[{"id": f"p:o:{no}:{surum}", "baslik": "✅ Onayla"}, {"id": f"p:r:{no}:{surum}", "baslik": "❌ Reddet"}],
            [{"id": f"p:e:{no}", "baslik": "✏️ Düzenle"}, {"id": f"p:d:{no}", "baslik": "📋 Detaylar"}]]


def talep_dugmeleri(t: dict) -> list:
    i, detay = t["id"], {"id": f"p:d:{t['siparis_no']}", "baslik": "📋 Sipariş"}
    if t["tur"] != "sorun":
        return [[{"id": f"p:to:{i}", "baslik": "✅ Onayla"}, {"id": f"p:tr:{i}", "baslik": "❌ Reddet"}], [detay]] if t["durum"] == "bekliyor" else [[detay]]
    satirlar = []
    if t["durum"] == "bekliyor":
        satirlar.append([{"id": f"p:si:{i}", "baslik": "🔎 İncelemeye al"}])
    if t["durum"] in ("bekliyor", "inceleniyor"):
        satirlar += [[{"id": f"p:sc:{i}", "baslik": "💬 Bayiye cevap ver"}], [{"id": f"p:sz:{i}", "baslik": "✅ Çözüldü olarak işaretle"}]]
    foto = [{"id": f"p:sf:{i}", "baslik": "🖼 Fotoğrafı göster"}] if t.get("foto") else []
    return satirlar + [foto + [detay]]
