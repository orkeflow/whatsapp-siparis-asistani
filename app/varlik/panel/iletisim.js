/* Mesaj Merkezi ve mesaj hattı (Telegram ya da WhatsApp) ekranı. */
import {$, adres, api, bildir, bosGenis, dosyaYolu, eylem, h, ikon, listeSayfasi, pencere, sayfalama, sayi, sor, sorgu, tablo, tarihSaat, tel, yaz} from "./cekirdek.js";

const degisti = () => window.dispatchEvent(new Event("tezgah:degisti"));
const SEKMELER = {bekleyen: "Onay bekleyenler", gonderilen: "Gönderilenler", basarisiz: "Başarısız", iptal: "İptal edilenler"};
const BOS = {bekleyen: ["Onay bekleyen mesaj yok", "Bayilere gidecek mesajlar göndermeden önce burada bekler."], gonderilen: ["Henüz gönderilen mesaj yok", "Giden mesajlar burada listelenir."], basarisiz: ["Gönderilemeyen mesaj yok", "Bir mesaj gidemezse sebebiyle burada görünür."], iptal: ["İptal edilen mesaj yok", "Gönderilmesinden vazgeçilen mesajlar burada kalır."]};
let MESAJLAR = [];
export function mesajlar(kok) {
  return listeSayfasi(kok, {
    ust: h`<nav class="sekmeler" aria-label="Mesaj durumu"></nav>`,
    yukle: () => { const a = adres(); return api("/panel/mesaj-merkezi" + sorgu({sekme: SEKMELER[a.alt] ? a.alt : "bekleyen", sayfa: a.p.sayfa})); },
    sonra: v => { const s = SEKMELER[adres().alt] ? adres().alt : "bekleyen"; yaz($(".sekmeler", kok), Object.entries(SEKMELER).map(([k, a]) => k === s ? h`<a href="#mesajlar/${k}" aria-current="page">${a}<span>${sayi(v.sayimlar[k])}</span></a>` : h`<a href="#mesajlar/${k}">${a}<span>${sayi(v.sayimlar[k])}</span></a>`)); },
    ciz: v => {
      MESAJLAR = v.mesajlar;
      const s = SEKMELER[adres().alt] ? adres().alt : "bekleyen";
      if (!v.adet) return bosGenis(BOS[s][0], s === "bekleyen" && v.mod === "otomatik" ? "Mesajlarınız otomatik gidiyor, onay beklemiyor." : BOS[s][1]);
      return h`${tablo([{ad: "Alıcı"}, {ad: "Mesaj"}, {ad: "Zaman"}, {ad: "İşlemler", gizli: 1}], v.mesajlar.map(m => h`<tr><td class="tam">${m.alici_adi}<span class="alt sayi">${m.alici ? tel(m.alici) : "Numara yok"}</span></td>
        <td class="tam">${m.metin.length > 110 ? m.metin.slice(0, 109) + "…" : m.metin}<span class="alt">${m.tur_adi}</span>${m.durum === "gonderiliyor" ? h`<span class="alt">Şu an gönderiliyor</span>` : ""}${m.hata ? h`<span class="alt asiri">${m.hata}</span>` : ""}</td><td class="tek sayi">${tarihSaat(m.tarih)}</td>
        <td class="islem"><span class="kalemler"><button type="button" class="d k" data-eylem="mesaj-gor" data-id="${m.id}">Görüntüle</button>${s === "bekleyen" ? h`<button type="button" class="d k birincil" data-eylem="mesaj-gonder" data-id="${m.id}">Gönder</button><button type="button" class="d k tehlike" data-eylem="mesaj-iptal" data-id="${m.id}">Gönderme</button>` : ""}
          ${s === "basarisiz" ? h`<button type="button" class="d k birincil" data-eylem="mesaj-gonder" data-id="${m.id}">Tekrar dene</button>${m.durum !== "gonderiliyor" ? h`<button type="button" class="d k tehlike" data-eylem="mesaj-iptal" data-id="${m.id}">Gönderme</button>` : ""}` : ""}</span></td></tr>`), {ad: SEKMELER[s]})}${sayfalama(v, "mesaj")}`;
    }});
}
eylem("mesaj-gor", b => { const m = MESAJLAR.find(x => x.id == b.dataset.id); return pencere({baslik: m.alici_adi, aciklama: `${m.tur_adi}, ${tarihSaat(m.tarih)}`, govde: h`<p class="mesaj-metni" style="margin-top:16px">${m.metin}</p>${m.hata ? h`<p class="genel-hata" style="display:block">${m.hata}</p>` : ""}`, dugme: "", vazgec: "Kapat"}); });
eylem("mesaj-gonder", async b => {
  try { const v = await api(`/panel/taslak/${b.dataset.id}/gonder`, {}); if (v.durum === "gonderildi") bildir("Mesaj gönderildi."); else bildir(v.hata || "Mesaj gönderilemedi, Başarısız sekmesinde duruyor.", "hata"); } finally { degisti(); }
});
eylem("mesaj-iptal", async b => { if (!await sor("Bu mesaj gönderilmesin mi?", "Alıcıya gitmez, İptal edilenler sekmesine taşınır.", "Gönderme", true)) return; try { await api(`/panel/taslak/${b.dataset.id}/iptal`, {}); bildir("Mesaj gönderilmeyecek."); } finally { degisti(); } });

/* ---------- mesaj hattı ---------- */
const WA_DURUM = {bekliyor: "Bağlantı henüz tamamlanmamış. Adımları bitirdiyseniz birkaç dakika sonra yeniden kontrol edin.", coklu: "Hesabınızda birden çok numara görünüyor. Kurulumu ekibimiz tamamlayacak.", baska_firmada: "Bu numara başka bir hesaba bağlı. Kurulumu ekibimiz tamamlayacak.",
  webhook_hatasi: "Numaranız görüldü ama hat açılamadı. Birkaç dakika sonra yeniden kontrol edin.", kapso_hatasi: "WhatsApp tarafına şu an ulaşılamıyor. Birkaç dakika sonra yeniden deneyin.", link_yok: "Önce \"WhatsApp numaramı bağla\" düğmesine basın."};
const WA_TUR = {coexistence: "WhatsApp Business uygulamanızla birlikte", dedicated: "Yalnız sisteme ayrılmış numara", sandbox: "Deneme hattı"};
function whatsappEkrani(w) {
  const koptu = w?.baglanti === "koptu";
  if (!w) return bosGenis("Mesaj hattı bu kurulumda sabit", "Değişiklik için Destek Merkezi'nden bize yazın.");
  return h`<section class="kart ayar-kart"><header><h2>WhatsApp numaranız</h2>${w.bagli ? h`<span class="rozet ${koptu ? "hata" : "iyi"}">${ikon(koptu ? "triangle-alert" : "check")}${koptu ? "Bağlantı koptu" : "Bağlı"}</span>` : h`<span class="rozet">Bağlı değil</span>`}</header><div class="govde">
    ${w.bagli ? h`<dl class="bilgi"><div><dt>Numara</dt><dd class="sayi">${w.numara || "-"}</dd></div><div><dt>Kullanım</dt><dd>${WA_TUR[w.tur] || "-"}</dd></div></dl>` : h`<p>Bayilerinizin sipariş yazacağı numarayı bağlayın. WhatsApp'ın resmi sayfası (İngilizce) yeni sekmede açılır. Mevcut WhatsApp Business numaranızı kullanmaya devam edebilir ya da yalnız bu sisteme bir numara ayırabilirsiniz.</p>`}
    ${koptu ? h`<p style="margin-top:12px">Bayileriniz şu an cevap alamıyor. Aynı numarayı yeniden bağlayın.</p>` : ""}
    ${!w.test_firmasi && (!w.bagli || koptu) ? h`<div class="dizi" style="margin-top:16px"><button type="button" class="d birincil" data-eylem="wa-bagla">${koptu ? "Numarayı yeniden bağla" : "WhatsApp numaramı bağla"}</button>${w.link_uretildi ? h`<button type="button" class="d" data-eylem="wa-kontrol">Bağlantıyı kontrol et</button>` : ""}</div>` : ""}</div></section>`;
}
eylem("wa-bagla", async () => {   // yeni sekme tıklamayla açılır, adresi cevap gelince verilir
  const s = window.open("", "_blank");
  try { const v = await api("/panel/whatsapp/baglanti-linki", {}); if (s) { s.opener = null; s.location.href = v.url; } else location.href = v.url; bildir("Bağlantı sayfası yeni sekmede açıldı. Bitirince buraya dönüp Bağlantıyı kontrol et'e basın.", "bilgi"); degisti(); }
  catch (x) { s?.close(); throw x; }
});
eylem("wa-kontrol", async () => { const v = await api("/panel/whatsapp/kontrol", {}); if (v.bagli) bildir("WhatsApp numaranız bağlı."); else bildir(WA_DURUM[v.durum] || "Bağlantı henüz tamamlanmamış.", "bilgi"); degisti(); });

export function telegram(kok) {
  yaz(kok, h`<div class="iskelet-sayfa"><i></i><i></i></div>`);
  let ilk = true;
  const ciz = v => yaz(kok, v.kanal !== "telegram" ? whatsappEkrani(v.whatsapp) : !v.telegram.bagli ? h`<section class="kart">${bosGenis("Telegram botunuz henüz bağlı değil", "Botunuzu Orkeflow kurar. Kurulum bitince bağlantı ve davet metni burada görünür.", h`<a class="d" href="#destek">Destek Merkezi</a>`)}</section>` : bot(v.telegram));
  return async sessiz => {
    ciz(await api("/panel/telegram"));
    if (ilk && !sessiz && $("[data-bot]", kok)) { ilk = false; try { const v = await api("/panel/telegram/kontrol", {}); if (kok.isConnected) ciz(v); } catch {} }
    ilk = false;
  };
}
function bot(t) {
  const iyi = t.durum === "calisiyor";
  return h`<div class="izgara" data-bot>
    <section class="kart g8"><header><h2>Botunuz</h2>${t.durum ? h`<span class="rozet ${iyi ? "iyi" : "hata"}">${ikon(iyi ? "check" : "triangle-alert")}${iyi ? "Çalışıyor" : "Şu an ulaşılamıyor"}</span>` : h`<span class="rozet">Kontrol ediliyor</span>`}</header><div class="govde">
      <dl class="bilgi"><div><dt>Adı</dt><dd>${t.bot_gorunen_ad || "-"}</dd></div><div><dt>Kullanıcı adı</dt><dd>@${t.bot}</dd></div><div><dt>Bağlantı</dt><dd><a href="${t.link}" target="_blank" rel="noopener">${t.link.replace("https://", "")}</a></dd></div><div><dt>Son başarılı kontrol</dt><dd class="sayi">${t.son_kontrol ? tarihSaat(t.son_kontrol) : "Henüz yapılmadı"}</dd></div>
        <div><dt>Rapor alıcısı</dt><dd>${!t.rapor_numarasi ? "Numara yazılmamış" : t.rapor_bagli ? "Botu başlattı, rapor alabilir" : "Botu henüz başlatmadı"}</dd></div></dl>
      ${t.rapor_numarasi && !t.rapor_bagli ? h`<p class="eksik kucuk" style="margin-top:12px">Gün sonu raporu ve yeni sipariş haberleri için rapor alıcısı botu açıp Başlat'a basmalı.</p>` : ""}
      <div class="dizi" style="margin-top:18px"><a class="d birincil" href="${t.link}" target="_blank" rel="noopener">${ikon("external-link")}Botu aç</a><button type="button" class="d" data-eylem="kopyala" data-metin="${t.link}">${ikon("link")}Bağlantıyı kopyala</button><button type="button" class="d" data-eylem="tg-kontrol">${ikon("refresh-cw")}Şimdi kontrol et</button></div></div></section>
    <section class="kart g4"><header><h2>Bayilerin katılımı</h2></header><div class="govde">${t.aktif_bayi ? h`<p><b class="sayi" style="font-size:26px;letter-spacing:-.02em">%${t.yuzde}</b> <span class="soluk">${sayi(t.aktif_bayi)} aktif bayinin ${sayi(t.bagli_bayi)} tanesi bağlı</span></p><div class="oran"><i style="width:${t.yuzde}%"></i></div>${t.bagsiz_bayi ? h`<a class="d" style="margin-top:10px" href="#bayiler?durum=aktif&telegram=bagsiz">Bağlanmayan ${sayi(t.bagsiz_bayi)} bayi</a>` : h`<p class="soluk">Bütün aktif bayileriniz bağlı.</p>`}` : h`<p class="soluk">Henüz aktif bayi yok. Önce bayilerinizi ekleyin.</p>`}</div></section>
    <section class="kart g8"><header><h2>Bayilere gönderilecek davet</h2><button type="button" class="d k" data-eylem="kopyala" data-metin="${t.davet}">${ikon("copy")}Daveti kopyala</button></header><div class="govde"><p class="mesaj-metni">${t.davet}</p></div></section>
    <section class="kart g4"><header><h2>Karekod</h2><a class="d k" href="${dosyaYolu("/panel/telegram/qr.png")}" download="telegram_karekod.png">${ikon("download")}İndir</a></header><div class="govde"><img class="qr" src="${dosyaYolu("/panel/telegram/qr.png")}" width="184" height="184" alt="Botu açan karekod"><p class="soluk kucuk" style="margin-top:10px">İrsaliyeye ya da kartvizite basabilirsiniz.</p></div></section></div>`;
}
eylem("tg-kontrol", async () => { const v = await api("/panel/telegram/kontrol", {}); if (v.telegram.durum === "calisiyor") bildir("Botunuz çalışıyor."); else bildir("Bota şu an ulaşılamadı. Biraz sonra yeniden deneyin; sürerse Destek Merkezi'nden yazın.", "hata"); degisti(); });
