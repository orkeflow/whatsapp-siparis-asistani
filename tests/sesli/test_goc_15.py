"""Şema 14 → 15 (sesli_firma_id, yazili_acik) var olan veriyle: SQLite'ta her zaman, Postgres'te TEST_PG_ADMIN_URL varsa.

Eski veritabanı bugünkü şemadan iki sütun ve indeks çıkarılıp sürüm 14 yazılarak kurulur."""
import secrets

import pytest

from app.depo import SEMA_SURUMU, Depo
from tests.test_rls_postgres import ADMIN, _url, _yonetici_komut

ESKI = ("DROP INDEX IF EXISTS firmalar_sesli_firma", "ALTER TABLE firmalar DROP COLUMN sesli_firma_id",
        "ALTER TABLE firmalar DROP COLUMN yazili_acik", "DELETE FROM sema_surumu", "INSERT INTO sema_surumu (surum, uygulandi) VALUES (14, '2026-12-24')")


def _dene(ac, komut):
    """ac: Depo açar. komut: şemayı eski haline getirir."""
    kok = ac()
    kok.firma_ekle("eski-gida", "Eski Gıda")
    kok.firma_ekle("diger-gida", "Diğer Gıda")
    kok.firma_guncelle("eski-gida", telegram_bot_adi="eski_bot", manager_surum=7)
    once = {f["id"]: {k: v for k, v in f.items() if k not in ("sesli_firma_id", "yazili_acik")} for f in kok.firmalar()}
    kok._b.con.close()
    komut(*ESKI)
    for _ in range(2):   # ikinci açılış hiçbir şeyi değiştirmez
        kok = ac()
        sonra = {f["id"]: f for f in kok.firmalar()}
        assert {i: {k: v for k, v in f.items() if k not in ("sesli_firma_id", "yazili_acik")} for i, f in sonra.items()} == once
        assert all(f["sesli_firma_id"] is None and f["yazili_acik"] == 1 for f in sonra.values())   # eski firma Yazılı'da kalır
        assert kok._calistir("SELECT MAX(surum) AS n FROM sema_surumu", getir="bir")["n"] == SEMA_SURUMU == 15
        kok._b.con.close()
    kok = ac()
    kok.firma_guncelle("eski-gida", sesli_firma_id=2 ** 40)
    assert kok.firma_al("eski-gida")["sesli_firma_id"] == 2 ** 40
    with pytest.raises(Exception):
        kok.firma_guncelle("diger-gida", sesli_firma_id=2 ** 40)
    kok._b.con.close()


def test_goc_sqlite(tmp_path):
    import sqlite3
    dosya = tmp_path / "eski.db"

    def komut(*k):
        con = sqlite3.connect(dosya)
        for x in k:
            con.execute(x)
        con.commit()
        con.close()
    _dene(lambda: Depo(f"sqlite:///{dosya.as_posix()}", firma_id=None), komut)


@pytest.mark.skipif(not ADMIN.startswith("postgres"), reason="TEST_PG_ADMIN_URL yok")
def test_goc_postgres():
    from app.depo import _baglanti_bilgisi, _pg_baglan
    ek = secrets.token_hex(3)
    vt, rol, sifre = f"goc15_test_{ek}", f"goc15_rol_{ek}", secrets.token_urlsafe(18)
    _yonetici_komut(f"CREATE DATABASE {vt}")

    def komut(*k):
        con = _pg_baglan(_baglanti_bilgisi(_url(ADMIN, vt)))
        con.autocommit = True
        for x in k:
            con.cursor().execute(x)
        con.close()
    try:
        _dene(lambda: Depo(_url(ADMIN, vt, rol, sifre), firma_id=None, yonetici_url=_url(ADMIN, vt), rls=True), komut)
    finally:
        _yonetici_komut(f"DROP DATABASE IF EXISTS {vt} WITH (FORCE)", f"DROP ROLE IF EXISTS {rol}")
