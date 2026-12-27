/* Kabuk: menü, üst satır, bildirim merkezi, adres ve düzenli yenileme. */
import {$, $$, O, adres, api, baglanti, bildir, eylem, h, hataKutusu, ikon, izinli, kopyala, yaz, Hata} from "./cekirdek.js";
import {genel} from "./genel.js";
import {siparisler, onay} from "./siparis.js";
import {urunler} from "./urun.js";
import {bayiler} from "./bayi.js";
import {raporlar} from "./rapor.js";
import {mesajlar, telegram} from "./iletisim.js";
import {personel, ayarlar, destek, ilkKurulum} from "./yonetim.js";

/* sayfa: {ad, ikon, izin, ciz(kok, a) -> tazele(sessiz) | undefined, ozet} */
const BOLUMLER = [
  ["GENEL", {genel: {ad: "Genel Bakış", ikon: "layout-dashboard", izin: ["genel"], ciz: genel}}],
  ["OPERASYON", {
    siparisler: {ad: "Siparişler", ikon: "shopping-cart", izin: ["siparis.gor"], ciz: siparisler},
    onay: {ad: "Onay Merkezi", ikon: "clipboard-check", izin: ["siparis.karar"], ciz: onay, rozet: "onay"},
    urunler: {ad: "Ürünler ve Stok", ikon: "package", izin: ["urun.gor"], ciz: urunler},
    bayiler: {ad: "Bayiler", ikon: "store", izin: ["bayi.gor"], ciz: bayiler}}],
  ["ANALİZ", {raporlar: {ad: "Raporlar", ikon: "chart-column", izin: ["rapor.siparis", "rapor.stok", "rapor.personel"], ciz: raporlar}}],
  ["İLETİŞİM", {
    mesajlar: {ad: "Mesaj Merkezi", ikon: "message-square", izin: ["mesaj"], ciz: mesajlar, rozet: "mesaj"},
    telegram: {ad: "Telegram Bağlantısı", ikon: "send", izin: ["telegram"], ciz: telegram}}],
  ["YÖNETİM", {
    personel: {ad: "Personel", ikon: "users", izin: ["personel"], ciz: personel},
    ayarlar: {ad: "Ayarlar", ikon: "settings", izin: ["ayarlar"], ciz: ayarlar},
    destek: {ad: "Destek Merkezi", ikon: "life-buoy", izin: ["destek"], ciz: destek, rozet: "destek"}}],
];
const SAYFALAR = Object.assign({}, ...BOLUMLER.map(b => b[1]));
/* Bot firmanındır: Orkeflow yöneticisi firmanın panelini açınca Telegram sayfasını görmez. */
const gorunur = (k, x) => izinli(...x.izin) && !(k === "telegram" && O.veri.yonetim && O.veri.kanal === "telegram");
let simdiki = {anahtar: "", tazele: null}, sonYenileme = null;

function menuCiz() {
  const v = O.veri, a = adres().bolum || "genel";
  const kaydirma = $(".menu")?.scrollTop || 0;
  yaz($("#yan"), h`<div class="marka"><img src="${new URL("./amblem.png", import.meta.url).pathname}" alt="" width="30" height="30"><div><b>Tezgah</b><span>by Orkeflow</span></div></div>
    <nav class="menu">${BOLUMLER.map(([ad, s]) => {
      const gorunen = Object.entries(s).filter(([k, x]) => gorunur(k, x));
      return gorunen.length ? h`<h2>${ad}</h2><ul>${gorunen.map(([k, x]) => { const n = x.rozet ? v.rozet[x.rozet] : 0; const adi = k === "telegram" && v.kanal !== "telegram" ? "WhatsApp Bağlantısı" : x.ad;
        return h`<li><a href="#${k}" title="${adi}" aria-label="${adi}${n ? `, ${n} bekleyen` : ""}" data-menu-k="${k}">${ikon(x.ikon)}<span>${adi}</span>${n ? h`<span class="sayac">${n > 99 ? "99+" : n}</span>` : ""}</a></li>`; })}</ul>` : "";
    })}</nav>
    <div class="hesap"><div class="kim"><b title="${v.firma}">${v.firma}</b><span>${v.kullanici_adi || v.kullanici || "Kullanıcı"}</span><span>${v.rol_adi}</span></div>
      <div class="eylemler"><button type="button" class="d duz k ikonlu" data-eylem="tema" aria-label="Açık ya da koyu tema" title="Tema">${ikon(document.documentElement.dataset.tema === "koyu" ? "sun" : "moon")}</button>
      <button type="button" class="d duz k ikonlu daralt" data-eylem="daralt" aria-label="Menüyü daralt ya da genişlet" title="Menüyü daralt">${ikon(document.documentElement.dataset.menu === "dar" ? "chevrons-right" : "chevrons-left")}</button>
      ${v.cok_firma ? h`<a class="d duz k secim" href="/secim" title="Panel değiştir">${ikon("rotate-ccw")}<span>Panel değiştir</span></a>` : ""}
      <a class="d duz k" href="/cikis" title="Çıkış yap">${ikon("log-out")}<span>Çıkış yap</span></a></div></div>`);
  $$("[data-menu-k]").forEach(x => { if (x.dataset.menuK === a) x.setAttribute("aria-current", "page"); });
  $(".menu").scrollTop = kaydirma;
}
function bantCiz() {
  const a = O.veri.abonelik, l = [];
  if (a?.durduruldu) l.push(["hata", "Hizmetiniz durduruldu. Asistan bayilerinizden sipariş almıyor, panelde değişiklik yapılamıyor. Verileriniz duruyor. Devam için Orkeflow ile iletişime geçin."]);
  else if (a?.plan === "baslamadi") l.push(["", "Deneme süreniz henüz başlamadı. Ürün ve bayilerinizi şimdiden girebilirsiniz; asistan deneme başlayınca bayilerinize cevap verir."]);
  else if (a && !a.aktif) l.push(["hata", `${a.plan === "deneme" ? "Deneme süreniz" : "Aboneliğiniz"} doldu. Asistan bayilerinize cevap vermiyor, panelde değişiklik yapılamıyor. Verileriniz duruyor. Devam için Orkeflow ile iletişime geçin.`]);
  else if (a && a.kalan_gun != null && (a.plan === "deneme" ? a.kalan_gun <= 7 : a.kalan_gun <= 7)) l.push(["", `${a.plan === "deneme" ? "Deneme süreniz" : "Aboneliğiniz"} ${a.kalan_gun > 0 ? `${a.kalan_gun} gün ${a.kalan_saat || 0} saat` : `${a.kalan_saat || 0} saat`} sonra bitiyor.`]);
  yaz($("#bantlar"), l.map(([s, y]) => h`<div class="bant ${s}" role="status">${ikon("triangle-alert")}<p>${y}</p></div>`));
}
function ustCiz(s, anahtar) {
  const v = O.veri, n = v.bildirimler.length;
  const ad = anahtar === "telegram" && v.kanal !== "telegram" ? "WhatsApp Bağlantısı" : s.ad;
  yaz($("#ust"), h`<button type="button" class="d duz ikonlu menu-ac" data-eylem="menu-ac" aria-label="Menüyü aç">${ikon("menu")}</button>
    <div class="baslik"><h1>${ad}</h1><p class="alt"><span class="genis-y">${v.firma} · </span>Güncellendi ${sonYenileme ? sonYenileme.toLocaleTimeString("tr-TR", {hour: "2-digit", minute: "2-digit"}) : ""}</p></div>
    <div class="sag"><button type="button" class="d duz ikonlu" data-eylem="yenile" aria-label="Yenile" title="Yenile">${ikon("refresh-cw")}</button>
      <button type="button" class="d duz ikonlu" data-eylem="merkez" aria-label="Bildirimler${n ? `, ${n} yeni durum` : ""}" aria-expanded="false" title="Bildirimler">${ikon("bell")}${n ? h`<span class="nokta">${n}</span>` : ""}</button></div>`);
  document.title = `${ad} · ${v.firma} · Tezgah`;
}
const BILDIRIM_IKON = {onay: "clipboard-check", mesaj: "message-square", mesaj_hata: "message-square", stok: "package-x", destek: "life-buoy", abonelik: "calendar"};
function merkezKapat() { $(".merkez")?.remove(); $('[data-eylem="merkez"]')?.setAttribute("aria-expanded", "false"); }
eylem("merkez", b => {
  if ($(".merkez")) return merkezKapat();
  const l = O.veri.bildirimler, k = document.createElement("section");
  k.className = "kart merkez"; k.setAttribute("aria-label", "Bildirimler");
  yaz(k, h`<header><h2>Bildirimler</h2></header>${l.length ? h`<div style="margin-top:8px">${l.map(x => { const [bolum, alt] = x.hedef.split("/");
    return h`<a class="${x.onem}" href="${bolum === "urunler" && alt ? baglanti("urunler", {durum: alt}) : "#" + x.hedef}">${ikon(BILDIRIM_IKON[x.tur] || "triangle-alert")}<span><b>${x.baslik}</b>${x.metin ? h`<small>${x.metin}</small>` : ""}</span></a>`; })}</div>`
    : h`<div class="bos">Şu an ilgilenmeniz gereken bir şey yok.</div>`}`);
  $("#ust").appendChild(k); b.setAttribute("aria-expanded", "true"); $("a", k)?.focus();
});
document.addEventListener("click", e => { if ($(".merkez") && !e.target.closest(".merkez, [data-eylem=merkez]")) merkezKapat(); });
document.addEventListener("keydown", e => { if (e.key === "Escape") { if ($(".merkez")) { merkezKapat(); $('[data-eylem="merkez"]').focus(); } menuKapat(); } });
function menuKapat() { $("#yan").classList.remove("acik"); $("#perde").hidden = true; }
eylem("menu-ac", () => { $("#yan").classList.add("acik"); $("#perde").hidden = false; $("#yan a").focus(); });
$("#perde").addEventListener("click", menuKapat);
eylem("tema", () => { const k = document.documentElement.dataset.tema === "koyu" ? "acik" : "koyu"; document.documentElement.dataset.tema = k; try { localStorage.setItem("tezgah-tema", k); } catch {} menuCiz(); });
eylem("daralt", () => { const d = document.documentElement.dataset, k = d.menu === "dar" ? "genis" : "dar"; d.menu = k; try { localStorage.setItem("tezgah-menu", k); } catch {} menuCiz(); });
eylem("kopyala", b => kopyala(b.dataset.metin));

async function kabukYukle() { O.veri = await api("/panel/veri"); sonYenileme = new Date(); }
async function sayfaAc() {
  if (!O.veri) return;   // kabuk bilgisi gelmeden adres değiştiyse açılış zaten yeni adresi okur
  merkezKapat(); menuKapat();
  const a = adres(), s = SAYFALAR[a.bolum || "genel"];
  if (!s || !gorunur(a.bolum || "genel", s)) {
    const ilk = Object.entries(SAYFALAR).find(([k, x]) => gorunur(k, x))[0];
    if (a.bolum) bildir("Bu bölümü görme yetkiniz yok.", "bilgi");
    location.replace("#" + ilk); return;
  }
  const anahtar = (a.bolum || "genel") + "/" + (s.altSayfa ? a.alt : "");
  if (simdiki.anahtar === anahtar && simdiki.tazele) { try { await simdiki.tazele(false); } catch (x) { bildir(x.message, "hata"); } return; }   // yalnız filtre değişti
  simdiki = {anahtar, tazele: null};
  menuCiz(); ustCiz(s, a.bolum || "genel");
  // her sayfa kendi kutusunda: yavaş gelen eski sayfa yenisinin üstüne yazamaz
  const kok = document.createElement("div");
  $("#icerik").replaceChildren(kok);
  try { const t = await s.ciz(kok); if (kok.isConnected) { simdiki.tazele = t; await t?.(false); } }
  catch (x) { if (!(x instanceof Hata)) console.error(x); yaz(kok, hataKutusu(x)); simdiki.anahtar = ""; }
}
export async function kabukTazele() {
  await kabukYukle();
  const b = adres().bolum || "genel";
  menuCiz(); bantCiz();
  if (!$(".merkez")) ustCiz(SAYFALAR[b] || SAYFALAR.genel, b);
}
window.addEventListener("tezgah:degisti", async () => { try { await simdiki.tazele?.(true); await kabukTazele(); } catch (x) { bildir(x.message, "hata"); } });
eylem("yenile", async b => {
  b.classList.add("doner");
  try { await kabukTazele(); if (simdiki.tazele && simdiki.anahtar) await simdiki.tazele(false); else await sayfaAc(); } finally { b.classList.remove("doner"); }
});
/* Düzenli yenileme: açık pencere, çekmece ya da yazılan alan varken sayfaya dokunulmaz; sekme arkadayken durur. */
const mesgul = () => $("dialog[open]") || document.activeElement?.matches("input, textarea, select") || $("details.sablon[open]");
async function duzenli() {
  if (document.hidden) return;
  try { if (!$(".merkez") && !document.activeElement?.closest("#yan, #ust")) await kabukTazele(); if (!mesgul()) await simdiki.tazele?.(true); } catch {}
}
setInterval(duzenli, 60000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) duzenli(); });
window.addEventListener("hashchange", () => sayfaAc());
$(".atla").addEventListener("click", e => { e.preventDefault(); $("#icerik").focus(); });

try {
  await kabukYukle(); bantCiz(); await sayfaAc();
  if (izinli("ayarlar") && !O.veri.kurulum_tamam && O.veri.abonelik?.yazilir !== false) ilkKurulum();
} catch (x) { console.error(x); yaz($("#icerik"), hataKutusu(x)); eylem("yenile", () => location.reload()); }
