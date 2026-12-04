import pytest


@pytest.fixture(autouse=True)
def _yapay_zeka_kapali(monkeypatch):
    # .env'deki gerçek OpenAI anahtarı testlerde kullanılmasın (ağa çıkmasın, ücret yazmasın)
    monkeypatch.setenv("OPENAI_API_KEY", "")
    # teknisyen testlerde Telegram'a gitmesin (gerekirse test kendi sahte Telegram'ını takar)
    monkeypatch.setenv("TEKNISYEN_TELEGRAM_TOKEN", "")
    monkeypatch.setenv("TEKNISYEN_TELEGRAM_SOHBET", "")
    # .env'deki DATABASE_URL CANLI veritabanıdır: hiçbir test ona bağlanmasın (test kendi adresini verir)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("DATABASE_ADMIN_URL", "")
