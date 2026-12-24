/* İşlem Kayıtları: kim, ne zaman, hangi firmada, ne yaptı. */
import {$, O, adres, api, bosGenis, h, ikon, listeSayfasi, sayfalama, sorgu, tablo, tarihSaat, yaz} from "../panel/cekirdek.js";
import {secim} from "./ortak.js";

export function kayitlar(kok) {
  let cizili = false;
  return listeSayfasi(kok, {
    ust: h`<div class="filtre"><div class="filtre-ic dizi"></div></div>`,
    yukle: () => { const {firma, tur, sayfa} = adres().p; return api("/yonetim/islemler" + sorgu({firma, tur, sayfa})); },
    ciz: v => {
      const {p} = adres();
      if (!cizili) { cizili = true; yaz($(".filtre-ic", kok), h`${secim("firma", "Firma", p.firma, [["", "Bütün firmalar"], ...O.veri.firmalar.map(f => [f.id, f.ad])])}${secim("tur", "İşlem türü", p.tur, [["", "Bütün işlemler"], ...Object.entries(v.turler)])}`); }
      return v.islemler.length ? h`${tablo([{ad: "Tarih"}, {ad: "İşlem"}, {ad: "Firma"}, {ad: "Yapan"}, {ad: "Ayrıntı"}], v.islemler.map(x => h`<tr><td class="tek sayi sona">${tarihSaat(x.tarih)}</td><td class="ilk"><b>${x.islem}</b></td>
        <td data-ad="Firma">${x.firma_id ? h`<a href="#firmalar/${x.firma_id}">${x.firma}</a>` : x.firma || "-"}</td><td class="tam" data-ad="Yapan">${x.kim}</td><td class="tam">${x.basarisiz ? h`<span class="rozet hata">${ikon("circle-alert")}Başarısız</span> ` : ""}<span class="soluk">${x.ayrinti.replace(/^Başarısız:? ?/, "")}</span></td></tr>`), {ad: "İşlem kayıtları"})}
        ${v.toplam > v.adet ? h`<div class="notlar">En yeni ${v.adet} kayıt gösterilir. Daha eskiler için firma ya da tür seçin.</div>` : ""}${sayfalama(v)}` : bosGenis("Kayıt yok", "Bu süzgece uyan işlem bulunamadı.");
    }});
}
