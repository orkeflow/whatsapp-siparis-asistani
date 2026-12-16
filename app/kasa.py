"""Gizli bilgileri (ör. Telegram bot anahtarı) veritabanında SIFRELEME_ANAHTARI ile şifreli tutar."""
from __future__ import annotations

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken


class Kasa:
    """Gizli alanları şifreler. Anahtar en az 32 karakterlik rastgele bir metin olmalı."""

    def __init__(self, anahtar: str):
        anahtar = (anahtar or "").strip()
        self._f = Fernet(base64.urlsafe_b64encode(hashlib.sha256(anahtar.encode()).digest())) if len(anahtar) >= 32 else None

    @property
    def hazir(self) -> bool:
        return self._f is not None

    def sifrele(self, veri: dict) -> str:
        return self._f.encrypt(json.dumps(veri, ensure_ascii=False).encode()).decode()

    def coz(self, sifreli: str) -> dict:
        try:
            return json.loads(self._f.decrypt(sifreli.encode()))
        except (InvalidToken, ValueError):
            return {}  # anahtar değiştiyse eski kayıt okunamaz; yeniden girilir
