// Cómo se lee cada casa. Solo mira: nunca toca una cuota ni el cupón, no entra a cuentas y no apuesta.
const SB = (() => {
  const texto = e => (e?.innerText || e?.textContent || "").trim();
  const lineas = e => texto(e).split(/\n+/).map(x => x.trim());
  const num = t => { const m = /^(\d{1,3})[.,](\d{2})$/.exec((t || "").trim()); return m ? +`${m[1]}.${m[2]}` : 0; };
  const hora = t => {
    const m = /(\d{1,2}):(\d{2})(?:\s*([ap])\.?\s*m)?/i.exec(t || "");
    if (!m) return "";
    let h = +m[1];
    if (m[3]) h = h % 12 + (m[3].toLowerCase() === "p" ? 12 : 0);
    return String(h).padStart(2, "0") + ":" + m[2];
  };
  const q = (e, s) => e ? [...e.querySelectorAll(s)] : [];
  function hondo(raiz, s, o = []) {          // Betsson guarda la página dentro de "shadow DOM"
    o.push(...q(raiz, s));
    for (const e of q(raiz, "*")) {
      if (!e.tagName.includes("-")) continue;
      const r = e.shadowRoot || chrome.dom.openOrClosedShadowRoot(e);
      if (r) hondo(r, s, o);
    }
    return o;
  }
  let auto = false;
  const tocados = new WeakSet();             // abre una sección cerrada una sola vez (el título, nunca cuotas)
  const abrir = e => { if (auto && e && !tocados.has(e)) { tocados.add(e); e.click(); } };

  // opción: {t: "más de 2.5", c: cuota, base: cuota normal, boost: si es mejorada}
  const op = (t, c, base, boost) => ({t, c, base: base || c, boost: !!boost});
  const junta = l => ({cuotas: l.map(x => x.c), base: l.map(x => x.base), boost: l.map(x => x.boost)});
  function ponerLineas(o, nombre, ops) {     // más/menos: solo líneas .5, que no pueden empatar
    const por = {};
    for (const x of ops) {
      const m = /^(m[aá]s|menos)(?: de)?\s+(\d+[.,]5)$/i.exec(x.t);
      if (m && x.c > 1) (por[m[2].replace(",", ".")] ||= {})[/^menos/i.test(m[1]) ? "menos" : "mas"] = x;
    }
    for (const [n, p] of Object.entries(por)) if (p.mas && p.menos) o[`${nombre} ${n}`] = junta([p.mas, p.menos]);
  }
  function ponerAmbos(o, ops) {
    const si = ops.find(x => /^s[ií]$/i.test(x.t)), no = ops.find(x => /^no$/i.test(x.t));
    if (ops.length === 2 && si?.c > 1 && no?.c > 1) o.ambos = junta([si, no]);
  }
  function poner1x2(o, ops) { if (ops.length === 3 && ops.every(x => x.c > 1)) o["1x2"] = junta(ops); }

  // título de la casa -> nombre común: "Arsenal - Total de tarjetas" = "tarjetas local"
  const COSAS = {
    goles: /^(total de goles|goles totales( más\/menos)?|totales asiáticos|total)$/,
    corners: /^(total de tiros de esquina|tiros de esquina|más\/menos córners)$/,
    tarjetas: /^(total de tarjetas|tarjetas totales más\/menos|total tarjetas)$/,
    remates: /^(total de tiros|remates totales)$/,
    arco: /^(total de tiros al arco|tiros al arco)$/,
    faltas: /^total de faltas( cometidas)?$/,
    offsides: /^total de (offsides|fueras de juego)$/,
    meta: /^total de saques de meta$/,
  };
  function cosa(titulo, local, visita) {
    let t = titulo.toLowerCase().trim(), quien = "total";
    for (const [n, q1] of [[local, "local"], [visita, "visita"]]) {
      const x = n.toLowerCase();
      if (t.startsWith(x + " ")) { quien = q1; t = t.slice(x.length); break; }
      if (t.endsWith(" " + x)) { quien = q1; t = t.slice(0, -x.length); break; }
    }
    t = t.replace(/^[\s–-]+|[\s–-]+$/g, "");
    const c = Object.keys(COSAS).find(k => COSAS[k].test(t));
    return c ? `${c} ${quien}` : "";
  }
  const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "se", "oct", "nov", "dic"];
  const fecha = t => {                        // "9 Diciembre 2026" o "09/12" -> "12-09"
    let m = /\b(\d{1,2})\/(\d{1,2})\b/.exec(t || "");
    if (m) return m[2].padStart(2, "0") + "-" + m[1].padStart(2, "0");
    m = /\b(\d{1,2}) ([a-z]{3})/i.exec(t || "");
    const i = m ? MESES.findIndex(x => m[2].toLowerCase().startsWith(x)) : -1;
    return i < 0 ? "" : String(i + 1).padStart(2, "0") + "-" + m[1].padStart(2, "0");
  };

  const enDias = n => { const d = new Date(); d.setDate(d.getDate() + n); return String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
  const cuandoStake = t => {                  // "Vie, 12:00 P. M." o "49min"
    let m = /^(\d{1,3})\s*min$/i.exec(t);
    if (m) { const d = new Date(Date.now() + m[1] * 60000); return {hora: String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"), fecha: enDias(d.getDate() === new Date().getDate() ? 0 : 1)}; }
    m = /^(dom|lun|mar|mi[eé]|jue|vie|s[aá]b|hoy|mañana)[a-zé.]*,\s*(\d.*)$/i.exec(t);
    if (!m) return {hora: "", fecha: ""};
    const d = m[1].toLowerCase(), i = ["dom", "lun", "mar", "mi", "jue", "vie", "s"].findIndex(x => d.startsWith(x));
    return {hora: hora(m[2]), fecha: d === "hoy" ? enDias(0) : d === "mañana" ? enDias(1) : enDias((i - new Date().getDay() + 7) % 7)};
  };

  const betano = {
    pestanas: ["cards", "statistics", "cornerkicks"],
    irA(n) { document.querySelector(`[data-qa="pre-event-details-market-tabs"] [data-qa="${n}"], [data-qa="${n}"]`)?.click(); },
    bloqueada: () => /splash screen|just a moment/i.test(document.title),
    esPartido: () => location.pathname.startsWith("/cuotas-de-partido/"),
    ops: c => q(c, '[data-qa="event-selection"]').map(s => { const l = lineas(s); return op(l.slice(0, -1).join(" "), num(l.at(-1))); }),
    partido() {
      const f = document.querySelector('[data-qa="pre-event-details-date-and-time"]');
      const local = texto(document.querySelector('[data-qa="pre-event-details-home-team"]'));
      const visita = texto(document.querySelector('[data-qa="pre-event-details-away-team"]'));
      if (!f || !local || !visita) return;
      const caja = id => {
        const t = document.querySelector(`[data-qa="market-type-id-${id}"]`), c = t?.closest("[data-marketid]")?.parentElement;
        if (c && !c.querySelector('[data-qa="event-selection"]')) abrir(t);
        return c;
      };
      const o = {};
      for (const id of [1, 2850]) {          // el 2850 (SuperCuotas) paga mejor: si está, reemplaza al 1
        const x = this.ops(caja(id));
        if (x.map(y => y.t).join() === "1,X,2") poner1x2(o, x);
      }
      ponerAmbos(o, this.ops(caja(15)));
      for (const t of q(document, '[data-qa^="market-type-id-"]')) {
        const k = cosa(lineas(t)[0], local, visita), c = t.closest("[data-marketid]")?.parentElement;
        if (!k || !c) continue;
        const x = this.ops(c);
        if (x.length) ponerLineas(o, k, x); else abrir(t);
      }
      return {local, visita, hora: hora(texto(f)), fecha: fecha(texto(f)), url: location.origin + location.pathname, mercados: o};
    },
    lista() {
      if (!location.pathname.startsWith("/sport/futbol/")) return [];
      return q(document, '[data-qa="event-card"],[data-qa="league_page_event"]').map(c => {
        if (!c.querySelector('[data-qa="pre-event"]') && !c.closest('[data-qa="pre-event"]')) return;
        const x = this.ops(c);
        if (x.map(y => y.t).join() !== "1,X,2") return;
        let [local, visita] = q(c, '[data-qa="participants"] .tw-truncate').map(texto);
        if (!visita) return;
        const o = {};
        poner1x2(o, x);
        return {local, visita, hora: hora(lineas(c).find(y => /^\d{1,2}:\d{2}$/.test(y))),
                fecha: fecha(lineas(c).find(y => /^\d{1,2}\/\d{1,2}$/.test(y))),
                url: c.querySelector('a[href*="/cuotas-de-partido/"]')?.href, mercados: o};
      });
    },
    masLigas(n) { const t = document.querySelector(`[data-qa="league_tab_${n}"]`); t?.click(); return !!t; },  // divisiones del país
  };

  const fechaBetsson = t => {                 // "12 Dic., 05:00" o "Hoy, 15:00"
    const m = /\b\d{1,2} [a-z]{3,4}\.?,/i.exec(t);
    return m ? fecha(m[0]) : /\bhoy\b/i.test(t) ? enDias(0) : /\bmañana\b/i.test(t) ? enDias(1) : "";
  };
  const betsson = {
    pestanas: ["Estad. partido", "Tarjetas"],
    irA(n) { hondo(document, "obg-tab-label").find(e => texto(e) === n)?.click(); },
    bloqueada: () => /just a moment|captcha|access denied/i.test(document.title),
    esPartido: () => { const p = location.pathname.split("/").filter(Boolean); return p[2] === "futbol" && p.length === 6; },
    ops: c => q(c, '[test-id="selection"]').map(s => op(lineas(s)[0], num(texto(s.querySelector('[test-id="odds"]'))))),
    poner(o, t, x, local = "", visita = "") {
      const k = cosa(t, local || "¿", visita || "¿");
      if (k) ponerLineas(o, k, x);
      t = t.toLowerCase();
      if (t === "ganador del partido" && /^empate$/i.test(x[1]?.t)) poner1x2(o, x);
      if (t === "ambos equipos anotan") ponerAmbos(o, x);
    },
    partido() {
      const cab = hondo(document, "obg-m-event-header")[0];
      if (!cab || !hondo(document, '[test-id="event-status.prematch"]').length) return;
      let [local, visita] = texto(cab).split(/\n+vs\n+/i);
      if (!visita) return;
      local = local.trim(); visita = visita.split("\n")[0].trim();
      const o = {};
      for (const g of hondo(document, "obg-m-event-market-group")) {
        const t = texto(g.querySelector('[test-id="event.market.group.header.title"]'));
        if (!cosa(t, local, visita) && !/^(ganador del partido|ambos equipos anotan)$/i.test(t)) continue;
        const x = this.ops(g);
        if (x.length) this.poner(o, t, x, local, visita);
        else abrir(g.querySelector('[test-id="accordion.item-header"]') || g.querySelector("obg-m-event-market-group-header"));
      }
      return {local, visita, url: location.origin + location.pathname, mercados: o,
              hora: hora(texto(hondo(document, "obg-event-info-football-v2")[0]))};
    },
    lista() {
      if (!location.pathname.includes("/futbol")) return [];
      return [...hondo(document, 'a[test-id="carousel.card.wrapper-link"]'), ...hondo(document, "obg-event-row-container")].map(f => {
        if (!f.querySelector('[test-id="event-status.prematch"]')) return;
        const n = q(f, '[test-id="event-info.participant-name"]').map(texto);
        if (n.length !== 2) return;
        const o = {};
        for (const m of q(f, '[test-id="event-market-row"]'))
          this.poner(o, texto(m.querySelector('[test-id="event-row.market-header.label"]')), this.ops(m));
        const a = f.tagName === "A" ? f : f.querySelector('a[test-id="event-row.link"]');
        return {local: n[0], visita: n[1], hora: hora(texto(f)), fecha: fechaBetsson(texto(f)), url: a?.href.split("?")[0], mercados: o};
      });
    },
  };

  // solo el comienzo de la página: leerla entera cuesta mucho
  const cabecera = () => {
    let n = document.querySelector('.secondary-accordion');
    for (let i = 0; n && i < 14; i++) { n = n.parentElement; const t = (n?.textContent || '').slice(0, 4000);
      const m = /\d{1,2} [A-ZÁÉÍÓÚ]{3,4}\.?\s*\|\s*\d{1,2}:\d{2}/.exec(t); if (m) return m[0]; }
    return '';
  };
  const stake = {
    pestanas: [],
    bloqueada: () => /just a moment|un momento/i.test(document.title),
    esPartido: () => /^\/sports\/soccer\/[^/]+\/[^/]+\/\d+-/.test(location.pathname),
    ops: c => q(c, '[data-testid="fixture-outcome"]').filter(b => !b.disabled).map(b => {
      const mejor = b.querySelector('[data-testid="multi-bet-boosted-odds"]'), normal = b.querySelector('[data-testid="multi-bet-original-odds"]');
      const c1 = num(texto(mejor || b.querySelector('[data-testid="fixture-odds"]')));
      return op((b.getAttribute("aria-label") || "").trim(), c1, mejor ? num(texto(normal)) : c1, mejor);
    }),
    partido() {
      const h = /\d{1,2} [A-ZÁÉÍÓÚ]{3,4}\.?\s*\|\s*(\d{1,2}:\d{2})/.exec(document.querySelector('[data-testid="fixture-outcome"]') ? (cabecera()) : '');   // "09 DIC | 15:00": aún no empieza
      if (!h) return;
      const o = {};
      let local, visita;
      for (const a of q(document, ".secondary-accordion")) {
        const t = lineas(a)[0].toLowerCase(), x = this.ops(a);
        if (t === "1x2" && x.length === 3 && /^empate$/i.test(x[1].t)) {
          local = x[0].t; visita = x[2].t;
          poner1x2(o, x);
        }
        else if (local) { const k = cosa(t, local, visita); if (k) ponerLineas(o, k, x); }
        if (t === "ambos equipos marcan") ponerAmbos(o, x);
      }
      if (!local) return;
      return {local, visita, hora: hora(h[1]), url: location.origin + location.pathname.replace(/\/markets\/.*/, ""), mercados: o};
    },
    lista() {
      if (!location.pathname.startsWith("/sports/soccer")) return [];
      for (const d of q(document, ".secondary-accordion:not(.is-open)"))      // divisiones cerradas: "Championship 12"
        if (/^[^\n]+\n+\d+$/.test(texto(d))) abrir(d.querySelector(".header"));
      return q(document, '[data-testid="fixture-preview"]').map(c => {
        const t = texto(c);
        if (!/(^|\n)1x2(\n|$)/i.test(t) || /en vivo|mitad|descanso|\d+'/i.test(t)) return;
        const x = this.ops(c);
        if (x.length !== 3 || !/^empate$/i.test(x[1].t)) return;
        const o = {};
        poner1x2(o, x);
        const a = q(c.parentElement, 'a[href*="/sports/soccer/"]').find(y => /\/\d+-[^/]+$/.test(y.pathname));
        return {local: x[0].t, visita: x[2].t, ...cuandoStake(lineas(c)[0]), url: a?.href, mercados: o};
      });
    },
  };

  return {casas: {betano, betsson, stake}, ponerAuto: v => { auto = v; }};
})();
