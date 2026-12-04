"""Panel formları: gönderme işleyicisinin okuduğu her alan formda aynı adla bulunmalı.

Bir alanın `name` niteliği eksik olursa tarayıcıda `f.elements[alan]` boş döner, Kaydet sessizce çalışmaz
(2026-12-04: "Gelen siparişler" seçim kutusu yüzünden Firma bilgileri kaydedilemiyordu).
"""
import re
from pathlib import Path

PANEL = (Path(__file__).resolve().parent.parent / "app" / "panel.html").read_text(encoding="utf-8")


def _firma_formu() -> str:
    return re.search(r'<form id="firma-formu".*?</form>', PANEL, re.S).group(0)


def _okunan_alanlar() -> list[str]:
    isleyici = PANEL[PANEL.index('getElementById("firma-formu").addEventListener("submit"'):]
    liste = re.search(r"Object\.fromEntries\(\[(.*?)\]", isleyici, re.S).group(1)
    return re.findall(r'"(\w+)"', liste)


def test_firma_formundaki_her_alanin_adi_var():
    alanlar = _okunan_alanlar()
    assert "personel_kontrolu" in alanlar and "firma_adi" in alanlar
    form = _firma_formu()
    eksik = [a for a in alanlar if not re.search(rf'<(?:input|select|textarea)\b[^>]*\bname="{a}"', form)]
    assert eksik == [], f"formda adı olmayan alan: {eksik}"


def test_firma_formu_govdesi_hata_yakalayan_blokta_kurulur():
    isleyici = PANEL[PANEL.index('getElementById("firma-formu").addEventListener("submit"'):]
    isleyici = isleyici[:isleyici.index("\n});")]
    assert isleyici.index("try {") < isleyici.index("Object.fromEntries(")
