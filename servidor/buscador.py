"""Une el mismo partido entre casas y busca surebets de fútbol con las cuotas que manda la extensión:
quién gana, más/menos goles, más/menos córners y ambos anotan.
Mirar la lista: python servidor/buscador.py   (--casi muestra también las que están cerca; --grupo arma el mensaje para los primos)"""
import copy, math, re, sys, threading, time, unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from datetime import date, timedelta
from itertools import combinations, product

from calculo import calcular

CASAS = ("betano", "betsson", "stake", "1xbet", "apuestatotal", "doradobet", "olimpo")
DESCARTADAS = set()             # casas que se leen mal: no entran en las fijas
OTRA = 1.0                     # % mínimo para proponer otra casa en lugar de la elegida
VENCE = 300                    # segundos: una cuota más vieja no se muestra
JUNTAS = 90                    # y las que se comparan tienen que ser casi del mismo momento
OLVIDO = 6 * 3600              # los partidos se recuerdan para volver a mirarlos; sus cuotas no
# tope de los super aumentos. Stake "Fiebre del Fútbol": todos, solo quién gana. En las demás casas cada promoción tiene el suyo,
# así que solo se anotan las que alguien vio: (casa, local, visita, mercado, tope)
TOPES = {"stake": (70, "2026-12-14")}
TOPES_PELEA = [("stake", "Charles Oliveira", "Diego Lopes", 110), ("stake", "Alex Pereira", "Sergei Pavlovich", 110)]   # UFC 335: una por pelea y persona
# si una pelea empata, estas casas devuelven lo puesto en "Ganador" (reglas leídas el 2026-12-10). De las demás no se sabe: se cuenta con que no
DEVUELVEN = {"stake": ("box", "ufc"), "betano": ("box",)}
TOPES_VISTOS = [("betsson", "AC Milan", "Sunderland", "goles1t total 0.5", 20)]


def tope_pata(p, clave, hoy, local="", visita=""):
    """El tope de una parte: el que dice la casa y, si no lo dice, el anotado a mano."""
    return (p.get("tope") or tope_de(p["casa"], clave, hoy, local, visita)) if p["potenciador"] else None


def tope_de(casa, clave, hoy, local="", visita=""):
    """Lo máximo que deja apostar el super aumento de esa casa, o None si no se sabe."""
    for c, l, v, m, monto in TOPES_VISTOS:
        if c == casa and m == clave and parecido(l, local) >= 0.8 and parecido(v, visita) >= 0.8:
            return monto
    if clave.startswith("pelea"):
        return next((t for c, l, v, t in TOPES_PELEA if c == casa and min(parecido(l, local), parecido(v, visita)) >= 0.8), None)
    monto, hasta = TOPES.get(casa, (None, ""))
    return monto if monto and hoy <= hasta and (casa != "stake" or clave.startswith("1x2")) else None

_SOBRA = {"fc", "cf", "sc", "ac", "sk", "fk", "rc", "cd", "ca", "cs", "club", "osc", "vfb", "ask", "de", "del", "la", "el"}
_TIPO = re.compile(r"^(u\d\d|sub\d*|femenino|fem|women|w|ii|b|reserva|reservas|juvenil)$")
_CLAVE = re.compile(
    r"1x2|ambos"
    r"|(goles|corners|tarjetas|remates|arco|faltas|offsides|meta|banda|goles1t|corners1t|tarjetas1t) (total|local|visita) \d{1,2}\.5"
    r"|hnd (goles|corners|tarjetas|remates|arco|faltas|offsides|banda) [+-]\d{1,2}\.5"
)
DE_DOS = ("ufc-box", "tenis")    # uno contra uno: cada casa los pone en otro orden y a otra hora
DEPORTES = {                   # qué mercados vale cada uno; "tres" es su 1x2 (empate pagado), que no tiene el tope de Stake
    "futbol": _CLAVE,
    "tenis": re.compile(r"ganador|(juegos|sets) total \d{1,2}\.5|hnd (juegos|sets) [+-]\d{1,2}\.5"),
    "hockey": re.compile(r"ganador|tres"),       # goles no: unas casas cuentan la prórroga y otras no
    "voley": re.compile(r"ganador"),
    "ufc-box": re.compile(r"pelea|tres|empate|asaltos total \d{1,2}\.5"),
    "basquet": re.compile(r"ganador|tres|puntos (total|local|visita) \d{1,3}\.5|hnd puntos [+-]\d{1,2}\.5"),
}
NOMBRES = {"goles": "goles", "corners": "córners", "tarjetas": "tarjetas", "remates": "tiros", "arco": "tiros al arco",
           "faltas": "faltas", "offsides": "fueras de juego", "meta": "saques de meta", "banda": "saques de banda",
           "asaltos": "asaltos", "puntos": "puntos", "juegos": "juegos", "sets": "sets", "goles1t": "goles 1.er tiempo", "corners1t": "córners 1.er tiempo", "tarjetas1t": "tarjetas 1.er tiempo"}
_lock = threading.Lock()
_contacto = {}                 # casa -> (hora, aviso)
_lecturas = {}                 # (casa, local, visita) -> partido con sus mercados


@lru_cache(20_000)
def _palabras(nombre):
    t = unicodedata.normalize("NFKD", str(nombre).lower().replace("ø", "o").replace("ß", "ss"))
    t = re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in t if not unicodedata.combining(c)))
    todas = t.split()
    return [p for p in todas if p not in _SOBRA and not p.isdigit()], {p for p in todas if _TIPO.match(p)}


@lru_cache(1_000_000)          # con cientos de partidos se repite mucho
def parecido(a, b):
    """0 a 1. Sub-20, femenino o reservas nunca se mezclan con el primer equipo."""
    (pa, ta), (pb, tb) = _palabras(a), _palabras(b)
    if not pa or not pb or ta != tb:
        return 0.0
    if set(pa) == set(pb):
        return 1.0
    corto, largo = sorted((set(pa), set(pb)), key=len)
    if corto < largo and max(map(len, corto)) >= 4:
        return 0.9             # "Inter" / "Inter de Milán"
    # lo que NO comparten tiene que parecerse: Manchester United no es Manchester City
    ra, rb = " ".join(p for p in pa if p not in pb), " ".join(p for p in pb if p not in pa)
    return min(SequenceMatcher(None, ra, rb).ratio(), SequenceMatcher(None, " ".join(pa), " ".join(pb)).ratio())


@lru_cache(4096)
def _dia_ord(f, hoy_ord):
    hoy = date.fromordinal(hoy_ord)
    d = min((date(a, int(f[:2]), min(int(f[3:]), 28)) for a in (hoy.year - 1, hoy.year, hoy.year + 1)), key=lambda x: abs(x - hoy))
    return (d - hoy).days + max(int(f[3:]) - 28, 0)


def _dia(f, ahora):
    """Días desde hoy hasta una fecha "12-09"."""
    return _dia_ord(f, date.fromtimestamp(ahora).toordinal())


def pronto(lista, ahora=None):
    """¿Alguno de estos partidos juega hoy o mañana?"""
    ahora = ahora or time.time()
    try:
        return any(re.fullmatch(r"(0[1-9]|1[0-2])-\d\d", f := str(x.get("fecha") or "")) and 0 <= _dia(f, ahora) <= 1 for x in lista)
    except (TypeError, AttributeError):
        return False


def _minutos(h):
    return int(h[:2]) * 60 + int(h[3:])


def _deporte(x):
    return x.get("deporte") or "futbol"


def mismo_partido(a, b):
    if _deporte(a) != _deporte(b):
        return False
    if a.get("fecha") and b.get("fecha") and abs(_dia(a["fecha"], 0) - _dia(b["fecha"], 0)) > 1:
        return False           # un día de margen por los de medianoche
    if a["hora"] and b["hora"] and _deporte(a) not in DE_DOS:      # en las peleas cada casa pone una hora distinta
        d = abs(_minutos(a["hora"]) - _minutos(b["hora"]))
        if min(d, 1440 - d) > 15:
            return False
    return min(parecido(a["local"], b["local"]), parecido(a["visita"], b["visita"])) >= 0.8


def resultados(clave, local, visita):
    if clave == "1x2":
        return [f"Gana {local}", "Empate", f"Gana {visita}"]
    if clave == "tres":
        return [f"Gana {local}", "Empate", f"Gana {visita}"]
    if clave in ("pelea", "ganador"):
        return [f"Gana {local}", f"Gana {visita}"]
    if clave == "doble local":
        return [f"Gana {local}", f"{visita} +0.5 (gana o empata)"]
    if clave == "doble visita":
        return [f"{local} +0.5 (gana o empata)", f"Gana {visita}"]
    if clave == "ambos":
        return ["Ambos anotan: sí", "Ambos anotan: no"]
    if clave.startswith("hnd "):
        _, cosa, lin = clave.split()
        inv = ("-" if lin.startswith("+") else "+") + lin[1:]
        return [f"{local} {lin} {NOMBRES[cosa]}", f"{visita} {inv} {NOMBRES[cosa]}"]
    cosa, quien, n = clave.split()
    cosa = NOMBRES[cosa] + {"total": "", "local": f" de {local}", "visita": f" de {visita}"}[quien]
    return [f"Más de {n} {cosa}", f"Menos de {n} {cosa}"]


def _mercado(clave, m, deporte="futbol"):
    """Revisa un mercado; None si algo no cuadra."""
    if not DEPORTES[deporte].fullmatch(clave):
        return None
    n = {"1x2": 3, "tres": 3, "empate": 1}.get(clave, 2)
    cuotas = [float(c) for c in m["cuotas"]]
    base = [float(c) for c in m.get("base") or cuotas]
    boost = [b is True for b in m.get("boost") or [False] * n]
    if not len(cuotas) == len(base) == len(boost) == n or not all(1.01 <= c <= 1000 for c in cuotas + base):
        return None
    if n > 1 and not 1.0 <= sum(1 / c for c in base) <= 1.35:
        return None            # una casa sola nunca regala plata: es una mala lectura
    if any(c != b and not x for c, b, x in zip(cuotas, base, boost)):
        return None
    return {"cuotas": cuotas, "base": base, "boost": boost, "tope": _topes(m, cuotas, boost)}


def _topes(m, cuotas, boost):
    """Lo máximo en soles de cada cuota mejorada, si la casa lo dice (None si no). Cuenta también el pago máximo."""
    def lista(k):
        l = m.get(k)
        return [x if type(x) in (int, float) and 1 <= x <= 1e6 else None for x in l] if isinstance(l, list) and len(l) == len(cuotas) else [None] * len(cuotas)
    return [round(min(t, g / c if g else t), 2) if t and b else None
            for t, g, c, b in zip(lista("tope"), lista("pago_max"), cuotas, boost)]


def _al_reves(clave):
    """El mismo hándicap, visto desde el otro jugador."""
    if not clave.startswith("hnd "):
        return clave
    _, cosa, lin = clave.split()
    return f"hnd {cosa} {'-' if lin[0] == '+' else '+'}{lin[1:]}"


def _esquina(nombre):
    return sorted(_palabras(nombre)[0]) or [""]


def guardar(casa, lista, oculta=False, ahora=None, error=None, fuente=None):
    if casa == "apuestatotal" and fuente != "kmianko":
        return 0               # lo de Altenar no es lo que muestra su página: solo vale lo de apuestatotal.py
    if casa not in CASAS or not isinstance(lista, list):
        raise ValueError("Lectura mal formada.")
    ahora, n = ahora or time.time(), 0
    with _lock:
        _contacto[casa] = (ahora, str(error)[:200] if error else "")
        for x in lista[:500]:
            try:
                local, visita = str(x["local"]).strip()[:60], str(x["visita"]).strip()[:60]
                deporte = _deporte(x)
                mercados = {"tres" if k == "1x2" and deporte != "futbol" else str(k): m for k, m in list(x["mercados"].items())[:250]}
                buenos = {k: v for k, m in mercados.items() if (v := _mercado(k, m, deporte))}
                if deporte in DE_DOS and _esquina(visita) < _esquina(local):     # cada casa pone primero a uno distinto
                    local, visita = visita, local
                    for k in ("pelea", "tres", "ganador"):
                        if k in buenos:
                            buenos[k] = {c: v[::-1] for c, v in buenos[k].items()}
                    buenos = {_al_reves(k): {c: v[::-1] for c, v in m.items()} if k.startswith("hnd ") else m for k, m in buenos.items()}
                h, url, f = str(x.get("hora") or ""), str(x.get("url") or ""), str(x.get("fecha") or "")
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if not buenos or not local or not visita:
                continue
            h = h if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", h) else ""
            url = url if re.match(r"https://(www\.)?(betano\.pe|betsson\.pe|stake\.pe|pe\.1xbet\.com|1xbet\.pe|apuestatotal\.com|doradobet\.com|olimpo\.bet)/", url) else ""
            p = _lecturas.setdefault((casa, local, visita) + ((deporte,) if deporte != "futbol" else ()),
                                     {"casa": casa, "deporte": deporte, "local": local, "visita": visita,
                                                             "hora": "", "fecha": "", "url": "", "mercados": {}})
            p["fecha"] = f if re.fullmatch(r"(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", f) else p["fecha"]
            p["hora"], p["url"], p["visto"] = h or p["hora"], url or p["url"], ahora
            for k, m in buenos.items():
                viejo = p["mercados"].get(k)
                if viejo and any(viejo.get("boost") or ()) and not any(m["boost"]) and ahora - viejo["visto"] < 120:
                    continue
                p["mercados"][k] = {**m, "visto": ahora, "oculta": bool(oculta)}
            n += 1
        for k in [k for k, v in _lecturas.items() if ahora - v["visto"] > OLVIDO]:
            del _lecturas[k]
    return n


_mapa = (None, [])             # (firma, grupos): quién va con quién, mientras no cambien los partidos
_hecho = {}                    # respuestas de buscar() de hace un momento


def _franjas(h):
    """Horas en que puede estar el mismo partido (15 minutos de margen)."""
    if not h:
        return None
    m = _minutos(h)
    return {((m + d) % 1440) // 15 for d in (-15, 0, 15)}


def _armar(todas):
    """Grupos de posiciones de la lista que son el mismo partido. Solo compara los de hora parecida."""
    grupos, por_hora, sin_hora = [], {}, []
    for n, v in enumerate(todas):
        sin = not v["hora"] or _deporte(v) in DE_DOS
        franjas = None if sin else _franjas(v["hora"])
        cerca = range(len(grupos)) if franjas is None else sorted({g for f in franjas for g in por_hora.get(f, ())} | set(sin_hora))
        for k in cerca:        # tiene que coincidir con todos los del grupo
            g = grupos[k]
            if v["casa"] not in {todas[o]["casa"] for o in g} and all(mismo_partido(v, todas[o]) for o in g):
                g.append(n)
                break
        else:
            k = len(grupos)
            grupos.append([n])
        if not sin:
            por_hora.setdefault(_minutos(v["hora"]) // 15, set()).add(k)
        elif k not in sin_hora:
            sin_hora.append(k)
    return grupos


def _grupos():
    global _mapa
    with _lock:
        todas = [{**v, "mercados": dict(v["mercados"])} for v in _lecturas.values() if v["casa"] not in DESCARTADAS]
    firma = tuple((v["casa"], v["local"], v["visita"], v["hora"], v.get("fecha"), _deporte(v)) for v in todas)
    if _mapa[0] != firma:
        _mapa = (firma, _armar(todas))
    return [[todas[n] for n in g] for g in _mapa[1] if len(g) > 1]


def _techo(g, clave, ahora):
    """Lo máximo que podría dar, en %. Es rápido: sirve para no calcular a fondo lo que no llega."""
    ms = [v["mercados"][clave] for v in g if clave in v["mercados"]]
    ms = [m for m in ms if ahora - m["visto"] <= VENCE]
    if len(ms) < 2:
        return -100.0
    return (1 / sum(1 / max(max(m["cuotas"][i], m["base"][i]) for m in ms) for i in range(len(ms[0]["cuotas"]))) - 1) * 100


def _fecha(g):
    return next((v["fecha"] for v in g if v.get("fecha")), "")


def _falta(g, ahora):
    """Minutos para que empiece; si no se sabe, 9999."""
    h = next((v["hora"] for v in g if v["hora"]), "")
    t = time.localtime(ahora)
    if not h or not _fecha(g):
        return 9999
    return _dia(_fecha(g), ahora) * 1440 + _minutos(h) - t.tm_hour * 60 - t.tm_min


def _potenciadores(g, cuentas=1):
    """Stake solo deja un potenciador por persona y partido (reglas leídas el 2026-12-09): de cada casa
    se prueba usar uno solo, con el resto a cuota normal, y se queda la mejor combinación.
    Con cuentas=2 son dos personas, cada una con su cuenta de Stake y su potenciador en otro resultado."""
    n = len(g[0]["base"])
    opciones = []
    for v in g:
        con, op = [i for i in range(n) if v["boost"][i]], []
        for usados in (u for k in range((cuentas if v["casa"] == "stake" else 1) + 1) for u in combinations(con, k)):
            op.append({**v, "cuotas": [v["cuotas"][j] if j in usados else v["base"][j] for j in range(n)],
                       "boost": [j in usados for j in range(n)]})
        opciones.append(op)
    return list(min(product(*opciones), key=lambda c: sum(1 / max(v["cuotas"][i] for v in c) for i in range(n))))


def _costo(cuotas, empate=None, dev=()):
    """Cuánto hay que poner para cobrar 1 pase lo que pase. El empate solo tiene que cubrir lo que las casas no devuelven."""
    inv = [1 / c for c in cuotas]
    return sum(inv) + (max(0.0, 1 - sum(i for i, d in zip(inv, dev) if d)) / empate if empate else 0.0)


def _minima(cuotas, i, empate=None, dev=()):
    """Hasta qué cuota puede bajar esa parte sin que se pierda."""
    sin = lambda l: [x for j, x in enumerate(l) if j != i]
    return (1 - (1 / empate if empate and dev[i] else 0)) / (1 - _costo(sin(cuotas), empate, sin(dev)))


def _arriba(x):
    return math.ceil(x * 100 - 1e-9) / 100


def _empates(g, ahora):
    """Dónde se puede poner el empate de una pelea, la mejor primero. En Stake solo si no hay otra: su promoción deja una selección por pelea."""
    hay = []
    for v in g:
        for k, i, donde in (("empate", 0, "Forma del triunfo"), ("tres", 1, "1x2")):
            m = v["mercados"].get(k)
            if m and ahora - m["visto"] <= VENCE:
                hay.append({"casa": v["casa"], "cuota": m["base"][i], "url": v["url"], "donde": donde, "lado": [k, i]})
    return sorted(hay, key=lambda h: (h["casa"] == "stake", -h["cuota"]))


def _dobles(g, ahora):
    """El 1x2 en dos partes: uno gana, contra el otro con +0.5 (gana o empata). A veces deja más que poner el empate aparte."""
    for nombre, hnd, parte, cual in (("doble local", "hnd goles -0.5", 0, 0), ("doble visita", "hnd goles +0.5", 1, 2)):
        nuevos = []
        for v in g:
            uno, dos = ((m if m and ahora - m["visto"] <= VENCE else None) for m in (v["mercados"].get("1x2"), v["mercados"].get(hnd)))
            lados = [[dos, hnd, 0], [dos, hnd, 1]]
            if uno and (not dos or uno["cuotas"][cual] > dos["cuotas"][parte]):
                lados[parte] = [uno, "1x2", cual]
            if not any(m for m, _, _ in lados):
                continue
            de = lambda k, nada: [(m.get(k) or [nada] * 3)[i] if m else nada for m, _, i in lados]
            nuevos.append({**v, "mercados": {nombre: {
                "cuotas": de("cuotas", 1.01), "base": de("base", 1.01), "boost": de("boost", False), "tope": de("tope", None),
                "visto": min(m["visto"] for m, _, _ in lados if m), "oculta": any(m["oculta"] for m, _, _ in lados if m),
                "lados": [[k, i] for _, k, i in lados]}}})
        if any(v["mercados"][nombre]["cuotas"][1 - parte] > 1.01 for v in nuevos):
            yield nombre, nuevos


def _analizar(g, clave, plata, ahora, cuentas=1):
    if clave == "empate":
        return None            # no es una apuesta aparte: se suma a la pelea
    vivas = [{**v, **v["mercados"][clave]} for v in g if clave in v["mercados"]]
    vivas = [v for v in vivas if ahora - v["visto"] <= VENCE]
    if vivas:
        nueva = max(v["visto"] for v in vivas)
        vivas = [v for v in vivas if nueva - v["visto"] <= (JUNTAS if _deporte(v) == "futbol" else 150)]     # los otros deportes se leen cada ~90 s
    if len(vivas) < 2:
        return None
    vivas = _potenciadores(vivas, cuentas)
    # si empatan, mejor la cuota sin potenciador y repartir entre casas distintas
    elegidas = []
    for i in range(len(vivas[0]["base"])):
        ya = [e["casa"] for e in elegidas]
        elegidas.append(max(vivas, key=lambda v: (v["cuotas"][i], not any(v["boost"]), v["casa"] not in ya)))
    pelea = clave == "pelea"
    if (pelea and cuentas == 1 and len({v["casa"] for v in elegidas}) == 1
            and any(sum(v["mercados"][clave]["boost"]) > 1 for v in vivas)):
        for i, v in enumerate(elegidas):       # con dos personas ya sale aparte y paga más: esta es para uno solo, cada peleador en su casa
            otros = [x for x in vivas if x["casa"] != v["casa"]]
            if not v["boost"][i] and otros:
                elegidas[i] = max(otros, key=lambda x: x["cuotas"][i])
    cuotas = [v["cuotas"][i] for i, v in enumerate(elegidas)]
    usadas = list({v["casa"]: v for v in elegidas}.values())
    # en una pelea, además, un poquito al empate: lo que haga falta según qué casas devuelven
    tipo_pelea = "box" if any("/box" in v["url"] for v in g) else "ufc"
    devuelve = lambda v: pelea and tipo_pelea in DEVUELVEN.get(v["casa"], ())
    dev = [devuelve(v) for v in elegidas]
    empates = _empates(g, ahora) if pelea and _costo(cuotas) < 1 else []
    empate = empates[0] if empates and _costo(cuotas, empates[0]["cuota"], dev) < 0.995 else None
    paga = empate["cuota"] if empate else None
    costo = _costo(cuotas, paga, dev)
    pct = (1 / costo - 1) * 100
    nombres = resultados(clave, g[0]["local"], g[0]["visita"])
    patas = []
    for i, v in enumerate(elegidas):
        otras = []             # otras casas donde esa parte también deja ganancia, por si una limita
        for x in vivas:
            c = _costo(cuotas[:i] + [x["base"][i]] + cuotas[i + 1:], paga, dev[:i] + [devuelve(x)] + dev[i + 1:])
            if x["casa"] not in {u["casa"] for u in usadas} and c < 1 / (1 + OTRA / 100):
                otras.append({"casa": x["casa"], "cuota": x["base"][i], "url": x["url"], "porcentaje": round((1 / c - 1) * 100, 2),
                              **({"devuelve": True} if devuelve(x) else {})})
        patas.append({"resultado": nombres[i], "casa": v["casa"], "cuota": cuotas[i],
                      "cuota_minima": _arriba(_minima(cuotas, i, paga, dev)) if pct > 0 else None, "url": v["url"],
                      "potenciador": v["boost"][i], "tope": (v.get("tope") or [None] * len(cuotas))[i] if v["boost"][i] else None,
                      "lado": v["lados"][i] if v.get("lados") else [clave, i], "otras": sorted(otras, key=lambda o: -o["cuota"]),
                      **({"devuelve": True} if dev[i] else {})})
    if empate:
        otras = []
        for h in empates[1:]:
            c = _costo(cuotas, h["cuota"], dev)
            if c < 1 / (1 + OTRA / 100):
                otras.append({"casa": h["casa"], "cuota": h["cuota"], "url": h["url"], "porcentaje": round((1 / c - 1) * 100, 2)})
        falta = max(0.0, 1 - sum(1 / c for c, d in zip(cuotas, dev) if d))
        patas.insert(1, {"resultado": f"Empate ({empate['donde']})", "casa": empate["casa"], "cuota": paga,
                         "cuota_minima": _arriba(max(1.01, falta / (1 - _costo(cuotas)))) if pct > 0 else None, "url": empate["url"],
                         "potenciador": False, "tope": None, "lado": empate["lado"], "otras": otras, "empate": True})
    cuotas = [p["cuota"] for p in patas]
    extra = {"empate": {"resultado": 1, "devuelven": [i for i, p in enumerate(patas) if p.get("devuelve")]}} if empate else {}
    cuenta = calcular({"cuotas": cuotas, "nombres": [p["resultado"] for p in patas], "total": plata, **extra})
    for p, fila in zip(patas, cuenta["resultados"]):
        p["apostar"] = fila["apostar"]
    dudas = []
    if any(not v["hora"] for v in usadas):
        dudas.append("confirma que sea la misma fecha y hora")
    if min(min(parecido(a["local"], b["local"]), parecido(a["visita"], b["visita"]))
           for a, b in combinations(vivas, 2)) < 0.9:
        dudas.append("los nombres no son idénticos: confirma los equipos")
    partes = clave.split()
    cosa = partes[1] if partes[0] == "hnd" else partes[0]
    if cosa not in ("1x2", "doble", "ambos", "goles", "corners", "goles1t", "corners1t", "ganador", "tres", "pelea", "puntos"):
        dudas.append(f"cada casa puede contar distinto: compara sus reglas de {NOMBRES[cosa]} antes de apostar")
    if cosa == "doble":
        dudas.append("el +0.5 está en Hándicap: cobra si ese equipo gana o si empatan")
    if _deporte(g[0]) == "tenis":
        dudas.append("compara qué hace cada casa si uno se retira")
    dos = sum(p["potenciador"] for p in patas if p["casa"] == "stake") > 1
    juntos = pelea and len(usadas) == 1        # los dos peleadores en la misma casa: uno cada persona
    if dos or juntos:
        n = 0
        for p in patas:
            if not p.get("empate") and (juntos or p["casa"] == "stake" and p["potenciador"]):
                n += 1
                p["cuenta"] = n
        if pelea and empate:
            patas[1]["cuenta"] = 1
        dudas.append(f"son dos personas, cada una con su propia cuenta de {usadas[0]['casa'].capitalize() if juntos else 'Stake'}")
        dudas.append("si uno no alcanza a apostar, se pierde la ganancia: confirmen los dos antes")
    if pelea:
        si = list(dict.fromkeys(p["casa"].capitalize() for p in patas if p.get("devuelve")))
        no = list(dict.fromkeys(p["casa"].capitalize() for p in patas if not p.get("devuelve") and not p.get("empate")))
        dudas.append("a los peleadores, en la apuesta Ganador de 2 opciones. Si empatan, "
                     + "; ".join(([f"{' y '.join(si)} devuelve{'n' if len(si) > 1 else ''}"] if si else []) + ([f"{' y '.join(no)}: falta confirmar si devuelve"] if no else [])))
        if dos:
            dudas.append("la promoción vale una por pelea, por persona y por internet: con el mismo wifi no cumple")
    if len(usadas) == 1 and not dos and not juntos:
        dudas.append("todo va en la misma casa: puede no permitirlo")
    limites = []
    for i, p in enumerate(patas):
        tope = tope_pata(p, "1x2" if cosa == "doble" else clave, time.strftime("%Y-%m-%d", time.localtime(ahora)), g[0]["local"], g[0]["visita"])
        if tope and pct > 0:
            lim = calcular({"cuotas": cuotas, "modo": "fijo", "fijo": {"resultado": i, "monto": tope}, "redondeo": 0.1, **extra})
            limites.append((lim["total"], f"TOPE de {p['casa'].capitalize()}: S/ {tope:g} "
                            + ("por persona. " if dos else f"en {p['resultado']} (*). ")
                            + f"Máximo: pones S/ {lim['total']:.2f} y ganas S/ {lim['ganancia_minima']:.2f}"))
        elif p["potenciador"]:
            dudas.append(f"cuota mejorada de {p['casa'].capitalize()} (*): tope sin confirmar, míralo en el cupón")
    if limites:                # con dos potenciadores manda el que llega antes al tope
        dudas.append(min(limites)[1])
    if any(v["oculta"] for v in usadas):
        dudas.append("una pestaña estaba escondida: la cuota puede ser vieja")
    if pct > 5 and not any(p["potenciador"] for p in patas):
        dudas.append("ganancia muy alta sin potenciador: puede ser error de cuota y la casa puede anularla")
    return {**extra, "deporte": _deporte(g[0]), "local": g[0]["local"], "visita": g[0]["visita"],
            "mercado": "1x2" if cosa == "doble" else clave + (" 2 cuentas" if dos else ""),
            "hora": next((v["hora"] for v in g if v["hora"]), ""), "fecha": _fecha(g), "porcentaje": round(pct, 2),
            "total": cuenta["total"], "ganancia": cuenta["ganancia_minima"], "patas": patas, "dudas": dudas,
            "segundos": round(ahora - min(v["visto"] for v in usadas))}


def buscar(minimo=0.0, plata=100, ahora=None, casas=None):
    """Surebets con ganancia (%) de al menos `minimo`, la mejor primero."""
    pedido, real = (minimo, plata, tuple(sorted(casas or ()))), ahora is None
    if real:                   # la página, los avisos y el lector preguntan a cada rato lo mismo
        listo = _hecho.get(pedido)
        if listo and time.time() - listo[0] < 2:
            return copy.deepcopy(listo[1])
    ahora = ahora or time.time()
    salida = []
    for g in _grupos():
        if casas:                  # solo entre esas casas, aunque otra pague más
            g = [v for v in g if v["casa"] in casas]
            if len(g) < 2:
                continue
        for clave in sorted({k for v in g for k in v["mercados"]}):
            dobles = list(_dobles(g, ahora)) if clave == "1x2" else []
            if not dobles and _techo(g, clave, ahora) < minimo - 0.01:
                continue
            s = _analizar(g, clave, plata, ahora)
            for otra in (_analizar(x, nombre, plata, ahora) for nombre, x in dobles):      # lo mismo en dos partes, si deja más
                if otra and (not s or otra["porcentaje"] > s["porcentaje"]):
                    s = otra
            if s and s["porcentaje"] >= minimo:
                salida.append(s)
            s2 = _analizar(g, clave, plata, ahora, cuentas=2) if clave in ("1x2", "pelea") else None
            if s2 and s2["mercado"] != clave and s2["porcentaje"] >= minimo:
                salida.append(s2)      # la misma fija con dos primos: se muestran las dos
    salida.sort(key=lambda s: -s["porcentaje"])
    if real:
        if len(_hecho) > 20:
            _hecho.clear()
        _hecho[pedido] = (time.time(), copy.deepcopy(salida))
    return salida


def partidos(ahora=None):
    """Para el recorrido: [(nombre, {casa: url}, mejor porcentaje visto, minutos que faltan)]."""
    ahora, salida = ahora or time.time(), []
    for g in _grupos():
        urls = {v["casa"]: v["url"] for v in g if v["url"]}
        if len(urls) > 1:
            vistos = [_analizar(g, k, 100, ahora, cuentas=2) for k in {k for v in g for k in v["mercados"]}]
            if _falta(g, ahora) > 0:
                salida.append((f"{g[0]['local']} vs {g[0]['visita']}", urls,
                               max((s["porcentaje"] for s in vistos if s), default=-9), _falta(g, ahora)))
    return salida


def _comun(clave):
    """Los mercados que ya vienen en la lista de partidos, sin abrir el partido."""
    return clave.removeprefix("hnd ").split()[0] in ("1x2", "ambos", "goles", "tres", "ganador", "pelea")


def mirar(f, ahora=None, fresco=180):
    """Para saber si una fija ya avisada sigue: {casa: sus cuotas ahora, o None si la casa quitó esa apuesta}.
    La casa que no está en la respuesta es porque no se está viendo el partido: no se sabe."""
    ahora, clave, salida = ahora or time.time(), f["mercado"].removesuffix(" 2 cuentas"), {}
    with _lock:
        for v in _lecturas.values():
            if v["casa"] not in f["casas"] or v["casa"] in DESCARTADAS or not mismo_partido(v, f):
                continue
            vistos = {k: m for k, m in v["mercados"].items() if ahora - m["visto"] <= fresco}
            if clave not in vistos and not _comun(clave) and all(_comun(k) for k in vistos):
                continue               # solo se leyó la lista, no el partido por dentro: no se sabe si la quitó
            if vistos and not salida.get(v["casa"]):
                salida[v["casa"]] = list(vistos[clave]["cuotas"]) if clave in vistos else None
    return salida


def estado():
    with _lock:
        return {c: sum(1 for v in _lecturas.values() if v["casa"] == c) for c in CASAS}


def avisos(ahora=None):
    ahora = ahora or time.time()
    with _lock:
        return {c: (_contacto.get(c, (0, ""))[1] or "sin lecturas recientes") if ahora - _contacto.get(c, (0, ""))[0] > 90 else _contacto[c][1]
                for c in CASAS}


def tipo(s):
    """Para no repetir casi la misma fija. La de una persona y la de dos en una pelea son distintas: se avisan las dos."""
    return "pelea 2 cuentas" if s["mercado"] == "pelea 2 cuentas" else s["mercado"].split()[0]


def _cuando(s):
    f = s.get("fecha")
    dia = "" if not f else "hoy " if f == time.strftime("%m-%d") else f"{f[3:]}/{f[:2]} "
    return dia + (s["hora"] or "hora sin confirmar")


def en_texto(lista):
    partes = []
    for n, s in enumerate(lista, 1):
        hace = f"{s['segundos']} s" if s["segundos"] < 90 else f"{s['segundos'] // 60} min, confirma las cuotas"
        t = [f"{'SUREBET' if s['porcentaje'] > 0 else 'CERCA'} {n} · {s['porcentaje']} % · vista hace {hace}",
             f"{s['local']} vs {s['visita']} · {_cuando(s)}" + (" · CON DOS CUENTAS" if "2 cuentas" in s["mercado"] else "")]
        ancho = max(len(p["resultado"]) for p in s["patas"])
        for p in s["patas"]:
            t.append(f"  {p['resultado']:<{ancho}} {p['cuota']:>6.2f} → {p['casa'].capitalize():<8} S/ {p['apostar']:.2f}"
                     + (f" * cuenta {p['cuenta']}" if p.get("cuenta") else " *" if p["potenciador"] else "")
                     + (f"  (sirve hasta {p['cuota_minima']:.2f})" if p["cuota_minima"] else ""))
        if s["porcentaje"] > 0:
            t.append(f"  Pones S/ {s['total']:.2f} · ganas mínimo S/ {s['ganancia']:.2f}")
        t += [f"  {d[0].upper()}{d[1:]}" for d in s["dudas"]]
        partes.append("\n".join(t))
    return "\n\n".join(partes)


def _monto_maximo(s):
    """Reparto listo para apostar: si hay tope de Stake se llega a él, si no, S/ 100 en total."""
    patas, cuotas = s["patas"], [p["cuota"] for p in s["patas"]]
    tope = TOPES["stake"]
    if s["mercado"].startswith("1x2") and time.strftime("%Y-%m-%d") <= tope[1]:
        planes = [calcular({"cuotas": cuotas, "modo": "fijo", "fijo": {"resultado": i, "monto": tope[0]}, "redondeo": 0.1})
                  for i, p in enumerate(patas) if p["casa"] == "stake" and p["potenciador"]]
        if planes:
            return min(planes, key=lambda c: c["total"])
    return calcular({"cuotas": cuotas, "total": s["total"] or 100, "redondeo": 0.1, **({"empate": s["empate"]} if s.get("empate") else {})})


def para_grupo(lista):
    """El mensaje para mandar a los primos: todo calculado, solo deciden si apuestan o no."""
    con2 = {(s["local"], s["visita"]) for s in lista if "2 cuentas" in s["mercado"]}
    dias = ("Lunes", "Martes", "Miercoles", "Jueves", "Viernes", "Sabado", "Domingo")
    partes = []
    for s in lista:
        if s["porcentaje"] <= 0 or (s["mercado"] == "1x2" and (s["local"], s["visita"]) in con2):
            continue
        plan = _monto_maximo(s)
        if plan["ganancia_minima"] <= 0:
            continue
        cuando = s["hora"] or "hora por confirmar"
        if s["fecha"]:
            dia = date.today() + timedelta(days=_dia(s["fecha"], time.time()))
            cuando = f"{dias[dia.weekday()]} {dia.day}/{dia.month}, {cuando}"
        t = [f"{s['local']} vs {s['visita']}", cuando, ""]
        for p, fila in zip(s["patas"], plan["resultados"]):
            quien = f"PERSONA {p['cuenta']} - " if p.get("cuenta") else ""
            mejora = " (potenciador)" if p["potenciador"] else ""
            t += [f"{quien}{p['casa'].upper()}", f"{p['resultado']}", f"Cuota {p['cuota']:.2f}{mejora}", f"PONER S/ {fila['apostar']:.2f}", ""]
        t += [f"TOTAL: S/ {plan['total']:.2f}", f"GANAN: S/ {plan['ganancia_minima']:.2f}"]
        partes.append("\n".join(t))
    return "\n\n----------------\n\n".join(partes) + "\n\nFalta confirmacion" if partes else ""


if __name__ == "__main__":
    import json, os, urllib.request
    from llave import llave
    sys.stdout.reconfigure(encoding="utf-8")
    minimo = -3 if "--casi" in sys.argv else 0
    puerto = os.environ.get("SUREBETS_PUERTO") or 8790
    try:
        r = json.load(urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{puerto}/api/lista?minimo={minimo}", headers={"X-Llave": llave()}), timeout=10))
    except OSError:
        sys.exit("El servidor está apagado: python servidor/servidor.py")
    if "--grupo" in sys.argv:
        print(para_grupo(r["surebets"]) or "Por ahora no hay fijas.")
        sys.exit()
    print("Partidos encontrados:", ", ".join(f"{c} {n}" for c, n in r["estado"].items()))
    print("Países y copas revisados:", r["ligas"], "· mirando:", r["mirando"], "\n")
    for c, a in r["avisos"].items():
        if a:
            print(f"  {c}: {a}")
    print(en_texto(r["surebets"][:20]) or "Por ahora no hay surebets.")
