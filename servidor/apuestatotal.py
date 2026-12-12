"""Lee las cuotas reales de Apuesta Total: las que muestra su página (motor en prod20392.kmianko.com).
Entra como cualquier visitante, diciendo que es un programa: si lo rechazan, para media hora y no insiste.
Probarlo: python servidor/apuestatotal.py"""
import gzip, http.cookiejar, json, sys, threading, time, urllib.error, urllib.parse, urllib.request

import buscador

BASE, QUIEN = "https://prod20392.kmianko.com", "lector-cuotas/1.0"
LISTA, CADA, PARTIDOS, LOTE, DIAS, CASTIGO = 300, 20, 60, 10, 6, 1800
# código de la casa -> nuestro mercado. Los de equipo se asignan por el identificador del equipo, no por el nombre
TOTALES = {"OU200": "goles", "OU615": "corners", "OU619": "corners", "OU6010": "tarjetas", "OU2083": "remates", "OU121": "arco",
           "OU22": "faltas", "OU2086": "offsides", "OU5119": "meta", "OU5115": "banda", "OU1": "goles1t", "OU14": "corners1t",
           "OU4301": "tarjetas1t"}
EQUIPO = {"OU7": "goles", "OU1445": "corners", "OU1967": "tarjetas", "OU1968": "tarjetas", "OU2078": "remates", "OU2079": "remates",
          "OU1969": "arco", "OU1970": "arco", "OU1971": "faltas", "OU1972": "faltas", "OU1973": "offsides", "OU1974": "offsides",
          "OU5120": "meta", "OU5116": "banda", "OU257": "goles1t", "OU3569": "corners1t", "OU6031": "tarjetas1t", "OU6032": "tarjetas1t"}
CODIGOS = "|".join(["ML0", "QA158", *TOTALES, *EQUIPO])
DEPORTE = {"1": "futbol", "43": "ufc-box", "20": "ufc-box", "2": "basquet", "6": "tenis", "8": "hockey", "19": "voley"}
TOPE = {"futbol": PARTIDOS, "ufc-box": 25, "basquet": 25, "tenis": 40, "hockey": 20, "voley": 20}
PIDE = {"futbol": CODIGOS, "ufc-box": "ML0|OU0", "basquet": "ML0|OU0|OU677|HC0", "tenis": "ML0|OU0|HC0", "hockey": "ML0", "voley": "ML0"}
UNO_A_UNO = buscador.DE_DOS            # la hora cambia de una casa a otra
MUJERES = ("(f)", "femen", "women", "mujeres", "damas")      # hay equipos con el mismo nombre en los dos


class Rechazado(Exception):
    pass


class _Sitio:
    def __init__(self):
        self.galletas = http.cookiejar.CookieJar()
        self.abrir = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.galletas))

    def _pedir(self, ruta):
        c = {x.name: x.value for x in self.galletas}
        h = {"User-Agent": QUIEN, "Accept": "application/json, text/html", "Accept-Encoding": "gzip", "Referer": BASE + "/es-pe/spbkv3"}
        if "authorization" in c:           # el pase de invitado que da la página a cualquiera
            h["Authorization"], h["Session"] = c["authorization"], c.get("session", "")
        with self.abrir.open(urllib.request.Request(BASE + ruta, headers=h), timeout=25) as r:
            b = r.read()
            return gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b

    def json(self, ruta):
        for intento in range(2):
            try:
                if not len(self.galletas):
                    self._pedir("/es-pe/spbkv3")
                return json.loads(self._pedir(ruta))
            except urllib.error.HTTPError as e:
                cuerpo = e.read()
                if cuerpo[:2] == b"\x1f\x8b":
                    cuerpo = gzip.decompress(cuerpo)
                if b"token" in cuerpo.lower() and not intento:
                    self.galletas.clear()  # se venció el pase: se pide otro, una vez
                    continue
                if e.code in (401, 403, 429):
                    raise Rechazado(f"HTTP {e.code}") from None
                raise


def _fecha_hora(ms):
    t = time.localtime(ms / 1000)
    return time.strftime("%m-%d", t), time.strftime("%H:%M", t)


def _equipos(ev):
    p = {x.get("VenueRole"): x for x in ev.get("Participants") or []}
    return p.get("Home"), p.get("Away")


def elegir(eventos, ahora):
    """Los partidos de cada deporte que también tienen las otras casas, los más próximos (y Turquía) primero."""
    with buscador._lock:
        refs = {}
        for v in buscador._lecturas.values():
            if v["casa"] in ("betano", "betsson", "1xbet", "olimpo", "doradobet") and v["fecha"] and v["hora"]:
                d = buscador._deporte(v)       # en las peleas la hora cambia de una casa a otra
                refs.setdefault((d, v["fecha"], v["hora"] if d not in UNO_A_UNO else ""), []).append(v)
    salida = []
    for e in eventos:
        d = DEPORTE.get(e.get("SportId"))
        if not d or e.get("Type") != "Fixture" or e.get("IsLive") or e.get("IsSuspended"):
            continue
        falta, (l, v) = e["StartEventDate"] / 1000 - ahora, _equipos(e)
        if not l or not v or not 60 < falta < DIAS * 86400:
            continue
        f, h = _fecha_hora(e["StartEventDate"])
        yo = {"deporte": d, "local": l["Name"], "visita": v["Name"], "fecha": f, "hora": h}
        if d in ("hockey", "voley") and any(x in str(e.get("LeagueName")).lower() for x in MUJERES):
            continue
        if d == "tenis" and "/" in l["Name"] + v["Name"]:
            continue               # dobles
        if d in UNO_A_UNO and buscador._esquina(v["Name"]) < buscador._esquina(l["Name"]):
            yo["local"], yo["visita"] = yo["visita"], yo["local"]
        if any(buscador.mismo_partido(yo, r) for r in refs.get((d, f, h if d not in UNO_A_UNO else ""), ())):
            salida.append((d, e.get("RegionCode") != "TR" and falta > 86400, falta, e))
    salida.sort(key=lambda x: x[1:3])
    return [e for d in TOPE for e in [x[3] for x in salida if x[0] == d][:TOPE[d]]]


def _totales(o, nombre, vivas):
    lineas = {}
    for t, pts, x in vivas:
        if x > 1 and isinstance(pts, (int, float)) and pts % 1 == 0.5 and t in ("Más de", "Menos de"):
            lineas.setdefault(pts, {})[t] = x
    for pts, c in lineas.items():
        if len(c) == 2:
            o.setdefault(f"{nombre} {pts:.1f}", {"cuotas": [c["Más de"], c["Menos de"]]})


def _otros(o, deporte, cod, vivas, quien):
    """Mercados de UFC, box y básquet."""
    if cod == "ML0":
        c = {t: x for t, _, x in vivas if x > 1}
        if set(c) == {"Local", "Visita"}:
            o["pelea" if deporte == "ufc-box" else "ganador"] = {"cuotas": [c["Local"], c["Visita"]]}
        elif set(c) == {"Local", "Empate", "Visita"} and deporte == "hockey":
            o["1x2"] = {"cuotas": [c["Local"], c["Empate"], c["Visita"]]}
    elif cod == "OU0":
        _totales(o, {"basquet": "puntos total", "tenis": "sets total"}.get(deporte, "asaltos total"), vivas)
    elif cod == "OU677" and quien:
        _totales(o, f"puntos {quien}", vivas)
    elif cod == "HC0":                 # cada equipo trae su propia línea: -1.5 de uno es +1.5 del otro
        c = {}
        for t, pts, x in vivas:
            if x > 1 and isinstance(pts, (int, float)) and pts % 1 == 0.5 and t in ("Local", "Visita"):
                c.setdefault(pts if t == "Local" else -pts, {})[t] = x
        for pts, p in c.items():
            if len(p) == 2:
                o.setdefault(f"hnd {'sets' if deporte == 'tenis' else 'puntos'} {pts:+.1f}", {"cuotas": [p["Local"], p["Visita"]]})


def leer(eventos, mercados):
    """Pasa los mercados de la casa al formato de buscador.guardar."""
    por = {}
    for m in mercados:
        if not m.get("IsSuspended") and not m.get("IsRemoved") and not m.get("IsLive"):
            por.setdefault(m.get("EventId"), []).append(m)
    salida = []
    for e in eventos:
        (l, v), o, d = _equipos(e), {}, DEPORTE[e.get("SportId", "1")]
        lados = {l["_id"]: "local", v["_id"]: "visita"}
        for m in por.get(e["_id"], ()):
            cod = m["MarketType"]["_id"]
            vivas = [(s.get("OutcomeType"), s.get("Points"), float((s.get("DisplayOdds") or {}).get("Decimal") or 0))
                     for s in m.get("Selections") or [] if not s.get("IsDisabled") and not s.get("IsRemoved")]
            if d != "futbol":
                _otros(o, d, cod, vivas, lados.get(str(m.get("ParticipantMapping"))))
                continue
            if cod in ("ML0", "QA158"):
                c = {t: x for t, _, x in vivas if x > 1}
                orden = ("Local", "Empate", "Visita") if cod == "ML0" else ("Local", "Visita")     # en QA158, Local es "sí"
                if set(orden) == set(c):
                    o["1x2" if cod == "ML0" else "ambos"] = {"cuotas": [c[k] for k in orden]}
                continue
            if cod in TOTALES:
                cosa, quien = TOTALES[cod], "total"
            elif cod in EQUIPO:
                cosa, quien = EQUIPO[cod], lados.get(str(m.get("ParticipantMapping")))
            else:
                continue
            if not quien:
                continue
            _totales(o, f"{cosa} {quien}", vivas)
        if o:
            f, h = _fecha_hora(e["StartEventDate"])
            salida.append({"deporte": d, "local": l["Name"], "visita": v["Name"], "fecha": f, "hora": h, "mercados": o,
                           "url": "https://www.apuestatotal.com/apuestas-deportivas"})
    return salida


def _lotes(eventos):
    for d in TOPE:
        l = [e for e in eventos if DEPORTE[e["SportId"]] == d]
        yield from (l[i:i + LOTE] for i in range(0, len(l), LOTE))


class Lector:
    def __init__(self):
        self.sitio, self.eventos, self.ts = _Sitio(), [], 0

    def paso(self):
        ahora = time.time()
        if ahora - self.ts > LISTA:
            self.eventos, self.ts = self.sitio.json("/api/pulse/snapshot/events?lang=ES-PE"), ahora
            # solo lo que sirve: la lista entera pesa 4 MB
            self.eventos = [e for e in self.eventos if e.get("SportId") in DEPORTE and e.get("Type") == "Fixture"]
        mios, n = elegir(self.eventos, ahora), 0
        for lote in _lotes(mios):
            q = "|".join(e["_id"] for e in lote) + ":" + PIDE[DEPORTE[lote[0]["SportId"]]]
            lista = leer(lote, self.sitio.json("/api/eventlist/eu/markets/all?markets=" + urllib.parse.quote(q)))
            n += buscador.guardar("apuestatotal", lista, fuente="kmianko")
            time.sleep(1)
        return n


def vigilar():
    lector = Lector()
    time.sleep(15)                 # primero que lean las otras casas
    while True:
        espera = CADA
        try:
            if not lector.paso():
                espera = 10
        except Rechazado as e:     # no se insiste ni se disfraza
            buscador.guardar("apuestatotal", [], error=f"Apuesta Total no dejó leer ({e}): pausa 30 min", fuente="kmianko")
            espera = CASTIGO
        except Exception as e:
            buscador.guardar("apuestatotal", [], error=f"error: {type(e).__name__}", fuente="kmianko")
            print("apuestatotal:", type(e).__name__, e, flush=True)
            espera = 60
        time.sleep(espera)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    L = Lector()
    evs = [e for e in L.sitio.json("/api/pulse/snapshot/events?lang=ES-PE") if e["SportId"] == "1" and e["Type"] == "Fixture"]
    uno = [e for e in evs if "Manchester City" in str(_equipos(e)[0] or "") and "Chelsea" in str(_equipos(e)[1] or "")][:1] or evs[:1]
    for p in leer(uno, L.sitio.json("/api/eventlist/eu/markets/all?markets=" + urllib.parse.quote(uno[0]["_id"] + ":" + CODIGOS))):
        print(p["local"], "vs", p["visita"], p["fecha"], p["hora"])
        for k, m in p["mercados"].items():
            print("  ", k, m["cuotas"])
