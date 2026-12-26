"""Salt okuma: Tezgah asistaninin son Vapi gorusmeleri (tur, bitis nedeni, sure, maliyet, mesajlar) +
veritabanindaki son siparisler ve cagri kayitlari. Kullanim: python araclar/sesli/vapi_son_cagrilar.py [adet]"""
import os
import sys

import httpx

import ortak  # noqa: F401

from app.sesli.db import baglanti, satirlar

adet = int(sys.argv[1]) if len(sys.argv) > 1 else 3
b = {"Authorization": f"Bearer {os.environ['VAPI_API_KEY']}"}
with baglanti() as c:
    asistan = c.run("select vapi_asistan_id from firmalar where kisa_ad='ornek-gida'")[0][0]

r = httpx.get("https://api.vapi.ai/call", headers=b, params={"assistantId": asistan, "limit": adet}, timeout=30)
print("cagri listesi:", r.status_code)
for cg in r.json() if r.status_code == 200 else []:
    print(f"\n--- {cg.get('id')} tur={cg.get('type')} durum={cg.get('status')} bitis={cg.get('endedReason')} "
          f"maliyet={cg.get('cost')} basla={cg.get('startedAt')} bitti={cg.get('endedAt')}")
    for m in (cg.get("artifact") or {}).get("messages") or cg.get("messages") or []:
        rol = m.get("role")
        if rol in ("user", "bot", "assistant"):
            print(f"  {rol}: {(m.get('message') or m.get('content') or '')[:200]}")
        elif rol in ("tool_calls", "tool_call_result"):
            print(f"  {rol}: {str(m.get('toolCalls') or m.get('result') or m.get('name'))[:160]}")

r2 = httpx.get("https://api.vapi.ai/chat", headers=b, params={"assistantId": asistan, "limit": adet}, timeout=30)
print("\nsohbet listesi:", r2.status_code, str(r2.json())[:300] if r2.status_code != 200 else "")
if r2.status_code == 200:
    veri = r2.json()
    for ch in (veri.get("results") if isinstance(veri, dict) else veri) or []:
        print(f"\n--- sohbet {ch.get('id')} {ch.get('createdAt')}")
        for m in (ch.get("messages") or []) + (ch.get("output") or []):
            print(f"  {m.get('role')}: {str(m.get('content'))[:200]}")

with baglanti() as c:
    print("\nson siparisler:", satirlar(c, "select no, olusturma, toplam, cagri_id from siparisler order by id desc limit 3"))
    print("son cagri kayitlari:", satirlar(c, "select cagri_id, sure_sn, left(ozet, 150) as ozet from cagrilar order by id desc limit 3"))
