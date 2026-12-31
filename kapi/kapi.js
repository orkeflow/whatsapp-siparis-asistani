// tezgah.orkeflow.com kapısı: gelen isteği Tezgah sunucusuna (Railway) iletir, cevabı olduğu gibi döndürür.
// Neden var: *.orkeflow.com Railway'de örnek sitelerin servisine kayıtlı, Railway aynı alanda ikinci bir alt adresi kabul etmiyor.

// Makinelerin uçları: botlar, telefon hattı ve Manager doğrudan Railway adresine yazar, buradan geçmez.
const KAPALI = ["/webhook", "/ic", "/vapi", "/f", "/test"];

const sayfa = (durum, metin) => new Response(
  `<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Tezgah</title>` +
  `<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#F5F3EE;color:#111;font:18px/1.5 system-ui,sans-serif"><p>${metin}</p>`,
  { status: durum, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });

export default {
  async fetch(istek, ortam) {
    const url = new URL(istek.url);
    if (url.protocol === "http:") {
      url.protocol = "https:";
      return Response.redirect(url.href, 301);
    }
    if (KAPALI.some(y => url.pathname === y || url.pathname.startsWith(y + "/"))) return sayfa(404, "Bu sayfa yok.");
    // sırsız kapı tanınmaz: sunucu isteği eski adresten gelmiş sayıp buraya geri yollar, döngü olur
    if (!ortam.KAPI_SIRRI) return sayfa(503, "Tezgah şu an açılamıyor. Birazdan yeniden deneyin.");

    const giden = new Request(ortam.HEDEF + url.pathname + url.search, istek);
    // ziyaretçinin kendi yazdığı değer her zaman ezilir
    giden.headers.set("X-Tezgah-Kapi", ortam.KAPI_SIRRI);
    giden.headers.set("X-Tezgah-Istemci", istek.headers.get("CF-Connecting-IP") || "");

    // Excel ve PDF'ler firmaya özeldir, Cloudflare bu uzantıları kendiliğinden saklayabilir: yalnız /varlik saklanır
    const secenek = { redirect: "manual" };
    if (!url.pathname.startsWith("/varlik/")) secenek.cache = "no-store";
    let cevap;
    try {
      cevap = await fetch(giden, secenek);
    } catch {
      return sayfa(502, "Tezgah şu an açılamıyor. Birazdan yeniden deneyin.");
    }
    const yer = cevap.headers.get("Location");
    if (!yer?.startsWith(ortam.HEDEF)) return cevap;
    cevap = new Response(cevap.body, cevap);
    cevap.headers.set("Location", url.origin + yer.slice(ortam.HEDEF.length));
    return cevap;
  },
};
