"""Sıfırlama kilitleri ve yalnız geçici Postgres veritabanlarında yedek/sıfırlama provası."""
import os
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse, urlunparse

import pytest

from app.depo import _baglanti_bilgisi, _pg_baglan
from araclar import veritabani_sifirla, yedek_al


SIMDI = datetime(2026, 11, 15, 12)


def _yedek():
    return {"alindi": SIMDI.isoformat(), "tablolar": {"urunler": {"satirlar": [[1], [2]]}}}


def test_eslesen_yedek_gecer():
    assert veritabani_sifirla.yedek_kontrol(_yedek(), {"urunler": 2}, SIMDI) == []
    assert veritabani_sifirla.onay_kontrol("deneme", "deneme") == []


@pytest.mark.parametrize("simdiki, mesaj", [
    ({"urunler": 2, "bayiler": 0}, "Fazladan tablo: bayiler"),
    ({}, "Eksik tablo: urunler"),
    ({"urunler": 3}, "Satır sayısı farklı: urunler (yedek 2, şimdi 3)"),
])
def test_tablo_farklari(simdiki, mesaj):
    assert mesaj in "\n".join(veritabani_sifirla.yedek_kontrol(_yedek(), simdiki, SIMDI))


def test_eski_yedek_reddedilir():
    assert "Yedek eski" in "\n".join(veritabani_sifirla.yedek_kontrol(_yedek(), {"urunler": 2}, SIMDI + timedelta(minutes=61)))


def test_yanlis_onay_reddedilir():
    assert "Onay yanlış" in "\n".join(veritabani_sifirla.onay_kontrol("baska", "deneme"))


@pytest.mark.parametrize("yedek", [None, {}, {"alindi": "bozuk", "tablolar": {}},
    {"alindi": SIMDI.isoformat(), "tablolar": []},
    {"alindi": SIMDI.isoformat(), "tablolar": {"urunler": {}}}])
def test_gecersiz_yedek_reddedilir(yedek):
    assert veritabani_sifirla.yedek_kontrol(yedek, {"urunler": 2}, SIMDI)


def test_yas_siniri_ve_saat_dilimi():
    assert not veritabani_sifirla.yedek_kontrol(_yedek(), {"urunler": 2}, SIMDI + timedelta(minutes=60))
    yedek = _yedek()
    yedek["alindi"] = "2026-11-15T12:00:00+03:00"
    assert not veritabani_sifirla.yedek_kontrol(yedek, {"urunler": 2}, datetime(2026, 11, 15, 9, tzinfo=timezone.utc))
    assert veritabani_sifirla.yedek_kontrol(_yedek(), {"urunler": 2}, SIMDI, 0)
    assert "gelecekte" in "\n".join(veritabani_sifirla.yedek_kontrol(_yedek(), {"urunler": 2}, SIMDI - timedelta(minutes=1)))


@pytest.mark.parametrize("icerik", [None, "{", "[]", '{"alindi":"bozuk"}'])
def test_dosya_hatasinda_baglanti_acilmaz(tmp_path, monkeypatch, icerik):
    yol = tmp_path / "yedek.json"
    if icerik is not None:
        yol.write_text(icerik, encoding="utf-8")
    def baglanma(*args):
        pytest.fail("Geçersiz dosyada bağlantı açılmamalı")
    monkeypatch.setattr(veritabani_sifirla, "_pg_baglan", baglanma)
    with pytest.raises(SystemExit):
        veritabani_sifirla.sifirla("kullanilmaz", str(yol), "deneme")


ADMIN = os.getenv("TEST_PG_ADMIN_URL", "")
postgres = pytest.mark.skipif(not ADMIN.startswith("postgres"), reason="TEST_PG_ADMIN_URL yok")


def _baglan(url):
    return _pg_baglan(_baglanti_bilgisi(url))


def _yonetici(*komutlar):
    con = _baglan(ADMIN)
    con.autocommit = True
    try:
        for komut in komutlar:
            con.cursor().execute(komut)
    finally:
        con.close()


@pytest.fixture
def gecici_pg():
    ek = secrets.token_hex(6)
    vt, geri, rol = f"sifirla_test_{ek}", f"yedek_test_{ek}", f"sifirla_rol_{ek}"
    acilanlar = []
    try:
        for ad in (vt, geri):
            _yonetici(f"CREATE DATABASE {ad}")
            acilanlar.append(ad)
        _yonetici(f"CREATE ROLE {rol} NOLOGIN")
        def url(ad):
            return urlunparse(urlparse(ADMIN)._replace(path=f"/{ad}"))
        yield url(vt), url(geri), vt, rol
    finally:
        for ad in reversed(acilanlar):
            _yonetici(f"DROP DATABASE IF EXISTS {ad} WITH (FORCE)")
        _yonetici(f"DROP ROLE IF EXISTS {rol}")


def _sayilar(url):
    con = _baglan(url)
    try:
        cur = con.cursor()
        sonuc = {}
        for t in yedek_al.tablolar(cur):
            cur.execute(f'SELECT COUNT(*) FROM public."{t}"')
            sonuc[t] = cur.fetchone()[0]
        return sonuc
    finally:
        con.close()


@postgres
def test_postgres_yedek_sifirla_geri_yukle(gecici_pg, tmp_path):
    url, geri_url, vt, rol = gecici_pg
    con = _baglan(url)
    try:
        cur = con.cursor()
        cur.execute("CREATE TABLE urunler (id BIGSERIAL PRIMARY KEY, ad TEXT NOT NULL)")
        cur.execute("CREATE TABLE bayiler (id INTEGER PRIMARY KEY, ad TEXT)")
        cur.execute("INSERT INTO urunler (ad) VALUES ('Un'), ('Şeker')")
        cur.execute("INSERT INTO bayiler VALUES (1, 'Bayi')")
        cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {rol}")
        # Tablo dışı sahiplik ve varsayılan yetkiler de rolün silinmesini engellememeli.
        cur.execute("CREATE SEQUENCE rol_sayaci")
        cur.execute(f"ALTER SEQUENCE rol_sayaci OWNER TO {rol}")
        cur.execute(f"ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO {rol}")
        con.commit()
    finally:
        con.close()
    yol = str(tmp_path / "yedek.json")
    sayilar = yedek_al.al(url, yol)
    assert sayilar == {"bayiler": 1, "urunler": 2}
    con = _baglan(url)
    try:
        con.cursor().execute("INSERT INTO urunler (ad) VALUES ('Yağ')")
        con.commit()
    finally:
        con.close()
    with pytest.raises(SystemExit, match="Satır sayısı farklı"):
        veritabani_sifirla.sifirla(url, yol, vt, rol=rol)
    assert _sayilar(url) == {"bayiler": 1, "urunler": 3}
    con = _baglan(url)
    try:
        cur = con.cursor()
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = ?", (rol,))
        assert cur.fetchone()
        cur.execute("DELETE FROM urunler WHERE ad = 'Yağ'")
        con.commit()
    finally:
        con.close()
    with pytest.raises(SystemExit, match="Onay yanlış"):
        veritabani_sifirla.sifirla(url, yol, "baska", rol=rol)
    assert _sayilar(url) == sayilar
    veritabani_sifirla.sifirla(url, yol, vt, rol=rol)
    assert _sayilar(url) == {}
    con = _baglan(url)
    try:
        cur = con.cursor()
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = ?", (rol,))
        assert cur.fetchone() is None
    finally:
        con.close()
    assert yedek_al.yukle(yol, geri_url) == sayilar
    assert _sayilar(geri_url) == sayilar
