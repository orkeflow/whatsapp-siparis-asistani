"""Bayinin verilmiş siparişleri: listeler, detay, düzenleme, iptal, teslim alma, sorun bildirme, tekrar sipariş.

Bütün kurallar siparis_servisi'ndedir; burada yalnız ekranlar var. Sipariş her adımda servis.bayinin() ile yeniden okunur:
bayi başkasının siparişini düğme kimliğini değiştirerek de göremez.
"""
from __future__ import annotations

from .akis import durum_adi, siparis_metni, tl
from .depo import SurumCakismasi, sade_durum
from .siparis_ekranlari import SAYFA, Duzenleyici, YarimIs, d, ekran, gezinti, sayi
from .siparis_servisi import (ACIKLAMA_SINIRI, BAYI_ACIK, DEGISTI, SORUN_TURLERI, SORUNLU, TALEP_ADLARI, TALEP_DURUMLARI, TALEPLIK, IslemHatasi)

LISTELER = {
    "a": ("🟢 Aktif siparişler", ("kontrol_bekliyor", "yeni", "sabah_islenecek", "hazirlaniyor", "hazir", "yolda")),
    "g": ("📚 Geçmiş siparişler", ("teslim",)),
    "i": ("❌ İptal edilen siparişler", ("iptal",)),
    "t": ("🚚 Teslimat takibi", ("yolda", "hazir")),
    "r": ("🔄 Tekrar sipariş", ("kontrol_bekliyor", "yeni", "sabah_islenecek", "hazirlaniyor", "hazir", "yolda", "teslim")),
}
ANA = d("🏠 Ana Menü", "m:ana")
ISLEMLER = {"durum", "ol", "od", "eb", "e", "ip", "ie", "ta", "te", "sb", "ss", "sg", "tl", "tk", "tb"}
YARIM_KALAN = {"e", "ss", "sg"}   # bu düğmeler yarım işi sürdürür, diğerleri kapatır


class BayiSiparisleri:
    def __init__(self, menu, servis, tel: str, bayi: dict):
        self.m, self.s, self.depo, self.tel, self.bayi = menu, servis, servis.depo, tel, bayi
        self.is_ = YarimIs(self.depo, tel)

    def isle(self, p: list[str]) -> tuple[list[dict], list]:
        islem, no = p[1], p[2] if len(p) > 2 else ""
        if islem == "durum":
            return [self.siparislerim()], []
        if islem in ("ol", "tl"):
            return [self.liste("r" if islem == "tl" else no, sayi(p, 2 if islem == "tl" else 3))], []
        if islem in ("tk", "tb"):
            return self.tekrar(no, bosalt=islem == "tb")
        if islem == "e":
            return [self.duzenleyici().isle(p[2:], lambda n: self.s.bayinin(n, self.bayi), self.kaydet)], []
        s = self.s.bayinin(no, self.bayi)
        if not s:
            return [ekran("Sipariş bulunamadı.", [[d("◀ Geri", "m:durum"), ANA]])], []
        if islem == "od":
            return [self.detay(s, liste=p[3] if len(p) > 3 else "a", sayfa=sayi(p, 4))], []
        if islem == "eb":
            return [self.duzenle(s)], []
        if islem in ("ip", "ie", "ta", "te"):
            return [self.onayli(islem, s, sayi(p, 3, -1))], []
        if islem == "ss" and len(p) > 3:
            return [self.sorun_sec(s, sayi(p, 3, -1))], []
        if islem == "sg":
            return [self.sorun_gonder(s)], []
        return [self.sorun_turleri(s)], []

    # ------------------------------------------------------------ listeler
    def siparislerim(self) -> dict:
        n = {k: self.depo.siparis_sayfasi(LISTELER[k][1], 1, 0, self.bayi)[1] for k in "agi"}
        return ekran("📦 Siparişlerim\n\nHangi siparişlere bakmak istersiniz?", [
            [d(f"🟢 Aktif siparişler ({n['a']})", "m:ol:a:0")], [d(f"📚 Geçmiş siparişler ({n['g']})", "m:ol:g:0")],
            [d(f"❌ İptal edilen siparişler ({n['i']})", "m:ol:i:0")], [d("◀ Geri", "m:ana"), ANA]])

    def liste(self, hangi: str, sayfa: int) -> dict:
        hangi = hangi if hangi in LISTELER else "a"
        baslik, durumlar = LISTELER[hangi]
        rows, toplam = self.depo.siparis_sayfasi(durumlar, SAYFA, sayfa * SAYFA, self.bayi)
        geri = [d("◀ Geri", "m:ana" if hangi in "tr" else "m:durum"), ANA]
        if not rows:
            bos = {"t": "Yolda ya da çıkışa hazır siparişiniz yok.", "r": "Tekrarlanacak bir siparişiniz yok."}.get(hangi, "Bu listede sipariş yok.")
            return ekran(f"{baslik}\n\n{bos}", [geri])
        kimlik = (lambda s: f"m:tk:{s['siparis_no']}") if hangi == "r" else (lambda s: f"m:od:{s['siparis_no']}:{hangi}:{sayfa}")
        satirlar = [[d(f"📦 #{s['siparis_no']} | {tl(s['toplam'])} | {durum_adi(s['durum'])}"[:64], kimlik(s))] for s in rows]
        alt = "Tekrarlamak istediğiniz siparişi seçin. Güncel stok, fiyat ve iskontoyla sepetinize eklenir, siz onaylamadan sipariş verilmez." \
            if hangi == "r" else f"Toplam {toplam} sipariş. Ayrıntı için siparişe basın."
        return ekran(f"{baslik}\n\n{alt}", satirlar + [gezinti("m:tl" if hangi == "r" else f"m:ol:{hangi}", sayfa, toplam), geri])

    def detay(self, s: dict, onek: str = "", liste: str = "a", sayfa: int = 0) -> dict:
        no, v, durum = s["siparis_no"], s["surum"], sade_durum(s["durum"])
        metin = (onek + "\n\n" if onek else "") + siparis_metni(s, sinir=25)
        talepler = self.depo.talepler(no, limit=5)
        for t in talepler:
            metin += f"\n\n{TALEP_ADLARI[t['tur']]}: {TALEP_DURUMLARI[t['durum']]}" + (f"\nCevap: {t['cevap']}" if t.get("cevap") else "")
        satirlar = []
        if durum in BAYI_ACIK:
            satirlar.append([d("✏️ Düzenle", f"m:eb:{no}"), d("❌ İptal et", f"m:ip:{no}:{v}")])
        elif durum in TALEPLIK:
            acik = {t["tur"] for t in talepler if t["durum"] == "bekliyor"}
            satirlar += [[d("✏️ Düzenleme talebi oluştur", f"m:eb:{no}")]] if "duzenleme" not in acik else []
            satirlar += [[d("❌ İptal talebi oluştur", f"m:ip:{no}:{v}")]] if "iptal" not in acik else []
        elif durum == "yolda":
            satirlar.append([d("✅ Teslim Aldım", f"m:ta:{no}:{v}")])
        if durum in SORUNLU:
            satirlar.append([d("⚠️ Sorun Bildir", f"m:sb:{no}")])
        if durum in ("teslim", "iptal"):
            satirlar.append([d("🔄 Tekrar sipariş ver", f"m:tk:{no}")])
        return ekran(metin, satirlar + [[d("◀ Geri", f"m:ol:{liste if liste in LISTELER else 'a'}:{sayfa}"), ANA]])

    # ------------------------------------------------------------ düzenleme
    def duzenleyici(self) -> Duzenleyici:
        z = Duzenleyici("m:e", self.s, self.tel, lambda: [d("◀ Siparişlerim", "m:durum"), ANA], self.m._gruplar,
                        lambda kod, miktar: self.m.a._olagan_disi_mi(self.tel, kod, miktar))
        z.detay = self.detay
        return z

    def duzenle(self, s: dict) -> dict:
        durum = sade_durum(s["durum"])
        if durum in BAYI_ACIK or durum in TALEPLIK:
            return self.duzenleyici().basla(s, talep=durum in TALEPLIK)
        return self.detay(s, "Bu sipariş artık değiştirilemez.")

    def kaydet(self, v: dict, s: dict) -> dict:
        try:
            if v["talep"]:
                self.s.talep_ac(v["no"], self.bayi, "duzenleme", v["surum"], v["m"], v["o"])
                onek = "📨 Düzenleme talebiniz firmaya iletildi. Sonucu buradan haber vereceğiz."
            else:
                self.s.bayi_duzenle(v["no"], self.bayi, v["surum"], v["m"], v["o"])
                onek = "✅ Siparişiniz güncellendi."
        except IslemHatasi as e:
            return self.duzenleyici()._liste(v, s, f"⚠️ {e.metin}")   # taslak durur, bayi düzeltip yeniden kaydeder
        except SurumCakismasi:
            onek = DEGISTI
        self.is_.sil()
        return self.detay(self.s.bayinin(v["no"], self.bayi) or s, onek)

    # ------------------------------------------------------------ iptal ve teslim (ikinci onaylı)
    def onayli(self, islem: str, s: dict, surum: int) -> dict:
        no, durum = s["siparis_no"], sade_durum(s["durum"])
        vazgec = d("Vazgeç", f"m:od:{no}:a:0")
        if islem == "ip":
            if durum in BAYI_ACIK:
                return ekran(f"Sipariş No: {no}\nToplam: {tl(s['toplam'])}\n\nBu siparişi iptal etmek istediğinizden emin misiniz?",
                             [[d("Evet, iptal et", f"m:ie:{no}:{s['surum']}")], [vazgec]])
            if durum in TALEPLIK:
                return ekran(f"Sipariş No: {no}\nToplam: {tl(s['toplam'])}\n\nSiparişiniz hazırlanıyor. İptal için firmaya talep gönderilsin mi? "
                             "Firma onaylayana kadar siparişiniz aynen kalır.", [[d("Evet, talep gönder", f"m:ie:{no}:{s['surum']}")], [vazgec]])
            return self.detay(s, "Bu sipariş artık iptal edilemez.")
        if islem == "ta":
            if durum != "yolda":
                return self.detay(s, "Bu siparişin teslimatı zaten kayıtlı." if durum == "teslim" else "Bu sipariş henüz yola çıkmadı, teslim alınamaz.")
            return ekran(f"Sipariş No: {no}\nToplam: {tl(s['toplam'])}\n\nÜrünlerinizi eksiksiz teslim aldığınızı onaylıyor musunuz?",
                         [[d("Evet, teslim aldım", f"m:te:{no}:{s['surum']}")], [vazgec]])
        try:
            if islem == "te":
                self.s.teslim_al(no, self.bayi, surum)
                onek = "✅ Teslimatınız başarıyla kaydedildi.\nSiparişiniz için teşekkür ederiz."
            elif durum in TALEPLIK:
                self.s.talep_ac(no, self.bayi, "iptal", surum)
                onek = "📨 İptal talebiniz firmaya iletildi. Sonucu buradan haber vereceğiz."
            else:
                self.s.bayi_iptal(no, self.bayi, surum)
                onek = "❌ Siparişiniz iptal edildi."
        except IslemHatasi as e:
            onek = e.metin
        except SurumCakismasi:
            onek = DEGISTI
        return self.detay(self.s.bayinin(no, self.bayi) or s, onek)

    # ------------------------------------------------------------ teslimat sorunu
    def sorun_turleri(self, s: dict) -> dict:
        no = s["siparis_no"]
        if sade_durum(s["durum"]) not in SORUNLU:
            return self.detay(s, "Teslimat sorunu, sipariş yola çıktıktan sonra bildirilebilir.")
        if any(t["tur"] == "sorun" for t in self.depo.talepler(no, acik=True)):
            return self.detay(s, "Bu sipariş için açık bir sorun bildiriminiz zaten var. Firma size dönecek.")
        return ekran(f"⚠️ Sorun bildir\nSipariş No: {no}\n\nSorun nedir?",
                     [[d(a, f"m:ss:{no}:{i}")] for i, a in enumerate(SORUN_TURLERI)] + [[d("◀ Geri", f"m:od:{no}:a:0"), ANA]])

    def sorun_sec(self, s: dict, tur: int) -> dict:
        if not 0 <= tur < len(SORUN_TURLERI):
            return self.sorun_turleri(s)
        return self._sorun_taslagi(self.is_.yaz({"tur": "sorun", "no": s["siparis_no"], "sorun": tur, "metin": "", "foto": None}))

    def _sorun_taslagi(self, v: dict, onek: str = "") -> dict:
        no, diger = v["no"], v["sorun"] == len(SORUN_TURLERI) - 1
        metin = (onek + "\n\n" if onek else "") + f"⚠️ {SORUN_TURLERI[v['sorun']]}\nSipariş No: {no}\n"
        metin += f"\nAçıklamanız: {v['metin']}" if v["metin"] else ""
        metin += "\nFotoğraf eklendi." if v["foto"] else ""
        hazir = bool(v["metin"]) or not diger
        metin += "\n\n" + ("Lütfen sorunu kısaca yazın." if not hazir else "İsterseniz açıklama yazabilir ya da bir fotoğraf gönderebilirsiniz. Hazırsa Gönder'e basın.")
        return ekran(metin, [[d("📨 Gönder", f"m:sg:{no}")] if hazir else [], [d("Vazgeç", f"m:od:{no}:a:0"), ANA]])

    def yazi(self, metin: str, foto: str | None = None) -> dict | None:
        """Sorun bildirimi açıkken gelen yazı ya da fotoğraf açıklamaya eklenir; düzenleme açıkken yazı düzenlemeye gider.
        Yarım iş yoksa None (normal sipariş akışı)."""
        v = self.is_.al("sorun")
        if not v:
            return None if foto else self.duzenleyici().yazi(metin, lambda n: self.s.bayinin(n, self.bayi))
        v["foto"] = foto or v["foto"]
        v["metin"] = (v["metin"] + "\n" + metin.strip()).strip()[:ACIKLAMA_SINIRI]
        return self._sorun_taslagi(self.is_.yaz(v))

    def sorun_gonder(self, s: dict) -> dict:
        v = self.is_.al("sorun")
        if not v or v["no"] != s["siparis_no"]:
            return self.sorun_turleri(s)
        try:
            self.s.sorun_ac(v["no"], self.bayi, v["sorun"], v["metin"], v["foto"])
            onek = "📨 Sorun bildiriminiz firmaya iletildi. Cevap buraya gelecek."
        except IslemHatasi as e:
            onek = e.metin
        self.is_.sil()
        return self.detay(s, onek)

    # ------------------------------------------------------------ tekrar sipariş
    def tekrar(self, no: str, bosalt: bool) -> tuple[list[dict], list]:
        """Geçmiş siparişi sepete koyar ve özeti gösterir. Sepette ürün varsa önce sorar: iki kez basınca miktar katlanmaz."""
        s = self.s.bayinin(no, self.bayi)
        if not s:
            return [ekran("Sipariş bulunamadı.", [[d("◀ Geri", "m:tl:0"), ANA]])], []
        durum, veri = self.m._durum(self.tel)
        if not bosalt and durum != "BOS" and (veri["sepet"] or veri["sorular"]):
            return [ekran(f"Sepetinizde ürün var.\n\n{self.m._sepet_ozeti(veri)}\n\n{no} numaralı sipariş için sepetiniz boşaltılsın mı?",
                          [[d("Evet, boşalt ve tekrarla", f"m:tb:{no}")], [d("🧺 Sepetime dön", "m:sepet"), ANA]])], []
        self.depo.konusma_kaydet(self.tel, "BOS", {})
        return self.m._tekrar(self.tel, self.bayi, s)
