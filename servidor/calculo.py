"""Calculadora de surebets. Todo el cálculo vive aquí, en el servidor (regla de Jeremy:
la app no tiene fórmulas). Solo Python estándar."""
from itertools import product

NIVELES = (   # (desde %, nivel, mensaje)
    (10.0, "rojo", "Ganancia muy alta: posible error de cuota, la casa puede anularla."),
    (5.0, "amarillo", "Ganancia alta: revisa bien las cuotas y el mercado antes de apostar."),
    (0.0, "verde", "Surebet normal."),
)


MINIMA = 1.0        # S/ que como mínimo se le ponen al empate


class ErrorDeDatos(ValueError):
    """Datos mal escritos: el mensaje se le muestra tal cual a la persona."""


def _numero(valor, nombre):
    try:
        n = float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        raise ErrorDeDatos(f"{nombre}: escribe un número.")
    if n != n or n in (float("inf"), float("-inf")):
        raise ErrorDeDatos(f"{nombre}: escribe un número.")
    return n


def _cuotas(lista):
    if not isinstance(lista, list) or not 2 <= len(lista) <= 6:
        raise ErrorDeDatos("Pon entre 2 y 6 cuotas (una por cada resultado).")
    cuotas = [_numero(c, f"Cuota {i}") for i, c in enumerate(lista, 1)]
    for i, c in enumerate(cuotas, 1):
        if not 1.01 <= c <= 1000:
            raise ErrorDeDatos(f"Cuota {i}: tiene que estar entre 1.01 y 1000.")
    return cuotas


def _nivel(pct, potenciador):
    if pct <= 0:
        return "no", "No es surebet: en algún resultado pierdes plata."
    if potenciador:
        return "potenciador", ("Ganancia por potenciador: revisa el monto máximo y las condiciones "
                               "de la promoción, y que cada cuenta sea de una persona distinta.")
    for desde, nivel, mensaje in NIVELES:
        if pct >= desde:
            return nivel, mensaje


def _cobros(montos, cuotas, empate=None):
    """Lo que se cobra en cada resultado. Si empatan, además vuelve lo apostado en las casas que devuelven."""
    cobros = [m * c for m, c in zip(montos, cuotas)]
    if empate:
        cobros[empate[0]] += sum(montos[j] for j in empate[1])
    return cobros


def _empate(dato, n):
    """(posición del empate, posiciones de las apuestas que se devuelven si empatan) o None."""
    if not dato:
        return None
    try:
        i, dev = int(dato["resultado"]), sorted({int(j) for j in dato.get("devuelven") or []})
    except (TypeError, ValueError, KeyError, AttributeError):
        raise ErrorDeDatos("Empate mal escrito.")
    if not 0 <= i < n or any(not 0 <= j < n or j == i for j in dev):
        raise ErrorDeDatos("Empate mal escrito.")
    return i, dev


def _redondear(montos, cuotas, paso, fijo=None, tope=None, empate=None):
    """Prueba redondear cada monto hacia abajo o hacia arriba (máx. 64 combinaciones) y se queda
    con la que deja la mayor ganancia en el peor resultado. El monto fijo no se toca
    y en el modo total nunca se pasa de la plata que puso la persona (tope)."""
    if not paso:
        return [round(m, 2) for m in montos]
    opciones = []
    for i, m in enumerate(montos):
        if i == fijo:
            opciones.append([m])
        else:
            abajo = int(m / paso + 1e-9) * paso
            opciones.append(sorted({round(abajo, 2), round(abajo + paso, 2)} - {0.0}) or [round(paso, 2)])
    mejor, mejor_peor = None, None
    for combo in product(*opciones):
        total = sum(combo)
        if tope is not None and total > tope + 1e-6:
            continue
        peor = min(_cobros(combo, cuotas, empate)) - total
        if mejor is None or peor > mejor_peor + 1e-9:
            mejor, mejor_peor = list(combo), peor
    if mejor is None:
        raise ErrorDeDatos("La plata no alcanza con ese redondeo: usa uno más chico.")
    return [round(m, 2) for m in mejor]


def calcular(datos):
    """datos (lo que manda la app):
      cuotas:      [3.04, 4.0, 4.5]
      nombres:     ["Arsenal", "Empate", "Real Madrid"]   (opcional)
      modo:        "total" (repartir una plata) | "fijo" (a un resultado le meto X)
      total:       plata a repartir (modo total)
      fijo:        {"resultado": 0, "monto": 70} (modo fijo; resultado = posición, desde 0)
      redondeo:    0 | 0.1 | 0.5 | 1 | 5 (a qué montos redondear lo que se apuesta)
      personas:    cuántas personas se reparten la operación (1 a 10)
      potenciador: true si alguna cuota viene de una promoción
      empate:      {"resultado": 1, "devuelven": [0, 2]}   (opcional, peleas) si sale el resultado 1, las casas de las apuestas
                   0 y 2 devuelven la plata: entonces el empate solo tiene que cubrir lo que falta, y se pone mucho menos
    """
    if not isinstance(datos, dict):
        raise ErrorDeDatos("Faltan los datos.")
    cuotas = _cuotas(datos.get("cuotas"))
    n = len(cuotas)
    nombres = datos.get("nombres") or []
    nombres = [str(nombres[i])[:40] if i < len(nombres) and str(nombres[i]).strip() else f"Resultado {i + 1}"
               for i in range(n)]
    paso = _numero(datos.get("redondeo", 0) or 0, "Redondeo")
    if paso not in (0, 0.1, 0.5, 1, 5, 10):
        raise ErrorDeDatos("Redondeo: elige 0, 0.1, 0.5, 1, 5 o 10.")
    personas = int(_numero(datos.get("personas", 1) or 1, "Personas"))
    if not 1 <= personas <= 10:
        raise ErrorDeDatos("Personas: entre 1 y 10.")

    inversas = [1 / c for c in cuotas]
    empate = _empate(datos.get("empate"), n)
    if empate:
        inversas[empate[0]] *= max(0.0, 1 - sum(inversas[j] for j in empate[1]))
    suma = sum(inversas)
    modo = datos.get("modo", "total")
    fijo_i = None
    if modo == "total":
        total = _numero(datos.get("total"), "Plata total")
        if not 1 <= total <= 1_000_000:
            raise ErrorDeDatos("Plata total: entre 1 y 1 000 000.")
        exactos = [total * inv / suma for inv in inversas]
        if empate and exactos[empate[0]] < MINIMA < total:       # ninguna casa deja poner menos
            resto = suma - inversas[empate[0]]
            exactos = [MINIMA if i == empate[0] else (total - MINIMA) * inv / resto for i, inv in enumerate(inversas)]
    elif modo == "fijo":
        fijo = datos.get("fijo") or {}
        fijo_i = int(_numero(fijo.get("resultado"), "Resultado fijo"))
        if not 0 <= fijo_i < n:
            raise ErrorDeDatos("Resultado fijo: elige uno de los resultados.")
        monto = _numero(fijo.get("monto"), "Monto fijo")
        if not 0.1 <= monto <= 1_000_000:
            raise ErrorDeDatos("Monto fijo: entre 0.1 y 1 000 000.")
        if not inversas[fijo_i]:
            raise ErrorDeDatos("Resultado fijo: elige otro de los resultados.")
        cobro = monto / inversas[fijo_i]
        exactos = [monto if i == fijo_i else cobro * inv for i, inv in enumerate(inversas)]
        if empate and empate[0] != fijo_i:
            exactos[empate[0]] = max(exactos[empate[0]], MINIMA)
    else:
        raise ErrorDeDatos("Modo: 'total' o 'fijo'.")

    montos = _redondear(exactos, cuotas, paso, fijo_i, total if modo == "total" else None, empate)
    total_real = round(sum(montos), 2)
    filas = []
    for nombre, c, m, cobro in zip(nombres, cuotas, montos, _cobros(montos, cuotas, empate)):
        cobra = round(cobro, 2)
        filas.append({"nombre": nombre, "cuota": c, "apostar": m, "cobra": cobra,
                      "ganancia": round(cobra - total_real, 2)})
    peor = min(f["ganancia"] for f in filas)
    mejor = max(f["ganancia"] for f in filas)
    pct_teorico = round((1 / suma - 1) * 100, 2)
    pct_real = round(peor / total_real * 100, 2) if total_real else 0.0
    nivel, mensaje = _nivel(pct_real, bool(datos.get("potenciador")))
    return {
        "es_surebet": peor > 0,
        "porcentaje": pct_teorico,           # lo que da la fórmula, sin redondear montos
        "porcentaje_real": pct_real,         # con los montos redondeados
        "total": total_real,
        "ganancia_minima": peor,
        "ganancia_maxima": mejor,
        "resultados": filas,
        "nivel": nivel,
        "mensaje": mensaje,
        "personas": [{"persona": i + 1,
                      "pone": round(total_real / personas, 2),
                      "gana_minimo": round(peor / personas, 2)} for i in range(personas)],
    }
