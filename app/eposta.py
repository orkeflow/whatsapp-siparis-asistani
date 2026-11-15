"""Müşteriye giriş bilgisi e-postası. Gmail API ile gider (HTTPS).

Railway Hobby planında dışarıya SMTP kapalı olduğu için doğrudan SMTP kullanılmaz. Anahtarlar
tanımlı değilse ya da gönderim başarısız olursa geçici şifre yönetim ekranında bir kez gösterilir.
"""
from __future__ import annotations

import base64
from email.headerregistry import Address
from email.message import EmailMessage

import httpx

TOKEN_ADRESI = "https://oauth2.googleapis.com/token"
GONDER_ADRESI = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


class EpostaHatasi(Exception):
    pass


class Postane:
    def __init__(self, ayar):
        self.ayar = ayar

    @property
    def hazir(self) -> bool:
        a = self.ayar
        return bool(a.GMAIL_ISTEMCI_ID and a.GMAIL_ISTEMCI_SIRRI and a.GMAIL_YENILEME_JETONU and a.GMAIL_GONDEREN)

    def _erisim_jetonu(self) -> str:
        r = httpx.post(TOKEN_ADRESI, timeout=20, data={
            "client_id": self.ayar.GMAIL_ISTEMCI_ID, "client_secret": self.ayar.GMAIL_ISTEMCI_SIRRI,
            "refresh_token": self.ayar.GMAIL_YENILEME_JETONU, "grant_type": "refresh_token"})
        if r.status_code >= 300:
            raise EpostaHatasi(f"Gmail oturumu yenilenemedi ({r.status_code})")
        return r.json()["access_token"]

    def gonder(self, alici: str, konu: str, metin: str) -> None:
        if not self.hazir:
            raise EpostaHatasi("E-posta gönderimi kurulmadı")
        m = EmailMessage()
        m["From"] = Address("Orkeflow", addr_spec=self.ayar.GMAIL_GONDEREN)
        m["To"] = Address(addr_spec=alici)  # geçersiz adres ya da başlık enjeksiyonu burada hata verir
        m["Subject"] = konu
        m.set_content(metin)
        ham = base64.urlsafe_b64encode(m.as_bytes()).decode()
        r = httpx.post(GONDER_ADRESI, timeout=20, headers={"Authorization": f"Bearer {self._erisim_jetonu()}"}, json={"raw": ham})
        if r.status_code >= 300:
            raise EpostaHatasi(f"Gmail gönderemedi ({r.status_code}): {r.text[:200]}")


def giris_bilgisi_metni(ad: str, firma_adi: str, eposta: str, sifre: str, adres: str, gun: int, yeni_hesap: bool) -> tuple[str, str]:
    """(konu, metin)"""
    hitap = f"Merhaba {ad}," if ad else "Merhaba,"
    if yeni_hesap:
        konu = f"{firma_adi} sipariş paneliniz hazır"
        giris = f"{firma_adi} için WhatsApp sipariş paneliniz hazır."
    else:
        konu = f"{firma_adi} sipariş paneli: yeni geçici şifreniz"
        giris = f"{firma_adi} sipariş paneli için şifreniz sıfırlandı."
    metin = (f"{hitap}\n\n{giris} Aşağıdaki bilgilerle giriş yapabilirsiniz.\n\n"
             f"Giriş adresi: {adres}/giris\nE-posta: {eposta}\nGeçici şifre: {sifre}\n\n"
             f"Bu şifre {gun} gün geçerlidir. İlk girişte kendi şifrenizi belirlemeniz istenecek.\n"
             "Bu e-postayı siz istemediyseniz bize haber verin.\n\nOrkeflow")
    return konu, metin
