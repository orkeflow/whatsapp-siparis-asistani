/* Ortak parçalar: güvenli HTML, sunucu istekleri, biçimler, tablo, pencere, çekmece, bilgi kutuları. */
import {IKONLAR} from "./ikonlar.js";

/* ---------- HTML: h`...` içine konan her değer kaçışlanır; yalnız başka bir h`` olduğu gibi girer ---------- */
class Html { constructor(s) { this.s = s; } toString() { return this.s; } }
const kac = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const parca = d => d instanceof Html ? d.s : Array.isArray(d) ? d.map(parca).join("") : d === false || d == null || d === true ? "" : kac(d);
export const h = (y, ...d) => new Html(y.reduce((a, s, i) => a + s + (i < d.length ? parca(d[i]) : ""), ""));
export const ikon = ad => new Html(`<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">${IKONLAR[ad] || ""}</svg>`);
export const yaz = (el, html) => { el.innerHTML = parca(html); return el; };
export const $ = (s, k = document) => k.querySelector(s);
export const $$ = (s, k = document) => [...k.querySelectorAll(s)];

/* ---------- biçimler ---------- */
const TR = (n, a, b) => Number(n).toLocaleString("tr-TR", {minimumFractionDigits: a, maximumFractionDigits: b});
export const para = n => n == null ? "-" : TR(n, 2, 2) + " TL";
export const sayi = n => n == null ? "-" : TR(n, 0, 2);
export const kisaPara = n => n >= 1e6 ? TR(n / 1e6, 0, 1) + " Mn" : n >= 1e4 ? TR(n / 1e3, 0, 1) + " B" : TR(n, 0, 0);
export const girdi = (n, ondalik = 0) => n == null ? "" : TR(n, ondalik, 6);
export const tarih = t => t ? `${t.slice(8, 10)}.${t.slice(5, 7)}.${t.slice(0, 4)}` : "-";
export const saat = t => t ? t.slice(11, 16) : "";
export const tarihSaat = t => t ? `${tarih(t)} ${saat(t)}` : "-";
export const tel = t => { const m = /^(?:90|0)(\d{3})(\d{3})(\d{2})(\d{2})$/.exec(t || ""); return m ? `0${m[1]} ${m[2]} ${m[3]} ${m[4]}` : t || "-"; };
export function sure(bas, simdi) {   // iki yerel zaman arası, "2 sa 5 dk"
  const dk = Math.max(0, Math.round((new Date(simdi.replace(" ", "T")) - new Date(bas.replace(" ", "T"))) / 6e4));
  return dk < 60 ? `${dk} dk` : dk < 1440 ? `${Math.floor(dk / 60)} sa ${dk % 60} dk` : `${Math.floor(dk / 1440)} gün ${Math.floor(dk % 1440 / 60)} sa`;
}
export const bicimle = (x, tur) => x == null || x === "" ? "-" : tur === "para" ? para(x) : tur === "adet" || tur === "miktar" ? sayi(x)
  : tur === "tarih" ? (x.length > 10 ? tarihSaat(x) : tarih(x)) : x;

/* ---------- oturum bilgisi (kabuk doldurur) ---------- */
export const O = {veri: null};
export const izinli = (...a) => a.some(x => O.veri?.izinler.includes(x));

/* ---------- istekler ---------- */
export class Hata extends Error { constructor(m, v, kod) { super(m); this.veri = v || {}; this.kod = kod; } }
export async function api(yol, govde, secenek = {}) {
  let r, v = null;
  const s = {cache: "no-store", ...secenek};
  if (govde !== undefined) Object.assign(s, {method: "POST"}, govde instanceof Blob ? {body: govde, headers: {"Content-Type": "application/octet-stream"}}
    : {body: JSON.stringify(govde), headers: {"Content-Type": "application/json"}});
  try { r = await fetch(yol, s); } catch { throw new Hata("Bağlantı sorunu. İnternetinizi kontrol edip yeniden deneyin."); }
  if (r.status === 401) { location.href = "/giris"; throw new Hata("Oturumunuz kapandı."); }
  try { v = await r.json(); } catch {}
  if (v?.git) { location.href = v.git; }
  if (!r.ok) {
    const alanlar = Object.values(v?.hatalar || {}).filter(Boolean);
    throw new Hata(alanlar.join(" ") || v?.hata || (typeof v?.detail === "string" ? v.detail : "İşlem yapılamadı. Biraz sonra yeniden deneyin."), v, r.status);
  }
  return v;
}
export const sorgu = p => { const q = new URLSearchParams(Object.entries(p).filter(([, v]) => v !== "" && v != null && v !== false).map(([k, v]) => [k, v === true ? "1" : v])).toString(); return q ? "?" + q : ""; };
export const dosyaYolu = yol => window.sekmeYolu(yol);

/* ---------- adres: #bolum/alt?filtre=... ---------- */
export function adres() {
  const [yol, q = ""] = location.hash.slice(1).split("?"), [bolum, alt = ""] = yol.split("/");
  return {bolum, alt: decodeURIComponent(alt), p: Object.fromEntries(new URLSearchParams(q))};
}
export const baglanti = (yol, p = {}) => "#" + yol + sorgu(p);
export const git = (yol, p) => { location.hash = baglanti(yol, p); };
export function filtrele(degisen, sayfaKalsin) {   // aynı sayfada filtre değişimi: geçmişi şişirmez
  const a = adres(), p = {...a.p, ...degisen};
  if (!sayfaKalsin) delete p.sayfa;
  history.replaceState(null, "", baglanti(a.bolum + (a.alt ? "/" + a.alt : ""), p));
  window.dispatchEvent(new Event("hashchange"));
}
export const gecikmeli = (fn, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

/* ---------- tıklamalar: data-eylem="ad" ---------- */
const EYLEMLER = {};
export const eylem = (ad, fn) => { EYLEMLER[ad] = fn; };
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-eylem]");
  if (!b || b.disabled) return;
  // satırın kendisi de tıklanır; içindeki düğme, bağlantı ya da kutu kendi işini yapar
  if (b.matches("tr") && e.target.closest("a, button, input, select, label")) return;
  const fn = EYLEMLER[b.dataset.eylem];
  if (!fn) return;
  const kilit = b.matches("button");
  if (kilit) b.disabled = true;
  try { await fn(b, e); } catch (x) { bildir(x instanceof Hata ? x.message : "İşlem tamamlanamadı. Sayfayı yenileyip yeniden deneyin.", "hata"); if (!(x instanceof Hata)) console.error(x); }
  finally { if (kilit) b.disabled = false; }
});

/* ---------- bilgi kutuları ---------- */
export function bildir(metin, tur = "basari") {
  const kutu = $("#bildirimler"), ustteki = $$("dialog[open]").pop() || document.body;
  if (kutu.parentElement !== ustteki) ustteki.appendChild(kutu);   // açık pencerenin arkasında kalmasın
  while (kutu.children.length > 3) kutu.firstElementChild.remove();
  const b = document.createElement("div");
  b.className = "tost " + tur;
  b.setAttribute("role", tur === "hata" ? "alert" : "status");
  yaz(b, h`${ikon(tur === "hata" ? "circle-alert" : tur === "bilgi" ? "info" : "circle-check")}<p>${metin}</p><button type="button" aria-label="Kapat">${ikon("x")}</button>`);
  $("button", b).onclick = () => b.remove();
  kutu.appendChild(b);
  setTimeout(() => b.remove(), tur === "hata" ? 9000 : 4500);
}

/* ---------- pencereler ---------- */
function dialogKur(sinif, html) {
  const d = document.createElement("dialog"), donecek = document.activeElement;
  d.className = sinif;
  yaz(d, html);
  document.body.appendChild(d);
  d.addEventListener("close", () => {
    const kutu = $("#bildirimler");
    if (d.contains(kutu)) document.body.appendChild(kutu);
    d.remove();
    if (donecek?.isConnected) donecek.focus({preventScroll: true});
  });
  d.addEventListener("click", e => { if (e.target.closest("[data-kapat]")) d.close(); });
  d.showModal();
  return d;
}
/* Formlu pencere. gonder(form, deger) hata fırlatırsa pencere açık kalır, alan hataları yerinde görünür. Kapanınca sonucu döner. */
export function pencere({baslik, aciklama, govde = "", dugme = "Kaydet", vazgec = "Vazgeç", tehlike, genis, gonder, hazir}) {
  return new Promise(coz => {
    const d = dialogKur("pencere" + (genis ? " genis" : ""), h`<form novalidate class="ic-p"><h2 id="pb">${baslik}</h2>${aciklama ? h`<p class="aciklama">${aciklama}</p>` : ""}${govde}
      <div class="genel-hata" role="alert"></div><div class="alt-dugmeler">${vazgec ? h`<button type="button" class="d" data-kapat>${vazgec}</button>` : ""}${dugme ? h`<button class="d ${tehlike ? "tehlike" : "birincil"}">${dugme}</button>` : ""}</div></form>`);
    d.setAttribute("aria-labelledby", "pb");
    let sonuc = null;
    d.addEventListener("close", () => coz(sonuc));
    formBagla($("form", d), async f => { sonuc = gonder ? (await gonder(f)) ?? true : true; d.close(); });
    hazir?.(d);
  });
}
export const sor = (baslik, aciklama, dugme, tehlike) => pencere({baslik, aciklama, dugme, tehlike});
export function formBagla(form, gonder) {
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const b = e.submitter || $("button:not([type=button])", form);
    if (b?.disabled) return;
    hatalar(form, {});
    if (b) b.disabled = true;
    try { await gonder(form); }
    catch (x) {
      if (!(x instanceof Hata)) console.error(x);
      hatalar(form, x.veri?.hatalar || {genel: x instanceof Hata ? x.message : "İşlem tamamlanamadı. Sayfayı yenileyip yeniden deneyin."});
    } finally { if (b) b.disabled = false; }
  });
}
function hatalar(form, h_) {
  $$(".alan.hatali", form).forEach(a => { a.classList.remove("hatali"); $(".hata-yazi", a).textContent = ""; });
  const genel = $(".genel-hata", form), kalan = [];
  for (const [ad, yazi] of Object.entries(h_)) {
    const a = $(`.alan[data-alan="${CSS.escape(ad)}"]`, form);
    if (a) { a.classList.add("hatali"); $(".hata-yazi", a).textContent = yazi; } else kalan.push(yazi);
  }
  if (genel) genel.textContent = kalan.join(" ");
  $(".alan.hatali :is(input, select, textarea)", form)?.focus();
}
let alanNo = 0;
export function alan({ad, etiket, deger = "", tur = "text", secenekler, ipucu, tam, zorunlu, ...nitelik}) {
  const id = `a${++alanNo}`, ek = new Html(Object.entries(nitelik).filter(([, v]) => v !== false && v != null).map(([k, v]) => ` ${k}="${kac(v === true ? "" : v)}"`).join(""));
  const kutu = secenekler ? h`<select id="${id}" name="${ad}"${ek}>${secenekler.map(([k, y]) => h`<option value="${k}"${String(k) === String(deger) ? new Html(" selected") : ""}>${y}</option>`)}</select>`
    : tur === "uzun" ? h`<textarea id="${id}" name="${ad}"${ek}>${deger}</textarea>` : h`<input id="${id}" name="${ad}" type="${tur}" value="${deger}"${ek}>`;
  return h`<div class="alan${tam ? " tam" : ""}" data-alan="${ad}"><label for="${id}">${etiket}${zorunlu ? h` <span class="soluk" aria-hidden="true">(zorunlu)</span>` : ""}</label>${kutu}${ipucu ? h`<small>${ipucu}</small>` : ""}<div class="hata-yazi"></div></div>`;
}
export const degerler = form => Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, typeof v === "string" ? v.trim() : v]));

/* Sağdan açılan detay. doldur() her çağrıda {baslik, alt, govde, ayak} döner; yenile() aynı çekmeceyi tazeler. */
export async function cekmece(doldur) {
  const d = dialogKur("cekmece", h`<header><div><h2 id="cb">Yükleniyor</h2><div class="alt-b"></div></div><button type="button" class="d duz ikonlu" data-kapat aria-label="Kapat">${ikon("x")}</button></header>
    <div class="govde" tabindex="-1"><span class="iskelet"></span><br><span class="iskelet"></span></div><footer></footer>`);
  d.setAttribute("aria-labelledby", "cb");
  d.addEventListener("click", e => { if (e.target === d) d.close(); });
  d.yenile = async () => {
    try {
      const v = await doldur(d);
      $("h2", d).textContent = v.baslik; yaz($(".alt-b", d), v.alt || ""); yaz($(".govde", d), v.govde); yaz($("footer", d), v.ayak || "");
    } catch (x) { if (!(x instanceof Hata)) console.error(x); $("h2", d).textContent = "Açılamadı"; yaz($(".govde", d), hataKutusu(x)); yaz($("footer", d), ""); }
  };
  await d.yenile();
  return d;
}
export const cekmeceTazele = () => Promise.all($$("dialog.cekmece[open]").map(d => d.yenile()));   // üst üste açık olanların hepsi

/* ---------- tablo ---------- */
export const bos = (yazi, ek = "") => h`<div class="bos">${yazi}${ek}</div>`;
export const bosGenis = (baslik, yazi, dugme = "") => h`<div class="bos genis"><b>${baslik}</b><p>${yazi}</p>${dugme}</div>`;
export const hataKutusu = x => h`<div class="bos genis" role="alert"><b>Bilgiler alınamadı</b><p>${x instanceof Hata ? x.message : "Beklenmeyen bir sorun oldu."}</p><button type="button" class="d" data-eylem="yenile">Yeniden dene</button></div>`;
export const iskeletTablo = (n = 6) => h`<div class="govde" aria-label="Yükleniyor">${Array.from({length: n}, () => h`<p style="padding:9px 0"><span class="iskelet"></span></p>`)}</div>`;
/* sutunlar: {ad, sag, sirala} */
export function tablo(sutunlar, satirlar, {sirala, artan, sinif = "kartli", ad = ""} = {}) {
  return h`<div class="tablo-kap"><table class="${sinif}">${ad ? h`<caption class="gizli">${ad}</caption>` : ""}<thead><tr>${sutunlar.map(s => {
    const secili = s.sirala && s.sirala === sirala;
    return h`<th scope="col" class="${s.sag ? "sag" : ""}${s.sakla ? " sakla" : ""}"${secili ? new Html(` aria-sort="${artan ? "ascending" : "descending"}"`) : ""}>${s.sirala
      ? h`<button type="button" data-eylem="sirala" data-s="${s.sirala}">${s.ad}${secili ? ikon(artan ? "arrow-up" : "arrow-down") : ""}</button>` : s.gizli ? h`<span class="gizli">${s.ad}</span>` : s.ad}</th>`;
  })}</tr></thead><tbody>${satirlar}</tbody></table></div>`;
}
eylem("sirala", b => { const {p} = adres(), s = b.dataset.s; filtrele({sirala: s, artan: p.sirala === s ? (p.artan === "1" ? "0" : "1") : ["ad", "bayi", "no", "kod", "stok"].includes(s) ? "1" : "0"}); });
export function sayfalama({adet, sayfa, boyut}, birim = "kayıt") {
  const son = Math.max(1, Math.ceil(adet / boyut));
  return h`<nav class="sayfalama" aria-label="Sayfalar"><span class="sayi">${adet ? `${sayi((sayfa - 1) * boyut + 1)}-${sayi(Math.min(adet, sayfa * boyut))} / ${sayi(adet)} ${birim}` : ""}</span>
    ${son > 1 ? h`<span class="dizi"><button type="button" class="d k ikonlu" data-eylem="sayfa" data-n="${sayfa - 1}" aria-label="Önceki sayfa"${sayfa <= 1 ? new Html(" disabled") : ""}>${ikon("chevron-left")}</button>
    <span class="sayi">${sayfa} / ${son}</span><button type="button" class="d k ikonlu" data-eylem="sayfa" data-n="${sayfa + 1}" aria-label="Sonraki sayfa"${sayfa >= son ? new Html(" disabled") : ""}>${ikon("chevron-right")}</button></span>` : ""}</nav>`;
}
eylem("sayfa", b => { filtrele({sayfa: b.dataset.n}, true); window.scrollTo({top: 0}); });

/* Liste sayfası: filtre satırı bir kez çizilir, yalnız .liste tazelenir; geç gelen eski cevap atılır. */
export function listeSayfasi(kok, {ust = "", yukle, ciz, sonra}) {
  yaz(kok, h`${ust}<section class="kart liste">${iskeletTablo()}</section>`);
  const kutu = $(".liste", kok);
  let sira = 0;
  return async (sessiz) => {
    const n = ++sira;
    if (!sessiz) kutu.classList.add("liste-yukleniyor");
    const a = $("[data-ara]", kok); if (a && a !== document.activeElement) a.value = adres().p.ara || "";
    try { const v = await yukle(); if (n !== sira || !kutu.isConnected) return; yaz(kutu, ciz(v)); sonra?.(v); }
    catch (x) { if (!(x instanceof Hata)) console.error(x); if (n === sira && !sessiz) yaz(kutu, hataKutusu(x)); }
    finally { if (n === sira) kutu.classList.remove("liste-yukleniyor"); }
  };
}
export const aramaKutusu = (yer, deger) => h`<div class="arama">${ikon("search")}<input class="kutu" type="search" data-ara value="${deger || ""}" placeholder="${yer}" aria-label="${yer}"></div>`;
document.addEventListener("input", gecikmeli(e => { if (e.target.isConnected && e.target.matches?.("[data-ara]")) filtrele({ara: e.target.value.trim()}); }, 350));
document.addEventListener("change", e => {
  const s = e.target.closest?.("[data-filtre]");
  if (s) filtrele({[s.dataset.filtre]: s.type === "checkbox" ? (s.checked ? "1" : "") : s.value});
});
eylem("cip", b => { const ac = b.getAttribute("aria-pressed") !== "true"; filtrele({[b.dataset.f]: ac ? b.dataset.d || "1" : ""}); });

/* ---------- durum ---------- */
const DURUM_GORUNUM = {kontrol_bekliyor: ["uyari", "clock"], yeni: ["", "circle-alert"], sabah_islenecek: ["", "clock"], hazirlaniyor: ["", "package"], hazir: ["", "package-check"], yolda: ["", "truck"], teslim: ["iyi", "check"], iptal: ["hata", "ban"]};
export const durumSade = d => d.replace("_fiyat_eksik", "");
export const durumAdi = d => O.veri.durumlar[durumSade(d)] || d;
export const durumRozeti = d => { const [s, i] = DURUM_GORUNUM[durumSade(d)] || ["", "info"]; return h`<span class="rozet ${s}">${ikon(i)}${durumAdi(d)}</span>`; };

/* ---------- kopyalama, yazdırma, Excel yükleme ---------- */
export async function kopyala(metin) {
  try { await navigator.clipboard.writeText(metin); bildir("Kopyalandı."); }
  catch { await pencere({baslik: "Kopyalayın", govde: h`<div class="alanlar">${alan({ad: "m", etiket: "Metni seçip kopyalayın", tur: "uzun", deger: metin, tam: true, rows: 6, readonly: true})}</div>`, dugme: "", vazgec: "Kapat", hazir: d => $("textarea", d).select()}); }
}
export function yazdir(html) {
  yaz($("#yazdir-alani"), html);
  const b = document.title;
  window.addEventListener("afterprint", () => { $("#yazdir-alani").innerHTML = ""; document.title = b; }, {once: true});
  window.print();
}
export function excelYukle(yol, ad, sonra) {
  const s = document.createElement("input");
  s.type = "file"; s.accept = ".xlsx";
  s.onchange = async () => {
    if (!s.files[0]) return;
    bildir("Dosya yükleniyor.", "bilgi");
    try {
      const v = await api(yol, s.files[0]);
      sonra();
      await pencere({baslik: "Yükleme tamamlandı", aciklama: `${sayi(v.eklenen)} yeni ${ad} eklendi, ${sayi(v.guncellenen)} ${ad} güncellendi. Dosyada olmayan kayıtlara dokunulmadı.`, dugme: "Tamam", vazgec: ""});
    } catch (x) {
      if (!(x instanceof Hata)) throw x;
      const l = Object.entries(x.veri.hatalar || {});
      await pencere({baslik: "Dosyada düzeltilecek yerler var", aciklama: "Hiçbir değişiklik kaydedilmedi. Düzeltip yeniden yükleyin.", dugme: "Tamam", vazgec: "",
        govde: h`<ul class="gecmis" style="margin-top:16px;max-height:300px;overflow:auto">${(l.length ? l : [["Dosya", x.message]]).map(([k, y]) => h`<li><b>${k === "dosya" ? "Dosya" : k}</b><small>${y}</small></li>`)}</ul>`});
    }
  };
  s.click();
}

/* ---------- dönem seçici ---------- */
export const DONEMLER = {bugun: "Bugün", dun: "Dün", son7: "Son 7 gün", son30: "Son 30 gün", bu_ay: "Bu ay", gecen_ay: "Geçen ay", ozel: "Özel"};
export function donemSecici(p, varsayilan = "bugun") {
  const s = p.donem || varsayilan;
  return h`<div class="donem" role="group" aria-label="Tarih aralığı">${Object.entries(DONEMLER).map(([k, a]) => h`<button type="button" data-eylem="donem" data-d="${k}" aria-pressed="${String(s === k)}">${a}</button>`)}</div>
    ${s === "ozel" ? h`<span class="dizi"><input class="kutu" type="date" data-filtre="bas" value="${p.bas || ""}" max="${O.veri.bugun}" aria-label="Başlangıç tarihi"><span class="soluk">ile</span><input class="kutu" type="date" data-filtre="bit" value="${p.bit || ""}" max="${O.veri.bugun}" aria-label="Bitiş tarihi"></span>` : ""}`;
}
eylem("donem", b => {
  const bugun = O.veri.bugun, d = b.dataset.d;
  filtrele(d === "ozel" ? {donem: d, bas: adres().p.bas || bugun.slice(0, 8) + "01", bit: adres().p.bit || bugun} : {donem: d, bas: "", bit: ""});
});
export const donemParam = (p, v = "bugun") => ({donem: p.donem || v, bas: p.bas, bit: p.bit});
