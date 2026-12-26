"""Salt okuma: Vapi anahtari calisiyor mu? Anahtari basmaz; yalniz durum ve sayilari basar."""
import os

import httpx

import ortak  # noqa: F401

b = {"Authorization": f"Bearer {os.environ['VAPI_API_KEY']}"}
for yol in ("assistant", "phone-number", "tool"):
    r = httpx.get(f"https://api.vapi.ai/{yol}", headers=b, params={"limit": 100}, timeout=30)
    print(yol, r.status_code, len(r.json()) if r.status_code == 200 else r.text[:150])
