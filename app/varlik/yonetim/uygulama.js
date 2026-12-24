/* Tezgah · Teknik Yönetim kabuğu: menü, üst satır, adres ve düzenli yenileme. Ortak parçalar müşteri panelinden gelir. */
import "./ek-ikonlar.js";
import {$, $$, O, adres, api, bildir, eylem, h, hataKutusu, ikon, kopyala, yaz, Hata} from "../panel/cekirdek.js";
import {genel} from "./genel.js";
import {firmalar} from "./firmalar.js";
import {kullanicilar} from "./kullanicilar.js";
import {destek} from "./destek.js";
import {saglik, teknisyen} from "./saglik.js";
import {kayitlar} from "./kayitlar.js";
import {ayarlar} from "./ayarlar.js";

const BOLUMLER = [
  ["GENEL", {genel: {ad: "Genel Bakış", ikon: "layout-dashboard", ciz: genel}}],
  ["FİRMALAR", {
    firmalar: {ad: "Firmalar", ikon: "building-2", ciz: firmalar},
    kullanicilar: {ad: "Kullanıcılar", ikon: "users", ciz: kullanicilar}}],
  ["TEKNİK DESTEK", {
    destek: {ad: "Destek Talepleri", ikon: "life-buoy", ciz: destek, rozet: "acik_destek"},
    saglik: {ad: "Sistem Sağlığı", ikon: "activity", ciz: saglik},
    teknisyen: {ad: "Teknisyen", ikon: "wrench", ciz: teknisyen}}],
  ["YÖNETİM", {
    kayitlar: {ad: "İşlem Kayıtları", ikon: "scroll-text", ciz: kayitlar},
    ayarlar: {ad: "Ayarlar", ikon: "settings", ciz: ayarlar}}],
];
const SAYFALAR = Object.assign({}, ...BOLUMLER.map(b => b[1]));
const ESKI = {"hata-bildirimleri": "destek"};   // eski e-postalardaki bağlantı
let simdiki = {anahtar: "", tazele: null}, sonYenileme = null;
const bolum = () => adres().bolum || "genel";

function menuCiz() {
  const v = O.veri, a = bolum(), kaydirma = $(".menu")?.scrollTop || 0, k = document.documentElement.dataset;
  yaz($("#yan"), h`<div class="marka"><img src="${new URL("../panel/amblem.png", import.meta.url).pathname}" alt="" width="30" height="30"><div><b>Tezgah</b><span>Teknik Yönetim</span></div></div>
    <nav class="menu">${BOLUMLER.map(([ad, s]) => h`<h2>${ad}</h2><ul>${Object.entries(s).map(([x, y]) => { const n = y.rozet ? v[y.rozet] : 0;
      return h`<li><a href="#${x}" title="${y.ad}" aria-label="${y.ad}${n ? `, ${n} açık` : ""}" data-menu-k="${x}">${ikon(y.ikon)}<span>${y.ad}</span>${n ? h`<span class="sayac">${n > 99 ? "99+" : n}</span>` : ""}</a></li>`; })}</ul>`)}</nav>
    <div class="hesap"><div class="kim"><b title="${v.hesap.eposta}">${v.hesap.ad || v.hesap.eposta}</b><span>Orkeflow yöneticisi</span></div>
      <div class="eylemler"><button type="button" class="d duz k ikonlu" data-eylem="tema" aria-label="Açık ya da koyu tema" title="Tema">${ikon(k.tema === "koyu" ? "sun" : "moon")}</button>
      <button type="button" class="d duz k ikonlu daralt" data-eylem="daralt" aria-label="Menüyü daralt ya da genişlet" title="Menüyü daralt">${ikon(k.menu === "dar" ? "chevrons-right" : "chevrons-left")}</button>
      <a class="d duz k" href="/cikis" title="Çıkış yap">${ikon("log-out")}<span>Çıkış yap</span></a></div></div>`);
  $$("[data-menu-k]").forEach(x => { if (x.dataset.menuK === a) x.setAttribute("aria-current", "page"); });
  $(".menu").scrollTop = kaydirma;
}
function ustCiz(s) {
  yaz($("#ust"), h`<button type="button" class="d duz ikonlu menu-ac" data-eylem="menu-ac" aria-label="Menüyü aç">${ikon("menu")}</button>
    <div class="baslik"><h1>${s.ad}</h1><p class="alt"><span class="genis-y">Tezgah · Teknik Yönetim · </span>Güncellendi ${sonYenileme.toLocaleTimeString("tr-TR", {hour: "2-digit", minute: "2-digit"})}</p></div>
    <div class="sag"><button type="button" class="d duz ikonlu" data-eylem="yenile" aria-label="Yenile" title="Yenile">${ikon("refresh-cw")}</button></div>`);
  document.title = `${s.ad} · Tezgah · Teknik Yönetim`;
}
function menuKapat() { $("#yan").classList.remove("acik"); $("#perde").hidden = true; }
eylem("menu-ac", () => { $("#yan").classList.add("acik"); $("#perde").hidden = false; $("#yan a").focus(); });
$("#perde").addEventListener("click", menuKapat);
document.addEventListener("keydown", e => { if (e.key === "Escape") menuKapat(); });
export function temaSec(k) { document.documentElement.dataset.tema = k; try { localStorage.setItem("tezgah-tema", k); } catch {} menuCiz(); }
eylem("tema", () => temaSec(document.documentElement.dataset.tema === "koyu" ? "acik" : "koyu"));
eylem("tema-sec", async b => { temaSec(b.dataset.t); await simdiki.tazele?.(true); });
eylem("daralt", () => { const d = document.documentElement.dataset, k = d.menu === "dar" ? "genis" : "dar"; d.menu = k; try { localStorage.setItem("tezgah-menu", k); } catch {} menuCiz(); });
eylem("kopyala", b => kopyala(b.dataset.metin));

async function kabukYukle() { O.veri = await api("/yonetim/genel"); sonYenileme = new Date(); }
async function sayfaAc() {
  if (!O.veri) return;
  menuKapat();
  const b = bolum(), s = SAYFALAR[b];
  if (!s) { location.replace("#" + (ESKI[b] || "genel")); return; }
  if (simdiki.anahtar === b && simdiki.tazele) { try { await simdiki.tazele(false); } catch (x) { bildir(x.message, "hata"); } return; }   // yalnız filtre değişti
  simdiki = {anahtar: b, tazele: null};
  menuCiz(); ustCiz(s);
  const kok = document.createElement("div");   // yavaş gelen eski sayfa yenisinin üstüne yazamaz
  $("#icerik").replaceChildren(kok);
  try { const t = await s.ciz(kok); if (kok.isConnected) { simdiki.tazele = t; await t?.(false); } }
  catch (x) { if (!(x instanceof Hata)) console.error(x); yaz(kok, hataKutusu(x)); simdiki.anahtar = ""; }
}
async function kabukTazele() { await kabukYukle(); menuCiz(); ustCiz(SAYFALAR[bolum()] || SAYFALAR.genel); }
window.addEventListener("tezgah:degisti", async () => { try { await kabukTazele(); await simdiki.tazele?.(true); } catch (x) { bildir(x.message, "hata"); } });
eylem("yenile", async b => {
  b.classList.add("doner");
  try { await kabukTazele(); if (simdiki.tazele && simdiki.anahtar) await simdiki.tazele(false); else await sayfaAc(); } finally { b.classList.remove("doner"); }
});
/* Düzenli yenileme: açık pencere ya da yazılan alan varken sayfaya dokunulmaz; sekme arkadayken durur. */
const mesgul = () => $("dialog[open]") || $(":popover-open") || document.activeElement?.matches("input, textarea, select") || $("#icerik details[open]");
async function duzenli() {
  if (document.hidden) return;
  try { if (!document.activeElement?.closest("#yan, #ust")) await kabukTazele(); if (!mesgul()) await simdiki.tazele?.(true); } catch {}
}
setInterval(duzenli, 60000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) duzenli(); });
window.addEventListener("hashchange", () => sayfaAc());
$(".atla").addEventListener("click", e => { e.preventDefault(); $("#icerik").focus(); });

try { await kabukYukle(); await sayfaAc(); }
catch (x) { if (!(x instanceof Hata)) console.error(x); yaz($("#icerik"), hataKutusu(x)); eylem("yenile", () => location.reload()); }
