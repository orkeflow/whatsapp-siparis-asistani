import pytest


@pytest.fixture(autouse=True)
def _yapay_zeka_kapali(monkeypatch):
    # .env'deki gerçek OpenAI anahtarı testlerde kullanılmasın (ağa çıkmasın, ücret yazmasın)
    monkeypatch.setenv("OPENAI_API_KEY", "")
    # teknisyen testlerde sahibe mail atmasın (gerekirse test kendi sahte kanalını takar)
    monkeypatch.setenv("SAHIP_EPOSTA", "")
    # .env'deki DATABASE_URL CANLI veritabanıdır: hiçbir test ona bağlanmasın (test kendi adresini verir)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("DATABASE_ADMIN_URL", "")
