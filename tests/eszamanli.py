"""Gövdesi bekletilen eşzamanlı istekler (güvenlik taraması X-e23664ac52 / X-29c2bfbd05).

Saldırgan çok sayıda bağlantı açar, başlıkları gönderir, gövdeyi tutar; sunucu her birinde deneme sınırını
gövdeyi beklemeden önce denetlerse hepsi geçer. Sonra bütün gövdeleri birden bırakır. Bu yardımcı aynı şeyi
uygulamaya doğrudan (ASGI) yapar ve her isteğin durum kodunu döner."""
import asyncio


async def _tek(app, yol, govde, baslik, kapi):
    verildi = False

    async def receive():
        nonlocal verildi
        if not verildi:
            await kapi.wait()
            verildi = True
            return {"type": "http.request", "body": govde, "more_body": False}
        await asyncio.sleep(3600)  # bağlantı açık kalır

    durum = {}

    async def send(mesaj):
        if mesaj["type"] == "http.response.start":
            durum["kod"] = mesaj["status"]

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "https",
             "path": yol, "raw_path": yol.encode(), "query_string": b"", "root_path": "",
             "headers": [(b"host", b"test"), (b"content-type", b"application/x-www-form-urlencoded"),
                         (b"content-length", str(len(govde)).encode())] + baslik,
             "client": ("127.0.0.1", 50000), "server": ("test", 443)}
    await app(scope, receive, send)
    return durum.get("kod")


def gecikmeli_istekler(app, yol: str, govdeler: list[bytes], cerez: str = "") -> list[int]:
    """Bütün istekler gövdeyi beklerken başlar, gövdeler birlikte bırakılır."""
    baslik = [(b"cookie", cerez.encode())] if cerez else []

    async def hepsi():
        kapi = asyncio.Event()
        gorevler = [asyncio.create_task(_tek(app, yol, g, baslik, kapi)) for g in govdeler]
        await asyncio.sleep(0.3)  # hepsi sınır denetimine (eskiden gövdeden önceydi) ulaşsın
        kapi.set()
        return await asyncio.wait_for(asyncio.gather(*gorevler), timeout=30)

    return asyncio.run(hepsi())
