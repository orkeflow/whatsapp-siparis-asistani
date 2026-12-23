import {$, adres, alan, api, cekmeceTazele, aramaKutusu, baglanti, bildir, bosGenis, cekmece, degerler, dosyaYolu, durumRozeti, excelYukle, eylem, girdi, h, ikon, izinli, listeSayfasi, para, pencere, sayfalama, sayi, sorgu, tablo, tarih, tarihSaat, tel, yaz} from "./cekirdek.js";
import {cubukListe} from "./grafik.js";

const degisti = () => window.dispatchEvent(new Event("tezgah:degisti"));
const tg = b => b.telegram ? h`<span class="rozet iyi">${ikon("check")}Bağlı</span>` : h`<span class="rozet">${ikon("clock")}Bağlanmadı</span>`;
export function bayiler(kok) {
  const d = izinli("bayi.duzenle");
  return listeSayfasi(kok, {
    ust: h`<div data-sayim></div><div class="filtre">${aramaKutusu("Bayi, yetkili ya da telefon", adres().p.ara)}<select class="kutu" data-filtre="telegram" aria-label="Telegram durumu"><option value="">Telegram: hepsi</option><option value="bagli">Bağlı</option><option value="bagsiz">Bağlanmayan</option></select>
      <span class="bosluk"></span><a class="d" href="${dosyaYolu("/panel/bayiler.xlsx")}">${ikon("download")}Excel indir</a>${d ? h`<button type="button" class="d" data-eylem="bayi-yukle">${ikon("upload")}Excel yükle</button><button type="button" class="d birincil" data-eylem="bayi-duzenle">${ikon("plus")}Yeni bayi</button>` : ""}</div>`,
    yukle: () => { const p = adres().p; $('[data-filtre="telegram"]', kok).value = p.telegram || ""; return api("/panel/bayiler" + sorgu({ara: p.ara, durum: p.durum, telegram: p.telegram, sayfa: p.sayfa, sirala: p.sirala, artan: p.artan})); },
    sonra: v => {
      const p = adres().p, s = v.sayimlar, k = (ad, n, f, x) => h`<button type="button" class="kpi" data-eylem="cip" data-f="${f}" data-d="${x}" aria-pressed="${String(p[f] === x)}"><span class="ad">${ad}</span><div class="deger">${sayi(n)}</div></button>`;
      yaz($("[data-sayim]", kok), h`<section class="kart kpiler kisa" style="--n:5" aria-label="Bayi sayıları"><button type="button" class="kpi" data-eylem="filtre-temizle"><span class="ad">Toplam bayi</span><div class="deger">${sayi(s.toplam)}</div></button>${k("Aktif", s.aktif, "durum", "aktif")}${k("Pasif", s.pasif, "durum", "pasif")}${k("Telegram'a bağlı", s.bagli, "telegram", "bagli")}${k("Bağlanmayan", s.bagsiz, "telegram", "bagsiz")}</section>`);
    },
    ciz: v => {
      const p = adres().p, g = izinli("siparis.gor");
      if (!v.adet) return p.ara || p.durum || p.telegram ? bosGenis("Bu filtreye uyan bayi yok", "Aramayı kısaltın ya da filtreleri temizleyin.", h`<button type="button" class="d" data-eylem="filtre-temizle">Filtreleri temizle</button>`)
        : bosGenis("Henüz bayi yok", "Bot yalnız buraya eklediğiniz bayilerden sipariş alır. Tek tek ekleyin ya da Excel listenizi yükleyin.");
      return h`${tablo([{ad: "Bayi", sirala: "ad"}, {ad: "Yetkili", sakla: 1}, {ad: "Telefon"}, {ad: "İskonto", sag: 1, sirala: "iskonto"}, {ad: "Telegram"}, ...(g ? [{ad: "Son sipariş", sirala: "son", sakla: 1}, {ad: "Bu ayki tutar", sag: 1, sirala: "ay"}] : []), {ad: "Durum"}, {ad: "İşlemler", gizli: 1}],
        v.bayiler.map(b => h`<tr class="tik ${b.aktif ? "" : "pasif"}" data-eylem="bayi-ac" data-id="${b.bayi_id}"><td><button type="button" class="bag" data-eylem="bayi-ac" data-id="${b.bayi_id}">${b.bayi_adi}</button></td><td class="sakla">${b.yetkili || h`<span class="soluk">-</span>`}</td><td class="tek sayi">${tel(b.telefon)}</td><td class="sag" data-ad="İskonto">%${sayi(b.iskonto_orani)}</td>
          <td>${tg(b)}</td>${g ? h`<td class="tek sayi sakla">${b.son ? tarih(b.son) : h`<span class="soluk">Hiç yok</span>`}</td><td class="sag" data-ad="Bu ay">${para(b.ay_tutar)}</td>` : ""}<td>${b.aktif ? h`<span class="rozet iyi">${ikon("check")}Aktif</span>` : h`<span class="rozet">${ikon("ban")}Pasif</span>`}</td>
          <td class="islem"><span class="kalemler">${d ? h`<button type="button" class="d k" data-eylem="bayi-duzenle" data-id="${b.bayi_id}">Düzenle</button>` : ""}</span></td></tr>`), {sirala: p.sirala || "ad", artan: p.artan !== "0", ad: "Bayiler"})}${sayfalama(v, "bayi")}`;
    }});
}
eylem("bayi-yukle", () => excelYukle("/panel/bayiler/yukle", "bayi", degisti));
eylem("bayi-duzenle", async b => {
  const x = b.dataset.id ? (await api("/panel/bayi/" + encodeURIComponent(b.dataset.id))).bayi : null;
  const v = await pencere({baslik: x ? x.bayi_adi : "Yeni bayi", aciklama: x ? "Telefon değişse de sipariş geçmişi bu bayide kalır." : "Bayi bu telefon numarasıyla bota bağlanır.",
    govde: h`<div class="alanlar">${alan({ad: "bayi_adi", etiket: "Bayi adı", deger: x?.bayi_adi, zorunlu: true, tam: true, maxlength: 80})}${alan({ad: "yetkili", etiket: "Yetkili kişi", deger: x?.yetkili, maxlength: 80})}${alan({ad: "telefon", etiket: "Telefon", deger: x ? tel(x.telefon) : "", tur: "tel", zorunlu: true, placeholder: "05XX XXX XX XX"})}
      ${alan({ad: "iskonto_orani", etiket: "İskonto (%)", deger: girdi(x?.iskonto_orani ?? 0), inputmode: "decimal"})}${alan({ad: "aktif", etiket: "Durum", deger: x && !x.aktif ? "hayir" : "evet", secenekler: [["evet", "Aktif, sipariş verebilir"], ["hayir", "Pasif, sipariş veremez"]]})}</div>`,
    gonder: f => api("/panel/bayiler", {...degerler(f), eski_telefon: x?.telefon || ""})});
  if (v) { bildir("Bayi kaydedildi."); degisti(); cekmeceTazele(); }
});
eylem("bayi-ac", (b, e) => { e.preventDefault(); return cekmece(async () => {
  const v = await api("/panel/bayi/" + encodeURIComponent(b.dataset.id)), x = v.bayi;
  return {baslik: x.bayi_adi, alt: h`<span class="rozetler" style="margin-top:6px">${x.aktif ? h`<span class="rozet iyi">${ikon("check")}Aktif</span>` : h`<span class="rozet">${ikon("ban")}Pasif</span>`}${x.telegram ? h`<span class="rozet iyi">${ikon("send")}Telegram'a bağlı</span>` : h`<span class="rozet">${ikon("send")}Telegram'a bağlanmadı</span>`}</span>`,
    govde: h`<section class="bolum"><dl class="bilgi"><div><dt>Telefon</dt><dd class="sayi">${tel(x.telefon)}</dd></div><div><dt>Yetkili</dt><dd>${x.yetkili || "-"}</dd></div><div><dt>İskonto</dt><dd class="sayi">%${sayi(x.iskonto_orani)}</dd></div>${v.toplam ? h`<div><dt>Son sipariş</dt><dd class="sayi">${x.son ? tarihSaat(x.son) : "Hiç yok"}</dd></div>` : ""}
        ${v.toplam ? h`<div><dt>Toplam sipariş</dt><dd class="sayi">${sayi(v.toplam.adet)}${v.toplam.iptal_adet ? `, ayrıca ${sayi(v.toplam.iptal_adet)} iptal` : ""}</dd></div><div><dt>Toplam tutar</dt><dd class="sayi">${para(v.toplam.tutar)}</dd></div><div><dt>Bu ay</dt><dd class="sayi">${sayi(x.ay_adet)} sipariş, ${para(x.ay_tutar)}</dd></div>` : ""}</dl></section>
      ${v.urunler ? h`<section class="bolum"><h3>En çok sipariş ettiği ürünler</h3>${v.urunler.length ? cubukListe(v.urunler.map(u => ({ad: u.ad, deger: u.tutar, yazi: u.fiyat_eksik && !u.tutar ? "Fiyat eksik" : para(u.tutar), ek: `${sayi(u.miktar)} ${u.birim}`}))) : h`<p class="soluk">Henüz siparişi yok.</p>`}</section>
      <section class="bolum"><h3>Son siparişler</h3>${v.siparisler.length ? h`<div class="tablo-kap"><table><tbody>${v.siparisler.map(s => h`<tr class="tik" data-eylem="siparis-ac" data-no="${s.siparis_no}"><td><button type="button" class="bag sayi" data-eylem="siparis-ac" data-no="${s.siparis_no}">${s.siparis_no}</button><span class="alt sayi">${tarihSaat(s.tarih)}</span></td><td>${durumRozeti(s.durum)}</td><td class="sag">${para(s.toplam)}</td></tr>`)}</tbody></table></div>` : h`<p class="soluk">Henüz siparişi yok.</p>`}</section>` : ""}`,
    ayak: h`${izinli("bayi.duzenle") ? h`<button type="button" class="d birincil" data-eylem="bayi-duzenle" data-id="${x.bayi_id}">${ikon("pencil")}Düzenle</button>` : ""}${v.siparisler?.length ? h`<a class="d" data-kapat href="${baglanti("siparisler", {bayi_id: x.bayi_id, bayi_adi: x.bayi_adi})}">Bütün siparişleri</a>` : ""}`};
}); });
