"""Bayi listesi yukleme (guvenlik taramasi X-ac721ff904): listede olmayan bayi pasif olur, artik tanınmaz."""
import sys
import types
from pathlib import Path

ARACLAR = Path(__file__).resolve().parent.parent.parent / "araclar" / "sesli"


def _yukle_modulu():
    # araclar/ortak.py gercek .env ve master.env'i yukler; denemede yerine bos bir modul konur
    sys.modules.setdefault("ortak", types.ModuleType("ortak"))
    if str(ARACLAR) not in sys.path:
        sys.path.insert(0, str(ARACLAR))
    import yukle
    return yukle


class _KayitBag:
    def __init__(self):
        self.sorgular = []

    def run(self, sql, **p):
        self.sorgular.append((" ".join(sql.split()), p))
        return []


def test_listede_olmayan_bayi_pasif_olur(monkeypatch):
    yukle = _yukle_modulu()
    monkeypatch.setattr(yukle, "excel_satirlari", lambda yol: [
        {"Kod": "B1", "Bayi Adı": "Bir Market", "Telefon": "05551112233"},
        {"Kod": "B2", "Bayi Adı": "Iki Market", "Telefon": "05551112244"}])
    c = _KayitBag()
    yukle.bayileri_yukle(c, 7, Path("bayiler.xlsx"))
    eklenen = [s for s, p in c.sorgular if s.startswith("insert into bayiler")]
    assert eklenen and all("aktif=true" in s for s in eklenen)
    pasif = [(s, p) for s, p in c.sorgular if s.startswith("update bayiler set aktif=false")]
    assert len(pasif) == 1 and pasif[0][1]["k"] == ["B1", "B2"] and pasif[0][1]["f"] == 7


def test_pasif_bayi_siparis_ve_aliskanlikta_aranmaz():
    from app.sesli import ogrenme, siparis
    sorgular = []

    class Bag:
        columns = None

        def run(self, sql, **p):
            sorgular.append(" ".join(sql.split()))
            return []
    siparis._bayi(Bag(), 7, "B1")
    ogrenme.aliskanlik(Bag(), 7, "B1", "besli yag")
    assert "and aktif" in sorgular[0] and "b.aktif" in sorgular[1]
