"""Teknik Yönetim ekranının dosyaları: işlevsiz düğme, kayıp parça, eksik ikon, dışarıya istek ve güvensiz HTML kalmasın."""
import re
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent / "app"
SAYFA = (KOK / "yonetim.html").read_text(encoding="utf-8")
JS = {p.name: p.read_text(encoding="utf-8") for p in (KOK / "varlik" / "yonetim").glob("*.js")}
PANEL = {ad: (KOK / "varlik" / "panel" / ad).read_text(encoding="utf-8") for ad in ("cekirdek.js", "ikonlar.js")}
KOD = "\n".join(m for ad, m in JS.items() if ad != "ek-ikonlar.js")


def test_her_dugmenin_bir_islemi_var():
    tanimli = set(re.findall(r'\beylem\("([\w-]+)"', KOD))
    kullanilan = set(re.findall(r'data-eylem="([\w-]+)"', KOD))
    ortak = set(re.findall(r'\beylem\("([\w-]+)"', PANEL["cekirdek.js"]))
    assert len(tanimli) > 20
    assert kullanilan - tanimli - ortak == set()
    assert tanimli - kullanilan == set()


def test_ice_aktarilan_her_parca_var_ve_kullaniliyor():
    def disari(m):
        return set(re.findall(r"export (?:const|let|async function|function|class) ([\w$]+)", m))
    for ad, m in JS.items():
        for liste, yol in re.findall(r'import \{([^}]+)\} from "([^"]+)"', m):
            adlar = {x.strip() for x in liste.split(",") if x.strip()}
            kaynak = PANEL[yol.split("/")[-1]] if yol.startswith("../panel/") else JS[yol[2:]]
            assert adlar <= disari(kaynak), (ad, yol, adlar - disari(kaynak))
            govde = re.sub(r"^import .*$", "", m, flags=re.M)
            assert not [x for x in adlar if not re.search(rf"(?<![\w$]){re.escape(x)}(?![\w$])", govde)], ad


def test_her_ikon_cizilmis():
    cizili = set(re.findall(r'"([\w-]+)": \'', PANEL["ikonlar.js"] + JS["ek-ikonlar.js"]))
    adlar = set(re.findall(r'\bikon\("([\w-]+)"\)', KOD)) | set(re.findall(r'ikon: "([\w-]+)"', KOD)) \
        | set(re.findall(r'\["(?:iyi|uyari|hata|)", "([a-z][a-z0-9-]*)"', KOD)) | {"power", "play", "sun", "moon", "chevrons-right", "chevrons-left"}
    assert adlar - cizili == set()


def test_yalniz_kendi_sunucusundan_yuklenir_ve_html_kacisli():
    assert "http" not in SAYFA and not re.findall(r"https?://", KOD)
    assert "@import" not in (KOK / "varlik/yonetim/ek.css").read_text(encoding="utf-8")
    assert SAYFA.count("<body>") == 1 and 'id="bildirimler" aria-live="polite"' in SAYFA
    assert not re.search(r"innerHTML|insertAdjacentHTML|outerHTML|document\.write|new Html\(|\bconfirm\(|\balert\(", KOD)
    for ifade in re.findall(r'aria-pressed="\$\{([^}]+)\}"', KOD):
        assert ifade.startswith("String("), ifade


def test_eski_whatsapp_kurulumu_genel_ekranda_yok():
    assert "Kapso" not in KOD and "Eski kanal" not in KOD


def test_yikici_islemler_onay_ister():
    """Her birinin gövdesinde sor(...) ya da onay penceresi, istekten önce gelir."""
    for ad in ("kul-sifre", "kul-durum", "kanal-telegram", "deneme-baslat", "firma-durum", "uyelik", "talep-kaydet"):
        govde = KOD.split(f'eylem("{ad}"', 1)[1].split("\neylem(", 1)[0]
        assert re.search(r"await (sor|pencere)\(", govde) and re.search(r"await (sor|pencere)\(", govde).start() < govde.index("api("), ad


def test_yonetimde_firmanin_botu_gorunmez_firma_panelinde_durur():
    """Bot firmanındır: yönetim ekranı adını göstermez, bağlayıp kaldıramaz. Firma kendi panelinde görmeye devam eder."""
    for iz in ("telegram.bot", "bagli_bot", "bot-bagla", "bot-kaldir", "baglanti-kontrol", "/telegram/kaldir", "v.botlar"):
        assert iz not in KOD, iz
    panel = (KOK / "varlik/panel/uygulama.js").read_text(encoding="utf-8")
    assert 'telegram: {ad: "Telegram Bağlantısı"' in panel
    assert 'k === "telegram" && O.veri.yonetim && O.veri.kanal === "telegram"' in panel
    assert panel.count("gorunur(") == 3 and panel.count("izinli(...") == 1
