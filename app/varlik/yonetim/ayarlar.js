/* Ayarlar: hesap, güvenlik, görünüm ve Gelişmiş Yönetim (yeni firma). */
import {$, O, alan, api, degerler, eylem, h, ikon, pencere, tarihSaat, yaz} from "../panel/cekirdek.js";
import {degisti, sifreGoster} from "./ortak.js";

const kart = (baslik, aciklama, ic) => h`<section class="kart ayar-kart"><header><div><h2>${baslik}</h2>${aciklama ? h`<p>${aciklama}</p>` : ""}</div></header><div class="govde">${ic}</div></section>`;
const satir = (baslik, yazi, sag) => h`<div class="ayar-satir"><div><b>${baslik}</b><p>${yazi}</p></div><div class="dizi">${sag}</div></div>`;
const acik = (x, a = "Açık", k = "Kapalı") => x ? h`<span class="rozet iyi">${ikon("check")}${a}</span>` : h`<span class="rozet uyari">${ikon("triangle-alert")}${k}</span>`;
export function ayarlar(kok) {
  return () => {
    const y = O.veri.hesap, koyu = document.documentElement.dataset.tema === "koyu";
    yaz(kok, h`${kart("Hesap ve güvenlik", "", h`${satir(y.eposta, `Orkeflow yöneticisi${y.son_giris ? `, son giriş ${tarihSaat(y.son_giris)}` : ""}`, h`<a class="d k" href="/sifre">${ikon("key-round")}Şifremi değiştir</a>`)}
        ${satir("İki aşamalı doğrulama", y.iki_asama_zorunlu ? "Yönetici girişinde şifreden sonra telefondaki kod da sorulur." : "Sunucuda kapalı. Yönetici girişinde yalnız şifre soruluyor.", acik(y.iki_asama_zorunlu))}`)}
      ${kart("Bağlantılar", "", h`${satir("E-posta gönderimi", y.eposta_hazir ? "Geçici şifreler kişiye e-postayla gider." : "Geçici şifreler e-postayla gitmez, ekranda bir kez gösterilir.", acik(y.eposta_hazir))}
        ${satir("Orkeflow Manager kapısı", y.manager_bagli ? "Firma, bot, otomasyon ve lisans yönetimi oradadır. Manager burada firma açar, lisansı yollar ve botu bağlar." : "Kapı anahtarı tanımlı değil, Manager bu sistemde firma açamaz ve bot bağlayamaz.", acik(y.manager_bagli))}`)}
      ${kart("Görünüm", "", satir("Tema", "Bu tarayıcıda hatırlanır.", h`<div class="donem" role="group" aria-label="Tema"><button type="button" data-eylem="tema-sec" data-t="acik" aria-pressed="${String(!koyu)}">Açık</button><button type="button" data-eylem="tema-sec" data-t="koyu" aria-pressed="${String(koyu)}">Koyu</button></div>`))}
      ${kart("Gelişmiş Yönetim", "Seyrek kullanılan işlemler.", satir("Yeni Firma", "Tezgah'ta firma kaydını ve ilk yönetici hesabını açar. Sonra firma kimliğini Orkeflow Manager'da eşleştirin.", h`<button type="button" class="d k" data-eylem="yeni-firma">${ikon("plus")}Yeni Firma</button>`))}`);
  };
}
const kisaAd = s => s.toLocaleLowerCase("tr").replace(/[çğıöşü]/g, c => ({ç: "c", ğ: "g", ı: "i", ö: "o", ş: "s", ü: "u"}[c])).replace(/[^a-z0-9]+/g, "-").slice(0, 40).replace(/^-+|-+$/g, "");
eylem("yeni-firma", async () => {
  const v = await pencere({baslik: "Yeni Firma", aciklama: "Deneme kendiliğinden başlamaz. Firma detayındaki Teknik ayarlar bölümünden başlatılır.", dugme: "Firmayı aç",
    govde: h`<div class="alanlar">${alan({ad: "ad", etiket: "Firma adı", zorunlu: true, tam: true, maxlength: 80, autocomplete: "off"})}${alan({ad: "id", etiket: "Tezgah firma kimliği", zorunlu: true, tam: true, maxlength: 40, autocomplete: "off", spellcheck: "false", ipucu: "Küçük harf, rakam ve tire. Sonradan değişmez."})}
      ${alan({ad: "yetkili_adi", etiket: "Yetkili kişi", maxlength: 80, autocomplete: "off"})}${alan({ad: "eposta", etiket: "Yetkilinin e-postası", tur: "email", zorunlu: true, autocomplete: "off"})}</div>`,
    hazir: d => { const a = $('[name="ad"]', d), k = $('[name="id"]', d); let elle = false; k.addEventListener("input", () => { elle = !!k.value; }); a.addEventListener("input", () => { if (!elle) k.value = kisaAd(a.value); }); },
    gonder: f => api("/yonetim/firmalar", degerler(f))});
  if (!v) return;
  await degisti(); await sifreGoster(v, `${v.firma.ad} açıldı`);
  location.hash = "#firmalar/" + v.firma.id;
});
