/* Genel Bakış: yalnız gerçek sayılar. Okunamayan değer "Doğrulanamadı" görünür. */
import {O, bosGenis, h, tarihSaat, yaz} from "../panel/cekirdek.js";
import {deger, sistemRozeti} from "./ortak.js";

const kart = (ad, n, not, hedef, dikkat) => h`<a class="kpi ${dikkat ? "dikkat" : ""}" href="#${hedef}"><div class="ad">${ad}</div><div class="deger">${deger(n)}</div><div class="not">${not}</div></a>`;
function botNotu(v) {
  const l = [];
  if (v.ulasilamayan_bot) l.push(`${v.ulasilamayan_bot} bot doğrulanamadı`);
  if (v.denetlenmemis_bot) l.push(`${v.denetlenmemis_bot} bot henüz denetlenmedi`);
  return l.join(", ") || (v.saglikli_bot || v.sorunlu_bot ? "Aktif firmaların botları denetlendi" : "Denetlenecek bot yok");
}
export function genel(kok) {
  return () => {
    const v = O.veri, l = v.ilgilenilecek, kesin = v.sorunlu_bot || v.saglikli_bot || !v.bagli_bot;
    yaz(kok, h`<section class="kart kpiler" aria-label="Firmalar ve botlar">
        ${kart("Toplam firma", v.toplam_firma, "Tezgah'ta açılmış", "firmalar")}
        ${kart("Aktif firma", v.aktif_firma, `${v.toplam_firma - v.aktif_firma} firma durdurulmuş`, "firmalar")}
        ${kart("Bağlı Telegram botu", v.bagli_bot, "Firmaya bağlanmış bot", "saglik")}
        ${kart("Bağlantı sorunu olan bot", kesin ? v.sorunlu_bot : null, botNotu(v), "saglik", v.sorunlu_bot)}</section>
      <section class="kart kpiler" style="--n:3" aria-label="Bugün">
        ${kart("Açık destek talebi", v.acik_destek, "Yeni ve incelenen", "destek", v.acik_destek)}
        ${kart("Sistem hatası", v.hata_24s, "Son 24 saat", "saglik", v.hata_24s)}
        ${kart("Bugünkü sipariş", v.bugun_siparis, v.okunamayan.length ? `Okunamayan: ${v.okunamayan.join(", ")}` : "Bütün firmaların toplamı", "firmalar")}</section>
      <section class="kart"><header><div><h2>İlgilenilmesi gereken firmalar</h2><p>Son teknisyen turu: ${v.son_tur ? tarihSaat(v.son_tur) : "bu açılışta henüz olmadı"}</p></div><a href="#firmalar">Bütün firmalar</a></header>
        ${l.length ? h`<ul class="liste-s">${l.map(f => h`<li><a href="#firmalar/${f.id}"><span><b>${f.ad}</b><small>${f.sistem.nedenler.join(" ")}</small></span>${sistemRozeti(f.sistem)}</a></li>`)}</ul>`
          : v.denetlenmemis_bot ? bosGenis("Bilinen bir sorun yok", "Bazı botlar henüz denetlenmedi. Teknisyen beş dakikada bir bakar.") : bosGenis("Her şey yolunda", "Şu an ilgilenmeniz gereken bir firma yok.")}</section>`);
  };
}
