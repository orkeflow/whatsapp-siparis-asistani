/* Kullanıcılar: bütün firmaların giriş hesapları. Aynı tablo firma detayında da kullanılır. */
import {$, $$, Hata, adres, alan, api, aramaKutusu, bildir, bosGenis, degerler, eylem, h, ikon, listeSayfasi, pencere, sor, tablo, tarihSaat, yaz} from "../panel/cekirdek.js";
import {degisti, icerir, secim, sifreGoster} from "./ortak.js";

/* id -> {kullanıcı, firma, roller, bolumler}; tabloyu çizen ekran doldurur */
const KAYIT = new Map();
export const hatirla = (firma, roller, bolumler) => firma.kullanicilar.forEach(k => KAYIT.set(String(k.id), {k, firma, roller, bolumler}));

const durum = k => !k.aktif ? h`<span class="rozet">${ikon("ban")}Girişi kapalı</span>` : k.sifre_degismeli ? h`<span class="rozet uyari">${ikon("clock")}İlk giriş bekleniyor</span>` : h`<span class="rozet iyi">${ikon("check")}Açık</span>`;
export const kullaniciTablosu = (satirlar, firmaGoster) => tablo([{ad: "Kullanıcı"}, ...(firmaGoster ? [{ad: "Firma"}] : []), {ad: "Rol"}, {ad: "Son giriş"}, {ad: "Durum"}, {ad: "İşlemler", gizli: 1}],
  satirlar.map(({k, firma}) => h`<tr class="${k.aktif ? "" : "pasif"}"><td class="tam"><b>${k.ad || "Adsız"}</b><span class="alt">${k.eposta}</span></td>
    ${firmaGoster ? h`<td data-ad="Firma"><a href="#firmalar/${firma.id}">${firma.ad}</a></td>` : ""}<td data-ad="Rol">${k.rol_adi}</td>
    <td class="tek sayi" data-ad="Son giriş">${k.son_giris ? tarihSaat(k.son_giris) : h`<span class="soluk">Hiç girmedi</span>`}</td><td>${durum(k)}</td>
    <td class="islem"><span class="kalemler"><button type="button" class="d k" data-eylem="kul-duzenle" data-id="${k.id}">Rol</button><button type="button" class="d k" data-eylem="kul-sifre" data-id="${k.id}">Geçici şifre</button>
      <button type="button" class="d k ${k.aktif ? "tehlike" : ""}" data-eylem="kul-durum" data-id="${k.id}">${k.aktif ? "Girişi kapat" : "Girişi aç"}</button></span></td></tr>`), {ad: "Kullanıcılar"});

const DURUMLAR = {acik: k => k.aktif && !k.sifre_degismeli, bekleyen: k => k.aktif && k.sifre_degismeli, kapali: k => !k.aktif};
let L = null;
export function kullanicilar(kok) {
  yaz(kok, "");
  let firmaListesi = null;
  const ust = h`<div class="filtre"><div class="filtre-ic dizi"></div><span class="bosluk"></span><button type="button" class="d birincil" data-eylem="kul-ekle">${ikon("user-plus")}Kullanıcı ekle</button></div>`;
  return listeSayfasi(kok, {ust, yukle: () => api("/yonetim/firma-listesi"),
    ciz: v => {
      L = v; v.firmalar.forEach(f => hatirla(f, v.roller, v.bolumler));
      const {p} = adres(), anahtar = JSON.stringify([v.firmalar.map(f => f.id), p.firma, p.durum]);
      if (anahtar !== firmaListesi) {   // arama kutusu yazarken yeniden çizilmesin
        firmaListesi = anahtar;
        const odak = document.activeElement?.dataset?.filtre;
        yaz($(".filtre-ic", kok), h`${aramaKutusu("Ad, e-posta ya da firma", p.ara)}${secim("firma", "Firma", p.firma, [["", "Bütün firmalar"], ...v.firmalar.map(f => [f.id, f.ad])])}${secim("durum", "Durum", p.durum, [["", "Bütün durumlar"], ["acik", "Açık"], ["bekleyen", "İlk giriş bekleniyor"], ["kapali", "Girişi kapalı"]])}`);
        if (odak) $(`[data-filtre="${odak}"]`, kok)?.focus();
      }
      const hepsi = v.firmalar.flatMap(firma => firma.kullanicilar.map(k => ({k, firma})));
      const l = hepsi.filter(({k, firma}) => (!p.firma || firma.id === p.firma) && (!DURUMLAR[p.durum] || DURUMLAR[p.durum](k)) && icerir(p.ara, k.ad, k.eposta, firma.ad));
      return l.length ? kullaniciTablosu(l, true) : hepsi.length ? bosGenis("Sonuç yok", "Aramayı ya da süzgeci değiştirin.") : bosGenis("Henüz kullanıcı yok", "Kullanıcı ekle düğmesiyle ilk hesabı açın.");
    }});
}

/* Rol seçimi: ekleme ve düzenleme aynı alanları kullanır. */
const rolAlani = (roller, bolumler, k) => h`<div class="alan tam" data-alan="rol"><span class="etiket">Rol</span><div class="secimler">${roller.map(r => h`<label class="secim"><input type="radio" name="rol" value="${r.rol}" data-isaret="${(k?.rol || "firma") === r.rol ? 1 : ""}"><span><b>${r.ad}</b><span>${r.aciklama}</span></span></label>`)}</div><div class="hata-yazi"></div></div>
  <div class="alan tam" data-alan="bolumler" hidden><span class="etiket">Görebileceği bölümler</span><div class="gunler">${Object.entries(bolumler).map(([x, a]) => h`<label class="secim"><input type="checkbox" value="${x}" data-bolum data-isaret="${k?.bolumler.includes(x) ? 1 : ""}">${a}</label>`)}</div><div class="hata-yazi"></div></div>`;
function rolHazir(d) {
  $$("[data-isaret='1']", d).forEach(i => { i.checked = true; });
  const goster = () => { $('[data-alan="bolumler"]', d).hidden = $('[name="rol"]:checked', d)?.value !== "izleyici"; };
  d.addEventListener("change", goster); goster();
}
const oku = f => ({...degerler(f), bolumler: $$("[data-bolum]:checked", f).map(i => i.value)});

eylem("kul-ekle", async b => {
  const {firmalar, roller, bolumler} = L && !b.dataset.firma ? L : await api("/yonetim/firma-listesi"), secili = b.dataset.firma || adres().p.firma || "";
  if (!firmalar.length) { bildir("Önce bir firma açılmalı.", "bilgi"); return; }
  const v = await pencere({baslik: "Kullanıcı ekle", aciklama: "Geçici şifre e-postayla gider. Kişi ilk girişte kendi şifresini belirler.", dugme: "Ekle",
    govde: h`<div class="alanlar">${alan({ad: "firma", etiket: "Firma", deger: secili, zorunlu: true, tam: true, secenekler: [["", "Seçin"], ...firmalar.map(f => [f.id, f.ad])]})}
      ${alan({ad: "ad", etiket: "Adı soyadı", maxlength: 80, autocomplete: "off"})}${alan({ad: "eposta", etiket: "E-posta", tur: "email", zorunlu: true, autocomplete: "off"})}${rolAlani(roller, bolumler)}</div>`,
    hazir: rolHazir, gonder: f => {
      const {firma, ...g} = oku(f);
      if (!firma) return Promise.reject(new Hata("", {hatalar: {firma: "Firmayı seçin."}}));
      return api(`/yonetim/firmalar/${firma}/kullanici`, g);
    }});
  if (!v) return;
  await degisti(); await sifreGoster(v, "Kullanıcı eklendi");
});
eylem("kul-duzenle", async b => {
  const {k, firma, roller, bolumler} = KAYIT.get(b.dataset.id);
  const v = await pencere({baslik: k.ad || k.eposta, aciklama: `${firma.ad}, ${k.eposta}. Rol değişince kişinin açık oturumu kapanır.`,
    govde: h`<div class="alanlar">${alan({ad: "ad", etiket: "Adı soyadı", deger: k.ad, zorunlu: true, tam: true, maxlength: 80, autocomplete: "off"})}${rolAlani(roller, bolumler, k)}</div>`,
    hazir: rolHazir, gonder: f => api(`/yonetim/kullanicilar/${k.id}`, oku(f))});
  if (v) { bildir("Kullanıcı kaydedildi."); await degisti(); }
});
eylem("kul-sifre", async b => {
  const {k, firma} = KAYIT.get(b.dataset.id);
  if (!await sor(`${k.ad || k.eposta} için yeni geçici şifre`, `${firma.ad} kullanıcısının mevcut şifresi çalışmaz olur, açık oturumları kapanır.`, "Geçici şifre ver")) return;
  const v = await api(`/yonetim/kullanicilar/${k.id}/sifre-sifirla`, {});
  await degisti(); await sifreGoster(v, "Yeni geçici şifre hazır");
});
eylem("kul-durum", async b => {
  const {k, firma} = KAYIT.get(b.dataset.id);
  const son = k.rol === "firma" && firma.kullanicilar.filter(x => x.aktif && x.rol === "firma").length === 1;
  const aciklama = k.aktif ? `${firma.ad} paneline giremez, açık oturumu kapanır.${son ? " Bu kişi firmanın açık son yöneticisi, kapatırsanız firmayı yönetecek kimse kalmaz." : ""} İstediğinizde yeniden açabilirsiniz.` : `${firma.ad} paneline yeniden girebilir.`;
  if (!await sor(k.aktif ? `${k.ad || k.eposta} girişi kapatılsın mı?` : `${k.ad || k.eposta} girişi açılsın mı?`, aciklama, k.aktif ? "Girişi kapat" : "Girişi aç", k.aktif)) return;
  await api(`/yonetim/kullanicilar/${k.id}/durum`, {aktif: !k.aktif});
  bildir(k.aktif ? "Giriş kapatıldı." : "Giriş açıldı."); await degisti();
});
