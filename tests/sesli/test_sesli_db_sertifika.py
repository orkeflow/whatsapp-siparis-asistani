"""Veritabani TLS ayari (2026-12-13).

Railway 2026-12-12'de Postgres'e guvenlik guncellemesi yapti ve sunucu sertifikasini yeniden uretti. Eskiden
tam o sunucu sertifikasini sabitliyorduk; yenisi gelince sunucu veritabanina baglanamadi (SSLCertVerificationError).
Artik sertifikayi imzalayan kok sabit, sunucu adi da denetleniyor: sunucu sertifikasi yenilense de baglanti kopmaz."""
import ssl

from app.sesli import db


def test_sabit_sertifika_kendinden_imzali_kok():
    b = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    b.load_verify_locations(cafile=str(db.SERTIFIKA))
    kokler = b.get_ca_certs()
    assert len(kokler) == 1, "dosyada tam bir kok sertifika olmali"
    assert kokler[0]["subject"] == kokler[0]["issuer"], "sunucu sertifikasi degil, onu imzalayan kok sabitlenmeli"


def test_sunucu_adi_denetlenir(monkeypatch):
    monkeypatch.delenv("TEZGAH_DB_SSL", raising=False)
    b = db._ssl_baglami()
    assert b.check_hostname is True
    assert b.verify_mode == ssl.CERT_REQUIRED


def test_siki_denetim_kapatilir(monkeypatch):
    # Railway'in kokunde "key usage" alani yok. Python 3.13+ varsayilan baglami siki denetimle (VERIFY_X509_STRICT)
    # gelir ve bu koku reddeder: "CA cert does not include key usage extension". Surum yukselince kopmasin.
    monkeypatch.delenv("TEZGAH_DB_SSL", raising=False)
    asil = ssl.create_default_context

    def siki_varsayilan(*a, **k):
        b = asil(*a, **k)
        b.verify_flags |= ssl.VERIFY_X509_STRICT
        return b

    monkeypatch.setattr(db.ssl, "create_default_context", siki_varsayilan)
    assert not db._ssl_baglami().verify_flags & ssl.VERIFY_X509_STRICT


def test_ssl_kapali_yalniz_yerel_deneme(monkeypatch):
    monkeypatch.setenv("TEZGAH_DB_SSL", "kapali")
    assert db._ssl_baglami() is None
