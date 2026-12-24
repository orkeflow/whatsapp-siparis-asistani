"""Yeni panelin ekran dosyaları: işlevsiz düğme, kayıp dosya, dışarıya istek ve güvensiz HTML kalmasın.

Tıklama, form ve görünüm tarayıcıda denenir (docs: README "Panel" bölümü); burada yalnız metinden kesin anlaşılan şeyler var.
"""
import re
from pathlib import Path

import pytest

from app import yonetim

KOK = Path(__file__).resolve().parent.parent / "app"
SAYFA = (KOK / "panel.html").read_text(encoding="utf-8")
JS = {p.name: p.read_text(encoding="utf-8") for p in (KOK / "varlik" / "panel").glob("*.js")}
HEPSI = "\n".join(JS.values())
KOD = "\n".join(m for ad, m in JS.items() if ad != "ikonlar.js")


def test_her_dugmenin_bir_islemi_var():
    kullanilan = set(re.findall(r'data-eylem="([\w-]+)"', KOD)) | set(re.findall(r'\bB\("([\w-]+)"', KOD)) | set(re.findall(r'\btalepDugmesi\(t, "([\w-]+)"', KOD))
    tanimli = set(re.findall(r'\beylem\("([\w-]+)"', KOD))
    assert len(tanimli) > 35
    assert kullanilan - tanimli - {"ad"} == set()      # "ad": açıklama satırındaki örnek
    assert tanimli - kullanilan == set()


def test_ice_aktarilan_her_parca_var():
    disari = {ad: set(re.findall(r"export (?:const|let|async function|function|class) ([\w$]+)", m)) for ad, m in JS.items()}
    for ad, m in JS.items():
        for liste, dosya in re.findall(r'import \{([^}]+)\} from "\./([^"]+)"', m):
            assert {x.strip() for x in liste.split(",") if x.strip()} <= disari[dosya], ad


def test_her_ikon_cizilmis():
    ikonlar = set(re.findall(r'"([\w-]+)": \'', JS["ikonlar.js"]))
    adlar = set(re.findall(r'\bikon\("([\w-]+)"\)', KOD)) | set(re.findall(r'ikon: "([\w-]+)"', KOD))
    assert adlar and adlar - ikonlar == set()


def test_sayfa_yalniz_kendi_sunucusundan_yuklenir():
    assert "http" not in re.sub(r'xmlns="[^"]+"', "", SAYFA)
    assert re.findall(r"https?://[^\s\"'`]+", KOD) in ([], ["http://www.w3.org/2000/svg", "https://"], ["http://www.w3.org/2000/svg"])
    assert "@import" not in (KOK / "varlik/panel/tema.css").read_text(encoding="utf-8")


def test_sayfa_iskeleti_sekme_kilidiyle_uyumlu():
    assert SAYFA.count("<body>") == 1                   # sekme.js ve yönetici şeridi buraya eklenir
    assert 'id="bildirimler" aria-live="polite"' in SAYFA


def test_html_yalniz_kacisli_yoldan_yazilir():
    """innerHTML yalnız yaz() içinde; onun dışındaki tek kullanım baskı alanını boşaltmak."""
    kalan = [s.strip() for s in KOD.splitlines() if re.search(r"innerHTML|insertAdjacentHTML|outerHTML|document\.write", s)]
    assert len(kalan) == 2 and all("innerHTML = parca(html)" in s or 'innerHTML = ""' in s for s in kalan)
    assert "new Html(" not in "\n".join(m for ad, m in JS.items() if ad not in ("ikonlar.js", "cekirdek.js"))


def test_dogru_yanlis_nitelikler_yaziya_cevrilir():
    """Sablon true/false değerini boş yazar; seçili düğme bu yüzden seçili görünmemişti."""
    for ifade in re.findall(r'aria-pressed="\$\{([^}]+)\}"', KOD):
        assert ifade.startswith("String("), ifade


@pytest.mark.parametrize("yazi, deger", [("1.500", 1500), ("1.234.567", 1234567), ("1.250,50", 1250.5), ("12.5", 12.5), ("2,125", 2.125), ("0.125", 0.125), ("1500", 1500), ("-1.500", -1500)])
def test_binlik_nokta_ondalik_sanilmaz(yazi, deger):
    assert yonetim._sayi(yazi) == deger
