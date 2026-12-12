// Manda a la PC lo que se lee. Solo en el Brave escondido (abierto con #surebets-auto) pasa de una página
// a otra, despacio, según le diga la PC. Si una casa pide verificar que eres humano, se detiene y avisa.
(() => {
  const h = /^#surebets-auto([12]?)$/.exec(location.hash);
  if (h) { sessionStorage.surebetsAuto = "1"; sessionStorage.surebetsFila = h[1]; }
  const auto = sessionStorage.surebetsAuto === "1";
  const casa = Object.keys(SB.casas).find(n => location.hostname.includes(n));
  SB.ponerAuto(auto);
  if (auto) {                               // escondido nadie ve las animaciones: gastan procesador
    const e = document.createElement('style');
    e.textContent = '*,*::before,*::after{animation:none!important;transition:none!important}';
    document.documentElement?.append(e);
    addEventListener('play', ev => ev.target.pause?.(), true);
  }
  // en un partido pasa por las pestañas (tarjetas, estadísticas...): una vuelta abre las secciones y la otra lee
  let antes = -1, vuelta = 0, pestana = 0, nada = 0, completa = false;
  async function leer() {
    const m = {casa, lecturas: [], oculta: document.hidden && !auto, auto, pagina: location.href.split("#")[0], completa, paso: sessionStorage.surebetsPaso, fila: sessionStorage.surebetsFila || ""};
    try {
      const k = SB.casas[casa], partido = k.esPartido();
      if (k.bloqueada()) m.bloqueada = true;
      else if (!completa || !auto) {
        m.lecturas = (partido ? [k.partido()] : k.lista())
          .filter(x => x?.local && x.visita && Object.keys(x.mercados).length).slice(0, 200);
        // pasa a lo siguiente cuando dos lecturas seguidas traen lo mismo: ya terminó de cargar
        const hay = m.lecturas.reduce((s, x) => s + 1 + Object.keys(x.mercados).length, 0), igual = hay === antes;
        antes = hay;
        if (m.lecturas.length && ++vuelta >= 2 && (igual || vuelta >= 5)) {
          vuelta = 0; antes = -1;
          if (auto && partido && pestana < k.pestanas.length) k.irA(k.pestanas[pestana++]);
          else if (!(auto && !partido && pestana < 8 && k.masLigas?.(++pestana))) completa = true;
        }
        else if (!m.lecturas.length && ++nada >= 8) completa = true;   // medio minuto sin nada: no hay partidos
      }
    } catch (e) { m.error = String(e.message).slice(0, 200); }
    try {
      const r = await chrome.runtime.sendMessage(m);
      if (!auto || !r?.ir || m.bloqueada) return;
      const u = new URL(r.ir);
      if (u.origin !== location.origin || sessionStorage.surebetsPaso === r.paso) return;
      sessionStorage.surebetsPaso = r.paso;
      location.href = u.href;
    } catch {}                                 // PC sin servidor: se intenta en la próxima
  }
  setTimeout(leer, 2500);
  setInterval(leer, 2500);          // si no navega, vuelve a leer cada 2 minutos
  setInterval(() => { vuelta = pestana = nada = 0; antes = -1; completa = false; }, 120000);
})();
