"""Panel v2'nin yeni adresleri: Genel Bakış, sipariş detayı, onay, bayi/ürün detayı, raporlar, Mesaj Merkezi, Telegram ekranı,
personel. main.py bağımlılıkları verir; testler main'i yeniden yüklediği için yönlendirici her seferinde yeniden kurulur.
Buradaki hiçbir GET adresi mesaj ya da e-posta göndermez.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable

import segno
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from starlette.staticfiles import StaticFiles

from . import pdf, raporlar, sorgular, telegram, yetki, yonetim
from .katalog import telefon_normalize
from .mesajlasma import TOPTANCIYA, sade_hata
from .siparis_servisi import TALEP_ADLARI, TALEP_DURUMLARI, SiparisServisi, fark_metni, olagan_uyarisi
from .yonetim import DogrulamaHatasi

VARLIK = Path(__file__).parent / "varlik"
MESAJ_TURLERI = {"bayi_cevap": "Bayiye cevap", "yeni_siparis": "Yeni sipariş haberi", "icmal": "Gün sonu raporu", "personel_karari": "Onay ya da ret haberi",
                 "hata_cevabi": "Destek cevabı", "hata_bildirimi": "Sistem bildirimi", "abonelik_hatirlatma": "Abonelik hatırlatması", "onay": "Sipariş onayı",
                 "destek": "Bayi görüşme isteği", "siparis_haberi": "Sipariş durumu haberi", "siparis_olayi": "Bayi işlemi haberi"}
KANAL_ADI = {"telegram": "Telegram", "eposta": "E-posta", "ikisi": "Telegram ve e-posta"}
ISLEMLER = {"siparis_durum": "Durum değişti", "siparis_duzelt": "Miktarlar düzeltildi", "siparis_notu": "Personel notu yazıldı", "siparis_talebi": "Bayi talebi"}
STOK_SEBEPLERI = {"siparis": "Sipariş", "iptal": "Sipariş iptali", "duzeltme": "Sipariş düzeltmesi", "elle": "Elle düzenleme", "excel": "Excel yükleme"}


@dataclass(frozen=True)
class Baglanti:
    izin: Callable
    ayar: object
    cok: bool
    kok_depo: object
    kasa: object
    postane: object
    er_firmasi: Callable
    telegram_durumu: Callable
    whatsapp_durumu: Callable
    firma_bilgisi: Callable
    firma_dogrula: Callable
    gecici_sifre_ver: Callable
    yeni_kullanici_dogrula: Callable
    siparis_filtresi: Callable


def gun_oku(gun, an: datetime) -> str:
    """Boşsa bugün; geçersiz ya da ileri tarihte DogrulamaHatasi."""
    if not gun:
        return an.strftime("%Y-%m-%d")
    try:
        g = date.fromisoformat(str(gun)[:10])
    except ValueError:
        raise DogrulamaHatasi({"gun": "Geçerli bir tarih seçin."}) from None
    if g > an.date():
        raise DogrulamaHatasi({"gun": "İleri bir tarihin raporu olmaz."})
    return g.isoformat()


def _dosya(veri: bytes, ad: str, tur: str, goster: bool = False) -> Response:
    return Response(veri, media_type=tur, headers={"Content-Disposition": f'{"inline" if goster else "attachment"}; filename="{ad}"',
                                                   "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


PDF, XLSX = "application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class _Varliklar(StaticFiles):
    """/varlik/v-<sürüm>/panel/x.js: sürüm yolun içindedir, dosyaların birbirini çağırdığı adresler de onu taşır.
    Güncel sürümle istenen dosya uzun süre saklanır, başka sürümle istenen saklanmaz."""
    surum = ""

    async def get_response(self, path, scope):
        bas, _, kalan = path.replace("\\", "/").partition("/")
        if bas.startswith("v-"):
            path = kalan
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "public, max-age=31536000, immutable" if bas == self.surum else "no-cache"
        return r


def varlik_surumu() -> str:
    h = hashlib.sha256()
    for p in sorted(VARLIK.rglob("*")):
        if p.is_file():
            h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()[:10]


def varliklari_bagla(app) -> None:
    v = _Varliklar(directory=VARLIK)
    v.surum = "v-" + varlik_surumu()
    app.mount("/varlik", v, name="varlik")


def yonlendirici(m: Baglanti) -> APIRouter:
    y, izin = APIRouter(), m.izin

    def _donem(er, donem: str, bas: str, bit: str) -> raporlar.Donem:
        try:
            return raporlar.donem_hesapla(donem, er.asistan._simdi(), bas, bit)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    def _siparis(er, no: str) -> dict:
        s = er.depo.siparis_al(no)
        if not s:
            raise HTTPException(404, "Sipariş bulunamadı.")
        return s

    # ------------------------------------------------------------ genel bakış
    @y.get("/panel/genel")
    def genel(donem: str = "bugun", bas: str = "", bit: str = "", er=Depends(izin("genel"))):
        d = _donem(er, donem, bas, bit)
        r, an = raporlar.Raporlar(er.depo), er.asistan._simdi()
        v = {"donem": {"ad": d.ad, "bas": d.bas, "bit": d.bit, "onceki_bas": d.onceki_bas, "onceki_bit": d.onceki_bit, "kesik": bool(d.onceki_an)},
             "zaman": an.isoformat(timespec="seconds")}
        if "siparis.gor" in er.izinler:
            simdi, once = r.toplam(d.bas, d.bit), r.toplam(d.onceki_bas, d.onceki_bit, d.onceki_an)
            v |= {"toplam": simdi, "onceki": once if once["adet"] or once["iptal_adet"] else None, "onay": r.onay_bekleyen(), "surecler": r.surecler(),
                  "seri": r.gunluk_seri(d), "durumlar": r.durum_dagilimi(d), "bayiler": r.bayiler(d, 10), "urunler": r.urunler(d, 10),
                  "karsilanamayan": r.karsilanamayan_sayisi(d.bas, d.bit),
                  "karsilanamayan_onceki": r.karsilanamayan_sayisi(d.onceki_bas, d.onceki_bit, d.onceki_an),
                  "son_siparisler": sorgular.siparis_listesi(er.depo, {}, 1, 6)["siparisler"],
                  "acil": sorgular.siparis_listesi(er.depo, {"kontrol": True}, 1, 6, "tarih", True)["siparisler"]}
        if "urun.gor" in er.izinler:
            v["stok_sayim"] = sorgular.urun_sayimlari(er.depo)
            kritik = sorgular.urun_listesi(er.depo, {"durum": "tukenen"}, 1, 6, "ad")["urunler"]
            v["kritik"] = (kritik + sorgular.urun_listesi(er.depo, {"durum": "kritik"}, 1, 6, "stok")["urunler"])[:6]
        return v

    # ------------------------------------------------------------ sipariş
    @y.get("/panel/siparisler.pdf")
    def siparisler_pdf(request: Request, er=Depends(izin("siparis.gor"))):
        f = m.siparis_filtresi(request)
        kosul, p = sorgular.siparis_kosulu(er.depo._f(), f)
        rows = [sorgular.siparis_satiri(r) for r in er.depo._calistir(
            f"SELECT s.* FROM siparisler s WHERE {kosul} ORDER BY s.tarih DESC LIMIT ?", tuple(p) + (pdf.SATIR_SINIRI + 1,), getir="hepsi")]
        t = sorgular.siparis_listesi(er.depo, f, 1, 1)
        aralik = " - ".join(pdf.tarih(x) for x in (f["bas"], f["bit"]) if x) or "Bütün tarihler"
        r = {"baslik": "Sipariş listesi", "aralik": aralik,
             "sutunlar": [{"ad": a, "tur": tur} for a, tur in (("Sipariş no", "metin"), ("Tarih", "tarih"), ("Bayi", "metin"), ("Kalem", "adet"),
                                                              ("Toplam", "para"), ("Durum", "metin"))],
             "satirlar": [[s["siparis_no"], s["tarih"], s["bayi_adi"], s["kalem_sayisi"], s["toplam"], yonetim.durum_adi(s["durum"])] for s in rows],
             "ozet": [{"ad": "Kayıt", "deger": t["adet"], "tur": "adet"}, {"ad": "İptaller hariç tutar", "deger": t["tutar"], "tur": "para"},
                      {"ad": "İptal", "deger": t["iptal_adet"], "tur": "adet"}], "notlar": []}
        an = er.asistan._simdi()
        return _dosya(pdf.rapor_pdf(r, er.katalog.ayar_degeri("firma_adi", ""), an), f"siparisler_{an:%Y-%m-%d}.pdf", PDF)

    @y.get("/panel/siparis/{siparis_no}.pdf")
    def siparis_pdf(siparis_no: str, er=Depends(izin("siparis.gor"))):
        s = _siparis(er, siparis_no)
        return _dosya(pdf.siparis_pdf(s, er.katalog.ayar_degeri("firma_adi", ""), yonetim.durum_adi(s["durum"]), er.asistan._simdi()),
                      re.sub(r"[^A-Za-z0-9_-]", "_", s["siparis_no"]) + ".pdf", PDF)

    @y.get("/panel/siparis/{siparis_no}")
    def siparis_detay(siparis_no: str, er=Depends(izin("siparis.gor"))):
        ham = _siparis(er, siparis_no)
        gecmis = [{"tarih": g["tarih"], "kisi": g["kisi"], "rol": "Telegram" if g["rol"] == "telegram" else yetki.rol_adi(g["rol"]),
                   "islem": ISLEMLER.get(g["islem"], g["islem"]), "tur": g["islem"], "eski": g["ayrinti"].get("eski"), "yeni": g["ayrinti"].get("yeni"),
                   "sebep": g["ayrinti"].get("sebep", ""), "degisen": g["ayrinti"].get("degisen", []), "not": g["ayrinti"].get("not", ""), "talep": TALEP_ADLARI.get(g["ayrinti"].get("talep"), ""),
                   "talep_durumu": TALEP_DURUMLARI.get(g["ayrinti"].get("yeni"), "")}
                  for g in er.depo.denetim_kayitlari("siparis", siparis_no)]
        s = sorgular.siparis_satiri(ham)
        bayi = sorgular.bayi_listesi(er.depo, {"bayi_id": s["bayi_id"]}, er.asistan._simdi().strftime("%Y-%m-01"), 1, 1)["bayiler"]
        s["bayi"] = {a: bayi[0][a] for a in ("bayi_adi", "yetkili", "telefon", "iskonto_orani", "aktif", "telegram", "ay_adet", "ay_tutar")
                     if "bayi.gor" in er.izinler or a not in ("iskonto_orani", "ay_adet", "ay_tutar")} if bayi else None
        talepler = [{"id": t["id"], "tur": t["tur"], "ad": TALEP_ADLARI[t["tur"]], "durum": t["durum"], "durum_adi": TALEP_DURUMLARI[t["durum"]],
                     "fark": fark_metni(t["eski_kalemler"] or [], t["yeni_kalemler"] or []) + olagan_uyarisi(t["yeni_kalemler"] or []) if t["tur"] == "duzenleme" else "", "sorun": t["sorun_turu"] or "",
                     "aciklama": t["aciklama"] or "", "cevap": t["cevap"] or "", "foto": bool(t["foto"]), "tarih": t["olusturma"], "karar_veren": t["karar_veren"] or ""}
                    for t in er.depo.talepler(siparis_no)]
        return {**s, "talepler": talepler, "gecmis": gecmis, "mesajlar": sorgular.bayinin_yazdiklari(er.depo, ham)}

    @y.post("/panel/siparis/{siparis_no}/not")
    async def siparis_notu(siparis_no: str, request: Request, er=Depends(izin("siparis.ilerlet"))):
        metin = str((await _govde(request)).get("not") or "").strip()
        if len(metin) > 500:
            return JSONResponse({"hatalar": {"not": "Not en fazla 500 karakter olabilir."}}, status_code=422)
        if not er.depo.siparis_notu_yaz(siparis_no, metin, er.kisi):
            raise HTTPException(404, "Sipariş bulunamadı.")
        return {"siparis_no": siparis_no, "personel_notu": metin or None}

    @y.post("/panel/talep/{talep_id}")
    async def talep_islemi(talep_id: int, request: Request, er=Depends(izin("siparis.karar"))):
        """Bayinin düzenleme / iptal talebine karar (onay, ret) ya da teslimat sorununu ilerletme (incele, cevap, coz).
        Telegram'daki düğmelerle aynı servis çalışır."""
        g = await _govde(request)
        islem, metin, servis = str(g.get("islem") or ""), " ".join(str(g.get("metin") or "").split())[:1000], SiparisServisi(er)
        if islem in ("onay", "ret"):
            r = await run_in_threadpool(servis.talep_karari, talep_id, islem == "onay", er.kisi, metin[:300])
        else:
            r = await run_in_threadpool(servis.sorun_islem, talep_id, islem, er.kisi, metin)
        return {"id": talep_id, "durum": r["talep"]["durum"], "gonderim": r["gonderim"]}

    @y.get("/panel/talep/{talep_id}/foto")
    def talep_fotografi(talep_id: int, er=Depends(izin("siparis.gor"))):
        """Bayinin sorun bildirirken gönderdiği fotoğraf. Dosya bizde saklanmaz, firmanın botundan okunur."""
        t = er.depo.talep_al(talep_id)
        g = er.postaci.gonderici
        if not t or not t["foto"] or not isinstance(g, telegram.TelegramGonderici):
            raise HTTPException(404, "Fotoğraf bulunamadı.")
        try:
            veri = telegram.foto_indir(g.anahtar, t["foto"])
        except Exception:
            raise HTTPException(502, "Fotoğraf şu an alınamadı.") from None
        return Response(veri, media_type="image/png" if veri.startswith(b"\x89PNG") else "image/jpeg",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @y.get("/panel/onay")
    def onay_merkezi(sayfa: int = 1, boyut: int = sorgular.SAYFA_BOYU, ara: str = "", er=Depends(izin("siparis.karar"))):
        """Yalnız personel kararı bekleyenler, en eskisi üstte. Tarih sınırı yoktur."""
        v = sorgular.siparis_listesi(er.depo, {"kontrol": True, "ara": ara}, sayfa, boyut, "tarih", True)
        return {**v, "zaman": er.asistan._simdi().strftime("%Y-%m-%d %H:%M")}

    # ------------------------------------------------------------ ürün ve bayi detayı
    @y.get("/panel/urun")
    def urun_detay(kod: str, er=Depends(izin("urun.gor"))):
        u = er.depo.urun_al(kod)
        if not u:
            raise HTTPException(404, "Ürün bulunamadı.")
        u.pop("firma_id", None)
        alt = er.depo.urun_al(u["alternatif_kod"]) if u["alternatif_kod"] else None
        return {**u, "alternatif_adi": alt["ad"] if alt else "",
                "hareketler": [{**h, "sebep": STOK_SEBEPLERI.get(h["sebep"], h["sebep"])} for h in er.depo.stok_hareketleri(kod)]}

    @y.get("/panel/bayi/{bayi_id}")
    def bayi_detay(bayi_id: str, er=Depends(izin("bayi.gor"))):
        an = er.asistan._simdi()
        liste = sorgular.bayi_listesi(er.depo, {"bayi_id": bayi_id}, an.strftime("%Y-%m-01"), 1, 1)["bayiler"]
        if not liste:
            raise HTTPException(404, "Bayi bulunamadı.")
        v = {"bayi": liste[0] if "siparis.gor" in er.izinler else sorgular.siparissiz(liste[0])}
        if "siparis.gor" in er.izinler:
            r, ek = raporlar.Raporlar(er.depo), {"bayi_id": bayi_id}
            d = raporlar.Donem("ozel", "2000-01-01", an.strftime("%Y-%m-%d"), "", "", None)
            v |= {"toplam": r.toplam(d.bas, d.bit, ek=ek), "urunler": r.urunler(d, 5, ek),
                  "siparisler": sorgular.siparis_listesi(er.depo, ek, 1, 10)["siparisler"]}
        return v

    # ------------------------------------------------------------ raporlar
    RAPOR_IZNI = izin("rapor.siparis", "rapor.stok", "rapor.personel")

    def _rapor(er, ad: str, donem: str, bas: str, bit: str, bayi: str) -> dict:
        if ad not in raporlar.RAPORLAR:
            raise HTTPException(404, "Böyle bir rapor yok.")
        if not er.izinler & set(raporlar.RAPORLAR[ad][2]):
            raise HTTPException(403, "Bu raporu görme yetkiniz yok.")
        if ad == "icmal":   # tek günlük rapor
            try:
                bas = bit = gun_oku(bas if donem == "ozel" else "", er.asistan._simdi())
            except DogrulamaHatasi as e:
                raise HTTPException(422, next(iter(e.hatalar.values()))) from None
            donem = "ozel"
        return raporlar.rapor_hazirla(er.depo, ad, _donem(er, donem, bas, bit), " ".join(bayi.split())[:80] if raporlar.RAPORLAR[ad][3] else "")

    @y.get("/panel/raporlar")
    def rapor_listesi(er=Depends(RAPOR_IZNI)):
        return {"raporlar": [{"ad": a, "baslik": b, "aciklama": c, "bayi_filtresi": f} for a, (b, c, i, f) in raporlar.RAPORLAR.items() if er.izinler & set(i)],
                "donemler": raporlar.DONEMLER}

    @y.get("/panel/rapor/{ad}.xlsx")
    def rapor_excel(ad: str, donem: str = "bugun", bas: str = "", bit: str = "", bayi: str = "", er=Depends(RAPOR_IZNI)):
        r = _rapor(er, ad, donem, bas, bit, bayi)
        satirlar = [[pdf.tarih(x) if s["tur"] == "tarih" else x for x, s in zip(satir, r["sutunlar"])] for satir in r["satirlar"]]
        return _dosya(yonetim._excel(r["baslik"][:31], [(s["ad"], s["ad"] + (" (TL)" if s["tur"] == "para" else "")) for s in r["sutunlar"]], satirlar,
                                     {i: 30 for i, s in enumerate(r["sutunlar"], 1) if s["tur"] == "metin"}), yonetim.dosya_adi(f"rapor_{ad}"), XLSX)

    @y.get("/panel/rapor/{ad}.pdf")
    def rapor_pdf(ad: str, donem: str = "bugun", bas: str = "", bit: str = "", bayi: str = "", er=Depends(RAPOR_IZNI)):
        an = er.asistan._simdi()
        return _dosya(pdf.rapor_pdf(_rapor(er, ad, donem, bas, bit, bayi), er.katalog.ayar_degeri("firma_adi", ""), an), f"rapor_{ad}_{an:%Y-%m-%d}.pdf", PDF)

    @y.get("/panel/rapor/{ad}")
    def rapor(ad: str, donem: str = "bugun", bas: str = "", bit: str = "", bayi: str = "", er=Depends(RAPOR_IZNI)):
        return _rapor(er, ad, donem, bas, bit, bayi)

    @y.get("/panel/icmal/onizleme")
    def icmal_onizleme(gun: str = "", er=Depends(izin("rapor.siparis"))):
        """Gönderilecek metnin aynısı. Hiçbir mesaj, e-posta ya da kayıt oluşturmaz."""
        try:
            g = gun_oku(gun, er.asistan._simdi())
        except DogrulamaHatasi as e:
            return JSONResponse({"hatalar": e.hatalar}, status_code=422)
        r, a = er.asistan.icmal_hazirla(g), m.firma_bilgisi(er)
        telefon = a["toptanci_telefon"]
        alicilar = ([{"kanal": "E-posta", "alici": a["rapor_eposta"]}] if a["rapor_kanali"] in ("eposta", "ikisi") and a["rapor_eposta"] else [])
        if a["rapor_kanali"] != "eposta":
            kanal = "Telegram" if m.cok and (m.er_firmasi(er).get("kanal") or "telegram") == "telegram" else "WhatsApp"
            alicilar.append({"kanal": kanal, "alici": "0" + telefon[2:] if telefon else "Rapor numarası yazılmamış"})
        return {"gun": g, "metin": r["metin"], "siparis_sayisi": r["siparis_sayisi"], "kanal": KANAL_ADI.get(a["rapor_kanali"], "Telegram"),
                "alicilar": alicilar, "saat": a["icmal_saati"] or "18:30", "son_gonderim": _son_icmal(er, g),
                "gonderilebilir": bool(a["rapor_eposta"] if a["rapor_kanali"] == "eposta" else telefon), "gonderebilir": "icmal.gonder" in er.izinler}

    def _son_icmal(er, gun: str) -> str | None:
        r = er.depo._calistir("SELECT tarih FROM islem_log WHERE firma_id = ? AND adim = 'icmal' AND girdi = ? AND hata IS NULL AND cikti NOT LIKE '%atlandi%' "
                              "ORDER BY id DESC LIMIT 1", (er.depo._f(), gun), getir="bir")
        return r["tarih"] if r else None

    # ------------------------------------------------------------ mesaj merkezi
    @y.get("/panel/mesaj-merkezi")
    def mesaj_merkezi(sekme: str = "bekleyen", sayfa: int = 1, boyut: int = sorgular.SAYFA_BOYU, er=Depends(izin("mesaj"))):
        v = sorgular.mesaj_listesi(er.depo, sekme, sayfa, boyut)
        for x in v["mesajlar"]:
            x["tur_adi"] = MESAJ_TURLERI.get(x["tur"], "Mesaj")
            x["alici_adi"] = x.pop("bayi_adi") or ("Rapor kişisi" if x["tur"] in TOPTANCIYA else "Kayıtlı olmayan numara")
            x["alici"] = None if x["alici"] == "eksik" else x["alici"]
            x["hata"] = "Alıcı numarası eksik." if x["durum"] == "alici_eksik" else sade_hata(x["hata"]) if x["durum"] == "hata" else None
        return {**v, "sayimlar": sorgular.mesaj_sayimlari(er.depo), "mod": er.postaci.mod()}

    # ------------------------------------------------------------ telegram
    def _telegram(er) -> dict:
        if not m.cok:
            return {"kanal": "whatsapp", "telegram": {"bagli": False}, "whatsapp": None}
        f = m.er_firmasi(er)
        t, s = m.telegram_durumu(f), sorgular.bayi_sayimlari(er.depo)
        kontrol = json.loads(er.depo.ayarlar().get("telegram_kontrol") or "{}")
        firma = er.katalog.ayar_degeri("firma_adi", f.get("ad", ""))
        return {"kanal": f.get("kanal") or "telegram", "whatsapp": {a: v for a, v in m.whatsapp_durumu(f).items() if a != "waba"},
                "telegram": {**t, "bot_gorunen_ad": kontrol.get("ad"), "son_kontrol": kontrol.get("son_basarili"), "durum": kontrol.get("durum"),
                             "aktif_bayi": s["aktif"], "bagli_bayi": s["bagli"], "bagsiz_bayi": s["bagsiz"],
                             "yuzde": round(100 * s["bagli"] / s["aktif"]) if s["aktif"] else None,
                             "rapor_numarasi": bool(er.katalog.ayar_degeri("toptanci_telefon", "")),
                             "davet": (f"Merhaba, {firma} siparişlerini artık Telegram üzerinden alıyoruz.\n\n1. Bu bağlantıya dokunun: {t['link']}\n"
                                       "2. Açılan ekranda Başlat'a basın.\n3. Numaranızı paylaşın, siparişinizi yazmaya başlayın.") if t["link"] else None}}

    @y.get("/panel/telegram")
    def telegram_ekrani(er=Depends(izin("telegram"))):
        return _telegram(er)

    @y.post("/panel/telegram/kontrol")
    def telegram_kontrol(er=Depends(izin("telegram"))):
        """Bota "orada mısın" diye sorar (Telegram'dan yalnız bilgi okunur, kimseye mesaj gitmez)."""
        f = m.er_firmasi(er) if m.cok else {}
        if not (f.get("telegram_bot_adi") and f.get("telegram_bot_gizli")):
            return JSONResponse({"hata": "Bağlı bir Telegram botu yok."}, status_code=409)
        eski = json.loads(er.depo.ayarlar().get("telegram_kontrol") or "{}")
        try:
            b = telegram.bot_bilgisi(m.kasa.coz(f["telegram_bot_gizli"])["t"])
            yeni = {"durum": "calisiyor", "ad": b.get("first_name") or eski.get("ad"), "son_basarili": er.asistan._simdi().replace(tzinfo=None).isoformat(timespec="seconds")}
        except Exception as e:
            er.depo.log("telegram_kontrol", None, None, hata=f"{type(e).__name__}: {e}")
            yeni = {**eski, "durum": "ulasilamadi"}
        er.depo.ayar_kaydet({"telegram_kontrol": json.dumps(yeni, ensure_ascii=False)})
        return _telegram(er)

    @y.get("/panel/telegram/qr.png")
    def telegram_qr(er=Depends(izin("telegram"))):
        link = m.telegram_durumu(m.er_firmasi(er))["link"] if m.cok else None
        if not link:
            raise HTTPException(404, "Bağlı bir Telegram botu yok.")
        b = io.BytesIO()
        segno.make(link, error="m").save(b, kind="png", scale=16, border=4)
        return _dosya(b.getvalue(), "telegram_qr.png", "image/png", goster=True)

    # ------------------------------------------------------------ personel (firma yalnız kendi personelini görür)
    def _personel(er, k: dict) -> dict:
        return {"id": k["id"], "eposta": k["eposta"], "ad": k["ad"], "rol": k["rol"], "telefon": k.get("telefon") or "", "rol_adi": yetki.rol_adi(k["rol"]), "aktif": bool(k["aktif"]),
                "bolumler": yetki.bolumleri_oku(k.get("izinler")), "son_giris": k["son_giris"], "sifre_bekliyor": bool(k["sifre_degismeli"]),
                "kendisi": bool(er.kullanici and er.kullanici["id"] == k["id"])}

    def _rol_dogrula(g: dict) -> tuple[str, str | None]:
        """Yalnız yetki.ROLLER verilebilir: Orkeflow yöneticisi rolü buradan hiçbir şekilde oluşmaz."""
        rol = str(g.get("rol") or "")
        if rol not in yetki.ROLLER:
            raise DogrulamaHatasi({"rol": "Bir rol seçin."})
        if rol != "izleyici":
            return rol, None
        gelen = g.get("bolumler") if isinstance(g.get("bolumler"), list) else []
        bolumler = [b for b in yetki.BOLUMLER if b in gelen]
        if not bolumler:
            raise DogrulamaHatasi({"bolumler": "Görebileceği en az bir bölüm seçin."})
        return rol, json.dumps(bolumler)

    def _telefon_dogrula(er, g: dict, kullanici_id: int | None = None) -> str | None:
        """Personelin Telegram botunu kullanacağı numara; boş bırakılabilir. Aynı numara iki personele yazılamaz."""
        ham = str(g.get("telefon") or "").strip()
        if not ham:
            return None
        tel = telefon_normalize(ham)
        if not re.fullmatch(r"\d{10,15}", tel):
            raise DogrulamaHatasi({"telefon": "Telefonu 05XX XXX XX XX biçiminde yazın."})
        if any(k["telefon"] == tel and k["id"] != kullanici_id for k in m.kok_depo.kullanicilar(firma_id=er.depo.firma_id)):
            raise DogrulamaHatasi({"telefon": "Bu numara başka bir personelde kayıtlı."})
        return tel

    def _personel_al(er, kullanici_id: int) -> dict:
        k = m.kok_depo.kullanici_al(kullanici_id) if m.cok else None
        if not k or k["firma_id"] != er.depo.firma_id or k["rol"] not in yetki.ROLLER:
            raise HTTPException(404, "Personel bulunamadı.")
        return k

    @y.get("/panel/personel")
    def personel_listesi(er=Depends(izin("personel"))):
        liste = m.kok_depo.kullanicilar(firma_id=er.depo.firma_id) if m.cok else []
        return {"personel": [_personel(er, k) for k in liste if k["rol"] in yetki.ROLLER], "eklenebilir": m.cok,
                "roller": [{"rol": r, "ad": a, "aciklama": yetki.ROL_ACIKLAMALARI[r]} for r, a in yetki.ROLLER.items()],
                "bolumler": {b: ad for b, (ad, _) in yetki.BOLUMLER.items()}}

    PERSONEL_SINIRI = 50

    @y.post("/panel/personel")
    async def personel_ekle(request: Request, er=Depends(izin("personel"))):
        if not m.cok:
            raise HTTPException(404, "Bu kurulumda personel hesabı açılamaz.")
        g = await _govde(request)
        try:
            rol, izinler = _rol_dogrula(g)
            eposta, ad = m.yeni_kullanici_dogrula(g)
            if len(ad) < 2:
                raise DogrulamaHatasi({"ad": "Personelin adını yazın."})
            telefon = _telefon_dogrula(er, g)
        except DogrulamaHatasi as e:
            return JSONResponse({"hatalar": e.hatalar}, status_code=422)
        if len(m.kok_depo.kullanicilar(firma_id=er.depo.firma_id)) >= PERSONEL_SINIRI:
            return JSONResponse({"hata": f"En fazla {PERSONEL_SINIRI} personel eklenebilir."}, status_code=409)
        r = await run_in_threadpool(m.gecici_sifre_ver, None, m.er_firmasi(er), eposta, ad, True, rol, izinler)
        m.kok_depo.personel_telefonu_yaz(r["kullanici_id"], er.depo.firma_id, telefon)
        er.depo.denetim(er.kisi, "personel_ekle", "personel", r["kullanici_id"], {"eposta": eposta, "rol": rol, "bolumler": izinler, "telefon": telefon})
        return {**r, "personel": _personel(er, m.kok_depo.kullanici_al(r["kullanici_id"]))}

    @y.post("/panel/personel/{kullanici_id}")
    async def personel_duzenle(kullanici_id: int, request: Request, er=Depends(izin("personel"))):
        k, g = _personel_al(er, kullanici_id), await _govde(request)
        try:
            rol, izinler = _rol_dogrula({"rol": k["rol"], "bolumler": yetki.bolumleri_oku(k.get("izinler")), **g})
            ad = " ".join(str(g.get("ad", k["ad"]) or "").split())[:80]
            if len(ad) < 2:
                raise DogrulamaHatasi({"ad": "Personelin adını yazın."})
            telefon = _telefon_dogrula(er, g, k["id"]) if "telefon" in g else k.get("telefon")
        except DogrulamaHatasi as e:
            return JSONResponse({"hatalar": e.hatalar}, status_code=422)
        aktif = bool(g.get("aktif", k["aktif"]))
        if er.kullanici and er.kullanici["id"] == k["id"] and (rol != k["rol"] or not aktif):
            return JSONResponse({"hata": "Kendi rolünüzü değiştiremez, kendi hesabınızı kapatamazsınız."}, status_code=409)
        if not m.kok_depo.personel_guncelle(k["id"], er.depo.firma_id, ad, rol, izinler, aktif):
            return JSONResponse({"hata": "Firmada en az bir açık firma yöneticisi kalmalı."}, status_code=409)
        m.kok_depo.personel_telefonu_yaz(k["id"], er.depo.firma_id, telefon)
        er.depo.denetim(er.kisi, "personel_duzenle", "personel", k["id"], {"eposta": k["eposta"], "rol": rol, "bolumler": izinler, "aktif": aktif, "telefon": telefon})
        return {"personel": _personel(er, m.kok_depo.kullanici_al(k["id"]))}

    @y.post("/panel/personel/{kullanici_id}/sifre")
    def personel_sifre(kullanici_id: int, er=Depends(izin("personel"))):
        k = _personel_al(er, kullanici_id)
        if er.kullanici and er.kullanici["id"] == k["id"]:
            return JSONResponse({"hata": "Kendi şifrenizi Ayarlar, Hesap güvenliği bölümünden değiştirin."}, status_code=409)
        r = m.gecici_sifre_ver(k["id"], m.er_firmasi(er), k["eposta"], k["ad"], False)
        er.depo.denetim(er.kisi, "personel_sifre", "personel", k["id"], {"eposta": k["eposta"]})
        return r

    return y


async def _govde(request: Request) -> dict:
    try:
        v = await request.json()
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}
