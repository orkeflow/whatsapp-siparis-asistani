/* Firmalar: liste, yandan açılan firma detayı ve teknik ayarlar. */
import {$, adres, alan, api, aramaKutusu, bildir, bosGenis, cekmece, degerler, eylem, git, h, ikon, listeSayfasi, pencere, sayi, sor, tablo, tarih, tarihSaat} from "../panel/cekirdek.js";
import {SISTEM_ADLARI, baglantiRozeti, deger, degisti, icerir, kimlik, menuDugmesi, satirMenusu, secim, sistemRozeti} from "./ortak.js";
import {hatirla, kullaniciTablosu} from "./kullanicilar.js";
import {firmaSil} from "./silme.js";

const telegramda = f => f.kanal === "telegram";
export function firmalar(kok) {
  const {p, alt} = adres();
  satirMenusu(id => h`<button type="button" data-eylem="firma-detay" data-id="${id}">${ikon("info")}Detayı görüntüle</button>
    <a href="#kullanicilar?firma=${id}">${ikon("users")}Kullanıcıları yönet</a>
    <button type="button" data-eylem="baglanti-kontrol" data-id="${id}">${ikon("plug")}Bağlantıyı kontrol et</button>
    <button type="button" data-eylem="kopyala" data-metin="${id}">${ikon("copy")}Firma kodunu kopyala</button>
    <button type="button" data-eylem="firma-detay" data-id="${id}" data-sekme="teknik">${ikon("wrench")}Teknik detaylar</button>`);
  const tazele = listeSayfasi(kok, {
    ust: h`<div class="filtre">${aramaKutusu("Firma, kimlik ya da bot", p.ara)}${secim("durum", "Sistem durumu", p.durum, [["", "Bütün durumlar"], ...Object.entries(SISTEM_ADLARI)])}</div>`,
    yukle: () => api("/yonetim/firma-listesi"),
    ciz: v => {
      const {p} = adres(), l = v.firmalar.filter(f => (!p.durum || f.sistem.durum === p.durum) && icerir(p.ara, f.ad, f.id, f.telegram.bot));
      if (!l.length) return v.firmalar.length ? bosGenis("Sonuç yok", "Aramayı ya da süzgeci değiştirin.") : bosGenis("Henüz firma yok", "İlk firmayı Ayarlar bölümündeki Gelişmiş Yönetim'den açın.", h`<a class="d" href="#ayarlar">Ayarlar'a git</a>`);
      return h`<div class="sik">${tablo([{ad: "Firma"}, {ad: "Tezgah firma kimliği"}, {ad: "Telegram botu"}, {ad: "Bağlantı"}, {ad: "Aktif bayi", sag: 1}, {ad: "Ürün", sag: 1}, {ad: "Bugün", sag: 1}, {ad: "Sistem durumu"}, {ad: "İşlemler", gizli: 1}],
        l.map(f => h`<tr class="tik ${f.durum === "aktif" ? "" : "pasif"}" data-eylem="firma-detay" data-id="${f.id}"><td class="ilk"><button type="button" class="bag" data-eylem="firma-detay" data-id="${f.id}">${f.ad}</button></td>
          <td class="sona">${kimlik(f.id)}</td><td class="tek" data-ad="Bot">${f.telegram.bagli ? "@" + f.telegram.bot : h`<span class="soluk">Bağlı değil</span>`}</td><td>${telegramda(f) ? baglantiRozeti(f.baglanti) : h`<span class="rozet">WhatsApp</span>`}</td>
          <td class="sag sona" data-ad="Aktif bayi">${deger(f.aktif_bayi)}</td><td class="sag sona" data-ad="Ürün">${deger(f.urun_sayisi)}</td><td class="sag sona" data-ad="Bugün">${deger(f.bugun_siparis)}</td><td class="ilk">${sistemRozeti(f.sistem)}</td>
          <td class="islem"><span class="kalemler"><button type="button" class="d k tek" data-eylem="panel-ac" data-id="${f.id}" aria-label="${f.ad}: Yönetim Panelini Aç">Yönetim Panelini Aç</button>${menuDugmesi(f.id, f.ad)}</span></td></tr>`), {ad: "Firmalar"})}</div>`;
    }});
  const ac = id => { git("firmalar"); detayAc(id); };
  if (alt) { history.replaceState(null, "", "#firmalar"); setTimeout(() => detayAc(alt)); }
  return async sessiz => { const x = adres().alt; if (x) return ac(x); return tazele(sessiz); };
}

/* ---------- detay ---------- */
let D = null, SEKME = "ozet", onbellek = false;
const SEKMELER = {ozet: ["Özet", ozet], kullanicilar: ["Kullanıcılar", kullanicilar], teknik: ["Teknik detaylar", teknik], ayar: ["Teknik ayarlar", ayar]};
function detayAc(id, sekme = "ozet") {
  SEKME = sekme; onbellek = false;
  return cekmece(async d => {
    if (!onbellek) { D = await api(`/yonetim/firmalar/${encodeURIComponent(id)}/detay`); hatirla(D, D.roller, D.bolumler); }
    onbellek = false;
    d.classList.add("genis-c");
    return {baslik: D.ad, alt: h`<p class="soluk kucuk">Açılış ${tarih(D.olusturuldu)}</p>`,
      govde: h`<div class="sekmeler" role="group" aria-label="Firma bölümleri">${Object.entries(SEKMELER).map(([k, [a]]) => h`<button type="button" data-eylem="firma-sekme" data-s="${k}" aria-pressed="${String(k === SEKME)}">${a}</button>`)}</div>${SEKMELER[SEKME][1](D)}`,
      ayak: h`<button type="button" class="d birincil" data-eylem="panel-ac" data-id="${D.id}">${ikon("external-link")}Yönetim Panelini Aç</button>${D.telegram.bagli ? h`<button type="button" class="d" data-eylem="baglanti-kontrol" data-id="${D.id}">${ikon("plug")}Bağlantıyı kontrol et</button>` : ""}`};
  });
}
eylem("firma-detay", b => detayAc(b.dataset.id, b.dataset.sekme));
eylem("firma-sekme", async b => { SEKME = b.dataset.s; onbellek = true; const d = b.closest("dialog"); await d.yenile(); $(`[data-s="${SEKME}"]`, d)?.focus(); $(".govde", d).scrollTop = 0; });

const satir = (a, d) => h`<div><dt>${a}</dt><dd>${d}</dd></div>`;
const kalan = a => a.kalan_gun > 0 ? `${a.kalan_gun} gün ${a.kalan_saat} saat kaldı` : `${a.kalan_saat} saat kaldı`;
/* [plan adı, ek bilgi, deneme düğmesi neden kapalı] */
function plan(f) {
  const a = f.abonelik;
  if (a.durduruldu) return ["Hizmet durduruldu", "Orkeflow Manager'dan durduruldu. Sipariş alınmaz, panel yalnız okunur", "Önce hizmet Manager'dan açılmalı."];
  if (f.whatsapp.test_firmasi) return ["Test firması", "Süresiz", "Test firması süresizdir."];
  if (a.plan === "baslamadi") return ["Deneme başlatılmadı", "Asistan bayilere cevap vermez", ""];
  if (a.plan === "deneme") return a.aktif ? ["Denemede", `${tarihSaat(a.bitis)}, ${kalan(a)}`, "Deneme hakkı kullanıldı."] : ["Deneme süresi doldu", tarihSaat(a.bitis), "Deneme hakkı kullanıldı."];
  if (a.plan === "aktif") return [a.aktif ? "Ücretli üyelik" : "Üyelik süresi doldu", `Bitiş ${tarih(a.bitis)}${a.aktif ? ", " + kalan(a) : ""}`, "Ücretli üyelikte deneme yok."];
  return ["Süresiz", "Bitiş tarihi yok", "Süresiz planda deneme yok."];
}
function ozet(f) {
  const t = f.telegram, [p, ek] = plan(f);
  return h`<section class="bolum"><div class="durum-kutu">${sistemRozeti(f.sistem)}<ul>${f.sistem.nedenler.length ? f.sistem.nedenler.map(n => h`<li>${n}</li>`) : h`<li class="soluk">Bilinen bir sorun yok.</li>`}</ul></div></section>
    <section class="bolum"><div class="kimlik-kutu"><div class="ust-s"><div><span class="soluk kucuk">Tezgah firma kimliği</span><strong>${f.id}</strong></div><button type="button" class="d" data-eylem="kopyala" data-metin="${f.id}">${ikon("copy")}Kopyala</button></div>
      <p>${f.manager.bagli ? "Bu firma Orkeflow Manager'daki firmayla eşleşmiş." : "Orkeflow Manager'daki ORK ile başlayan firma kodu değildir. Manager'da bu firmayı eşleştirirken buradaki kimliği yazın."}</p></div></section>
    <section class="bolum"><h3>Durum</h3><dl class="bilgi">
      ${satir("Telegram botu", t.bagli ? h`<a href="${t.link}" target="_blank" rel="noopener">@${t.bot}</a>` : "Bağlı değil")}${satir("Bağlantı", telegramda(f) ? baglantiRozeti(f.baglanti) : "WhatsApp kanalında")}
      ${satir("Üyelik", h`${p}<br><span class="soluk kucuk">${ek}</span>`)}${satir("Son başarılı kontrol", f.baglanti.son_basarili ? tarihSaat(f.baglanti.son_basarili) : "Henüz yok")}
      ${satir("Aktif bayi", deger(f.aktif_bayi))}${satir("Botu başlatan bayi", t.bagli ? t.bagli_bayi == null ? deger(null) : `${sayi(t.bagli_bayi)} / ${sayi(t.bayi)}` : "-")}
      ${satir("Ürün", deger(f.urun_sayisi))}${satir("Bugünkü sipariş", deger(f.bugun_siparis))}</dl></section>`;
}
function kullanicilar(f) {
  return h`<div class="filtre"><p class="soluk">Bu firmanın paneline girebilen kişiler.</p><span class="bosluk"></span><button type="button" class="d" data-eylem="kul-ekle" data-firma="${f.id}">${ikon("user-plus")}Kullanıcı ekle</button></div>
    ${f.kullanicilar.length ? kullaniciTablosu(f.kullanicilar.map(k => ({k, firma: f}))) : bosGenis("Kullanıcı yok", "Bu firmanın paneline şu an kimse giremiyor.")}`;
}
export const hataSatiri = (x, firmaGoster) => { const [ilk, ...kalan_] = x.hata.split("\n"); return h`<div class="kayit"><small>${tarihSaat(x.tarih)}${firmaGoster ? ` · ${x.firma}` : ""} · ${x.adim}</small><div class="metin">${ilk}</div>${kalan_.length ? h`<details><summary>Ayrıntı</summary><pre>${kalan_.join("\n")}</pre></details>` : ""}</div>`; };
const okunan = (l, ciz, yok) => l == null ? h`<div class="bos">Doğrulanamadı, bilgi okunamadı.</div>` : l.length ? l.map(ciz) : h`<div class="bos">${yok}</div>`;
function teknik(f) {
  const b = f.baglanti, t = f.teknik;
  return h`<section class="bolum"><h3>Bağlantı</h3><dl class="bilgi">${satir("Durum", baglantiRozeti(b))}${satir("Açıklama", b.aciklama)}${satir("Son kontrol", b.zaman ? tarihSaat(b.zaman) : "Henüz yok")}${satir("Son başarılı kontrol", b.son_basarili ? tarihSaat(b.son_basarili) : "Henüz yok")}</dl></section>
    <section class="bolum"><h3>Son 24 saat</h3><dl class="bilgi">${satir("Sistem hatası", deger(t.hata))}${satir("Gönderilemeyen mesaj", deger(t.gitmeyen))}${satir("Cevapsız bekleyen bayi mesajı", deger(t.takilan))}</dl></section>
    <section class="bolum"><h3>Teknisyenin açık bulguları</h3>${okunan(f.bulgular, x => h`<div class="kayit">${x.aciklama}<br><small>${sayi(x.sayi)} kez, son ${tarihSaat(x.son)}</small></div>`, "Açık bulgu yok.")}</section>
    <section class="bolum"><h3>Hata kayıtları</h3>${okunan(f.hatalar, x => hataSatiri(x), "Son 24 saatte hata yok.")}</section>
    <section class="bolum"><h3>Gönderilemeyen mesajlar</h3>${okunan(f.gitmeyenler, x => h`<div class="kayit"><small>${tarihSaat(x.tarih)} · ${x.tur} · ${x.alici}</small><div>${x.sebep}</div></div>`, "Gönderilemeyen mesaj yok.")}</section>`;
}
function ayar(f) {
  const t = f.telegram, [p, ek, neden] = plan(f), test = f.whatsapp.test_firmasi, aktif = f.durum === "aktif";
  const s = (baslik, yazi, dugme) => h`<div class="ayar-satir"><div><b>${baslik}</b><p>${yazi}</p></div><div class="dizi">${dugme}</div></div>`;
  return h`<section class="bolum"><h3>Telegram botu</h3>${s(t.bagli ? "@" + t.bot : "Bağlı bot yok", t.bagli ? "Yeni botlar Orkeflow Manager'dan bağlanır. Bağlı botu değiştirmek ya da elle açılmış botu kaldırmak buradan yapılır." : "Yeni botu Orkeflow Manager'dan bağlayın. BotFather'dan alınmış eski bir anahtar varsa buradan bağlanır.",
      h`<button type="button" class="d k" data-eylem="bot-bagla">${t.bagli ? "Botu değiştir" : "Anahtarla bağla"}</button>${t.bagli ? h`<button type="button" class="d k tehlike" data-eylem="bot-kaldir">Botu kaldır</button>` : ""}`)}
      ${telegramda(f) ? "" : s("Mesaj kanalı WhatsApp", "Bu firma hala eski kanalda. Geçince mesajlar Telegram botundan işlenir, eski kayıtlar durur.", h`<button type="button" class="d k" data-eylem="kanal-telegram">Telegram'a geç</button>`)}</section>
    <section class="bolum"><h3>Paneller</h3>${s(`Yazılı ${f.paneller.yazili ? "açık" : "kapalı"}, Sesli ${f.paneller.sesli_firma_id ? "açık" : "kapalı"}`, "Firmanın girişte açabildiği paneller. Sesli Sipariş için telefon hattının kaydı buradan eşleştirilir.",
      h`<button type="button" class="d k" data-eylem="paneller">Panelleri düzenle</button>`)}</section>
    <section class="bolum"><h3>Deneme ve üyelik</h3>${s(p, h`${ek}. ${f.manager.lisans ? "Bu firmanın deneme ve üyeliği Orkeflow Manager'dan yönetilir." : neden}`,
      f.manager.lisans ? "" : h`${neden ? "" : h`<button type="button" class="d k birincil" data-eylem="deneme-baslat">14 günlük denemeyi başlat</button>`}${test ? "" : h`<button type="button" class="d k" data-eylem="uyelik">${f.abonelik.plan === "aktif" ? "Üyelik süresini değiştir" : "Ücretli üyelik başlat"}</button>`}`)}</section>
    <section class="bolum"><h3>Firma</h3>${s(aktif ? "Firma açık" : "Firma durduruldu", aktif ? "Durdurulunca bayi mesajları işlenmez, kullanıcılar giremez. Veri silinmez." : "Açılınca mesajlar yeniden işlenir, kullanıcılar girebilir.", h`<button type="button" class="d k ${aktif ? "tehlike" : ""}" data-eylem="firma-durum">${ikon(aktif ? "power" : "play")}${aktif ? "Firmayı durdur" : "Firmayı aç"}</button>`)}
      ${test ? "" : s("Firmayı sil", "Bütün verisi kalıcı silinir, geri alınamaz. Önce firma durdurulur ve verileri indirilir.", h`<button type="button" class="d k tehlike" data-eylem="firma-sil">${ikon("trash")}Firmayı sil</button>`)}</section>`;
}

/* ---------- teknik ayar işlemleri (açık olan firmada) ---------- */
const yol = ek => `/yonetim/firmalar/${D.id}${ek}`;
eylem("bot-bagla", async () => {
  const t = D.telegram;
  const v = await pencere({baslik: t.bagli ? "Botu değiştir" : "Telegram botu bağla", dugme: t.bagli ? "Botu değiştir" : "Bağla", tehlike: t.bagli,
    aciklama: t.bagli ? `${D.ad} firmasında şu an @${t.bot} bağlı. Bot değişince bayiler eski bottan sipariş veremez, yeni botu başlatmaları gerekir.` : `${D.ad} firmasının bayileri siparişi bu bota yazacak.`,
    govde: h`<div class="alanlar">${alan({ad: "anahtar", etiket: "BotFather'ın verdiği anahtar", tur: "password", zorunlu: true, tam: true, autocomplete: "off", spellcheck: "false", ipucu: "Şifreli saklanır, bir daha hiçbir ekranda görünmez."})}</div>`, gonder: f => api(yol("/telegram"), degerler(f))});
  if (v) { bildir(`@${v.telegram.bot} bağlandı.`); await degisti(); }
});
eylem("paneller", async () => {
  let liste = [], uyari = "Bir sesli kayıt yalnız bir firmaya bağlanır.";
  try { liste = (await api("/yonetim/sesli-firmalar")).firmalar; } catch (x) { uyari = x.message; }
  const p = D.paneller, simdi = String(p.sesli_firma_id ?? "");
  const secenek = liste.filter(x => !x.bagli || x.bagli === D.id).map(x => [String(x.id), `${x.ad} (${x.kisa_ad})`]);
  if (simdi && !secenek.some(([d]) => d === simdi)) secenek.push([simdi, "Şu anki kayıt"]);
  const v = await pencere({baslik: "Paneller", aciklama: `${D.ad} kullanıcıları girişte yalnız burada açık olan panelleri kullanabilir. Siparişler silinmez.`, dugme: "Kaydet",
    govde: h`<div class="alanlar">${alan({ad: "yazili", etiket: "Yazılı Sipariş", tur: "select", deger: p.yazili ? "1" : "0", secenekler: [["1", "Açık"], ["0", "Kapalı"]], tam: true})}
      ${alan({ad: "sesli_firma_id", etiket: "Sesli Sipariş kaydı", tur: "select", deger: simdi, secenekler: [["", "Yok"], ...secenek], tam: true, ipucu: uyari})}</div>`,
    gonder: f => { const g = degerler(f); return api(yol("/paneller"), {yazili: g.yazili === "1", sesli_firma_id: g.sesli_firma_id}); }});
  if (v) { bildir("Paneller kaydedildi."); await degisti(); }
});
eylem("bot-kaldir", async () => { if (await sor(`@${D.telegram.bot} kaldırılsın mı?`, `${D.ad} bayilerinin mesajları sisteme gelmez olur. Bayi eşleşmeleri silinmez.`, "Botu kaldır", true)) { await api(yol("/telegram/kaldir"), {}); bildir("Bot kaldırıldı."); await degisti(); } });
eylem("kanal-telegram", async () => { if (await sor("Telegram'a geçilsin mi?", `${D.ad} firmasının mesajları artık Telegram botundan işlenir. WhatsApp kayıtları silinmez.`, "Telegram'a geç")) { await api(yol("/kanal"), {kanal: "telegram"}); bildir("Firma Telegram'a geçti."); await degisti(); } });
eylem("deneme-baslat", async () => {
  const bitis = new Date(Date.now() + 336 * 36e5).toLocaleString("tr-TR", {dateStyle: "long", timeStyle: "short"});
  if (await sor("14 günlük deneme başlasın mı?", `${D.ad} için deneme şimdi başlar, ${bitis} tarihinde biter. Bu hak bir kez verilir; uzatılamaz, geri alınamaz.`, "Denemeyi başlat")) { await api(yol("/deneme-baslat"), {}); bildir("Deneme başladı."); await degisti(); }
});
eylem("uyelik", async () => {
  const yerel = d => new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10), t = new Date(), bugun = yerel(t);
  t.setFullYear(t.getFullYear() + 1);
  const v = await pencere({baslik: "Ücretli üyelik", aciklama: `${D.ad} seçtiğiniz günün sonuna kadar ücretli üye olur. Şu anki planının yerine geçer.`, dugme: "Üyeliği kaydet",
    govde: h`<div class="alanlar">${alan({ad: "bitis", etiket: "Bitiş tarihi", tur: "date", deger: D.abonelik.plan === "aktif" ? D.abonelik.bitis.slice(0, 10) : yerel(t), min: bugun, zorunlu: true, tam: true})}</div>`, gonder: f => api(yol("/abonelik"), {islem: "baslat", ...degerler(f)})});
  if (v) { bildir("Üyelik kaydedildi."); await degisti(); }
});
eylem("firma-durum", async () => {
  const aktif = D.durum === "aktif";
  if (!await sor(aktif ? `${D.ad} durdurulsun mu?` : `${D.ad} yeniden açılsın mı?`, aktif ? "Gelen bayi mesajları işlenmez, kullanıcıları giremez. Veri silinmez, yeniden açabilirsiniz." : "Bayi mesajları işlenir, kullanıcıları yeniden girebilir.", aktif ? "Firmayı durdur" : "Firmayı aç", aktif)) return;
  await api(yol("/durum"), {durum: aktif ? "durduruldu" : "aktif"}); bildir(aktif ? "Firma durduruldu." : "Firma açıldı."); await degisti();
});
eylem("firma-sil", async b => { const d = b.closest("dialog"); if (await firmaSil(D.id)) { d.close(); window.dispatchEvent(new Event("tezgah:degisti")); } });
