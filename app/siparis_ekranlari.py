"""Bayi ve toptancı ekranlarının ortak parçaları: düğme satırları, sayfalama, yarım kalan iş (taslak) ve sipariş düzenleyici.

Yarım kalan iş (düzenleme, yazılmakta olan sorun açıklaması ya da cevap) açık sepetten AYRI tutulur: konusmalar tablosunda
"<telefon>#is" anahtarıyla, durumu hep BOS. Böylece sepet bozulmaz ve bekleyen konuşma sayılmaz. Kişi başına tek yarım iş olur.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime

from .akis import miktar_yaz, tl
from .depo import _simdi
from .siparis_servisi import EN_COK_MIKTAR, IslemHatasi

SAYFA = 6
DUZEN_SAYFA = 8   # düzenleme ekranında ürün: Telegram bir mesajda en çok 100 düğme kabul eder
IS_OMRU_DK = 60
MIKTAR = re.compile(r"\d{1,6}(?:\.\d{1,3})?")
YAZILAN_MIKTAR = re.compile(r"(\d{1,6}(?:[.,]\d{1,3})?)\s*([^\W\d_]*)")   # "8", "8 koli", "2,5 kg"
HAZIR_MIKTARLAR = (1, 2, 3, 5, 10, 20)


def d(baslik: str, kimlik: str) -> dict:
    return {"id": kimlik, "baslik": baslik}


def ekran(metin: str, satirlar: list | None = None) -> dict:
    return {"metin": metin, "satirlar": [s for s in satirlar or [] if s]}


def sayi(p: list[str], i: int, yoksa: int = 0) -> int:
    return int(p[i]) if len(p) > i and re.fullmatch(r"\d{1,9}", p[i]) else yoksa


def gezinti(on: str, sayfa: int, toplam: int, boy: int = SAYFA) -> list:
    return ([d("◀ Önceki", f"{on}:{sayfa - 1}")] if sayfa > 0 else []) + ([d("Sonraki ▶", f"{on}:{sayfa + 1}")] if (sayfa + 1) * boy < toplam else [])


class YarimIs:
    def __init__(self, depo, tel: str):
        self.depo, self.anahtar = depo, f"{tel}#is"

    def al(self, tur: str | None = None) -> dict | None:
        v = self.depo.konusma_al(self.anahtar)[1]
        if not v or (tur and v.get("tur") != tur):
            return None
        gecen = datetime.fromisoformat(_simdi()) - datetime.fromisoformat(v["zaman"])
        return v if gecen.total_seconds() < IS_OMRU_DK * 60 else None

    def yaz(self, v: dict) -> dict:
        v["zaman"] = _simdi()
        self.depo.konusma_kaydet(self.anahtar, "BOS", v)
        return v

    def sil(self) -> None:
        if self.depo.konusma_al(self.anahtar)[1]:
            self.depo.konusma_kaydet(self.anahtar, "BOS", {})


class Duzenleyici:
    """Sipariş düzenleme ekranları. Kaydet'e basılana kadar siparişte hiçbir şey değişmez.
    on: düğme ön eki ("m:e" bayi, "p:x" toptancı). Düğmeler düzenlemenin kısa kimliğini taşır; eski ekranın düğmesi
    başka bir siparişin düzenlemesine karışmaz. Bayi ürün ekleyebilir; toptancı yalnız miktarı düzeltir (paneldeki kural)."""

    def __init__(self, on: str, servis, tel: str, geri, gruplar=None, olagan=None):
        self.on, self.s, self.tel, self.geri, self.gruplar, self.olagan = on, servis, tel, geri, gruplar, olagan
        self.depo, self.is_ = servis.depo, YarimIs(servis.depo, tel)

    def basla(self, s: dict, talep: bool = False) -> dict:
        v = self.is_.yaz({"tur": "duzenle", "on": self.on, "id": secrets.token_hex(3), "no": s["siparis_no"], "surum": s["surum"], "talep": talep,
                          "m": {k["kod"]: float(k["miktar"]) for k in s["kalemler"]}, "o": {}})
        return self._liste(v, s)

    def _k(self, v: dict, *parca) -> str:
        return ":".join([self.on, v["id"], *map(str, parca)])

    def isle(self, p: list[str], siparis_al, kaydet) -> dict:
        """p: ön ekten sonraki parçalar [kimlik, işlem, ...]. siparis_al(no): yetkisi denetlenmiş sipariş ya da None."""
        v = self.is_.al("duzenle")
        if not v or v["on"] != self.on or not p or p[0] != v["id"]:
            return ekran("Bu düzenleme artık geçerli değil. Siparişi yeniden açabilirsiniz.", [self.geri()])
        s = siparis_al(v["no"])
        if not s:
            self.is_.sil()
            return ekran("Sipariş bulunamadı.", [self.geri()])
        islem, kod = p[1] if len(p) > 1 else "", p[2] if len(p) > 2 else ""
        if islem == "v":
            self.is_.sil()
            return self.detay(s, "Değişiklik yapılmadı.")
        if s["surum"] != v["surum"]:
            self.is_.sil()
            return self.detay(s, "Bu sipariş bu arada değişti, düzenlemeniz kaydedilmedi. Güncel hali aşağıda.")
        if islem == "k":
            return kaydet(v, s)
        if islem == "y":
            v["s"] = sayi(p, 2)
            return self._liste(v, s)
        if islem == "g" and self.gruplar:
            return self._urunler(v, sayi(p, 2, -1), sayi(p, 3))
        if islem == "u":
            return self._urun(v, s, kod)
        if islem == "t":
            return self._tus(v, s, kod, p[3] if len(p) > 3 else "")
        if islem == "c" and kod in v["m"]:
            v["m"][kod] = 0
            v["o"].pop(kod, None)
            return self._liste(self.is_.yaz(v), s)
        if islem in ("s", "w") and len(p) == 4 and MIKTAR.fullmatch(p[3]) and float(p[3]) > 0:
            return self._ayarla(v, s, kod, float(p[3]), teyitli=islem == "w")
        return self._liste(v, s)

    def yazi(self, metin: str, siparis_al) -> dict | None:
        """Düzenleme açıkken yazılan mesaj açık sepete karışmaz: miktarsa ekrandaki ürüne yazılır, değilse ekran yol gösterir.
        Açık düzenleme yoksa None (normal akış)."""
        v = self.is_.al("duzenle")
        if not v or v["on"] != self.on:
            return None
        s = siparis_al(v["no"])
        if not s or s["surum"] != v["surum"]:
            self.is_.sil()
            return self.detay(s, "Bu sipariş bu arada değişti, düzenlemeniz kaydedilmedi. Güncel hali aşağıda.") if s else ekran("Sipariş bulunamadı.", [self.geri()])
        m, kod = YAZILAN_MIKTAR.fullmatch(metin.strip()), v.get("e")
        ad = self._ad(s, kod) if kod else None
        if m and ad and m[2].casefold() in ("", ad[1].casefold()) and float(m[1].replace(",", ".")) > 0:
            return self._ayarla(v, s, kod, float(m[1].replace(",", ".")), teyitli=False)
        return self._liste(v, s, "Şu an bir sipariş düzenliyorsunuz. Miktarı değiştirmek için ürüne basın. Başka bir şey yazmak için önce kaydedin ya da Vazgeç'e basın.")

    def _ekranda(self, v: dict, kod: str | None) -> None:
        """Yazılan miktarın hangi ürüne ait olduğunu bilmek için ekrandaki ürün taslakta durur."""
        if v.get("e") != kod:
            v["e"] = kod
            self.is_.yaz(v)

    def detay(self, s: dict, onek: str) -> dict:   # çağıran kendi detay ekranını koyar
        return ekran(onek, [self.geri()])

    def _ad(self, s: dict, kod: str) -> tuple[str, str] | None:
        """(ad, birim). Siparişte olmayan ürün yalnız ekleme açıkken ve satıştayken geçerlidir."""
        k = next((k for k in s["kalemler"] if k["kod"] == kod), None)
        if k:
            return k["ad"], k["birim"]
        u = self.depo.urun_al(kod) if self.gruplar else None
        return (u["ad"], u["birim"]) if u and u.get("aktif", True) else None

    def _liste(self, v: dict, s: dict, onek: str = "") -> dict:
        self._ekranda(v, None)
        satirlar, dugmeler, hepsi = [], [], list(v["m"].items())
        sayfa = min(max(v.get("s", 0), 0), max(len(hepsi) - 1, 0) // DUZEN_SAYFA)
        for kod, m in hepsi[sayfa * DUZEN_SAYFA:(sayfa + 1) * DUZEN_SAYFA]:
            ad = self._ad(s, kod)
            if not ad:
                continue
            eski = next((float(k["miktar"]) for k in s["kalemler"] if k["kod"] == kod), 0.0)
            not_ = "" if m == eski else (" (yeni)" if not eski else f" (önce {miktar_yaz(eski)})")
            satirlar.append(f"• {ad[0]}: " + (f"{miktar_yaz(m)} {ad[1]}{not_}" if m else f"çıkarılacak ({miktar_yaz(eski)} {ad[1]})"))
            dugmeler.append([d(f"✏️ {ad[0]} ({miktar_yaz(m)} {ad[1]})"[:64], self._k(v, "u", kod))] + ([d("❌", self._k(v, "c", kod))] if m else []))
        toplam = ""
        if len(hepsi) > DUZEN_SAYFA:
            eskiler = {k["kod"]: float(k["miktar"]) for k in s["kalemler"]}
            satirlar.append(f"\nSayfa {sayfa + 1}/{(len(hepsi) - 1) // DUZEN_SAYFA + 1}. Toplam {len(hepsi)} ürün, "
                            f"{sum(m != eskiler.get(kod, 0) for kod, m in hepsi)} değişiklik.")
        if self.gruplar:   # bayi: bugünkü fiyat ve iskontoyla yeni toplam
            try:
                y = self.s.yeni_kalemler(s, v["m"])
                toplam = f"\n\nÖnceki toplam: {tl(s['toplam'])}\nYeni toplam: {tl(y['toplam'])}" + (f" (%{miktar_yaz(y['iskonto_orani'])} iskontolu)" if y["iskonto"] else "")
            except IslemHatasi as e:
                toplam = f"\n\n{e.metin}"
        bas = f"✏️ Sipariş düzenleme\nSipariş No: {s['siparis_no']}"
        if v["talep"]:
            bas += "\n\nSiparişiniz hazırlanıyor. Değişiklik talep olarak gönderilir, firma onaylayana kadar siparişiniz aynen kalır."
        kaydet = "📨 Talebi gönder" if v["talep"] else "💾 Değişiklikleri kaydet"
        return ekran((onek + "\n\n" if onek else "") + bas + "\n\n" + "\n".join(satirlar) + toplam,
                     dugmeler + [gezinti(self._k(v, "y"), sayfa, len(hepsi), DUZEN_SAYFA)] + [[d("➕ Ürün ekle", self._k(v, "g"))] if self.gruplar else [], [d(kaydet, self._k(v, "k"))], [d("Vazgeç", self._k(v, "v"))]])

    def _urunler(self, v: dict, gi: int, sayfa: int) -> dict:
        gruplar = self.gruplar()
        if len(gruplar) == 1:
            gi = 0
        if not 0 <= gi < len(gruplar):
            ds = [d(ad, self._k(v, "g", i, 0)) for i, (ad, _) in enumerate(gruplar)]
            return ekran("Hangi gruptan ürün ekleyeceksiniz?" if ds else "Şu an eklenebilecek ürün yok.",
                         [ds[i:i + 2] for i in range(0, len(ds), 2)] + [[d("◀ Geri", self._k(v, "l"))]])
        ad, urunler = gruplar[gi]
        parca = urunler[sayfa * SAYFA:(sayfa + 1) * SAYFA]
        return ekran(f"{ad}\nEklenecek ürünü seçin:", [[d(f"{u['ad']} · {tl(u.get('fiyat'))}"[:64], self._k(v, "u", u["kod"]))] for u in parca]
                     + [gezinti(self._k(v, "g", gi), sayfa, len(urunler)), [d("◀ Geri", self._k(v, "g" if len(gruplar) > 1 else "l"))]])

    def _urun(self, v: dict, s: dict, kod: str, onek: str = "") -> dict:
        ad = self._ad(s, kod)
        if not ad:
            return self._liste(v, s, "Bu ürün artık listede yok.")
        self._ekranda(v, kod)
        m, yaz = v["m"].get(kod, 0), lambda x: f"{x:g}"
        satir = ([d(f"➖ 1 ({miktar_yaz(m - 1)})", self._k(v, "s", kod, yaz(m - 1)))] if m - 1 > 0 else []) + [d(f"➕ 1 ({miktar_yaz(m + 1)})", self._k(v, "s", kod, yaz(m + 1)))]
        hazir = [d(str(x), self._k(v, "s", kod, x)) for x in HAZIR_MIKTARLAR if x != m]
        return ekran((onek + "\n\n" if onek else "") + f"{ad[0]}\nMiktar: {miktar_yaz(m)} {ad[1]}\n\nYeni miktarı seçin:",
                     [satir, hazir[:3], hazir[3:6], [d("🔢 Başka miktar", self._k(v, "t", kod, ""))],
                      [d("❌ Ürünü çıkar", self._k(v, "c", kod))] if m else [], [d("◀ Geri", self._k(v, "l"))]])

    def _tus(self, v: dict, s: dict, kod: str, rakam: str) -> dict:
        ad = self._ad(s, kod)
        if not ad:
            return self._liste(v, s, "Bu ürün artık listede yok.")
        self._ekranda(v, kod)
        rakam = "".join(c for c in rakam if c.isdigit())[:6].lstrip("0")
        tus = lambda c: d(c, self._k(v, "t", kod, (rakam + c)[:6]))
        son = [d("⌫", self._k(v, "t", kod, rakam[:-1])), tus("0")] + ([d("✔ Tamam", self._k(v, "s", kod, rakam))] if rakam else [])
        return ekran(f"{ad[0]}\nMiktar: {rakam or '…'} {ad[1]}", [[tus(c) for c in "123"], [tus(c) for c in "456"], [tus(c) for c in "789"], son,
                                                                    [d("◀ Geri", self._k(v, "u", kod))]])

    def _ayarla(self, v: dict, s: dict, kod: str, miktar: float, teyitli: bool) -> dict:
        ad = self._ad(s, kod)
        if not ad or miktar > EN_COK_MIKTAR:
            return self._liste(v, s, "Bu değişiklik yapılamadı.")
        u, eski = self.depo.urun_al(kod), next((float(k["miktar"]) for k in s["kalemler"] if k["kod"] == kod), 0.0)
        if u and u.get("stok") is not None and miktar - eski > u["stok"]:
            return self._urun(v, s, kod, f"⚠️ Stok yetersiz. En çok {miktar_yaz(eski + u['stok'])} {ad[1]} olabilir.")
        v["o"].pop(kod, None)
        if self.olagan and miktar > eski:
            onceki, kendi = self.olagan(kod, miktar)
            if onceki is not None and not teyitli:
                neden = f"Önceki en yüksek miktarınız {miktar_yaz(onceki)} {ad[1]}." if kendi and onceki else "Bu, her zamankinden çok yüksek bir miktar."
                return ekran(f"⚠️ {ad[0]}: {miktar_yaz(miktar)} {ad[1]}\n\n{neden} Doğru mu?",
                             [[d("Evet, doğru", self._k(v, "w", kod, f"{miktar:g}"))], [d("Miktarı değiştir", self._k(v, "u", kod))]])
            if onceki is not None:
                v["o"][kod] = onceki
        if kod not in v["m"]:
            v["s"] = len(v["m"]) // DUZEN_SAYFA   # eklenen ürün son sayfada görünür
        v["m"][kod] = miktar
        return self._liste(self.is_.yaz(v), s)
