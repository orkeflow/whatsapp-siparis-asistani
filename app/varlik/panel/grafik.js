/* Küçük SVG grafikler: tek seri, tek renk, üzerine gelince değer. Veri tablosu her grafiğin altında açılır. */
import {h, yaz, $, sayi, kisaPara, tarih} from "./cekirdek.js";

const NS = "http://www.w3.org/2000/svg";
const el = (ad, n) => { const e = document.createElementNS(NS, ad); for (const k in n) e.setAttribute(k, n[k]); return e; };
const AY = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];

/* Uzun aralık okunur kalsın: 62 günden fazlası hafta, 200 günden fazlası ay olarak toplanır. */
export function seriHazirla(seri) {
  const saatlik = seri[0]?.x.length === 2;
  if (saatlik) return {birim: "saat", veri: seri.map(s => ({...s, kisa: s.x, uzun: `${s.x}:00-${s.x}:59`}))};
  const birim = seri.length > 200 ? "ay" : seri.length > 62 ? "hafta" : "gün";
  if (birim === "gün") return {birim, veri: seri.map(s => ({...s, kisa: `${+s.x.slice(8)} ${AY[+s.x.slice(5, 7) - 1]}`, uzun: tarih(s.x)}))};
  const m = new Map();
  for (const s of seri) {
    let k = s.x.slice(0, 7);
    if (birim === "hafta") { const g = new Date(s.x + "T12:00"); g.setDate(g.getDate() - (g.getDay() + 6) % 7); k = g.toLocaleDateString("sv-SE"); }
    const v = m.get(k) || {x: k, adet: 0, tutar: 0};
    v.adet += s.adet; v.tutar += s.tutar; m.set(k, v);
  }
  return {birim, veri: [...m.values()].map(v => birim === "ay" ? {...v, kisa: `${AY[+v.x.slice(5, 7) - 1]} ${v.x.slice(2, 4)}`, uzun: `${AY[+v.x.slice(5, 7) - 1]} ${v.x.slice(0, 4)}`}
    : {...v, kisa: `${+v.x.slice(8)} ${AY[+v.x.slice(5, 7) - 1]}`, uzun: `${tarih(v.x)} haftası`})};
}
function tavan(m, tam) {   // eksenin yuvarlak üst değeri ve adımı
  if (m <= 0) return [tam ? 4 : 100, tam ? 1 : 25];
  const ham = m / 4, us = 10 ** Math.floor(Math.log10(ham));
  let a = [1, 2, 2.5, 5, 10].map(x => x * us).find(x => x >= ham);
  if (tam) a = Math.max(1, Math.ceil(a));
  return [Math.ceil(m / a) * a, a];
}
/* tur: "hat" ya da "sutun" */
export function grafik(kutu, {veri, alan, tur, bicim, etiket, yukseklik = 220}) {
  yaz(kutu, h`<div class="grafik" role="img" tabindex="0" aria-label="${etiket}"></div>`);
  const k = $(".grafik", kutu);
  const ciz = () => {
    const en = k.clientWidth;
    if (!en) return;
    const sol = alan === "tutar" ? 46 : 30, sag = 8, ust = 10, alt = 24, y0 = yukseklik - alt, yuk = y0 - ust;
    const degerler = veri.map(v => v[alan]), [tepe, adim] = tavan(Math.max(...degerler, 0), alan === "adet"), n = veri.length;
    const bant = (en - sol - sag) / n, x = i => tur === "hat" && n > 1 ? sol + 4 + i * (en - sol - sag - 8) / (n - 1) : sol + bant * (i + .5), y = v => y0 - v / tepe * yuk;
    const s = el("svg", {class: "cizim", viewBox: `0 0 ${en} ${yukseklik}`, height: yukseklik, "aria-hidden": "true"});
    for (let v = 0; v <= tepe + adim / 2; v += adim) {
      s.append(el("line", {class: "izgara-c", x1: sol, x2: en - sag, y1: y(v), y2: y(v)}));
      const t = el("text", {x: sol - 8, y: y(v) + 4, "text-anchor": "end"}); t.textContent = alan === "tutar" ? kisaPara(v) : sayi(v); s.append(t);
    }
    const atla = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((en - sol) / 58))));
    veri.forEach((v, i) => {
      if (i % atla) return;
      const t = el("text", {x: x(i), y: yukseklik - 6, "text-anchor": n > 1 && i === 0 && tur === "hat" ? "start" : n > 1 && i === n - 1 && tur === "hat" ? "end" : "middle"}); t.textContent = v.kisa; s.append(t);
    });
    const imlec = el("line", {class: "imlec", y1: ust, y2: y0, visibility: "hidden"}), nok = el("circle", {class: "nok", r: 5, visibility: "hidden"}), cubuklar = [];
    if (tur === "hat") {
      const yol = veri.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v[alan])}`).join("");
      const gecis = el("linearGradient", {id: "grafik-gecis", x1: 0, y1: 0, x2: 0, y2: 1}), tanim = el("defs", {});
      gecis.append(el("stop", {offset: "0", "stop-opacity": ".32"}), el("stop", {offset: "1", "stop-opacity": ".02"})); tanim.append(gecis); s.append(tanim);
      if (n > 1) s.append(el("path", {class: "alan-dolgu", d: `${yol}L${x(n - 1)},${y0}L${x(0)},${y0}Z`}), el("path", {class: "hat", d: yol}));
      s.append(imlec, nok);
      if (n === 1) { nok.setAttribute("cx", x(0)); nok.setAttribute("cy", y(veri[0][alan])); nok.setAttribute("visibility", "visible"); }
    } else veri.forEach((v, i) => {
      const w = Math.max(1, Math.min(24, bant - 2)), yy = y(v[alan]), r = Math.min(4, w / 2, y0 - yy), sx = x(i) - w / 2;
      const c = el("path", {class: "cubuk ikincil", d: v[alan] ? `M${sx},${y0}V${yy + r}Q${sx},${yy} ${sx + r},${yy}H${sx + w - r}Q${sx + w},${yy} ${sx + w},${yy + r}V${y0}Z` : ""});
      cubuklar.push(c); s.append(c);
    });
    const ip = document.createElement("div"); ip.className = "ipucu"; ip.hidden = true;
    k.replaceChildren(s, ip);
    let secili = -1;
    const goster = i => {
      secili = i; ip.hidden = i < 0; cubuklar.forEach((c, j) => c.classList.toggle("sec", j === i));
      if (tur === "hat" && n > 1) for (const e of [imlec, nok]) e.setAttribute("visibility", i < 0 ? "hidden" : "visible");
      if (i < 0) return;
      imlec.setAttribute("x1", x(i)); imlec.setAttribute("x2", x(i)); nok.setAttribute("cx", x(i)); nok.setAttribute("cy", y(veri[i][alan]));
      yaz(ip, h`<b class="sayi">${bicim(veri[i][alan])}</b><span>${veri[i].uzun}</span>`);
      ip.style.left = Math.max(0, Math.min(en - ip.offsetWidth, x(i) + (x(i) > en / 2 ? -ip.offsetWidth - 10 : 10))) + "px"; ip.style.top = "4px";
    };
    k.onpointermove = e => { const r = k.getBoundingClientRect(), px = e.clientX - r.left; goster(Math.max(0, Math.min(n - 1, tur === "hat" && n > 1 ? Math.round((px - sol - 4) / ((en - sol - sag - 8) / (n - 1))) : Math.floor((px - sol) / bant)))); };
    k.onpointerleave = k.onblur = () => goster(-1);
    k.onkeydown = e => { const a = {ArrowLeft: -1, ArrowRight: 1}[e.key]; if (a) { e.preventDefault(); goster(Math.max(0, Math.min(n - 1, secili < 0 ? (a > 0 ? 0 : n - 1) : secili + a))); } };
  };
  ciz();
  const g = new ResizeObserver(() => k.isConnected ? ciz() : g.disconnect());
  g.observe(k);
}
/* yatay çubuk listesi: {ad, deger, yazi, ek, git, ikincil} */
export function cubukListe(liste) {
  const m = Math.max(...liste.map(x => x.deger), 1);
  return h`<ul class="cubuklar">${liste.map(x => {
    const ic = h`<span class="ust-s"><span>${x.ad}</span><b>${x.yazi}${x.ek ? h` <small>${x.ek}</small>` : ""}</b></span><i class="${x.ikincil ? "ikincil" : ""}" style="width:${(x.deger / m * 100).toFixed(1)}%"></i>`;
    return h`<li>${x.git ? h`<a href="${x.git}">${ic}</a>` : h`<div class="s">${ic}</div>`}</li>`;
  })}</ul>`;
}
