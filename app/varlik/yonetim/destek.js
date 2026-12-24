/* Destek Talepleri: firmaların panelden yazdığı bildirimler, teknisyenin incelemesi ve cevap. */
import {$, adres, alan, api, bildir, bosGenis, cekmece, eylem, h, ikon, listeSayfasi, O, sayi, sor, sorgu, sure, tablo, tarihSaat, yaz} from "../panel/cekirdek.js";
import {deger, degisti, secim} from "./ortak.js";

const RENK = {yeni: ["uyari", "circle-alert"], inceleniyor: ["", "clock"], cozuldu: ["iyi", "check"], reddedildi: ["", "ban"]};
const DUGME = {inceleniyor: "İncelemeye al", reddedildi: "Reddet", cozuldu: "Çözüldü"};
const SEBEP = {bot_baglantisi: "Botun bağlantısı", mesaj_gonderilemedi: "Gidemeyen mesaj", takilan_mesaj: "Cevapsız kalan mesaj", bayi_botu_baslatmadi: "Bayi botu başlatmamış", bayi_kayitsiz_veya_pasif: "Bayi pasif", urun_eksik: "Ürün eksiği", kullanim_sorusu: "Kullanım sorusu", program_hatasi: "Program hatası", belirsiz: "Belirsiz"};
const EYLEM = {webhook_yenile: "Botun mesaj adresini yeniledi", gonderilemeyenleri_yeniden_gonder: "Gönderilemeyen mesajları yeniden gönderdi", takilanlari_yeniden_isle: "Cevapsız kalan mesajları yeniden işledi"};
const KARAR = {kapatti: "Kendisi kapattı, firmaya yazdı", birakti: "Size bıraktı", yonetici_ilgilendi: "Siz önce davrandınız"};
const MESAJ = {gonderildi: "Cevap firmanın rapor kişisine Telegram'dan da gitti.", rapor_kisisi_yok: "Firmanın rapor kişisi kayıtlı olmadığı için Telegram'dan gitmedi.", hata: "Telegram'dan gönderilemedi, firmanın panelinde görünüyor.", bekliyor: "Telegram'dan henüz gitmedi, firmanın panelinde bekliyor."};
const rozet = b => { const [s, i] = RENK[b.durum] || ["", "info"]; return h`<span class="rozet ${s}">${ikon(i)}${b.durum_adi}</span>`; };
const acik = b => b.durum === "yeni" || b.durum === "inceleniyor";

let V = {bildirimler: [], gecisler: {}};
export function destek(kok) {
  let cizili = false;
  return listeSayfasi(kok, {
    ust: h`<div class="filtre"><div class="filtre-ic dizi"></div></div>`,
    yukle: () => api("/yonetim/hata-bildirimleri" + sorgu({firma: adres().p.firma})),
    ciz: v => {
      V = v; const {p} = adres(), durum = p.durum || "acik";
      if (!cizili) { cizili = true; yaz($(".filtre-ic", kok), h`${secim("durum", "Durum", p.durum, [["", "Açık talepler"], ["yeni", "Yeni"], ["inceleniyor", "İncelenen"], ["cozuldu", "Çözülen"], ["reddedildi", "Reddedilen"], ["hepsi", "Hepsi"]])}${secim("firma", "Firma", p.firma, [["", "Bütün firmalar"], ...O.veri.firmalar.map(f => [f.id, f.ad])])}`); }
      const l = v.bildirimler.filter(b => durum === "hepsi" || (durum === "acik" ? acik(b) : b.durum === durum));
      return l.length ? tablo([{ad: "Talep"}, {ad: "Firma"}, {ad: "Geldi"}, {ad: "Durum"}, {ad: "İşlem", gizli: 1}], l.map(b => { const no = `${b.firma_id}|${b.id}`;
        return h`<tr class="tik" data-eylem="talep" data-no="${no}"><td class="tam"><button type="button" class="bag" data-eylem="talep" data-no="${no}">${b.konu_adi}</button><span class="alt">${b.aciklama.split("\n")[0].slice(0, 110)}</span></td><td data-ad="Firma">${b.firma}</td>
          <td class="tek sayi" data-ad="Geldi">${acik(b) ? sure(b.olusturma, O.veri.simdi) + " önce" : tarihSaat(b.olusturma)}</td><td>${rozet(b)}${b.inceleme?.karar === "kapatti" ? h` <span class="rozet">${ikon("wrench")}Teknisyen çözdü</span>` : ""}</td><td class="islem"><span class="kalemler"><button type="button" class="d k" data-eylem="talep" data-no="${no}">İncele</button></span></td></tr>`; }), {ad: "Destek talepleri"})
        : bosGenis(durum === "acik" ? "Açık talep yok" : "Talep yok", "Firmalar panellerindeki Destek Merkezi'nden yazınca burada görünür.");
    }});
}

const satir = (a, d) => h`<div><dt>${a}</dt><dd>${d}</dd></div>`;
const bozuk = x => x && !Array.isArray(x) && x.hata && Object.keys(x).length === 1;
const liste = (ad, x, ciz) => h`<section class="bolum"><h3>${ad}</h3>${bozuk(x) ? h`<div class="bos">Alınamadı.</div>` : x?.length ? x.map(ciz) : h`<div class="bos">Kayıt yok.</div>`}</section>`;
function inceleme(b) {
  const i = b.inceleme || {}, t = i.teshis;
  if (!t) return i.hata ? h`<section class="bolum"><h3>Teknisyenin incelemesi</h3><p>İnceleme tamamlanamadı.</p></section>` : b.inceleme_durumu === "suruyor" ? h`<section class="bolum"><h3>Teknisyenin incelemesi</h3><p>Sürüyor.</p></section>` : "";
  return h`<section class="bolum"><h3>Teknisyenin incelemesi</h3><p>${t.ozet}</p><dl class="bilgi bosluklu">${satir("Sebep", SEBEP[t.sebep] || t.sebep)}${satir("Güven", {yuksek: "Yüksek", orta: "Orta", dusuk: "Düşük"}[t.guven] || "-")}${satir("Sonuç", KARAR[i.karar] || "-")}${satir("Nasıl", i.kaynak === "yapay_zeka" ? "Yapay zeka" : "Kural")}</dl>
    ${(i.eylemler || []).map(e => h`<div class="kayit">${EYLEM[e.eylem] || e.eylem}: <b>${{tamam: "oldu", olmadi: "olmadı"}[e.sonuc] || "yapılmadı"}</b><br><small>${e.ayrinti || e.neden || ""}</small></div>`)}</section>`;
}
function baglam(g) {
  if (!g) return "";
  const t = g.bot, y = g.bayi;
  return h`${t ? h`<section class="bolum"><h3>Gönderildiği andaki bot</h3><dl class="bilgi">${satir("Durum", t.bagli ? `Bağlı${t.bot ? ", @" + t.bot : ""}` : "Bağlı değil")}${satir("Botu başlatan bayi", t.bayi == null ? deger(null) : `${sayi(t.bagli_bayi)} / ${sayi(t.bayi)}`)}</dl></section>` : ""}
    ${y ? h`<section class="bolum"><h3>Seçilen bayi</h3>${bozuk(y) ? h`<p>Alınamadı.</p>` : h`<dl class="bilgi">${satir("Bayi", `${y.ad}, ${y.telefon}`)}${satir("Durum", `${y.aktif ? "Aktif" : "Pasif"}, botu ${y.telegram_bagli ? "başlattı" : "başlatmadı"}`)}${satir("Son sipariş", y.son_siparis ? `${y.son_siparis.no}, ${tarihSaat(y.son_siparis.tarih)}` : "Yok")}</dl>
      ${(y.son_kayitlar || []).map(k => h`<div class="kayit"><small>${tarihSaat(k.tarih)} · ${k.adim}</small><div>${k.girdi}${k.hata ? h`<br>${k.hata}` : ""}</div></div>`)}`}</section>` : ""}
    ${liste("Firmanın o andaki hataları", g.son_hatalar, x => h`<div class="kayit"><small>${tarihSaat(x.tarih)} · ${x.adim}</small><div>${x.hata}</div></div>`)}
    ${liste("Teknisyenin o andaki bulguları", g.teknisyen, x => h`<div class="kayit">${x.aciklama}<br><small>${sayi(x.sayi)} kez, son ${tarihSaat(x.son)}</small></div>`)}`;
}
let A = null;
eylem("talep", b => {
  A = V.bildirimler.find(x => `${x.firma_id}|${x.id}` === b.dataset.no);
  const gecis = V.gecisler[A.durum] || [];
  return cekmece(async () => ({baslik: `${A.firma}: ${A.konu_adi}`, alt: h`<p class="soluk kucuk">${rozet(A)} ${tarihSaat(A.olusturma)}, ${A.bildiren}${A.olay_zamani ? `, olay ${tarihSaat(A.olay_zamani)}` : ""}</p>`,
    govde: h`<section class="bolum"><div class="mesaj-metni">${A.aciklama}</div></section>
      <section class="bolum"><h3>Cevap</h3><div class="alanlar" style="margin-top:0">${alan({ad: "firmaya_cevap", etiket: "Firmaya cevap", tur: "uzun", tam: true, rows: 4, maxlength: 2000, deger: A.firmaya_cevap || A.inceleme?.oneri || "", ipucu: "Firma bunu kendi panelinde görür. Çözüldü ya da Reddet denince Telegram'dan da gider."})}${alan({ad: "yonetici_notu", etiket: "İç not", tur: "uzun", tam: true, rows: 2, maxlength: 2000, deger: A.yonetici_notu || "", ipucu: "Firma görmez"})}</div></section>${inceleme(A)}${baglam(A.baglam)}`,
    ayak: h`${["cozuldu", "inceleniyor", "reddedildi"].filter(d => gecis.includes(d)).map(d => h`<button type="button" class="d ${d === "cozuldu" ? "birincil" : d === "reddedildi" ? "tehlike" : ""}" data-eylem="talep-kaydet" data-durum="${d}">${DUGME[d]}</button>`)}
      <button type="button" class="d" data-eylem="talep-kaydet">Yalnız kaydet</button><button type="button" class="d" data-eylem="panel-ac" data-id="${A.firma_id}">${ikon("external-link")}Firma paneli</button>`}));
});
eylem("talep-kaydet", async b => {
  const d = b.closest("dialog"), durum = b.dataset.durum, oku = ad => $(`[name="${ad}"]`, d).value.trim();
  if (["cozuldu", "reddedildi"].includes(durum) && !await sor(durum === "cozuldu" ? "Talep çözüldü olarak kapansın mı?" : "Talep reddedilsin mi?", `Cevabınız ${A.firma} firmasına gider.`, durum === "cozuldu" ? "Kapat ve gönder" : "Reddet ve gönder", durum === "reddedildi")) return;
  const v = await api(`/yonetim/hata-bildirimleri/${A.firma_id}/${A.id}`, {firmaya_cevap: oku("firmaya_cevap"), yonetici_notu: oku("yonetici_notu"), ...(durum ? {durum} : {})});
  d.close(); bildir(`Kaydedildi. ${MESAJ[v.firmaya_mesaj] || ""}`); await degisti();
});
