"""Panelden yönetim: ürün ve bayi doğrulama, Excel ile toplu yükleme/indirme, mesaj açıklamaları."""
from __future__ import annotations

import io
import math
import re
import zipfile
from datetime import datetime
from xml.etree import ElementTree

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .eslestirme import BIRIM_ESLERI, normalize
from .katalog import telefon_normalize

BIRIMLER = ["koli", "adet", "kg", "kasa", "paket", "çuval", "teneke", "bidon"]
SIPARIS_DURUMLARI = {"kontrol_bekliyor": "Kontrol bekliyor", "yeni": "Yeni", "sabah_islenecek": "Sabah işlenecek", "hazirlaniyor": "Hazırlanıyor", "hazir": "Hazır",
                     "yolda": "Yolda", "teslim": "Teslim edildi", "iptal": "İptal"}
# siparişin olağan yolculuğu; depo personeli yalnız ileri götürür
DURUM_SIRASI = {"yeni": 1, "sabah_islenecek": 1, "hazirlaniyor": 2, "hazir": 3, "yolda": 4, "teslim": 5}
EXCEL_SINIRI = 5 * 1024 * 1024
EXCEL_ACIK_SINIRI = 50 * 1024 * 1024  # dosyanın açılmış (sıkıştırılmamış) hali; şişirilmiş dosya belleği doldurmasın
SATIR_SINIRI = 10_000
# Bayt sınırı yetmez: openpyxl her biçim (<xf/>) için ~600, her ortak metin (<si/>) için ~90 bayt ayırır ve bu
# bölümleri bütünüyle belleğe alır. Her bölümün etiket ("<") sayısı açılmadan önce sayılır. Gerçek 5000 satırlık
# liste: sayfa ~260 bin, ortak metin ~180 bin, biçim birkaç yüz, diğer bölümler birkaç yüz etiket.
SAYFA_ETIKET_SINIRI = 2_000_000       # sayfa satır satır okunur (SATIR_SINIRI'nda durur)
ORTAK_METIN_ETIKET_SINIRI = 600_000
BICIM_ETIKET_SINIRI = 100_000
DIGER_ETIKET_SINIRI = 20_000
_SAYFA_TURU = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
_ORTAK_METIN_TURU = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"

URUN_SUTUNLARI = [("kod", "Kod"), ("ad", "Ürün adı"), ("grup", "Grup"), ("birim", "Birim"), ("fiyat", "Fiyat (TL)"), ("stok", "Stok"),
                  ("es_anlamlilar", "Kısa isimler"), ("alternatif_kod", "Alternatif kod"), ("aktif", "Aktif"), ("kritik_stok", "Kritik stok")]
GRUP_SINIRI = 40
BAYI_SUTUNLARI = [("telefon", "Telefon"), ("bayi_adi", "Bayi adı"), ("iskonto_orani", "İskonto (%)"), ("aktif", "Aktif"), ("yetkili", "Yetkili")]

MESAJ_ACIKLAMALARI = {
    "kayitsiz": ("Kayıtlı olmayan numaraya", ""),
    "anlasilmadi": ("Mesajda sipariş bulunamayınca", ""),
    "secim_sorusu": ("Birden fazla ürüne benzeyen kalem için soru", "{satir} {secenekler}"),
    "bulunamadi_sorusu": ("Listede olmayan kalem için soru", "{satir} {secenekler}"),
    "bulunamadi_adaysiz": ("Hiç benzeri olmayan kalem", "{satir}"),
    "miktar_sorusu": ("Miktarı yazılmamış kalem", "{urun} {birim}"),
    "birim_uyumsuz": ("Yanlış birimle yazılmış kalem", "{urun} {urun_birim} {yazilan_birim}"),
    "stok_yok": ("Stokta olmayan ürün", "{urun} {secenekler}"),
    "stok_az": ("Stoğu yetmeyen ürün", "{urun} {stok} {miktar} {birim} {secenekler}"),
    "gecersiz_secim": ("Listede olmayan rakam yazılınca", ""),
    "ozet": ("Sipariş özeti", "{bayi} {kalemler} {ara_toplam} {iskonto_orani} {iskonto} {toplam}"),
    "mesai_disi_notu": ("Çalışma saati dışında özete eklenen not", ""),
    "onaylandi": ("Sipariş alındı (mesai içi)", "{siparis_no} {toplam}"),
    "onaylandi_mesai_disi": ("Sipariş alındı (mesai dışı)", "{siparis_no} {toplam}"),
    "mukerrer": ("Aynı sipariş ikinci kez onaylanınca", "{siparis_no}"),
    "onay_bekleyen_yok": ("Onaylanacak sipariş yokken ONAY yazılınca", "{son_siparis}"),
    "ozet_gecersiz": ("Eski bir mesajın düğmesine basılınca", ""),
    "sadece_metin": ("Sesli mesaj ya da fotoğraf gelince", ""),
    "iptal": ("Bayi İPTAL yazınca", ""),
    "bos_sepet": ("Sepette ürün kalmayınca", ""),
    "hata": ("Sistem hatasında bayiye giden mesaj", ""),
    "icmal": ("Gün sonu raporu", "{tarih} {siparis_sayisi} {toplam} {en_cok_urun} {bayiler}"),
    "yeni_siparis": ("Toptancıya her yeni sipariş bildirimi", "{siparis_no} {bayi} {tarih} {saat} {kalemler} {toplam}"),
    "gecmis_secim_sorusu": ("\"Geçen seferki\" denince geçmişte birden fazla uyan ürün varsa", "{satir} {secenekler}"),
    "gecmiste_yok": ("\"Geçen seferki\" denince geçmişte uyan ürün yoksa", "{satir}"),
    "fiyat_talebi_notu": ("Bayi eski fiyatı isteyince özete eklenen not", ""),
    "onay_hatirlat": ("Bayi onayı düğme ya da ONAY dışında yazınca", ""),
    "siparis_durumu": ("Bayi siparişinin durumunu sorunca", "{siparisler}"),
    "siparis_durumu_yok": ("Durum sorulduğunda kayıtlı sipariş yoksa", ""),
    "yeni_siparis_fiyat_notu": ("Bayi eski fiyatı istediyse toptancı bildirimine eklenen not", ""),
    "miktar_teyit_sorusu": ("Bayi alışılmadık miktar yazınca onaydan önce sorulan", "{urun} {miktar} {birim} {onceki} {secenekler}"),
    "miktar_teyit_sorusu_genel": ("Bayinin o üründe geçmişi yokken alışılmadık miktar sorusu (başka bayilerin miktarı gösterilmez)",
                                  "{urun} {miktar} {birim} {secenekler}"),
    "kontrol_notu": ("Personel kontrolü açıkken sipariş alındı mesajına eklenen not", ""),
    "yeni_siparis_olagan_disi": ("Toptancı bildiriminde olağan dışı miktar uyarısı", "{kalemler}"),
    "yeni_siparis_kontrol_notu": ("Toptancı bildiriminde kontrol bekliyor notu", ""),
    "personel_onayladi": ("Personel siparişi onaylayınca bayiye", "{siparis_no} {kalemler} {toplam}"),
    "personel_reddetti": ("Personel siparişi reddedince bayiye", "{siparis_no} {sebep}"),
    "siparis_hazir": ("Sipariş hazır olunca bayiye", "{siparis_no} {toplam}"),
    "siparis_yolda": ("Sipariş yola çıkınca bayiye", "{siparis_no} {toplam}"),
    "siparis_teslim": ("Personel siparişi teslim edildi yapınca bayiye", "{siparis_no} {toplam}"),
    "siparis_iptal": ("Toptancı onaylı siparişi Telegram'dan iptal edince bayiye", "{siparis_no} {sebep}"),
}


class DogrulamaHatasi(Exception):
    def __init__(self, hatalar: dict[str, str]):
        super().__init__("; ".join(hatalar.values()))
        self.hatalar = hatalar


_BINLIK = re.compile(r"^-?[1-9]\d{0,2}(\.\d{3})+$")


def _sayi(x) -> float | None:
    if x is None:
        return None
    if isinstance(x, (int, float)) and math.isfinite(x):
        return float(x)
    s = str(x).strip().replace("TL", "").replace("%", "").replace(" ", "")
    if not s:
        return None
    if "," in s:                       # Türkçe biçim: 1.250,50
        s = s.replace(".", "").replace(",", ".")
    elif _BINLIK.match(s):             # 1.500 bin beş yüzdür, bir buçuk değil
        s = s.replace(".", "")
    v = float(s)
    if not math.isfinite(v):           # "nan" ve "inf" sayı değildir
        raise ValueError("sayı değil")
    return v


def _evet(x, varsayilan=True) -> bool:
    if x is None or str(x).strip() == "":
        return varsayilan
    if isinstance(x, bool):
        return x
    return normalize(str(x)) not in ("hayir", "false", "0", "pasif", "h", "yok")


def birim_duzelt(b: str) -> str | None:
    n = normalize(b)
    n = BIRIM_ESLERI.get(n, n)
    return {"cuval": "çuval"}.get(n, n) if n in {normalize(x) for x in BIRIMLER} else None


def urun_dogrula(g: dict) -> dict:
    h, u = {}, {}
    u["kod"] = str(g.get("kod") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,29}", u["kod"]):
        h["kod"] = "Kod 1-30 karakter olmalı; harf, rakam, tire, nokta ya da alt çizgi içerebilir."
    u["ad"] = " ".join(str(g.get("ad") or "").split())
    if not 2 <= len(u["ad"]) <= 120:
        h["ad"] = "Ürün adı 2 ile 120 karakter arasında olmalı."
    u["birim"] = birim_duzelt(str(g.get("birim") or ""))
    if not u["birim"]:
        h["birim"] = "Birim şunlardan biri olmalı: " + ", ".join(BIRIMLER) + "."
    for alan, etiket in (("fiyat", "Fiyat"), ("stok", "Stok"), ("kritik_stok", "Kritik stok")):
        if alan == "kritik_stok" and alan not in g:
            continue   # verilmezse kayıtlı seviye korunur
        try:
            u[alan] = _sayi(g.get(alan))
            if u[alan] is not None and (u[alan] < 0 or u[alan] > 1e9):
                h[alan] = f"{etiket} sıfır ya da pozitif olmalı."
        except ValueError:
            h[alan] = f"{etiket} bir sayı olmalı (boş bırakılırsa 'eksik' sayılır)."
    es = [" ".join(e.split()) for e in re.split(r"[,;\n]", str(g.get("es_anlamlilar") or "")) if e.strip()]
    u["es_anlamlilar"] = ", ".join(dict.fromkeys(es))
    if len(u["es_anlamlilar"]) > 500:
        h["es_anlamlilar"] = "Kısa isimler toplamda en fazla 500 karakter olabilir."
    u["alternatif_kod"] = str(g.get("alternatif_kod") or "").strip().upper()
    if u["alternatif_kod"] == u["kod"] and u["kod"]:
        h["alternatif_kod"] = "Ürün kendisinin alternatifi olamaz."
    if "grup" in g:   # verilmezse kaydedilirken mevcut grup korunur
        u["grup"] = " ".join(str(g.get("grup") or "").split())
        if len(u["grup"]) > GRUP_SINIRI:
            h["grup"] = f"Grup adı en fazla {GRUP_SINIRI} karakter olabilir."
    u["aktif"] = _evet(g.get("aktif"))
    if h:
        raise DogrulamaHatasi(h)
    return u


def bayi_dogrula(g: dict) -> dict:
    h, b = {}, {}
    b["telefon"] = telefon_normalize(str(g.get("telefon") or ""))
    if not re.fullmatch(r"90[2-5]\d{9}", b["telefon"]):
        h["telefon"] = "Telefon 05XX XXX XX XX biçiminde olmalı."
    b["bayi_adi"] = " ".join(str(g.get("bayi_adi") or "").split())
    if not 2 <= len(b["bayi_adi"]) <= 100:
        h["bayi_adi"] = "Bayi adı 2 ile 100 karakter arasında olmalı."
    try:
        b["iskonto_orani"] = _sayi(g.get("iskonto_orani")) or 0.0
        if not 0 <= b["iskonto_orani"] <= 100:
            h["iskonto_orani"] = "İskonto 0 ile 100 arasında olmalı."
    except ValueError:
        h["iskonto_orani"] = "İskonto bir sayı olmalı."
    if "yetkili" in g:   # verilmezse kayıtlı yetkili korunur
        b["yetkili"] = " ".join(str(g.get("yetkili") or "").split())
        if len(b["yetkili"]) > 80:
            h["yetkili"] = "Yetkili adı en fazla 80 karakter olabilir."
    b["aktif"] = _evet(g.get("aktif"))
    if h:
        raise DogrulamaHatasi(h)
    return b


# --- Excel ---------------------------------------------------------------------

def _excel(baslik: str, sutunlar: list[tuple[str, str]], satirlar: list[list], genislik: dict[int, int] | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = baslik
    ws.append([s[1] for s in sutunlar])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="171717")
    for no, r in enumerate(satirlar, 2):
        ws.append(r)
        for i, x in enumerate(r, 1):
            if isinstance(x, str) and x.startswith("="):   # kullanıcı metni Excel'de formül olarak çalışmasın
                ws.cell(no, i).data_type = "s"
    ws.freeze_panes = "A2"
    for i, (_, ad) in enumerate(sutunlar, 1):
        ws.column_dimensions[get_column_letter(i)].width = (genislik or {}).get(i, max(12, len(ad) + 4))
    cikti = io.BytesIO()
    wb.save(cikti)
    return cikti.getvalue()


def urunler_excel(urunler: list[dict]) -> bytes:
    satirlar = [[u["kod"], u["ad"], u.get("grup", ""), u["birim"], u["fiyat"], u["stok"], u["es_anlamlilar"], u["alternatif_kod"],
                 "evet" if u["aktif"] else "hayır", u.get("kritik_stok")] for u in urunler]
    return _excel("Urunler", URUN_SUTUNLARI, satirlar, {2: 34, 3: 18, 7: 48})


def bayiler_excel(bayiler: list[dict]) -> bytes:
    satirlar = [["0" + b["telefon"][2:], b["bayi_adi"], b["iskonto_orani"], "evet" if b["aktif"] else "hayır", b.get("yetkili", "")] for b in bayiler]
    return _excel("Bayiler", BAYI_SUTUNLARI, satirlar, {1: 16, 2: 30})


def siparisler_excel(siparisler: list[dict]) -> bytes:
    sutunlar = [("no", "Sipariş no"), ("tarih", "Tarih"), ("bayi", "Bayi"), ("tel", "Telefon"), ("kalem", "Kalemler"),
                ("ara", "Ara toplam"), ("isk", "İskonto"), ("top", "Toplam"), ("durum", "Durum")]
    satirlar = [[s["siparis_no"], s["tarih"], s["bayi_adi"], "0" + s["telefon"][2:],
                 "; ".join(f"{k['miktar']:g} {k['birim']} {k['ad']}" for k in s["kalemler"]),
                 s["ara_toplam"], s["iskonto"], s["toplam"], durum_adi(s["durum"])] for s in siparisler]
    return _excel("Siparisler", sutunlar, satirlar, {2: 18, 3: 26, 4: 16, 5: 60})


def durum_adi(durum: str) -> str:
    ad = SIPARIS_DURUMLARI.get(durum.removesuffix("_fiyat_eksik"), durum)
    return ad + (" (fiyat eksik)" if durum.endswith("_fiyat_eksik") else "")


def _etiket_sayisi(z: zipfile.ZipFile, bilgi: zipfile.ZipInfo) -> int:
    n = 0
    with z.open(bilgi) as f:
        while parca := f.read(1 << 20):
            n += parca.count(b"<")
    return n


def _parca_sayisi_asiyor_mu(z: zipfile.ZipFile) -> bool:
    """Bölümlerden biri gerçek bir listede olamayacak kadar çok etiket taşıyorsa True. Bölümün türü, openpyxl'in
    de baktığı içerik türü listesinden okunur; yeri değiştirilmiş ortak metin tablosu sayfa payı alamaz."""
    turler: dict[str, str] = {}
    try:
        bilgi = z.getinfo("[Content_Types].xml")
        if _etiket_sayisi(z, bilgi) <= DIGER_ETIKET_SINIRI:
            # yerleşik okuyucu yeterli: dış varlık çözmez, expat 2.4+ iç içe varlık şişirmesini keser (openpyxl de aynısını kullanır)
            for o in ElementTree.fromstring(z.read(bilgi)).iter():
                if o.tag.endswith("Override"):
                    turler[o.get("PartName", "").lstrip("/")] = o.get("ContentType", "")
    except KeyError:
        pass  # liste yoksa her bölüm en küçük sınırla sayılır (gerçek dosyada hep vardır)
    for bilgi in z.infolist():
        ad, tur = bilgi.filename, turler.get(bilgi.filename)
        if ad == "xl/styles.xml":  # openpyxl biçimleri hep bu adresten okur
            sinir = BICIM_ETIKET_SINIRI
        elif tur == _ORTAK_METIN_TURU:
            sinir = ORTAK_METIN_ETIKET_SINIRI
        elif tur == _SAYFA_TURU and ad.startswith("xl/worksheets/"):
            sinir = SAYFA_ETIKET_SINIRI
        else:
            sinir = DIGER_ETIKET_SINIRI
        if _etiket_sayisi(z, bilgi) > sinir:
            return True
    return False


def _excel_oku(veri: bytes, sutunlar: list[tuple[str, str]]) -> list[tuple[int, dict]]:
    if len(veri) > EXCEL_SINIRI:
        raise DogrulamaHatasi({"dosya": "Dosya 5 MB'tan büyük olamaz."})
    okunamadi = DogrulamaHatasi({"dosya": "Dosya okunamadı. Lütfen .xlsx biçiminde bir Excel dosyası seçin."})
    try:
        # zip başlığındaki boyutlar okunurken de denetlenir (fazlası CRC hatası verir), bu yüzden toplam güvenilir
        acik = sum(b.file_size for b in zipfile.ZipFile(io.BytesIO(veri)).infolist())
    except (zipfile.BadZipFile, ValueError, OSError):
        raise okunamadi
    if acik > EXCEL_ACIK_SINIRI:
        raise DogrulamaHatasi({"dosya": "Dosya açıldığında çok büyük. Lütfen panelden indirdiğiniz Excel şablonunu kullanın."})
    try:
        asiyor = _parca_sayisi_asiyor_mu(zipfile.ZipFile(io.BytesIO(veri)))
    except (zipfile.BadZipFile, ValueError, OSError, ElementTree.ParseError):
        raise okunamadi
    if asiyor:
        raise DogrulamaHatasi({"dosya": "Dosyanın yapısı olağan dışı. Lütfen panelden indirdiğiniz Excel şablonunu kullanın."})
    try:
        wb = load_workbook(io.BytesIO(veri), read_only=True, data_only=True)
    except Exception:
        raise okunamadi
    ws = wb.worksheets[0]
    satirlar = ws.iter_rows(values_only=True)
    basliklar = next(satirlar, None) or []
    eslesme = {}
    adlar = {normalize(t): a for a, t in sutunlar} | {normalize(a): a for a, _ in sutunlar}
    adlar |= {"kisa isimler": "es_anlamlilar", "es anlamlilar": "es_anlamlilar", "fiyat": "fiyat", "iskonto": "iskonto_orani",
              "urun": "ad", "urun adi": "ad", "bayi": "bayi_adi", "tel": "telefon", "kategori": "grup", "urun grubu": "grup"}
    for i, b in enumerate(basliklar):
        anahtar = adlar.get(normalize(str(b or "")).replace(" tl", "").strip())
        if anahtar:
            eslesme[i] = anahtar
    zorunlu = {sutunlar[0][0], sutunlar[1][0]}
    if not zorunlu <= set(eslesme.values()):
        raise DogrulamaHatasi({"dosya": "İlk satırda sütun başlıkları bulunamadı. Panelden indirdiğiniz Excel'i şablon olarak kullanın."})
    sonuc = []
    for no, r in enumerate(satirlar, start=2):
        if no > SATIR_SINIRI + 1:
            raise DogrulamaHatasi({"dosya": f"Bir dosyada en fazla {SATIR_SINIRI} satır olabilir."})
        if not r or all(x is None or str(x).strip() == "" for x in r):
            continue
        sonuc.append((no, {eslesme[i]: x for i, x in enumerate(r) if i in eslesme}))
    return sonuc


def excel_urunleri_oku(veri: bytes, mevcut_kodlar: set[str]) -> list[dict]:
    """Bütün satırları doğrular. Tek hata varsa hiçbir şey kaydedilmez, hatalar satır numarasıyla döner."""
    hatalar, urunler, gorulen = {}, [], set()
    for no, g in _excel_oku(veri, URUN_SUTUNLARI):
        try:
            u = urun_dogrula(g)
            for alan in ("fiyat", "stok"):   # dosyada bu sütun hiç yoksa kayıtlı değer silinmez
                if alan not in g:
                    u.pop(alan)
            if u["kod"] in gorulen:
                raise DogrulamaHatasi({"kod": f"{u['kod']} kodu dosyada birden fazla kez geçiyor."})
            gorulen.add(u["kod"])
            urunler.append(u)
        except DogrulamaHatasi as e:
            hatalar[f"Satır {no}"] = " ".join(e.hatalar.values())
    tum_kodlar = mevcut_kodlar | gorulen
    for u in urunler:
        if u["alternatif_kod"] and u["alternatif_kod"] not in tum_kodlar:
            hatalar[f"Kod {u['kod']}"] = f"Alternatif kod {u['alternatif_kod']} listede yok."
    if hatalar:
        raise DogrulamaHatasi(hatalar)
    return urunler


def excel_bayileri_oku(veri: bytes) -> list[dict]:
    hatalar, bayiler, gorulen = {}, [], set()
    for no, g in _excel_oku(veri, BAYI_SUTUNLARI):
        try:
            b = bayi_dogrula(g)
            if b["telefon"] in gorulen:
                raise DogrulamaHatasi({"telefon": "Bu telefon dosyada birden fazla kez geçiyor."})
            gorulen.add(b["telefon"])
            bayiler.append(b)
        except DogrulamaHatasi as e:
            hatalar[f"Satır {no}"] = " ".join(e.hatalar.values())
    if hatalar:
        raise DogrulamaHatasi(hatalar)
    return bayiler


def dosya_adi(on_ek: str) -> str:
    return f"{on_ek}_{datetime.now().strftime('%Y-%m-%d')}.xlsx"
