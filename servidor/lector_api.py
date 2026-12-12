"""Lector directo por API JSON para Betano, Betsson, Stake, 1xBet/MelBet/BetWinner, Apuesta Total y DoradoBet.
Usa solo la biblioteca estándar de Python con conexiones HTTPS persistentes (keep-alive) y gzip.

Diseño de 2 carriles (rápido + completo) para máxima velocidad con bajo riesgo de bloqueo:
- Lista de ligas/partidos: se refresca cada 3 min (no cambia cada segundo).
- Carril rápido (cada ~12 s): solo los partidos calientes (con fija, cerca, Turquía o próximos),
  en paralelo con hilos suaves en las 6 casas al mismo segundo.
- Barrido completo (cada ~60 s): todos los partidos emparejados recientes de forma pausada.
- Si una casa devuelve 403/429, frena solo esa casa con espera exponencial automática."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip, http.client, json, random, re, threading, time, unicodedata
from urllib.parse import urlsplit

import buscador, recorrido

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# Cadencias diseñadas para máxima velocidad repartiendo mejor los mismos pedidos (sin disparar 403/429)
CADA_LISTAS = 180      # cada 3 min refresca listas de partidos por liga
CADA_RAPIDO = 8        # cada ~8 s refresca los partidos calientes (con fija o inminentes)
CADA_MEDIO = 35        # cada ~35 s refresca partidos cercanos (<36 h) sin gastar pedidos en los de 5-10 días
CADA_COMPLETO = 120    # cada ~2 min rota los partidos lejanos (2-10 días)
MAX_CALIENTES = 24     # tope de partidos en carril rápido
CASTIGO_MIN = 180      # espera inicial si una casa responde 403/429
CASTIGO_MAX = 900
_1XBET_CADA_RAPIDO = 30   # 1xBet más suave para evitar HTTP 429
_1XBET_CADA_OTROS = 90    # UFC/Box y Básquet en 1xBet cada >= 90 s
_1xbet_lock = threading.Lock()
_1xbet_otros_ts = {"ufc-box": 0.0, "basquet": 0.0}

_LINEA_5 = re.compile(r"^\d{1,2}\.5$")
_MAS_MENOS = re.compile(r"^(m[aá]s|menos)(?: de)?\s+(\d{1,2})[.,]5$", re.I)
_PAREN_NUM = re.compile(r"\(([+-]?\d+(?:\.\d+)?)\)")
_EXCLUIR_LIGA = re.compile(r"(femenin|women|\(f\)|\bfem\b|sub[-\s]?\d|u\d\d|juvenil|reserva|esports|cyber|virtual)", re.I)

_COSAS = {
    "goles": re.compile(r"^(total de goles|goles totales( más/menos)?|totales asiáticos|total)$"),
    "corners": re.compile(r"^(total de tiros de esquina|tiros de esquina|más/menos córners)$"),
    "tarjetas": re.compile(r"^(total de tarjetas|tarjetas totales más/menos|total tarjetas)$"),
    "remates": re.compile(r"^(total de tiros|remates totales)$"),
    "arco": re.compile(r"^(total de tiros al arco|tiros al arco)$"),
    "faltas": re.compile(r"^total de faltas( cometidas)?$"),
    "offsides": re.compile(r"^total de (offsides|fueras de juego)$"),
    "meta": re.compile(r"^total de saques de meta$"),
    "banda": re.compile(r"^total de saques de banda$"),
}

# Betano typeId -> categoría común (1 y 2850 = 1x2, 15 = ambos anotan)
BETANO_TIPOS = {
    13: "goles total", 84: "goles local", 85: "goles visita",
    34: "corners total", 39: "corners local", 40: "corners visita",
    65: "tarjetas total", 68: "tarjetas local", 69: "tarjetas visita",
    4159: "remates total", 4160: "remates local", 4161: "remates visita",
    343: "arco total", 535: "arco local", 449: "arco visita",
    4629: "faltas total", 536: "faltas local", 493: "faltas visita",
    351: "offsides total", 436: "offsides local", 437: "offsides visita",
    643: "meta total", 4165: "meta local", 4166: "meta visita",
    14: "goles1t total", 115: "goles1t local", 116: "goles1t visita",
    66: "tarjetas1t total", 4155: "tarjetas1t local", 4156: "tarjetas1t visita",
}
BETANO_HND = {
    185: "goles",
    43: "corners",
    67: "tarjetas",
    4115: "arco",
    4114: "offsides",
}

# Betsson marketTemplateId -> categoría común (10 máx por consulta en market-list/v1)
# Nota: Betsson alterna dos familias de plantillas según el partido (ej. SHOU vs SHOUM, STSOOUM vs STSOOU).
BETSSON_TEMPLATES = {
    "MW3W": "1x2", "BTTS": "ambos",
    "MTG2W": "goles total", "MTG2W25": "goles total", "HTG": "goles local", "ATG": "goles visita",
    "MTC": "corners total", "HTCOU": "corners local", "ATCOU": "corners visita",
    "COU": "tarjetas total", "HCOU": "tarjetas local", "ACOU": "tarjetas visita",
    "SHOU": "remates total", "SHHOU": "remates local", "SHAOU": "remates visita",
    "SHOUM": "remates total", "SHHOUM": "remates local", "SHAOUM": "remates visita",
    "TSTOU": "arco total", "HTSOT": "arco local", "ATSOT": "arco visita",
    "TSTOUM": "arco total", "HTSOTM": "arco local", "ATSOTM": "arco visita",
    "TNOF": "faltas total", "HTF": "faltas local", "ATF": "faltas visita",
    "TNOFM": "faltas total", "HTFM": "faltas local", "ATFM": "faltas visita",
    "STSOOUM": "offsides total", "OHOUMN": "offsides local", "OAOUMN": "offsides visita",
    "STSOOU": "offsides total", "OHOUMNM": "offsides local", "OAOUMNM": "offsides visita",
    "STSGKOUM": "meta total", "STSGKOUHM": "meta local", "STSGKOUAM": "meta visita",
    "STSGKOU": "meta total", "STSGKOUH": "meta local", "STSGKOUA": "meta visita",
    "TTIOU": "banda total", "TTIHOU": "banda local", "TTIAOU": "banda visita",
    "1HTG": "goles1t total", "1HHTGOU": "goles1t local", "1HATGOU": "goles1t visita",
    "1HTC": "corners1t total", "1HHTC": "corners1t local", "1HATC": "corners1t visita",
    "1HCOU": "tarjetas1t total", "COU1HFH": "tarjetas1t local", "COU1HFA": "tarjetas1t visita",
}
BETSSON_HND = {
    "MAHCP": "goles",
    "CHCP2W": "corners",
    "CAHCP2W": "tarjetas",
}
BETSSON_GRUPOS = (
    "MW3W,BTTS,MTG2W,MTG2W25,HTG,ATG,MTC,HTCOU,ATCOU",
    "COU,HCOU,ACOU,SHOU,SHHOU,SHAOU,TSTOU,HTSOT,ATSOT",
    "TNOF,HTF,ATF,STSOOUM,OHOUMN,OAOUMN,STSGKOUM,STSGKOUHM,STSGKOUAM",
    "SHOUM,SHHOUM,SHAOUM,TSTOUM,HTSOTM,ATSOTM,TNOFM,HTFM,ATFM",
    "STSOOU,OHOUMNM,OAOUMNM,STSGKOU,STSGKOUH,STSGKOUA,TTIOU,TTIHOU,TTIAOU",
    "1HTG,1HHTGOU,1HATGOU,1HTC,1HHTC,1HATC,1HCOU,COU1HFH,COU1HFA",
    "MAHCP,CHCP2W,CAHCP2W",
)

# Stake (Betradar UOF) extId -> categoría común
STAKE_EXT = {
    "18": "goles total", "19": "goles local", "20": "goles visita",
    "166": "corners total", "167": "corners local", "168": "corners visita",
    "139": "tarjetas total", "140": "tarjetas local", "141": "tarjetas visita",
}

_lock = threading.Lock()
_estado = {
    "activo": False,
    "fase": "iniciando",
    "ultimo_ciclo": 0.0,
    "duracion": 0.0,
    "ciclos": 0,
    "ligas": 0,
    "total_ligas": len(recorrido.LIGAS),
    "vacias": {},
    "bloqueos": {},     # casa -> (hasta_ts, espera_seg)
}


class ErrorHttp(Exception):
    def __init__(self, codigo, detalle=""):
        super().__init__(f"HTTP {codigo}" + (f": {detalle}" if detalle else ""))
        self.codigo = codigo


class _Pool:
    """Una conexión HTTPS persistente por hilo y host (sin re-hacer TLS en cada pedido)."""
    def __init__(self):
        self._tl = threading.local()

    def _conn(self, host, nuevo=False):
        conns = getattr(self._tl, "conns", None)
        if conns is None:
            conns = {}
            self._tl.conns = conns
        if nuevo and host in conns:
            try:
                conns[host].close()
            except Exception:
                pass
            del conns[host]
        if host not in conns:
            conns[host] = http.client.HTTPSConnection(host, timeout=14)
        return conns[host]

    def pedir(self, host, ruta, metodo="GET", headers=None, body=None):
        h = {"User-Agent": UA, "Accept": "application/json, */*", "Accept-Encoding": "gzip",
             "Accept-Language": "es-PE,es;q=0.9", "Connection": "keep-alive"}
        if headers:
            h.update(headers)
        ultimo_err = None
        for intento in range(2):
            conn = self._conn(host, nuevo=intento > 0)
            try:
                conn.request(metodo, ruta, body=body, headers=h)
                r = conn.getresponse()
                raw = r.read()
                ce = (r.getheader("Content-Encoding") or "").lower()
                if ce == "gzip" and raw:
                    raw = gzip.decompress(raw)
                return r.status, raw
            except (http.client.HTTPException, OSError) as e:
                ultimo_err = e
        raise ultimo_err

    def json(self, host, ruta, metodo="GET", headers=None, body=None):
        st, raw = self.pedir(host, ruta, metodo=metodo, headers=headers, body=body)
        if st in (403, 429):
            raise ErrorHttp(st, "límite o bloqueo temporal")
        if st != 200:
            raise ErrorHttp(st)
        return json.loads(raw.decode("utf-8"))


_pool = _Pool()


# ---------------- Utilidades de fecha, hora y normalización de mercados ----------------

def _fecha_hora(ts):
    """Convierte epoch UTC a (fecha 'MM-DD', hora 'HH:MM') en hora local de la PC."""
    if not ts:
        return "", ""
    t = time.localtime(ts)
    return f"{t.tm_mon:02d}-{t.tm_mday:02d}", f"{t.tm_hour:02d}:{t.tm_min:02d}"


def _ts_iso(s):
    if not s:
        return 0.0
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _ts_rfc(s):
    if not s:
        return 0.0
    try:
        dt = parsedate_to_datetime(str(s))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (TypeError, ValueError):
        return 0.0


def _cosa(titulo, local, visita):
    t = (titulo or "").lower().strip()
    quien = "total"
    for nombre, q1 in ((local, "local"), (visita, "visita")):
        x = (nombre or "").lower().strip()
        if not x:
            continue
        if t.startswith(x + " "):
            quien, t = q1, t[len(x):]
            break
        if t.endswith(" " + x):
            quien, t = q1, t[:-len(x)]
            break
    t = re.sub(r"^[\s–-]+|[\s–-]+$", "", t)
    for k, pat in _COSAS.items():
        if pat.match(t):
            return f"{k} {quien}"
    return ""


def _linea_media(valor):
    """Devuelve 'X.5' si es una línea .5 válida (sin empate), o ''."""
    if isinstance(valor, (int, float)):
        f = float(valor)
        if 0 < f < 100 and abs((f - 0.5) - round(f - 0.5)) < 1e-6:
            return f"{int(round(f - 0.5))}.5"
        return ""
    s = str(valor or "").strip().replace(",", ".")
    return s if _LINEA_5.match(s) else ""


def _hnd_media(valor):
    """Devuelve '+X.5' o '-X.5' si es una línea de hándicap .5 válida (sin empate), o ''."""
    try:
        f = float(str(valor).strip().replace(",", "."))
    except (TypeError, ValueError):
        return ""
    af = abs(f)
    if not (0.4 < af < 50 and abs((af - 0.5) - round(af - 0.5)) < 1e-6):
        return ""
    ent = int(round(af - 0.5))
    return f"{'+' if f > 0 else '-'}{ent}.5"


def _poner_mas_menos(mercados, categoria, pares):
    """pares: iterable de (lado 'mas'|'menos', linea 'X.5', cuota float)."""
    por = {}
    for lado, linea, cuota in pares:
        if linea and cuota > 1.0:
            por.setdefault(linea, {})[lado] = float(cuota)
    for linea, d in por.items():
        if "mas" in d and "menos" in d:
            mercados[f"{categoria} {linea}"] = {"cuotas": [d["mas"], d["menos"]]}


def _poner_handicaps(mercados, cosa, pares):
    """pares: iterable de (lado 'local'|'visita', linea_signed float, valor float | (cuota, base, boost)).
    La clave se normaliza siempre desde el punto de vista del equipo local: 'hnd <cosa> +X.5' o '-X.5'."""
    por = {}
    for lado, linea_raw, val in pares:
        try:
            f = float(str(linea_raw).strip().replace(",", "."))
        except (TypeError, ValueError):
            continue
        clave_lin = _hnd_media(f if lado == "local" else -f)
        if not clave_lin:
            continue
        if isinstance(val, tuple):
            if val[0] > 1.0:
                por.setdefault(clave_lin, {})[lado] = val
        elif val > 1.0:
            por.setdefault(clave_lin, {})[lado] = float(val)
    for lin, d in por.items():
        if "local" in d and "visita" in d:
            lv, vv = d["local"], d["visita"]
            if isinstance(lv, tuple):
                mercados[f"hnd {cosa} {lin}"] = {
                    "cuotas": [lv[0], vv[0]], "base": [lv[1], vv[1]], "boost": [lv[2], vv[2]]
                }
            else:
                mercados[f"hnd {cosa} {lin}"] = {"cuotas": [lv, vv]}


# ---------------- 1. BETANO (www.betano.pe/api/...) ----------------

def parsear_evento_betano(ev, ahora=None):
    """Convierte un objeto evento de Betano (lista o detalle ?tab=all) al formato de buscador.guardar."""
    ahora = ahora or time.time()
    if ev.get("liveNow"):
        return None
    ts = (ev.get("startTime") or 0) / 1000.0
    if ts and ts <= ahora + 60:
        return None
    parts = ev.get("participants") or []
    if len(parts) >= 2:
        local, visita = (parts[0].get("name") or "").strip(), (parts[1].get("name") or "").strip()
    else:
        trozos = str(ev.get("name") or "").split(" - ", 1)
        if len(trozos) != 2:
            return None
        local, visita = trozos[0].strip(), trozos[1].strip()
    if not local or not visita:
        return None

    mercados = {}
    super_1x2 = None
    normal_1x2 = None
    for m in ev.get("markets") or []:
        if m.get("suspended") is True or m.get("active") is False:
            continue
        sels = [s for s in (m.get("selections") or []) if not s.get("suspended") and (s.get("price") or 0) > 1.0]
        if not sels:
            continue
        tid = m.get("typeId")
        try:
            tid_int = int(tid) if tid is not None else None
        except (TypeError, ValueError):
            tid_int = None

        if tid_int in (1, 2850) or (tid_int is None and m.get("type") in ("MRES", "MR12")):
            por_n = {str(s.get("name") or "").strip(): float(s["price"]) for s in sels}
            if all(k in por_n for k in ("1", "X", "2")):
                cuotas = [por_n["1"], por_n["X"], por_n["2"]]
                if tid_int == 2850 or m.get("type") == "MR12":
                    super_1x2 = cuotas
                else:
                    normal_1x2 = cuotas
            continue

        if tid_int == 15 or (tid_int is None and m.get("type") == "BTSC"):
            si = next((float(s["price"]) for s in sels if re.match(r"^s[ií]$", str(s.get("name") or "").strip(), re.I)), 0)
            no = next((float(s["price"]) for s in sels if re.match(r"^no$", str(s.get("name") or "").strip(), re.I)), 0)
            if si > 1 and no > 1:
                mercados["ambos"] = {"cuotas": [si, no]}
            continue

        if tid_int in BETANO_HND:
            cosa_h = BETANO_HND[tid_int]
            pares_h = []
            loc_l, vis_l = local.lower(), visita.lower()
            for s in sels:
                h_val = s.get("handicap")
                nom = str(s.get("name") or "").strip()
                nl = nom.lower()
                if h_val is None:
                    continue
                if nl.startswith(loc_l) and not nl.startswith(vis_l):
                    lado_h = "local"
                elif nl.startswith(vis_l) and not nl.startswith(loc_l):
                    lado_h = "visita"
                elif loc_l in nl and vis_l not in nl:
                    lado_h = "local"
                elif vis_l in nl and loc_l not in nl:
                    lado_h = "visita"
                else:
                    continue
                pares_h.append((lado_h, float(h_val), float(s["price"])))
            _poner_handicaps(mercados, cosa_h, pares_h)
            continue

        cat = BETANO_TIPOS.get(tid_int) or _cosa(m.get("name"), local, visita)
        if not cat:
            continue
        pares = []
        for s in sels:
            nom = str(s.get("name") or "").strip()
            mm = _MAS_MENOS.match(nom)
            if mm:
                lado = "menos" if mm.group(1).lower().startswith("menos") else "mas"
                pares.append((lado, f"{mm.group(2)}.5", float(s["price"])))
        _poner_mas_menos(mercados, cat, pares)

    if super_1x2 or normal_1x2:
        mercados["1x2"] = {"cuotas": super_1x2 or normal_1x2}
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    url = ev.get("url") or ""
    if url and url.startswith("/"):
        url = "https://www.betano.pe" + url
    return {"local": local, "visita": visita, "fecha": fecha, "hora": hora, "url": url, "mercados": mercados}


def _betano_lista(ligas):
    """Trae las listas de eventos pre-partido de todas las ligas activas (y divisiones de país como Turquía)."""
    urls = []
    UNA_LIGA = {"Champions", "Europa League", "Conference", "Eredivisie", "Portugal 1"}
    for nombre, mapa in ligas:
        u = mapa.get("betano")
        if not u:
            continue
        path = urlsplit(u).path
        urls.append((nombre, "/api" + path, "/campeonatos/" in path and nombre not in UNA_LIGA))

    eventos = {}
    extra = []
    vacias = set()

    def traer(item):
        nombre, api_path, expandir = item
        try:
            res = _pool.json("www.betano.pe", api_path)
        except ErrorHttp:
            raise
        except Exception:
            return nombre, [], []
        data = res.get("data")
        if not isinstance(data, dict):
            return nombre, [], []
        evs = [e for b in data.get("blocks") or [] for e in b.get("events") or [] if not e.get("liveNow")]
        divs = []
        if expandir:
            sel_ids = {str(l.get("id")) for l in data.get("selectedLeagues") or [] if not l.get("selected")}
            for dd in data.get("dropdownList") or []:
                for l in dd.get("leagues") or []:
                    lu = l.get("url") or ""
                    if str(l.get("id")) in sel_ids and lu and not _EXCLUIR_LIGA.search(lu + " " + str(l.get("name") or "")):
                        divs.append((nombre, "/api" + lu, False))
            divs = divs[:4]
        return nombre, evs, divs

    with ThreadPoolExecutor(max_workers=4) as ex:
        for nombre, evs, divs in ex.map(traer, urls):
            if not evs and not divs:
                vacias.add(nombre)
            for e in evs:
                if e.get("id"):
                    eventos[str(e["id"])] = e
            extra.extend(divs)
        if extra:
            for nombre, evs, _ in ex.map(traer, extra):
                for e in evs:
                    if e.get("id"):
                        eventos[str(e["id"])] = e
    return list(eventos.values()), vacias


def _betano_detalles(eventos, ahora=None, hilos=4, pausa=0.04):
    """Trae ?tab=all para una lista de partidos de Betano con concurrencia prudente."""
    ahora = ahora or time.time()
    rutas = ["/api" + urlsplit(e["url"]).path + "?tab=all" for e in eventos if e.get("url")]
    if not rutas:
        return []

    def uno(ruta):
        if pausa:
            time.sleep(random.uniform(pausa * 0.5, pausa * 1.5))
        try:
            res = _pool.json("www.betano.pe", ruta)
            ev = (res.get("data") or {}).get("event")
            return parsear_evento_betano(ev, ahora=ahora) if isinstance(ev, dict) else None
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with ThreadPoolExecutor(max_workers=hilos) as ex:
        for i in range(0, len(rutas), 20):
            leidos = [x for x in ex.map(uno, rutas[i:i + 20]) if x]
            if leidos:
                buscador.guardar("betano", leidos)
                salida.extend(leidos)
    return salida


# ---------------- 2. BETSSON (www.betsson.pe/api/sb/v1/...) ----------------

class _BetssonCtx:
    """Obtiene dinámicamente brandId, SegmentId, SessionToken y PriceBoosts de Betsson."""
    def __init__(self):
        self._lock = threading.Lock()
        self.brand_id = "6a6d80b9-16ac-4387-a413-244d93a74deb"
        self.segment_id = "fc7f4b5e-5e55-434c-b6eb-19662c3b45ee"
        self.session_token = ""
        self.comps = None
        self.comps_ts = 0.0
        self.boosts = {}
        self.boosts_ts = 0.0
        self.ctx_ts = 0.0

    def headers(self, con_sesion=False):
        h = {
            "brandId": self.brand_id,
            "marketCode": "pe",
            "SegmentId": self.segment_id,
            "X-OBG-Device": "Desktop",
            "X-OBG-Channel": "Web",
            "X-OBG-COUNTRY-CODE": "PE",
            "X-SB-Type": "b2b",
        }
        if con_sesion and self.session_token:
            h["SessionToken"] = self.session_token
            h["x-obg-currency-code"] = "PEN"
            h["x-sb-currency-code"] = "PEN"
        return h

    def renovar_contexto(self):
        with self._lock:
            if time.time() - self.ctx_ts < 60:
                return
            try:
                stc = "stc--345053736"
                st, raw = _pool.pedir("www.betsson.pe", "/es/apuestas-deportivas/futbol",
                                      headers={"Accept": "text/html,application/xhtml+xml,*/*", "Accept-Encoding": "identity"})
                if st == 200:
                    m = re.search(r'"staticContextId"\s*:\s*"(stc-[^"]+)"', raw.decode("utf-8", "replace"))
                    if m:
                        stc = m.group(1)
                d = _pool.json("www.betsson.pe", "/sb/fe-api/v1/static-context",
                               headers={"x-sb-static-context-id": stc, "x-sb-user-context-id": stc})
                uc = d.get("userContext") or {}
                ci = uc.get("contextInformation") or {}
                seg = ci.get("segmentId")
                bid = (uc.get("configMetadata") or {}).get("brandId")
                if seg:
                    self.segment_id = seg
                if bid:
                    self.brand_id = bid
                # También obtiene sessionToken para leer globalbonuses/v1 (Cuotas Mejoradas)
                sc_h = {
                    "x-sb-static-context-id": stc, "x-sb-user-context-id": stc,
                    "x-sb-language-code": ci.get("languageCode", "pe"),
                    "x-sb-device-type": ci.get("deviceType", "Desktop"),
                    "x-sb-segment-id": self.segment_id,
                    "x-sb-jurisdiction": ci.get("jurisdiction", "Mincetur"),
                    "x-sb-frame-ancestors": "", "x-sb-country-code": ci.get("countryCode", "PE"),
                    "x-sb-channel": ci.get("channel", "Web"),
                    "x-sb-facade-id": ci.get("facadeId", ""),
                    "x-sb-user-state": "LoggedOut", "x-sb-currency-code": "PEN",
                }
                cid = (ci.get("interfaceSettings") or {}).get("content-ID")
                if cid:
                    sc_h["x-sb-content-id"] = cid
                sc = _pool.json("www.betsson.pe", "/sb/fe-api/v2/configuration", headers=sc_h)
                tok = (sc.get("contextId") or {}).get("sessionToken")
                if tok:
                    self.session_token = tok
                self.ctx_ts = time.time()
            except Exception:
                self.ctx_ts = time.time()

    def pedir_json(self, ruta, con_sesion=False):
        if con_sesion and not self.session_token:
            self.renovar_contexto()
        st, raw = _pool.pedir("www.betsson.pe", ruta, headers=self.headers(con_sesion=con_sesion))
        if st in (204, 401):
            self.renovar_contexto()
            st, raw = _pool.pedir("www.betsson.pe", ruta, headers=self.headers(con_sesion=con_sesion))
        if st in (403, 429):
            raise ErrorHttp(st, "límite o bloqueo temporal")
        if st != 200 or not raw:
            raise ErrorHttp(st)
        return json.loads(raw.decode("utf-8"))

    def competiciones(self):
        if self.comps is not None and time.time() - self.comps_ts < 600:
            return self.comps
        self.comps = self.pedir_json("/api/sb/v1/competitions?categoryIds=1")
        self.comps_ts = time.time()
        return self.comps

    def potenciadores(self):
        """Devuelve {marketSelectionId: bonus_obj} de Cuotas Mejoradas y SuperBoosts simples pre-partido."""
        if time.time() - self.boosts_ts < 180:
            return self.boosts
        try:
            d = self.pedir_json("/api/sb/v1/widgets/globalbonuses/v1", con_sesion=True)
            mapa = {}
            for b in (d.get("data") or {}).get("bonuses") or []:
                if b.get("type") != "PriceBoost":
                    continue
                crit = b.get("criteria") or {}
                if "Prematch" not in (crit.get("eventPhases") or []):
                    continue
                dets = crit.get("criteriaEntityDetails") or []
                if len(dets) == 1 and dets[0].get("categoryId") == "1" and dets[0].get("marketSelectionId"):
                    mapa[dets[0]["marketSelectionId"]] = b
            self.boosts = mapa
        except Exception:
            pass
        self.boosts_ts = time.time()
        return self.boosts


_betsson = _BetssonCtx()


def aplicar_boost_betsson(base, bonus):
    """Aplica la fórmula real de PriceBoost de Betsson: Multiplier (+X% redondeado a 0.05) o cuota fija."""
    if not bonus or base <= 1.0:
        return base, False
    lim = ((bonus.get("conditions") or {}).get("oddsLimit") or {})
    min_o, max_o = lim.get("minOdds") or 0, lim.get("maxOdds") or 0
    if (min_o and base < min_o) or (max_o and base > max_o):
        return base, False
    bd = bonus.get("bonusData") or {}
    val = float(bd.get("boostedOdds") or 0)
    if val <= 0:
        return base, False
    if bd.get("type") == "Multiplier":
        mejor = round(round((base * (1.0 + val / 100.0)) / 0.05) * 0.05, 2)
    else:
        mejor = round(val, 2)
    return (mejor, True) if mejor > base else (base, False)


def parsear_betsson(eventos, mercados_raw, selecciones_raw, ahora=None, boosts=None):
    """Combina eventos, mercados, selecciones y PriceBoosts de Betsson al formato de buscador.guardar."""
    ahora = ahora or time.time()
    boosts = boosts or {}
    sels_por_mkt = {}
    for s in selecciones_raw:
        if s.get("status") == "Open" and (s.get("odds") or 0) > 1.0:
            sels_por_mkt.setdefault(s.get("marketId"), []).append(s)

    mkts_por_ev = {}
    for m in mercados_raw:
        if m.get("status") == "Open":
            mkts_por_ev.setdefault(m.get("eventId"), []).append(m)

    def _op(s):
        base = float(s["odds"])
        mejor, es_b = aplicar_boost_betsson(base, boosts.get(s.get("id")))
        return mejor, base, es_b

    salida = []
    for ev in eventos:
        if ev.get("phase") != "Prematch":
            continue
        ts = _ts_iso(ev.get("startDate"))
        if ts and ts <= ahora + 60:
            continue
        parts = sorted(ev.get("participants") or [], key=lambda p: p.get("sortOrder", 0))
        if len(parts) < 2:
            continue
        local = (parts[0].get("label") or "").strip()
        visita = (parts[1].get("label") or "").strip()
        if not local or not visita:
            continue

        mercados = {}
        pares_por_cat = {}
        hnd_por_cosa = {}
        for m in mkts_por_ev.get(ev["id"], []):
            tid = m.get("marketTemplateId")
            sels = sels_por_mkt.get(m["id"], [])
            if not sels:
                continue
            if tid in BETSSON_HND:
                cosa_h = BETSSON_HND[tid]
                for s in sels:
                    st_id = s.get("selectionTemplateId")
                    if st_id not in ("HANDICAPHOME", "HANDICAPAWAY"):
                        continue
                    mm = _PAREN_NUM.search(str(s.get("label") or ""))
                    if not mm:
                        continue
                    hnd_por_cosa.setdefault(cosa_h, []).append(
                        ("local" if st_id == "HANDICAPHOME" else "visita", float(mm.group(1)), _op(s))
                    )
                continue
            cat = BETSSON_TEMPLATES.get(tid)
            if not cat:
                continue
            if cat == "1x2":
                por = {s.get("selectionTemplateId"): _op(s) for s in sels}
                if all(k in por for k in ("HOME", "DRAW", "AWAY")):
                    t = [por["HOME"], por["DRAW"], por["AWAY"]]
                    mercados["1x2"] = {"cuotas": [x[0] for x in t], "base": [x[1] for x in t], "boost": [x[2] for x in t]}
            elif cat == "ambos":
                por = {s.get("selectionTemplateId"): _op(s) for s in sels}
                if "YES" in por and "NO" in por:
                    t = [por["YES"], por["NO"]]
                    mercados["ambos"] = {"cuotas": [x[0] for x in t], "base": [x[1] for x in t], "boost": [x[2] for x in t]}
            else:
                linea = _linea_media(m.get("lineValue"))
                if not linea:
                    continue
                for s in sels:
                    st_id = s.get("selectionTemplateId")
                    if st_id == "OVER":
                        pares_por_cat.setdefault(cat, {}).setdefault(linea, {})["mas"] = _op(s)
                    elif st_id == "UNDER":
                        pares_por_cat.setdefault(cat, {}).setdefault(linea, {})["menos"] = _op(s)

        for cat, por_lin in pares_por_cat.items():
            for linea, d in por_lin.items():
                if "mas" in d and "menos" in d:
                    t = [d["mas"], d["menos"]]
                    mercados[f"{cat} {linea}"] = {"cuotas": [x[0] for x in t], "base": [x[1] for x in t], "boost": [x[2] for x in t]}
        for cosa_h, pares_h in hnd_por_cosa.items():
            _poner_handicaps(mercados, cosa_h, pares_h)
        if not mercados:
            continue
        fecha, hora = _fecha_hora(ts)
        slug = (ev.get("slug") or "").lstrip("/")
        url = f"https://www.betsson.pe/es/apuestas-deportivas/{slug}" if slug else ""
        salida.append({"local": local, "visita": visita, "fecha": fecha, "hora": hora, "url": url, "mercados": mercados})
    return salida


def _betsson_eventos(ligas):
    """Trae la lista de eventos pre-partido de Betsson para las ligas activas."""
    comps = _betsson.competiciones()
    objetivos = []
    for nombre, mapa in ligas:
        u = mapa.get("betsson")
        if not u:
            continue
        slug = urlsplit(u).path.split("/apuestas-deportivas/", 1)[-1].strip("/").lower()
        objetivos.append((nombre, slug))

    sub_ids, vacias = [], set()
    for nombre, obj in objetivos:
        hits = [str(c["id"]) for c in comps
                if ((s := (c.get("slug") or "").lower()) == obj or s.startswith(obj + "/"))
                and not any(w in s for w in ("apuestas-de-equipos", "semanal"))
                and not _EXCLUIR_LIGA.search(s)]
        if not hits:
            vacias.add(nombre)
        sub_ids.extend(hits)
    sub_ids = list(dict.fromkeys(sub_ids))
    if not sub_ids:
        return [], vacias

    ahora_lim = time.time() + 10 * 86400
    grupos_sub = [sub_ids[i:i + 18] for i in range(0, len(sub_ids), 18)]

    def traer_grupo(g_ids):
        sub_str = ",".join(g_ids)
        p1 = _betsson.pedir_json(f"/api/sb/v1/widgets/events-table-mini/v1?categoryIds=1&subcategoryIds={sub_str}&eventPhase=Prematch&pageNumber=1")
        d1 = p1.get("data") or {}
        paginas = min(int(d1.get("totalPages") or 1), 25)
        evs = list(d1.get("events") or [])
        for p in range(2, paginas + 1):
            d = _betsson.pedir_json(f"/api/sb/v1/widgets/events-table-mini/v1?categoryIds=1&subcategoryIds={sub_str}&eventPhase=Prematch&pageNumber={p}")
            lote = (d.get("data") or {}).get("events") or []
            if not lote:
                break
            evs.extend(lote)
            # Los eventos vienen por fecha ascendente: si ya pasamos el horizonte de 10 días, no hace falta seguir
            if all((_ts_iso(e.get("startDate")) or 0) > ahora_lim for e in lote):
                break
        return evs

    evs_map = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for lista in ex.map(traer_grupo, grupos_sub):
            for e in lista:
                if e.get("phase") == "Prematch":
                    ts = _ts_iso(e.get("startDate"))
                    if not ts or ts <= ahora_lim:
                        evs_map[e["id"]] = e
    return list(evs_map.values()), vacias


def _betsson_mercados(eventos, ahora=None):
    """Trae las 27 plantillas de estadísticas en lote para los eventos indicados (3 pedidos por cada 25 partidos)."""
    if not eventos:
        return []
    ahora = ahora or time.time()
    eids = [e["id"] for e in eventos]
    trabajos = [(eids[i:i + 25], tg) for i in range(0, len(eids), 25) for tg in BETSSON_GRUPOS]

    def mercados_lote(job):
        chunk, tg = job
        ruta = f"/api/sb/v1/widgets/market-list/v1?eventIds={','.join(chunk)}&marketTemplateIds={tg}&includeSkeleton=false&excludeEvents=true"
        d = _betsson.pedir_json(ruta).get("data") or {}
        return d.get("markets") or [], d.get("selections") or []

    mkts, sels = [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for m, s in ex.map(mercados_lote, trabajos):
            mkts.extend(m)
            sels.extend(s)
    return parsear_betsson(eventos, mkts, sels, ahora=ahora, boosts=_betsson.potenciadores())


def leer_betsson(ligas, ahora=None):
    evs, vac = _betsson_eventos(ligas)
    return _betsson_mercados(evs, ahora=ahora), vac


# ---------------- 3. STAKE (stake.pe/_api/v1/graphql con alias en lote + potenciadores) ----------------

_STAKE_FRAG = """
fragment F on SportFixture {
  slug name status
  data { ... on SportFixtureDataMatch { startTime competitors { name } } }
  groups(groups: ["main", "goals", "CardsCorners"], status: [active]) {
    templates(limit: 40) {
      name extId
      markets(limit: 30) {
        name extId status specifiers
        outcomes { id name extId odds active }
      }
    }
  }
}
"""

_STAKE_PROMOS_Q = """
query ActiveSportPromotion($limit: Int, $offset: Int, $filters: GetActiveSportPromotionListFiltersInput) {
  active: getActiveSportPromotionList(limit: $limit, offset: $offset, filters: $filters) {
    betType
    specifiers { outcome { id } }
    rule {
      max: maxBet
      currency
      maxPayoutValue
      conditions {
        value
        tf: promotionTypeField { field { code } }
      }
    }
  }
}
"""

_STAKE_HDRS = {
    "Content-Type": "application/json",
    "Accept": "*/*",
    "Origin": "https://stake.pe",
    "Referer": "https://stake.pe/sports/soccer",
    "x-language": "es-PE",
    "x-stake-client-id": "stake-web",
    "x-stake-client-platform": "web",
}

_stake_boosts_cache = {"ts": 0.0, "mapa": {}}


def _stake_gql(query, variables=None):
    cuerpo = {"query": query}
    if variables:
        cuerpo["variables"] = variables
    return _pool.json("stake.pe", "/_api/v1/graphql", metodo="POST", headers=_STAKE_HDRS,
                      body=json.dumps(cuerpo).encode("utf-8"))


def _stake_potenciadores():
    """Devuelve {outcome_id: (tipo, valor, tope_pen, pago_max_pen)} de ENHANCED_PRICE pre-partido."""
    if time.time() - _stake_boosts_cache["ts"] < 180:
        return _stake_boosts_cache["mapa"]
    try:
        d = _stake_gql(_STAKE_PROMOS_Q, {"limit": 40, "offset": 0, "filters": {"type": "ENHANCED_PRICE"}})
        mapa = {}
        for p in (d.get("data") or {}).get("active") or []:
            if p.get("betType") not in ("prematch", None):
                continue
            rule = p.get("rule") or {}
            conds = rule.get("conditions") or []
            regla = None
            for c in conds:
                code = ((c.get("tf") or {}).get("field") or {}).get("code")
                if code in ("PERCENTAGE", "FIXED_PRICE"):
                    try:
                        regla = (code, float(c.get("value")))
                        break
                    except (TypeError, ValueError):
                        pass
            if not regla:
                continue
            mon = str(rule.get("currency") or "pen").lower()
            tope = float(rule["max"]) if mon == "pen" and rule.get("max") is not None else None
            pago_max = float(rule["maxPayoutValue"]) if mon == "pen" and rule.get("maxPayoutValue") is not None else None
            info = (regla[0], regla[1], tope, pago_max)
            for sp in p.get("specifiers") or []:
                oid = (sp.get("outcome") or {}).get("id")
                if oid:
                    mapa[oid] = info
        _stake_boosts_cache["mapa"] = mapa
    except Exception:
        pass
    _stake_boosts_cache["ts"] = time.time()
    return _stake_boosts_cache["mapa"]


def aplicar_boost_stake(base, regla):
    """Aplica una promoción ENHANCED_PRICE de Stake (PERCENTAGE o FIXED_PRICE)."""
    if not regla or base <= 1.0:
        return base, False
    tipo, val = regla[0], regla[1]
    if tipo == "PERCENTAGE" and val > 0:
        mejor = round(base * (1.0 + val / 100.0), 2)
    elif tipo == "FIXED_PRICE" and val > 1.0:
        mejor = round(val, 2)
    else:
        return base, False
    return (mejor, True) if mejor > base else (base, False)


def _limites_boost_stake(regla):
    if regla and len(regla) >= 4:
        return regla[2], regla[3]
    return None, None


def _mkt_stake(t):
    """Arma el dict de mercado Stake; adjunta tope (S/) y pago_max (S/) por selección si hay boost con límites."""
    d = {"cuotas": [x[0] for x in t], "base": [x[1] for x in t], "boost": [x[2] for x in t]}
    topes = [x[3] if x[2] else None for x in t]
    pagos = [x[4] if x[2] else None for x in t]
    if any(v is not None for v in topes):
        d["tope"] = topes
    if any(v is not None for v in pagos):
        d["pago_max"] = pagos
    return d


def parsear_fixture_stake(fix, cat, tourn, ahora=None, boosts=None):
    """Convierte un SportFixture de Stake GraphQL (con sus potenciadores) al formato de buscador.guardar."""
    ahora = ahora or time.time()
    boosts = boosts or {}
    if fix.get("status") != "active":
        return None
    data = fix.get("data") or {}
    comps = data.get("competitors") or []
    if len(comps) < 2:
        return None
    local = (comps[0].get("name") or "").strip()
    visita = (comps[1].get("name") or "").strip()
    if not local or not visita:
        return None
    ts = _ts_rfc(data.get("startTime"))
    if ts and ts <= ahora + 60:
        return None

    def _op(o):
        base = float(o["odds"])
        regla = boosts.get(o.get("id"))
        mejor, es_b = aplicar_boost_stake(base, regla)
        tope, pago_max = _limites_boost_stake(regla) if es_b else (None, None)
        return mejor, base, es_b, tope, pago_max

    mercados = {}
    pares_por_cat = {}
    for g in fix.get("groups") or []:
        for tmpl in g.get("templates") or []:
            t_ext = str(tmpl.get("extId") or "")
            for m in tmpl.get("markets") or []:
                if m.get("status") != "active":
                    continue
                outs = [o for o in (m.get("outcomes") or []) if o.get("active") and (o.get("odds") or 0) > 1.0]
                if not outs:
                    continue
                m_ext = str(m.get("extId") or t_ext)

                if m_ext == "1":
                    por = {str(o.get("extId") or ""): _op(o) for o in outs}
                    if all(k in por for k in ("1", "2", "3")):
                        mercados["1x2"] = _mkt_stake([por["1"], por["2"], por["3"]])
                    elif len(outs) == 3 and re.match(r"^empate$", str(outs[1].get("name") or "").strip(), re.I):
                        mercados["1x2"] = _mkt_stake([_op(o) for o in outs])
                    continue

                if m_ext == "29":
                    si = next((_op(o) for o in outs if str(o.get("extId")) == "74" or re.match(r"^s[ií]$", str(o.get("name") or "").strip(), re.I)), None)
                    no = next((_op(o) for o in outs if str(o.get("extId")) == "76" or re.match(r"^no$", str(o.get("name") or "").strip(), re.I)), None)
                    if si and no:
                        mercados["ambos"] = _mkt_stake([si, no])
                    continue

                cat_m = STAKE_EXT.get(m_ext) or _cosa(m.get("name"), local, visita)
                if not cat_m:
                    continue
                spec_m = re.search(r"total=([0-9.]+)", str(m.get("specifiers") or ""))
                linea_spec = _linea_media(spec_m.group(1)) if spec_m else ""
                for o in outs:
                    nom = str(o.get("name") or "").strip()
                    mm = _MAS_MENOS.match(nom)
                    if mm:
                        lado = "menos" if mm.group(1).lower().startswith("menos") else "mas"
                        pares_por_cat.setdefault(cat_m, {}).setdefault(f"{mm.group(2)}.5", {})[lado] = _op(o)
                    elif linea_spec and str(o.get("extId")) in ("12", "13"):
                        lado = "mas" if str(o.get("extId")) == "12" else "menos"
                        pares_por_cat.setdefault(cat_m, {}).setdefault(linea_spec, {})[lado] = _op(o)

    for cat_m, por_lin in pares_por_cat.items():
        for linea, d in por_lin.items():
            if "mas" in d and "menos" in d:
                mercados[f"{cat_m} {linea}"] = _mkt_stake([d["mas"], d["menos"]])
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    slug = fix.get("slug") or ""
    url = f"https://stake.pe/sports/soccer/{cat}/{tourn}/{slug}" if slug else ""
    return {"local": local, "visita": visita, "fecha": fecha, "hora": hora, "url": url, "mercados": mercados}


def _stake_torneos(ligas):
    """Resuelve los (nombre, categoria, torneo) activos en Stake."""
    torneos, solo_cat = [], []
    for nombre, mapa in ligas:
        u = mapa.get("stake")
        if not u:
            continue
        partes = [p for p in urlsplit(u).path.split("/sports/soccer/", 1)[-1].split("/") if p]
        if len(partes) >= 2:
            torneos.append((nombre, partes[0], partes[1]))
        elif len(partes) == 1:
            solo_cat.append((nombre, partes[0]))

    if solo_cat:
        aliases = "\n".join(
            f'c{i}: slugCategory(sport: "soccer", category: "{cat}") {{ slug tournamentList {{ slug fixtureCount }} }}'
            for i, (_, cat) in enumerate(solo_cat)
        )
        data = (_stake_gql("query {\n" + aliases + "\n}").get("data") or {})
        for i, (nombre, cat) in enumerate(solo_cat):
            for t in (data.get(f"c{i}") or {}).get("tournamentList") or []:
                slug_t = t.get("slug") or ""
                if (t.get("fixtureCount") or 0) > 0 and slug_t and not _EXCLUIR_LIGA.search(slug_t):
                    torneos.append((nombre, cat, slug_t))
    # Elimina duplicados (ej. Premier + Inglaterra -> england/premier-league)
    vistos, unicos = set(), []
    for item in torneos:
        clave = (item[1], item[2])
        if clave not in vistos:
            vistos.add(clave)
            unicos.append(item)
    return unicos


def leer_stake(ligas, ahora=None, torneos_cache=None):
    """Lee todos los torneos de Stake agrupando 4 torneos por consulta GraphQL (~3 POSTs totales)."""
    ahora = ahora or time.time()
    torneos = torneos_cache if torneos_cache is not None else _stake_torneos(ligas)
    boosts = _stake_potenciadores()
    lotes = [torneos[i:i + 4] for i in range(0, len(torneos), 4)]

    def traer_lote(lote):
        partes = "\n".join(
            f't{i}: slugTournament(sport: "soccer", category: "{cat}", tournament: "{tourn}") '
            f'{{ fixtureList(type: upcoming, limit: 35) {{ ...F }} }}'
            for i, (_, cat, tourn) in enumerate(lote)
        )
        d = _stake_gql(_STAKE_FRAG + "\nquery {\n" + partes + "\n}")
        data = d.get("data") or {}
        encontrados, nombres = [], set()
        for i, (nombre, cat, tourn) in enumerate(lote):
            st_t = data.get(f"t{i}")
            fl = (st_t.get("fixtureList") if isinstance(st_t, dict) else None) or []
            leidos = [x for f in fl if (x := parsear_fixture_stake(f, cat, tourn, ahora=ahora, boosts=boosts))]
            if leidos:
                nombres.add(nombre)
                encontrados.extend(leidos)
        return encontrados, nombres

    salida, con_datos = [], set()
    with ThreadPoolExecutor(max_workers=3) as ex:
        for enc, noms in ex.map(traer_lote, lotes):
            salida.extend(enc)
            con_datos.update(noms)
    vacias = {n for n, m in ligas if m.get("stake") and n not in con_datos}
    return salida, vacias


# ---------------- 4. 1XBET (pe.1xbet.com/service-api/LineFeed/..., mismo feed que MelBet/BetWinner) ----------------

_1XBET_HOST = "pe.1xbet.com"
_1XBET_LIGAS = {
    "Turquía": ("turkey. superliga", "turquía. superliga", "turkey. tff 1. lig", "turquía. tff 1. lig",
                "turkey. tff 2. lig", "turquía. tff 2. lig"),
    "Champions": ("uefa champions league",),
    "Europa League": ("uefa europa league",),
    "Conference": ("uefa conference league",),
    "Amistosos": ("club friendlies", "partidos amistosos de clubes", "friendlies. national teams"),
    "LaLiga": ("spain. la liga", "españa. la liga"),
    "Premier": ("england. premier league", "inglaterra. premier league"),
    "Serie A": ("italy. serie a", "italia. serie a"),
    "Ligue 1": ("france. ligue 1", "francia. ligue 1"),
    "Bundesliga": ("germany. bundesliga", "alemania. bundesliga"),
    "Eredivisie": ("netherlands. eredivisie", "países bajos. eredivisie"),
    "Portugal 1": ("portugal. primeira liga",),
    "Perú": ("peru. primera division", "perú. primera división", "peru. liga 1", "perú. liga 1"),
    "Argentina": ("argentina. primera division", "argentina. primera división", "argentina. liga profesional"),
    "Brasil": ("brazil. campeonato brasileiro serie a", "brasil. campeonato brasileiro serie a", "brazil. serie a"),
    "México": ("mexico. liga mx", "méxico. liga mx", "mexico. primera division"),
    "Colombia": ("colombia. categoria primera a", "colombia. primera a"),
    "Chile": ("chile. primera division", "chile. primera división"),
    "EE. UU.": ("usa. mls", "ee. uu.. mls"),
    "Inglaterra": ("england. championship", "inglaterra. championship", "england. league one", "england. fa cup", "england. league cup"),
    "España": ("spain. segunda division", "españa. segunda división", "spain. copa del rey", "españa. copa del rey"),
    "Escocia": ("scotland. premiership", "escocia. premiership"),
    "Bélgica": ("belgium. pro league", "bélgica. pro league", "belgium. jupiler pro league"),
    "Arabia Saudita": ("saudi arabia. saudi professional league", "arabia saudita. liga profesional saudí", "saudi arabia. premier league"),
}
# Subjuegos de tiempo completo (PN == ""). No se incluye "tarjetas amarillas" para no mezclar con tarjetas totales.
_1XBET_SUBJUEGOS = {
    "saques de esquina": "corners",
    "tarjetas": "tarjetas",
    "tiros": "remates",
    "tiros entre los tres palos": "arco",
    "faltas": "faltas",
    "fueras de juego": "offsides",
    "saques de portería": "meta",
    "saques de porteria": "meta",
    "saques de puerta": "meta",
    "saques de banda": "banda",
}
_1XBET_SUBJUEGOS_1T = {
    "": "goles1t",
    "saques de esquina": "corners1t",
    "tarjetas": "tarjetas1t",
}
_1XBET_HND_COSAS = {"goles", "corners", "tarjetas", "remates", "arco", "faltas", "offsides", "banda"}
_1XBET_EQUIPOS_IGNORAR = {"locales", "visitantes", "home", "away", "equipo 1", "equipo 2"}
_1xbet_champs_cache = {"ts": 0.0, "champs": []}


def _1xbet_extraer_ge(ge_list, categoria_base, mercados):
    """Extrae mercados estándar de una lista GE de GetGameZip (1x2/ambos en principal; G=2 hándicaps y G=17/15/62 en todos)."""
    pares_por = {}
    pares_hnd = []
    for grp in ge_list or []:
        g = grp.get("G")
        if g not in (1, 2, 19, 17, 15, 62):
            continue
        evs = [e for row in (grp.get("E") or []) for e in (row if isinstance(row, list) else [row])
               if isinstance(e, dict) and not e.get("B")]
        if not evs:
            continue
        if categoria_base == "goles" and g == 1:
            por = {e.get("T"): float(e.get("C") or 0) for e in evs}
            if all(por.get(t, 0) > 1.0 for t in (1, 2, 3)):
                mercados["1x2"] = {"cuotas": [por[1], por[2], por[3]]}
        elif categoria_base == "goles" and g == 19:
            por = {e.get("T"): float(e.get("C") or 0) for e in evs}
            if por.get(180, 0) > 1.0 and por.get(181, 0) > 1.0:
                mercados["ambos"] = {"cuotas": [por[180], por[181]]}
        elif g == 2 and categoria_base in _1XBET_HND_COSAS:
            for e in evs:
                t = e.get("T")
                p = e.get("P")
                c = float(e.get("C") or 0)
                if t in (7, 8) and p is not None and c > 1.0:
                    pares_hnd.append(("local" if t == 7 else "visita", float(p), c))
        elif g in (17, 15, 62):
            quien, t_mas, t_menos = {17: ("total", 9, 10), 15: ("local", 11, 12), 62: ("visita", 13, 14)}[g]
            cat = f"{categoria_base} {quien}"
            for e in evs:
                t = e.get("T")
                if t not in (t_mas, t_menos):
                    continue
                linea = _linea_media(e.get("P"))
                c = float(e.get("C") or 0)
                if linea and c > 1.0:
                    pares_por.setdefault(cat, []).append(("mas" if t == t_mas else "menos", linea, c))
    for cat, pares in pares_por.items():
        _poner_mas_menos(mercados, cat, pares)
    if pares_hnd:
        _poner_handicaps(mercados, categoria_base, pares_hnd)


def parsear_1xbet(ev, ahora=None, subjuegos=None):
    """Convierte un evento de 1xBet (Get1x2_VZip o GetGameZip + subjuegos de estadísticas) a buscador.guardar."""
    ahora = ahora or time.time()
    local = (ev.get("O1") or "").strip()
    visita = (ev.get("O2") or "").strip()
    if not local or not visita or local.lower() in _1XBET_EQUIPOS_IGNORAR or visita.lower() in _1XBET_EQUIPOS_IGNORAR:
        return None
    ts = float(ev.get("S") or 0)
    if ts and ts <= ahora + 60:
        return None

    mercados = {}
    if ev.get("GE"):
        _1xbet_extraer_ge(ev.get("GE"), "goles", mercados)
    elif ev.get("E"):
        # Lectura rápida desde Get1x2_VZip (E plano)
        e_act = [e for e in (ev.get("E") or []) if isinstance(e, dict) and not e.get("B")]
        por_1x2 = {e.get("T"): float(e.get("C") or 0) for e in e_act if e.get("G") == 1}
        if all(por_1x2.get(t, 0) > 1.0 for t in (1, 2, 3)):
            mercados["1x2"] = {"cuotas": [por_1x2[1], por_1x2[2], por_1x2[3]]}
        pares_g = []
        for e in e_act:
            if e.get("G") == 17 and e.get("T") in (9, 10):
                linea = _linea_media(e.get("P"))
                c = float(e.get("C") or 0)
                if linea and c > 1.0:
                    pares_g.append(("mas" if e.get("T") == 9 else "menos", linea, c))
        _poner_mas_menos(mercados, "goles total", pares_g)

    for cat_base, sg_val in (subjuegos or []):
        if isinstance(sg_val, dict) and sg_val.get("GE"):
            _1xbet_extraer_ge(sg_val.get("GE"), cat_base, mercados)

    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    li, gid = ev.get("LI"), ev.get("I")
    url = f"https://{_1XBET_HOST}/es/line/football/{li}/{gid}" if li and gid else ""
    return {"local": local, "visita": visita, "fecha": fecha, "hora": hora, "url": url, "mercados": mercados}


def _1xbet_champs(ligas):
    """Resuelve los IDs (LI) de 1xBet correspondientes a las ligas activas."""
    if not _1xbet_champs_cache["champs"] or time.time() - _1xbet_champs_cache["ts"] > 600:
        d = _pool.json(_1XBET_HOST, "/service-api/LineFeed/GetChampsZip?sport=1&lng=es")
        _1xbet_champs_cache["champs"] = d.get("Value") or []
        _1xbet_champs_cache["ts"] = time.time()

    activos, vacias = [], set()
    for nombre, _ in ligas:
        pats = _1XBET_LIGAS.get(nombre)
        if not pats:
            continue
        hits = []
        for c in _1xbet_champs_cache["champs"]:
            le = (c.get("LE") or "").strip().lower()
            l = (c.get("L") or "").strip().lower()
            if (le in pats or l in pats) and c.get("LI"):
                hits.append((nombre, c["LI"]))
        if not hits:
            vacias.add(nombre)
        activos.extend(hits)
    return activos, vacias


def _1xbet_lista(ligas, ahora=None):
    """Trae los partidos pre-partido de 1xBet para todas las ligas activas."""
    ahora = ahora or time.time()
    champs, vacias = _1xbet_champs(ligas)
    if not champs:
        return [], vacias

    def traer(item):
        nombre, li = item
        try:
            d = _pool.json(_1XBET_HOST, f"/service-api/LineFeed/Get1x2_VZip?sports=1&champs={li}&count=40&lng=es&mode=4&getEmpty=true")
            vals = [g for g in (d.get("Value") or []) if isinstance(g, dict)
                    and (g.get("O1") or "").strip().lower() not in _1XBET_EQUIPOS_IGNORAR
                    and (g.get("O2") or "").strip().lower() not in _1XBET_EQUIPOS_IGNORAR
                    and (g.get("S") or 0) > ahora + 60]
            return nombre, vals
        except ErrorHttp:
            raise
        except Exception:
            return nombre, []

    por_clave = {}
    con_datos = set()
    with _1xbet_lock:
        for ch_item in champs:
            time.sleep(0.15)
            nombre, vals = traer(ch_item)
            if vals:
                con_datos.add(nombre)
            for g in vals:
                clave = ((g.get("O1") or "").strip().lower(), (g.get("O2") or "").strip().lower(), int(g.get("S") or 0))
                viejo = por_clave.get(clave)
                # Si hay duplicado vacío sin cuotas, quedarse con el que sí tiene eventos
                if viejo is None or len(g.get("E") or []) > len(viejo.get("E") or []):
                    por_clave[clave] = g

    for nombre, _ in ligas:
        if nombre in _1XBET_LIGAS and nombre not in con_datos:
            vacias.add(nombre)
    return list(por_clave.values()), vacias


def _1xbet_detalles(eventos, ahora=None, hilos=1, pausa=0.22):
    """Trae GetGameZip + subjuegos de estadísticas en 1xBet de forma secuencial y pausada (evita 429)."""
    if not eventos:
        return []
    ahora = ahora or time.time()

    def uno(ev):
        gid = ev.get("I")
        if not gid:
            return None
        if pausa:
            time.sleep(random.uniform(pausa * 0.7, pausa * 1.3))
        try:
            gz = _pool.json(_1XBET_HOST, f"/service-api/LineFeed/GetGameZip?id={gid}&lng=es&isSubGames=true&GroupEvents=true&countevents=250")
            gv = gz.get("Value")
            if not isinstance(gv, dict):
                return None
            subjuegos = []
            for sg in gv.get("SG") or []:
                pn = (sg.get("PN") or "").strip().lower()
                tg = (sg.get("TG") or "").strip().lower()
                if not pn:
                    cat = _1XBET_SUBJUEGOS.get(tg)
                elif pn in ("1.ª mitad", "1ª mitad", "1st half"):
                    cat = _1XBET_SUBJUEGOS_1T.get(tg)
                else:
                    cat = None
                sg_id = sg.get("I")
                if not cat or not sg_id:
                    continue
                if pausa:
                    time.sleep(random.uniform(pausa * 0.6, pausa * 1.1))
                sgz = _pool.json(_1XBET_HOST, f"/service-api/LineFeed/GetGameZip?id={sg_id}&lng=es&GroupEvents=true&countevents=250")
                sgv = sgz.get("Value")
                if isinstance(sgv, dict):
                    subjuegos.append((cat, sgv))
            return parsear_1xbet(gv, ahora=ahora, subjuegos=subjuegos)
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with _1xbet_lock:
        for i in range(0, len(eventos), 6):
            leidos = [x for x in (uno(e) for e in eventos[i:i + 6]) if x]
            if leidos:
                buscador.guardar("1xbet", leidos)
                salida.extend(leidos)
    return salida


# ---------------- 5. ALTENAR (Apuesta Total + DoradoBet — un solo motor) ----------------

_ALTENAR_HOST = "sb2frontend-1-altenar2.biahosted.com"
_ALTENAR_CASAS = {
    "doradobet": ("doradobet", "https://doradobet.com/deportes-en-vivo?page=event&eventId={eid}"),
}
ALTENAR_TIPOS = {
    18: "goles total", 19: "goles local", 20: "goles visita",
    166: "corners total", 167: "corners local", 168: "corners visita",
    139: "tarjetas total", 140: "tarjetas local", 141: "tarjetas visita",
    15738: "remates total", 15728: "remates local", 15729: "remates visita",
    15737: "arco total", 15726: "arco local", 15727: "arco visita",
    15740: "faltas total", 15732: "faltas local", 15733: "faltas visita",
    15739: "offsides total", 15730: "offsides local", 15731: "offsides visita",
    68: "goles1t total", 69: "goles1t local", 70: "goles1t visita",
    177: "corners1t total", 178: "corners1t local", 179: "corners1t visita",
    152: "tarjetas1t total", 153: "tarjetas1t local", 154: "tarjetas1t visita",
}
# (palabras clave de categoría, palabras clave de campeonato; () = todos los campeonatos masculinos del país)
_ALTENAR_LIGAS = {
    "Turquía": (("turqu", "turkey"), ("superlig", "1. lig", "2. lig")),
    "Champions": (("europa", "europe", "internac"), ("uefa champions league",)),
    "Europa League": (("europa", "europe", "internac"), ("uefa europa league",)),
    "Conference": (("europa", "europe", "internac"), ("uefa conference league",)),
    "Amistosos": (("internac", "club", "mundo"), ("amistoso", "friendly", "friendlies")),
    "LaLiga": (("españ", "espana", "spain"), ("laliga", "la liga")),
    "Premier": (("inglaterra", "england"), ("premier league",)),
    "Serie A": (("italia", "italy"), ("serie a",)),
    "Ligue 1": (("francia", "france"), ("ligue 1",)),
    "Bundesliga": (("alemania", "germany"), ("bundesliga",)),
    "Eredivisie": (("países bajos", "paises bajos", "holanda", "netherlands"), ("eredivisie",)),
    "Portugal 1": (("portugal",), ("primeira liga", "liga portugal")),
    "Perú": (("perú", "peru"), ("liga 1",)),
    "Argentina": (("argentina",), ("liga profesional", "primera")),
    "Brasil": (("brasil", "brazil"), ("serie a", "brasileir")),
    "México": (("méxico", "mexico"), ("liga mx",)),
    "Colombia": (("colombia",), ("primera a",)),
    "Chile": (("chile",), ("primera", "copa chile")),
    "EE. UU.": (("estados unidos", "ee. uu.", "usa"), ("mls",)),
    "Inglaterra": (("inglaterra", "england"), ("championship", "league one", "fa cup", "carabao")),
    "España": (("españ", "espana", "spain"), ("laliga 2", "segunda", "copa del rey")),
    "Escocia": (("escocia", "scotland"), ("premiership",)),
    "Bélgica": (("bélgica", "belgica", "belgium"), ("jupiler", "pro league")),
    "Arabia Saudita": (("arabia", "saudi"), ("saudi pro", "pro league")),
}
_altenar_menu_cache = {}  # casa -> {"ts": float, "menu": dict}


def _altenar_get(casa, ruta):
    integ = _ALTENAR_CASAS[casa][0]
    qs = f"culture=es-ES&timezoneOffset=300&integration={integ}&deviceType=1&numFormat=en-GB&countryCode=PE"
    sep = "&" if "?" in ruta else "?"
    return _pool.json(_ALTENAR_HOST, f"/api/widget/{ruta}{sep}{qs}")


def parsear_altenar(casa, ev, mercados_raw, odds_raw, competitors_map=None, boosts_raw=None, ahora=None):
    """Convierte un evento de Altenar (GetEvents o GetEventDetails) al formato de buscador.guardar."""
    ahora = ahora or time.time()
    ts = _ts_iso(ev.get("startDate"))
    if ts and ts <= ahora + 60:
        return None

    local = visita = ""
    comps = ev.get("competitors")
    if isinstance(comps, list) and len(comps) >= 2 and isinstance(comps[0], dict):
        local = (comps[0].get("name") or "").strip()
        visita = (comps[1].get("name") or "").strip()
    elif competitors_map and len(ev.get("competitorIds") or []) >= 2:
        cids = ev["competitorIds"]
        local = (competitors_map.get(cids[0]) or "").strip()
        visita = (competitors_map.get(cids[1]) or "").strip()
    if not local or not visita:
        trozos = re.split(r"\s+vs\.?\s+|\s+-\s+", str(ev.get("name") or ""), maxsplit=1)
        if len(trozos) != 2:
            return None
        local, visita = trozos[0].strip(), trozos[1].strip()
    if not local or not visita:
        return None

    boosts = {}
    for b in boosts_raw or []:
        if b.get("isBB"):
            continue
        b_odds = b.get("odds") or []
        bp = float((b.get("boostInfo") or {}).get("price") or 0)
        if len(b_odds) == 1 and bp > 1.0:
            sid = b_odds[0].get("selectionId")
            if sid is not None:
                boosts[sid] = bp

    odds_by_id = {}
    for o in odds_raw or []:
        if o.get("oddStatus", 0) == 0 and (o.get("price") or 0) > 1.0:
            odds_by_id[o["id"]] = o

    def _op(o):
        base = round(float(o["price"]), 4)
        bp = boosts.get(o["id"])
        if bp and bp > base:
            return round(bp, 2), base, True
        return base, base, False

    mercados = {}
    pares_por_cat = {}
    pares_hnd_goles = []
    for m in mercados_raw or []:
        tid = m.get("typeId")
        oids = [oid for grp in (m.get("desktopOddIds") or []) for oid in grp] or (m.get("oddIds") or [])
        osels = [odds_by_id[i] for i in oids if i in odds_by_id]
        if not osels:
            continue

        if tid == 1:
            por = {o.get("typeId"): _op(o) for o in osels}
            if all(k in por for k in (1, 2, 3)):
                t = [por[1], por[2], por[3]]
                mercados["1x2"] = {"cuotas": [x[0] for x in t], "base": [x[1] for x in t], "boost": [x[2] for x in t]}
        elif tid == 29:
            por = {o.get("typeId"): _op(o) for o in osels}
            if 74 in por and 76 in por:
                t = [por[74], por[76]]
                mercados["ambos"] = {"cuotas": [x[0] for x in t], "base": [x[1] for x in t], "boost": [x[2] for x in t]}
        elif tid == 16:
            for o in osels:
                otid = o.get("typeId")
                if otid not in (1714, 1715):
                    continue
                mm = _PAREN_NUM.search(str(o.get("name") or ""))
                if not mm:
                    continue
                pares_hnd_goles.append(("local" if otid == 1714 else "visita", float(mm.group(1)), _op(o)))
        elif tid in ALTENAR_TIPOS:
            cat = ALTENAR_TIPOS[tid]
            for o in osels:
                otid = o.get("typeId")
                if otid not in (12, 13):
                    continue
                sv_raw = str(o.get("sv") or m.get("sv") or "").split("|", 1)[0]
                linea = _linea_media(sv_raw)
                if not linea:
                    mm = _MAS_MENOS.match(str(o.get("name") or "").strip())
                    if mm:
                        linea = f"{mm.group(2)}.5"
                if linea:
                    pares_por_cat.setdefault(cat, {}).setdefault(linea, {})["mas" if otid == 12 else "menos"] = _op(o)

    for cat, por_lin in pares_por_cat.items():
        for linea, d in por_lin.items():
            if "mas" in d and "menos" in d:
                t = [d["mas"], d["menos"]]
                mercados[f"{cat} {linea}"] = {"cuotas": [x[0] for x in t], "base": [x[1] for x in t], "boost": [x[2] for x in t]}
    if pares_hnd_goles:
        _poner_handicaps(mercados, "goles", pares_hnd_goles)

    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    eid = ev.get("id")
    url = _ALTENAR_CASAS[casa][1].format(eid=eid) if eid and casa in _ALTENAR_CASAS else ""
    return {"local": local, "visita": visita, "fecha": fecha, "hora": hora, "url": url, "mercados": mercados}


def _altenar_champs(casa, ligas):
    """Resuelve los champIds positivos de fútbol en Altenar para las ligas activas."""
    cache = _altenar_menu_cache.get(casa)
    if not cache or time.time() - cache["ts"] > 600:
        menu = _altenar_get(casa, "GetSportMenu?period=0")
        _altenar_menu_cache[casa] = {"ts": time.time(), "menu": menu}
    menu = _altenar_menu_cache[casa]["menu"]
    foot = next((s for s in (menu.get("sports") or []) if s.get("id") == 66), None)
    if not foot:
        return [], set()

    cats = {c["id"]: c for c in (menu.get("categories") or [])}
    champs = {c["id"]: c for c in (menu.get("champs") or [])}
    todos_ch = []
    for cid in foot.get("catIds") or []:
        cat = cats.get(cid) or {}
        cname = (cat.get("name") or "").strip().lower()
        if "(a)" in cname or _EXCLUIR_LIGA.search(cname):
            continue
        for chid in cat.get("champIds") or []:
            if not isinstance(chid, int) or chid <= 0:
                continue
            ch = champs.get(chid) or {}
            chname = (ch.get("name") or "").strip().lower()
            if chname and not _EXCLUIR_LIGA.search(chname):
                todos_ch.append((cname, chname, chid))

    elegidos, vacias = [], set()
    vistos = set()
    for nombre, _ in ligas:
        regla = _ALTENAR_LIGAS.get(nombre)
        if not regla:
            continue
        cat_kws, ch_kws = regla
        hits = []
        for cname, chname, chid in todos_ch:
            if any(k in cname for k in cat_kws) and (not ch_kws or any(k in chname for k in ch_kws)):
                # Evitar que "LaLiga" capture "LaLiga 2" o "Bundesliga" capture "2. Bundesliga"
                if nombre == "LaLiga" and "2" in chname:
                    continue
                if nombre == "Bundesliga" and ("2." in chname or "3ª" in chname or "austria" in cname):
                    continue
                if nombre == "Premier" and "inglaterra" not in cname and "england" not in cname:
                    continue
                if chid not in vistos:
                    vistos.add(chid)
                    hits.append((nombre, chid))
        if not hits:
            vacias.add(nombre)
        elegidos.extend(hits)
    return elegidos, vacias


def _altenar_lista(casa, ligas, ahora=None):
    """Trae la lista de eventos pre-partido en lotes de 12 champIds y guarda cuotas básicas al instante."""
    ahora = ahora or time.time()
    elegidos, vacias = _altenar_champs(casa, ligas)
    if not elegidos:
        return [], vacias
    por_chid = {chid: nombre for nombre, chid in elegidos}
    chids = [chid for _, chid in elegidos]
    lotes = [chids[i:i + 12] for i in range(0, len(chids), 12)]

    def traer(lote):
        s_ids = ",".join(str(x) for x in lote)
        return _altenar_get(casa, f"GetEvents?sportId=66&champIds={s_ids}&eventCount=100")

    eventos = {}
    basicos = []
    con_datos = set()
    with ThreadPoolExecutor(max_workers=3) as ex:
        for res in ex.map(traer, lotes):
            comp_map = {c["id"]: c.get("name") for c in (res.get("competitors") or []) if isinstance(c, dict)}
            mkt_map = {m["id"]: m for m in (res.get("markets") or []) if isinstance(m, dict)}
            odds_all = res.get("odds") or []
            for e in res.get("events") or []:
                eid = e.get("id")
                if not eid:
                    continue
                ts = _ts_iso(e.get("startDate"))
                if ts and ts <= ahora + 60:
                    continue
                cids = e.get("competitorIds") or []
                if len(cids) >= 2 and cids[0] in comp_map and cids[1] in comp_map:
                    e = {**e, "competitors": [{"id": cids[0], "name": comp_map[cids[0]]},
                                              {"id": cids[1], "name": comp_map[cids[1]]}]}
                eventos[eid] = e
                nom_l = por_chid.get(e.get("champId"))
                if nom_l:
                    con_datos.add(nom_l)
                ev_mkts = [mkt_map[mid] for mid in (e.get("marketIds") or []) if mid in mkt_map]
                p = parsear_altenar(casa, e, ev_mkts, odds_all, competitors_map=comp_map, ahora=ahora)
                if p:
                    basicos.append(p)

    if basicos:
        buscador.guardar(casa, basicos)
    for nombre, _ in ligas:
        if nombre in _ALTENAR_LIGAS and nombre not in con_datos:
            vacias.add(nombre)
    return list(eventos.values()), vacias


def _altenar_detalles(casa, eventos, ahora=None, hilos=3, pausa=0.04):
    """Trae GetEventDetails (todos los mercados, estadísticas, 1.er tiempo y boosts) en Altenar."""
    if not eventos:
        return []
    ahora = ahora or time.time()

    def uno(ev):
        eid = ev.get("id")
        if not eid:
            return None
        if pausa:
            time.sleep(random.uniform(pausa * 0.5, pausa * 1.5))
        try:
            det = _altenar_get(casa, f"GetEventDetails?eventId={eid}")
            mkts = (det.get("markets") or []) + (det.get("childMarkets") or [])
            return parsear_altenar(casa, det, mkts, det.get("odds") or [], boosts_raw=det.get("boosts"), ahora=ahora)
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with ThreadPoolExecutor(max_workers=hilos) as ex:
        for i in range(0, len(eventos), 15):
            leidos = [x for x in ex.map(uno, eventos[i:i + 15]) if x]
            if leidos:
                buscador.guardar(casa, leidos)
                salida.extend(leidos)
    return salida


# ---------------- 6. OTROS DEPORTES: UFC/BOXEO ("ufc-box") y BÁSQUET ("basquet") ----------------

_HORIZONTE_PELEA = 14 * 86400   # UFC y Boxeo anuncian carteleras con 1-2 semanas de anticipación
_HORIZONTE_BASQUET = 5 * 86400
_BASURA_PELEA = ("special", "especial", "alternativ", "virtual", "esport", "cyber", "simulat")
_BASURA_BASQUET = (
    "special", "especial", "alternativ", "virtual", "esport", "cyber", "simulat",
    "3x3", "femenin", "women", "mujeres", "wnba", "u18", "u19", "u20", "u21", "u23", "sub-", "sub ",
)


def _limpiar_peleador(nombre):
    s = (nombre or "").strip()
    if s.count(",") == 1:
        a, b = [x.strip() for x in s.split(",", 1)]
        if a and b:
            return f"{b} {a}"
    return s


def _norm_txt(texto):
    s = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _es_excluido(texto, palabras):
    t = _norm_txt(texto)
    return any(p in t for p in palabras)


# --- 6A. UFC Y BOXEO ("ufc-box"): pelea (2 vías), 1x2 (3 vías), asaltos total N.5 ---

def parsear_betano_ufc_box(ev, ahora=None):
    ahora = ahora or time.time()
    if ev.get("liveNow"):
        return None
    st_ms = ev.get("startTime")
    ts = st_ms / 1000.0 if isinstance(st_ms, (int, float)) and st_ms > 1e12 else 0
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_PELEA:
        return None
    parts = ev.get("participants") or []
    if len(parts) < 2:
        return None
    local = _limpiar_peleador(parts[0].get("name"))
    visita = _limpiar_peleador(parts[1].get("name"))
    if not local or not visita:
        return None

    mercados = {}
    asaltos_pares = []
    for m in ev.get("markets") or []:
        t = (m.get("type") or "").upper()
        sels = [s for s in (m.get("selections") or []) if float(s.get("price") or 0) > 1.0]
        if t in ("H2HT", "HTOH") and len(sels) == 2 and "pelea" not in mercados:
            mercados["pelea"] = {"cuotas": [float(sels[0]["price"]), float(sels[1]["price"])]}
        elif t == "MRES" and len(sels) == 3 and "1x2" not in mercados:
            mercados["1x2"] = {"cuotas": [float(sels[0]["price"]), float(sels[1]["price"]), float(sels[2]["price"])]}
        elif _norm_txt(m.get("name") or "").startswith("forma del triunfo"):
            for s in sels:             # el empate, para cubrirlo aparte
                if _norm_txt(s.get("name") or "").startswith("empate"):
                    mercados["empate"] = {"cuotas": [max([float(s["price"]), *mercados.get("empate", {}).get("cuotas", [])])]}
        elif t == "RDOU":
            for s in sels:
                lin = _linea_media(s.get("handicap") if s.get("handicap") is not None else m.get("handicap"))
                if lin is None:
                    continue
                nm = _norm_txt(s.get("name") or "")
                lado = "mas" if ("mas" in nm or "over" in nm) else ("menos" if ("menos" in nm or "under" in nm) else None)
                if lado:
                    asaltos_pares.append((lado, lin, float(s["price"])))
    _poner_mas_menos(mercados, "asaltos total", asaltos_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    url = ev.get("url") or ""
    if url and not url.startswith("http"):
        url = "https://www.betano.pe" + url
    return {"deporte": "ufc-box", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url, "mercados": mercados}


def _betano_ufc_box(ahora=None, max_ev=60):
    ahora = ahora or time.time()
    rutas_liga = []
    for sport_path in ("/api/sport/mma/", "/api/sport/boxeo/"):
        try:
            d = _pool.json("www.betano.pe", sport_path)
            for rg in (d.get("data") or {}).get("regionGroups") or []:
                for reg in rg.get("regions") or []:
                    for lg in reg.get("leagues") or []:
                        u = lg.get("url") or ""
                        nm = f"{reg.get('name', '')} {lg.get('name', '')}"
                        if u and not _es_excluido(nm, _BASURA_PELEA) and u not in rutas_liga:
                            rutas_liga.append(u)
        except ErrorHttp:
            raise
        except Exception:
            continue

    vistos, eventos = set(), []
    for u in rutas_liga[:12]:
        try:
            d = _pool.json("www.betano.pe", "/api" + u)
            for b in (d.get("data") or {}).get("blocks") or []:
                for e in b.get("events") or []:
                    eid = e.get("id")
                    st_ms = e.get("startTime") or 0
                    ts = st_ms / 1000.0 if st_ms > 1e12 else 0
                    if eid and eid not in vistos and not e.get("liveNow") and ahora + 60 < ts <= ahora + _HORIZONTE_PELEA:
                        vistos.add(eid)
                        eventos.append(e)
        except ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: e.get("startTime") or 0)
    eventos = eventos[:max_ev]

    def uno(ev):
        u = ev.get("url") or ""
        if not u:
            return None
        try:
            time.sleep(0.04)
            det = _pool.json("www.betano.pe", f"/api{u}?tab=all")
            ev_full = (det.get("data") or {}).get("event") or ev
            return parsear_betano_ufc_box(ev_full, ahora=ahora)
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        for res in ex.map(uno, eventos):
            if res:
                salida.append(res)
    return salida


def parsear_betsson_ufc_box(eventos, mercados_raw, selecciones_raw, ahora=None):
    ahora = ahora or time.time()
    sels_por_mkt = {}
    for s in selecciones_raw:
        if s.get("status") == "Open" and float(s.get("odds") or 0) > 1.0:
            sels_por_mkt.setdefault(s.get("marketId"), []).append(s)
    mkts_por_ev = {}
    for m in mercados_raw:
        if m.get("status") == "Open":
            mkts_por_ev.setdefault(m.get("eventId"), []).append(m)

    salida = []
    for ev in eventos:
        if ev.get("phase") != "Prematch":
            continue
        ts = _ts_iso(ev.get("startDate"))
        if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_PELEA:
            continue
        parts = sorted(ev.get("participants") or [], key=lambda p: p.get("sortOrder", 0))
        if len(parts) < 2:
            continue
        local = _limpiar_peleador(parts[0].get("label"))
        visita = _limpiar_peleador(parts[1].get("label"))
        if not local or not visita:
            continue

        mercados = {}
        asaltos_pares = []
        for m in mkts_por_ev.get(ev["id"], []):
            tid = m.get("marketTemplateId")
            sels = sels_por_mkt.get(m["id"], [])
            if not sels:
                continue
            por = {s.get("selectionTemplateId"): float(s["odds"]) for s in sels}
            if tid == "MW2W" and "HOME" in por and "AWAY" in por and "pelea" not in mercados:
                mercados["pelea"] = {"cuotas": [por["HOME"], por["AWAY"]]}
            elif tid == "MW3W" and all(k in por for k in ("HOME", "DRAW", "AWAY")) and "1x2" not in mercados:
                mercados["1x2"] = {"cuotas": [por["HOME"], por["DRAW"], por["AWAY"]]}
            elif tid == "ROU":
                for s in sels:
                    st_id = s.get("selectionTemplateId")
                    if st_id not in ("OVER", "UNDER"):
                        continue
                    mm = re.search(r"(\d+(?:\.\d+)?)", str(s.get("label") or ""))
                    if not mm:
                        continue
                    lin = _linea_media(float(mm.group(1)))
                    if lin is not None:
                        asaltos_pares.append(("mas" if st_id == "OVER" else "menos", lin, float(s["odds"])))
        _poner_mas_menos(mercados, "asaltos total", asaltos_pares)
        if not mercados:
            continue
        fecha, hora = _fecha_hora(ts)
        slug = (ev.get("slug") or "").lstrip("/")
        url = f"https://www.betsson.pe/es/apuestas-deportivas/{slug}" if slug else "https://www.betsson.pe/es/apuestas-deportivas"
        salida.append({"deporte": "ufc-box", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
                       "url": url, "mercados": mercados})
    return salida


def _betsson_ufc_box(ahora=None, max_ev=60):
    ahora = ahora or time.time()
    eventos = []
    vistos = set()
    for cid in (53, 30):  # 53 = MMA, 30 = Box
        try:
            comps = _betsson.pedir_json(f"/api/sb/v1/competitions?categoryIds={cid}")
            sub_ids = [str(c["id"]) for c in (comps or [])
                       if c.get("id") and not _es_excluido(c.get("label") or "", _BASURA_PELEA)]
            if not sub_ids:
                continue
            q = (f"/api/sb/v1/widgets/events-table-mini/v1?categoryIds={cid}"
                 f"&subcategoryIds={','.join(sub_ids[:18])}&eventPhase=Prematch&maxMarketCount=1&page=1&pageSize=40")
            evd = _betsson.pedir_json(q)
            for e in (evd.get("data") or {}).get("events") or []:
                eid = e.get("id")
                ts = _ts_iso(e.get("startDate"))
                if eid and eid not in vistos and ahora + 60 < ts <= ahora + _HORIZONTE_PELEA:
                    vistos.add(eid)
                    eventos.append(e)
        except ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: _ts_iso(e.get("startDate")))
    eventos = eventos[:max_ev]
    mkts_all, sels_all = [], []
    for i in range(0, len(eventos), 20):
        lote = eventos[i:i + 20]
        eids = ",".join(e["id"] for e in lote)
        try:
            ml = _betsson.pedir_json(f"/api/sb/v1/widgets/market-list/v1?eventIds={eids}&marketTemplateIds=MW2W,MW3W,ROU")
            md = ml.get("data") or {}
            mkts_all.extend(md.get("markets") or [])
            sels_all.extend(md.get("selections") or [])
        except ErrorHttp:
            raise
        except Exception:
            continue
    return parsear_betsson_ufc_box(eventos, mkts_all, sels_all, ahora=ahora)


def parsear_1xbet_ufc_box(ev, ahora=None):
    ahora = ahora or time.time()
    ts = ev.get("S") or 0
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_PELEA:
        return None
    local = _limpiar_peleador(ev.get("O1"))
    visita = _limpiar_peleador(ev.get("O2"))
    if not local or not visita:
        return None

    mercados = {}
    asaltos_pares = []
    for g in ev.get("GE") or []:
        gid = g.get("G")
        flat = [x for arr in (g.get("E") or []) for x in arr if isinstance(x, dict) and float(x.get("C") or 0) > 1.0]
        if gid == 8389 and "pelea" not in mercados:
            # 2 vías: ganador de la pelea (empate devuelve apuesta)
            por = {x.get("T"): float(x["C"]) for x in flat}
            if 7736 in por and 7737 in por:
                mercados["pelea"] = {"cuotas": [por[7736], por[7737]]}
        elif gid == 1 and "1x2" not in mercados:
            # 3 vías: 1X2 (empate se paga)
            por = {x.get("T"): float(x["C"]) for x in flat}
            if 1 in por and 2 in por and 3 in por:
                mercados["1x2"] = {"cuotas": [por[1], por[2], por[3]]}
        elif gid == 17:
            for x in flat:
                lin = _linea_media(x.get("P"))
                if lin is None:
                    continue
                if x.get("T") == 9:
                    asaltos_pares.append(("mas", lin, float(x["C"])))
                elif x.get("T") == 10:
                    asaltos_pares.append(("menos", lin, float(x["C"])))
    _poner_mas_menos(mercados, "asaltos total", asaltos_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    eid = ev.get("I")
    url = f"https://pe.1xbet.com/es/line/ufc/{eid}" if eid else "https://pe.1xbet.com/es/line"
    return {"deporte": "ufc-box", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url, "mercados": mercados}


def _1xbet_ufc_box(ahora=None, max_ev=60):
    ahora = ahora or time.time()
    eventos, vistos = [], set()
    for sp_id in (189, 56, 9):  # 189=UFC, 56=Artes marciales/MMA, 9=Boxeo
        try:
            d = _pool.json("pe.1xbet.com",
                           f"/service-api/LineFeed/Get1x2_VZip?sports={sp_id}&count=50&lng=es&mode=4&country=142&getEmpty=true")
            for e in d.get("Value") or []:
                eid = e.get("I")
                ts = e.get("S") or 0
                if not eid or eid in vistos or not (ahora + 60 < ts <= ahora + _HORIZONTE_PELEA):
                    continue
                if _es_excluido(f"{e.get('L', '')} {e.get('O1', '')} {e.get('O2', '')}", _BASURA_PELEA):
                    continue
                vistos.add(eid)
                eventos.append(e)
        except ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: e.get("S") or 0)
    eventos = eventos[:max_ev]

    def uno(ev):
        try:
            time.sleep(0.22)
            det = _pool.json("pe.1xbet.com",
                             f"/service-api/LineFeed/GetGameZip?id={ev['I']}&lng=es&isSubGames=false&GroupEvents=true&countevents=250&grMode=4")
            val = det.get("Value")
            return parsear_1xbet_ufc_box(val, ahora=ahora) if isinstance(val, dict) else None
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with _1xbet_lock:
        for ev in eventos:
            res = uno(ev)
            if res:
                salida.append(res)
    return salida


def parsear_altenar_ufc_box(casa, ev, mercados_raw, odds_raw, competitors_map=None, ahora=None):
    ahora = ahora or time.time()
    ts = _ts_iso(ev.get("startDate"))
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_PELEA:
        return None
    local, visita = _altenar_equipos(ev, competitors_map)
    local, visita = _limpiar_peleador(local), _limpiar_peleador(visita)
    if not local or not visita:
        return None

    omap = {o["id"]: o for o in (odds_raw or []) if o.get("id") is not None and float(o.get("price") or 0) > 1.0}
    mercados = {}
    asaltos_pares = []
    for m in mercados_raw or []:
        tid = m.get("typeId")
        oids = list(m.get("oddIds") or []) + [i for row in (m.get("desktopOddIds") or []) for i in row]
        sels = [omap[i] for i in oids if i in omap and omap[i].get("oddStatus", 0) == 0]
        if not sels:
            continue
        if tid == 186 and "pelea" not in mercados:
            por = {o.get("typeId"): float(o["price"]) for o in sels}
            if 1 in por and 3 in por:
                mercados["pelea"] = {"cuotas": [por[1], por[3]]}
        elif tid == 1 and "1x2" not in mercados:
            por = {o.get("typeId"): float(o["price"]) for o in sels}
            if 1 in por and 2 in por and 3 in por:
                mercados["1x2"] = {"cuotas": [por[1], por[2], por[3]]}
        elif tid == 18:
            for o in sels:
                lin = _linea_media(o.get("sv") or m.get("sv"))
                if lin is None:
                    continue
                if o.get("typeId") == 12:
                    asaltos_pares.append(("mas", lin, float(o["price"])))
                elif o.get("typeId") == 13:
                    asaltos_pares.append(("menos", lin, float(o["price"])))
    _poner_mas_menos(mercados, "asaltos total", asaltos_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    _, url_tpl = _ALTENAR_CASAS[casa]
    return {"deporte": "ufc-box", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url_tpl.format(eid=ev["id"]), "mercados": mercados}


def _altenar_equipos(ev, competitors_map=None):
    cids = ev.get("competitorIds") or []
    cmap = competitors_map or {}
    if len(cids) >= 2 and cids[0] in cmap and cids[1] in cmap:
        return cmap[cids[0]], cmap[cids[1]]
    nm = ev.get("name") or ""
    for sep in (" vs. ", " vs ", " - "):
        if sep in nm:
            a, b = nm.split(sep, 1)
            return a.strip(), b.strip()
    return "", ""


def _doradobet_ufc_box(ahora=None, max_ev=60):
    ahora = ahora or time.time()
    menu = _altenar_get("doradobet", "GetSportMenu?period=0")
    champ_ids = []
    for sp_id in (84, 71):  # 84=MMA, 71=Boxeo
        sp_obj = next((s for s in (menu.get("sports") or []) if s.get("id") == sp_id), {})
        cat_ids = set(sp_obj.get("catIds") or [])
        for cat in menu.get("categories") or []:
            if cat.get("id") in cat_ids:
                champ_ids.extend(cat.get("champIds") or [])
    if not champ_ids:
        return []

    eventos, vistos, cmap = [], set(), {}
    for i in range(0, len(champ_ids), 8):
        qs = "&".join(f"champIds={c}" for c in champ_ids[i:i + 8])
        try:
            evd = _altenar_get("doradobet", f"GetEventsByChamp?{qs}")
            for comp in evd.get("competitors") or []:
                if comp.get("id") is not None and comp.get("name"):
                    cmap[comp["id"]] = comp["name"]
            for e in evd.get("events") or []:
                eid = e.get("id")
                ts = _ts_iso(e.get("startDate"))
                if eid and eid not in vistos and ahora + 60 < ts <= ahora + _HORIZONTE_PELEA:
                    if not _es_excluido(e.get("name") or "", _BASURA_PELEA):
                        vistos.add(eid)
                        eventos.append(e)
        except ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: _ts_iso(e.get("startDate")))
    eventos = eventos[:max_ev]

    def uno(ev):
        try:
            time.sleep(0.04)
            det = _altenar_get("doradobet", f"GetEventDetails?eventId={ev['id']}")
            lcmap = dict(cmap)
            for comp in det.get("competitors") or []:
                if comp.get("id") is not None and comp.get("name"):
                    lcmap[comp["id"]] = comp["name"]
            return parsear_altenar_ufc_box("doradobet", ev, det.get("markets"), det.get("odds"), lcmap, ahora=ahora)
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        for res in ex.map(uno, eventos):
            if res:
                salida.append(res)
    return salida


def parsear_stake_ufc_box(fix, sport_slug, cat_slug, tourn_slug, ahora=None, boosts=None):
    ahora = ahora or time.time()
    data = fix.get("data") or {}
    ts = _ts_rfc(data.get("startTime")) or _ts_iso(data.get("startTime"))
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_PELEA:
        return None
    teams = data.get("teams") or []
    local = next((_limpiar_peleador(t.get("name")) for t in teams if t.get("qualifier") == "home"), "")
    visita = next((_limpiar_peleador(t.get("name")) for t in teams if t.get("qualifier") == "away"), "")
    if not local or not visita:
        return None

    mercados = {}
    asaltos_pares = []
    for g in fix.get("groups") or []:
        for tpl in g.get("templates") or []:
            for mk in tpl.get("markets") or []:
                if mk.get("status") != "active":
                    continue
                eid = str(mk.get("extId") or "")
                outs = [o for o in (mk.get("outcomes") or []) if o.get("active") and float(o.get("odds") or 0) > 1.0]
                if eid == "186" and len(outs) == 2 and "pelea" not in mercados:
                    t = []
                    for o in outs:
                        base = float(o["odds"])
                        regla = (boosts or {}).get(o.get("id"))
                        mejor, es_b = aplicar_boost_stake(base, regla)
                        tope, pago_max = _limites_boost_stake(regla) if es_b else (None, None)
                        t.append((mejor, base, es_b, tope, pago_max))
                    mercados["pelea"] = _mkt_stake(t)
                elif eid == "1" and len(outs) == 3 and "1x2" not in mercados:
                    mercados["1x2"] = {"cuotas": [float(outs[0]["odds"]), float(outs[1]["odds"]), float(outs[2]["odds"])]}
                elif eid == "18":
                    m_sp = re.search(r"total=(\d+(?:\.\d+)?)", str(mk.get("specifiers") or ""))
                    lin = _linea_media(float(m_sp.group(1))) if m_sp else None
                    if lin is None:
                        continue
                    for o in outs:
                        nm = _norm_txt(o.get("name") or "")
                        if "mas" in nm or "over" in nm:
                            asaltos_pares.append(("mas", lin, float(o["odds"])))
                        elif "menos" in nm or "under" in nm:
                            asaltos_pares.append(("menos", lin, float(o["odds"])))
    _poner_mas_menos(mercados, "asaltos total", asaltos_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    fslug = fix.get("slug") or ""
    url = f"https://stake.pe/sports/{sport_slug}/{cat_slug}/{tourn_slug}/{fslug}" if fslug else "https://stake.pe/sports"
    return {"deporte": "ufc-box", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url, "mercados": mercados}


def _stake_ufc_box(ahora=None):
    ahora = ahora or time.time()
    q = """query($sport: String!) {
      slugSport(sport: $sport) {
        categoryList(type: active, limit: 15) {
          slug name
          tournamentList(type: active, limit: 15) {
            slug name
            fixtureList(type: active, limit: 25) {
              id name slug
              data { ... on SportFixtureDataMatch { startTime teams { name qualifier } } }
              groups(groups: ["main"]) {
                templates(includeEmpty: false) {
                  extId
                  markets { status specifiers extId outcomes { id name odds active } }
                }
              }
            }
          }
        }
      }
    }"""
    salida = []
    boosts = _stake_potenciadores()
    for sport_slug in ("mma", "boxing"):
        try:
            res = _stake_gql(q, {"sport": sport_slug})
            cats = ((res.get("data") or {}).get("slugSport") or {}).get("categoryList") or []
            for c in cats:
                for t in c.get("tournamentList") or []:
                    if _es_excluido(f"{c.get('name', '')} {t.get('name', '')}", _BASURA_PELEA):
                        continue
                    for fx in t.get("fixtureList") or []:
                        p = parsear_stake_ufc_box(fx, sport_slug, c.get("slug", ""), t.get("slug", ""), ahora=ahora, boosts=boosts)
                        if p:
                            salida.append(p)
        except ErrorHttp:
            raise
        except Exception:
            continue
    return salida


def leer_ufc_box(ahora=None, guardar=True, rapido=False):
    """Lee UFC y Boxeo en paralelo en Betano, Betsson, 1xBet, DoradoBet y Stake."""
    ahora = ahora or time.time()
    lim = 22 if rapido else 60
    lim_xb = 12 if rapido else 24
    tareas = {
        "betano": lambda ahora=ahora: _betano_ufc_box(ahora=ahora, max_ev=lim),
        "betsson": lambda ahora=ahora: _betsson_ufc_box(ahora=ahora, max_ev=lim),
        "doradobet": lambda ahora=ahora: _doradobet_ufc_box(ahora=ahora, max_ev=lim),
        "stake": _stake_ufc_box,
    }
    if not rapido or (ahora - _1xbet_otros_ts["ufc-box"] >= _1XBET_CADA_OTROS):
        def _xb_u(ahora=ahora):
            _1xbet_otros_ts["ufc-box"] = ahora
            return _1xbet_ufc_box(ahora=ahora, max_ev=lim_xb)
        tareas["1xbet"] = _xb_u
    resultados = {}

    def correr(casa, fn):
        if _bloqueada(casa, ahora):
            return casa, []
        try:
            lista = fn(ahora=ahora)
            if guardar and lista:
                buscador.guardar(casa, lista)
            return casa, lista
        except ErrorHttp as e:
            _marcar_error(casa, e, time.time())
            return casa, []
        except Exception as e:
            print(f"ufc-box {casa}:", type(e).__name__, e, flush=True)
            return casa, []

    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(correr, c, fn) for c, fn in tareas.items()]
        for f in futs:
            c, lista = f.result()
            resultados[c] = lista
    return resultados


# --- 6B. BÁSQUET ("basquet"): ganador (2 vías OT), 1x2 (3 vías reg.), puntos total/local/visita N.5, hnd puntos ±N.5 ---

_LINEA_PTS_5 = re.compile(r"^\d{1,3}\.5$")
_PRIORIDAD_BASQUET = ("nba", "eurolig", "euroleague", "eurocop", "eurocup", "acb", "ncaa", "bbl", "lnb", "serie a", "nbl", "adriat", "bsl", "cba")


def _linea_media_pts(valor):
    if isinstance(valor, (int, float)):
        f = float(valor)
        if 0 < f < 400 and abs((f - 0.5) - round(f - 0.5)) < 1e-6:
            return f"{int(round(f - 0.5))}.5"
        return ""
    s = str(valor or "").strip().replace(",", ".")
    return s if _LINEA_PTS_5.match(s) else ""


def _prio_basquet(nombre):
    t = _norm_txt(nombre)
    for i, kw in enumerate(_PRIORIDAD_BASQUET):
        if kw in t:
            return i
    return 99


def parsear_betano_basquet(ev, ahora=None):
    ahora = ahora or time.time()
    if ev.get("liveNow"):
        return None
    st_ms = ev.get("startTime")
    ts = st_ms / 1000.0 if isinstance(st_ms, (int, float)) and st_ms > 1e12 else 0
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_BASQUET:
        return None
    parts = ev.get("participants") or []
    if len(parts) < 2:
        return None
    local = (parts[0].get("name") or "").strip()
    visita = (parts[1].get("name") or "").strip()
    if not local or not visita:
        return None

    mercados = {}
    tot_pares, loc_pares, vis_pares, hnd_pares = [], [], [], []
    for m in ev.get("markets") or []:
        t = (m.get("type") or "").upper()
        sels = [s for s in (m.get("selections") or []) if float(s.get("price") or 0) > 1.0]
        if t == "H2HT" and len(sels) == 2 and "ganador" not in mercados:
            mercados["ganador"] = {"cuotas": [float(sels[0]["price"]), float(sels[1]["price"])]}
        elif t == "ARD1" and len(sels) == 3 and "1x2" not in mercados:
            mercados["1x2"] = {"cuotas": [float(sels[0]["price"]), float(sels[1]["price"]), float(sels[2]["price"])]}
        elif t == "FTPO":
            rows = (m.get("tableLayout") or {}).get("rows") or []
            for row in rows:
                for gs in row.get("groupSelections") or []:
                    for s in gs.get("selections") or []:
                        c = float(s.get("price") or 0)
                        lin = _linea_media_pts(s.get("handicap"))
                        if c > 1.0 and lin:
                            nm = _norm_txt(s.get("name") or "")
                            lado = "mas" if ("mas" in nm or "over" in nm or s.get("columnIndex") == 0) else "menos"
                            tot_pares.append((lado, lin, c))
            for s in sels:
                lin = _linea_media_pts(s.get("handicap") if s.get("handicap") is not None else m.get("handicap"))
                if lin:
                    nm = _norm_txt(s.get("name") or "")
                    lado = "mas" if ("mas" in nm or "over" in nm) else ("menos" if ("menos" in nm or "under" in nm) else None)
                    if lado:
                        tot_pares.append((lado, lin, float(s["price"])))
        elif t in ("OUHO", "OUAO"):
            dest = loc_pares if t == "OUHO" else vis_pares
            for s in sels:
                lin = _linea_media_pts(s.get("handicap") if s.get("handicap") is not None else m.get("handicap"))
                if lin:
                    nm = _norm_txt(s.get("name") or "")
                    lado = "mas" if ("mas" in nm or "over" in nm) else ("menos" if ("menos" in nm or "under" in nm) else None)
                    if lado:
                        dest.append((lado, lin, float(s["price"])))
        elif t == "FHOT":
            rows = (m.get("tableLayout") or {}).get("rows") or []
            for row in rows:
                for gs in row.get("groupSelections") or []:
                    gsels = [s for s in (gs.get("selections") or []) if float(s.get("price") or 0) > 1.0]
                    if len(gsels) == 2:
                        s0, s1 = sorted(gsels, key=lambda x: x.get("columnIndex", 0))
                        h0, h1 = s0.get("handicap"), s1.get("handicap")
                        if h0 is not None and h1 is not None:
                            hnd_pares.append(("local", float(h0), float(s0["price"])))
                            hnd_pares.append(("visita", float(h1), float(s1["price"])))

    _poner_mas_menos(mercados, "puntos total", tot_pares)
    _poner_mas_menos(mercados, "puntos local", loc_pares)
    _poner_mas_menos(mercados, "puntos visita", vis_pares)
    _poner_handicaps(mercados, "puntos", hnd_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    url = ev.get("url") or ""
    if url and not url.startswith("http"):
        url = "https://www.betano.pe" + url
    return {"deporte": "basquet", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url, "mercados": mercados}


def _betano_basquet(ahora=None, max_ev=50):
    ahora = ahora or time.time()
    ligas_url = []
    try:
        d = _pool.json("www.betano.pe", "/api/sport/basquetbol/")
        for rg in (d.get("data") or {}).get("regionGroups") or []:
            for reg in rg.get("regions") or []:
                for lg in reg.get("leagues") or []:
                    u = lg.get("url") or ""
                    nm = f"{reg.get('name', '')} {lg.get('name', '')}"
                    if u and not _es_excluido(nm, _BASURA_BASQUET):
                        ligas_url.append((_prio_basquet(nm), u))
    except ErrorHttp:
        raise
    except Exception:
        return []

    ligas_url.sort(key=lambda x: x[0])
    vistos_u, urls_ok = set(), []
    for _, u in ligas_url:
        if u not in vistos_u:
            vistos_u.add(u)
            urls_ok.append(u)

    vistos, eventos = set(), []
    for u in urls_ok[:14]:
        try:
            d = _pool.json("www.betano.pe", "/api" + u)
            for b in (d.get("data") or {}).get("blocks") or []:
                for e in b.get("events") or []:
                    eid = e.get("id")
                    st_ms = e.get("startTime") or 0
                    ts = st_ms / 1000.0 if st_ms > 1e12 else 0
                    if eid and eid not in vistos and not e.get("liveNow") and ahora + 60 < ts <= ahora + _HORIZONTE_BASQUET:
                        vistos.add(eid)
                        eventos.append(e)
        except ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: e.get("startTime") or 0)
    eventos = eventos[:max_ev]

    def uno(ev):
        u = ev.get("url") or ""
        if not u:
            return None
        try:
            time.sleep(0.04)
            det = _pool.json("www.betano.pe", f"/api{u}?tab=all")
            ev_full = (det.get("data") or {}).get("event") or ev
            return parsear_betano_basquet(ev_full, ahora=ahora)
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        for res in ex.map(uno, eventos):
            if res:
                salida.append(res)
    return salida


def parsear_betsson_basquet(eventos, mercados_raw, selecciones_raw, ahora=None):
    ahora = ahora or time.time()
    sels_por_mkt = {}
    for s in selecciones_raw:
        if s.get("status") == "Open" and float(s.get("odds") or 0) > 1.0:
            sels_por_mkt.setdefault(s.get("marketId"), []).append(s)
    mkts_por_ev = {}
    for m in mercados_raw:
        if m.get("status") == "Open":
            mkts_por_ev.setdefault(m.get("eventId"), []).append(m)

    salida = []
    for ev in eventos:
        if ev.get("phase") != "Prematch":
            continue
        ts = _ts_iso(ev.get("startDate"))
        if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_BASQUET:
            continue
        parts = sorted(ev.get("participants") or [], key=lambda p: p.get("sortOrder", 0))
        if len(parts) < 2:
            continue
        local = (parts[0].get("label") or "").strip()
        visita = (parts[1].get("label") or "").strip()
        if not local or not visita:
            continue

        mercados = {}
        tot_pares, loc_pares, vis_pares, hnd_pares = [], [], [], []
        for m in mkts_por_ev.get(ev["id"], []):
            tid = m.get("marketTemplateId")
            sels = sels_por_mkt.get(m["id"], [])
            if not sels:
                continue
            por = {s.get("selectionTemplateId"): float(s["odds"]) for s in sels}
            if tid == "MW2W" and "HOME" in por and "AWAY" in por and "ganador" not in mercados:
                mercados["ganador"] = {"cuotas": [por["HOME"], por["AWAY"]]}
            elif tid == "MW3W" and all(k in por for k in ("HOME", "DRAW", "AWAY")) and "1x2" not in mercados:
                mercados["1x2"] = {"cuotas": [por["HOME"], por["DRAW"], por["AWAY"]]}
            elif tid in ("PTSOUROLMID", "HTGIO", "ATGIO"):
                dest = tot_pares if tid == "PTSOUROLMID" else (loc_pares if tid == "HTGIO" else vis_pares)
                for s in sels:
                    st_id = s.get("selectionTemplateId")
                    if st_id not in ("OVER", "UNDER"):
                        continue
                    mm = re.search(r"(\d+(?:\.\d+)?)", str(s.get("label") or ""))
                    if not mm:
                        continue
                    lin = _linea_media_pts(float(mm.group(1)))
                    if lin:
                        dest.append(("mas" if st_id == "OVER" else "menos", lin, float(s["odds"])))
            elif tid == "2WHCPROLMID":
                for s in sels:
                    st_id = s.get("selectionTemplateId")
                    if st_id not in ("HANDICAPHOME", "HANDICAPAWAY"):
                        continue
                    mm = _PAREN_NUM.search(str(s.get("label") or ""))
                    if mm:
                        hnd_pares.append(("local" if st_id == "HANDICAPHOME" else "visita", float(mm.group(1)), float(s["odds"])))

        _poner_mas_menos(mercados, "puntos total", tot_pares)
        _poner_mas_menos(mercados, "puntos local", loc_pares)
        _poner_mas_menos(mercados, "puntos visita", vis_pares)
        _poner_handicaps(mercados, "puntos", hnd_pares)
        if not mercados:
            continue
        fecha, hora = _fecha_hora(ts)
        slug = (ev.get("slug") or "").lstrip("/")
        url = f"https://www.betsson.pe/es/apuestas-deportivas/{slug}" if slug else "https://www.betsson.pe/es/apuestas-deportivas"
        salida.append({"deporte": "basquet", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
                       "url": url, "mercados": mercados})
    return salida


def _betsson_basquet(ahora=None, max_ev=80):
    ahora = ahora or time.time()
    try:
        comps = _betsson.pedir_json("/api/sb/v1/competitions?categoryIds=4")
    except ErrorHttp:
        raise
    except Exception:
        return []
    subs = [(_prio_basquet(c.get("label") or ""), str(c["id"])) for c in (comps or [])
            if c.get("id") and not _es_excluido(c.get("label") or "", _BASURA_BASQUET)]
    subs.sort(key=lambda x: x[0])
    sub_ids = [sid for _, sid in subs[:36]]

    eventos, vistos = [], set()
    for i in range(0, len(sub_ids), 18):
        grupo = sub_ids[i:i + 18]
        try:
            q = (f"/api/sb/v1/widgets/events-table-mini/v1?categoryIds=4"
                 f"&subcategoryIds={','.join(grupo)}&eventPhase=Prematch&maxMarketCount=1&page=1&pageSize=60")
            evd = _betsson.pedir_json(q)
            for e in (evd.get("data") or {}).get("events") or []:
                eid = e.get("id")
                ts = _ts_iso(e.get("startDate"))
                if eid and eid not in vistos and ahora + 60 < ts <= ahora + _HORIZONTE_BASQUET:
                    vistos.add(eid)
                    eventos.append(e)
        except ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: _ts_iso(e.get("startDate")))
    eventos = eventos[:max_ev]
    mkts_all, sels_all = [], []
    tids = "MW2W,MW3W,PTSOUROLMID,HTGIO,ATGIO,2WHCPROLMID"
    for i in range(0, len(eventos), 20):
        lote = eventos[i:i + 20]
        eids = ",".join(e["id"] for e in lote)
        try:
            ml = _betsson.pedir_json(f"/api/sb/v1/widgets/market-list/v1?eventIds={eids}&marketTemplateIds={tids}")
            md = ml.get("data") or {}
            mkts_all.extend(md.get("markets") or [])
            sels_all.extend(md.get("selections") or [])
        except ErrorHttp:
            raise
        except Exception:
            continue
    return parsear_betsson_basquet(eventos, mkts_all, sels_all, ahora=ahora)


def parsear_1xbet_basquet(ev, ahora=None):
    ahora = ahora or time.time()
    ts = ev.get("S") or 0
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_BASQUET:
        return None
    local = (ev.get("O1") or "").strip()
    visita = (ev.get("O2") or "").strip()
    if not local or not visita:
        return None

    mercados = {}
    tot_pares, loc_pares, vis_pares, hnd_pares = [], [], [], []
    for g in ev.get("GE") or []:
        gid = g.get("G")
        flat = [x for arr in (g.get("E") or []) for x in arr if isinstance(x, dict) and float(x.get("C") or 0) > 1.0]
        if gid == 101 and "ganador" not in mercados:
            por = {x.get("T"): float(x["C"]) for x in flat}
            if 401 in por and 402 in por:
                mercados["ganador"] = {"cuotas": [por[401], por[402]]}
        elif gid == 2766 and "1x2" not in mercados:
            por = {x.get("T"): float(x["C"]) for x in flat}
            if 3653 in por and 3654 in por and 3655 in por:
                mercados["1x2"] = {"cuotas": [por[3653], por[3654], por[3655]]}
        elif gid == 17:
            for x in flat:
                lin = _linea_media_pts(x.get("P"))
                if lin:
                    if x.get("T") == 9:
                        tot_pares.append(("mas", lin, float(x["C"])))
                    elif x.get("T") == 10:
                        tot_pares.append(("menos", lin, float(x["C"])))
        elif gid == 15:
            for x in flat:
                lin = _linea_media_pts(x.get("P"))
                if lin:
                    if x.get("T") == 11:
                        loc_pares.append(("mas", lin, float(x["C"])))
                    elif x.get("T") == 12:
                        loc_pares.append(("menos", lin, float(x["C"])))
        elif gid == 62:
            for x in flat:
                lin = _linea_media_pts(x.get("P"))
                if lin:
                    if x.get("T") == 13:
                        vis_pares.append(("mas", lin, float(x["C"])))
                    elif x.get("T") == 14:
                        vis_pares.append(("menos", lin, float(x["C"])))
        elif gid == 2:
            for x in flat:
                p = x.get("P")
                if p is None:
                    continue
                if x.get("T") == 7:
                    hnd_pares.append(("local", float(p), float(x["C"])))
                elif x.get("T") == 8:
                    hnd_pares.append(("visita", float(p), float(x["C"])))

    _poner_mas_menos(mercados, "puntos total", tot_pares)
    _poner_mas_menos(mercados, "puntos local", loc_pares)
    _poner_mas_menos(mercados, "puntos visita", vis_pares)
    _poner_handicaps(mercados, "puntos", hnd_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    eid = ev.get("I")
    url = f"https://pe.1xbet.com/es/line/basketball/{eid}" if eid else "https://pe.1xbet.com/es/line/basketball"
    return {"deporte": "basquet", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url, "mercados": mercados}


def _1xbet_basquet(ahora=None, max_ev=55):
    ahora = ahora or time.time()
    try:
        ch = _pool.json("pe.1xbet.com", "/service-api/LineFeed/GetChampsZip?sport=3&lng=es&country=142")
    except ErrorHttp:
        raise
    except Exception:
        return []
    champs = [(_prio_basquet(c.get("L") or ""), c["LI"]) for c in (ch.get("Value") or [])
              if c.get("LI") and not _es_excluido(c.get("L") or "", _BASURA_BASQUET)]
    champs.sort(key=lambda x: x[0])
    cids = [cid for _, cid in champs[:8]]

    eventos, vistos = [], set()
    with _1xbet_lock:
        for cid in cids:
            time.sleep(0.15)
            try:
                d = _pool.json("pe.1xbet.com",
                               f"/service-api/LineFeed/Get1x2_VZip?sports=3&champs={cid}&count=40&lng=es&mode=4&country=142&getEmpty=true")
                for e in d.get("Value") or []:
                    eid = e.get("I")
                    ts = e.get("S") or 0
                    if eid and eid not in vistos and ahora + 60 < ts <= ahora + _HORIZONTE_BASQUET:
                        if not _es_excluido(f"{e.get('L', '')} {e.get('O1', '')} {e.get('O2', '')}", _BASURA_BASQUET):
                            vistos.add(eid)
                            eventos.append(e)
            except ErrorHttp:
                raise
            except Exception:
                continue

    eventos.sort(key=lambda e: (_prio_basquet(e.get("L") or ""), e.get("S") or 0))
    eventos = eventos[:max_ev]

    def uno(ev):
        try:
            time.sleep(0.22)
            det = _pool.json("pe.1xbet.com",
                             f"/service-api/LineFeed/GetGameZip?id={ev['I']}&lng=es&isSubGames=false&GroupEvents=true&countevents=250&grMode=4")
            val = det.get("Value")
            return parsear_1xbet_basquet(val, ahora=ahora) if isinstance(val, dict) else None
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with _1xbet_lock:
        for ev in eventos:
            res = uno(ev)
            if res:
                salida.append(res)
    return salida


def parsear_altenar_basquet(casa, ev, mercados_raw, odds_raw, competitors_map=None, ahora=None):
    ahora = ahora or time.time()
    ts = _ts_iso(ev.get("startDate"))
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_BASQUET:
        return None
    local, visita = _altenar_equipos(ev, competitors_map)
    if not local or not visita:
        return None

    omap = {o["id"]: o for o in (odds_raw or []) if o.get("id") is not None and float(o.get("price") or 0) > 1.0}
    mercados = {}
    tot_pares, loc_pares, vis_pares, hnd_pares = [], [], [], []
    for m in mercados_raw or []:
        tid = m.get("typeId")
        oids = list(m.get("oddIds") or []) + [i for row in (m.get("desktopOddIds") or []) for i in row]
        sels = [omap[i] for i in oids if i in omap and omap[i].get("oddStatus", 0) == 0]
        if not sels:
            continue
        if tid == 219 and "ganador" not in mercados:
            por = {o.get("typeId"): float(o["price"]) for o in sels}
            if 1 in por and 3 in por:
                mercados["ganador"] = {"cuotas": [por[1], por[3]]}
        elif tid == 1 and "1x2" not in mercados:
            por = {o.get("typeId"): float(o["price"]) for o in sels}
            if 1 in por and 2 in por and 3 in por:
                mercados["1x2"] = {"cuotas": [por[1], por[2], por[3]]}
        elif tid in (225, 227, 228):
            dest = tot_pares if tid == 225 else (loc_pares if tid == 227 else vis_pares)
            for o in sels:
                lin = _linea_media_pts(o.get("sv") or m.get("sv"))
                if not lin:
                    continue
                if o.get("typeId") == 12:
                    dest.append(("mas", lin, float(o["price"])))
                elif o.get("typeId") == 13:
                    dest.append(("menos", lin, float(o["price"])))
        elif tid == 223:
            for o in sels:
                sv = o.get("sv") or m.get("sv")
                if sv is None:
                    continue
                try:
                    val = float(str(sv).replace(",", "."))
                except ValueError:
                    continue
                if o.get("typeId") == 1714:
                    hnd_pares.append(("local", val, float(o["price"])))
                elif o.get("typeId") == 1715:
                    hnd_pares.append(("visita", -val, float(o["price"])))   # sv es siempre la línea del local

    _poner_mas_menos(mercados, "puntos total", tot_pares)
    _poner_mas_menos(mercados, "puntos local", loc_pares)
    _poner_mas_menos(mercados, "puntos visita", vis_pares)
    _poner_handicaps(mercados, "puntos", hnd_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    _, url_tpl = _ALTENAR_CASAS[casa]
    return {"deporte": "basquet", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url_tpl.format(eid=ev["id"]), "mercados": mercados}


def _doradobet_basquet(ahora=None, max_ev=50):
    ahora = ahora or time.time()
    menu = _altenar_get("doradobet", "GetSportMenu?period=0")
    sp_obj = next((s for s in (menu.get("sports") or []) if s.get("id") == 67), {})
    cat_ids = set(sp_obj.get("catIds") or [])
    champs_by_id = {c["id"]: c for c in (menu.get("champs") or [])}
    champ_list = []
    for cat in menu.get("categories") or []:
        if cat.get("id") not in cat_ids:
            continue
        cn = cat.get("name") or ""
        for cid in cat.get("champIds") or []:
            nm = f"{cn} {(champs_by_id.get(cid) or {}).get('name', '')}"
            if not _es_excluido(nm, _BASURA_BASQUET):
                champ_list.append((_prio_basquet(nm), cid))
    champ_list.sort(key=lambda x: x[0])
    champ_ids = [cid for _, cid in champ_list[:20]]
    if not champ_ids:
        return []

    eventos, vistos, cmap = [], set(), {}
    for i in range(0, len(champ_ids), 6):
        qs = "&".join(f"champIds={c}" for c in champ_ids[i:i + 6])
        try:
            evd = _altenar_get("doradobet", f"GetEventsByChamp?{qs}")
            for comp in evd.get("competitors") or []:
                if comp.get("id") is not None and comp.get("name"):
                    cmap[comp["id"]] = comp["name"]
            for e in evd.get("events") or []:
                eid = e.get("id")
                ts = _ts_iso(e.get("startDate"))
                if eid and eid not in vistos and ahora + 60 < ts <= ahora + _HORIZONTE_BASQUET:
                    if not _es_excluido(e.get("name") or "", _BASURA_BASQUET):
                        vistos.add(eid)
                        eventos.append(e)
        except ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: _ts_iso(e.get("startDate")))
    eventos = eventos[:max_ev]

    def uno(ev):
        try:
            time.sleep(0.04)
            det = _altenar_get("doradobet", f"GetEventDetails?eventId={ev['id']}")
            lcmap = dict(cmap)
            for comp in det.get("competitors") or []:
                if comp.get("id") is not None and comp.get("name"):
                    lcmap[comp["id"]] = comp["name"]
            return parsear_altenar_basquet("doradobet", ev, det.get("markets"), det.get("odds"), lcmap, ahora=ahora)
        except ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        for res in ex.map(uno, eventos):
            if res:
                salida.append(res)
    return salida


def parsear_stake_basquet(fix, cat_slug, tourn_slug, ahora=None):
    ahora = ahora or time.time()
    data = fix.get("data") or {}
    ts = _ts_rfc(data.get("startTime")) or _ts_iso(data.get("startTime"))
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_BASQUET:
        return None
    teams = data.get("teams") or []
    local = next(((t.get("name") or "").strip() for t in teams if t.get("qualifier") == "home"), "")
    visita = next(((t.get("name") or "").strip() for t in teams if t.get("qualifier") == "away"), "")
    if not local or not visita:
        return None

    mercados = {}
    tot_pares, loc_pares, vis_pares, hnd_pares = [], [], [], []
    for g in fix.get("groups") or []:
        for tpl in g.get("templates") or []:
            for mk in tpl.get("markets") or []:
                if mk.get("status") != "active":
                    continue
                eid = str(mk.get("extId") or "")
                outs = [o for o in (mk.get("outcomes") or []) if o.get("active") and float(o.get("odds") or 0) > 1.0]
                if eid == "219" and len(outs) == 2 and "ganador" not in mercados:
                    mercados["ganador"] = {"cuotas": [float(outs[0]["odds"]), float(outs[1]["odds"])]}
                elif eid == "1" and len(outs) == 3 and "1x2" not in mercados:
                    mercados["1x2"] = {"cuotas": [float(outs[0]["odds"]), float(outs[1]["odds"]), float(outs[2]["odds"])]}
                elif eid in ("225", "227", "228"):
                    m_sp = re.search(r"total=(\d+(?:\.\d+)?)", str(mk.get("specifiers") or ""))
                    lin = _linea_media_pts(float(m_sp.group(1))) if m_sp else ""
                    if not lin:
                        continue
                    dest = tot_pares if eid == "225" else (loc_pares if eid == "227" else vis_pares)
                    for o in outs:
                        nm = _norm_txt(o.get("name") or "")
                        if "mas" in nm or "over" in nm:
                            dest.append(("mas", lin, float(o["odds"])))
                        elif "menos" in nm or "under" in nm:
                            dest.append(("menos", lin, float(o["odds"])))
                elif eid == "223" and len(outs) == 2:
                    m_sp = re.search(r"hcp=([+-]?\d+(?:\.\d+)?)", str(mk.get("specifiers") or ""))
                    if m_sp:
                        h_loc = float(m_sp.group(1))
                        hnd_pares.append(("local", h_loc, float(outs[0]["odds"])))
                        hnd_pares.append(("visita", -h_loc, float(outs[1]["odds"])))

    _poner_mas_menos(mercados, "puntos total", tot_pares)
    _poner_mas_menos(mercados, "puntos local", loc_pares)
    _poner_mas_menos(mercados, "puntos visita", vis_pares)
    _poner_handicaps(mercados, "puntos", hnd_pares)
    if not mercados:
        return None
    fecha, hora = _fecha_hora(ts)
    fslug = fix.get("slug") or ""
    url = f"https://stake.pe/sports/basketball/{cat_slug}/{tourn_slug}/{fslug}" if fslug else "https://stake.pe/sports/basketball"
    return {"deporte": "basquet", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": url, "mercados": mercados}


def _stake_basquet(ahora=None):
    ahora = ahora or time.time()
    q = """query {
      slugSport(sport: "basketball") {
        categoryList(type: active, limit: 20) {
          slug name
          tournamentList(type: active, limit: 15) {
            slug name
            fixtureList(type: active, limit: 20) {
              id name slug
              data { ... on SportFixtureDataMatch { startTime teams { name qualifier } } }
              groups(groups: ["main"]) {
                templates(includeEmpty: false) {
                  extId
                  markets { status specifiers extId outcomes { name odds active } }
                }
              }
            }
          }
        }
      }
    }"""
    salida = []
    try:
        res = _stake_gql(q)
        cats = ((res.get("data") or {}).get("slugSport") or {}).get("categoryList") or []
        for c in cats:
            for t in c.get("tournamentList") or []:
                if _es_excluido(f"{c.get('name', '')} {t.get('name', '')}", _BASURA_BASQUET):
                    continue
                for fx in t.get("fixtureList") or []:
                    p = parsear_stake_basquet(fx, c.get("slug", ""), t.get("slug", ""), ahora=ahora)
                    if p:
                        salida.append(p)
    except ErrorHttp:
        raise
    except Exception:
        pass
    return salida


def leer_basquet(ahora=None, guardar=True, rapido=False):
    """Lee Básquet en paralelo en Betano, Betsson, 1xBet, DoradoBet y Stake."""
    ahora = ahora or time.time()
    lim_b = 22 if rapido else 50
    lim_bs = 36 if rapido else 80
    lim_xb = 12 if rapido else 24
    tareas = {
        "betano": lambda ahora=ahora: _betano_basquet(ahora=ahora, max_ev=lim_b),
        "betsson": lambda ahora=ahora: _betsson_basquet(ahora=ahora, max_ev=lim_bs),
        "doradobet": lambda ahora=ahora: _doradobet_basquet(ahora=ahora, max_ev=lim_b),
        "stake": _stake_basquet,
    }
    if not rapido or (ahora - _1xbet_otros_ts["basquet"] >= _1XBET_CADA_OTROS):
        def _xb_b(ahora=ahora):
            _1xbet_otros_ts["basquet"] = ahora
            return _1xbet_basquet(ahora=ahora, max_ev=lim_xb)
        tareas["1xbet"] = _xb_b
    resultados = {}

    def correr(casa, fn):
        if _bloqueada(casa, ahora):
            return casa, []
        try:
            lista = fn(ahora=ahora)
            if guardar and lista:
                buscador.guardar(casa, lista)
            return casa, lista
        except ErrorHttp as e:
            _marcar_error(casa, e, time.time())
            return casa, []
        except Exception as e:
            print(f"basquet {casa}:", type(e).__name__, e, flush=True)
            return casa, []

    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(correr, c, fn) for c, fn in tareas.items()]
        for f in futs:
            c, lista = f.result()
            resultados[c] = lista
    return resultados


def _vigilar_chicos():
    """Tenis, hockey y vóley, en su propio hilo para no atrasar a los demás."""
    time.sleep(20)
    import lector_extra
    while True:
        for dep, leer in (("tenis", lector_extra.leer_tenis), ("hockey", lector_extra.leer_hockey), ("voley", lector_extra.leer_voley)):
            try:
                if dep in buscador.DEPORTES:
                    leer(guardar=True)
            except Exception as e:
                print("lector_extra", dep, type(e).__name__, e, flush=True)
        time.sleep(15)


def _vigilar_otros_deportes():
    """Hilo paralelo para UFC/Boxeo y Básquet: pasadas rápidas de partidos cercanos cada ~28 s y barrido completo cada ~2 min."""
    time.sleep(6)
    ts_completo = 0.0
    while True:
        t0 = time.perf_counter()
        ahora = time.time()
        es_completo = (ahora - ts_completo >= CADA_COMPLETO)
        try:
            leer_ufc_box(guardar=True, rapido=not es_completo)
        except Exception as e:
            print("lector_api ufc-box:", e, flush=True)
        try:
            leer_basquet(guardar=True, rapido=not es_completo)
        except Exception as e:
            print("lector_api basquet:", e, flush=True)
        if es_completo:
            ts_completo = time.time()
        try:
            import lector_extra
            if "olimpo" in buscador.CASAS:
                for dep in ("futbol", "ufc-box", "basquet"):
                    lector_extra.leer_olimpo(dep, max_ev=30 if es_completo else 15, guardar=True)
            if "esports" in buscador.DEPORTES:
                lector_extra.leer_esports(guardar=True)
        except Exception as e:
            print("lector_extra:", e, flush=True)
        dur = time.perf_counter() - t0
        time.sleep(max(10.0, 28.0 - dur))


# ---------------- Orquestador de 2 carriles (rápido + completo) ----------------

def _bloqueada(casa, ahora):
    hasta, _ = _estado["bloqueos"].get(casa, (0, 0))
    if ahora < hasta:
        faltan = max(1, int((hasta - ahora + 59) // 60))
        buscador.guardar(casa, [], error=f"límite temporal (403/429): pausa {faltan} min restantes")
        return True
    return False


def _marcar_error(casa, err, ahora):
    if isinstance(err, ErrorHttp) and err.codigo in (403, 429):
        _, ant = _estado["bloqueos"].get(casa, (0, 0))
        espera = min(CASTIGO_MAX, max(CASTIGO_MIN, ant * 2 if ant else CASTIGO_MIN))
        _estado["bloqueos"][casa] = (ahora + espera, espera)
        buscador.guardar(casa, [], error=f"límite temporal ({err.codigo}): pausa {espera // 60} min")
    else:
        buscador.guardar(casa, [], error=f"error API: {str(err)[:140]}")


def _limpiar_bloqueo(casa):
    _estado["bloqueos"].pop(casa, None)


def _mejor_hot(base, hot_refs):
    """Devuelve el mayor % actual del partido si ya está caliente, o -99.0."""
    mejor = -99.0
    for h in hot_refs:
        if buscador.mismo_partido(base, h):
            mejor = max(mejor, h["pct"])
    return mejor


def _clave_caliente(base, ev_betano, hot_refs, ahora):
    """Ordena los partidos de Betano por prioridad: 1) mayor % actual, 2) Turquía, 3) juegan pronto."""
    pct = _mejor_hot(base, hot_refs)
    es_turquia = "/turquia/" in (ev_betano.get("leagueUrl") or "").lower() or "turqu" in (ev_betano.get("regionName") or "").lower()
    ts = (ev_betano.get("startTime") or 0) / 1000.0
    falta = (ts - ahora) if ts else 9e9
    return (pct <= 0.0, pct <= -1.5, -pct, not es_turquia, falta > 43200, falta > 86400, falta)


def _ev_betsson_basico(ev):
    parts = sorted(ev.get("participants") or [], key=lambda p: p.get("sortOrder", 0))
    if len(parts) < 2:
        return None
    ts = _ts_iso(ev.get("startDate"))
    f, h = _fecha_hora(ts)
    return {"local": (parts[0].get("label") or "").strip(), "visita": (parts[1].get("label") or "").strip(), "fecha": f, "hora": h}


def _ev_1xbet_basico(ev):
    local = (ev.get("O1") or "").strip()
    visita = (ev.get("O2") or "").strip()
    if not local or not visita:
        return None
    f, h = _fecha_hora(float(ev.get("S") or 0))
    return {"local": local, "visita": visita, "fecha": f, "hora": h}


def _ev_altenar_basico(ev):
    comps = ev.get("competitors") or []
    if len(comps) >= 2 and isinstance(comps[0], dict):
        local = (comps[0].get("name") or "").strip()
        visita = (comps[1].get("name") or "").strip()
    else:
        trozos = re.split(r"\s+vs\.?\s+|\s+-\s+", str(ev.get("name") or ""), maxsplit=1)
        if len(trozos) != 2:
            return None
        local, visita = trozos[0].strip(), trozos[1].strip()
    if not local or not visita:
        return None
    f, h = _fecha_hora(_ts_iso(ev.get("startDate")))
    return {"local": local, "visita": visita, "fecha": f, "hora": h}


class _IndicePartidos:
    """Agrupa partidos por hora (HH) para emparejar miles de eventos en milisegundos (en vez de O(N^2))."""
    def __init__(self, lista):
        self._por_h = {}
        self._sin_h = []
        for p in lista:
            h = p.get("hora") or ""
            if len(h) >= 2 and h[:2].isdigit():
                self._por_h.setdefault(int(h[:2]), []).append(p)
            else:
                self._sin_h.append(p)

    def coincide(self, base):
        h = base.get("hora") or ""
        if len(h) >= 2 and h[:2].isdigit():
            hh = int(h[:2])
            for k in ((hh - 1) % 24, hh, (hh + 1) % 24):
                for o in self._por_h.get(k, ()):
                    if buscador.mismo_partido(base, o):
                        return True
            return any(buscador.mismo_partido(base, o) for o in self._sin_h)
        for grupo in self._por_h.values():
            if any(buscador.mismo_partido(base, o) for o in grupo):
                return True
        return any(buscador.mismo_partido(base, o) for o in self._sin_h)


def _clave_caliente_ts(base, ts, hot_refs, ahora, es_turquia=False):
    pct = _mejor_hot(base, hot_refs)
    falta = (ts - ahora) if ts else 9e9
    return (pct <= 0.0, pct <= -1.5, -pct, not (es_turquia and falta <= 7 * 86400), falta > 43200, falta > 86400, falta > 172800, falta)


def _clave_caliente_1xbet(base, ev, hot_refs, ahora):
    es_tr = ev.get("LI") in (11113, 40017, 59553) or "turk" in (ev.get("LE") or "").lower() or "turqu" in (ev.get("L") or "").lower()
    return _clave_caliente_ts(base, float(ev.get("S") or 0), hot_refs, ahora, es_turquia=es_tr)


def _seleccionar_barrido(emparejados, limite, ronda):
    """Toma siempre todas las fijas vivas (pct > 0) + núcleo prioritario y rota el resto en cada barrido."""
    if len(emparejados) <= limite:
        return [e for _, _, e in emparejados]
    n_vivas = sum(1 for k, _, _ in emparejados if not k[0])
    nucleo = min(limite, max(limite // 2, n_vivas))
    if nucleo >= limite:
        return [e for _, _, e in emparejados[:limite]]
    resto = emparejados[nucleo:]
    cupo = limite - nucleo
    ini = (ronda * cupo) % len(resto)
    trozo = (resto[ini:ini + cupo] + resto[:max(0, ini + cupo - len(resto))])[:cupo]
    return [e for _, _, e in emparejados[:nucleo] + trozo]


class _Motor:
    """Mantiene caché de listas de partidos y coordina carril rápido, cercanos y barrido lejano."""
    def __init__(self):
        self.ts_listas = 0.0
        self.ts_medio = 0.0
        self.ts_completo = 0.0
        self.ts_1xbet = 0.0
        self.ronda_completa = 0
        self.betano_raw = []
        self.betsson_evs = []
        self.xbet_raw = []
        self.altenar_raw = {"doradobet": []}
        self.stake_torneos = None
        self.vacias_casa = {c: set() for c in buscador.CASAS}

    def _refrescar_listas(self, ligas, ahora):
        def b_lista():
            if _bloqueada("betano", ahora):
                return
            try:
                evs, vac = _betano_lista(ligas)
                self.betano_raw = evs
                self.vacias_casa["betano"] = vac
                basicos = [x for e in evs if (x := parsear_evento_betano(e, ahora=ahora))]
                if basicos:
                    buscador.guardar("betano", basicos)
                _limpiar_bloqueo("betano")
            except Exception as e:
                _marcar_error("betano", e, ahora)

        def bs_lista():
            if _bloqueada("betsson", ahora):
                return
            try:
                evs, vac = _betsson_eventos(ligas)
                self.betsson_evs = evs
                self.vacias_casa["betsson"] = vac
                _limpiar_bloqueo("betsson")
            except Exception as e:
                _marcar_error("betsson", e, ahora)

        def st_lista():
            if _bloqueada("stake", ahora):
                return
            try:
                self.stake_torneos = _stake_torneos(ligas)
                _limpiar_bloqueo("stake")
            except Exception as e:
                _marcar_error("stake", e, ahora)

        def xb_lista():
            if _bloqueada("1xbet", ahora):
                return
            try:
                evs, vac = _1xbet_lista(ligas, ahora=ahora)
                self.xbet_raw = evs
                self.vacias_casa["1xbet"] = vac
                basicos = [x for e in evs if (x := parsear_1xbet(e, ahora=ahora))]
                if basicos:
                    buscador.guardar("1xbet", basicos)
                _limpiar_bloqueo("1xbet")
            except Exception as e:
                _marcar_error("1xbet", e, ahora)

        def alt_lista(casa):
            if _bloqueada(casa, ahora):
                return
            try:
                evs, vac = _altenar_lista(casa, ligas, ahora=ahora)
                self.altenar_raw[casa] = evs
                self.vacias_casa[casa] = vac
                _limpiar_bloqueo(casa)
            except Exception as e:
                _marcar_error(casa, e, ahora)

        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = [ex.submit(b_lista), ex.submit(bs_lista), ex.submit(st_lista), ex.submit(xb_lista),
                    ex.submit(alt_lista, "doradobet")]
            for f in futs:
                f.result()
        self.ts_listas = time.time()

    def paso(self, forzar_completo=False, ahora=None):
        ahora = ahora or time.time()
        inicio = time.perf_counter()
        ligas = list(recorrido.LIGAS)
        with _lock:
            _estado["activo"] = True
            _estado["total_ligas"] = len(ligas)

        necesita_listas = (not self.betano_raw and not self.betsson_evs and not self.xbet_raw) or (ahora - self.ts_listas >= CADA_LISTAS)
        es_completo = forzar_completo or necesita_listas or (ahora - self.ts_completo >= CADA_COMPLETO)
        es_medio = (not es_completo) and (ahora - self.ts_medio >= CADA_MEDIO)

        if necesita_listas:
            with _lock:
                _estado["fase"] = "actualizando listas de ligas"
            self._refrescar_listas(ligas, ahora)

        # Identifica partidos calientes (con fija o cerca de serlo ahora mismo, priorizando mayor %)
        hot_refs = [{"local": s["local"], "visita": s["visita"], "fecha": s["fecha"], "hora": s["hora"], "pct": s["porcentaje"]}
                    for s in buscador.buscar(-1.5, ahora=ahora)]
        bs_basicos = [(e, b) for e in self.betsson_evs if (b := _ev_betsson_basico(e))]
        xb_basicos = [(e, b) for e in self.xbet_raw if (b := _ev_1xbet_basico(e))]
        b_basicos = [(e, b) for e in self.betano_raw if (b := parsear_evento_betano(e, ahora=ahora))]
        alt_basicos = {
            c: [(e, b) for e in self.altenar_raw.get(c, []) if (b := _ev_altenar_basico(e))]
            for c in _ALTENAR_CASAS
        }

        # También incluye partidos conocidos de Stake en buscador
        stake_refs = []
        with buscador._lock:
            for v in buscador._lecturas.values():
                if v["casa"] == "stake":
                    stake_refs.append(v)

        alt_all_b = [b for lista in alt_basicos.values() for _, b in lista]

        # Empareja cada casa contra el resto con índice por hora (<20 ms) y ordena por prioridad
        idx_betano = _IndicePartidos([b for _, b in bs_basicos] + [b for _, b in xb_basicos] + alt_all_b + stake_refs)
        emparejados_betano = [
            (_clave_caliente(base, e, hot_refs, ahora), base, e)
            for e, base in b_basicos if idx_betano.coincide(base)
        ]
        emparejados_betano.sort(key=lambda x: x[0])

        idx_1xbet = _IndicePartidos([b for _, b in b_basicos] + [b for _, b in bs_basicos] + alt_all_b + stake_refs)
        emparejados_1xbet = [
            (_clave_caliente_1xbet(base, e, hot_refs, ahora), base, e)
            for e, base in xb_basicos if idx_1xbet.coincide(base)
        ]
        emparejados_1xbet.sort(key=lambda x: x[0])

        idx_alt = _IndicePartidos([b for _, b in b_basicos] + [b for _, b in bs_basicos] + [b for _, b in xb_basicos] + stake_refs)
        emparejados_alt = {}
        for c, lista_ab in alt_basicos.items():
            emp = [
                (_clave_caliente_ts(base, _ts_iso(e.get("startDate")), hot_refs, ahora,
                                    es_turquia=e.get("champId") in (2951, 3113, 3718)), base, e)
                for e, base in lista_ab if idx_alt.coincide(base)
            ]
            emp.sort(key=lambda x: x[0])
            emparejados_alt[c] = emp

        idx_bs = _IndicePartidos([b for _, b in b_basicos] + [b for _, b in xb_basicos] + alt_all_b + stake_refs)
        emparejados_bs = [
            (_clave_caliente_ts(base, _ts_iso(e.get("startDate")), hot_refs, ahora,
                                es_turquia="/turquia/" in (e.get("slug") or "").lower()), base, e)
            for e, base in bs_basicos if idx_bs.coincide(base)
        ]
        emparejados_bs.sort(key=lambda x: x[0])

        if es_completo:
            r = self.ronda_completa
            betano_obj = _seleccionar_barrido(emparejados_betano, 75, r)
            betsson_obj = _seleccionar_barrido(emparejados_bs, 150, r)
            xbet_obj = _seleccionar_barrido(emparejados_1xbet, 18, r)
            alt_obj = {c: _seleccionar_barrido(emp, 45, r) for c, emp in emparejados_alt.items()}
            self.ronda_completa += 1
            etiqueta = "barrido completo"
        elif es_medio:
            # Solo partidos cercanos (<36 h), calientes o Turquía: más rápido sin gastar pedidos en partidos lejanos
            betano_obj = [e for k, _, e in emparejados_betano if not k[1] or not k[3] or k[-1] <= 36 * 3600][:45]
            betsson_obj = [e for k, _, e in emparejados_bs if not k[1] or not k[3] or k[-1] <= 36 * 3600][:95]
            xbet_obj = [e for k, _, e in emparejados_1xbet if not k[1] or not k[3] or k[-1] <= 36 * 3600][:10]
            alt_obj = {c: [e for k, _, e in emp if not k[1] or not k[3] or k[-1] <= 36 * 3600][:28]
                       for c, emp in emparejados_alt.items()}
            etiqueta = f"carril cercano ({len(betano_obj)} partidos)"
        else:
            calientes = emparejados_betano[:MAX_CALIENTES]
            betano_obj = [e for _, _, e in calientes]
            bases_cal = [b for _, b, _ in calientes]
            xbet_cal = emparejados_1xbet[:6]
            xbet_obj = [e for _, _, e in xbet_cal] if (ahora - self.ts_1xbet >= _1XBET_CADA_RAPIDO) else []
            alt_obj = {}
            alt_cal_bases = []
            for c, emp in emparejados_alt.items():
                sel = emp[:14]
                alt_obj[c] = [e for _, _, e in sel]
                alt_cal_bases.extend(b for _, b, _ in sel)
            bases_cal_bs = bases_cal + [b for _, b, _ in xbet_cal] + alt_cal_bases
            betsson_obj = [e for _, b, e in emparejados_bs if any(buscador.mismo_partido(b, c) for c in bases_cal_bs)][:40]
            etiqueta = f"carril rápido ({len(betano_obj)} partidos)"

        with _lock:
            _estado["fase"] = etiqueta

        def tarea_betsson():
            if not betsson_obj or _bloqueada("betsson", ahora):
                return
            try:
                leidos = _betsson_mercados(betsson_obj, ahora=time.time())
                if leidos:
                    buscador.guardar("betsson", leidos)
                _limpiar_bloqueo("betsson")
            except Exception as e:
                _marcar_error("betsson", e, time.time())

        def tarea_stake():
            if _bloqueada("stake", ahora):
                return
            try:
                lista, vac = leer_stake(ligas, ahora=time.time(), torneos_cache=self.stake_torneos)
                self.vacias_casa["stake"] = vac
                if lista:
                    buscador.guardar("stake", lista)
                _limpiar_bloqueo("stake")
            except Exception as e:
                _marcar_error("stake", e, time.time())

        def tarea_betano():
            if not betano_obj or _bloqueada("betano", ahora):
                return
            try:
                _betano_detalles(betano_obj, ahora=time.time(), hilos=4, pausa=0.04 if es_completo else 0.02)
                _limpiar_bloqueo("betano")
            except Exception as e:
                _marcar_error("betano", e, time.time())

        def tarea_1xbet():
            if not xbet_obj or _bloqueada("1xbet", ahora):
                return
            try:
                self.ts_1xbet = time.time()
                _1xbet_detalles(xbet_obj, ahora=self.ts_1xbet, hilos=1, pausa=0.22)
                _limpiar_bloqueo("1xbet")
            except Exception as e:
                _marcar_error("1xbet", e, time.time())

        def tarea_altenar(casa):
            objs = alt_obj.get(casa) or []
            if not objs or _bloqueada(casa, ahora):
                return
            try:
                _altenar_detalles(casa, objs, ahora=time.time(), hilos=3, pausa=0.04 if es_completo else 0.02)
                _limpiar_bloqueo(casa)
            except Exception as e:
                _marcar_error(casa, e, time.time())

        # Las 5 casas de lector_api corren EN PARALELO (Apuesta Total corre aparte en apuestatotal.py)
        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = [
                ex.submit(tarea_betsson), ex.submit(tarea_betano), ex.submit(tarea_1xbet),
                ex.submit(tarea_altenar, "doradobet"),
            ]
            if es_completo or (_estado["ciclos"] % 2 == 0):
                futs.append(ex.submit(tarea_stake))
            for f in futs:
                f.result()

        if es_completo:
            self.ts_completo = time.time()
            self.ts_medio = self.ts_completo
        elif es_medio:
            self.ts_medio = time.time()

        duracion = round(time.perf_counter() - inicio, 1)
        vacias = {}
        for nombre, _ in ligas:
            v = [c for c in buscador.CASAS if nombre in self.vacias_casa.get(c, ())]
            if v:
                vacias[nombre] = v
        with _lock:
            _estado["fase"] = f"API directa · {etiqueta} ({duracion} s)"
            _estado["ultimo_ciclo"] = time.time()
            _estado["duracion"] = duracion
            _estado["ciclos"] += 1
            _estado["ligas"] = len(ligas)
            _estado["vacias"] = vacias
        return duracion


_motor = _Motor()


def ejecutar_ciclo(ahora=None):
    """Ejecuta un barrido completo inmediato (útil para pruebas o consola)."""
    return _motor.paso(forzar_completo=True, ahora=ahora)


def estado_api():
    with _lock:
        return dict(_estado)


def vigilar():
    """Bucle continuo: carril rápido cada ~12 s y barrido completo cada ~60 s (+ hilo de UFC/Box y Básquet)."""
    with _lock:
        _estado["activo"] = True
    threading.Thread(target=_vigilar_otros_deportes, daemon=True).start()
    threading.Thread(target=_vigilar_chicos, daemon=True).start()
    while True:
        try:
            d = _motor.paso()
            espera = max(3.0, CADA_RAPIDO - d)
        except Exception as e:
            print("lector_api:", e, flush=True)
            espera = 10.0
        time.sleep(espera)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    d1 = _motor.paso(forzar_completo=True)
    print(f"Barrido completo en {d1} s · partidos: {buscador.estado()}")
    d2 = _motor.paso(forzar_completo=False)
    print(f"Carril rápido ({MAX_CALIENTES} partidos) en {d2} s")
    sbs = buscador.buscar(0)
    print(buscador.en_texto(sbs[:10]) or "Sin surebets > 0% en este instante.")
