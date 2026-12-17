"""Firma panelinden Orkeflow'a hata bildirimi: firma, bayilerine verdiği Telegram botuyla ilgili sorunu yazar;
Orkeflow yönetim ekranında inceler, çözer ya da reddeder, cevabı firma kendi panelinde görür.

Bildirime gönderim anının anlık görüntüsü (bağlam) eklenir: firmanın son hataları, teknisyenin açık bulguları, bot durumu,
seçilen bayinin son kayıtları ve son siparişi. Bağlamdaki her metin maskelenir (telefon son 4 hane hariç, e-posta, anahtar).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .katalog import telefon_normalize
from .teknisyen import maskele
from .yonetim import DogrulamaHatasi

KONULAR = {
    "bot_cevap_vermiyor": "Bot cevap vermiyor",
    "yanlis_urun_fiyat": "Yanlış ürün ya da fiyat",
    "siparis_sorunu": "Sipariş sorunu",
    "diger": "Diğer",
}
DURUMLAR = {"yeni": "Yeni", "inceleniyor": "İnceleniyor", "cozuldu": "Çözüldü", "reddedildi": "Reddedildi"}
GECISLER = {   # hangi durumdan hangisine geçilebilir (aynı durumda kalıp yalnız not/cevap yazmak her zaman serbest)
    "yeni": {"inceleniyor", "cozuldu", "reddedildi"},
    "inceleniyor": {"cozuldu", "reddedildi"},
    "cozuldu": {"inceleniyor"},
    "reddedildi": {"inceleniyor"},
}
CEVAP_ZORUNLU = {"cozuldu": "Çözüldü demeden önce firmaya kısa bir cevap yazın.",
                 "reddedildi": "Reddetmeden önce sebebi firmaya yazın."}
EYLEM_ADI = {"webhook_yenile": "Botun mesaj adresini yeniledim",
             "gonderilemeyenleri_yeniden_gonder": "Gönderilemeyen mesajları yeniden gönderdim",
             "takilanlari_yeniden_isle": "Cevapsız kalan bayi mesajlarını yeniden işledim"}
EN_AZ, EN_COK = 10, 2000
NOT_SINIRI = 2000
GUNLUK_SINIR = 10
MUKERRER_DAKIKA = 10
_OLAY = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")


def _metin(x) -> str:
    """Satır yapısını koruyarak boşlukları sadeleştirir."""
    satirlar = [" ".join(s.split()) for s in str(x or "").replace("\r", "").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(satirlar)).strip()


def dogrula(g: dict, bayi_telefonlari: set[str], an: datetime) -> dict:
    """Panel formunu temizler; hatalıysa alan alan DogrulamaHatasi."""
    hata, temiz = {}, {}
    konu = str(g.get("konu") or "").strip()
    if konu not in KONULAR:
        hata["konu"] = "Bir konu seçin."
    temiz["konu"] = konu
    aciklama = _metin(g.get("aciklama"))
    if len(aciklama) < EN_AZ:
        hata["aciklama"] = f"Ne olduğunu biraz daha anlatın (en az {EN_AZ} karakter)."
    elif len(aciklama) > EN_COK:
        hata["aciklama"] = f"Metin en fazla {EN_COK} karakter olabilir."
    temiz["aciklama"] = aciklama
    ham = str(g.get("bayi") or "").strip()
    tel = telefon_normalize(ham) if ham else ""
    if ham and tel not in bayi_telefonlari:
        hata["bayi"] = "Bu bayi listenizde yok."
    temiz["bayi"] = tel or None
    olay = str(g.get("olay_zamani") or "").strip()[:16]
    if olay:
        try:
            if not _OLAY.match(olay):
                raise ValueError
            if datetime.fromisoformat(olay) > an.replace(tzinfo=None) + timedelta(hours=1):
                hata["olay_zamani"] = "Olay zamanı ileri bir tarih olamaz."
        except ValueError:
            hata["olay_zamani"] = "Tarih ve saati seçin."
    temiz["olay_zamani"] = olay or None
    if hata:
        raise DogrulamaHatasi(hata)
    return temiz


def _kisa(x, sinir: int = 300) -> str:
    s = maskele(x if isinstance(x, str) or x is None else str(x))
    return s if len(s) <= sinir else s[:sinir - 1] + "…"


def baglam_topla(depo, bayiler: list[dict], bot: dict | None, kanal: str, bayi: str | None, an: str) -> dict:
    """Bildirimin gönderildiği anın maskeli anlık görüntüsü. Bir parça bozulursa yalnız o parça hata adıyla kalır."""
    b: dict = {"alindi": an, "kanal": kanal}

    def parca(ad, is_):
        try:
            b[ad] = is_()
        except Exception as e:
            b[ad] = {"hata": type(e).__name__}

    parca("son_hatalar", lambda: [{"tarih": r["tarih"], "adim": r["adim"], "hata": _kisa(r["hata"]), "girdi": _kisa(r["girdi"], 200)}
                                  for r in depo.son_hatalar(10)])
    parca("teknisyen", lambda: [{"tur": r["tur"], "sinif": r["sinif"], "aciklama": _kisa(r["sade_aciklama"]), "sayi": r["sayi"],
                                 "son": r["son_gorulme"]} for r in depo.bulgular(durum="acik", limit=20)])
    if bot is not None:
        b["bot"] = {a: bot.get(a) for a in ("bagli", "bot", "bagli_bayi", "bayi", "rapor_bagli", "hata") if a in bot}
    if bayi:
        def _bayi():
            kayit = next((x for x in bayiler if x["telefon"] == bayi), {})
            sip = depo.siparisler(ara=bayi, limit=1)
            return {"ad": kayit.get("bayi_adi", "?"), "telefon": maskele(bayi), "aktif": bool(kayit.get("aktif", True)),
                    "telegram_bagli": bayi in depo.telegram_telefonlari(),
                    "son_kayitlar": [{"tarih": r["tarih"], "adim": r["adim"], "girdi": _kisa(r["girdi"], 200),
                                      "cikti": _kisa(r["cikti"], 200), "hata": _kisa(r["hata"]) if r["hata"] else None}
                                     for r in depo.bayi_kayitlari(bayi, 5)],
                    "son_siparis": ({"no": sip[0]["siparis_no"], "tarih": sip[0]["tarih"], "durum": sip[0]["durum"],
                                     "toplam": sip[0]["toplam"]} if sip else None)}
        parca("bayi", _bayi)
    return b


def gecis_dogrula(eski: dict, g: dict) -> dict:
    """Yönetici güncellemesini doğrular; yazılacak alanları döner (durum, not, cevap)."""
    hata, alanlar = {}, {}
    durum = str(g.get("durum") or eski["durum"]).strip()
    if durum not in DURUMLAR:
        hata["durum"] = "Geçersiz durum."
    elif durum != eski["durum"] and durum not in GECISLER[eski["durum"]]:
        hata["durum"] = f"{DURUMLAR[eski['durum']]} durumundan {DURUMLAR[durum]} durumuna geçilemez."
    if "yonetici_notu" in g:
        alanlar["yonetici_notu"] = _metin(g.get("yonetici_notu"))[:NOT_SINIRI] or None
    cevap = _metin(g["firmaya_cevap"])[:NOT_SINIRI] if "firmaya_cevap" in g else (eski.get("firmaya_cevap") or "")
    if durum in CEVAP_ZORUNLU and durum != eski["durum"] and len(cevap) < 3:
        hata["firmaya_cevap"] = CEVAP_ZORUNLU[durum]
    if hata:
        raise DogrulamaHatasi(hata)
    if durum != eski["durum"]:
        alanlar["durum"] = durum
    if "firmaya_cevap" in g and (cevap or None) != eski.get("firmaya_cevap"):
        alanlar["firmaya_cevap"] = cevap or None
        if cevap:
            alanlar["firma_okudu"] = 0   # firmanın panelinde "yeni cevap" işareti
    return alanlar


def firmaya_gorunen(r: dict) -> dict:
    """Firmanın kendi listesinde gördüğü alanlar (iç not ve bağlam görünmez)."""
    return {"id": r["id"], "konu": r["konu"], "konu_adi": KONULAR.get(r["konu"], r["konu"]), "aciklama": r["aciklama"],
            "bayi": r["bayi"], "olay_zamani": r["olay_zamani"], "durum": r["durum"], "durum_adi": DURUMLAR.get(r["durum"], r["durum"]),
            "firmaya_cevap": r["firmaya_cevap"], "yeni_cevap": not r["firma_okudu"], "olusturma": r["olusturma"],
            "guncelleme": r["guncelleme"], "cozum_tarihi": r["cozum_tarihi"]}


def firmaya_mesaj(r: dict) -> str:
    """Çözülen ya da reddedilen bildirimin cevabı: firmanın kendi botundan rapor kişisine gider."""
    ozet = r["aciklama"] if len(r["aciklama"]) <= 120 else r["aciklama"][:119] + "…"
    bas = "✅ Hata bildiriminiz çözüldü." if r["durum"] == "cozuldu" else "Hata bildiriminiz kapatıldı."
    return "\n".join([bas, f"Konu: {KONULAR.get(r['konu'], r['konu'])}", f"Bildiriminiz: {ozet}", "",
                      f"Orkeflow'un cevabı: {r['firmaya_cevap']}", "", "Ayrıntı panelinizde, \"Hata bildir\" bölümünde."])


def cevabi_gonder(b, r: dict) -> str:
    """Kapanan bildirimin cevabı firmanın kendi botundan (WhatsApp firmasında kendi numarasından) rapor kişisine gider.
    Onay modunu beklemez. Rapor kişisi yoksa gitmez (cevap yine panelde); gidemezse panelde gönderilemeyen mesaj olur."""
    alici = telefon_normalize(b.katalog.ayar_degeri("toptanci_telefon", "") or "")
    if not alici:
        return "rapor_kisisi_yok"
    s = b.postaci.ilet([{"alici": alici, "metin": firmaya_mesaj(r), "tur": "hata_cevabi"}])
    durum = (s[0] if s else {}).get("durum", "hata")
    b.depo.log("hata_cevabi_gonder", {"id": r["id"]}, durum)
    return durum


def _inceleme_satirlari(r: dict) -> list[str]:
    inc = r.get("inceleme") or {}
    t = inc.get("teshis") or {}
    if not t:
        return ["Teknisyen: inceleyemedim, sana bıraktım."] if inc.get("hata") else []
    satirlar = [f"Teknisyen: {t.get('ozet', '')}"]
    for e in inc.get("eylemler") or []:
        if e["sonuc"] != "atlandi":
            satirlar.append(f"Yaptığım: {EYLEM_ADI.get(e['eylem'], e['eylem'])} ({'oldu' if e['sonuc'] == 'tamam' else 'olmadı'}"
                            + (f", {e['ayrinti']}" if e.get("ayrinti") else "") + ")")
    if inc.get("karar") == "kapatti":
        satirlar.append("Sonuç: Kapattım, firmaya cevap yazdım.")
    elif inc.get("karar") == "birakti":
        satirlar.append(f"Sonuç: Sana bıraktım. Önerdiğim cevap: {inc.get('oneri', '')}")
    return satirlar


def haber_metni(ogeler: list[tuple[str, dict]], adres: str, sabah: bool = False) -> str:
    """Orkeflow'a Telegram haberi. ogeler: (firma adı, bildirim)."""
    bas = "🐞 Yeni hata bildirimi" if len(ogeler) == 1 else f"🐞 {len(ogeler)} yeni hata bildirimi"
    satirlar = [bas + (" (gece gelenler)" if sabah else "")]
    for firma, r in ogeler:
        ozet = r["aciklama"] if len(r["aciklama"]) <= 200 else r["aciklama"][:199] + "…"
        satirlar += ["", f"Firma: {firma}", f"Konu: {KONULAR.get(r['konu'], r['konu'])}", ozet] + _inceleme_satirlari(r)
    metin = maskele("\n".join(satirlar))
    # adres maskelenmez (uzun alan adı anahtar sanılmasın); kullanıcıdan gelmez, ayardan gelir
    return metin + (f"\n\nYönetim ekranı: {adres}/admin#hata-bildirimleri" if adres else "")
