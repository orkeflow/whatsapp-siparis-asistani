"""Veritabanının tam yedeği (Docker ve pg_dump gerekmez) ve yedeği boş bir veritabanına geri yükleme.

Yedek: public şemasındaki her tablonun CREATE komutu (sütunlar, birincil anahtar), satırları ve sıra sayaçları
tek JSON dosyasına yazılır. Canlıya her büyük değişiklikten önce alınır.

Kullanım:  python araclar/yedek_al.py al  <DATABASE_URL> <yedek.json>
           python araclar/yedek_al.py yukle <yedek.json> <BOS_DATABASE_URL>   (yalnız boş veritabanına; doluysa durur)
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.depo import _baglanti_bilgisi, _pg_baglan  # noqa: E402


def _yazi(x):
    if isinstance(x, Decimal):
        return {"$sayi": str(x)}
    if isinstance(x, (datetime, date)):
        return x.isoformat()
    return x


def _oku(x):
    return Decimal(x["$sayi"]) if isinstance(x, dict) and "$sayi" in x else x


def tablolar(cur) -> list[str]:
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY 1")
    return [r[0] for r in cur.fetchall()]


def al(url: str, cikti: str) -> dict:
    con = _pg_baglan(_baglanti_bilgisi(url))
    cur = con.cursor()
    yedek = {"alindi": datetime.now().isoformat(timespec="seconds"), "tablolar": {}}
    for t in tablolar(cur):
        cur.execute("SELECT column_name, data_type, is_nullable, column_default, numeric_precision, numeric_scale "
                    "FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ? ORDER BY ordinal_position", (t,))
        sutunlar = [dict(zip(("ad", "tur", "bos", "varsayilan", "hassasiyet", "olcek"), r)) for r in cur.fetchall()]
        cur.execute("SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                    "WHERE i.indrelid = ?::regclass AND i.indisprimary", (t,))
        pk = [r[0] for r in cur.fetchall()]
        cur.execute(f'SELECT * FROM "{t}"')
        satirlar = [[_yazi(x) for x in r] for r in cur.fetchall()]
        sayaclar = {}
        for s in sutunlar:
            if (s["varsayilan"] or "").startswith("nextval("):
                cur.execute(f"SELECT last_value FROM {s['varsayilan'].split(chr(39))[1]}")
                sayaclar[s["ad"]] = int(cur.fetchone()[0])
        yedek["tablolar"][t] = {"sutunlar": sutunlar, "pk": pk, "satirlar": satirlar, "sayaclar": sayaclar}
    con.close()
    Path(cikti).write_text(json.dumps(yedek, ensure_ascii=False), encoding="utf-8")
    return {t: len(v["satirlar"]) for t, v in yedek["tablolar"].items()}


def _sutun_tanimi(s: dict) -> str:
    if (s["varsayilan"] or "").startswith("nextval("):
        return f'"{s["ad"]}" BIGSERIAL'
    tur = {"numeric": f"NUMERIC({s['hassasiyet']},{s['olcek']})" if s["hassasiyet"] else "NUMERIC",
           "character varying": "TEXT"}.get(s["tur"], s["tur"].upper())
    v = f'"{s["ad"]}" {tur}'
    if s["bos"] == "NO":
        v += " NOT NULL"
    if s["varsayilan"]:
        v += f" DEFAULT {s['varsayilan']}"
    return v


def yukle(girdi: str, url: str) -> dict:
    yedek = json.loads(Path(girdi).read_text(encoding="utf-8"))
    con = _pg_baglan(_baglanti_bilgisi(url))
    cur = con.cursor()
    if tablolar(cur):
        raise SystemExit("Hedef veritabanı boş değil; yükleme yapılmadı.")
    sonuc = {}
    for t, v in yedek["tablolar"].items():
        tanim = [_sutun_tanimi(s) for s in v["sutunlar"]]
        if v["pk"]:
            tanim.append("PRIMARY KEY (" + ", ".join(f'"{p}"' for p in v["pk"]) + ")")
        cur.execute(f'CREATE TABLE "{t}" ({", ".join(tanim)})')
        adlar = [s["ad"] for s in v["sutunlar"]]
        for r in v["satirlar"]:
            cur.execute(f'INSERT INTO "{t}" ({", ".join(chr(34) + a + chr(34) for a in adlar)}) VALUES ({", ".join("?" * len(adlar))})',
                        tuple(_oku(x) for x in r))
        for sutun, deger in v["sayaclar"].items():
            cur.execute(f"SELECT setval(pg_get_serial_sequence('\"{t}\"', '{sutun}'), {max(deger, 1)})")
        sonuc[t] = len(v["satirlar"])
    con.commit()
    con.close()
    return sonuc


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("al", "yukle"):
        raise SystemExit(__doc__)
    print(json.dumps(al(sys.argv[2], sys.argv[3]) if sys.argv[1] == "al" else yukle(sys.argv[2], sys.argv[3]), ensure_ascii=False))
