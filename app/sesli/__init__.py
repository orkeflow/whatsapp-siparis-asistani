"""Tezgah Sesli Sipariş: telefon asistanının (Vapi) çağırdığı uçlar ve sesli sipariş paneli.

Ayrı veritabanı kullanır (TEZGAH_DATABASE_URL); Yazılı'nın tablolarına dokunmaz. Adres tanımlı değilse ya da veritabanı
kapalıysa yalnız bu bölüm çalışmaz, Yazılı etkilenmez."""
import logging

# Uygulamanın kök kaydı ayarlı değil: bu bölümün bilgi satırları (çağrı, sipariş, denetim) da sunucu kaydına düşsün
_log = logging.getLogger("tezgah")
if not _log.handlers:
    _log.addHandler(logging.StreamHandler())
    _log.handlers[0].setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    _log.setLevel(logging.INFO)
