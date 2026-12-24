/* Personel, Ayarlar ve Destek Merkezi. */
import {$, $$, O, adres, alan, api, bildir, bosGenis, degerler, eylem, formBagla, gecikmeli, h, hataKutusu, Hata, ikon, izinli, kopyala, listeSayfasi, pencere, sayi, sor, sorgu, tablo, tarihSaat, tel, yaz} from "./cekirdek.js";

const degisti = () => window.dispatchEvent(new Event("tezgah:degisti"));

/* ---------- personel ---------- */
let P = null;
export function personel(kok) {
  return listeSayfasi(kok, {
    ust: h`<div class="filtre"><p class="soluk">Herkes kendi e-postası ve şifresiyle girer, yalnız rolünün izin verdiği işleri yapar.</p><span class="bosluk"></span><button type="button" class="d birincil" data-eylem="personel-duzenle">${ikon("plus")}Personel ekle</button></div>`,
    yukle: () => api("/panel/personel"),
    ciz: v => { P = v; return v.personel.length ? tablo([{ad: "Ad"}, {ad: "Rol"}, {ad: "Son giriş"}, {ad: "Durum"}, {ad: "İşlemler", gizli: 1}], v.personel.map(k => h`<tr class="${k.aktif ? "" : "pasif"}"><td><b>${k.ad || "Adsız"}</b>${k.kendisi ? h` <span class="soluk">(siz)</span>` : ""}<span class="alt">${k.eposta}</span></td>
      <td>${k.rol_adi}${k.rol === "izleyici" ? h`<span class="alt">${k.bolumler.map(b => v.bolumler[b]).join(", ") || "Bölüm seçilmemiş"}</span>` : ""}</td><td class="tek sayi">${k.son_giris ? tarihSaat(k.son_giris) : h`<span class="soluk">Hiç girmedi</span>`}</td>
      <td>${!k.aktif ? h`<span class="rozet">${ikon("ban")}Kapalı</span>` : k.sifre_bekliyor ? h`<span class="rozet uyari">${ikon("clock")}İlk girişi bekleniyor</span>` : h`<span class="rozet iyi">${ikon("check")}Açık</span>`}</td>
      <td class="islem"><span class="kalemler"><button type="button" class="d k" data-eylem="personel-duzenle" data-id="${k.id}">Düzenle</button>${k.kendisi ? "" : h`<button type="button" class="d k" data-eylem="personel-sifre" data-id="${k.id}">Yeni şifre</button><button type="button" class="d k ${k.aktif ? "tehlike" : ""}" data-eylem="personel-aktif" data-id="${k.id}">${k.aktif ? "Hesabı kapat" : "Hesabı aç"}</button>`}</span></td></tr>`), {ad: "Personel"})
      : bosGenis("Personel hesabı yok", v.eklenebilir ? "Ekibinizi ekleyin, herkes kendi hesabıyla çalışsın." : "Bu kurulumda tek şifre kullanılıyor."); }});
}
async function sifreGoster(v, yeni) {
  if (v.eposta_gonderildi) { bildir(`Giriş bilgisi ${v.eposta} adresine gönderildi.`); return; }
  await pencere({baslik: yeni ? "Personel eklendi" : "Yeni geçici şifre hazır", aciklama: "E-posta gönderilemedi. Bu geçici şifreyi personele siz iletin; bir daha gösterilmez. İlk girişte kendi şifresini belirler.",
    govde: h`<dl class="bilgi" style="margin-top:16px"><div><dt>E-posta</dt><dd>${v.eposta}</dd></div><div><dt>Geçici şifre</dt><dd class="sayi">${v.gecici_sifre}</dd></div></dl><button type="button" class="d" style="margin-top:14px" data-eylem="kopyala" data-metin="${v.gecici_sifre}">${ikon("copy")}Şifreyi kopyala</button>`, dugme: "", vazgec: "Kapat"});
}
eylem("personel-duzenle", async b => {
  const k = P.personel.find(x => x.id == b.dataset.id);
  const v = await pencere({baslik: k ? k.ad || k.eposta : "Personel ekle", aciklama: k ? k.eposta : "Geçici şifre e-postayla gider, ilk girişte kendi şifresini belirler.",
    govde: h`<div class="alanlar">${alan({ad: "ad", etiket: "Adı soyadı", deger: k?.ad, zorunlu: true, tam: !!k, maxlength: 80, autocomplete: "off"})}${k ? "" : alan({ad: "eposta", etiket: "E-posta", tur: "email", zorunlu: true, autocomplete: "off"})}${alan({ad: "telefon", etiket: "Telegram telefonu", tur: "tel", deger: k?.telefon ? tel(k.telefon) : "", tam: true, placeholder: "05XX XXX XX XX", ipucu: "İsteğe bağlı. Bu numarayla firmanın botuna girince siparişleri rolünün izin verdiği kadar Telegram'dan yönetir", autocomplete: "off"})}
      ${k?.kendisi ? "" : h`<div class="alan tam" data-alan="rol"><span class="etiket">Rol</span><div class="secimler">${P.roller.map(r => h`<label class="secim"><input type="radio" name="rol" value="${r.rol}" data-isaret="${(k?.rol || "siparis") === r.rol ? 1 : ""}"><span><b>${r.ad}</b><span>${r.aciklama}</span></span></label>`)}</div><div class="hata-yazi"></div></div>
      <div class="alan tam" data-alan="bolumler" hidden><span class="etiket">Görebileceği bölümler</span><div class="gunler">${Object.entries(P.bolumler).map(([x, a]) => h`<label class="secim"><input type="checkbox" value="${x}" data-bolum data-isaret="${k?.bolumler.includes(x) ? 1 : ""}">${a}</label>`)}</div><div class="hata-yazi"></div></div>`}</div>`,
    hazir: d => { $$("[data-isaret='1']", d).forEach(i => { i.checked = true; }); const goster = () => { const x = $('[data-alan="bolumler"]', d); if (x) x.hidden = $('[name="rol"]:checked', d)?.value !== "izleyici"; }; d.addEventListener("change", goster); goster(); },
    gonder: f => { const g = degerler(f); if (!k?.kendisi) g.bolumler = $$("[data-bolum]:checked", f).map(i => i.value); return api("/panel/personel" + (k ? "/" + k.id : ""), g); }});
  if (!v) return;
  degisti();
  if (k) bildir("Personel kaydedildi."); else await sifreGoster(v, true);
});
eylem("personel-sifre", async b => { const k = P.personel.find(x => x.id == b.dataset.id); if (await sor(`${k.ad || k.eposta} için yeni şifre`, "Eski şifresi çalışmaz olur, açık oturumu kapanır.", "Geçici şifre üret")) { await sifreGoster(await api(`/panel/personel/${k.id}/sifre`, {}), false); degisti(); } });
eylem("personel-aktif", async b => { const k = P.personel.find(x => x.id == b.dataset.id); if (k.aktif && !await sor(`${k.ad || k.eposta} hesabı kapatılsın mı?`, "Panele giremez, açık oturumu kapanır. İstediğinizde yeniden açabilirsiniz.", "Hesabı kapat", true)) return; await api(`/panel/personel/${k.id}`, {aktif: !k.aktif}); bildir(k.aktif ? "Hesap kapatıldı." : "Hesap açıldı."); degisti(); });

/* ---------- ayarlar: her sekme yalnız kendi alanlarını kaydeder ---------- */
const GUN = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"];
const gunSecimi = v => h`<div class="alan tam" data-alan="calisma_gunleri"><span class="etiket">Çalışma günleri</span><div class="gunler">${GUN.map((g, i) => h`<label class="secim"><input type="checkbox" data-gun value="${i + 1}" data-isaret="${(v.calisma_gunleri || "1,2,3,4,5").includes(i + 1) ? 1 : ""}">${g}</label>`)}</div><div class="hata-yazi"></div></div>`;
const rapNo = v => alan({ad: "toptanci_telefon", etiket: "Rapor numarası", tur: "tel", deger: v.toptanci_telefon ? tel(v.toptanci_telefon) : "", zorunlu: true, ipucu: "Yeni sipariş haberi ve gün sonu raporu bu kişiye gider", placeholder: "05XX XXX XX XX"});
const AYAR = {
  firma: ["Firma bilgileri", "Panelde, bayilere giden mesajlarda ve raporlarda görünür.", v => h`${alan({ad: "firma_adi", etiket: "Firma adı", deger: v.firma_adi, zorunlu: true, tam: true, maxlength: 80})}${alan({ad: "yetkili_adi", etiket: "Yetkili kişi", deger: v.yetkili_adi, maxlength: 80})}${alan({ad: "firma_telefon", etiket: "İletişim telefonu", tur: "tel", deger: v.firma_telefon ? tel(v.firma_telefon) : "", ipucu: "Bayiler sizi aramak isterse bu numarayı görür"})}`],
  saatler: ["Çalışma saatleri", "Saat dışında gelen siparişler alınır, ertesi iş günü işlenecek diye işaretlenir.", v => h`${gunSecimi(v)}${alan({ad: "calisma_baslangic", etiket: "Açılış", tur: "time", deger: v.calisma_baslangic || "09:00"})}${alan({ad: "calisma_bitis", etiket: "Kapanış", tur: "time", deger: v.calisma_bitis || "18:00"})}`],
  onay: ["Sipariş onayı", "Gelen siparişin hazırlanmadan önce kontrol edilip edilmeyeceği.", v => h`<div class="alan tam" data-alan="personel_kontrolu"><div class="secimler">${[["acik", "Önce personel onaylasın", "Sipariş Onay Merkezi'ne düşer, siz onaylayınca hazırlanır."], ["kapali", "Doğrudan işleme girsin", "Bayi onayladığı anda sipariş kabul edilir."]].map(([k, a, y]) => h`<label class="secim"><input type="radio" name="personel_kontrolu" value="${k}" data-isaret="${v.personel_kontrolu === k ? 1 : ""}"><span><b>${a}</b><span>${y}</span></span></label>`)}</div><div class="hata-yazi"></div></div>`],
  gonderim: ["Mesaj gönderimi", "Bayilere yazılan cevapların nasıl gittiği."],
  sablonlar: ["Mesaj şablonları", "Botun kullandığı metinler. Süslü parantez içindeki alanlar kendiliğinden dolar."],
  rapor: ["Gün sonu raporu", "Sipariş olan her gün kendiliğinden gider.", v => h`${alan({ad: "icmal_saati", etiket: "Gönderim saati", tur: "time", deger: v.icmal_saati || "18:30"})}${alan({ad: "rapor_kanali", etiket: "Nereden gitsin", deger: v.rapor_kanali, secenekler: [["telegram", "Telegram"], ["eposta", "E-posta"], ["ikisi", "Telegram ve e-posta"]]})}${rapNo(v)}${alan({ad: "rapor_eposta", etiket: "Rapor e-postası", tur: "email", deger: v.rapor_eposta, ipucu: "E-posta seçiliyse gerekli"})}`],
  bildirimler: ["Bildirimler", "Hangi haber nereye gider."],
  guvenlik: ["Hesap güvenliği", "Panele giriş bilgileriniz."],
};
const oku = f => { const g = degerler(f); const gunler = $$("[data-gun]", f); if (gunler.length) g.calisma_gunleri = gunler.filter(i => i.checked).map(i => +i.value); return {...g, kismi: 1}; };
const isaretle = k => $$("[data-isaret='1']", k).forEach(i => { i.checked = true; });
export function ayarlar(kok) {
  let cizilen = null;
  return async sessiz => {
    const s = AYAR[adres().alt] ? adres().alt : "firma";
    if (sessiz || cizilen === s) return;     // yarım kalan form düzenli yenilemede silinmez
    cizilen = s;
    const [baslik, aciklama, form] = AYAR[s];
    const cerceve = ic => yaz(kok, h`<nav class="sekmeler" aria-label="Ayar bölümleri">${Object.entries(AYAR).map(([k, x]) => k === s ? h`<a href="#ayarlar/${k}" aria-current="page">${x[0]}</a>` : h`<a href="#ayarlar/${k}">${x[0]}</a>`)}</nav><section class="kart ayar-kart"><header><div><h2>${baslik}</h2><p>${aciklama}</p></div></header>${ic}</section>`);
    try {
      if (form) {
        const v = await api("/panel/firma");
        if (cizilen !== s || !kok.isConnected) return;
        cerceve(h`<form class="govde" novalidate><div class="alanlar">${form(v)}</div><div class="genel-hata" role="alert"></div><div style="margin-top:20px"><button class="d birincil">Kaydet</button></div></form>`);
        isaretle(kok);
        formBagla($("form", kok), async f => { await api("/panel/firma", oku(f)); bildir("Ayarlar kaydedildi."); degisti(); });
      } else if (s === "sablonlar") { const v = await api("/panel/mesajlar"); if (cizilen === s) sablonlar(cerceve, kok, v.mesajlar); }
      else if (s === "gonderim") gonderim(cerceve, kok);
      else if (s === "bildirimler") { const v = await api("/panel/firma"); if (cizilen === s) bildirimAyari(cerceve, v); }
      else cerceve(h`<div class="govde"><dl class="bilgi"><div><dt>E-posta</dt><dd>${O.veri.kullanici || "Tek şifreli kurulum"}</dd></div><div><dt>Rol</dt><dd>${O.veri.rol_adi}</dd></div></dl>${O.veri.cok_firma ? h`<div class="dizi" style="margin-top:18px"><a class="d" href="/sifre">${ikon("key-round")}Şifremi değiştir</a></div><p class="soluk kucuk" style="margin-top:14px">Şifreniz değişince diğer cihazlardaki oturumlarınız kapanır. ${izinli("personel") ? "Personelin şifresini Personel bölümünden yenilersiniz." : ""}</p>` : h`<p class="soluk kucuk" style="margin-top:14px">Şifre değişikliği için Orkeflow ile iletişime geçin.</p>`}</div>`);
    } catch (x) { if (!(x instanceof Hata)) console.error(x); if (cizilen === s) { cizilen = null; cerceve(hataKutusu(x)); } }
  };
}
function gonderim(cerceve, kok) {
  const oto = O.veri.gonderim_modu === "otomatik", ork = O.veri.yonetim;
  cerceve(h`<form class="govde" novalidate>${ork ? h`<div class="alanlar"><div class="alan tam" data-alan="mod"><div class="secimler">${[["onay", "Önce onay beklesin", "Mesajlar Mesaj Merkezi'nde bekler, siz Gönder'e basınca gider."], ["otomatik", "Kendiliğinden gitsin", "Bot bayiye beklemeden cevap verir."]].map(([k, a, y]) => h`<label class="secim"><input type="radio" name="mod" value="${k}" data-isaret="${(k === "otomatik") === oto ? 1 : ""}"><span><b>${a}</b><span>${y}</span></span></label>`)}</div><div class="hata-yazi"></div></div></div><div class="genel-hata" role="alert"></div><div style="margin-top:20px"><button class="d birincil">Kaydet</button></div>`
    : h`<dl class="bilgi"><div><dt>Şu anki düzen</dt><dd>${oto ? "Mesajlar kendiliğinden gidiyor" : "Mesajlar onayınızı bekliyor"}</dd></div></dl><p style="margin-top:14px">${oto ? "Bot bayilerinize beklemeden cevap verir." : "Bayilere yazılan cevaplar Mesaj Merkezi'nde bekler, siz Gönder'e basınca gider."}</p><p class="soluk kucuk" style="margin-top:8px">Bu düzeni Orkeflow değiştirir. <a href="#destek">Destek Merkezi'nden</a> isteyebilirsiniz.</p>`}</form>`);
  isaretle(kok);
  if (ork) formBagla($("form", kok), async f => { await api("/panel/gonderim-modu", {mod: f.elements.mod.value}); bildir("Gönderim düzeni kaydedildi."); degisti(); });
}
function bildirimAyari(cerceve, v) {
  const kisi = v.toptanci_telefon ? tel(v.toptanci_telefon) : "Rapor numarası yazılmamış", hat = O.veri.kanal === "telegram" ? "Telegram" : "WhatsApp";
  const satir = (ne, nereye, kim) => h`<tr><td>${ne}</td><td>${nereye}</td><td>${kim}</td></tr>`;
  cerceve(h`<div class="tablo-kap" style="margin-top:8px"><table><thead><tr><th scope="col">Haber</th><th scope="col">Yer</th><th scope="col">Alıcı</th></tr></thead><tbody>${satir("Yeni sipariş", hat, kisi)}${satir("Gün sonu raporu", {telegram: hat, eposta: "E-posta", ikisi: `${hat} ve e-posta`}[v.rapor_kanali] || hat, v.rapor_kanali === "eposta" ? v.rapor_eposta || "Adres yazılmamış" : v.rapor_kanali === "ikisi" ? `${kisi}, ${v.rapor_eposta}` : kisi)}${satir("Destek cevabı", `Panel ve ${hat}`, kisi)}${satir("Onay bekleyen sipariş, kritik stok, gidemeyen mesaj", "Panel", "Yetkisi olan personel")}</tbody></table></div><div class="notlar">Alıcıyı <a href="#ayarlar/rapor">Gün sonu raporu</a> sekmesinden değiştirebilirsiniz.</div>`);
}
function sablonlar(cerceve, kok, liste) {
  cerceve(h`<div style="margin-top:10px">${liste.map(m => h`<details class="sablon"><summary>${ikon("chevron-right")}${m.baslik}${m.degisti ? h` <span class="rozet uyari">Değiştirildi</span>` : ""}</summary><form novalidate data-a="${m.anahtar}"><div class="alan" data-alan="metin"><label for="m-${m.anahtar}" class="gizli">${m.baslik}</label><textarea id="m-${m.anahtar}" name="metin" rows="${Math.min(12, m.metin.split("\n").length + 2)}" maxlength="1500">${m.metin}</textarea><small>Kullanılabilecek alanlar: ${m.degiskenler} {firma} {firma_telefon}</small><div class="hata-yazi"></div></div>
    <div class="genel-hata" role="alert"></div><div class="dizi" style="margin-top:12px"><button class="d birincil k">Kaydet</button><button class="d k" name="don">İlk haline döndür</button></div></form></details>`)}</div>`);
  $$("form[data-a]", kok).forEach(f => {
    f.addEventListener("submit", e => { f.don_ = e.submitter?.name === "don"; }, true);
    formBagla(f, async () => {
      if (f.don_ && !await sor("Mesaj ilk haline dönsün mü?", "Yaptığınız değişiklik silinir.", "Döndür")) return;
      const v = await api("/panel/mesajlar/" + f.dataset.a, f.don_ ? {varsayilana_don: true} : {metin: f.elements.metin.value});
      f.elements.metin.value = v.metin; bildir(f.don_ ? "Mesaj ilk haline döndü." : "Mesaj kaydedildi.");
    });
  });
}
export async function ilkKurulum() {
  const v = await api("/panel/firma");
  const r = await pencere({baslik: "Hoş geldiniz", aciklama: "Başlamadan önce firma bilgilerinizi kontrol edin. Sonra Ayarlar bölümünden değiştirebilirsiniz.", genis: true, vazgec: "Sonra yaparım",
    govde: h`<div class="alanlar">${AYAR.firma[2](v)}${rapNo(v)}${alan({ad: "icmal_saati", etiket: "Gün sonu raporu saati", tur: "time", deger: v.icmal_saati || "18:30"})}${AYAR.saatler[2](v)}</div>`, hazir: isaretle, gonder: f => api("/panel/firma", oku(f))});
  if (r) { bildir("Firma bilgileri kaydedildi."); degisti(); }
}

/* ---------- destek ---------- */
const acik = b => ["yeni", "inceleniyor"].includes(b.durum);
const DSEKME = {acik: ["Açık", b => b.durum === "yeni" && !b.firmaya_cevap], incelenen: ["İncelenen", b => b.durum === "inceleniyor" && !b.firmaya_cevap], cevaplanan: ["Cevaplanan", b => acik(b) && !!b.firmaya_cevap], cozulen: ["Çözülen", b => b.durum === "cozuldu"], gecmis: ["Geçmiş", () => true]};
let D = null;
let ilkSekme = null;
export function destek(kok) {
  ilkSekme = null;
  return listeSayfasi(kok, {
    ust: h`<div class="filtre"><p class="soluk">Bir sorun yaşarsanız ya da bir isteğiniz varsa yazın. Cevap bu ekrana gelir.</p><span class="bosluk"></span><button type="button" class="d birincil" data-eylem="destek-yeni">${ikon("plus")}Yeni talep</button></div><nav class="sekmeler" aria-label="Talepler"></nav>`,
    yukle: () => api("/panel/hata-bildirimleri"),
    sonra: v => { const s = secim(v); yaz($(".sekmeler", kok), Object.entries(DSEKME).map(([k, [a, f]]) => { const n = sayi(v.bildirimler.filter(f).length); return k === s ? h`<a href="#destek/${k}" aria-current="page">${a}<span>${n}</span></a>` : h`<a href="#destek/${k}">${a}<span>${n}</span></a>`; }));
      if (v.okunmamis && izinli("ayarlar")) api("/panel/hata-bildirimleri/okundu", {}).catch(() => {}); },
    ciz: v => { D = v; const s = secim(v), l = v.bildirimler.filter(DSEKME[s][1]);
      return l.length ? h`<div>${l.map(b => h`<article class="govde" style="border-top:1px solid var(--cizgi)"><div class="dizi" style="justify-content:space-between"><b>${b.konu_adi}</b><span class="rozet ${b.durum === "cozuldu" ? "iyi" : b.durum === "inceleniyor" ? "uyari" : ""}">${b.durum_adi}</span></div><p class="soluk kucuk sayi">${tarihSaat(b.olusturma)}${b.bayi ? `, bayi ${tel(b.bayi)}` : ""}</p><p class="metin" style="margin-top:8px">${b.aciklama}</p>
        ${b.firmaya_cevap ? h`<div class="mesaj-metni" style="margin-top:10px"><b>Orkeflow'un cevabı${b.yeni_cevap ? " (yeni)" : ""}</b>\n${b.firmaya_cevap}</div>` : ""}</article>`)}</div>` : bosGenis(s === "gecmis" ? "Henüz talebiniz yok" : "Bu bölümde talep yok", s === "gecmis" ? "Yeni talep düğmesiyle bize yazabilirsiniz." : "Eski talepleriniz Geçmiş sekmesinde durur."); }});
}
function secim(v) { const a = adres().alt; return DSEKME[a] ? a : ilkSekme ??= v.okunmamis ? "gecmis" : v.bildirimler.some(DSEKME.acik[1]) ? "acik" : "gecmis"; }
eylem("destek-yeni", async () => {
  const konular = D?.konular || (await api("/panel/hata-bildirimleri")).konular, secilen = new Map();
  const v = await pencere({baslik: "Yeni destek talebi", aciklama: "Ne olduğunu kısaca anlatın. Son kayıtlarınız incelemeyi hızlandırmak için talebe kendiliğinden eklenir.", dugme: "Gönder", genis: true,
    govde: h`<div class="alanlar">${alan({ad: "konu", etiket: "Konu", zorunlu: true, secenekler: [["", "Seçin"], ...Object.entries(konular)]})}${alan({ad: "olay_zamani", etiket: "Ne zaman oldu", tur: "datetime-local", ipucu: "Biliyorsanız"})}
      ${izinli("bayi.gor") ? h`${alan({ad: "bayi", etiket: "Hangi bayi", tam: true, list: "destek-bayi", autocomplete: "off", ipucu: "Belirli bir bayiyle ilgiliyse adını yazıp listeden seçin"})}<datalist id="destek-bayi"></datalist>` : ""}${alan({ad: "aciklama", etiket: "Ne oldu", tur: "uzun", tam: true, rows: 5, zorunlu: true, maxlength: 2000, placeholder: "Örnek: Bayi dün akşam sipariş verdi ama onay mesajı gelmedi."})}</div>`,
    hazir: d => { const i = $('[name="bayi"]', d); i?.addEventListener("input", gecikmeli(async () => { if (i.value.trim().length < 2 || secilen.has(i.value)) return; try { const r = await api("/panel/bayiler" + sorgu({ara: i.value.trim(), boyut: 12})); r.bayiler.forEach(b => secilen.set(`${b.bayi_adi} (${tel(b.telefon)})`, b.telefon)); yaz($("#destek-bayi", d), r.bayiler.map(b => h`<option value="${b.bayi_adi} (${tel(b.telefon)})">`)); } catch {} })); },
    gonder: f => { const g = degerler(f); return api("/panel/hata-bildir", {...g, bayi: secilen.get(g.bayi) || g.bayi || ""}); }});
  if (v) { bildir(v.mukerrer ? "Bu talebi az önce göndermiştiniz, ikinci kez açılmadı." : "Talebiniz alındı. Cevabı bu ekranda göreceksiniz.", v.mukerrer ? "bilgi" : "basari"); degisti(); }
});
