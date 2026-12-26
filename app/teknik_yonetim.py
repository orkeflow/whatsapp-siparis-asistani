"""Tezgah · Teknik Yönetim ekranının yeni adresleri: Genel Bakış, Sistem Sağlığı, İşlem Kayıtları, firma detayı, bağlantı
kontrolü, kullanıcı rolü. Hepsi Orkeflow yöneticisine açıktır (main.orkeflow_yetki). Eski /yonetim/* adresleri main.py'dedir.

İki kural: firmanın verisi her zaman kok_depo.firma(id) ile okunur (RLS atlanmaz); okunamayan sayı None döner, ekran onu
"Doğrulanamadı" yazar. Hata metinleri maskeli çıkar, bot anahtarı ve gizli mesaj adresi hiçbir cevapta yoktur.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from . import yetki
from .mesajlasma import sade_hata
from .panel_uclari import MESAJ_TURLERI, _govde, rol_dogrula
from .teknisyen import baglanti_sonucu, hata_kaydet, maskele
from .yonetim import DogrulamaHatasi

# Yanlış şifre, tutmayan imza gibi erişim olayları sistem hatası değildir; gitmeyen mesajlar ayrı listelenir.
HATA_SAYILMAYAN = ("panel_giris", "iki_asama", "webhook_imza", "kapso_imza", "telegram_imza", "bot_yoneticisi_imza",
                   "bilinmeyen_numara", "mesaj_gonder")
TURLER = {
    "firma": ("Firma", ("firma_acildi", "firma_durum", "firma_kanal", "firma_disa_aktarildi", "firma_sil", "firma_silindi", "firma_numara", "firma_paneller", "manager_esle")),
    "bot": ("Telegram botu", ("telegram_bagla", "telegram_kaldir", "telegram_onarim", "baglanti_kontrol")),
    "uyelik": ("Deneme ve üyelik", ("deneme_baslat", "abonelik", "manager_hizmet")),
    "kullanici": ("Kullanıcı", ("kullanici_ekle", "kullanici_duzenle", "kullanici_durum", "gecici_sifre", "sifre_degisti")),
    "giris": ("Giriş ve geçiş", ("panel_giris", "iki_asama", "firmaya_gecis")),
    "destek": ("Destek", ("hata_bildirimi_islem",)),
    "panel": ("Firma paneli", ()),
}
ADLAR = {
    "firma_acildi": "Firma açıldı", "firma_durum": "Firma durumu değişti", "firma_kanal": "Mesaj kanalı değişti",
    "firma_paneller": "Firmanın panelleri değişti", "firma_disa_aktarildi": "Firma verisi indirildi", "firma_sil": "Firma silinemedi", "firma_silindi": "Firma silindi",
    "manager_esle": "Orkeflow Manager eşleştirmesi", "manager_hizmet": "Lisans ya da hizmet Manager'dan değişti",
    "firma_numara": "WhatsApp numarası değişti", "telegram_bagla": "Bot bağlandı", "telegram_kaldir": "Bot kaldırıldı",
    "telegram_onarim": "Botun mesaj adresi yenilendi", "baglanti_kontrol": "Bağlantı kontrol edildi",
    "deneme_baslat": "Deneme başlatıldı", "abonelik": "Üyelik değişti", "kullanici_ekle": "Kullanıcı eklendi",
    "kullanici_duzenle": "Kullanıcının rolü ya da adı değişti", "kullanici_durum": "Giriş yetkisi değişti",
    "gecici_sifre": "Geçici şifre verildi", "sifre_degisti": "Şifre değiştirildi", "panel_giris": "Panele giriş",
    "iki_asama": "Doğrulama kodu", "firmaya_gecis": "Firma paneline geçildi", "hata_bildirimi_islem": "Destek talebi işlendi",
    # firma panelindeki işlemler (denetim kaydı)
    "siparis_durum": "Sipariş durumu değişti", "siparis_duzelt": "Sipariş düzeltildi", "siparis_notu": "Siparişe not yazıldı",
    "siparis_talebi": "Bayi talebi ya da teslimat sorunu",
    "ayar_kaydet": "Ayarlar kaydedildi", "mesaj_gonder": "Mesaj gönderildi", "mesaj_iptal": "Mesaj iptal edildi",
    "icmal_gonder": "Gün sonu raporu gönderildi", "sablon_kaydet": "Mesaj şablonu değişti", "urun_ekle": "Ürün eklendi",
    "urun_duzenle": "Ürün düzenlendi", "urun_fiyat": "Ürün fiyatı değişti", "urun_stok": "Ürün stoğu değişti",
    "bayi_ekle": "Bayi eklendi", "bayi_duzenle": "Bayi düzenlendi", "personel_ekle": "Personel eklendi",
    "personel_duzenle": "Personel düzenlendi", "personel_sifre": "Personele yeni şifre verildi",
}
SONUCLAR = {"basarili": "Başarılı", "basarisiz": "Başarısız", "engellendi": "Engellendi", "aktif": "Açıldı", "kapatildi": "Kapatıldı",
            "durduruldu": "Durduruldu", "kaldirildi": "Kaldırıldı", "eposta": "E-postayla gitti", "calisiyor": "Çalışıyor",
            "sorunlu": "Sorun var", "ulasilamadi": "Ulaşılamadı", "kuruldu": "Kuruldu", "kaydedildi": "Kaydedildi",
            "gecici_sifre_suresi_doldu": "Geçici şifrenin süresi dolmuş"}
KISILER = {"bot-yoneticisi": "Orkeflow Manager", "teknisyen": "Teknisyen", "sistem": "Sistem"}
BOYUT, EN_COK_SAYFA = 25, 40


@dataclass(frozen=True)
class Baglanti:
    yetki: Callable
    ayar: object
    kok_depo: object
    kasa: object
    postane: object
    teknisyen: object
    telegram: object
    firma_bul: Callable
    firma_ozeti: Callable
    abonelik: Callable
    webhook_adresi: Callable
    simdi: Callable


def _coz(ham) -> dict:
    try:
        v = json.loads(ham or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def _sonuc(r: dict) -> str:
    """Kaydın çıktısı tek kısa ifadeyle; ham JSON ekrana çıkmaz."""
    if r["hata"]:
        return "Başarısız: " + maskele(str(r["hata"]).splitlines()[0])[:160]
    c = _coz(r["cikti"])
    if c.get("bot"):
        return f"@{c['bot']}"
    if r["adim"] == "abonelik":
        return f"Bitiş {c['abonelik_bitis']}" if c.get("abonelik_bitis") else "Süresiz"
    if c.get("rol"):
        return yetki.rol_adi(c["rol"])
    if c.get("bitis"):
        return f"Bitiş {str(c['bitis'])[:16].replace('T', ' ')}"
    if c.get("durum"):
        return {"yeni": "Yeni", "inceleniyor": "İnceleniyor", "cozuldu": "Çözüldü", "reddedildi": "Reddedildi"}.get(c["durum"], str(c["durum"]))
    if c:
        return ""
    yazi = str(r["cikti"] or "")
    return SONUCLAR.get(yazi, yazi[:80])


def yonlendirici(m: Baglanti) -> APIRouter:
    y = APIRouter()

    def _dun() -> str:
        return (m.simdi() - timedelta(hours=24)).isoformat(timespec="seconds")

    def _oku(is_, *a):
        """Tek parçanın sorunu ekranı bozmaz: okunamazsa None ("Doğrulanamadı") ve hata kayda düşer."""
        try:
            return is_(*a)
        except Exception as e:
            hata_kaydet(m.kok_depo, exc=e, nerede="sunucu")
            return None

    def _acik_destek(d) -> int:
        return sum(len(d.hata_bildirimleri(durum=x, limit=1000)) for x in ("yeni", "inceleniyor"))

    def _teknik(f: dict) -> dict:
        d, alt = m.kok_depo.firma(f["id"]), _dun()
        sayim = _oku(d.takilan_sayilari)
        return {"hata": _oku(d.hata_sayisi, alt, HATA_SAYILMAYAN), "gitmeyen": _oku(lambda: len(d.taslaklar_sonra("hata", alt))),
                "takilan": None if sayim is None else sayim.get("bekliyor", 0)}

    def _saglik(f: dict, t: dict, okunamadi: bool = False) -> dict:
        """Firmanın sistem durumu: durduruldu | sorun | dikkat | dogrulanamadi | denetlenmedi | calisiyor."""
        if f["durum"] != "aktif":
            return {"durum": "durduruldu", "nedenler": ["Firma durduruldu, mesajlar işlenmiyor."]}
        a, b, sorun, dikkat = m.abonelik(f), m.teknisyen.baglanti(f), [], []
        if a.get("durduruldu"):
            return {"durum": "durduruldu", "nedenler": ["Hizmet Orkeflow Manager'dan durduruldu. Sipariş alınmıyor, panel yalnız okunuyor."]}
        telegramda = (f.get("kanal") or "telegram") == "telegram"
        if a["plan"] == "baslamadi":
            dikkat.append("Asistan cevap vermiyor: deneme başlatılmadı.")
        elif not a["aktif"]:
            sorun.append("Asistan cevap vermiyor: süre doldu.")
        if telegramda and b["durum"] == "bagli_degil":
            dikkat.append("Telegram botu bağlı değil.")
        elif telegramda and b["durum"] == "sorunlu":
            sorun.append(b["aciklama"])
        if not telegramda and f.get("baglanti_durumu") == "koptu":
            sorun.append("WhatsApp bağlantısı koptu.")
        if t["takilan"]:
            sorun.append(f"{t['takilan']} bayi mesajı cevapsız bekliyor.")
        if t["hata"]:
            dikkat.append(f"Son 24 saatte {t['hata']} sistem hatası var.")
        if t["gitmeyen"]:
            dikkat.append(f"Son 24 saatte {t['gitmeyen']} mesaj gönderilemedi.")
        eksik = okunamadi or None in t.values() or (telegramda and b["durum"] == "ulasilamadi")
        if eksik:
            dikkat.append(b["aciklama"] if b["durum"] == "ulasilamadi" else "Bazı bilgiler okunamadı.")
        durum = ("sorun" if sorun else "dogrulanamadi" if eksik else "dikkat" if dikkat
                 else "denetlenmedi" if telegramda and b["durum"] == "denetlenmedi" else "calisiyor")
        return {"durum": durum, "nedenler": sorun + dikkat or (["Bot henüz denetlenmedi."] if durum == "denetlenmedi" else [])}

    def _firma(f: dict) -> dict:
        v, t = m.firma_ozeti(f), _teknik(f)
        return {**v, "teknik": t, "sistem": _saglik(f, t, bool(v.get("hata")))}

    def _duzeltmeler() -> list[dict]:
        return m.teknisyen.ozet()["duzeltilen"]

    @y.get("/yonetim/genel")
    def genel(kul: dict = Depends(m.yetki)):
        firmalar = m.kok_depo.firmalar()
        ozet = [_firma(f) for f in firmalar]
        # tek firma bile okunamazsa toplam kesinmiş gibi gösterilmez
        siparis = [v.get("bugun_siparis") if not v.get("hata") else None for v in ozet]
        destek = [_oku(_acik_destek, m.kok_depo.firma(f["id"])) for f in firmalar]
        hatalar = [_oku(m.kok_depo.hata_sayisi, _dun(), HATA_SAYILMAYAN)] + [v["teknik"]["hata"] for v in ozet]
        bot = [v["baglanti"]["durum"] for f, v in zip(firmalar, ozet) if f["durum"] == "aktif"]

        def topla(liste):
            return None if None in liste else sum(liste)
        return {
            "simdi": m.simdi().isoformat(timespec="seconds"),
            "hesap": {"eposta": kul["eposta"], "ad": kul["ad"] or "", "son_giris": kul["son_giris"], "iki_asama_zorunlu": bool(m.ayar.IKI_ASAMA),
                      "iki_asama_kurulu": bool(kul["iki_asama_acik"]), "eposta_hazir": bool(m.postane.hazir),
                      "manager_bagli": len(m.ayar.BOT_YONETICISI_ANAHTARI) >= 32},
            "toplam_firma": len(firmalar), "aktif_firma": sum(1 for f in firmalar if f["durum"] == "aktif"),
            "bagli_bot": sum(1 for v in ozet if v["telegram"]["bagli"]),
            "sorunlu_bot": bot.count("sorunlu"), "denetlenmemis_bot": bot.count("denetlenmedi"), "ulasilamayan_bot": bot.count("ulasilamadi"),
            "saglikli_bot": bot.count("calisiyor"),
            "acik_destek": topla(destek), "hata_24s": topla(hatalar), "bugun_siparis": topla(siparis),
            "okunamayan": [v["ad"] for v, n in zip(ozet, siparis) if n is None],
            "son_tur": (m.teknisyen.son_tur or {}).get("tarih"), "son_basarili_tur": m.teknisyen.son_basarili_tur,
            "firmalar": [{"id": f["id"], "ad": f["ad"]} for f in firmalar],
            "ilgilenilecek": [{"id": v["id"], "ad": v["ad"], "sistem": v["sistem"]} for v in ozet
                              if v["sistem"]["durum"] in ("sorun", "dikkat", "dogrulanamadi")],
        }

    @y.get("/yonetim/firma-listesi")
    def firma_listesi(kul: dict = Depends(m.yetki)):
        """Firmalar ve Kullanıcılar ekranlarının listesi: eski /yonetim/firmalar alanları + sistem durumu."""
        return {"firmalar": [_firma(f) for f in m.kok_depo.firmalar()], "roller": _roller(),
                "bolumler": {b: ad for b, (ad, _) in yetki.BOLUMLER.items()}, "eposta_hazir": bool(m.postane.hazir)}

    def _roller() -> list[dict]:
        return [{"rol": r, "ad": a, "aciklama": yetki.ROL_ACIKLAMALARI[r]} for r, a in yetki.ROLLER.items()]

    def _hatalar(d, ad: str, fid: str | None, limit: int) -> list[dict]:
        return [{"id": r["id"], "firma": ad, "firma_id": fid, "tarih": r["tarih"], "adim": r["adim"], "hata": maskele(r["hata"])[:1500]}
                for r in d.hata_kayitlari(_dun(), HATA_SAYILMAYAN, limit)]

    def _gitmeyenler(d, ad: str, fid: str) -> list[dict]:
        return [{"firma": ad, "firma_id": fid, "tarih": r["tarih"], "alici": maskele(r["alici"]), "tur": MESAJ_TURLERI.get(r["tur"], "Mesaj"),
                 "sebep": sade_hata(r["hata"]) or "Sebep kayıtlı değil"} for r in d.taslaklar_sonra("hata", _dun())]

    @y.get("/yonetim/firmalar/{firma_id}/detay")
    def firma_detay(firma_id: str, kul: dict = Depends(m.yetki)):
        f = m.firma_bul(firma_id)
        d = m.kok_depo.firma(f["id"])
        bulgular = _oku(lambda: [{"tur": r["tur"], "aciklama": maskele(r["sade_aciklama"]), "sayi": r["sayi"], "son": r["son_gorulme"]}
                                 for r in d.bulgular(durum="acik", limit=30)])
        return {**_firma(f), "bulgular": bulgular, "hatalar": _oku(_hatalar, d, f["ad"], f["id"], 20),
                "gitmeyenler": _oku(lambda: _gitmeyenler(d, f["ad"], f["id"])[-20:][::-1]), "roller": _roller(),
                "bolumler": {b: ad for b, (ad, _) in yetki.BOLUMLER.items()}}

    @y.post("/yonetim/firmalar/{firma_id}/baglanti-kontrol")
    def baglanti_kontrol(firma_id: str, kul: dict = Depends(m.yetki)):
        """Botun durumunu Telegram'dan okur. Kimseye mesaj gitmez, botun ayarı değişmez."""
        f = m.firma_bul(firma_id)
        if not (f.get("telegram_bot_adi") and f.get("telegram_bot_gizli")):
            return JSONResponse({"hata": "Bu firmaya bağlı bir Telegram botu yok."}, status_code=409)
        d = hata = None
        try:
            anahtar = m.kasa.coz(f["telegram_bot_gizli"])["t"]
            m.telegram.bot_bilgisi(anahtar)
            d = m.telegram.webhook_durumu(anahtar)
        except Exception as e:
            hata = e
        an = m.teknisyen._simdi()
        durum, aciklama = baglanti_sonucu(d, m.webhook_adresi(f), an, hata)
        v = m.teknisyen.baglanti_yaz(f, durum, aciklama, an=an)
        # hata alanı boş kalır: elle kontrol teknisyene yeni bulgu açtırmaz
        m.kok_depo.log("baglanti_kontrol", {"firma": f["id"], "yonetici": kul["eposta"]}, durum)
        return {"baglanti": v}

    @y.post("/yonetim/kullanicilar/{kullanici_id}")
    async def kullanici_duzenle(kullanici_id: int, request: Request, kul: dict = Depends(m.yetki)):
        """Ad ve rol. Açık son firma yöneticisinin rolü alınamaz; Orkeflow yöneticisi rolü verilemez."""
        k = m.kok_depo.kullanici_al(kullanici_id)
        if not k or k["rol"] not in yetki.ROLLER:
            raise HTTPException(404, "Kullanıcı bulunamadı.")
        g = await _govde(request)
        try:
            rol, izinler = rol_dogrula({"rol": k["rol"], "bolumler": yetki.bolumleri_oku(k.get("izinler")), **g})
            ad = " ".join(str(g.get("ad", k["ad"]) or "").split())[:80]
            if len(ad) < 2:
                raise DogrulamaHatasi({"ad": "Kullanıcının adını yazın."})
        except DogrulamaHatasi as e:
            return JSONResponse({"hatalar": e.hatalar}, status_code=422)
        if not m.kok_depo.personel_guncelle(k["id"], k["firma_id"], ad, rol, izinler, bool(k["aktif"])):
            return JSONResponse({"hata": "Firmada en az bir açık firma yöneticisi kalmalı."}, status_code=409)
        m.kok_depo.log("kullanici_duzenle", {"firma": k["firma_id"], "kullanici": k["id"], "yonetici": kul["eposta"]}, {"rol": rol, "eski": k["rol"]})
        return {"id": k["id"], "ad": ad, "rol": rol, "rol_adi": yetki.rol_adi(rol)}

    @y.get("/yonetim/saglik")
    def saglik(kul: dict = Depends(m.yetki)):
        bas = time.perf_counter()
        try:
            m.kok_depo.saglik()
            vt = {"durum": "calisiyor", "sure_ms": round((time.perf_counter() - bas) * 1000, 1)}
        except Exception:
            vt = {"durum": "ulasilamadi", "sure_ms": None}
        an = m.simdi().isoformat(timespec="seconds")
        botlar, hatalar, gitmeyen, takilan, okunamayan = [], [], [], [], []
        toplam = _oku(m.kok_depo.hata_sayisi, _dun(), HATA_SAYILMAYAN)
        sistem = _oku(_hatalar, m.kok_depo, "Sistem", None, 50)
        if toplam is None or sistem is None:
            okunamayan.append("Sistem")
        hatalar += sistem or []
        for f in m.kok_depo.firmalar():
            b = m.teknisyen.baglanti(f)
            if b["durum"] != "bagli_degil":
                botlar.append({"firma_id": f["id"], "firma": f["ad"], "bot": f["telegram_bot_adi"], "firma_durum": f["durum"], **b})
            d = m.kok_depo.firma(f["id"])
            n, h, g, t = (_oku(d.hata_sayisi, _dun(), HATA_SAYILMAYAN), _oku(_hatalar, d, f["ad"], f["id"], 50),
                          _oku(_gitmeyenler, d, f["ad"], f["id"]), _oku(d.takilan_sayilari))
            if None in (n, h, g, t):
                okunamayan.append(f["ad"])
            toplam = None if toplam is None or n is None else toplam + n
            hatalar += h or []
            gitmeyen += g or []
            if t:
                takilan.append({"firma_id": f["id"], "firma": f["ad"], "bekliyor": t.get("bekliyor", 0) + t.get("isleniyor", 0),
                                "yeniden_islendi": t.get("yeniden_islendi", 0), "atlandi": t.get("atlandi", 0)})
        son = m.teknisyen.son_tur
        return {"veritabani": {**vt, "zaman": an}, "botlar": botlar, "okunamayan": okunamayan,
                "teknisyen": {"son_tur": (son or {}).get("tarih"), "yarim": bool((son or {}).get("yarim")), "son_basarili": m.teknisyen.son_basarili_tur},
                "hata_sayisi": toplam, "hatalar": sorted(hatalar, key=lambda x: x["tarih"], reverse=True)[:50],
                "gitmeyen_sayisi": len(gitmeyen), "gitmeyenler": sorted(gitmeyen, key=lambda x: x["tarih"], reverse=True)[:50],
                "takilan": takilan, "duzeltmeler": _oku(_duzeltmeler)}

    @y.get("/yonetim/islemler")
    def islemler(firma: str = "", tur: str = "", sayfa: int = 1, kul: dict = Depends(m.yetki)):
        """Kim, ne zaman, hangi firmada, ne yaptı. Kaynaklar: sistem logu, firmanın destek kayıtları, firma paneli denetimi."""
        firmalar = {f["id"]: f["ad"] for f in m.kok_depo.firmalar()}
        if firma and not re.fullmatch(r"[a-z0-9-]{2,40}", firma):
            raise HTTPException(404, "Firma bulunamadı.")
        if tur and tur not in TURLER:
            raise HTTPException(422, "Geçersiz kayıt türü.")
        sayfa = max(1, min(sayfa, EN_COK_SAYFA))
        sinir, toplam, satirlar = sayfa * BOYUT, 0, []
        sistem = tuple(a for t, (_, adimlar) in TURLER.items() if t != "destek" and tur in ("", t) for a in adimlar)
        if sistem:
            n, l = m.kok_depo.islem_kayitlari(sistem, sinir, firma or None)
            toplam += n
            satirlar += [(None, r) for r in l]
        secili = [firma] if firma in firmalar else [] if firma else list(firmalar)
        for fid in secili:
            d = m.kok_depo.firma(fid)
            if tur in ("", "destek"):
                n, l = d.islem_kayitlari(TURLER["destek"][1], sinir)
                toplam += n
                satirlar += [(fid, r) for r in l]
            if tur in ("", "panel"):
                n, l = d.son_denetim(sinir)
                toplam += n
                satirlar += [(fid, r) for r in l]
        satirlar.sort(key=lambda x: (x[1]["tarih"], x[1]["id"]), reverse=True)
        adlar: dict[int, str] = {}

        def _kisi_adi(kid) -> str:
            if kid not in adlar:
                k = m.kok_depo.kullanici_al(int(kid)) if str(kid).isdigit() else None
                adlar[kid] = k["eposta"] if k else "silinmiş kullanıcı"
            return adlar[kid]

        def _satir(fid, r):
            if "islem" in r:   # firma panelindeki işlem
                return {"tarih": r["tarih"], "islem": ADLAR.get(r["islem"], r["islem"].replace("_", " ").capitalize()), "firma_id": fid,
                        "firma": firmalar[fid], "kim": KISILER.get(r["kisi"], r["kisi"]), "ayrinti": maskele(r["nesne"]) if r["nesne"] else "",
                        "tur": "panel", "basarisiz": False}
            g = _coz(r["girdi"])
            f_id = fid or g.get("firma")
            kim = g.get("yonetici") or g.get("kim") or g.get("eposta")
            hedef = _kisi_adi(g["kullanici"]) if g.get("kullanici") and g.get("yonetici") else ""
            return {"tarih": r["tarih"], "islem": ADLAR.get(r["adim"], r["adim"]), "firma_id": f_id if f_id in firmalar else None,
                    "firma": firmalar.get(f_id) or (g.get("ad") or f_id or ""), "kim": KISILER.get(kim, kim) if kim else "Kayıtta yok",
                    "ayrinti": " · ".join(x for x in (hedef, _sonuc(r)) if x),
                    "tur": next(t for t, (_, a) in TURLER.items() if r["adim"] in a),
                    "basarisiz": bool(r["hata"]) or r["cikti"] in ("basarisiz", "engellendi")}
        return {"islemler": [_satir(*x) for x in satirlar[sinir - BOYUT:sinir]], "adet": min(toplam, EN_COK_SAYFA * BOYUT), "toplam": toplam,
                "sayfa": sayfa, "boyut": BOYUT, "turler": {t: ad for t, (ad, _) in TURLER.items()}}

    return y
