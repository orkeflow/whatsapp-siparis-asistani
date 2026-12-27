import {$, adres, api, baglanti, bos, donemParam, donemSecici, durumAdi, h, hataKutusu, Hata, ikon, izinli, para, saat, sayi, sorgu, sure, tarih, tarihSaat, yaz} from "./cekirdek.js";
import {cubukListe, grafik, seriHazirla} from "./grafik.js";
import {siparisSatirEtiketleri} from "./siparis.js";

const KIYAS = {bugun: "Dün bu saate göre", dun: "Önceki güne göre", son7: "Önceki 7 güne göre", son30: "Önceki 30 güne göre", bu_ay: "Geçen ayın aynı dönemine göre", gecen_ay: "Önceki aya göre", ozel: "Önceki eşit süreye göre"};
function kiyas(v, yeni, eski, yaziFn) {
  if (eski == null) return "Önceki dönemde veri yok";
  const f = yeni - eski;
  if (!f) return `${KIYAS[v.donem.ad]} değişmedi`;
  return `${KIYAS[v.donem.ad]} ${f > 0 ? "+" : "-"}${yaziFn(Math.abs(f))}`;
}
/* Kartın köşesindeki yüzde. Artış her rakamda iyi haber olmadığı için renksizdir. */
function egilim(yeni, eski) {
  if (!eski || yeni === eski) return "";
  const artti = yeni > eski;
  return h`<span class="rozet egilim">${artti ? ikon("trending-up") : ikon("trending-down")}${artti ? "+" : "-"}%${sayi(Math.round(Math.abs(yeni - eski) / eski * 100))}</span>`;
}
function kpiler(v) {
  if (!v.toplam) return "";
  const t = v.toplam, o = v.onceki, a = {bas: v.donem.bas, bit: v.donem.bit, gecerli: 1};
  return h`<section class="kart kpiler" aria-label="Özet">
    <a class="kpi" href="${baglanti("siparisler", a)}">${egilim(t.adet, o?.adet)}<div class="ad">Sipariş sayısı</div><div class="deger">${sayi(t.adet)}</div><div class="not">${kiyas(v, t.adet, o && o.adet, sayi)}</div>${t.iptal_adet ? h`<div class="not">${sayi(t.iptal_adet)} iptal dahil değil</div>` : ""}</a>
    <a class="kpi" href="${baglanti("siparisler", {...a, sirala: "toplam", artan: 0})}">${egilim(t.tutar, o?.tutar)}<div class="ad">Sipariş tutarı</div><div class="deger">${para(t.tutar)}</div><div class="not">${kiyas(v, t.tutar, o && o.tutar, para)}</div>
      ${t.bekleyen_adet ? h`<div class="not">Onaylı ${para(t.onayli_tutar)}, bekleyen ${para(t.bekleyen_tutar)}</div>` : t.adet ? h`<div class="not">Teslim edilen ${para(t.teslim_tutar)}</div>` : ""}${t.fiyat_eksik ? h`<div class="not eksik">${sayi(t.fiyat_eksik)} siparişte fiyat eksik, tutar kesin değil</div>` : ""}</a>
    ${(() => { const ic = h`<div class="ad">Personel onayı bekleyen</div><div class="deger">${sayi(v.onay.adet)}</div><div class="not">${v.onay.adet ? `En eskisi ${sure(v.onay.en_eski, v.zaman)} bekliyor` : "Bekleyen sipariş yok"}</div>${v.onay.adet ? h`<div class="not">Bütün günler, ${para(v.onay.tutar)}</div>` : ""}`;
      return h`<a class="kpi ${v.onay.adet ? "dikkat" : ""}" href="${izinli("siparis.karar") ? "#onay" : baglanti("siparisler", {durum: "kontrol_bekliyor"})}">${ic}</a>`; })()}
    ${(() => { const ic = h`${egilim(v.karsilanamayan, v.karsilanamayan_onceki)}<div class="ad">Stokta karşılanamayan talep</div><div class="deger">${sayi(v.karsilanamayan)}</div><div class="not">${kiyas(v, v.karsilanamayan, o || v.karsilanamayan_onceki ? v.karsilanamayan_onceki : null, sayi)}</div>`;
      return izinli("rapor.stok", "rapor.siparis") ? h`<a class="kpi" href="${baglanti("raporlar/karsilanamayan", {donem: v.donem.ad, bas: v.donem.ad === "ozel" ? v.donem.bas : "", bit: v.donem.ad === "ozel" ? v.donem.bit : ""})}">${ic}</a>` : h`<div class="kpi">${ic}</div>`; })()}
  </section>`;
}
function yol(v) {   // siparişin izlediği yol, şu anki sayılarla
  if (!v.surecler) return "";
  const s = v.surecler, a = (n, ad, git, sinif) => git ? h`<a href="${git}" class="${n && sinif ? sinif : ""}"><b>${sayi(n)}</b><span>${ad}</span></a>` : h`<div title="${ad}"><b>${sayi(n)}</b><span>${ad}</span></div>`;
  return h`<section class="kart yol" aria-label="Siparişler şu an hangi adımda">
    ${a(s.gorusme, "Botla görüşüyor")}${a(s.bayi_teyidi, "Bayi teyidi")}${a(s.personel_kontrolu, "Personel onayı", izinli("siparis.karar") ? "#onay" : baglanti("siparisler", {durum: "kontrol_bekliyor"}), "bekliyor")}
    ${a(s.hazirlanan, "Hazırlanıyor", baglanti("siparisler", {durum: "hazirlaniyor"}))}${a(s.hazir, "Hazır", baglanti("siparisler", {durum: "hazir"}))}${a(s.yolda, "Yolda", baglanti("siparisler", {durum: "yolda"}))}${a(s.mesaj_onayi, "Mesaj onayı", izinli("mesaj") ? "#mesajlar/bekleyen" : "")}</section>`;
}
const kart = (sinif, baslik, not, govde, link) => h`<section class="kart ${sinif}"><header><h2>${baslik}</h2>${link || (not ? h`<p>${not}</p>` : "")}</header>${govde}</section>`;
const veriTablosu = (seri, birim) => h`<details class="veri"><summary>Tablo olarak göster</summary><div class="tablo-kap"><table><thead><tr><th scope="col">${birim[0].toLocaleUpperCase("tr") + birim.slice(1)}</th><th scope="col" class="sag">Sipariş</th><th scope="col" class="sag">Tutar</th></tr></thead><tbody>${seri.map(s => h`<tr><td>${s.uzun}</td><td class="sag">${sayi(s.adet)}</td><td class="sag">${para(s.tutar)}</td></tr>`)}</tbody></table></div></details>`;

function grafikler(v) {
  const t = v.toplam, veri = t.adet || t.iptal_adet, {birim} = v.hazir, yok = bos("Bu aralıkta sipariş yok.");
  const aralik = {bas: v.donem.bas, bit: v.donem.bit}, birimAdi = {saat: "Saatlere göre", gün: "Günlere göre", hafta: "Haftalara göre", ay: "Aylara göre"}[birim];
  return h`<div class="izgara">
    ${kart("g8", "Sipariş tutarı", birimAdi, veri ? h`<div class="govde"><div data-g="tutar"></div>${veriTablosu(v.hazir.veri, birim)}</div>` : yok)}
    ${kart("g4", "Durum dağılımı", "", v.durumlar.length ? h`<div class="govde">${cubukListe(v.durumlar.map(d => ({ad: durumAdi(d.durum), deger: d.adet, yazi: sayi(d.adet), ek: `%${sayi(Math.round(d.adet / (t.adet + t.iptal_adet) * 100))}`, ikincil: d.durum === "iptal", git: baglanti("siparisler", {...aralik, durum: d.durum})})))}</div>` : yok)}
    ${kart("g4", "Sipariş sayısı", birimAdi, veri ? h`<div class="govde"><div data-g="adet"></div></div>` : yok)}
    ${kart("g4", "En çok sipariş veren bayiler", "", v.bayiler.some(b => b.adet) ? h`<div class="govde">${cubukListe(v.bayiler.filter(b => b.adet).map(b => ({ad: b.bayi, deger: b.tutar, yazi: para(b.tutar), ek: `${b.adet} sipariş`, git: baglanti("siparisler", {...aralik, bayi_id: b.bayi_id, bayi_adi: b.bayi, gecerli: 1})})))}</div>` : yok)}
    ${kart("g4", "En çok sipariş edilen ürünler", "", v.urunler.length ? h`<div class="govde">${cubukListe(v.urunler.map(u => ({ad: u.ad, deger: u.tutar, yazi: u.fiyat_eksik && !u.tutar ? "Fiyat eksik" : para(u.tutar), ek: `${sayi(u.miktar)} ${u.birim}`})))}</div>` : yok)}
  </div>`;
}
function listeler(v) {
  const bolum = [];
  if (v.son_siparisler) bolum.push(kart("G", "Son siparişler", "", v.son_siparisler.length ? h`<table><tbody>${v.son_siparisler.map(s => h`<tr class="tik" data-eylem="siparis-ac" data-no="${s.siparis_no}"><td><button type="button" class="bag" data-eylem="siparis-ac" data-no="${s.siparis_no}">${s.bayi_adi}</button><span class="alt">${tarihSaat(s.tarih)}</span></td><td class="sag">${para(s.toplam)}<span class="alt">${durumAdi(s.durum)}</span></td></tr>`)}</tbody></table>` : bos("Henüz sipariş yok."), h`<a href="#siparisler">Tümünü gör</a>`));
  if (v.acil) bolum.push(kart("G", "Acil onay bekleyenler", "", v.acil.length ? h`<table><tbody>${v.acil.map(s => h`<tr class="tik" data-eylem="siparis-ac" data-no="${s.siparis_no}"><td><button type="button" class="bag" data-eylem="siparis-ac" data-no="${s.siparis_no}">${s.bayi_adi}</button><span class="alt">${sure(s.tarih, v.zaman)} bekliyor</span></td><td class="sag">${para(s.toplam)}<span class="alt">${siparisSatirEtiketleri(s, true) || "Sorun görünmüyor"}</span></td></tr>`)}</tbody></table>` : bos("Onay bekleyen sipariş yok."), v.acil.length && izinli("siparis.karar") ? h`<a href="#onay">Onay Merkezi</a>` : ""));
  if (v.kritik) bolum.push(kart("G", "Kritik stok", "", v.kritik.length ? h`<table><tbody>${v.kritik.map(u => h`<tr class="tik" data-eylem="urun-ac" data-kod="${u.kod}"><td><button type="button" class="bag" data-eylem="urun-ac" data-kod="${u.kod}">${u.ad}</button><span class="alt">${u.kod}</span></td><td class="sag"><span class="${u.stok <= 0 ? "asiri" : ""}">${sayi(u.stok)} ${u.birim}</span><span class="alt">${u.stok <= 0 ? "Tükendi" : `Kritik seviye ${sayi(u.kritik_stok)}`}</span></td></tr>`)}</tbody></table>`
    : bos(v.stok_sayim.seviyeli ? "Kritik seviyede ürün yok." : "Tükenen ürün yok. Ürünlere kritik seviye yazarsanız azalanlar da burada görünür."), h`<a href="#urunler">Ürünler</a>`));
  const g = bolum.length ? "g" + 12 / bolum.length : "";
  return h`<div class="izgara">${bolum.map(b => { b.s = b.s.replace('kart G"', `kart ${g}"`); return b; })}</div>`;
}
export function genel(kok) {
  yaz(kok, h`<div class="filtre" data-donem></div><div data-icerik><div class="iskelet-sayfa"><i></i><i></i></div></div>`);
  let sira = 0;
  return async sessiz => {
    const p = adres().p, n = ++sira, kutu = $("[data-icerik]", kok);
    if (!sessiz) { if (!document.activeElement?.matches("[data-donem] input")) yaz($("[data-donem]", kok), izinli("siparis.gor") ? donemSecici(p) : ""); kutu.classList.add("liste-yukleniyor"); }
    try {
      const v = await api("/panel/genel" + sorgu(donemParam(p)));
      if (n !== sira || !kok.isConnected) return;
      if (v.seri) v.hazir = seriHazirla(v.donem.ad === "bugun" ? v.seri.filter(x => x.x <= saat(v.zaman).slice(0, 2)) : v.seri);   // gelmemiş saat sıfır değildir
      yaz(kutu, h`${kpiler(v)}${yol(v)}${v.toplam ? grafikler(v) : ""}${listeler(v)}${!v.toplam && !v.stok_sayim ? bos("Bu ekranda görebileceğiniz bir özet yok. Soldaki menüden devam edin.") : ""}`);
      const g = ad => $(`[data-g="${ad}"]`, kutu), ozet = `${tarih(v.donem.bas)} ile ${tarih(v.donem.bit)} arası`;
      if (g("tutar")) grafik(g("tutar"), {veri: v.hazir.veri, alan: "tutar", tur: "hat", bicim: para, etiket: `Sipariş tutarı grafiği, ${ozet}, toplam ${para(v.toplam.tutar)}`, yukseklik: 230});
      const satir = Math.max(v.bayiler?.filter(b => b.adet).length || 0, v.urunler?.length || 0);   // yanındaki listelerle aynı boyda
      if (g("adet")) grafik(g("adet"), {veri: v.hazir.veri, alan: "adet", tur: "sutun", bicim: x => `${sayi(x)} sipariş`, etiket: `Sipariş sayısı grafiği, ${ozet}, toplam ${sayi(v.toplam.adet)}`, yukseklik: innerWidth > 1180 ? Math.max(230, satir * 39 - 9) : 230});
    } catch (x) { if (sessiz) throw x; if (!(x instanceof Hata)) console.error(x); if (n === sira) yaz(kutu, hataKutusu(x)); }
    finally { if (n === sira) kutu.classList.remove("liste-yukleniyor"); }
  };
}
