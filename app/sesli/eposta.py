"""Orkeflow'a giden uyari e-postasi (gorusme denetimi). Gmail API ile HTTPS uzerinden gider.

Railway'de disariya SMTP kapali oldugu icin SMTP kullanilmaz. Anahtarlar tanimli degilse ya da gonderim
basarisiz olursa yalniz kayda yazilir; asil is (siparis, cagri kaydi) bundan etkilenmez.
"""
import base64
import logging
import os
from email.headerregistry import Address
from email.message import EmailMessage

import httpx

log = logging.getLogger("tezgah.eposta")
TOKEN_ADRESI = "https://oauth2.googleapis.com/token"
GONDER_ADRESI = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
VARSAYILAN_ALICI = "info@orkeflow.com"


def _ayar() -> dict | None:
    a = {k: os.getenv(k, "") for k in ("GMAIL_ISTEMCI_ID", "GMAIL_ISTEMCI_SIRRI", "GMAIL_YENILEME_JETONU", "GMAIL_GONDEREN")}
    return a if all(a.values()) else None


def ileti(gonderen: str, alici: str, konu: str, metin: str) -> str:
    """Gmail'in istedigi base64 ham ileti."""
    m = EmailMessage()
    m["From"] = Address("Tezgah", addr_spec=gonderen)
    m["To"] = Address(addr_spec=alici)
    m["Subject"] = konu
    m.set_content(metin)
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


def gonder(konu: str, metin: str, alici: str | None = None) -> bool:
    a = _ayar()
    if not a:
        log.warning("eposta_ayarli_degil")
        return False
    alici = alici or os.getenv("TEZGAH_UYARI_EPOSTA") or VARSAYILAN_ALICI
    try:
        t = httpx.post(TOKEN_ADRESI, timeout=20, data={
            "client_id": a["GMAIL_ISTEMCI_ID"], "client_secret": a["GMAIL_ISTEMCI_SIRRI"],
            "refresh_token": a["GMAIL_YENILEME_JETONU"], "grant_type": "refresh_token"})
        t.raise_for_status()
        r = httpx.post(GONDER_ADRESI, timeout=20, headers={"Authorization": f"Bearer {t.json()['access_token']}"},
                       json={"raw": ileti(a["GMAIL_GONDEREN"], alici, konu, metin)})
        r.raise_for_status()
        return True
    except Exception as e:
        log.error("eposta_hatasi %s", type(e).__name__)
        return False
