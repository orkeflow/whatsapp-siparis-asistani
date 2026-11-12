"""Ortam değişkenleri. Anahtarların hepsi .env'den (canlıda Railway değişkenlerinden) gelir."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _e(ad: str, varsayilan: str = "") -> str:
    return os.getenv(ad, varsayilan).strip()


@dataclass
class Ayar:
    DATABASE_URL: str = field(default_factory=lambda: _e("DATABASE_URL", "sqlite:///yerel.db"))
    SAAT_DILIMI: str = field(default_factory=lambda: _e("SAAT_DILIMI", "Europe/Istanbul"))

    # WhatsApp (Meta Cloud API)
    WHATSAPP_TOKEN: str = field(default_factory=lambda: _e("WHATSAPP_TOKEN"))
    WHATSAPP_PHONE_NUMBER_ID: str = field(default_factory=lambda: _e("WHATSAPP_PHONE_NUMBER_ID"))
    WHATSAPP_VERIFY_TOKEN: str = field(default_factory=lambda: _e("WHATSAPP_VERIFY_TOKEN"))
    WHATSAPP_APP_SECRET: str = field(default_factory=lambda: _e("WHATSAPP_APP_SECRET"))
    WHATSAPP_API_SURUM: str = field(default_factory=lambda: _e("WHATSAPP_API_SURUM", "v21.0"))

    GONDERIM_YOLU: str = field(default_factory=lambda: _e("GONDERIM_YOLU", "meta"))  # meta | kapso

    # Kapso (Meta'nın resmi WhatsApp altyapısı üzerinde aracı; deneme numarası + müşteri bağlantı linki)
    KAPSO_API_KEY: str = field(default_factory=lambda: _e("KAPSO_API_KEY"))
    KAPSO_PHONE_NUMBER_ID: str = field(default_factory=lambda: _e("KAPSO_PHONE_NUMBER_ID"))
    KAPSO_WEBHOOK_SECRET: str = field(default_factory=lambda: _e("KAPSO_WEBHOOK_SECRET"))

    # Panel ve bildirim
    PANEL_SIFRE: str = field(default_factory=lambda: _e("PANEL_SIFRE"))        # yönetici (sen)
    MUSTERI_SIFRE: str = field(default_factory=lambda: _e("MUSTERI_SIFRE"))    # müşteri (toptancı)
    YONETICI_TELEFON: str = field(default_factory=lambda: _e("YONETICI_TELEFON"))
    # Herkese açık demo (ayrı Railway projesinde, WhatsApp anahtarı olmadan çalışır)
    DEMO_MODU: bool = field(default_factory=lambda: _e("DEMO_MODU", "hayir").lower() in ("evet", "1", "true"))
    TEST_UCU_ACIK: bool = field(default_factory=lambda: _e("TEST_UCU_ACIK", "hayir").lower() in ("evet", "1", "true"))

    # Yapay zeka (OpenAI): bayi mesajını anlar. Anahtar yoksa ya da YAPAY_ZEKA=kapali ise yalnız kural yolu çalışır.
    # Herkese açık demoda varsayılan kapalı (YAPAY_ZEKA=acik yazılırsa açılır).
    OPENAI_API_KEY: str = field(default_factory=lambda: _e("OPENAI_API_KEY"))
    OPENAI_MODEL: str = field(default_factory=lambda: _e("OPENAI_MODEL", "gpt-5.4-mini"))
    YAPAY_ZEKA: str = field(default_factory=lambda: _e("YAPAY_ZEKA").lower())

    # Muhasebe programı anahtarlarını veritabanında şifreler. En az 32 karakter, rastgele; değişirse eski kayıtlar okunamaz.
    SIFRELEME_ANAHTARI: str = field(default_factory=lambda: _e("SIFRELEME_ANAHTARI"))

    @property
    def yapay_zeka_acik(self) -> bool:
        if not self.OPENAI_API_KEY or self.YAPAY_ZEKA == "kapali":
            return False
        return self.YAPAY_ZEKA == "acik" or not self.DEMO_MODU

    @property
    def whatsapp_hazir(self) -> bool:
        if self.GONDERIM_YOLU == "kapso":
            return bool(self.KAPSO_API_KEY and self.KAPSO_PHONE_NUMBER_ID)
        return bool(self.WHATSAPP_TOKEN and self.WHATSAPP_PHONE_NUMBER_ID)
