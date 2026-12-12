"""Arma el mensaje para los primos con las mejores fijas, todo calculado. Solo deciden sí o no.
python servidor/mensaje.py            las nuevas (no repite las ya mandadas)
python servidor/mensaje.py --todas    también las ya mandadas
python servidor/mensaje.py --mandado  muestra las nuevas y las marca como mandadas
--dia hoy | manana | 13/12             solo las de ese día
--casas betano,apuestatotal             solo entre esas casas
Con --monto 200 reparte S/ 200 en vez de S/ 100. Salen por fecha y, dentro de cada día, primero lo que más paga."""
import sys, time
from datetime import date, timedelta

import buscador, usuarios
from calculo import calcular

MAXIMO, POR_PARTIDO, MINIMO, ANTES = 8, 2, 1.0, 10     # cuántas, cuántas del mismo partido, % y minutos antes de empezar
SEGURAS = ("1x2", "ambos", "goles", "corners", "tres", "ganador", "puntos", "pelea")         # se cuentan igual en todas las casas
SOSPECHOSAS = ()                   # Jeremy (2026-12-09): incluir también saques de meta ("todo suma")
DIAS = ("Lunes", "Martes", "Miercoles", "Jueves", "Viernes", "Sabado", "Domingo")


def _ruta():
    return usuarios.DATOS / "mandadas.json"


def segura(s):
    return s["mercado"].split()[0] in SEGURAS and s.get("deporte") != "tenis"      # si uno se retira, cada casa paga distinto


def dia_de(s, ahora=None):
    """Días que faltan para el partido (0 = hoy); None si no se sabe."""
    return buscador._dia(s["fecha"], ahora or time.time()) if s["fecha"] else None


def por_fecha(lista, ahora=None):
    def orden(s):
        d = dia_de(s, ahora)
        return (999 if d is None else d, -s["porcentaje"])
    return sorted(lista, key=orden)


def filtrar_dia(lista, dia, ahora=None):
    ahora = ahora or time.time()
    if dia in ("hoy", "manana", "mañana"):
        return [s for s in lista if dia_de(s, ahora) == (0 if dia == "hoy" else 1)]
    d, m = (int(x) for x in dia.split("/"))
    return [s for s in lista if s["fecha"] == f"{m:02d}-{d:02d}"]


def elegir(lista, mandadas=(), ahora=None):
    """Las seguras primero y después por ganancia; sin repetir y sin llenar todo con un solo partido."""
    ahora = ahora or time.time()
    dos = [s for s in lista if "2 cuentas" in s["mercado"]]
    salida = []
    for s in sorted(lista, key=lambda s: (not segura(s), -s["porcentaje"])):
        if s["mercado"].split()[0] in SOSPECHOSAS or s["porcentaje"] < MINIMO or (len({p["casa"] for p in s["patas"]}) < 2 and not any(p.get("cuenta") for p in s["patas"])):
            continue
        if any(p["casa"] == "stake" and not p.get("empate") for p in s["patas"]) and not any(p["potenciador"] for p in s["patas"]):
            continue           # Stake solo lo usan para los super aumentos
        if s["mercado"] == "1x2" and any(buscador.mismo_partido(s, d) for d in dos):
            continue           # ya va la versión con dos cuentas, que paga más
        if s["hora"] and s["fecha"] and buscador._falta([s], ahora) < ANTES:
            continue
        # se vuelve a mandar solo si mejoró bastante
        if any(m["mercado"] == s["mercado"] and buscador.mismo_partido(m, s) and s["porcentaje"] < m["porcentaje"] + 2
               for m in mandadas):
            continue
        tipo = buscador.tipo(s)
        mismas = [x for x in salida if buscador.mismo_partido(x, s)]
        if len(mismas) >= POR_PARTIDO or any(buscador.tipo(x) == tipo for x in mismas):
            continue           # tiros 14.5, 15.5 y 16.5 del mismo partido son casi la misma fija
        salida.append(s)
    return salida[:MAXIMO]


def reparto(s, monto=100):
    """Cuánto poner en cada una; con potenciador de Stake, sin pasarse del tope por persona."""
    cuotas = [p["cuota"] for p in s["patas"]]
    extra = {"empate": s["empate"]} if s.get("empate") else {}
    planes, hoy = [], time.strftime("%Y-%m-%d")
    for i, p in enumerate(s["patas"]):
        tope = buscador.tope_pata(p, s["mercado"], hoy, s["local"], s["visita"])
        if tope:
            planes.append(calcular({"cuotas": cuotas, "modo": "fijo", "fijo": {"resultado": i, "monto": tope}, "redondeo": 0.1, **extra}))
    # en Stake se llega hasta el tope; en las demás, el monto pedido si entra
    if not any(p["casa"] == "stake" and p["potenciador"] for p in s["patas"]) or not planes:
        planes.append(calcular({"cuotas": cuotas, "total": monto, "redondeo": 0.1, **extra}))
    return min(planes, key=lambda c: c["total"])


def de_dos(s):
    """Para distinguir la fija que se hace entre dos personas."""
    return " (2 jugadores)" if any(p.get("cuenta") for p in s["patas"]) else ""


def sin_tope(s):
    """¿Lleva un super aumento del que no se sabe cuánto deja apostar?"""
    hoy = time.strftime("%Y-%m-%d")
    return any(p["potenciador"] and not buscador.tope_pata(p, s["mercado"], hoy, s["local"], s["visita"]) for p in s["patas"])


def _cuando(s):
    h = s["hora"] or "hora por confirmar"
    if not s["fecha"]:
        return h
    d = date.today() + timedelta(days=buscador._dia(s["fecha"], time.time()))
    return f"{DIAS[d.weekday()]} {d.day}/{d.month}, {h}"


def texto(lista, monto=100):
    partes = []
    antes = None
    for s in por_fecha(lista):
        plan = reparto(s, monto)
        if plan["ganancia_minima"] <= 0:
            continue
        d = dia_de(s)
        titulo = {None: "FECHA POR CONFIRMAR", 0: "HOY", 1: "MANANA"}.get(d) or _cuando(s).split(",")[0].upper()
        t = [f"=== {titulo} ===", ""] if titulo != antes else []
        antes = titulo
        t += [f"{s['local']} vs {s['visita']}", _cuando(s), ""]
        for p, fila in zip(s["patas"], plan["resultados"]):
            t += [(f"PERSONA {p['cuenta']} - " if p.get("cuenta") else "") + p["casa"].upper(), p["resultado"],
                  f"Cuota {p['cuota']:.2f}" + (" (potenciador)" if p["potenciador"] else ""), f"PONER S/ {fila['apostar']:.2f}", ""]
        t += [f"TOTAL: S/ {plan['total']:.2f}", f"GANAN: S/ {plan['ganancia_minima']:.2f}"]
        if sin_tope(s):
            t.append("Revisar el tope del super aumento")
        if not segura(s):
            t.append("Falta confirmacion")
        partes.append("\n".join(t))
    return "\n\n----------------\n\n".join(partes)


def anotar(lista, ahora=None):
    ahora = ahora or time.time()
    viejas = [m for m in usuarios.leer(_ruta(), []) if ahora - m["cuando"] < 10 * 86400]
    nuevas = [{"cuando": ahora, "deporte": s.get("deporte", "futbol"), **{k: s[k] for k in ("local", "visita", "hora", "fecha", "mercado", "porcentaje")}} for s in lista]
    usuarios.escribir(_ruta(), (viejas + nuevas)[-500:])


if __name__ == "__main__":
    import json, os, urllib.request
    from llave import llave
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        r = json.load(urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{os.environ.get('SUREBETS_PUERTO') or 8790}/api/lista" + ("?casas=" + sys.argv[sys.argv.index("--casas") + 1] if "--casas" in sys.argv else ""), headers={"X-Llave": llave()}), timeout=10))
    except OSError:
        sys.exit("El servidor está apagado.")
    monto = float(sys.argv[sys.argv.index("--monto") + 1]) if "--monto" in sys.argv else 100
    lista = r["surebets"]
    if "--dia" in sys.argv:
        lista = filtrar_dia(lista, sys.argv[sys.argv.index("--dia") + 1])
    elegidas = elegir(lista, [] if "--todas" in sys.argv else usuarios.leer(_ruta(), []))
    print(texto(elegidas, monto) or "No hay fijas nuevas por ahora.")
    if "--mandado" in sys.argv:
        anotar(elegidas)
