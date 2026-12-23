import {$, O, adres, api, aramaKutusu, bicimle, bildir, bosGenis, donemParam, donemSecici, dosyaYolu, eylem, git, h, hataKutusu, ikon, iskeletTablo, pencere, sayi, sorgu, tarih, tarihSaat, tel, yaz, yazdir} from "./cekirdek.js";

let LISTE = null, SON = null;
const ONIZLEME = 200;
const varsayilan = ad => ad === "aylik" ? "bu_ay" : ad === "haftalik" ? "son30" : ad === "gunluk" ? "son7" : "bu_ay";
const param = () => { const a = adres(), ad = a.alt || LISTE.raporlar[0].ad; return {ad, ...(ad === "icmal" ? {donem: "ozel", bas: a.p.bas || O.veri.bugun, bit: a.p.bas || O.veri.bugun} : donemParam(a.p, varsayilan(ad))), bayi: LISTE.raporlar.find(r => r.ad === ad)?.bayi_filtresi ? a.p.ara : ""}; };
const satir = (r, n) => r.satirlar.slice(0, n).map(s => h`<tr>${s.map((x, i) => h`<td class="${["para", "adet", "miktar"].includes(r.sutunlar[i].tur) ? "sag" : r.sutunlar[i].tur === "tarih" || r.sutunlar[i].ad === "Telefon" ? "tek sayi" : ""}">${r.sutunlar[i].ad === "Telefon" ? tel(x) : bicimle(x, r.sutunlar[i].tur)}</td>`)}</tr>`);
const bas = r => r.sutunlar.map(s => h`<th scope="col" class="${["para", "adet", "miktar"].includes(s.tur) ? "sag" : ""}">${s.ad}</th>`);

export async function raporlar(kok) {
  LISTE = await api("/panel/raporlar");
  yaz(kok, h`<div class="rapor-duzen"><nav class="rapor-menu" aria-label="Raporlar">${LISTE.raporlar.map(r => h`<a href="#raporlar/${r.ad}" data-r="${r.ad}">${r.baslik}<small>${r.aciklama}</small></a>`)}</nav>
    <div><div class="filtre rapor-sec"><select class="kutu" style="width:100%" aria-label="Rapor">${LISTE.raporlar.map(r => h`<option value="${r.ad}">${r.baslik}</option>`)}</select></div><div class="filtre" data-f></div><div data-rapor></div></div></div>`);
  $(".rapor-sec select", kok).addEventListener("change", e => git("raporlar/" + e.target.value));
  let sira = 0, cizilen = "";
  return async sessiz => {
    const p = param(), n = ++sira, r0 = LISTE.raporlar.find(r => r.ad === p.ad), kutu = $("[data-rapor]", kok);
    if (!r0) { git("raporlar/" + LISTE.raporlar[0].ad); return; }
    kok.querySelectorAll("[data-r]").forEach(a => a.dataset.r === p.ad ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
    $(".rapor-sec select", kok).value = p.ad;
    const f = $("[data-f]", kok), yaziyor = document.activeElement?.matches("[data-f] input");
    if (!yaziyor) yaz(f, h`${p.ad === "icmal" ? h`<label class="dizi">Gün <input class="kutu" type="date" data-filtre="bas" value="${p.bas}" max="${O.veri.bugun}"></label>` : donemSecici(adres().p, varsayilan(p.ad))}${r0.bayi_filtresi ? aramaKutusu("Bayi adına göre daralt", adres().p.ara) : ""}`);
    if (!sessiz) { if (cizilen !== p.ad) yaz(kutu, h`<section class="kart">${iskeletTablo()}</section>`); else kutu.classList.add("liste-yukleniyor"); }
    const {ad, ...q} = p;
    try {
      const [r, m] = await Promise.all([api(`/panel/rapor/${ad}` + sorgu(q)), ad === "icmal" ? api("/panel/icmal/onizleme" + sorgu({gun: p.bas})) : null]);
      if (n !== sira || !kok.isConnected) return;
      SON = r; cizilen = ad;
      yaz(kutu, h`<section class="kart"><header class="sarar"><div><h2>${r.baslik}</h2><p>${r.aralik}</p></div><span class="dizi"><a class="d k" href="${dosyaYolu(`/panel/rapor/${ad}.xlsx` + sorgu(q))}">${ikon("file-spreadsheet")}Excel</a><a class="d k" href="${dosyaYolu(`/panel/rapor/${ad}.pdf` + sorgu(q))}">${ikon("file-text")}PDF</a><button type="button" class="d k" data-eylem="rapor-yazdir">${ikon("printer")}Yazdır</button></span></header>
        <div class="govde" style="padding-bottom:10px"><dl class="bilgi" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">${r.ozet.map(o => h`<div><dt>${o.ad}</dt><dd class="sayi">${bicimle(o.deger, o.tur)}</dd></div>`)}</dl></div>
        ${r.satirlar.length ? h`<div class="tablo-kap"><table><caption class="gizli">${r.baslik}</caption><thead><tr>${bas(r)}</tr></thead><tbody>${satir(r, ONIZLEME)}</tbody></table></div>` : bosGenis("Bu aralıkta kayıt yok", "Tarih aralığını genişletin ya da başka bir gün seçin.")}
        <div class="notlar">${r.satirlar.length > ONIZLEME ? h`<p>Ekranda ilk ${sayi(ONIZLEME)} satır var, toplam ${sayi(r.satirlar.length)}. Tamamı Excel dosyasında.</p>` : ""}${r.notlar.map(x => h`<p>${x}</p>`)}</div></section>
        ${m ? icmalKarti(m) : ""}`);
    } catch (x) { if (n === sira && !sessiz) { cizilen = ""; yaz(kutu, hataKutusu(x)); } }
    finally { if (n === sira) kutu.classList.remove("liste-yukleniyor"); }
  };
}
const icmalKarti = m => h`<section class="kart" style="margin-top:16px"><header><div><h2>Gönderilecek mesaj</h2><p>Bu bir önizlemedir, siz göndermeden kimseye gitmez.</p></div>${m.gonderebilir ? h`<button type="button" class="d birincil" data-eylem="icmal-gonder" data-gun="${m.gun}">${ikon("send")}Gönder</button>` : ""}</header>
  <div class="govde"><p class="mesaj-metni">${m.metin}</p><p class="soluk kucuk" style="margin-top:10px">Rapor her çalışma günü ${m.saat} saatinde kendiliğinden gider. ${m.son_gonderim ? `Bu günün raporu en son ${tarihSaat(m.son_gonderim)} zamanında gönderildi, kendiliğinden ikinci kez gitmez.` : "Bu günün raporu henüz gönderilmedi."}</p></div></section>`;
eylem("icmal-gonder", async b => {
  const m = await api("/panel/icmal/onizleme" + sorgu({gun: b.dataset.gun}));
  if (!m.gonderilebilir) { bildir("Raporun gideceği adres yazılmamış. Ayarlar, Gün sonu raporu bölümünden ekleyin.", "hata"); return; }
  const v = await pencere({baslik: "Rapor şimdi gönderilsin mi?", dugme: "Gönder", aciklama: m.son_gonderim ? "Bu günün raporu daha önce gönderilmişti, yeniden gidecek." : "",
    govde: h`<dl class="bilgi" style="margin-top:16px"><div><dt>Raporun tarihi</dt><dd>${tarih(m.gun)}</dd></div><div><dt>Sipariş</dt><dd>${sayi(m.siparis_sayisi)}</dd></div>${m.alicilar.map(a => h`<div><dt>${a.kanal}</dt><dd>${a.alici}</dd></div>`)}</dl>`,
    gonder: () => api("/panel/icmal", {gun: m.gun})});
  if (!v) return;
  const kotu = v.sonuc.filter(s => s.durum !== "gonderildi");
  if (kotu.length) bildir(kotu[0].hata || "Raporun bir kısmı gönderilemedi. Mesaj Merkezi'nden yeniden deneyebilirsiniz.", "hata"); else bildir("Rapor gönderildi.");
  window.dispatchEvent(new Event("tezgah:degisti"));
});
eylem("rapor-yazdir", () => yazdir(h`<h1>${SON.baslik}</h1><p>${O.veri.firma} · ${SON.aralik}</p><div class="oz">${SON.ozet.map(o => h`<span>${o.ad}: <b>${bicimle(o.deger, o.tur)}</b></span>`)}</div><table><thead><tr>${bas(SON)}</tr></thead><tbody>${satir(SON, 2000)}</tbody></table>${SON.notlar.map(x => h`<p>${x}</p>`)}`));
