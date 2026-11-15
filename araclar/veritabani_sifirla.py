"""Yedeği doğrulanmış Postgres veritabanını çok firmalı başlangıç için boşaltır.

Yedek dosyası güncel olmalı, bütün tablo ve satır sayıları tutmalı, veritabanı adı elle onaylanmalıdır.
Tablolar ve uygulama rolü tek işlemde kaldırılır. Hata olursa bütün işlem geri alınır.
Çalıştırmadan önce uygulamayı durdurun; işlem sırasında yeni tablo oluşturulmamalıdır.

Kullanım: python araclar/veritabani_sifirla.py <ADMIN_DATABASE_URL> --yedek <yedek.json> --onay <veritabani_adi> [--max-yas-dk 60]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.depo import _baglanti_bilgisi, _pg_baglan  # noqa: E402
from araclar.yedek_al import tablolar  # noqa: E402


def yedek_dosya_kontrol(yedek: dict, simdi: datetime, max_yas_dk: int = 60) -> list[str]:
    sorunlar = []
    if max_yas_dk <= 0:
        sorunlar.append("En fazla yedek yaşı pozitif olmalı.")
    if not isinstance(yedek, dict):
        return sorunlar + ["Yedek bir JSON nesnesi olmalı."]
    try:
        alindi = datetime.fromisoformat(yedek["alindi"])
        yas = simdi.astimezone() - alindi.astimezone()
        if yas < timedelta(0):
            sorunlar.append("Yedek tarihi gelecekte; saatleri kontrol edin.")
        elif yas > timedelta(minutes=max_yas_dk):
            sorunlar.append(f"Yedek eski: {max_yas_dk} dakika sınırı aşıldı.")
    except (KeyError, TypeError, ValueError, OverflowError):
        sorunlar.append("Yedek alındı tarihi (alindi) eksik ya da geçersiz.")
    kayitlar = yedek.get("tablolar")
    if not isinstance(kayitlar, dict):
        return sorunlar + ["Yedek tablo listesi eksik ya da geçersiz."]
    for ad, veri in kayitlar.items():
        if not isinstance(veri, dict) or not isinstance(veri.get("satirlar"), list):
            sorunlar.append(f"Yedek satır listesi geçersiz: {ad}.")
    return sorunlar


def yedek_kontrol(yedek: dict, simdiki: dict[str, int], simdi: datetime, max_yas_dk: int = 60) -> list[str]:
    sorunlar = yedek_dosya_kontrol(yedek, simdi, max_yas_dk)
    if sorunlar:
        return sorunlar
    kayitlar = yedek["tablolar"]
    for ad in sorted(set(kayitlar) | set(simdiki)):
        if ad not in kayitlar:
            sorunlar.append(f"Fazladan tablo: {ad} (şimdi {simdiki[ad]} satır, yedekte yok).")
        elif ad not in simdiki:
            sorunlar.append(f"Eksik tablo: {ad} (yedekte var, şimdi yok).")
        else:
            veri = kayitlar[ad]
            if len(veri["satirlar"]) != simdiki[ad]:
                sorunlar.append(f"Satır sayısı farklı: {ad} (yedek {len(veri['satirlar'])}, şimdi {simdiki[ad]}).")
    return sorunlar


def onay_kontrol(onay: str, veritabani: str) -> list[str]:
    return [] if onay == veritabani else [f"Onay yanlış: --onay değeri veritabanı adıyla aynı olmalı ({veritabani})."]


def _ad(ad: str) -> str:
    return '"' + ad.replace('"', '""') + '"'


def sifirla(url: str, yedek_yolu: str, onay: str, max_yas_dk: int = 60, rol: str = "siparis_uygulama") -> None:
    try:
        yedek = json.loads(Path(yedek_yolu).read_text(encoding="utf-8"))
    except (OSError, ValueError) as hata:
        raise SystemExit("Yedek dosyası okunamadı ya da geçerli JSON değil.") from hata
    # Dosya hatalarında bağlantı bile açılmaz. Tablo farkları bağlantı içinde denetlenir.
    sorunlar = yedek_dosya_kontrol(yedek, datetime.now(), max_yas_dk)
    if sorunlar:
        raise SystemExit("\n".join(sorunlar))
    con = _pg_baglan(_baglanti_bilgisi(url))
    try:
        cur = con.cursor()
        cur.execute("SELECT current_database(), current_user")
        veritabani, kullanici = cur.fetchone()
        sorunlar = onay_kontrol(onay, veritabani)
        if rol == kullanici:
            sorunlar.append("Uygulama rolüyle sıfırlama yapılamaz; yönetici bağlantısı kullanın.")
        if sorunlar:
            raise SystemExit("\n".join(sorunlar))
        adlar = tablolar(cur)
        if adlar:
            cur.execute("LOCK TABLE " + ", ".join('public.' + _ad(t) for t in adlar) + " IN ACCESS EXCLUSIVE MODE")
        simdiki = {}
        for t in adlar:
            cur.execute(f'SELECT COUNT(*) FROM public.{_ad(t)}')
            simdiki[t] = cur.fetchone()[0]
        sorunlar = yedek_kontrol(yedek, simdiki, datetime.now(), max_yas_dk)
        if tablolar(cur) != adlar:
            sorunlar.append("Tablo listesi işlem sırasında değişti; yeniden yedek alın.")
        if sorunlar:
            raise SystemExit("\n".join(sorunlar))
        print("Silinecek public tabloları:")
        for t, sayi in simdiki.items():
            print(f"  {t}: {sayi} satır")
        if adlar:
            cur.execute("DROP TABLE " + ", ".join('public.' + _ad(t) for t in adlar) + " CASCADE")
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = ?", (rol,))
        if cur.fetchone():
            cur.execute(f"REASSIGN OWNED BY {_ad(rol)} TO {_ad(kullanici)}")
            cur.execute(f"DROP OWNED BY {_ad(rol)}")
            cur.execute(f"DROP ROLE {_ad(rol)}")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    print("Veritabanı sıfırlandı; public tabloları ve uygulama rolü kaldırıldı.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("url", metavar="ADMIN_DATABASE_URL")
    p.add_argument("--yedek", required=True)
    p.add_argument("--onay", required=True)
    p.add_argument("--max-yas-dk", type=int, default=60)
    a = p.parse_args()
    try:
        sifirla(a.url, a.yedek, a.onay, a.max_yas_dk)
    except SystemExit:
        raise
    except Exception:
        raise SystemExit("Sıfırlama başarısız; işlem geri alındı. Yönetici yetkisini ve rol bağımlılıklarını kontrol edin.")
