// node --test kapi/kapi.test.mjs
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import kapi from "./kapi.js";

const HEDEF = "https://eski.up.railway.app", SIR = "k".repeat(40), YENI = "https://tezgah.orkeflow.com";
const asil = globalThis.fetch;
afterEach(() => { globalThis.fetch = asil; });

async function gec(yol, { istek = {}, cevap = () => new Response("tamam"), ortam = {} } = {}) {
  const giden = [];
  globalThis.fetch = async (i, s) => { giden.push({ i, s }); return cevap(); };
  const r = await kapi.fetch(new Request(yol.startsWith("http") ? yol : YENI + yol, istek), { HEDEF, KAPI_SIRRI: SIR, ...ortam });
  return { r, giden: giden[0], sayi: giden.length };
}

test("yol, sorgu, yöntem, gövde ve çerez aynen gider", async () => {
  const { r, giden } = await gec("/giris?a=1", { istek: { method: "POST", body: "eposta=x", headers: { Cookie: "siparis_oturum=abc" } } });
  assert.equal(giden.i.url, HEDEF + "/giris?a=1");
  assert.equal(giden.i.method, "POST");
  assert.equal(await giden.i.text(), "eposta=x");
  assert.equal(giden.i.headers.get("cookie"), "siparis_oturum=abc");
  assert.equal(giden.s.redirect, "manual");
  assert.equal(await r.text(), "tamam");
});

test("sır ve gerçek adres yazılır, ziyaretçinin yazdığı ezilir", async () => {
  const { giden } = await gec("/giris", { istek: { headers: { "CF-Connecting-IP": "203.0.113.7", "X-Tezgah-Istemci": "1.1.1.1", "X-Tezgah-Kapi": "sahte" } } });
  assert.equal(giden.i.headers.get("x-tezgah-kapi"), SIR);
  assert.equal(giden.i.headers.get("x-tezgah-istemci"), "203.0.113.7");
});

test("yalnız /varlik önbelleğe girebilir", async () => {
  for (const yol of ["/", "/giris", "/panel/siparisler.xlsx", "/panel/siparis/SP-1.pdf"]) assert.equal((await gec(yol)).giden.s.cache, "no-store", yol);
  assert.equal((await gec("/varlik/v-1/panel/tema.css")).giden.s.cache, undefined);
});

test("makine uçları iletilmez, benzer adlı sayfalar iletilir", async () => {
  for (const yol of ["/webhook/telegram/x", "/ic/bot-yoneticisi/firma/a", "/vapi/a", "/f/a/arac/b", "/test"]) {
    const { r, sayi } = await gec(yol);
    assert.equal(r.status, 404, yol); assert.equal(sayi, 0, yol);
  }
  assert.equal((await gec("/firma")).sayi, 1);
});

test("sunucunun kendi adresine yönlendirmesi yeni adrese çevrilir, çerez kalır", async () => {
  const tam = await gec("/panel/", { cevap: () => new Response(null, { status: 307, headers: { Location: HEDEF + "/panel", "Set-Cookie": "a=b" } }) });
  assert.equal(tam.r.headers.get("location"), YENI + "/panel");
  assert.equal(tam.r.headers.get("set-cookie"), "a=b");
  const kisa = await gec("/panel", { cevap: () => new Response(null, { status: 303, headers: { Location: "/giris" } }) });
  assert.equal(kisa.r.headers.get("location"), "/giris");
});

test("http, https'e gider", async () => {
  const { r, sayi } = await gec("http://tezgah.orkeflow.com/giris?a=1");
  assert.equal(r.status, 301); assert.equal(r.headers.get("location"), YENI + "/giris?a=1"); assert.equal(sayi, 0);
});

test("sır yoksa 503, sunucuya ulaşılamazsa 502", async () => {
  assert.equal((await gec("/", { ortam: { KAPI_SIRRI: "" } })).r.status, 503);
  assert.equal((await gec("/", { cevap: () => { throw new Error("yok"); } })).r.status, 502);
});
