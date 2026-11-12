import pytest


@pytest.fixture(autouse=True)
def _yapay_zeka_kapali(monkeypatch):
    # .env'deki gerçek OpenAI anahtarı testlerde kullanılmasın (ağa çıkmasın, ücret yazmasın)
    monkeypatch.setenv("OPENAI_API_KEY", "")
