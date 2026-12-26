"""Metni anlam vektorune cevirir (OpenAI text-embedding-3-small, 1536 boyut)."""
import os

import httpx

MODEL = "text-embedding-3-small"
_istemci = httpx.Client(timeout=15)


def vektorler(metinler: list[str]) -> list[list[float]]:
    cevap = _istemci.post(
        "https://api.openai.com/v1/embeddings",
        headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
        json={"model": MODEL, "input": metinler},
    )
    cevap.raise_for_status()
    veri = sorted(cevap.json()["data"], key=lambda d: d["index"])
    return [d["embedding"] for d in veri]


def vektor(metin: str) -> list[float]:
    return vektorler([metin])[0]


def sql_bicimi(v: list[float]) -> str:
    """pg8000 icin vector degismezi: '[0.1,0.2,...]' (sorguda ::vector ile kullanilir)."""
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"
