/* Sekme kilidi: sayfanın her isteğine açıldığı firmayı ve anahtarını ekler. Oturumdaki firma başka sekmede değiştiyse
   sunucu işlemi reddeder, bu ekran da kilitlenir. Panel ve yönetim sayfalarında ortak. */
(() => {
  const {firma, anahtar} = document.body.dataset, asil = window.fetch.bind(window);
  window.sekmeYolu = yol => firma ? yol + (yol.includes("?") ? "&" : "?") + "sekme_firma=" + encodeURIComponent(firma) : yol;
  function kilitle(yazi) {
    if (document.getElementById("sekme-kilidi")) return;
    const d = document.createElement("dialog");
    d.id = "sekme-kilidi";
    d.setAttribute("aria-labelledby", "sekme-kilidi-baslik");
    d.style.cssText = "max-width:440px;border:0;border-radius:14px;padding:24px;background:#fff;color:#141416";
    d.innerHTML = '<h2 id="sekme-kilidi-baslik" style="margin:0 0 8px;font-size:19px">Bu sekme kilitlendi</h2><p style="margin:0 0 18px"></p><button type="button" class="ana">Güncel paneli aç</button>';
    d.querySelector("p").textContent = yazi;
    d.querySelector("button").addEventListener("click", () => location.reload());
    d.setAttribute("closedby", "none");                         // Esc ile kapanmaz
    d.addEventListener("close", () => location.reload());       // eski tarayıcıda kapanırsa güncel panel açılır
    document.body.appendChild(d);
    d.showModal();
  }
  window.fetch = async (yol, secenek = {}) => {
    if (anahtar && typeof yol === "string" && /^\/(panel|yonetim)(\/|$)/.test(yol)) {
      const h = new Headers(secenek.headers);
      if (firma) h.set("X-Firma", firma);
      h.set("X-Sekme-Anahtari", anahtar);
      secenek = {...secenek, headers: h};
    }
    const r = await asil(yol, secenek);
    if (r.status === 403 || r.status === 409) {
      try { const v = await r.clone().json(); if (v.sekme_kilidi) kilitle(v.hata); } catch {}
    }
    return r;
  };
})();
