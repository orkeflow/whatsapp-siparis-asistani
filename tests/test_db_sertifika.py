"""Veritabanı TLS ayarı (güvenlik taraması F-1dc6b860f8, 2026-12-17).

Railway'in genel kapısına (ör. yerelden yedek alırken) bağlanırken sertifika denetlenmiyordu: araya giren biri
kendini veritabanı gibi gösterebilirdi. Artık Railway Postgres'in kökü sabit, sunucu adı da denetleniyor (Tezgah
Sesli Sipariş ile aynı sunucu, aynı kök). Sunucu sertifikasının kendisi sabitlenmez: Railway onu yeniler."""
import ssl

import pytest

from app import depo


@pytest.fixture
def yakala(monkeypatch):
    gelen = {}
    monkeypatch.setattr(depo.pg8000.dbapi, "connect", lambda **k: gelen.update(k) or "baglanti")
    return gelen


def _bilgi(host):
    return dict(user="u", password="p", host=host, port=5432, database="railway")


def test_genel_kapida_sertifika_ve_sunucu_adi_denetlenir(yakala):
    depo._pg_baglan(_bilgi("interchange.proxy.rlwy.net"))
    b = yakala["ssl_context"]
    assert b.verify_mode == ssl.CERT_REQUIRED and b.check_hostname is True


def test_yalniz_railway_koku_kabul_edilir(yakala):
    depo._pg_baglan(_bilgi("interchange.proxy.rlwy.net"))
    kokler = yakala["ssl_context"].get_ca_certs()
    assert len(kokler) == 1 and kokler[0]["subject"] == kokler[0]["issuer"]  # tek, kendinden imzalı kök


def test_railway_kokunun_eksik_alani_reddedilmez(yakala):
    # kökte "key usage" alanı yok; Python 3.13+ sıkı denetimi (VERIFY_X509_STRICT) onu reddeder
    depo._pg_baglan(_bilgi("interchange.proxy.rlwy.net"))
    assert not yakala["ssl_context"].verify_flags & ssl.VERIFY_X509_STRICT


def test_ic_agda_tls_yok(yakala):
    depo._pg_baglan(_bilgi("postgres.railway.internal"))
    assert yakala["ssl_context"] is None
