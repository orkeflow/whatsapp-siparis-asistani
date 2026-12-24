/* Sistem Sağlığı ve Teknisyen: gerçek kontrollerin son sonuçları. */
import {api, bosGenis, h, hataKutusu, ikon, sayi, tablo, tarihSaat, yaz, Hata} from "../panel/cekirdek.js";
import {baglantiRozeti, deger} from "./ortak.js";
import {hataSatiri} from "./firmalar.js";

/* Yenilenince baştan çizilen sayfa; geç gelen eski cevap atılır, sessiz yenilemede hata eskisini silmez. */
const sayfa = (kok, adres, ciz) => { let sira = 0; return async sessiz => {
  const n = ++sira;
  try { const v = await api(adres); if (n === sira && kok.isConnected) yaz(kok, ciz(v)); }
  catch (x) { if (!(x instanceof Hata)) console.error(x); if (n === sira && !sessiz) yaz(kok, hataKutusu(x)); }
}; };
const kpi = (ad, d, not, dikkat) => h`<div class="kpi ${dikkat ? "dikkat" : ""}"><div class="ad">${ad}</div><div class="deger">${d}</div><div class="not">${not}</div></div>`;
const kart = (baslik, aciklama, ic) => h`<section class="kart"><header><div><h2>${baslik}</h2>${aciklama ? h`<p>${aciklama}</p>` : ""}</div></header><div class="bosluklu">${ic}</div></section>`;
const bosSatir = y => h`<div class="bos">${y}</div>`;
const ONARIM = {takilan_mesaj: "Cevapsız kalan bayi mesajını yeniden işledi", icmal: "Gün sonu raporunu yeniden gönderdi", eksik_kalkti: "Firma eksiği düzeldi, uyarı kalktı"};
const duzeltme = d => { let ne = d.ne; try { ne = JSON.parse(d.ne).tur; } catch {} return h`<div class="kayit"><small>${tarihSaat(d.tarih)} · ${d.firma}</small><div>${ONARIM[ne] || ne}</div></div>`; };
const duzeltmeler = l => l == null ? bosSatir("Doğrulanamadı, bilgi okunamadı.") : l.length ? l.map(duzeltme) : bosSatir("Son 24 saatte otomatik düzeltme yapılmadı.");

export const saglik = kok => sayfa(kok, "/yonetim/saglik", v => {
  const vt = v.veritabani, t = v.teknisyen, bekleyen = v.takilan.filter(x => x.bekliyor || x.yeniden_islendi || x.atlandi);
  return h`${v.okunamayan.length ? h`<div class="bant" style="margin:0 0 16px" role="status">${ikon("triangle-alert")}<p>Bazı bilgiler okunamadı: ${v.okunamayan.join(", ")}. Aşağıdaki listeler eksik olabilir.</p></div>` : ""}
    <section class="kart kpiler kisa">${kpi("Veritabanı", vt.durum === "calisiyor" ? "Çalışıyor" : "Ulaşılamadı", vt.sure_ms == null ? "Cevap alınamadı" : `${sayi(vt.sure_ms)} ms, şimdi denendi`, vt.durum !== "calisiyor")}
      ${kpi("Son başarılı kontrol", t.son_basarili ? tarihSaat(t.son_basarili) : "Henüz yok", t.son_tur ? `Son tur ${tarihSaat(t.son_tur)}${t.yarim ? ", yarım kaldı" : ""}` : "Bu açılışta tur olmadı")}
      ${kpi("Sistem hatası", deger(v.hata_sayisi), "Son 24 saat", v.hata_sayisi)}${kpi("Gönderilemeyen mesaj", v.okunamayan.length ? deger(null) : deger(v.gitmeyen_sayisi), "Son 24 saat", v.gitmeyen_sayisi)}</section>
    ${kart("Telegram bağlantıları", "Teknisyen beş dakikada bir bakar. Kontrol et düğmesi yalnız okur, kimseye mesaj göndermez.", v.botlar.length ? tablo([{ad: "Firma"}, {ad: "Bot"}, {ad: "Durum"}, {ad: "Son kontrol"}, {ad: "Son başarılı"}, {ad: "İşlem", gizli: 1}], v.botlar.map(b => h`<tr class="${b.firma_durum === "aktif" ? "" : "pasif"}"><td><a href="#firmalar/${b.firma_id}">${b.firma}</a>${b.firma_durum === "aktif" ? "" : h`<span class="alt">Firma durduruldu</span>`}</td>
      <td class="tek">@${b.bot}</td><td class="tam">${baglantiRozeti(b)}${b.durum === "calisiyor" ? "" : h`<span class="alt">${b.aciklama}</span>`}</td><td class="tam sayi" data-ad="Son kontrol">${b.zaman ? tarihSaat(b.zaman) : "-"}</td><td class="tam sayi" data-ad="Son başarılı">${b.son_basarili ? tarihSaat(b.son_basarili) : "-"}</td>
      <td class="islem"><span class="kalemler"><button type="button" class="d k" data-eylem="baglanti-kontrol" data-id="${b.firma_id}">Kontrol et</button></span></td></tr>`), {ad: "Telegram bağlantıları"}) : bosSatir("Bağlı bot yok."))}
    ${kart("Sistem hataları", "Son 24 saat, en yeni 50 kayıt. Telefon, e-posta ve anahtarlar gizlenir.", v.hatalar.length ? v.hatalar.map(x => hataSatiri(x, true)) : bosSatir(v.hata_sayisi == null ? "Doğrulanamadı, bilgi okunamadı." : "Son 24 saatte hata yok."))}
    ${kart("Gönderilemeyen mesajlar", "Son 24 saat, en yeni 50 kayıt.", v.gitmeyenler.length ? v.gitmeyenler.map(x => h`<div class="kayit"><small>${tarihSaat(x.tarih)} · ${x.firma} · ${x.tur} · ${x.alici}</small><div>${x.sebep}</div></div>`) : bosSatir("Gönderilemeyen mesaj yok."))}
    ${kart("Cevapsız kalan bayi mesajları", "Hata yüzünden işlenemeyen mesajlar. Teknisyen yeniden dener.", bekleyen.length ? bekleyen.map(x => h`<div class="kayit"><b>${x.firma}</b><div>${sayi(x.bekliyor)} bekliyor, ${sayi(x.yeniden_islendi)} yeniden işlendi, ${sayi(x.atlandi)} atlandı</div></div>`) : bosSatir("Cevapsız kalan mesaj yok."))}
    ${kart("Otomatik düzeltmeler", "Son 24 saat.", duzeltmeler(v.duzeltmeler))}`;
});

const SINIF = {kod_hatasi: ["Program hatası", "hata"], gecici_dis: ["Dış servis", "uyari"], firma_eksigi: ["Firma eksiği", ""], sistem: ["Teknisyen", "uyari"]};
const bulgu = b => { const [ad, renk] = SINIF[b.sinif] || [b.sinif, ""], acik = b.durum === "acik"; return h`<div class="kayit"><div class="dizi"><span class="rozet ${acik ? renk : "iyi"}">${acik ? ad : "Düzeldi"}</span>${b.firma_id ? h`<a href="#firmalar/${b.firma_id}">${b.firma}</a>` : h`<b>${b.firma}</b>`}</div><div style="margin-top:5px">${b.aciklama}</div><small>${sayi(b.sayi)} kez, ilk ${tarihSaat(b.ilk)}, son ${tarihSaat(b.son)}${b.bildirildi ? ", haber verildi" : ""}</small>${b.ayrinti ? h`<details><summary>Teknik ayrıntı</summary><pre>${b.ayrinti}</pre></details>` : ""}</div>`; };
export const teknisyen = kok => sayfa(kok, "/yonetim/teknisyen", v => {
  const acik = v.bulgular.filter(b => b.durum === "acik"), kapanan = v.bulgular.filter(b => b.durum !== "acik"), t = v.son_tur;
  return h`<section class="kart kpiler kisa">${kpi("Son tur", t ? tarihSaat(t.tarih) : "Henüz yok", t ? (t.yarim ? "Yarım kaldı, sonraki turda sürer" : "Beş dakikada bir") : "Bu açılışta tur olmadı")}${kpi("Açık bulgu", sayi(acik.length), "Düzelince kendiliğinden kalkar", acik.length)}
      ${kpi("Otomatik düzeltme", sayi(v.duzeltilen.length), "Son 24 saat")}${kpi("Haber", v.telegram ? "Açık" : "Kapalı", v.telegram ? "Önemli sorunlar e-postayla gelir" : "Bildirim adresi tanımlı değil")}</section>
    ${kart("Açık bulgular", "", acik.length ? acik.map(bulgu) : bosGenis("Açık sorun yok", "Teknisyenin bildiği, çözüm bekleyen bir şey yok."))}
    ${kart("Otomatik düzeltmeler", "Son 24 saat.", duzeltmeler(v.duzeltilen))}${kapanan.length ? kart("Düzelenler", "Son 24 saatte kapanan bulgular.", kapanan.map(bulgu)) : ""}`;
});
