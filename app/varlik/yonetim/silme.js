/* Firma silme: önizleme, verileri indirme, adı birebir yazma, ayrı son onay. Asıl engeller sunucudadır. */
import {$, Hata, alan, api, bildir, degerler, h, ikon, pencere, sayi, sor} from "../panel/cekirdek.js";

const TABLO = {siparisler: "Siparişler", urunler: "Ürünler", bayiler: "Bayiler", kullanicilar: "Kullanıcılar", konusmalar: "Bayi konuşmaları", taslaklar: "Mesajlar", ayarlar: "Firma ayarları", islem_log: "İşlem kayıtları", hata_bildirimleri: "Destek talepleri"};
export async function firmaSil(id) {
  const yol = `/yonetim/firmalar/${id}`, s = await api(yol + "/silme-onizleme");
  if (s.engeller.length) { await pencere({baslik: `${s.ad} şu an silinemez`, aciklama: s.engeller.join(" "), dugme: "", vazgec: "Kapat"}); return false; }
  const bilinen = Object.entries(TABLO).filter(([t]) => s.sayimlar[t]), diger = Object.entries(s.sayimlar).filter(([t]) => !TABLO[t]).reduce((n, [, x]) => n + x, 0);
  let indi = s.disa_aktarildi;
  const ad = await pencere({baslik: `${s.ad} silinecek`, aciklama: "Bu işlem geri alınamaz. Silinen firmanın kimliği bir daha kullanılamaz.", dugme: "Devam et", tehlike: true, genis: true,
    govde: h`<dl class="bilgi bosluklu">${bilinen.map(([t, a]) => h`<div><dt>${a}</dt><dd class="sayi">${sayi(s.sayimlar[t])}</dd></div>`)}${diger ? h`<div><dt>Diğer kayıtlar</dt><dd class="sayi">${sayi(diger)}</dd></div>` : ""}</dl>
      <div class="ayar-satir bosluklu"><div><b>1. Verileri indirin</b><p data-indi role="status">${indi ? "İndirildi." : "Bütün kayıtlar tek dosyada iner. Dosyayı saklayın ya da müşteriye teslim edin."}</p></div><a class="d" data-indir href="${yol}/disa-aktar" download>${ikon("download")}Verileri indir</a></div>
      <div class="ayar-satir"><div><b>2. Firma adını aynen yazın</b><p>${s.ad}</p></div></div><div class="alanlar" style="margin-top:0">${alan({ad: "onay_adi", etiket: "Firma adı", tam: true, autocomplete: "off", spellcheck: "false"})}</div>`,
    hazir: d => $("[data-indir]", d).addEventListener("click", () => {
      const yazi = $("[data-indi]", d); let n = 0;
      yazi.textContent = "İndiriliyor.";
      const bak = async () => {   // indirmenin sunucuya ulaştığı doğrulanır
        try { indi = (await api(yol + "/silme-onizleme")).disa_aktarildi; } catch {}
        if (indi) yazi.textContent = "İndirildi."; else if (++n < 15 && d.isConnected) setTimeout(bak, 1000); else yazi.textContent = "İndirme doğrulanamadı. Yeniden deneyin.";
      };
      setTimeout(bak, 800);
    }),
    gonder: async f => {
      const yazilan = degerler(f).onay_adi, hata = !indi ? {genel: "Önce verileri indirin."} : yazilan !== s.ad ? {onay_adi: "Firma adını aynen yazın."} : null;
      if (hata) throw new Hata("", {hatalar: hata});
      return yazilan;
    }});
  if (!ad) return false;
  if (!await sor("Son onay", `${s.ad} firmasının bütün verisi kalıcı olarak silinecek. Emin misiniz?`, "Evet, kalıcı olarak sil", true)) return false;
  const v = await api(yol + "/sil", {onay_adi: ad, onay: "KALICI"});
  bildir(`${v.ad} silindi. Diğer firmalara dokunulmadı.`);
  return true;
}
