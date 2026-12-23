import {$, adres, alan, api, cekmeceTazele, aramaKutusu, bildir, bosGenis, cekmece, degerler, dosyaYolu, excelYukle, eylem, girdi, gecikmeli, h, ikon, izinli, listeSayfasi, para, pencere, sayfalama, sayi, sorgu, tablo, tarihSaat, yaz} from "./cekirdek.js";

const degisti = () => window.dispatchEvent(new Event("tezgah:degisti"));
let META = {gruplar: [], birimler: []};
export function urunRozeti(u) {
  if (!u.aktif) return h`<span class="rozet">${ikon("ban")}Pasif</span>`;
  const l = [];
  if (u.stok == null) l.push(h`<span class="rozet uyari">${ikon("circle-help")}Stok bilgisi yok</span>`);
  else if (u.stok <= 0) l.push(h`<span class="rozet hata">${ikon("package-x")}Tükendi</span>`);
  else if (u.kritik_stok != null && u.stok <= u.kritik_stok) l.push(h`<span class="rozet uyari">${ikon("triangle-alert")}Kritik</span>`);
  if (u.fiyat == null) l.push(h`<span class="rozet uyari">${ikon("tag")}Fiyat eksik</span>`);
  return l.length ? h`<span class="rozetler">${l}</span>` : h`<span class="rozet iyi">${ikon("check")}Satışta</span>`;
}
const hucre = (u, a, ac) => ac ? h`<input inputmode="decimal" autocomplete="off" data-hucre="${a}" data-kod="${u.kod}" value="${girdi(u[a], a === "fiyat" ? 2 : 0)}" class="hucre ${a === "kritik_stok" ? "istege" : ""}" placeholder="${a === "kritik_stok" ? "-" : "eksik"}" aria-label="${u.ad} ${{fiyat: "satış fiyatı", stok: "stoğu", kritik_stok: "kritik seviyesi"}[a]}">`
  : u[a] == null ? h`<span class="${a === "kritik_stok" ? "soluk" : "eksik"}">${a === "kritik_stok" ? "-" : "Eksik"}</span>` : a === "fiyat" ? para(u[a]) : sayi(u[a]);

export function urunler(kok) {
  const d = izinli("urun.duzenle"), f = izinli("urun.fiyat");
  return listeSayfasi(kok, {
    ust: h`<div data-sayim></div><div class="filtre">${aramaKutusu("Ürün adı, kod ya da kısa isim", adres().p.ara)}<select class="kutu" data-filtre="grup" aria-label="Kategori"></select>
      <span class="bosluk"></span><a class="d" href="${dosyaYolu("/panel/urunler.xlsx")}">${ikon("download")}Excel indir</a>${d ? h`<button type="button" class="d" data-eylem="urun-yukle">${ikon("upload")}Excel yükle</button><button type="button" class="d birincil" data-eylem="urun-duzenle">${ikon("plus")}Yeni ürün</button>` : ""}</div>`,
    yukle: () => { const p = adres().p; return api("/panel/urunler" + sorgu({ara: p.ara, grup: p.grup, durum: p.durum, sayfa: p.sayfa, sirala: p.sirala, artan: p.artan})); },
    sonra: v => {
      META = v;
      const p = adres().p, s = v.sayimlar, k = (ad, n, durum, dikkat) => h`<button type="button" class="kpi ${n && dikkat ? "dikkat" : ""}" data-eylem="cip" data-f="durum" data-d="${durum}" aria-pressed="${String(p.durum === durum)}"><span class="ad">${ad}</span><div class="deger">${sayi(n)}</div></button>`;
      yaz($("[data-sayim]", kok), h`<section class="kart kpiler kisa" style="--n:6" aria-label="Ürün sayıları">${h`<button type="button" class="kpi" data-eylem="filtre-temizle"><span class="ad">Toplam ürün</span><div class="deger">${sayi(s.toplam)}</div></button>`}${k("Aktif", s.aktif, "aktif")}${k("Kritik stok", s.kritik, "kritik", 1)}${k("Tükenen", s.tukenen, "tukenen", 1)}${k("Stok bilgisi yok", s.stok_bilinmiyor, "stok_bilinmiyor", 1)}${k("Eksik fiyat", s.fiyat_eksik, "fiyat_eksik", 1)}</section>`);
      const g = $('[data-filtre="grup"]', kok);
      if (g !== document.activeElement) { yaz(g, h`<option value="">Bütün kategoriler</option>${v.gruplar.map(x => h`<option>${x}</option>`)}<option value="-">Kategorisiz</option>`); g.value = p.grup || ""; }
    },
    ciz: v => {
      const p = adres().p;
      if (!v.adet) return p.ara || p.grup || p.durum ? bosGenis("Bu filtreye uyan ürün yok", "Aramayı kısaltın ya da filtreleri temizleyin.", h`<button type="button" class="d" data-eylem="filtre-temizle">Filtreleri temizle</button>`)
        : bosGenis("Henüz ürün yok", d ? "Ürünleri tek tek ekleyin ya da Excel listenizi yükleyin. Boş listeyi indirip doldurabilirsiniz." : "Firma yöneticisi ürünleri ekleyince burada görünür.");
      return h`${tablo([{ad: "Kod", sirala: "kod"}, {ad: "Ürün", sirala: "ad"}, {ad: "Kategori", sirala: "grup", sakla: 1}, {ad: "Birim", sakla: 1}, {ad: "Satış fiyatı (TL)", sag: 1, sirala: "fiyat"}, {ad: "Stok", sag: 1, sirala: "stok"}, {ad: "Kritik seviye", sag: 1, sakla: 1}, {ad: "Durum"}, {ad: "İşlemler", gizli: 1}],
        v.urunler.map(u => h`<tr class="${u.aktif ? "" : "pasif"}"><td class="tek">${u.kod}</td><td class="tam ilk"><button type="button" class="bag" data-eylem="urun-ac" data-kod="${u.kod}">${u.ad}</button></td><td class="sakla">${u.grup || h`<span class="soluk">-</span>`}</td><td class="sakla">${u.birim}</td>
          <td class="sag" data-ad="Fiyat">${hucre(u, "fiyat", f)}</td><td class="sag" data-ad="Stok">${hucre(u, "stok", d)}</td><td class="sag sakla">${hucre(u, "kritik_stok", d)}</td><td class="ilk">${urunRozeti(u)}</td>
          <td class="islem"><span class="kalemler">${d ? h`<button type="button" class="d k" data-eylem="urun-duzenle" data-kod="${u.kod}">Düzenle</button>` : ""}</span></td></tr>`), {sirala: p.sirala || "ad", artan: p.artan !== "0", ad: "Ürünler"})}${sayfalama(v, "ürün")}`;
    }});
}
eylem("urun-yukle", () => excelYukle("/panel/urunler/yukle", "ürün", degisti));

/* hızlı düzenleme: Enter ya da alandan çıkınca kaydeder, Esc vazgeçer */
document.addEventListener("keydown", e => {
  if (!e.target.matches?.("[data-hucre]")) return;
  if (e.key === "Enter") e.target.blur();
  if (e.key === "Escape") { e.target.value = e.target.defaultValue; e.target.blur(); }
});
document.addEventListener("change", async e => {
  const i = e.target;
  if (!i.matches?.("[data-hucre]") || i.value === i.defaultValue) return;
  i.disabled = true;
  try {
    const a = i.dataset.hucre, u = await api(`/panel/urunler/${encodeURIComponent(i.dataset.kod)}/hizli`, {alan: a, deger: i.value.trim(), onceki: i.defaultValue});
    i.value = i.defaultValue = girdi(u[a], a === "fiyat" ? 2 : 0);
    const r = i.closest("tr")?.children[7]; if (r) yaz(r, urunRozeti(u));
    bildir(`${u.ad}: ${{fiyat: "satış fiyatı", stok: "stok", kritik_stok: "kritik seviye"}[a]} kaydedildi.`);
  } catch (x) { const u = x.veri?.urun; i.value = u ? (i.defaultValue = girdi(u[i.dataset.hucre], i.dataset.hucre === "fiyat" ? 2 : 0)) : i.defaultValue; bildir(x.message, "hata"); }
  finally { i.disabled = false; }
});

eylem("urun-duzenle", async b => {
  const kod = b.dataset.kod, u = kod ? await api("/panel/urun" + sorgu({kod})) : null, f = izinli("urun.fiyat");
  if (!META.birimler.length) META = await api("/panel/urunler?boyut=1");
  const v = await pencere({baslik: u ? u.ad : "Yeni ürün", aciklama: u ? `Kod: ${u.kod}` : "Bot bu ürünü bayilere hemen önermeye başlar.", genis: true,
    govde: h`<div class="alanlar">${u ? "" : alan({ad: "kod", etiket: "Ürün kodu", zorunlu: true, maxlength: 40})}${alan({ad: "ad", etiket: "Ürün adı", deger: u?.ad, zorunlu: true, tam: !!u, maxlength: 120})}
      ${alan({ad: "grup", etiket: "Kategori", deger: u?.grup, list: "gruplar", maxlength: 60})}<datalist id="gruplar">${META.gruplar.map(g => h`<option value="${g}">`)}</datalist>${alan({ad: "birim", etiket: "Birim", deger: u?.birim, secenekler: META.birimler.map(x => [x, x])})}
      ${f ? alan({ad: "fiyat", etiket: "Satış fiyatı (TL)", deger: girdi(u?.fiyat, 2), inputmode: "decimal", ipucu: "Boş kalırsa siparişte fiyat eksik görünür"}) : u ? alan({ad: "_fiyat", etiket: "Satış fiyatı (TL)", deger: girdi(u.fiyat, 2), disabled: true, ipucu: "Fiyatı firma yöneticisi değiştirir"}) : ""}
      ${alan({ad: "stok", etiket: "Stok", deger: girdi(u?.stok), inputmode: "decimal", ipucu: "Bilmiyorsanız boş bırakın, 0 yazarsanız tükendi sayılır"})}${alan({ad: "kritik_stok", etiket: "Kritik seviye", deger: girdi(u?.kritik_stok), inputmode: "decimal", ipucu: "Stok buna inince uyarı görürsünüz"})}
      ${alan({ad: "alternatif_kod", etiket: "Stok bitince önerilecek ürün", deger: u?.alternatif_kod, list: "altlar", autocomplete: "off", ipucu: "Adını yazıp listeden seçin"})}<datalist id="altlar"></datalist>
      ${alan({ad: "es_anlamlilar", etiket: "Bayilerin kullandığı kısa isimler", deger: u?.es_anlamlilar, tam: true, ipucu: "Virgülle ayırın. Örnek: toz şeker, şeker 5 lik"})}${alan({ad: "aktif", etiket: "Durum", deger: u && !u.aktif ? "hayir" : "evet", secenekler: [["evet", "Aktif, bot satar"], ["hayir", "Pasif, bot satmaz"]]})}</div>`,
    hazir: d => { const i = $('[name="alternatif_kod"]', d); i.addEventListener("input", gecikmeli(async () => { if (i.value.trim().length < 2) return;
      try { const r = await api("/panel/urunler" + sorgu({ara: i.value.trim(), boyut: 12})); yaz($("#altlar", d), r.urunler.filter(x => x.kod !== kod).map(x => h`<option value="${x.kod}">${x.ad}</option>`)); } catch {} })); },
    gonder: form => { const g = degerler(form); return api("/panel/urunler", u ? {...g, kod: u.kod, eski_kod: u.kod, onceki_stok: girdi(u.stok), onceki_fiyat: girdi(u.fiyat, 2)} : g); }});
  if (v) { bildir(`${v.ad} kaydedildi.`); degisti(); cekmeceTazele(); }
});
eylem("urun-ac", b => cekmece(async () => {
  const u = await api("/panel/urun" + sorgu({kod: b.dataset.kod}));
  return {baslik: u.ad, alt: h`<div style="margin-top:6px">${urunRozeti(u)}</div>`,
    govde: h`<section class="bolum"><dl class="bilgi"><div><dt>Kod</dt><dd>${u.kod}</dd></div><div><dt>Kategori</dt><dd>${u.grup || "-"}</dd></div><div><dt>Satış fiyatı</dt><dd class="sayi">${u.fiyat == null ? "Eksik" : para(u.fiyat)}</dd></div><div><dt>Stok</dt><dd class="sayi">${u.stok == null ? "Bilgi yok" : `${sayi(u.stok)} ${u.birim}`}</dd></div>
        <div><dt>Kritik seviye</dt><dd class="sayi">${u.kritik_stok == null ? "Belirlenmemiş" : `${sayi(u.kritik_stok)} ${u.birim}`}</dd></div><div><dt>Stok bitince önerilen</dt><dd>${u.alternatif_adi || u.alternatif_kod || "-"}</dd></div></dl>${u.es_anlamlilar ? h`<p style="margin-top:12px"><span class="soluk kucuk">Kısa isimler</span><br>${u.es_anlamlilar}</p>` : ""}</section>
      <section class="bolum"><h3>Stok hareketleri</h3>${u.hareketler.length ? h`<div class="tablo-kap"><table><thead><tr><th scope="col">Tarih</th><th scope="col">Sebep</th><th scope="col" class="sag">Değişim</th><th scope="col" class="sag">Kalan</th></tr></thead><tbody>${u.hareketler.map(x => h`<tr><td class="tek sayi">${tarihSaat(x.tarih)}</td><td>${x.sebep}${x.siparis_no ? h` <span class="soluk">${x.siparis_no}</span>` : ""}<span class="alt">${x.kisi || ""}</span></td><td class="sag">${x.onceki == null ? "İlk giriş" : x.sonraki == null ? "Silindi" : (x.degisim > 0 ? "+" : "") + sayi(x.degisim)}</td><td class="sag">${x.sonraki == null ? "-" : sayi(x.sonraki)}</td></tr>`)}</tbody></table></div>`
        : h`<p class="soluk">Henüz kayıtlı hareket yok. Sipariş, iptal ve elle yapılan değişiklikler burada görünür.</p>`}</section>`,
    ayak: izinli("urun.duzenle") ? h`<button type="button" class="d birincil" data-eylem="urun-duzenle" data-kod="${u.kod}">${ikon("pencil")}Düzenle</button><button type="button" class="d ${u.aktif ? "tehlike" : ""}" data-eylem="urun-aktif" data-kod="${u.kod}" data-ac="${u.aktif ? "hayir" : "evet"}">${u.aktif ? "Satıştan kaldır" : "Yeniden satışa aç"}</button>` : ""};
}));
eylem("urun-aktif", async b => { const u = await api(`/panel/urunler/${encodeURIComponent(b.dataset.kod)}/hizli`, {alan: "aktif", deger: b.dataset.ac}); bildir(u.aktif ? `${u.ad} yeniden satışta.` : `${u.ad} satıştan kaldırıldı, kaydı duruyor.`); degisti(); await cekmeceTazele(); });
