/* App de Surebets: Radar en vivo + Calculadora + Historial.
 * Regla del proyecto: la app NO calcula nada; manda los datos al servidor y muestra la respuesta.
 * Seguridad: todo texto dinámico se muestra con textContent, nunca innerHTML.
 */

const CLAVE_TOKEN = "surebets_token";
const CLAVE_USUARIO = "surebets_usuario";
const CLAVE_ROL = "surebets_rol";

const ETIQUETA_NIVEL = {
  verde: "Surebet",
  amarillo: "Revisar cuotas",
  rojo: "Posible error",
  potenciador: "Potenciador",
  no: "No es surebet",
};

const NOMBRES_CASA = {
  betano: "Betano",
  betsson: "Betsson",
  stake: "Stake",
  "1xbet": "1xBet",
  apuestatotal: "Apuesta Total",
  doradobet: "DoradoBet",
  olimpo: "Olimpo.bet",
};

const ESPEJOS_CASA = {
  "1xbet": "Mismas cuotas en: MelBet · BetWinner",
  doradobet: "Mismas cuotas en: JuegaEnLinea",
  betsson: "Mismas cuotas en: Betsafe · Inkabet",
};

const ETIQUETA_MERCADO = {
  "1x2": "1X2 · Ganador del partido",
  ambos: "Ambos anotan",
  goles: "Goles",
  corners: "Córners",
  tarjetas: "Tarjetas",
  remates: "Tiros totales",
  arco: "Tiros al arco",
  faltas: "Faltas",
  offsides: "Fueras de juego",
  meta: "Saques de meta",
  banda: "Saques de banda",
  goles1t: "Goles · 1.er tiempo",
  corners1t: "Córners · 1.er tiempo",
  tarjetas1t: "Tarjetas · 1.er tiempo",
};

const URL_CASA_SEGURA = /^https:\/\/(www\.)?(betano\.pe|betsson\.pe|stake\.pe|pe\.1xbet\.com|1xbet\.pe|apuestatotal\.com|doradobet\.com|olimpo\.bet)\//;

const estado = {
  token: localStorage.getItem(CLAVE_TOKEN) || "",
  usuario: localStorage.getItem(CLAVE_USUARIO) || "",
  rol: localStorage.getItem(CLAVE_ROL) || "usuario",
  tab: "fijas",
  modo: "total",
  fijoIndice: 0,
  filas: [
    { nombre: "", cuota: "" },
    { nombre: "", cuota: "" },
  ],
  // Estado del radar en vivo
  autoActivo: true,
  sonidoActivo: false,
  timerRadar: null,
  cargandoRadar: false,
  ultimaLista: null,
  casasDisponibles: ["betano", "betsson", "stake", "1xbet", "apuestatotal", "doradobet"],
  casasActivas: new Set(["betano", "betsson", "stake", "1xbet", "apuestatotal", "doradobet"]),
  ocultas: new Set(),
  vistasSonido: new Set(),
  primeraCargaRadar: true,
  ediciones: {}, // claveTarjeta -> { total, redondeo, cuotas, calculo }
};

const MINIMO_TOP = 9.5; // desde este % una fija sale en "Fijas Top"

function enRadar() {
  return estado.tab === "fijas" || estado.tab === "top";
}

const $ = (id) => document.getElementById(id);

function mostrar(el, si) {
  el.classList.toggle("oculto", !si);
}

function textoAlerta(el, msg) {
  el.textContent = msg || "";
  mostrar(el, Boolean(msg));
}

function formatoSoles(valor) {
  if (typeof valor !== "number" || !Number.isFinite(valor)) return "S/ -";
  return "S/ " + valor.toFixed(2);
}

function formatoPorcentaje(valor) {
  if (typeof valor !== "number" || !Number.isFinite(valor)) return "-";
  return (valor > 0 ? "+" : "") + valor.toFixed(2) + "%";
}

function formatoFecha(segundos) {
  if (!segundos) return "";
  return new Date(segundos * 1000).toLocaleString("es-PE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatoCuando(s) {
  const f = s.fecha || "";
  const h = s.hora || "hora por confirmar";
  if (!f) return h;
  const hoy = new Date();
  const mm = String(hoy.getMonth() + 1).padStart(2, "0");
  const dd = String(hoy.getDate()).padStart(2, "0");
  const dia = f === mm + "-" + dd ? "Hoy" : f.slice(3) + "/" + f.slice(0, 2);
  return dia + " · " + h;
}

function nombreCasa(c) {
  return NOMBRES_CASA[c] || (c ? c.charAt(0).toUpperCase() + c.slice(1) : "");
}

function clasePuntoCasa(c) {
  if (c === "betano" || c === "betsson" || c === "stake" || c === "1xbet" || c === "apuestatotal" || c === "doradobet") {
    return "punto-casa dot-" + c;
  }
  return "punto-casa dot-otra";
}

function categoriaMercado(clave) {
  const partes = String(clave || "").split(" ");
  return partes[0] === "hnd" && partes[1] ? partes[1] : partes[0];
}

function tituloMercado(clave) {
  const c = String(clave || "");
  if (c.startsWith("hnd ")) {
    const cosa = categoriaMercado(c);
    return "Hándicap · " + (ETIQUETA_MERCADO[cosa] || cosa);
  }
  const cat = categoriaMercado(c);
  const base = ETIQUETA_MERCADO[cat] || c;
  if (c.includes("2 cuentas")) return base + " · 2 cuentas";
  return base;
}

function nivelVisual(porcentaje, tienePot) {
  if (porcentaje <= 0) return "no";
  if (tienePot) return "potenciador";
  if (porcentaje > 10) return "rojo";
  if (porcentaje > 5) return "amarillo";
  return "verde";
}

function claveTarjeta(s) {
  return [s.local, s.visita, s.fecha, s.hora, s.mercado].join("|");
}

function tocarAvisoSonoro() {
  if (!estado.sonidoActivo) return;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    const ctx = new AC();
    const ahora = ctx.currentTime;
    [660, 880].forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, ahora + idx * 0.11);
      gain.gain.setValueAtTime(0.08, ahora + idx * 0.11);
      gain.gain.exponentialRampToValueAtTime(0.001, ahora + idx * 0.11 + 0.14);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(ahora + idx * 0.11);
      osc.stop(ahora + idx * 0.11 + 0.15);
    });
  } catch {
    // El navegador bloqueó audio sin interacción previa
  }
}

function guardarSesion(token, usuario, rol) {
  estado.token = token;
  estado.usuario = usuario;
  estado.rol = rol || "usuario";
  localStorage.setItem(CLAVE_TOKEN, token);
  localStorage.setItem(CLAVE_USUARIO, usuario);
  localStorage.setItem(CLAVE_ROL, estado.rol);
}

function detenerAutoRadar() {
  if (estado.timerRadar) {
    clearInterval(estado.timerRadar);
    estado.timerRadar = null;
  }
}

function programarAutoRadar() {
  detenerAutoRadar();
  if (!estado.token || !enRadar() || !estado.autoActivo) return;
  estado.timerRadar = setInterval(() => {
    if (!document.hidden && enRadar()) {
      cargarFijas(true);
    }
  }, 5000);
}

function cerrarSesionLocal(mensaje) {
  detenerAutoRadar();
  estado.token = "";
  estado.usuario = "";
  estado.rol = "usuario";
  mostrar($("apostar-fondo"), false);
  localStorage.removeItem(CLAVE_TOKEN);
  localStorage.removeItem(CLAVE_USUARIO);
  localStorage.removeItem(CLAVE_ROL);
  $("contenedor").classList.remove("vista-ancha");
  mostrar($("vista-app"), false);
  mostrar($("vista-entrar"), true);
  mostrar($("vista-configurar"), false);
  mostrar($("btn-usuarios"), false);
  mostrar($("bloque-resultado"), false);
  textoAlerta($("login-error"), mensaje || "");
  $("login-clave").value = "";
}

function abrirApp() {
  $("usuario-actual").textContent = estado.usuario;
  mostrar($("btn-usuarios"), estado.rol === "admin");
  mostrar($("vista-entrar"), false);
  mostrar($("vista-configurar"), false);
  mostrar($("vista-app"), true);
  dibujarChipsCasas();
  cambiarTab("fijas");
}

async function pedirApi(ruta, metodo, cuerpo) {
  const headers = {};
  if (cuerpo !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (estado.token && ruta !== "/api/entrar") {
    headers["Authorization"] = "Bearer " + estado.token;
  }

  let res;
  try {
    res = await fetch(ruta, {
      method: metodo,
      headers,
      body: cuerpo !== undefined ? JSON.stringify(cuerpo) : undefined,
    });
  } catch {
    throw new Error("No se pudo conectar con el servidor. Revisa si la PC está encendida.");
  }

  let datos = {};
  try {
    datos = await res.json();
  } catch {
    datos = {};
  }

  if (res.status === 401 && ruta !== "/api/entrar") {
    cerrarSesionLocal(datos.error || "Vuelve a entrar con tu usuario.");
    return null;
  }

  if (!res.ok) {
    throw new Error(datos.error || "Ocurrió un error en el servidor.");
  }

  return datos;
}

/* ==================== RADAR: FIJAS EN VIVO ==================== */

function dibujarChipsCasas() {
  const cont = $("filtro-casas-chips");
  cont.textContent = "";
  estado.casasDisponibles.forEach((casa) => {
    const btn = document.createElement("button");
    btn.type = "button";
    const activa = estado.casasActivas.has(casa);
    btn.className = "chip" + (activa ? " chip-activo" : "");
    btn.setAttribute("aria-pressed", String(activa));
    btn.textContent = nombreCasa(casa);
    btn.addEventListener("click", () => {
      if (estado.casasActivas.has(casa)) {
        if (estado.casasActivas.size > 1) {
          estado.casasActivas.delete(casa);
        }
      } else {
        estado.casasActivas.add(casa);
      }
      dibujarChipsCasas();
      renderizarListaFijas();
    });
    cont.appendChild(btn);
  });
}

function actualizarBotonOcultas() {
  const btn = $("btn-ver-ocultas");
  const n = estado.ocultas.size;
  btn.textContent = "Ver ocultas (" + n + ")";
  mostrar(btn, n > 0);
}

function renderizarEstadoRadar(datos) {
  const fase = datos.mirando || "En espera";
  $("radar-fase").textContent = fase;
  const hora = datos.actualizado ? new Date(datos.actualizado * 1000).toLocaleTimeString("es-PE") : "";
  $("radar-meta").textContent = "Ligas revisadas: " + (datos.ligas || "-") + (hora ? " · Actualizado " + hora : "");
  $("radar-punto").classList.toggle("pausado", !estado.autoActivo);

  const contCasas = $("radar-casas");
  contCasas.textContent = "";
  const est = datos.estado || {};
  const avisos = datos.avisos || {};
  const listaCasas = Array.isArray(datos.casas) && datos.casas.length ? datos.casas : Object.keys(est);

  let cambioCasas = false;
  listaCasas.forEach((c) => {
    if (!estado.casasDisponibles.includes(c)) {
      estado.casasDisponibles.push(c);
      estado.casasActivas.add(c);
      cambioCasas = true;
    }
    const pill = document.createElement("span");
    pill.className = "pill-casa" + (avisos[c] ? " con-aviso" : "");

    const dot = document.createElement("span");
    dot.className = clasePuntoCasa(c);

    const nom = document.createElement("strong");
    nom.textContent = nombreCasa(c);

    const num = document.createElement("span");
    num.className = "pill-casa-num";
    num.textContent = String(est[c] || 0);

    pill.appendChild(dot);
    pill.appendChild(nom);
    pill.appendChild(num);
    contCasas.appendChild(pill);
  });

  if (cambioCasas) {
    dibujarChipsCasas();
  }

  const contAvisos = $("radar-avisos");
  contAvisos.textContent = "";
  const lineasAviso = Object.entries(avisos).filter(([, msg]) => Boolean(msg));
  lineasAviso.forEach(([casa, msg]) => {
    const linea = document.createElement("div");
    linea.textContent = nombreCasa(casa) + ": " + msg;
    contAvisos.appendChild(linea);
  });
  mostrar(contAvisos, lineasAviso.length > 0);
}

function filtrarSurebets(lista) {
  const filtroMkt = $("filtro-mercado").value;
  const texto = $("filtro-texto").value.trim().toLowerCase();

  return (lista || []).filter((s) => {
    const key = claveTarjeta(s);
    if (estado.ocultas.has(key)) return false;
    if (estado.tab === "top" && !(s.porcentaje >= MINIMO_TOP)) return false;

    const tienePot = (s.patas || []).some((p) => p.potenciador);
    if (filtroMkt === "potenciador") {
      if (!tienePot) return false;
    } else if (filtroMkt === "hnd") {
      if (!String(s.mercado || "").startsWith("hnd ")) return false;
    } else if (filtroMkt === "1t") {
      if (!/^(goles1t|corners1t|tarjetas1t)\b/.test(String(s.mercado || ""))) return false;
    } else if (filtroMkt !== "todos") {
      const cat = categoriaMercado(s.mercado);
      if (cat !== filtroMkt && cat !== filtroMkt + "1t") return false;
    }

    // Todas las patas deben pertenecer a casas activas
    if (!(s.patas || []).every((p) => p.empate || estado.casasActivas.has(p.casa))) {
      return false;
    }

    if (texto) {
      const buscable = (s.local + " " + s.visita + " " + s.mercado).toLowerCase();
      if (!buscable.includes(texto)) return false;
    }
    return true;
  });
}

function abrirEnCalculadora(s, ed) {
  const patas = s.patas || [];
  estado.filas = patas.map((p, idx) => ({
    nombre: p.resultado + " (" + nombreCasa(p.casa) + ")",
    cuota: String(ed && ed.cuotas[idx] !== undefined ? ed.cuotas[idx] : p.cuota),
  }));
  estado.fijoIndice = 0;
  cambiarModo("total");
  $("input-total").value = String(ed && ed.total ? ed.total : (s.total || 100));
  $("select-redondeo").value = String(ed && ed.redondeo !== undefined ? ed.redondeo : "0.1");
  $("check-potenciador").checked = patas.some((p) => p.potenciador);
  cambiarTab("calculadora");
  ejecutarCalculo(false);
}

function construirTarjetaFija(s) {
  const key = claveTarjeta(s);
  const patas = s.patas || [];
  const tienePot = patas.some((p) => p.potenciador);

  if (!estado.ediciones[key]) {
    estado.ediciones[key] = {
      total: String(s.total || Number($("filtro-plata").value) || 100),
      redondeo: "0",
      cuotas: patas.map((p) => String(p.cuota)),
      calculo: null,
    };
  }
  const ed = estado.ediciones[key];
  if (ed.cuotas.length !== patas.length) {
    ed.cuotas = patas.map((p) => String(p.cuota));
    ed.calculo = null;
  }

  const card = document.createElement("article");
  card.className = "fija-card" + (tienePot ? " con-potenciador" : "");

  // --- Encabezado ---
  const head = document.createElement("div");
  head.className = "fija-head";

  const headIzq = document.createElement("div");

  const eyebrow = document.createElement("div");
  eyebrow.className = "fija-eyebrow";

  const sportSpan = document.createElement("span");
  sportSpan.textContent = "Fútbol › " + tituloMercado(s.mercado);
  eyebrow.appendChild(sportSpan);

  if (tienePot) {
    const potTag = document.createElement("span");
    potTag.className = "tag-pot";
    potTag.textContent = "Potenciador";
    eyebrow.appendChild(potTag);
  }

  const titulo = document.createElement("h3");
  titulo.className = "fija-titulo";
  titulo.textContent = s.local + " vs " + s.visita;

  const submeta = document.createElement("div");
  submeta.className = "fija-submeta";

  const cuando = document.createElement("span");
  cuando.textContent = formatoCuando(s);

  const frescura = document.createElement("span");
  const seg = Number(s.segundos || 0);
  frescura.className = "fija-frescura" + (seg > 60 ? " vieja" : "");
  frescura.textContent = seg < 90 ? "vista hace " + seg + " s" : "vista hace " + Math.floor(seg / 60) + " min";

  submeta.appendChild(cuando);
  submeta.appendChild(frescura);

  headIzq.appendChild(eyebrow);
  headIzq.appendChild(titulo);
  headIzq.appendChild(submeta);

  const acciones = document.createElement("div");
  acciones.className = "fija-acciones";

  const btnReset = document.createElement("button");
  btnReset.type = "button";
  btnReset.className = "btn-accion";
  btnReset.textContent = "Actualizar";
  btnReset.addEventListener("click", () => {
    delete estado.ediciones[key];
    cargarFijas(false);
  });

  const btnCalc = document.createElement("button");
  btnCalc.type = "button";
  btnCalc.className = "btn-accion btn-accion-verde";
  btnCalc.textContent = "Calculadora";
  btnCalc.addEventListener("click", () => abrirEnCalculadora(s, ed));

  const btnOcultar = document.createElement("button");
  btnOcultar.type = "button";
  btnOcultar.className = "btn-accion";
  btnOcultar.textContent = "Ocultar";
  btnOcultar.addEventListener("click", () => {
    estado.ocultas.add(key);
    actualizarBotonOcultas();
    renderizarListaFijas();
  });

  acciones.appendChild(btnReset);
  acciones.appendChild(btnCalc);
  acciones.appendChild(btnOcultar);

  head.appendChild(headIzq);
  head.appendChild(acciones);
  card.appendChild(head);

  // --- Barra de métricas (ARB %, Beneficio, Tamaño de apuesta, Redondeo) ---
  const metricas = document.createElement("div");
  metricas.className = "fija-metricas";

  const colArb = document.createElement("div");
  colArb.className = "metrica-col";
  const lblArb = document.createElement("span");
  lblArb.className = "metrica-lbl";
  lblArb.textContent = "ARB (%)";
  const valArb = document.createElement("strong");
  colArb.appendChild(lblArb);
  colArb.appendChild(valArb);

  const colBen = document.createElement("div");
  colBen.className = "metrica-col";
  const lblBen = document.createElement("span");
  lblBen.className = "metrica-lbl";
  lblBen.textContent = "Beneficio garantizado";
  const valBen = document.createElement("strong");
  colBen.appendChild(lblBen);
  colBen.appendChild(valBen);

  const colTam = document.createElement("div");
  colTam.className = "metrica-col";
  const lblTam = document.createElement("span");
  lblTam.className = "metrica-lbl";
  lblTam.textContent = "Tamaño de la apuesta";
  const wrapTam = document.createElement("div");
  wrapTam.className = "input-sufijo";
  const inputTam = document.createElement("input");
  inputTam.type = "text";
  inputTam.inputMode = "decimal";
  inputTam.value = ed.total;
  inputTam.setAttribute("aria-label", "Tamaño de la apuesta en soles");
  const sufTam = document.createElement("span");
  sufTam.textContent = "S/";
  wrapTam.appendChild(inputTam);
  wrapTam.appendChild(sufTam);
  colTam.appendChild(lblTam);
  colTam.appendChild(wrapTam);

  const colRed = document.createElement("div");
  colRed.className = "metrica-col";
  const lblRed = document.createElement("span");
  lblRed.className = "metrica-lbl";
  lblRed.textContent = "Redondear apuestas";
  const selRed = document.createElement("select");
  selRed.setAttribute("aria-label", "Redondeo de apuestas");
  [
    ["0", "No"],
    ["0.1", "S/ 0.10"],
    ["0.5", "S/ 0.50"],
    ["1", "S/ 1"],
    ["5", "S/ 5"],
    ["10", "S/ 10"],
  ].forEach(([val, txt]) => {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = txt;
    if (ed.redondeo === val) opt.selected = true;
    selRed.appendChild(opt);
  });
  colRed.appendChild(lblRed);
  colRed.appendChild(selRed);

  metricas.appendChild(colArb);
  metricas.appendChild(colBen);
  metricas.appendChild(colTam);
  metricas.appendChild(colRed);
  card.appendChild(metricas);

  // --- Grilla de Lados ---
  const grilla = document.createElement("div");
  grilla.className = "grilla-lados" + (patas.length >= 3 ? " tres-lados" : "");

  const refsLados = [];
  let timerCalc = null;

  function aplicarValoresVisuales() {
    const c = ed.calculo;
    const pct = c ? c.porcentaje_real : s.porcentaje;
    const ganMin = c ? c.ganancia_minima : s.ganancia;
    const nivel = c && ETIQUETA_NIVEL[c.nivel] ? c.nivel : nivelVisual(pct, tienePot);

    valArb.className = "metrica-val nivel-" + nivel;
    valArb.textContent = formatoPorcentaje(pct);

    valBen.className = "metrica-val " + (ganMin > 0 ? "nivel-verde" : "nivel-no");
    valBen.textContent = formatoSoles(ganMin);

    refsLados.forEach((ref, idx) => {
      const fila = c && c.resultados && c.resultados[idx] ? c.resultados[idx] : null;
      const apostar = fila ? fila.apostar : patas[idx].apostar;
      const ganancia = fila ? fila.ganancia : s.ganancia;
      ref.apuestaBox.textContent = formatoSoles(apostar);
      ref.apuestaBox.dataset.monto = typeof apostar === "number" ? apostar.toFixed(2) : "";
      ref.gananciaBox.textContent = formatoSoles(ganancia);
      ref.gananciaBox.className = "mini-box " + (ganancia > 0 ? "ganancia-pos" : "ganancia-neg");
    });
  }

  async function recalcularEnServidor(guardarEnHistorial, botonReg) {
    const pedido = {
      cuotas: ed.cuotas.map((x) => String(x).trim()),
      nombres: patas.map((p) => (p.resultado + " (" + nombreCasa(p.casa) + ")").slice(0, 40)),
      modo: "total",
      total: String(ed.total).trim(),
      redondeo: Number(ed.redondeo),
      personas: 1,
      potenciador: tienePot,
      guardar: Boolean(guardarEnHistorial),
    };
    if (s.empate) pedido.empate = s.empate; // si empatan, hay casas que devuelven: lo calcula el servidor
    try {
      const r = await pedirApi("/api/calcular", "POST", pedido);
      if (!r) return;
      ed.calculo = r;
      aplicarValoresVisuales();
      if (guardarEnHistorial && botonReg) {
        botonReg.textContent = "Registrada";
        botonReg.classList.add("guardado");
        setTimeout(() => {
          botonReg.textContent = "+ Registrar";
          botonReg.classList.remove("guardado");
        }, 2200);
      }
    } catch {
      // Si el usuario está a mitad de escribir un número inválido, esperamos a que termine
    }
  }

  function programarRecalculo() {
    clearTimeout(timerCalc);
    timerCalc = setTimeout(() => recalcularEnServidor(false, null), 260);
  }

  inputTam.addEventListener("input", () => {
    ed.total = inputTam.value;
    programarRecalculo();
  });

  selRed.addEventListener("change", () => {
    ed.redondeo = selRed.value;
    recalcularEnServidor(false, null);
  });

  patas.forEach((p, idx) => {
    const lado = document.createElement("div");
    lado.className = "lado-box";

    const top = document.createElement("div");
    top.className = "lado-top";
    const num = document.createElement("span");
    num.className = "lado-num";
    num.textContent = "Lado " + (idx + 1);
    const mon = document.createElement("span");
    mon.className = "lado-moneda";
    mon.textContent = "PEN";
    top.appendChild(num);
    top.appendChild(mon);

    const mktFila = document.createElement("div");
    mktFila.className = "lado-mercado-fila";

    const mktInfo = document.createElement("div");
    const mktCat = document.createElement("div");
    mktCat.className = "lado-mercado-cat";
    mktCat.textContent = tituloMercado(s.mercado);
    const selTxt = document.createElement("div");
    selTxt.className = "lado-seleccion";
    selTxt.textContent = p.resultado;
    mktInfo.appendChild(mktCat);
    mktInfo.appendChild(selTxt);

    const btnReg = document.createElement("button");
    btnReg.type = "button";
    btnReg.className = "btn-registrar";
    btnReg.textContent = "+ Registrar";
    btnReg.addEventListener("click", () => recalcularEnServidor(true, btnReg));

    mktFila.appendChild(mktInfo);
    mktFila.appendChild(btnReg);

    // 3 campos: CUOTA | APUESTA | GANANCIA
    const campos = document.createElement("div");
    campos.className = "lado-campos";

    const cCuota = document.createElement("div");
    cCuota.className = "mini-campo";
    const lCuota = document.createElement("span");
    lCuota.className = "mini-lbl";
    lCuota.textContent = "Cuota";
    const inCuota = document.createElement("input");
    inCuota.type = "text";
    inCuota.inputMode = "decimal";
    inCuota.value = ed.cuotas[idx];
    inCuota.setAttribute("aria-label", "Cuota lado " + (idx + 1));
    inCuota.addEventListener("input", () => {
      ed.cuotas[idx] = inCuota.value;
      programarRecalculo();
    });
    cCuota.appendChild(lCuota);
    cCuota.appendChild(inCuota);
    if (p.cuota_minima) {
      const hint = document.createElement("span");
      hint.className = "cuota-min-hint";
      hint.textContent = "sirve hasta " + Number(p.cuota_minima).toFixed(2);
      cCuota.appendChild(hint);
    }

    const cApuesta = document.createElement("div");
    cApuesta.className = "mini-campo";
    const lApuesta = document.createElement("span");
    lApuesta.className = "mini-lbl";
    lApuesta.textContent = "Apuesta";
    const boxApuesta = document.createElement("div");
    boxApuesta.className = "mini-box copiable";
    boxApuesta.title = "Clic para copiar monto";
    boxApuesta.addEventListener("click", () => {
      const m = boxApuesta.dataset.monto;
      if (m && navigator.clipboard) {
        navigator.clipboard.writeText(m).then(() => {
          const prev = boxApuesta.textContent;
          boxApuesta.textContent = "Copiado";
          setTimeout(() => {
            boxApuesta.textContent = prev;
          }, 900);
        }).catch(() => {});
      }
    });
    cApuesta.appendChild(lApuesta);
    cApuesta.appendChild(boxApuesta);

    const cGanancia = document.createElement("div");
    cGanancia.className = "mini-campo";
    const lGanancia = document.createElement("span");
    lGanancia.className = "mini-lbl";
    lGanancia.textContent = "Ganancia";
    const boxGanancia = document.createElement("div");
    boxGanancia.className = "mini-box";
    cGanancia.appendChild(lGanancia);
    cGanancia.appendChild(boxGanancia);

    campos.appendChild(cCuota);
    campos.appendChild(cApuesta);
    campos.appendChild(cGanancia);

    // Barra de casa
    const hayDudas = Array.isArray(s.dudas) && s.dudas.length > 0;
    const casaFila = document.createElement("div");
    casaFila.className = "casa-fila" + (hayDudas ? " con-atencion" : "");

    const casaInfo = document.createElement("div");
    casaInfo.className = "casa-info";

    const dot = document.createElement("span");
    dot.className = clasePuntoCasa(p.casa);

    const nomC = document.createElement("span");
    nomC.className = "casa-nombre";
    nomC.textContent = nombreCasa(p.casa);

    casaInfo.appendChild(dot);
    casaInfo.appendChild(nomC);

    if (p.potenciador || p.cuenta) {
      const bPot = document.createElement("span");
      bPot.className = "tag-pot";
      bPot.textContent = p.cuenta ? "Cuenta " + p.cuenta : "Boost";
      casaInfo.appendChild(bPot);
    }

    if (hayDudas) {
      const bAt = document.createElement("span");
      bAt.className = "tag-atencion";
      bAt.textContent = "Atención";
      casaInfo.appendChild(bAt);
    }

    casaFila.appendChild(casaInfo);

    if (typeof p.url === "string" && URL_CASA_SEGURA.test(p.url)) {
      const link = document.createElement("a");
      link.className = "link-abrir";
      link.href = p.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "Abrir ↗";
      casaFila.appendChild(link);
    }

    lado.appendChild(top);
    lado.appendChild(mktFila);
    lado.appendChild(campos);
    lado.appendChild(casaFila);

    if (ESPEJOS_CASA[p.casa]) {
      const esp = document.createElement("div");
      esp.className = "espejos-nota";
      esp.textContent = ESPEJOS_CASA[p.casa];
      lado.appendChild(esp);
    }

    if (Array.isArray(p.otras) && p.otras.length > 0) {
      const alt = document.createElement("div");
      alt.className = "espejos-nota";
      const partes = p.otras.slice(0, 3).map((o) => nombreCasa(o.casa) + " " + Number(o.cuota || 0).toFixed(2));
      alt.textContent = "También: " + partes.join(" · ");
      lado.appendChild(alt);
    }

    refsLados.push({ apuestaBox: boxApuesta, gananciaBox: boxGanancia });
    grilla.appendChild(lado);
  });

  card.appendChild(grilla);
  aplicarValoresVisuales();

  const btnApostar = document.createElement("button");
  btnApostar.type = "button";
  btnApostar.className = "btn btn-primario btn-bloque btn-apostar";
  btnApostar.textContent = "Apostar";
  btnApostar.addEventListener("click", () => empezarApuesta(s, ed));
  card.appendChild(btnApostar);

  // --- Dudas / Avisos del servidor ---
  if (Array.isArray(s.dudas) && s.dudas.length > 0) {
    const dudasBox = document.createElement("div");
    dudasBox.className = "fija-dudas";
    s.dudas.forEach((d) => {
      const item = document.createElement("div");
      const txt = String(d || "");
      const esTope = txt.toUpperCase().startsWith("TOPE") || txt.toLowerCase().includes("potenciador");
      item.className = "duda-item" + (esTope ? " duda-tope" : "");
      item.textContent = txt.charAt(0).toUpperCase() + txt.slice(1);
      dudasBox.appendChild(item);
    });
    card.appendChild(dudasBox);
  }

  return card;
}

function usuarioEditandoTarjeta() {
  const act = document.activeElement;
  if (!act) return false;
  const lista = $("lista-fijas");
  return lista.contains(act) && (act.tagName === "INPUT" || act.tagName === "SELECT");
}

function renderizarListaFijas() {
  if (!estado.ultimaLista) return;
  const todas = estado.ultimaLista.surebets || [];
  const filtradas = filtrarSurebets(todas);

  const badge = $("badge-fijas");
  const positivas = todas.filter((s) => s.porcentaje > 0).length;
  badge.textContent = String(positivas);
  mostrar(badge, positivas > 0);
  const tops = todas.filter((s) => s.porcentaje >= MINIMO_TOP).length;
  $("badge-top").textContent = String(tops);
  mostrar($("badge-top"), tops > 0);

  if (usuarioEditandoTarjeta()) {
    return; // No interrumpir mientras el usuario escribe cuotas o montos
  }

  const cont = $("lista-fijas");
  cont.textContent = "";
  $("fijas-vacio").textContent = estado.tab === "top"
    ? "Ahora mismo no hay fijas de 9.5 % o más."
    : "No hay fijas que coincidan con tus filtros ahora mismo.";
  mostrar($("fijas-vacio"), filtradas.length === 0);

  filtradas.slice(0, 60).forEach((s) => {
    cont.appendChild(construirTarjetaFija(s));
  });
}

async function cargarFijas(silencioso) {
  if (estado.cargandoRadar || !estado.token) return;
  estado.cargandoRadar = true;
  if (!silencioso) {
    textoAlerta($("fijas-error"), "");
  }

  const minimo = encodeURIComponent($("filtro-minimo").value || "0");
  const plataVal = Number(String($("filtro-plata").value || "100").replace(",", "."));
  const plata = Number.isFinite(plataVal) && plataVal >= 1 ? plataVal : 100;

  try {
    const datos = await pedirApi("/api/lista?minimo=" + minimo + "&plata=" + encodeURIComponent(String(plata)), "GET");
    if (!datos) return;

    // Detectar nuevas fijas >= 1% para alerta sonora
    const nuevas = (datos.surebets || []).filter((s) => s.porcentaje >= 1);
    let hayNueva = false;
    nuevas.forEach((s) => {
      const k = claveTarjeta(s);
      if (!estado.vistasSonido.has(k)) {
        estado.vistasSonido.add(k);
        if (!estado.primeraCargaRadar) hayNueva = true;
      }
    });
    estado.primeraCargaRadar = false;
    if (hayNueva) {
      tocarAvisoSonoro();
    }

    estado.ultimaLista = datos;
    textoAlerta($("fijas-error"), "");
    renderizarEstadoRadar(datos);
    renderizarListaFijas();
  } catch (err) {
    textoAlerta($("fijas-error"), err.message);
  } finally {
    estado.cargandoRadar = false;
  }
}

/* ==================== CALCULADORA MANUAL ==================== */

function dibujarFilasCuotas() {
  const cont = $("lista-cuotas");
  cont.textContent = "";
  const esFijo = estado.modo === "fijo";
  if (estado.fijoIndice >= estado.filas.length) {
    estado.fijoIndice = 0;
  }

  estado.filas.forEach((fila, i) => {
    const row = document.createElement("div");
    row.className = "fila-cuota" + (esFijo ? " con-fijo" : "");

    if (esFijo) {
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "resultado-fijo";
      radio.className = "radio-fijo";
      radio.checked = i === estado.fijoIndice;
      radio.setAttribute("aria-label", "Monto fijo en resultado " + (i + 1));
      radio.addEventListener("change", () => {
        estado.fijoIndice = i;
      });
      row.appendChild(radio);
    }

    const inputNombre = document.createElement("input");
    inputNombre.type = "text";
    inputNombre.maxLength = 60;
    inputNombre.placeholder = "Resultado " + (i + 1);
    inputNombre.value = fila.nombre;
    inputNombre.setAttribute("aria-label", "Nombre del resultado " + (i + 1));
    inputNombre.addEventListener("input", () => {
      estado.filas[i].nombre = inputNombre.value;
    });

    const inputCuota = document.createElement("input");
    inputCuota.type = "text";
    inputCuota.inputMode = "decimal";
    inputCuota.placeholder = "Cuota";
    inputCuota.value = fila.cuota;
    inputCuota.setAttribute("aria-label", "Cuota del resultado " + (i + 1));
    inputCuota.addEventListener("input", () => {
      estado.filas[i].cuota = inputCuota.value;
    });

    const btnQuitar = document.createElement("button");
    btnQuitar.type = "button";
    btnQuitar.className = "btn-quitar";
    btnQuitar.textContent = "×";
    btnQuitar.disabled = estado.filas.length <= 2;
    btnQuitar.setAttribute("aria-label", "Quitar resultado " + (i + 1));
    btnQuitar.addEventListener("click", () => {
      if (estado.filas.length <= 2) return;
      estado.filas.splice(i, 1);
      if (estado.fijoIndice >= estado.filas.length) estado.fijoIndice = 0;
      dibujarFilasCuotas();
    });

    row.appendChild(inputNombre);
    row.appendChild(inputCuota);
    row.appendChild(btnQuitar);
    cont.appendChild(row);
  });

  $("btn-agregar-cuota").disabled = estado.filas.length >= 6;
}

function ajustarCantidadFilas(cantidad) {
  while (estado.filas.length < cantidad) {
    estado.filas.push({ nombre: "", cuota: "" });
  }
  while (estado.filas.length > cantidad) {
    estado.filas.pop();
  }
  if (estado.fijoIndice >= estado.filas.length) {
    estado.fijoIndice = 0;
  }
  dibujarFilasCuotas();
}

function cambiarModo(modo) {
  estado.modo = modo;
  $("modo-total").classList.toggle("activo", modo === "total");
  $("modo-fijo").classList.toggle("activo", modo === "fijo");
  mostrar($("bloque-total"), modo === "total");
  mostrar($("bloque-fijo"), modo === "fijo");
  mostrar($("ayuda-fijo"), modo === "fijo");
  dibujarFilasCuotas();
}

function mostrarResultado(r) {
  const nivel = ETIQUETA_NIVEL[r.nivel] ? r.nivel : "no";
  const banner = $("res-banner");
  banner.className = "res-banner nivel-" + nivel;

  $("res-insignia").textContent = ETIQUETA_NIVEL[nivel];
  $("res-porcentaje").textContent = formatoPorcentaje(r.porcentaje_real);
  $("res-mensaje").textContent = r.mensaje || "";

  if (typeof r.porcentaje === "number" && r.porcentaje !== r.porcentaje_real) {
    $("res-pct-teorico").textContent = "Sin redondeo: " + formatoPorcentaje(r.porcentaje);
  } else {
    $("res-pct-teorico").textContent = "";
  }

  $("res-total").textContent = formatoSoles(r.total);
  $("res-gan-min").textContent = formatoSoles(r.ganancia_minima);
  $("res-gan-max").textContent = formatoSoles(r.ganancia_maxima);

  const contFilas = $("res-filas");
  contFilas.textContent = "";
  (r.resultados || []).forEach((f) => {
    const card = document.createElement("div");
    card.className = "fila-resultado";

    const top = document.createElement("div");
    top.className = "fila-resultado-top";

    const nombre = document.createElement("span");
    nombre.className = "res-nombre";
    nombre.textContent = f.nombre;

    const apostar = document.createElement("span");
    apostar.className = "res-apostar";
    apostar.textContent = formatoSoles(f.apostar);

    top.appendChild(nombre);
    top.appendChild(apostar);

    const sub = document.createElement("div");
    sub.className = "fila-resultado-sub";

    const cuota = document.createElement("span");
    cuota.textContent = "Cuota " + f.cuota;

    const cobra = document.createElement("span");
    cobra.textContent = "Cobra " + formatoSoles(f.cobra);

    const gana = document.createElement("span");
    gana.textContent = "Gana " + formatoSoles(f.ganancia);

    sub.appendChild(cuota);
    sub.appendChild(cobra);
    sub.appendChild(gana);

    card.appendChild(top);
    card.appendChild(sub);
    contFilas.appendChild(card);
  });

  const personas = r.personas || [];
  const bloquePersonas = $("res-personas-bloque");
  const contPersonas = $("res-personas");
  contPersonas.textContent = "";

  if (personas.length > 1) {
    personas.forEach((p) => {
      const row = document.createElement("div");
      row.className = "fila-persona";

      const izq = document.createElement("strong");
      izq.textContent = "Persona " + p.persona;

      const der = document.createElement("span");
      der.textContent = "Pone " + formatoSoles(p.pone) + " · Gana mín. " + formatoSoles(p.gana_minimo);

      row.appendChild(izq);
      row.appendChild(der);
      contPersonas.appendChild(row);
    });
    mostrar(bloquePersonas, true);
  } else {
    mostrar(bloquePersonas, false);
  }

  mostrar($("bloque-resultado"), true);
}

function armarPedidoCalcular(guardar) {
  const pedido = {
    cuotas: estado.filas.map((f) => f.cuota.trim()),
    nombres: estado.filas.map((f) => f.nombre.trim()),
    modo: estado.modo,
    redondeo: Number($("select-redondeo").value),
    personas: Number($("select-personas").value),
    potenciador: $("check-potenciador").checked,
    guardar: Boolean(guardar),
  };

  if (estado.modo === "total") {
    pedido.total = $("input-total").value.trim();
  } else {
    pedido.fijo = {
      resultado: estado.fijoIndice,
      monto: $("input-fijo").value.trim(),
    };
  }

  return pedido;
}

async function ejecutarCalculo(guardar) {
  textoAlerta($("calc-error"), "");
  textoAlerta($("calc-aviso"), "");
  $("btn-calcular").disabled = true;
  $("btn-guardar").disabled = true;

  try {
    const r = await pedirApi("/api/calcular", "POST", armarPedidoCalcular(guardar));
    if (!r) return;
    mostrarResultado(r);
    if (guardar) {
      textoAlerta($("calc-aviso"), "Cálculo guardado en el historial.");
    }
  } catch (err) {
    textoAlerta($("calc-error"), err.message);
  } finally {
    $("btn-calcular").disabled = false;
    $("btn-guardar").disabled = false;
  }
}

/* ==================== HISTORIAL ==================== */

async function cargarHistorial() {
  textoAlerta($("historial-error"), "");
  mostrar($("historial-vacio"), false);
  const lista = $("lista-historial");
  lista.textContent = "";

  try {
    const datos = await pedirApi("/api/historial", "GET");
    if (!datos) return;
    const items = datos.historial || [];

    if (!items.length) {
      mostrar($("historial-vacio"), true);
      return;
    }

    items.forEach((item) => {
      const r = item.resultado || {};
      const nivel = ETIQUETA_NIVEL[r.nivel] ? r.nivel : "no";

      const card = document.createElement("article");
      card.className = "item-historial";

      const top = document.createElement("div");
      top.className = "item-historial-top";

      const fecha = document.createElement("span");
      fecha.className = "hist-fecha";
      fecha.textContent = formatoFecha(item.fecha);

      const badge = document.createElement("span");
      badge.className = "hist-badge nivel-" + nivel;
      badge.textContent = formatoPorcentaje(r.porcentaje_real) + " · " + ETIQUETA_NIVEL[nivel];

      top.appendChild(fecha);
      top.appendChild(badge);

      const resumen = document.createElement("div");
      resumen.className = "hist-resumen";
      resumen.textContent =
        "Total: " + formatoSoles(r.total) + " · Ganancia mín.: " + formatoSoles(r.ganancia_minima);

      const detalles = document.createElement("div");
      detalles.className = "hist-detalles";
      (r.resultados || []).forEach((f) => {
        const linea = document.createElement("div");
        linea.textContent =
          f.nombre + " (cuota " + f.cuota + ") → apostar " + formatoSoles(f.apostar);
        detalles.appendChild(linea);
      });

      const pie = document.createElement("div");
      pie.className = "hist-pie";

      const btnCargar = document.createElement("button");
      btnCargar.type = "button";
      btnCargar.className = "btn btn-suave btn-chico";
      btnCargar.textContent = "Usar cuotas";
      btnCargar.addEventListener("click", () => {
        const filas = (r.resultados || []).map((f) => ({
          nombre: String(f.nombre || ""),
          cuota: String(f.cuota || ""),
        }));
        if (filas.length >= 2) {
          estado.filas = filas;
          estado.fijoIndice = 0;
          dibujarFilasCuotas();
          mostrarResultado(r);
          cambiarTab("calculadora");
        }
      });

      pie.appendChild(btnCargar);

      card.appendChild(top);
      card.appendChild(resumen);
      card.appendChild(detalles);
      card.appendChild(pie);
      lista.appendChild(card);
    });
  } catch (err) {
    textoAlerta($("historial-error"), err.message);
  }
}

/* ==================== PESTAÑAS Y EVENTOS ==================== */

function cambiarTab(tab) {
  estado.tab = tab;
  const esTop = tab === "top";
  const esFijas = tab === "fijas" || esTop; // las dos usan la misma lista
  const esBanca = tab === "banca";
  const esCalc = tab === "calculadora";
  const esHist = tab === "historial";
  const esUsuarios = tab === "usuarios";

  $("tab-fijas").classList.toggle("activa", tab === "fijas");
  $("tab-top").classList.toggle("activa", esTop);
  mostrar($("top-nota"), esTop);
  $("tab-banca").classList.toggle("activa", esBanca);
  $("tab-calculadora").classList.toggle("activa", esCalc);
  $("tab-historial").classList.toggle("activa", esHist);
  $("panel-usuarios").classList.toggle("oculto", !esUsuarios);
  $("panel-fijas").classList.toggle("oculto", esUsuarios || !esFijas);

  mostrar($("panel-banca"), esBanca);
  mostrar($("panel-calculadora"), esCalc);
  mostrar($("panel-historial"), esHist);

  $("contenedor").classList.toggle("vista-ancha", esFijas || esBanca || esUsuarios);

  if (esFijas) {
    renderizarListaFijas();
    cargarFijas(false);
    programarAutoRadar();
  } else {
    detenerAutoRadar();
    if (esBanca) {
      renderizarBanca();
    } else if (esHist) {
      cargarHistorial();
    } else if (esUsuarios) {
      cargarUsuarios();
    }
  }
}

async function cargarUsuarios() {
  textoAlerta($("usuarios-error"), "");
  try {
    const r = await pedirApi("/api/admin/usuarios", "GET");
    if (!r) return;
    const lista = $("lista-usuarios");
    lista.textContent = "";
    r.usuarios.forEach((usuario) => {
      const fila = document.createElement("div");
      fila.className = "usuario-fila";
      const info = document.createElement("div");
      info.className = "usuario-fila-info";
      const nombre = document.createElement("strong");
      nombre.textContent = usuario.usuario;
      const meta = document.createElement("span");
      meta.className = "usuario-fila-meta";
      meta.textContent = (usuario.rol === "admin" ? "Administrador" : "Usuario") + " · " + (usuario.activo ? "Activo" : "Bloqueado");
      info.append(nombre, meta);
      fila.appendChild(info);
      if (usuario.activo && usuario.rol !== "admin") {
        const bloquear = document.createElement("button");
        bloquear.type = "button";
        bloquear.className = "btn btn-bloquear btn-chico";
        bloquear.textContent = "Bloquear";
        bloquear.addEventListener("click", async () => {
          if (!window.confirm("¿Bloquear a " + usuario.usuario + "? Su sesión terminará de inmediato.")) return;
          bloquear.disabled = true;
          try {
            await pedirApi("/api/admin/usuarios/bloquear", "POST", { usuario: usuario.usuario });
            await cargarUsuarios();
          } catch (err) {
            textoAlerta($("usuarios-error"), err.message);
            bloquear.disabled = false;
          }
        });
        fila.appendChild(bloquear);
      }
      lista.appendChild(fila);
    });
  } catch (err) {
    textoAlerta($("usuarios-error"), err.message);
  }
}

$("form-configurar").addEventListener("submit", async (e) => {
  e.preventDefault();
  textoAlerta($("configurar-error"), "");
  const usuario = $("admin-usuario").value.trim();
  const clave = $("admin-clave").value;
  if (clave !== $("admin-clave-confirmar").value) {
    textoAlerta($("configurar-error"), "Las claves no coinciden.");
    return;
  }
  if (clave.length < 12) {
    textoAlerta($("configurar-error"), "La clave debe tener al menos 12 caracteres.");
    return;
  }
  $("btn-configurar").disabled = true;
  try {
    await pedirApi("/api/configurar", "POST", { usuario, clave });
    const sesion = await pedirApi("/api/entrar", "POST", { usuario, clave });
    guardarSesion(sesion.token, sesion.usuario, sesion.rol);
    abrirApp();
  } catch (err) {
    textoAlerta($("configurar-error"), err.message);
  } finally {
    $("btn-configurar").disabled = false;
  }
});

$("form-entrar").addEventListener("submit", async (e) => {
  e.preventDefault();
  textoAlerta($("login-error"), "");
  const usuario = $("login-usuario").value.trim();
  const clave = $("login-clave").value;
  if (!usuario || !clave) {
    textoAlerta($("login-error"), "Escribe tu usuario y clave.");
    return;
  }

  $("btn-entrar").disabled = true;
  try {
    const r = await pedirApi("/api/entrar", "POST", { usuario, clave });
    if (r && r.token) {
      guardarSesion(r.token, r.usuario, r.rol);
      abrirApp();
      retomarApuesta();
    }
  } catch (err) {
    textoAlerta($("login-error"), err.message);
  } finally {
    $("btn-entrar").disabled = false;
  }
});

$("btn-salir").addEventListener("click", async () => {
  try {
    await pedirApi("/api/salir", "POST", {});
  } catch {
    // Igual cerramos sesión local
  }
  cerrarSesionLocal("");
});

$("tab-fijas").addEventListener("click", () => cambiarTab("fijas"));
$("tab-top").addEventListener("click", () => cambiarTab("top"));
$("tab-banca").addEventListener("click", () => cambiarTab("banca"));
$("tab-calculadora").addEventListener("click", () => cambiarTab("calculadora"));
$("tab-historial").addEventListener("click", () => cambiarTab("historial"));
$("btn-usuarios").addEventListener("click", () => cambiarTab("usuarios"));
$("btn-recargar-usuarios").addEventListener("click", cargarUsuarios);
$("form-crear-usuario").addEventListener("submit", async (e) => {
  e.preventDefault();
  textoAlerta($("usuarios-error"), "");
  $("usuarios-clave").textContent = "";
  mostrar($("usuarios-clave"), false);
  const input = $("nuevo-usuario");
  const boton = $("btn-crear-usuario");
  boton.disabled = true;
  try {
    const r = await pedirApi("/api/admin/usuarios", "POST", { accion: "crear", usuario: input.value.trim() });
    $("usuarios-clave").textContent = "Clave de " + r.usuario + ": " + r.clave + " — cópiala ahora; no se volverá a mostrar.";
    mostrar($("usuarios-clave"), true);
    input.value = "";
    await cargarUsuarios();
  } catch (err) {
    textoAlerta($("usuarios-error"), err.message);
  } finally {
    boton.disabled = false;
  }
});

/* ==================== MI BANCA (SALDOS + REGISTRO LOCAL) ==================== */

const CLAVE_BANCA_SALDOS = "surebets_banca_saldos_v1";
const CLAVE_BANCA_JUGADAS = "surebets_banca_jugadas_v1";
const CASAS_BANCA = ["betano", "betsson", "1xbet", "apuestatotal", "doradobet", "stake", "olimpo"];

function leerJsonLocal(clave, defecto) {
  try {
    const raw = localStorage.getItem(clave);
    return raw ? JSON.parse(raw) : defecto;
  } catch {
    return defecto;
  }
}

function renderizarBanca() {
  const saldos = leerJsonLocal(CLAVE_BANCA_SALDOS, {});
  const jugadas = leerJsonLocal(CLAVE_BANCA_JUGADAS, []);

  // 1. Saldos por casa
  const contSaldos = $("banca-saldos");
  contSaldos.textContent = "";
  let totalBanca = 0;
  for (const casa of CASAS_BANCA) {
    const val = Number(saldos[casa] || 0);
    if (Number.isFinite(val)) totalBanca += val;
    const box = document.createElement("div");
    box.className = "banca-saldo-item";
    const lbl = document.createElement("label");
    lbl.setAttribute("for", "saldo-" + casa);
    lbl.textContent = nombreCasa(casa);
    const inp = document.createElement("input");
    inp.id = "saldo-" + casa;
    inp.type = "number";
    inp.step = "0.01";
    inp.min = "0";
    inp.value = val ? String(val) : "";
    inp.placeholder = "0.00";
    inp.addEventListener("change", () => {
      const s = leerJsonLocal(CLAVE_BANCA_SALDOS, {});
      s[casa] = Math.max(0, Number(inp.value) || 0);
      localStorage.setItem(CLAVE_BANCA_SALDOS, JSON.stringify(s));
      renderizarBanca();
    });
    box.append(lbl, inp);
    contSaldos.appendChild(box);
  }
  $("banca-total-badge").textContent = "Banca total: " + formatoSoles(totalBanca);

  // 2. KPIs de ganancia (hoy, 7 días, total y por persona)
  const ahora = Date.now();
  const hoyStr = new Date().toISOString().slice(0, 10);
  const hace7d = ahora - 7 * 86400 * 1000;
  let ganHoy = 0, ganSem = 0, ganTot = 0;
  const porPersona = {};
  for (const j of jugadas) {
    const g = Number(j.ganancia || 0);
    if (!Number.isFinite(g)) continue;
    ganTot += g;
    if ((j.fechaIso || "").slice(0, 10) === hoyStr) ganHoy += g;
    if ((j.ts || 0) >= hace7d) ganSem += g;
    const per = (j.persona || "Sin nombre").trim();
    porPersona[per] = (porPersona[per] || 0) + g;
  }
  $("banca-gan-hoy").textContent = formatoSoles(ganHoy);
  $("banca-gan-sem").textContent = formatoSoles(ganSem);
  $("banca-gan-tot").textContent = formatoSoles(ganTot);
  $("banca-conteo").textContent = String(jugadas.length);

  const contPer = $("banca-por-persona");
  contPer.textContent = "";
  for (const [per, monto] of Object.entries(porPersona)) {
    const chip = document.createElement("span");
    chip.className = "banca-persona-chip";
    chip.textContent = per + ": " + formatoSoles(monto);
    contPer.appendChild(chip);
  }

  // 3. Lista de jugadas
  const contLista = $("banca-lista");
  contLista.textContent = "";
  mostrar($("banca-vacio"), jugadas.length === 0);
  jugadas.slice().reverse().forEach((j, idxRev) => {
    const idxReal = jugadas.length - 1 - idxRev;
    const fila = document.createElement("div");
    fila.className = "banca-fila";

    const info = document.createElement("div");
    info.className = "banca-fila-info";
    const tit = document.createElement("strong");
    tit.textContent = (j.partido || "Fija") + " · " + (j.persona || "");
    const meta = document.createElement("span");
    meta.className = "banca-fila-meta";
    const fTxt = j.ts ? formatoFecha(Math.floor(j.ts / 1000)) : "";
    meta.textContent = [fTxt, j.casas, "Apostado: " + formatoSoles(Number(j.apostado || 0))].filter(Boolean).join(" · ");
    info.append(tit, meta);

    const acc = document.createElement("div");
    acc.className = "banca-fila-acc";
    const gan = document.createElement("span");
    const gNum = Number(j.ganancia || 0);
    gan.className = gNum >= 0 ? "banca-gan-pos" : "banca-gan-neg";
    gan.textContent = (gNum >= 0 ? "+" : "") + formatoSoles(gNum);

    const btnDel = document.createElement("button");
    btnDel.type = "button";
    btnDel.className = "btn btn-suave btn-chico";
    btnDel.textContent = "Borrar";
    btnDel.addEventListener("click", () => {
      const arr = leerJsonLocal(CLAVE_BANCA_JUGADAS, []);
      arr.splice(idxReal, 1);
      localStorage.setItem(CLAVE_BANCA_JUGADAS, JSON.stringify(arr));
      renderizarBanca();
    });

    acc.append(gan, btnDel);
    fila.append(info, acc);
    contLista.appendChild(fila);
  });
}

$("form-banca").addEventListener("submit", (e) => {
  e.preventDefault();
  const persona = ($("banca-persona").value || estado.usuario || "Jeremy").trim();
  const partido = $("banca-partido").value.trim();
  const casas = $("banca-casas").value.trim();
  const apostado = Number($("banca-apostado").value);
  const ganancia = Number($("banca-ganancia").value);
  if (!partido || !Number.isFinite(apostado) || !Number.isFinite(ganancia)) return;
  const arr = leerJsonLocal(CLAVE_BANCA_JUGADAS, []);
  arr.push({ ts: Date.now(), fechaIso: new Date().toISOString(), persona, partido, casas, apostado, ganancia });
  localStorage.setItem(CLAVE_BANCA_JUGADAS, JSON.stringify(arr));
  $("banca-partido").value = "";
  $("banca-casas").value = "";
  $("banca-apostado").value = "";
  $("banca-ganancia").value = "";
  renderizarBanca();
});

$("btn-banca-limpiar").addEventListener("click", () => {
  localStorage.setItem(CLAVE_BANCA_JUGADAS, "[]");
  renderizarBanca();
});

// Controles radar
$("btn-refrescar-fijas").addEventListener("click", () => cargarFijas(false));

$("btn-auto").addEventListener("click", () => {
  estado.autoActivo = !estado.autoActivo;
  $("btn-auto").classList.toggle("chip-activo", estado.autoActivo);
  $("btn-auto").setAttribute("aria-pressed", String(estado.autoActivo));
  $("btn-auto").textContent = estado.autoActivo ? "Auto 5s" : "Auto: Off";
  $("radar-punto").classList.toggle("pausado", !estado.autoActivo);
  programarAutoRadar();
});

$("btn-sonido").addEventListener("click", () => {
  estado.sonidoActivo = !estado.sonidoActivo;
  $("btn-sonido").classList.toggle("chip-activo", estado.sonidoActivo);
  $("btn-sonido").setAttribute("aria-pressed", String(estado.sonidoActivo));
  $("btn-sonido").textContent = estado.sonidoActivo ? "Sonido: On" : "Sonido: Off";
  if (estado.sonidoActivo) {
    tocarAvisoSonoro();
  }
});

$("filtro-minimo").addEventListener("change", () => cargarFijas(false));
$("filtro-mercado").addEventListener("change", () => renderizarListaFijas());
$("filtro-texto").addEventListener("input", () => renderizarListaFijas());

let timerPlataBase = null;
$("filtro-plata").addEventListener("input", () => {
  clearTimeout(timerPlataBase);
  timerPlataBase = setTimeout(() => {
    estado.ediciones = {};
    cargarFijas(false);
  }, 350);
});

$("btn-ver-ocultas").addEventListener("click", () => {
  estado.ocultas.clear();
  actualizarBotonOcultas();
  renderizarListaFijas();
});

// Controles calculadora e historial
$("btn-refrescar-historial").addEventListener("click", cargarHistorial);
$("modo-total").addEventListener("click", () => cambiarModo("total"));
$("modo-fijo").addEventListener("click", () => cambiarModo("fijo"));
$("preset-2").addEventListener("click", () => ajustarCantidadFilas(2));
$("preset-3").addEventListener("click", () => ajustarCantidadFilas(3));
$("btn-agregar-cuota").addEventListener("click", () => {
  if (estado.filas.length < 6) {
    estado.filas.push({ nombre: "", cuota: "" });
    dibujarFilasCuotas();
  }
});

$("form-calcular").addEventListener("submit", (e) => {
  e.preventDefault();
  ejecutarCalculo(false);
});
$("btn-guardar").addEventListener("click", () => ejecutarCalculo(true));

/* ==================== APOSTAR PASO A PASO ====================
 * Solo abre la casa y copia el monto: la apuesta la confirma siempre la persona.
 */

const CLAVE_APOSTANDO = "surebets_apostando";
let apuesta = null; // { usuario, ts, partido, mercado, potenciador, redondeo, total, monto0, dudas, patas, paso, calculo }

function nodo(etiqueta, clase, texto) {
  const el = document.createElement(etiqueta);
  if (clase) el.className = clase;
  if (texto !== undefined) el.textContent = texto;
  if (etiqueta === "button") el.type = "button";
  return el;
}

function guardarApuesta() {
  if (apuesta) localStorage.setItem(CLAVE_APOSTANDO, JSON.stringify(apuesta));
  else localStorage.removeItem(CLAVE_APOSTANDO);
}

function cerrarApuesta() {
  apuesta = null;
  guardarApuesta();
  mostrar($("apostar-fondo"), false);
}

function mensajeApuesta(titulo, msg) {
  const caja = $("apostar-caja");
  caja.textContent = "";
  const cerrar = nodo("button", "btn btn-suave btn-bloque", "Cerrar");
  cerrar.addEventListener("click", cerrarApuesta);
  caja.append(nodo("h3", "fija-titulo", titulo), nodo("p", "apostar-msg", msg), cerrar);
  mostrar($("apostar-fondo"), true);
}

async function empezarApuesta(s, ed) {
  const titulo = s.local + " vs " + s.visita;
  mensajeApuesta(titulo, "Revisando si las cuotas siguen vivas...");
  try {
    const datos = await pedirApi("/api/lista?minimo=0", "GET");
    if (!datos) return cerrarApuesta();
    if ($("apostar-fondo").classList.contains("oculto")) return; // la cerró mientras revisaba
    const lado = (x) => (x.patas || []).map((p) => p.casa + "|" + p.resultado + "|" + (p.cuenta || "")).join("#");
    const viva = (datos.surebets || []).find((x) => claveTarjeta(x) === claveTarjeta(s) && lado(x) === lado(s) && x.porcentaje > 0);
    if (!viva) {
      mensajeApuesta(titulo, "Esta fija ya no sale con esas casas. No entres.");
      return;
    }
    const nueva = {
      usuario: estado.usuario,
      ts: Date.now(),
      partido: titulo,
      mercado: tituloMercado(viva.mercado),
      potenciador: viva.patas.some((p) => p.potenciador),
      redondeo: Number(ed.redondeo) || 0,
      total: String(ed.total).trim(),
      monto0: "",
      dudas: viva.dudas || [],
      patas: viva.patas.map((p) => ({ casa: p.casa, resultado: p.resultado, cuota: String(p.cuota), url: p.url || "", cuenta: p.cuenta || "", minima: p.cuota_minima || 0 })),
      empate: viva.empate || null,
      paso: 0,
      calculo: null,
    };
    nueva.calculo = await calcularApuesta(nueva);
    if ($("apostar-fondo").classList.contains("oculto")) return;
    if (!nueva.calculo) return cerrarApuesta();
    apuesta = nueva;
    guardarApuesta();
    dibujarApuesta();
  } catch (err) {
    mensajeApuesta(titulo, err.message);
  }
}

// Desde que la primera apuesta está hecha, su monto queda fijo y lo demás se ajusta a ella.
function calcularApuesta(a, guardar) {
  const pedido = {
    cuotas: a.patas.map((p) => p.cuota.trim()),
    nombres: a.patas.map((p) => (p.resultado + " (" + nombreCasa(p.casa) + ")").slice(0, 40)),
    modo: a.monto0 ? "fijo" : "total",
    redondeo: a.redondeo,
    personas: 1,
    potenciador: a.potenciador,
    guardar: Boolean(guardar),
  };
  if (a.empate) pedido.empate = a.empate;
  if (a.monto0) pedido.fijo = { resultado: 0, monto: a.monto0 };
  else pedido.total = a.total;
  return pedirApi("/api/calcular", "POST", pedido);
}

function dibujarApuesta() {
  const a = apuesta;
  const p = a.patas[a.paso];
  const ultimo = a.paso === a.patas.length - 1;
  const caja = $("apostar-caja");
  caja.textContent = "";

  caja.append(
    nodo("div", "apostar-paso", "Paso " + (a.paso + 1) + " de " + a.patas.length),
    nodo("h3", "fija-titulo", a.partido),
    nodo("div", "fija-submeta", a.mercado),
    nodo("div", "apostar-casa", nombreCasa(p.casa) + (p.cuenta ? " · Cuenta " + p.cuenta : "")),
    nodo("div", "apostar-elige", "Elige: " + p.resultado)
  );

  const campos = nodo("div", "grilla-2");
  const campo = (titulo, valor) => {
    const c = nodo("div", "campo");
    const l = nodo("label", "", titulo);
    const i = nodo("input");
    i.type = "text";
    i.inputMode = "decimal";
    i.value = valor;
    l.appendChild(i);
    c.appendChild(l);
    campos.appendChild(c);
    return i;
  };
  const inCuota = campo("Cuota que ves", p.cuota);
  const inMonto = campo("Monto (S/)", "");
  inMonto.readOnly = a.paso > 0; // el primero se puede bajar si la casa tiene tope
  caja.appendChild(campos);

  const gana = nodo("p", "apostar-gana");
  const error = nodo("p", "alerta alerta-error oculto");
  caja.append(gana, error);

  (a.dudas || []).forEach((d) => caja.appendChild(nodo("div", "duda-item", String(d))));

  let abrir = null;
  if (URL_CASA_SEGURA.test(p.url)) {
    abrir = nodo("a", "btn btn-primario btn-bloque apostar-abrir", "Copiar monto y abrir " + nombreCasa(p.casa));
    abrir.href = p.url;
    abrir.target = "_blank";
    abrir.rel = "noopener noreferrer";
  } else {
    abrir = nodo("button", "btn btn-primario btn-bloque", "Copiar monto (abre " + nombreCasa(p.casa) + " tú)");
  }
  abrir.addEventListener("click", () => {
    if (navigator.clipboard) navigator.clipboard.writeText(inMonto.value).catch(() => {});
  });

  const listo = nodo("button", "btn btn-secundario btn-bloque", ultimo ? "Ya entré. Terminar" : "Ya entré, sigue la otra casa");
  const cancelar = nodo("button", "btn btn-suave btn-bloque", "Cancelar");
  caja.append(abrir, listo, cancelar);

  function pintar() {
    const r = a.calculo;
    if (document.activeElement !== inMonto) inMonto.value = r.resultados[a.paso].apostar.toFixed(2);
    const bien = r.ganancia_minima > 0;
    gana.className = "apostar-gana " + (bien ? "ganancia-pos" : "ganancia-neg");
    gana.textContent = bien
      ? "Total " + formatoSoles(r.total) + " · ganas mínimo " + formatoSoles(r.ganancia_minima)
      : a.paso === 0
        ? "Con esa cuota pierdes. No entres."
        : "Con esa cuota puedes perder hasta " + formatoSoles(Math.abs(r.ganancia_minima)) + ". Ya entraste en la otra casa.";
  }

  let vez = 0;
  let timer = null;
  function recalcular() {
    clearTimeout(timer);
    listo.disabled = true; // no avanzar con montos viejos
    timer = setTimeout(async () => {
      const mia = ++vez;
      try {
        const r = await calcularApuesta(a);
        if (!r || mia !== vez || apuesta !== a) return;
        a.calculo = r;
        guardarApuesta();
        textoAlerta(error, "");
        pintar();
        listo.disabled = false;
      } catch (err) {
        if (mia === vez) textoAlerta(error, err.message);
      }
    }, 300);
  }

  inCuota.addEventListener("input", () => {
    p.cuota = inCuota.value.replace(",", ".");
    recalcular();
  });
  inMonto.addEventListener("input", () => {
    a.monto0 = inMonto.value.trim().replace(",", ".");
    recalcular();
  });

  listo.addEventListener("click", async () => {
    listo.disabled = true;
    try {
      if (a.paso === 0) a.monto0 = String(a.calculo.resultados[0].apostar);
      if (!ultimo) {
        const r = await calcularApuesta(a);
        if (!r) return;
        a.calculo = r;
        a.paso += 1;
        guardarApuesta();
        dibujarApuesta();
        return;
      }
      const r = await calcularApuesta(a, true);
      if (!r) return;
      const arr = leerJsonLocal(CLAVE_BANCA_JUGADAS, []);
      arr.push({
        ts: Date.now(),
        fechaIso: new Date().toISOString(),
        persona: estado.usuario,
        partido: a.partido,
        casas: a.patas.map((x) => nombreCasa(x.casa)).join(" + "),
        apostado: r.total,
        ganancia: r.ganancia_minima,
      });
      localStorage.setItem(CLAVE_BANCA_JUGADAS, JSON.stringify(arr));
      apuesta = null;
      guardarApuesta();
      mensajeApuesta(a.partido, "Listo, quedó anotada en Mi Banca: apostaste " + formatoSoles(r.total) + " y ganas mínimo " + formatoSoles(r.ganancia_minima) + " si todas entraron así.");
    } catch (err) {
      textoAlerta(error, err.message);
      listo.disabled = false;
    }
  });

  cancelar.addEventListener("click", () => {
    if (a.paso > 0 && !window.confirm("Ya apostaste en la otra casa. Si sales ahora te quedas a medias y puedes perder. ¿Salir?")) return;
    cerrarApuesta();
  });

  pintar();
  mostrar($("apostar-fondo"), true);
}

// El celular puede recargar la página al volver de la casa: seguir donde se quedó.
function retomarApuesta() {
  const a = leerJsonLocal(CLAVE_APOSTANDO, null);
  if (!a || a.usuario !== estado.usuario || !a.calculo || Date.now() - a.ts > 6 * 3600 * 1000) return;
  apuesta = a;
  dibujarApuesta();
}

/* ==================== INICIO ==================== */

dibujarFilasCuotas();

async function iniciar() {
  if (estado.token) {
    abrirApp();
    retomarApuesta();
    return;
  }
  mostrar($("vista-entrar"), false);
  mostrar($("vista-configurar"), false);
  try {
    const config = await pedirApi("/api/configuracion", "GET");
    mostrar($("vista-configurar"), config.configuracion_inicial);
    mostrar($("vista-entrar"), !config.configuracion_inicial);
  } catch (err) {
    mostrar($("vista-entrar"), true);
    textoAlerta($("login-error"), err.message);
  }
}

iniciar();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}
