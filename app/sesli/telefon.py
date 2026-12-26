"""Telefon uclari: Vapi ses asistaninin cagirdigi araclar ve cagri sonu kaydi. Adresler eski sunucudakiyle aynidir."""
import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, Field, ValidationError

from . import arama, denetci, eposta, ogrenme, siparis
from .db import baglanti, satirlar
from .metin import sade

log = logging.getLogger("tezgah")
yonlendirici = APIRouter()


def anahtar_ozeti(anahtar: str) -> str:
    return hashlib.sha256(anahtar.encode()).hexdigest()


def firma(kisa_ad: str, x_tezgah_anahtar: str = Header(default="")) -> dict:
    with baglanti() as c:
        r = satirlar(c, "select id, kisa_ad, ad, arac_anahtari_ozet from firmalar where kisa_ad=:k",
                     k=kisa_ad)
    if not r or not x_tezgah_anahtar or not hmac.compare_digest(r[0]["arac_anahtari_ozet"], anahtar_ozeti(x_tezgah_anahtar)):
        raise HTTPException(status_code=401, detail="yetkisiz")
    return r[0]


class BayiBul(BaseModel):
    telefon: str | None = None
    ad_veya_kod: str | None = None


class UrunAra(BaseModel):
    sorgu: str = Field(min_length=1, max_length=200)
    bayi_kodu: str | None = None          # biliniyorsa: bayinin aliskanliklari once gelir


class BilgiAra(BaseModel):
    soru: str = Field(min_length=1, max_length=300)


class GecenSiparis(BaseModel):
    bayi_kodu: str


class Kalem(BaseModel):
    urun_kodu: str
    miktar: int
    bayinin_soyledigi: str | None = Field(default=None, max_length=120)   # ogrenme icin: bayinin urune dedigi ad


class SiparisKaydet(BaseModel):
    bayi_kodu: str
    kalemler: list[Kalem] = Field(max_length=60)
    bayi_onay_sozu: str = Field(default="", max_length=200)   # bayinin ozete verdigi cevap, aynen
    notu: str | None = Field(default=None, max_length=500)
    cagri_id: str | None = None


_EVET = {"evet", "onayliyorum", "onayladim", "onay", "tamam", "tamamdir", "olur", "dogru", "aynen", "kaydet",
         "kaydedin", "uygun", "he", "hi hi", "tabii", "tabi", "elbette", "peki"}
_HAYIR = {"hayir", "bekle", "dur", "degil", "iptal", "vazgectim", "sonra", "dusuneyim", "degistir", "ekle"}


def onay_var_mi(soz: str) -> bool:
    """Bayinin cevabinda acik bir 'evet' olmali, 'hayir/bekle/degistir' olmamali. Sunucu tarafi son kilit."""
    s = sade(soz)
    kelimeler = set(s.split())
    return bool(kelimeler & _EVET or "hi hi" in s) and not (kelimeler & _HAYIR)


@yonlendirici.post("/f/{kisa_ad}/arac/bayi_bul")
def arac_bayi_bul(g: BayiBul, f: dict = Depends(firma)):
    with baglanti() as c:
        return arama.bayi_bul(c, f["id"], g.telefon, g.ad_veya_kod)


@yonlendirici.post("/f/{kisa_ad}/arac/urun_ara")
def arac_urun_ara(g: UrunAra, f: dict = Depends(firma)):
    with baglanti() as c:
        sonuc = arama.urun_ara(c, f["id"], g.sorgu, bayi_kodu=g.bayi_kodu)
    log.info("urun_ara firma=%s sorgu=%r eslesme=%s", f["kisa_ad"], g.sorgu, sonuc["eslesme"])
    return sonuc


@yonlendirici.post("/f/{kisa_ad}/arac/bilgi_ara")
def arac_bilgi_ara(g: BilgiAra, f: dict = Depends(firma)):
    with baglanti() as c:
        return arama.bilgi_ara(c, f["id"], g.soru)


@yonlendirici.post("/f/{kisa_ad}/arac/gecen_siparis")
def arac_gecen_siparis(g: GecenSiparis, f: dict = Depends(firma)):
    with baglanti() as c:
        return siparis.gecen_siparis(c, f["id"], g.bayi_kodu)


@yonlendirici.post("/f/{kisa_ad}/arac/siparis_kaydet")
def arac_siparis_kaydet(g: SiparisKaydet, arka: BackgroundTasks, f: dict = Depends(firma)):
    return _siparis_kaydet(g, arka, f)   # firma anahtari sahibi (guvenilir) dogrudan cagiriyor


def _siparis_kaydet(g: SiparisKaydet, arka: BackgroundTasks, f: dict, numara_dogrulandi: bool = True) -> dict:
    """numara_dogrulandi=False: arayan numara kayitli bir bayiye ait degil; siparis panelde firma dogrulamasina
    isaretli duser ve bayinin urun adlarini ogretmez (baskasi adina verilmis olabilir)."""
    if not onay_var_mi(g.bayi_onay_sozu):
        log.info("siparis_onaysiz firma=%s soz=%r", f["kisa_ad"], g.bayi_onay_sozu)
        return {"kaydedildi": False, "sorunlar": [{
            "sorun": "onay_yok",
            "aciklama": "Bayi ozete acik bir evet demedi. Kaydetme. Bayinin son sozu yeni bir urun ya da degisiklikse "
                        "onu isle, sonra ozeti yeniden oku ve acikca onaylayip onaylamadigini sor."}]}
    try:
        with baglanti() as c:
            s = siparis.kaydet(c, f["id"], g.bayi_kodu, [k.model_dump() for k in g.kalemler], g.notu, g.cagri_id,
                               numara_dogrulandi=numara_dogrulandi)
    except siparis.SiparisHatasi as e:
        log.info("siparis_reddedildi firma=%s sorunlar=%s", f["kisa_ad"], e.sorunlar)
        return {"kaydedildi": False, "sorunlar": e.sorunlar}
    # urun basina ilk soz (siparis.kaydet de onu saklar): iptalde geri alinan ile ogrenilen ayni olsun
    eslesme, gorulen = [], set()
    for k in g.kalemler:
        a = k.urun_kodu.strip().lower()
        if k.bayinin_soyledigi and k.bayinin_soyledigi.strip() and a not in gorulen:
            gorulen.add(a)
            eslesme.append((k.bayinin_soyledigi, k.urun_kodu))
    if eslesme and numara_dogrulandi:
        arka.add_task(siparisten_ogren, f, s["bayi"]["id"], eslesme)
    log.info("siparis_kaydedildi firma=%s no=%s numara_dogrulandi=%s", f["kisa_ad"], s["siparis_no"], numara_dogrulandi)
    sonuc = {"kaydedildi": True, "siparis_no": s["siparis_no"], "kalemler": s["kalemler"],
             "liste_toplami_tl": round(s["toplam"], 2)}
    if not numara_dogrulandi:
        sonuc["numara_dogrulanmadi"] = True   # ajan: "firma kayitli numaranizdan dogrulayacak" der
    return sonuc


def siparisten_ogren(f: dict, bayi_id: int, eslesme: list[tuple[str, str]]):
    """Arka planda: bayiye ozel adlari ogren, esik asildiysa panele ad onerisi dusur."""
    try:
        with baglanti() as c:
            kodlar = {r["kod"].lower(): r["id"] for r in satirlar(
                c, "select id, kod from urunler where firma_id=:f and lower(kod) = any(cast(:k as text[]))",
                f=f["id"], k=[k.lower() for _, k in eslesme])}
            ciftler = [(soz, kodlar[k.lower()]) for soz, k in eslesme if k.lower() in kodlar]
            oneriler = ogrenme.siparisten_ogren(c, f["id"], bayi_id, ciftler)
        log.info("ogrenme firma=%s cift=%s yeni_oneri=%s", f["kisa_ad"], len(ciftler), len(oneriler))
    except Exception:
        log.exception("ogrenme_hatasi")


def denetle_ve_bildir(f: dict, cagri_id: str, mesajlar: list[dict]):
    """Arka planda: gorusmeyi denetle, sonucu kaydet, sorun varsa Orkeflow'a e-posta at."""
    try:
        metin = denetci.dokum(mesajlar)
        if not metin.strip():
            return
        d = denetci.denetle(metin)
        with baglanti() as c:
            c.run("update cagrilar set denetim=cast(:d as jsonb) where cagri_id=:c",
                  d=json.dumps(d, ensure_ascii=False), c=cagri_id)
        log.info("denetim firma=%s cagri=%s puan=%s sorun=%s", f["kisa_ad"], cagri_id, d["puan"], len(d["sorunlar"]))
        if denetci.bildirilmeli(d):
            eposta.gonder(f"Tezgah denetimi: {f['ad']}, puan {d['puan']}/10", denetci.uyari_metni(f["ad"], cagri_id, d))
    except Exception:
        log.exception("denetim_hatasi")


_VAPI_ARACLAR = {
    "bayi_bul": (BayiBul, arac_bayi_bul),
    "urun_ara": (UrunAra, arac_urun_ara),
    "bilgi_ara": (BilgiAra, arac_bilgi_ara),
    "gecen_siparis": (GecenSiparis, arac_gecen_siparis),
    "siparis_kaydet": (SiparisKaydet, _siparis_kaydet),
}


def _numara_bayileri(f: dict, arayan: str | None) -> list[dict]:
    with baglanti() as c:
        return arama.numara_bayileri(c, f["id"], arayan)


def _vapi_arac(ad: str, arg: dict, f: dict, arayan: str | None, cagri_id: str | None, arka: BackgroundTasks):
    if ad not in _VAPI_ARACLAR:
        return {"hata": f"bilinmeyen arac: {ad}"}
    model, isleyici = _VAPI_ARACLAR[ad]
    if ad == "siparis_kaydet":
        arg = {**arg, "cagri_id": cagri_id}
    try:
        g = model(**arg)
    except ValidationError as e:
        return {"hata": "eksik ya da hatali bilgi", "ayrinti": [x["loc"] for x in e.errors()]}
    if ad == "bilgi_ara":
        return isleyici(g, f)
    # Bayi kimligi arayan numaradan gelir (sunucu ekler, ajanin soyledigi ad/koddan degil). Kayitli numara yalniz
    # kendi bayisi adina islem yapar. Kayitli olmayan numara ad/kodla bayi secebilir ama bayinin gecmisini, iletisim
    # bilgisini ve aliskanliklarini goremez; siparisi panelde firma dogrulamasina isaretli duser.
    numara = _numara_bayileri(f, arayan)
    kodlar = {b["kod"].lower() for b in numara}
    if ad == "bayi_bul":
        if numara:
            return {"bulundu": True, "kaynak": "telefon", "bayiler": numara}
        if not g.ad_veya_kod:
            return {"bulundu": False, "bayiler": []}
        sonuc = isleyici(BayiBul(ad_veya_kod=g.ad_veya_kod), f)
        return {**sonuc, "bayiler": [{"kod": b["kod"], "ad": b["ad"]} for b in sonuc.get("bayiler", [])],
                "dogrulanmadi": True}
    if ad == "urun_ara":
        if g.bayi_kodu and g.bayi_kodu.strip().lower() not in kodlar:
            g = g.model_copy(update={"bayi_kodu": None})
        return isleyici(g, f)
    if ad == "gecen_siparis":
        if not numara:
            return {"bulundu": False, "neden": "numara_dogrulanmadi"}
        if g.bayi_kodu.strip().lower() not in kodlar:
            return {"bulundu": False, "neden": "bayi_numarasi_eslesmiyor"}
        return isleyici(g, f)
    if numara and g.bayi_kodu.strip().lower() not in kodlar:
        return {"kaydedildi": False, "sorunlar": [{
            "sorun": "bayi_numarasi_eslesmiyor",
            "aciklama": "Bu numara baska bir bayiye kayitli. Siparisi yalniz bu numaranin bayisi adina alabilirsin."}]}
    return isleyici(g, arka, f, numara_dogrulandi=bool(numara))


@yonlendirici.post("/vapi/{kisa_ad}")
def vapi(govde: dict, arka: BackgroundTasks, f: dict = Depends(firma)):
    """Vapi sunucu mesajlari: arac cagrilari ve cagri sonu raporu."""
    m = govde.get("message") or {}
    cagri = m.get("call") or {}
    arayan = (m.get("customer") or cagri.get("customer") or {}).get("number")
    if m.get("type") == "tool-calls":
        sonuclar = []
        for t in m.get("toolCallList") or []:
            fn = t.get("function") or {}
            arg = fn.get("arguments") or {}
            if isinstance(arg, str):
                arg = json.loads(arg or "{}")
            sonuc = _vapi_arac(fn.get("name"), arg, f, arayan, cagri.get("id"), arka)
            sonuclar.append({"toolCallId": t.get("id"), "result": json.dumps(sonuc, ensure_ascii=False, default=str)})
        return {"results": sonuclar}
    if m.get("type") == "end-of-call-report":
        mesajlar = (m.get("artifact") or {}).get("messages") or []
        with baglanti() as c:
            c.run("""insert into cagrilar (firma_id, cagri_id, arayan, sure_sn, ozet, metin)
                     values (:f, :c, :a, :s, :o, cast(:m as jsonb)) on conflict (cagri_id) do nothing""",
                  f=f["id"], c=cagri.get("id") or "", a=arayan,
                  s=int(m["durationSeconds"]) if m.get("durationSeconds") else None,
                  o=(m.get("analysis") or {}).get("summary") or m.get("summary"),
                  m=json.dumps(mesajlar or m.get("transcript") or [], ensure_ascii=False, default=str))
        if mesajlar and cagri.get("id"):
            arka.add_task(denetle_ve_bildir, f, cagri["id"], mesajlar)
        log.info("cagri_bitti firma=%s sure=%s", f["kisa_ad"], m.get("durationSeconds"))
    return {}
