/* Siparişler, Onay Merkezi ve sipariş çekmecesi. */
import {$, $$, O, adres, alan, api, cekmeceTazele, aramaKutusu, bildir, bosGenis, cekmece, dosyaYolu, durumAdi, durumRozeti, durumSade, eylem, filtrele, girdi, h, ikon, izinli, listeSayfasi, para, pencere, sayfalama, sayi, sor, sorgu, sure, tablo, tarihSaat, tel, yazdir, yaz, Hata} from "./cekirdek.js";

const degisti = () => window.dispatchEvent(new Event("tezgah:degisti"));
const FILTRELER = ["ara", "no", "bayi", "telefon", "bas", "bit", "durum", "olagan", "fiyat_eksik", "stok_sorunu", "talep", "gecerli", "bayi_id", "sirala", "artan"];
const secili = p => Object.fromEntries(FILTRELER.filter(a => p[a]).map(a => [a, p[a]]));

export function siparisSatirEtiketleri(s, yazi) {
  const u = s.uyarilar, l = [u.olagan && ["hata", "triangle-alert", "Olağan dışı miktar"], u.fiyat_eksik && ["uyari", "tag", "Fiyat eksik"], u.stok_sorunu && ["uyari", "package-x", "Stok bilgisi yok"]].filter(Boolean);
  if (yazi) return l.map(x => x[2]).join(", ");
  return l.map(([r, i, y]) => h`<span class="rozet ${r}">${ikon(i)}${y}</span>`);
}
const cip = (p, f, ad) => h`<button type="button" class="cip" data-eylem="cip" data-f="${f}" aria-pressed="${String(p[f] === "1")}">${ad}</button>`;

export function siparisler(kok) {
  const p0 = adres().p;
  const tazele = listeSayfasi(kok, {
    ust: h`<div class="filtre">${aramaKutusu("Bayi, sipariş no ya da telefon", p0.ara)}
        <input class="kutu" type="date" data-filtre="bas" aria-label="Başlangıç tarihi" max="${O.veri.bugun}"><input class="kutu" type="date" data-filtre="bit" aria-label="Bitiş tarihi" max="${O.veri.bugun}">
        <select class="kutu" data-filtre="durum" aria-label="Durum"><option value="">Bütün durumlar</option>${Object.entries(O.veri.durumlar).map(([k, a]) => h`<option value="${k}">${a}</option>`)}</select>
        <span class="bosluk"></span><span class="dizi" data-indir></span></div>
      <div class="filtre" data-cipler></div>`,
    yukle: () => {
      const p = adres().p, s = secili(p), q = sorgu(s);
      for (const a of ["bas", "bit", "durum"]) { const e = $(`[data-filtre="${a}"]`, kok); if (e !== document.activeElement) e.value = p[a] || ""; }
      const ara = $("[data-ara]", kok); if (ara !== document.activeElement) ara.value = p.ara || "";
      yaz($("[data-indir]", kok), h`<a class="d" href="${dosyaYolu("/panel/siparisler.xlsx" + q)}">${ikon("file-spreadsheet")}Excel</a><a class="d" href="${dosyaYolu("/panel/siparisler.pdf" + q)}">${ikon("file-text")}PDF</a><button type="button" class="d" data-eylem="siparisler-yazdir">${ikon("printer")}Yazdır</button>`);
      const varMi = Object.keys(s).some(k => !["sirala", "artan"].includes(k));
      yaz($("[data-cipler]", kok), h`${cip(p, "olagan", "Olağan dışı miktar")}${cip(p, "fiyat_eksik", "Eksik fiyat")}${cip(p, "stok_sorunu", "Stok sorunu")}${cip(p, "talep", "Bayi talebi var")}${p.gecerli ? cip(p, "gecerli", "İptaller hariç") : ""}
        ${p.bayi_id ? h`<button type="button" class="cip" data-eylem="bayi-filtre-kaldir" aria-pressed="true">Bayi: ${p.bayi_adi || "seçili"}</button>` : ""}${varMi ? h`<button type="button" class="d duz k" data-eylem="filtre-temizle">${ikon("x")}Filtreleri temizle</button>` : ""}`);
      return api("/panel/siparisler" + sorgu({...s, sayfa: p.sayfa}));
    },
    ciz: v => {
      const p = adres().p;
      if (!v.adet) return Object.keys(secili(p)).length ? bosGenis("Bu filtreye uyan sipariş yok", "Tarih aralığını genişletin ya da filtreleri temizleyin.", h`<button type="button" class="d" data-eylem="filtre-temizle">Filtreleri temizle</button>`)
        : bosGenis("Henüz sipariş yok", "Bayileriniz bota sipariş yazdığında burada görünür.");
      return h`${tablo([{ad: "Sipariş no", sirala: "no"}, {ad: "Tarih", sirala: "tarih"}, {ad: "Bayi", sirala: "bayi"}, {ad: "Kalem", sag: 1}, {ad: "Toplam", sag: 1, sirala: "toplam"}, {ad: "Durum", sirala: "durum"}, {ad: "İşlemler", gizli: 1}],
        v.siparisler.map(s => h`<tr class="tik" data-eylem="siparis-ac" data-no="${s.siparis_no}"><td><button type="button" class="bag sayi tek" data-eylem="siparis-ac" data-no="${s.siparis_no}">${s.siparis_no}</button></td><td class="tek sayi">${tarihSaat(s.tarih)}</td><td>${s.bayi_adi}<span class="alt sayi">${tel(s.telefon)}</span></td>
          <td class="sag" data-ad="Kalem">${s.kalem_sayisi}</td><td class="sag sona">${para(s.toplam)}</td><td><span class="rozetler">${durumRozeti(s.durum)}${siparisSatirEtiketleri(s)}</span></td>
          <td class="islem"><span class="kalemler">${hizli(s)}</span></td></tr>`), {sirala: p.sirala || "tarih", artan: p.artan === "1", ad: "Siparişler"})}
        <div class="notlar">${sayi(v.adet)} sipariş. İptaller hariç toplam <b class="sayi">${para(v.tutar)}</b>${v.iptal_adet ? `, ${sayi(v.iptal_adet)} iptal ayrı` : ""}.</div>${sayfalama(v, "sipariş")}`;
    }});
  return tazele;
}
eylem("filtre-temizle", () => { const a = adres(); history.replaceState(null, "", "#" + a.bolum); $$("[data-ara]").forEach(x => { x.value = ""; }); window.dispatchEvent(new Event("hashchange")); });
eylem("bayi-filtre-kaldir", () => filtrele({bayi_id: "", bayi_adi: ""}));
eylem("siparisler-yazdir", async () => {
  const s = secili(adres().p), l = []; let v;
  for (let i = 1; i <= 10; i++) { v = await api("/panel/siparisler" + sorgu({...s, sayfa: i, boyut: 100})); l.push(...v.siparisler); if (l.length >= v.adet) break; }
  yazdir(h`<h1>Sipariş listesi</h1><p>${O.veri.firma} · ${O.veri.zaman} · ${sayi(v.adet)} sipariş, iptaller hariç ${para(v.tutar)}${l.length < v.adet ? ` · ilk ${sayi(l.length)} kayıt basıldı, tamamı Excel dosyasında` : ""}</p>
    <table><thead><tr><th>Sipariş no</th><th>Tarih</th><th>Bayi</th><th class="sag">Kalem</th><th class="sag">Toplam</th><th>Durum</th></tr></thead><tbody>${l.map(x => h`<tr><td>${x.siparis_no}</td><td>${tarihSaat(x.tarih)}</td><td>${x.bayi_adi}</td><td class="sag">${x.kalem_sayisi}</td><td class="sag">${para(x.toplam)}</td><td>${durumAdi(x.durum)}</td></tr>`)}</tbody></table>`);
});

/* ---------- işlemler ---------- */
const SONRAKI = {yeni: ["hazirlaniyor", "Hazırlanıyor yap"], sabah_islenecek: ["hazirlaniyor", "Hazırlanıyor yap"], hazirlaniyor: ["hazir", "Hazır yap"], hazir: ["yolda", "Yola çıkar"], yolda: ["teslim", "Teslim edildi"]};
const B = (e, s, yazi, i, sinif = "") => h`<button type="button" class="d ${sinif}" data-eylem="${e}" data-no="${s.siparis_no}" data-surum="${s.surum}">${ikon(i)}${yazi}</button>`;
const bekliyor = s => s.durum.startsWith("kontrol_bekliyor");
function hizli(s) {
  if (bekliyor(s)) return izinli("siparis.karar") ? B("siparis-ac", s, "İncele", "eye", "k") : "";
  const n = SONRAKI[durumSade(s.durum)];
  return n && izinli("siparis.ilerlet") ? h`<button type="button" class="d k" data-eylem="siparis-ilerlet" data-no="${s.siparis_no}" data-surum="${s.surum}" data-durum="${n[0]}">${n[1]}</button>` : "";
}
async function islem(fn) {   // kayıt başkası tarafından değiştiyse güncel hali göster
  try { return await fn(); }
  catch (x) { if (x instanceof Hata && x.kod === 409) { cekmeceTazele(); degisti(); } throw x; }
}
const bitti = async yazi => { bildir(yazi); degisti(); await cekmeceTazele(); };
const YOLA = {yolda: ["yola çıksın mı?", "Yola çıkış saati kaydedilir. Bayiye siparişinin yola çıktığı haber verilir.", "Yola çıkar"], teslim: ["teslim edildi mi?", "Teslimat, bayinin doğrulaması olmadan sizin adınıza kaydedilir. Bayiye haber verilir.", "Teslim edildi"]};
const haberVarsa = v => (v.gonderim || []).length ? " " + haber(v) : "";
const haber = v => { const g = (v.gonderim || [])[0]?.durum; return g === "gonderildi" ? "Bayiye haber gitti." : g === "bekliyor" ? "Bayiye gidecek mesaj, Mesaj Merkezi'nde gönderim onayınızı bekliyor." : "Bayiye haber gidemedi, Mesaj Merkezi'nden yeniden deneyebilirsiniz."; };
const yolu = no => `/panel/siparis/${encodeURIComponent(no)}`;

eylem("siparis-ilerlet", async b => {
  const d = b.dataset;
  const soru = YOLA[d.durum];
  if (soru && !await sor(`${d.no} ${soru[0]}`, soru[1], soru[2])) return;
  const v = await islem(() => api(yolu(d.no) + "/durum", {durum: d.durum, surum: d.surum}));
  await bitti(`${d.no}: ${durumAdi(d.durum)}.${haberVarsa(v)}`);
});
eylem("siparis-onayla", async b => {
  const {no, surum} = b.dataset;
  if (!await sor(`${no} onaylansın mı?`, "Sipariş hazırlanmaya geçer. Bayiye siparişinin onaylandığı haber verilir.", "Onayla")) return;
  const v = await islem(() => api(yolu(no) + "/karar", {karar: "onay", surum}));
  await bitti(`${no} onaylandı. ${haber(v)}`);
});
eylem("siparis-reddet", async b => {
  const {no, surum} = b.dataset;
  const v = await pencere({baslik: `${no} reddedilsin mi?`, aciklama: "Sipariş iptal edilir, ürünler stoğa geri eklenir. Yazdığınız sebep bayiye gider.", dugme: "Reddet", tehlike: true,
    govde: h`<div class="alanlar">${alan({ad: "sebep", etiket: "Bayiye gidecek sebep", tur: "uzun", tam: true, rows: 3, maxlength: 300, zorunlu: true, placeholder: "Örnek: Bu üründen stokta kalmadı."})}</div>`,
    gonder: async f => { const sebep = f.elements.sebep.value.trim(); if (sebep.length < 3) throw new Hata("", {hatalar: {sebep: "Sebebi yazın (en az 3 karakter)."}}); return islem(() => api(yolu(no) + "/karar", {karar: "ret", sebep, surum})); }});
  if (v) await bitti(`${no} reddedildi. ${haber(v)}`);
});
eylem("siparis-iptal", async b => {
  const {no, surum} = b.dataset;
  const v = await pencere({baslik: `${no} iptal edilsin mi?`, aciklama: "Ürünler stoğa geri eklenir. Bayi iptal talep ettiyse sonucu haber verilir, etmediyse otomatik haber gitmez.", dugme: "Siparişi iptal et", tehlike: true,
    govde: h`<div class="alanlar">${alan({ad: "sebep", etiket: "İptal sebebi", tur: "uzun", tam: true, rows: 3, maxlength: 300, zorunlu: true})}</div>`,
    gonder: f => islem(() => api(yolu(no) + "/durum", {durum: "iptal", sebep: f.elements.sebep.value.trim(), surum})).catch(x => { throw x.kod === 422 ? new Hata("", {hatalar: {sebep: x.message}}) : x; })});
  if (v) await bitti(`${no} iptal edildi, ürünler stoğa eklendi.${haberVarsa(v)}`);
});
eylem("siparis-durum", async b => {
  const {no, surum} = b.dataset, s = await api(yolu(no)), simdi = durumSade(s.durum);
  const v = await pencere({baslik: `${no} durumunu değiştir`, aciklama: simdi === "iptal" ? "İptalden çıkan siparişin ürünleri stoktan yeniden düşülür." : "Sipariş hazır, yolda ya da teslim adımına ilerlerse bayiye haber gider.",
    govde: h`<div class="alanlar">${alan({ad: "durum", etiket: "Yeni durum", tam: true, deger: simdi, secenekler: Object.entries(O.veri.durumlar).filter(([k]) => !["kontrol_bekliyor", "iptal"].includes(k))})}</div>`,
    gonder: f => islem(() => api(yolu(no) + "/durum", {durum: f.elements.durum.value, surum}))});
  if (v) await bitti(`${no}: ${durumAdi(v.durum)}.${haberVarsa(v)}`);
});
eylem("siparis-duzelt", async b => {
  const {no} = b.dataset, s = await api(yolu(no));
  const v = await pencere({baslik: `${no} miktarlarını düzelt`, aciklama: "0 yazdığınız ürün siparişten çıkar. Toplam ve stok kendiliğinden güncellenir. Onayladığınızda bayi değişikliği görür.", genis: true,
    govde: h`<div class="alanlar">${s.kalemler.map(k => alan({ad: `m-${k.kod}`, etiket: k.ad, deger: girdi(k.miktar), inputmode: "decimal", "data-kod": k.kod, autocomplete: "off",
      ipucu: `${k.birim}, ${k.fiyat == null ? "fiyat eksik" : para(k.fiyat)}${k.personel_duzeltti != null ? `, bayi ${sayi(k.personel_duzeltti)} yazmıştı` : ""}`}))}</div>`,
    gonder: f => islem(() => api(yolu(no) + "/duzelt", {surum: s.surum, kalemler: $$("[data-kod]", f).map(i => ({kod: i.dataset.kod, miktar: i.value.trim()}))}))});
  if (v) await bitti(`${no} düzeltildi.`);
});
eylem("siparis-not", async b => {
  const {no} = b.dataset, s = await api(yolu(no));
  const v = await pencere({baslik: "Personel notu", aciklama: "Yalnız panelde görünür, bayiye gitmez.", govde: h`<div class="alanlar">${alan({ad: "not", etiket: "Not", tur: "uzun", deger: s.personel_notu || "", tam: true, rows: 4, maxlength: 500})}</div>`,
    gonder: f => api(yolu(no) + "/not", {not: f.elements.not.value})});
  if (v) await bitti("Not kaydedildi.");
});
const talepYolu = id => `/panel/talep/${id}`;
eylem("talep-karar", async b => {
  const {id, islem: ne, ad} = b.dataset, onay = ne === "onay";
  const v = await pencere({baslik: `${ad} ${onay ? "onaylansın mı?" : "reddedilsin mi?"}`, aciklama: onay ? "Değişiklik siparişe ve stoğa hemen uygulanır, bayiye haber verilir." : "Sipariş aynen devam eder, bayiye haber verilir.", dugme: onay ? "Onayla" : "Reddet", tehlike: !onay,
    govde: onay ? "" : h`<div class="alanlar">${alan({ad: "metin", etiket: "Bayiye gidecek sebep (isteğe bağlı)", tur: "uzun", tam: true, rows: 3, maxlength: 300})}</div>`,
    gonder: f => islem(() => api(talepYolu(id), {islem: ne, metin: f.elements.metin?.value || ""}))});
  if (v) await bitti(`${ad} ${onay ? "onaylandı" : "reddedildi"}.${haberVarsa(v)}`);
});
eylem("sorun-cevap", async b => {
  const {id, islem: ne} = b.dataset, coz = ne === "coz";
  const v = await pencere({baslik: coz ? "Sorun çözüldü mü?" : "Bayiye cevap ver", aciklama: coz ? "Bayiye sorununun çözüldüğü haber verilir." : "Yazdığınız cevap bayiye Telegram'dan gider.", dugme: coz ? "Çözüldü" : "Gönder",
    govde: h`<div class="alanlar">${alan({ad: "metin", etiket: coz ? "Eklemek istediğiniz not (isteğe bağlı)" : "Cevabınız", tur: "uzun", tam: true, rows: 4, maxlength: 1000, zorunlu: !coz})}</div>`,
    gonder: f => islem(() => api(talepYolu(id), {islem: ne, metin: f.elements.metin.value.trim()}))});
  if (v) await bitti(`${coz ? "Sorun kapatıldı." : "Cevap kaydedildi."}${haberVarsa(v)}`);
});
eylem("sorun-incele", async b => { const v = await islem(() => api(talepYolu(b.dataset.id), {islem: "incele"})); await bitti(`İncelemeye alındı.${haberVarsa(v)}`); });
eylem("siparis-yazdir", async b => {
  const s = await api(yolu(b.dataset.no));
  yazdir(h`<h1>Sipariş ${s.siparis_no}</h1><p>${O.veri.firma} · ${tarihSaat(s.tarih)} · ${durumAdi(s.durum)}</p><p><b>${s.bayi_adi}</b> · ${tel(s.telefon)}</p>${kalemTablosu(s)}${toplamlar(s)}`);
});

/* ---------- çekmece ---------- */
const kalemTablosu = s => h`<table><thead><tr><th scope="col">Ürün</th><th scope="col" class="sag">Miktar</th><th scope="col" class="sag dar-gizle">Birim fiyat</th><th scope="col" class="sag">Tutar</th></tr></thead><tbody>${s.kalemler.map(k => h`<tr><td>${k.ad}<span class="alt">${k.kod}<span class="dar-goster">${k.fiyat == null ? "" : `, birimi ${para(k.fiyat)}`}</span></span>
    ${k.olagan_disi ? h`<span class="alt asiri">Olağan dışı miktar${k.olagan_onceki != null ? `, daha önce en çok ${sayi(k.olagan_onceki)} ${k.birim}` : ""}</span>` : ""}${k.personel_duzeltti != null ? h`<span class="alt">Bayi ${sayi(k.personel_duzeltti)} ${k.birim} yazmıştı</span>` : ""}${k.stok_eksik ? h`<span class="alt eksik">Stok bilgisi yok</span>` : ""}</td>
  <td class="sag ${k.olagan_disi ? "asiri" : ""}">${sayi(k.miktar)} ${k.birim}</td><td class="sag dar-gizle">${k.fiyat == null ? h`<span class="eksik">Eksik</span>` : para(k.fiyat)}</td><td class="sag">${k.fiyat == null ? h`<span class="eksik">Fiyat eksik</span>` : para(k.tutar)}</td></tr>`)}</tbody></table>`;
const toplamlar = s => h`<div class="toplamlar"><div><span>Ara toplam</span><span>${para(s.ara_toplam)}</span></div><div><span>İskonto (%${sayi(s.iskonto_orani)})</span><span>${s.iskonto ? "-" : ""}${para(s.iskonto)}</span></div><div class="genel"><span>Genel toplam</span><span>${para(s.toplam)}</span></div>
  ${s.uyarilar.fiyat_eksik ? h`<div class="eksik kucuk">Fiyatı eksik ürün var, toplam kesin değil.</div>` : ""}</div>`;
const talepDugmesi = (t, e, ne, yazi, i, sinif = "") => h`<button type="button" class="d k ${sinif}" data-eylem="${e}" data-id="${t.id}" data-islem="${ne}" data-ad="${t.ad}">${ikon(i)}${yazi}</button>`;
function talepKarti(t) {
  const acik = t.durum === "bekliyor" || t.durum === "inceleniyor", yetkili = acik && izinli("siparis.karar");
  return h`<div class="yazilan"><p><b>${t.ad}</b> <span class="rozet ${acik ? "uyari" : ""}">${ikon(acik ? "clock" : "check")}${t.durum_adi}</span></p>
    ${t.sorun ? h`<p>${t.sorun}</p>` : ""}${t.fark ? h`<p class="metin">${t.fark}</p>` : ""}${t.aciklama ? h`<p class="metin">${t.aciklama}</p>` : ""}${t.cevap ? h`<p class="metin">Cevabınız: ${t.cevap}</p>` : ""}
    <small>${tarihSaat(t.tarih)}${t.karar_veren ? ` · ${t.karar_veren}` : ""}</small>
    ${yetkili || t.foto ? h`<div class="dizi" style="margin-top:8px;flex-wrap:wrap">${t.foto ? h`<a class="d k" href="${dosyaYolu(talepYolu(t.id) + "/foto")}" target="_blank" rel="noopener">Fotoğrafı aç</a>` : ""}${!yetkili ? "" : t.tur === "sorun"
      ? h`${t.durum === "bekliyor" ? talepDugmesi(t, "sorun-incele", "incele", "İncelemeye al", "eye") : ""}${talepDugmesi(t, "sorun-cevap", "cevap", "Bayiye cevap ver", "message-square")}${talepDugmesi(t, "sorun-cevap", "coz", "Çözüldü", "check")}`
      : h`${talepDugmesi(t, "talep-karar", "onay", "Onayla", "check", "birincil")}${talepDugmesi(t, "talep-karar", "ret", "Reddet", "ban", "tehlike")}`}</div>` : ""}</div>`;
}
function gecmisSatiri(g) {
  const ne = g.tur === "siparis_talebi" ? `${g.talep}: ${g.talep_durumu.toLocaleLowerCase("tr")}` : g.tur === "siparis_durum" ? `${durumAdi(g.eski)}, ${durumAdi(g.yeni)} oldu` : g.tur === "siparis_duzelt" ? "Miktarlar düzeltildi" : g.not ? "Personel notu yazıldı" : "Personel notu silindi";
  return h`<li>${ne}${g.sebep ? h`<small>Sebep: ${g.sebep}</small>` : ""}${g.degisen.length ? h`<small>${g.degisen.map(d => `${d.kod}: ${sayi(d.eski)} yerine ${sayi(d.yeni)}`).join(", ")}</small>` : ""}<small>${tarihSaat(g.tarih)} · ${g.kisi}${g.rol && g.rol !== g.kisi && g.kisi !== "Sistem" ? `, ${g.rol}` : ""}</small></li>`;
}
export const siparisAc = no => cekmece(async () => {
  const s = await api(yolu(no)), b = s.bayi, karar = bekliyor(s) && izinli("siparis.karar"), n = SONRAKI[durumSade(s.durum)], ileri = !bekliyor(s) && izinli("siparis.ilerlet"), iptal = durumSade(s.durum) === "iptal";
  return {baslik: s.siparis_no, alt: h`<span class="rozetler" style="margin-top:6px">${durumRozeti(s.durum)}${siparisSatirEtiketleri(s)}</span>`,
    govde: h`<section class="bolum"><dl class="bilgi"><div><dt>Bayi</dt><dd>${b && izinli("bayi.gor") ? h`<a href="#bayiler" data-eylem="bayi-ac" data-id="${s.bayi_id}">${s.bayi_adi}</a>` : s.bayi_adi}</dd></div><div><dt>Telefon</dt><dd class="sayi">${tel(b?.telefon || s.telefon)}</dd></div>
        ${s.hazir_tarihi ? h`<div><dt>Hazır</dt><dd class="sayi">${tarihSaat(s.hazir_tarihi)}</dd></div>` : ""}${s.yola_cikis_tarihi ? h`<div><dt>Yola çıkış</dt><dd class="sayi">${tarihSaat(s.yola_cikis_tarihi)}</dd></div>` : ""}
        ${s.teslim_tarihi ? h`<div><dt>Teslim</dt><dd class="sayi">${tarihSaat(s.teslim_tarihi)}</dd></div><div><dt>Teslimatı kaydeden</dt><dd>${s.teslim_kaynagi === "bayi" ? "Bayi doğruladı" : "Elle kaydedildi"}${s.teslim_eden ? `, ${s.teslim_eden}` : ""}</dd></div>` : ""}
        <div><dt>Sipariş zamanı</dt><dd class="sayi">${tarihSaat(s.tarih)}</dd></div><div><dt>${b?.yetkili || (b && b.ay_adet == null) ? "Yetkili" : "Bayinin bu ayki siparişi"}</dt><dd>${b?.yetkili || (b ? b.ay_adet == null ? "-" : `${sayi(b.ay_adet)} sipariş, ${para(b.ay_tutar)}` : "Bayi kaydı bulunamadı")}</dd></div></dl></section>
      ${s.talepler.length ? h`<section class="bolum"><h3>Bayi talepleri ve sorunlar</h3>${s.talepler.map(talepKarti)}</section>` : ""}
      <section class="bolum"><h3>Ürünler</h3><div class="tablo-kap">${kalemTablosu(s)}</div>${toplamlar(s)}</section>
      <section class="bolum"><h3>Personel notu</h3>${s.personel_notu ? h`<p class="metin">${s.personel_notu}</p>` : h`<p class="soluk">Not yazılmamış.</p>`}${izinli("siparis.ilerlet") ? h`<div style="margin-top:8px">${B("siparis-not", s, s.personel_notu ? "Notu düzenle" : "Not ekle", "sticky-note", "k")}</div>` : ""}</section>
      <section class="bolum"><h3>Bayinin yazdıkları</h3>${s.mesajlar.length ? s.mesajlar.map(m => h`<div class="yazilan"><p class="metin">${m.metin}</p><small>${tarihSaat(m.tarih)}</small></div>`) : h`<p class="soluk">Bu sipariş için kayıtlı bir yazı yok. Bayi ürünleri düğmelerle seçmiş olabilir.</p>`}</section>
      <section class="bolum"><h3>Geçmiş</h3><ul class="gecmis"><li>Sipariş alındı<small>${tarihSaat(s.tarih)}</small></li>${s.gecmis.map(gecmisSatiri)}</ul>${!s.gecmis.length && !bekliyor(s) ? h`<p class="soluk kucuk">Bu siparişin sonraki adımları, işlem geçmişi tutulmaya başlamadan önce yapılmış.</p>` : ""}</section>`,
    ayak: h`${karar ? h`${B("siparis-onayla", s, "Onayla", "check", "birincil")}${B("siparis-duzelt", s, "Düzelt", "pencil")}${B("siparis-reddet", s, "Reddet", "ban", "tehlike")}` : ""}
      ${ileri && n ? h`<button type="button" class="d birincil" data-eylem="siparis-ilerlet" data-no="${s.siparis_no}" data-surum="${s.surum}" data-durum="${n[0]}">${ikon(n[0] === "yolda" ? "truck" : "package-check")}${n[1]}</button>` : ""}
      ${ileri && izinli("siparis.karar") ? h`${B("siparis-durum", s, "Durumu değiştir", "history")}${iptal ? "" : B("siparis-iptal", s, "İptal et", "ban", "tehlike")}` : ""}
      <a class="d" href="${dosyaYolu(yolu(s.siparis_no) + ".pdf")}">${ikon("file-text")}PDF</a>${B("siparis-yazdir", s, "Yazdır", "printer")}`};
});
eylem("siparis-ac", b => siparisAc(b.dataset.no));

/* ---------- Onay Merkezi ---------- */
export function onay(kok) {
  return listeSayfasi(kok, {
    ust: h`<div class="filtre">${aramaKutusu("Bayi, sipariş no ya da telefon", adres().p.ara)}</div>`,
    yukle: () => api("/panel/onay" + sorgu({ara: adres().p.ara, sayfa: adres().p.sayfa})),
    ciz: v => v.adet ? h`${tablo([{ad: "Sipariş no"}, {ad: "Bayi"}, {ad: "Bekleme"}, {ad: "Toplam", sag: 1}, {ad: "Kontrol edilecekler"}, {ad: "İşlemler", gizli: 1}], v.siparisler.map(s => h`<tr class="tik" data-eylem="siparis-ac" data-no="${s.siparis_no}">
      <td><button type="button" class="bag sayi tek" data-eylem="siparis-ac" data-no="${s.siparis_no}">${s.siparis_no}</button><span class="alt">${tarihSaat(s.tarih)}</span></td><td>${s.bayi_adi}<span class="alt">${sayi(s.kalem_sayisi)} kalem</span></td>
      <td class="tek">${sure(s.tarih, v.zaman)}</td><td class="sag">${para(s.toplam)}</td>
      <td class="tam">${siparisSatirEtiketleri(s).length ? h`<span class="rozetler">${siparisSatirEtiketleri(s)}</span>${s.kalemler.filter(k => k.olagan_disi).slice(0, 2).map(k => h`<span class="alt"><span class="asiri">${sayi(k.miktar)} ${k.birim}</span> ${k.ad}${k.olagan_onceki != null ? `, önceki en çok ${sayi(k.olagan_onceki)}` : ""}</span>`)}` : h`<span class="soluk">Sorun görünmüyor</span>`}</td>
      <td class="islem"><span class="kalemler">${B("siparis-onayla", s, "Onayla", "check", "k birincil")}${B("siparis-duzelt", s, "Düzelt", "pencil", "k")}${B("siparis-reddet", s, "Reddet", "ban", "k tehlike")}</span></td></tr>`), {ad: "Onay bekleyen siparişler"})}${sayfalama(v, "sipariş")}`
      : adres().p.ara ? bosGenis("Aramaya uyan sipariş yok", "Onay bekleyenler arasında bulunamadı.") : bosGenis("Onay bekleyen sipariş yok", "Yeni bir sipariş kararınızı beklediğinde burada ve menüdeki sayıda görünür.", h`<a class="d" href="#siparisler">Bütün siparişler</a>`)});
}
