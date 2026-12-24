/* Yönetim ekranlarının ortak parçaları: durum rozetleri, satır menüsü, firma paneline geçiş, geçici şifre penceresi. */
import {$, api, bildir, cekmeceTazele, eylem, h, ikon, pencere, yaz} from "../panel/cekirdek.js";

export const DOGRULANAMADI = "Doğrulanamadı";
export const deger = n => n == null ? h`<span class="belirsiz">${DOGRULANAMADI}</span>` : Number(n).toLocaleString("tr-TR");
const SISTEM = {calisiyor: ["iyi", "circle-check", "Çalışıyor"], dikkat: ["uyari", "triangle-alert", "Dikkat"], sorun: ["hata", "circle-alert", "Sorun var"],
  dogrulanamadi: ["uyari", "info", DOGRULANAMADI], denetlenmedi: ["", "clock", "Henüz denetlenmedi"], durduruldu: ["", "ban", "Durduruldu"]};
const BAGLANTI = {calisiyor: ["iyi", "circle-check", "Bağlı"], sorunlu: ["hata", "circle-alert", "Bağlantı sorunu"], ulasilamadi: ["uyari", "info", DOGRULANAMADI],
  denetlenmedi: ["", "clock", "Henüz denetlenmedi"], bagli_degil: ["", "ban", "Bot yok"]};
const rozet = ([s, i, y], ek) => h`<span class="rozet ${s}"${ek ? h` title="${ek}"` : ""}>${ikon(i)}${y}</span>`;
export const sistemRozeti = s => rozet(SISTEM[s.durum], s.nedenler.join(" "));
export const baglantiRozeti = b => rozet(BAGLANTI[b.durum], b.aciklama);
export const SISTEM_ADLARI = Object.fromEntries(Object.entries(SISTEM).map(([k, v]) => [k, v[2]]));
export const seciliMi = x => x ? h` selected` : "";
export const secim = (ad, etiket, deger_, secenekler) => h`<select class="kutu" data-filtre="${ad}" aria-label="${etiket}">${secenekler.map(([k, y]) => h`<option value="${k}"${seciliMi(k === (deger_ || ""))}>${y}</option>`)}</select>`;
export const icerir = (ara, ...alanlar) => { const s = x => String(x || "").toLocaleLowerCase("tr"); return !ara || alanlar.some(x => s(x).includes(s(ara))); };
export const kimlik = id => h`<span class="kimlik"><code>${id}</code><button type="button" class="d duz k ikonlu" data-eylem="kopyala" data-metin="${id}" aria-label="${id} kimliğini kopyala" title="Kopyala">${ikon("copy")}</button></span>`;

/* Bir şey değişti: sayfa, sayaçlar ve açık çekmece tazelenir. */
export async function degisti() { window.dispatchEvent(new Event("tezgah:degisti")); await cekmeceTazele(); }

/* Satır menüsü: tablo kaydırılsa da kesilmesin diye tarayıcının üst katmanında açılır. */
export const menuDugmesi = (id, ad) => h`<button type="button" class="d duz k ikonlu" data-eylem="satir-menu" data-id="${id}" aria-haspopup="true" aria-label="${ad} için diğer işlemler" title="Diğer işlemler">${ikon("ellipsis-vertical")}</button>`;
let menuIcerigi = () => "";
export const satirMenusu = fn => { menuIcerigi = fn; };
eylem("satir-menu", b => {
  $("#satir-menu")?.remove();
  const m = document.createElement("div");
  m.id = "satir-menu"; m.popover = "auto"; m.className = "acilir";
  yaz(m, menuIcerigi(b.dataset.id));
  document.body.appendChild(m);
  m.showPopover();
  const k = b.getBoundingClientRect(), {offsetWidth: g, offsetHeight: y} = m;
  m.style.left = Math.max(8, Math.min(k.right - g, innerWidth - g - 8)) + "px";
  m.style.top = (k.bottom + 4 + y > innerHeight ? Math.max(8, k.top - y - 4) : k.bottom + 4) + "px";
  m.addEventListener("click", e => { if (e.target.closest("a, button")) setTimeout(() => { if (m.isConnected) m.hidePopover(); }); });
  m.addEventListener("toggle", e => { if (e.newState === "closed") { const icte = m.contains(document.activeElement); m.remove(); if (icte && b.isConnected) b.focus(); } });
  setTimeout(() => $("button, a", m)?.focus());
});
window.addEventListener("scroll", () => { const m = $("#satir-menu"); if (m) m.hidePopover(); }, {passive: true, capture: true});

eylem("panel-ac", async b => { await api(`/yonetim/firmalar/${b.dataset.id}/gec`, {}); });   // cevap adresi taşır, sayfa oraya gider
eylem("baglanti-kontrol", async b => {
  const {baglanti: v} = await api(`/yonetim/firmalar/${b.dataset.id}/baglanti-kontrol`, {});
  bildir(v.durum === "calisiyor" ? "Bot çalışıyor, bağlantı sağlıklı." : v.aciklama, v.durum === "calisiyor" ? "basari" : v.durum === "sorunlu" ? "hata" : "bilgi");
  await degisti();
});

export async function sifreGoster(v, baslik) {
  if (v.eposta_gonderildi) { bildir(`Giriş bilgisi ${v.eposta} adresine gönderildi.`); return; }
  await pencere({baslik, aciklama: `${v.eposta_hatasi ? "E-posta gönderilemedi. " : ""}Bu geçici şifreyi kişiye siz iletin; bir daha gösterilmez. 7 gün geçerlidir, ilk girişte değiştirilir.`,
    govde: h`<dl class="bilgi bosluklu"><div><dt>E-posta</dt><dd>${v.eposta}</dd></div><div><dt>Geçici şifre</dt><dd class="sayi">${v.gecici_sifre}</dd></div></dl><button type="button" class="d bosluklu" data-eylem="kopyala" data-metin="${v.gecici_sifre}">${ikon("copy")}Şifreyi kopyala</button>`, dugme: "", vazgec: "Kapat"});
}
