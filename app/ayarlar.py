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
    # Çok firmalı canlı: tabloları ve RLS'i kuran yönetici bağlantısı. DATABASE_URL ise RLS'e tabi uygulama rolüdür
    # (rol yoksa açılışta bu adresteki kullanıcı adı ve şifreyle oluşturulur).
    DATABASE_ADMIN_URL: str = field(default_factory=lambda: _e("DATABASE_ADMIN_URL"))
    # evet: gerçek müşteriler (her firma ayrı veri, e-posta ile giriş, /yonetim). Boş: demo ve deneme (tek firma)
    COK_FIRMA: bool = field(default_factory=lambda: _e("COK_FIRMA", "hayir").lower() in ("evet", "1", "true"))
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
    # Çok firmalı: Orkeflow yöneticisinin e-postası (ilk açılışta PANEL_SIFRE ile hesabı oluşturulur),
    # oturum imza anahtarı (en az 32 karakter) ve e-postalardaki giriş adresi
    YONETICI_EPOSTA: str = field(default_factory=lambda: _e("YONETICI_EPOSTA").lower())
    OTURUM_ANAHTARI: str = field(default_factory=lambda: _e("OTURUM_ANAHTARI"))
    PANEL_ADRESI: str = field(default_factory=lambda: _e("PANEL_ADRESI").rstrip("/"))
    # Botların ve Kapso'nun mesaj yolladığı adres. Boşsa PANEL_ADRESI. Panel yeni bir alan adına taşınınca eskisi buraya
    # yazılır ki bağlı botlar yeniden kurulmasın.
    WEBHOOK_ADRESI: str = field(default_factory=lambda: _e("WEBHOOK_ADRESI").rstrip("/"))
    # tezgah.orkeflow.com'daki Cloudflare kapısının (kapi/) sırrı, en az 32 karakter. Boşsa kapı tanınmaz.
    KAPI_SIRRI: str = field(default_factory=lambda: _e("KAPI_SIRRI"))
    # Geçici şifre e-postası (Gmail API; gönderim izni olan hesabın OAuth bilgileri)
    GMAIL_ISTEMCI_ID: str = field(default_factory=lambda: _e("GMAIL_ISTEMCI_ID"))
    GMAIL_ISTEMCI_SIRRI: str = field(default_factory=lambda: _e("GMAIL_ISTEMCI_SIRRI"))
    GMAIL_YENILEME_JETONU: str = field(default_factory=lambda: _e("GMAIL_YENILEME_JETONU"))
    GMAIL_GONDEREN: str = field(default_factory=lambda: _e("GMAIL_GONDEREN"))
    # Herkese açık demo (ayrı Railway projesinde, WhatsApp anahtarı olmadan çalışır)
    DEMO_MODU: bool = field(default_factory=lambda: _e("DEMO_MODU", "hayir").lower() in ("evet", "1", "true"))
    TEST_UCU_ACIK: bool = field(default_factory=lambda: _e("TEST_UCU_ACIK", "hayir").lower() in ("evet", "1", "true"))
    # Orkeflow yöneticisine şifreden sonra doğrulama uygulaması kodu sorulsun mu (kapalı: yalnız e-posta + şifre)
    IKI_ASAMA: bool = field(default_factory=lambda: _e("IKI_ASAMA", "hayir").lower() in ("evet", "1", "true"))

    # Yapay zeka (OpenAI): bayi mesajını anlar. Anahtar yoksa ya da YAPAY_ZEKA=kapali ise yalnız kural yolu çalışır.
    # Herkese açık demoda varsayılan kapalı (YAPAY_ZEKA=acik yazılırsa açılır).
    OPENAI_API_KEY: str = field(default_factory=lambda: _e("OPENAI_API_KEY"))
    OPENAI_MODEL: str = field(default_factory=lambda: _e("OPENAI_MODEL", "gpt-5.4-mini"))
    YAPAY_ZEKA: str = field(default_factory=lambda: _e("YAPAY_ZEKA").lower())
    # Ürün araması: büyük listede yapay zekaya yalnız mesaja yakın ürünler gider; anlam benzerliği için gömme modeli.
    # Yapay zeka açıkken varsayılan açık; URUN_ARAMA=kapali yazılırsa yalnız yazım benzerliği kalır.
    URUN_ARAMA: str = field(default_factory=lambda: _e("URUN_ARAMA").lower())
    OPENAI_GOMME_MODELI: str = field(default_factory=lambda: _e("OPENAI_GOMME_MODELI", "text-embedding-3-small"))

    # Teknisyen haberleri (2026-12-21'den beri Telegram yok): Orkeflow sahibinin mail adresi. Doluysa ve Gmail
    # izni tanımlıysa hata haberi WhatsApp yerine bu adrese mail olur; boşsa eski WhatsApp bildirimi sürer.
    SAHIP_EPOSTA: str = field(default_factory=lambda: _e("SAHIP_EPOSTA"))

    # Telegram bot anahtarlarını veritabanında şifreler. En az 32 karakter, rastgele; değişirse eski kayıtlar okunamaz.
    SIFRELEME_ANAHTARI: str = field(default_factory=lambda: _e("SIFRELEME_ANAHTARI"))

    # Orkeflow Bot Manager iç kapısı (/ic/bot-yoneticisi/...). Boşsa ya da 32 karakterden kısaysa kapı kapalıdır (404).
    BOT_YONETICISI_ANAHTARI: str = field(default_factory=lambda: _e("BOT_YONETICISI_ANAHTARI"))

    @property
    def yapay_zeka_acik(self) -> bool:
        if not self.OPENAI_API_KEY or self.YAPAY_ZEKA == "kapali":
            return False
        return self.YAPAY_ZEKA == "acik" or not self.DEMO_MODU

    @property
    def anlam_aramasi_acik(self) -> bool:
        return self.yapay_zeka_acik and self.URUN_ARAMA != "kapali"

    @property
    def teknisyen_bildirim_hazir(self) -> bool:
        return bool(self.SAHIP_EPOSTA and self.GMAIL_ISTEMCI_ID and self.GMAIL_ISTEMCI_SIRRI
                    and self.GMAIL_YENILEME_JETONU and self.GMAIL_GONDEREN)

    @property
    def whatsapp_hazir(self) -> bool:
        if self.GONDERIM_YOLU == "kapso":
            return bool(self.KAPSO_API_KEY and self.KAPSO_PHONE_NUMBER_ID)
        return bool(self.WHATSAPP_TOKEN and self.WHATSAPP_PHONE_NUMBER_ID)
