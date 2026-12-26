"""sema/*.sql dosyalarini sirayla uygular (hepsi 'if not exists', tekrar kosmak guvenli)."""
import ortak  # noqa: F401

from app.sesli.db import baglanti

for dosya in sorted((ortak.PROJE / "app" / "sesli" / "sema").glob("*.sql")):
    metin = "\n".join(s for s in dosya.read_text(encoding="utf-8").splitlines() if not s.strip().startswith("--"))
    with baglanti() as c:
        for komut in (k.strip() for k in metin.split(";")):
            if komut:
                c.run(komut)
    print("uygulandi:", dosya.name)
