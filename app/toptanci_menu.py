"""Toptancının (rapor numarası) ve panelde telefonu yazılı personelin Telegram ekranları. Düğmeler "p:" ile başlar.

Yetki her mesajda sunucuda yeniden belirlenir (main._telegram_yetkisi) ve her işlemde burada denetlenir: personel botta
kendi panel izninden fazlasını yapamaz. Kurallar siparis_servisi'ndedir. Düğmeler siparişin sürümünü taşır; sipariş bu
arada değiştiyse işlem yapılmaz, güncel hali gösterilir. Sürümsüz eski p:o / p:r / p:s / p:v düğmeleri çalışmaya devam eder.
"""
from __future__ import annotations

from .akis import durum_adi, siparis_metni, tl
from .depo import Kisi, SurumCakismasi, sade_durum
from .siparis_ekranlari import SAYFA, Duzenleyici, YarimIs, d, ekran, gezinti, sayi
from .siparis_servisi import ACIKLAMA_SINIRI, DEGISTI, TALEP_ADLARI, TALEP_DURUMLARI, IslemHatasi, SiparisServisi, talep_dugmeleri, toptanci_karar_dugmeleri

RET_SEBEPLERI = ("Stokta yok", "Cari hesap nedeniyle", "Teslimat yapılamıyor", "Bayiyle görüşülecek")
LISTELER = {
    "y": ("📥 Yeni siparişler", ("yeni", "sabah_islenecek")),
    "o": ("⏳ Onay bekleyenler", ("kontrol_bekliyor",)),
    "h": ("📦 Hazırlananlar", ("hazirlaniyor", "hazir")),
    "v": ("🚚 Yoldakiler", ("yolda",)),
    "t": ("✅ Teslim edilenler", ("teslim",)),
}
ANA = d("🏠 Ana Menü", "p:ana")
# işlem → gereken panel izni; listede olmayan işlem yapılmaz
IZIN = {"ana": "siparis.gor", "l": "siparis.gor", "d": "siparis.gor", "v": "siparis.gor", "tl": "siparis.gor", "tt": "siparis.gor", "sf": "siparis.gor",
        "o": "siparis.karar", "r": "siparis.karar", "s": "siparis.karar", "e": "siparis.karar", "x": "siparis.karar",
        "h": "siparis.ilerlet", "b": "siparis.ilerlet", "y": "siparis.ilerlet", "ye": "siparis.ilerlet", "k": "siparis.ilerlet", "ke": "siparis.ilerlet",
        "i": "siparis.karar", "is": "siparis.karar", "to": "siparis.karar", "tr": "siparis.karar", "ts": "siparis.karar",
        "si": "siparis.karar", "sc": "siparis.karar", "sg": "siparis.karar", "sz": "siparis.karar", "rapor": "rapor.siparis"}


class ToptanciMenu:
    def __init__(self, b, tel: str, kisi: Kisi, izinler: set[str], panel_adresi: str = "", bayi_mi: bool = False):
        self.b, self.depo, self.tel, self.kisi, self.izinler = b, b.depo, tel, kisi, izinler
        self.s, self.is_, self.panel, self.bayi_mi = SiparisServisi(b), YarimIs(b.depo, tel), panel_adresi, bayi_mi
        self.foto: str | None = None   # "Fotoğrafı göster" basıldıysa gönderilecek fotoğraf

    def ana(self, onek: str = "") -> dict:
        gun, say = self.b.asistan._gun(), lambda *durumlar, **ek: self.depo.siparis_sayfasi(durumlar, 1, **ek)[1]
        n = {k: say(*LISTELER[k][1]) for k in "yohv"}
        talep = self.depo.acik_talep_sayisi()
        bugun = say("kontrol_bekliyor", "yeni", "sabah_islenecek", "hazirlaniyor", "hazir", "yolda", "teslim", gun=gun)
        ad = self.b.katalog.ayar_degeri("firma_adi", "") or "Firmanız"
        metin = (onek + "\n\n" if onek else "") + (f"🏪 {ad} – Sipariş Yönetimi\n\nBugünkü siparişler: {bugun}\nYeni: {n['y']}\nOnay bekleyen: {n['o']}\n"
                                                      f"Hazırlanan: {n['h']}\nYolda: {n['v']}\nBekleyen talep: {talep}")
        k = lambda yazi, adet: f"{yazi} ({adet})" if adet else yazi
        satirlar = [[d(k("📥 Yeni Siparişler", n["y"]), "p:l:y:0"), d(k("⏳ Onay Bekleyenler", n["o"]), "p:l:o:0")],
                    [d(k("📦 Hazırlananlar", n["h"]), "p:l:h:0"), d(k("🚚 Yoldakiler", n["v"]), "p:l:v:0")],
                    [d("✅ Teslim Edilenler", "p:l:t:0")] + ([d("📊 Gün Sonu Raporu", "p:rapor")] if "rapor.siparis" in self.izinler else []),
                    self._panel("🖥 Yönetim Paneli") + [d(k("🔔 Talepler", talep), "p:tl:0")]]
        if self.bayi_mi:
            satirlar.append([d("🛒 Bayi ekranı", "m:ana")])
        return ekran(metin, satirlar)

    def _panel(self, yazi: str = "🖥 Panelde aç") -> list:
        return [{"id": "panel", "baslik": yazi, "url": f"{self.panel}/panel#siparisler"}] if self.panel else []

    def isle(self, kimlik: str) -> dict | None:
        """Basılan düğmenin yerine yazılacak ekran. Yetkisiz ya da tanınmayan işlemde None."""
        p = kimlik.split(":")
        islem, no = p[1] if len(p) > 1 else "", p[2] if len(p) > 2 else ""
        if IZIN.get(islem) not in self.izinler:
            return None
        if islem not in ("x", "sg"):
            self.is_.sil()   # başka ekrana geçildi: yazılmakta olan cevap ya da düzenleme kapanır
        if islem == "ana":
            return self.ana()
        if islem == "l":
            return self.liste(no, sayi(p, 3))
        if islem == "tl":
            return self.talepler(sayi(p, 2))
        if islem == "rapor":
            return ekran(self.b.asistan.icmal_hazirla()["metin"][:3900], [[d("◀ Geri", "p:ana"), ANA]])
        if islem in ("tt", "sf", "to", "tr", "ts", "si", "sc", "sg", "sz"):
            return self.talep_islemi(islem, sayi(p, 2), p)
        if islem == "x":
            return self.duzenleyici().isle(p[2:], self.depo.siparis_al, self.kaydet)
        s = self.depo.siparis_al(no)
        if not s:
            return ekran("Sipariş bulunamadı.", [[d("◀ Geri", "p:ana"), ANA]])
        return self.siparis_islemi(islem, s, p)

    # ------------------------------------------------------------ siparişler
    def liste(self, hangi: str, sayfa: int) -> dict:
        hangi = hangi if hangi in LISTELER else "y"
        baslik, durumlar = LISTELER[hangi]
        rows, toplam = self.depo.siparis_sayfasi(durumlar, SAYFA, sayfa * SAYFA, artan=hangi != "t")   # bekleyen işte en eski üstte
        satirlar = [[d(f"#{s['siparis_no']} | {tl(s['toplam'])} | {s['bayi_adi']}"[:64], f"p:d:{s['siparis_no']}")] for s in rows]
        return ekran(f"{baslik}\n\n" + (f"Toplam {toplam} sipariş. Ayrıntı için siparişe basın." if rows else "Bu listede sipariş yok."),
                     satirlar + [gezinti(f"p:l:{hangi}", sayfa, toplam), [d("◀ Geri", "p:ana"), ANA]])

    def detay(self, s: dict, onek: str = "") -> dict:
        no, v, durum = s["siparis_no"], s["surum"], sade_durum(s["durum"])
        karar, ilerlet = "siparis.karar" in self.izinler, "siparis.ilerlet" in self.izinler
        metin = (onek + "\n\n" if onek else "") + siparis_metni(s, bayi_yaz=True, sinir=25) + (f"\nPersonel notu: {s['personel_notu']}" if s.get("personel_notu") else "")
        satirlar, acik = [], self.depo.talepler(no, acik=True)
        for t in acik:
            metin += f"\n\n🔔 {TALEP_ADLARI[t['tur']]}: {TALEP_DURUMLARI[t['durum']]}"
            satirlar.append([d(f"🔔 {TALEP_ADLARI[t['tur']]}", f"p:tt:{t['id']}")])
        if durum == "kontrol_bekliyor" and karar:
            satirlar += [toptanci_karar_dugmeleri(no, v)[0], [d("✏️ Düzenle", f"p:e:{no}")]]
        if ilerlet:
            if durum in ("yeni", "sabah_islenecek"):
                satirlar.append([d("👨‍🍳 Hazırlığa Başla", f"p:b:{no}:{v}")])
            if durum in ("yeni", "sabah_islenecek", "hazirlaniyor"):
                satirlar.append([d("📦 Sipariş Hazır", f"p:h:{no}:{v}"), d("🚚 Yola Çıktı", f"p:y:{no}:{v}")])
            elif durum == "hazir":
                satirlar.append([d("🚚 Yola Çıktı", f"p:y:{no}:{v}")])
            elif durum == "yolda":
                satirlar.append([d("✅ Teslim Edildi", f"p:k:{no}:{v}")])
        if karar and durum in ("yeni", "sabah_islenecek", "hazirlaniyor", "hazir", "yolda"):
            satirlar.append([d("❌ İptal Et", f"p:i:{no}:{v}")])
        liste = next((k for k, (_, durumlar) in LISTELER.items() if durum in durumlar), "y")
        return ekran(metin, satirlar + [self._panel(), [d("◀ Geri", f"p:l:{liste}:0"), ANA]])

    def _sebepler(self, s: dict, bas: str, on: str, ek: str = "") -> dict:
        return ekran(f"{siparis_metni(s, True, sinir=25)}\n\n{bas}",
                     [[d(x, f"{on}:{i}{ek}")] for i, x in enumerate(RET_SEBEPLERI)] + [[d("◀ Vazgeç", f"p:d:{s['siparis_no']}")]])

    def siparis_islemi(self, islem: str, s: dict, p: list[str]) -> dict:
        no, onek = s["siparis_no"], ""
        # eski p:s düğmesinde sürüm yok (p:s:no:sebep); yenisinde sebepten sonra gelir
        surum = sayi(p, 4 if islem == "s" else 3, -1)
        surum = surum if surum >= 0 else None
        if islem in ("d", "v"):
            return self.detay(s)
        if islem == "e":
            if sade_durum(s["durum"]) != "kontrol_bekliyor":
                return self.detay(s, "Yalnız onay bekleyen sipariş düzeltilebilir.")
            return self.duzenleyici().basla(s)
        if surum is not None and surum != s["surum"]:
            return self.detay(s, DEGISTI)
        if surum is None and islem not in ("o", "r", "s"):   # yeni işlemlerin hepsi sürüm taşır
            return self.detay(s)
        if islem == "r":
            if sade_durum(s["durum"]) != "kontrol_bekliyor":
                return self.detay(s, "Bu sipariş kontrol beklemiyor, karar zaten verilmiş.")
            return self._sebepler(s, "Ret sebebi seçin:", f"p:s:{no}", f":{s['surum']}")
        if islem == "i":
            return self._sebepler(s, "Bu siparişi iptal etmek istediğinizden emin misiniz? İptal sebebini seçin, bayiye bu sebep bildirilir:", f"p:is:{no}:{s['surum']}")
        if islem == "y" and sade_durum(s["durum"]) in ("yeni", "sabah_islenecek", "hazirlaniyor", "hazir"):
            return ekran(f"Bayi: {s['bayi_adi']}\nSipariş No: {no}\nToplam: {tl(s['toplam'])}\n\nBu siparişin sevkiyata çıktığını onaylıyor musunuz?",
                         [[d("Evet, yola çıktı", f"p:ye:{no}:{s['surum']}")], [d("Vazgeç", f"p:d:{no}")]])
        if islem == "k" and sade_durum(s["durum"]) == "yolda":
            return ekran(f"Bayi: {s['bayi_adi']}\nSipariş No: {no}\n\nBayi teslim aldığını doğrulamadı. Teslimatı siz mi kaydediyorsunuz?",
                         [[d("Evet, teslim edildi", f"p:ke:{no}:{s['surum']}")], [d("Vazgeç", f"p:d:{no}")]])
        try:
            if islem in ("o", "s"):
                sebep_no = sayi(p, 3, -1)
                if islem == "s" and not 0 <= sebep_no < len(RET_SEBEPLERI):
                    return self.detay(s)
                sebep = RET_SEBEPLERI[sebep_no] if islem == "s" else ""
                r = self.s.karar(no, "ret" if islem == "s" else "onay", sebep, self.kisi, surum, "telegram")
                onek = (f"❌ Reddedildi ({sebep}). Ürünler stoğa geri eklendi" if islem == "s" else "✅ Onaylandı, hazırlığa geçti") + self._haber(r)
            else:
                hedef, sebep = {"h": "hazir", "b": "hazirlaniyor", "ye": "yolda", "ke": "teslim", "is": "iptal"}.get(islem), ""
                if not hedef:
                    return self.detay(s, DEGISTI)
                if islem == "is":
                    if not 0 <= sayi(p, 4, -1) < len(RET_SEBEPLERI):
                        return self.detay(s)
                    sebep = RET_SEBEPLERI[int(p[4])]
                elif not self._ileri_mi(s, hedef):
                    return self.detay(s, f"Bu sipariş zaten: {durum_adi(s['durum'])}.")
                r = self.s.ilerlet(no, hedef, surum, self.kisi, "siparis.karar" in self.izinler, sebep, "telegram", iptal_haberi=True, rol="telegram")
                onek = {"hazir": "📦 Sipariş hazır olarak işaretlendi", "hazirlaniyor": "👨‍🍳 Hazırlık başladı", "yolda": "🚚 Sipariş yola çıktı",
                        "teslim": "✅ Teslimat kaydedildi", "iptal": "❌ Sipariş iptal edildi. Ürünler stoğa geri eklendi"}[hedef] + self._haber(r)
        except IslemHatasi as e:
            onek = e.metin
        except SurumCakismasi:
            onek = DEGISTI
        return self.detay(self.depo.siparis_al(no), onek)

    @staticmethod
    def _ileri_mi(s: dict, hedef: str) -> bool:
        from .yonetim import DURUM_SIRASI
        return DURUM_SIRASI[hedef] > DURUM_SIRASI.get(sade_durum(s["durum"]), 0)

    @staticmethod
    def _haber(r: dict) -> str:
        """Bayiye haberin gerçek sonucu: gitmediyse gitti denmez."""
        g = r.get("gonderim") or []
        if not g:
            return "."
        return ". Bayiye haber verildi." if all(x.get("durum") == "gonderildi" for x in g) else ". Bayiye haber şu an gönderilemedi, panelde Mesajlar bölümünde görünür."

    def duzenleyici(self) -> Duzenleyici:
        z = Duzenleyici("p:x", self.s, self.tel, lambda: [d("◀ Geri", "p:ana"), ANA])
        z.detay = self.detay
        return z

    def kaydet(self, v: dict, s: dict) -> dict:
        try:
            self.s.duzelt(v["no"], v["m"], v["surum"], self.kisi, "telegram")
            onek = "✅ Miktarlar güncellendi. Bayi, siz onaylayınca yeni miktarları görecek."
        except IslemHatasi as e:
            return self.duzenleyici()._liste(v, s, f"⚠️ {e.metin}")
        except SurumCakismasi:
            onek = DEGISTI
        self.is_.sil()
        return self.detay(self.depo.siparis_al(v["no"]), onek)

    # ------------------------------------------------------------ talepler ve sorunlar
    def talepler(self, sayfa: int) -> dict:
        toplam = self.depo.acik_talep_sayisi()
        rows = self.depo.talepler(acik=True, limit=SAYFA, atla=sayfa * SAYFA)
        return ekran("🔔 Talepler\n\n" + (f"Bekleyen {toplam} talep var." if rows else "Bekleyen talep yok."),
                     [[d(f"{TALEP_ADLARI[t['tur']]} | #{t['siparis_no']} | {t['bayi_adi']}"[:64], f"p:tt:{t['id']}")] for t in rows]
                     + [gezinti("p:tl", sayfa, toplam), [d("◀ Geri", "p:ana"), ANA]])

    def talep(self, t: dict, onek: str = "") -> dict:
        dugmeler = talep_dugmeleri(t)
        if "siparis.karar" not in self.izinler:
            dugmeler = [[x for x in satir if x["id"].split(":")[1] in ("d", "sf")] for satir in dugmeler]
        return ekran((onek + "\n\n" if onek else "") + self.s.talep_metni(t, self.depo.siparis_al(t["siparis_no"])), dugmeler + [[d("◀ Geri", "p:tl:0"), ANA]])

    def talep_islemi(self, islem: str, tid: int, p: list[str]) -> dict:
        t, onek = self.depo.talep_al(tid), ""
        if not t:
            return ekran("Talep bulunamadı.", [[d("◀ Geri", "p:tl:0"), ANA]])
        if islem == "sf":
            self.foto = t.get("foto")
        elif islem == "tr" and t["durum"] == "bekliyor":
            return ekran(f"{self.s.talep_metni(t)}\n\nRet sebebi seçin:",
                         [[d(x, f"p:ts:{tid}:{i}")] for i, x in enumerate(RET_SEBEPLERI)] + [[d("◀ Vazgeç", f"p:tt:{tid}")]])
        elif islem == "sc":
            if t["tur"] != "sorun" or t["durum"] == "cozuldu":
                return self.talep(t, "Bu kayda cevap yazılamaz.")
            return self._cevap_taslagi(self.is_.yaz({"tur": "cevap", "talep": tid, "metin": ""}), t)
        elif islem != "tt":
            try:
                if islem in ("to", "ts", "tr"):
                    sebep = RET_SEBEPLERI[sayi(p, 3)] if islem == "ts" and sayi(p, 3) < len(RET_SEBEPLERI) else ""
                    r = self.s.talep_karari(tid, islem == "to", self.kisi, sebep)
                    onek = ("✅ Talep onaylandı" if islem == "to" else "❌ Talep reddedildi, sipariş aynen devam ediyor") + self._haber(r)
                elif islem == "sg":
                    v = self.is_.al("cevap")
                    if not v or v["talep"] != tid:
                        return self.talep(t)
                    self.is_.sil()
                    onek = "💬 Cevabınız kaydedildi" + self._haber(self.s.sorun_islem(tid, "cevap", self.kisi, v["metin"]))
                else:
                    r = self.s.sorun_islem(tid, "incele" if islem == "si" else "coz", self.kisi)
                    onek = ("🔎 İncelemeye alındı" if islem == "si" else "✅ Çözüldü olarak işaretlendi") + self._haber(r)
            except IslemHatasi as e:
                onek = e.metin
        return self.talep(self.depo.talep_al(tid), onek)

    def _cevap_taslagi(self, v: dict, t: dict) -> dict:
        tid = v["talep"]
        metin = f"💬 Bayiye cevap\n\nBayi: {t['bayi_adi']}\nSipariş No: {t['siparis_no']}\nSorun: {t['sorun_turu']}\n\n"
        metin += f"Cevabınız: {v['metin']}\n\nBayiye gönderilsin mi?" if v["metin"] else "Bayiye gidecek cevabı yazın."
        return ekran(metin, [[d("📨 Gönder", f"p:sg:{tid}")] if v["metin"] else [], [d("Vazgeç", f"p:tt:{tid}"), ANA]])

    def yazi(self, metin: str) -> dict | None:
        """Cevap yazılması bekleniyorsa yazıyı taslağa koyar; miktar düzeltiliyorsa düzenlemeye verir. İkisi de yoksa None."""
        if "siparis.karar" in self.izinler and self.is_.al("duzenle"):
            return self.duzenleyici().yazi(metin, self.depo.siparis_al)
        v = self.is_.al("cevap")
        t = self.depo.talep_al(v["talep"]) if v and "siparis.karar" in self.izinler else None
        if not t:
            return None
        v["metin"] = " ".join(metin.split())[:ACIKLAMA_SINIRI]
        return self._cevap_taslagi(self.is_.yaz(v), t)
