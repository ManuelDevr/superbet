"""Aprende a qué horas salen más fijas buenas y avisa antes de los picos.
Por cada día y hora guarda cuántos minutos se estuvo mirando y cuántas fijas buenas nuevas salieron (90 días, unos KB).
El porcentaje es simple: de los días que se miró esa hora, en cuántos hubo pico. Con menos de 5 días no dice nada.
Ver lo aprendido: python servidor/horas.py"""
import sys, time

import usuarios

BUENA, PICO = 20.0, 1          # solo las más altas, las blancas (Jeremy), y cuántas nuevas en la hora para contarla como pico
DIAS_MIN, SEGURO, GUARDA = 5, 0.6, 90
ANTES, RESUMEN = 10, 22        # minutos antes de avisar, y hora del aviso de la noche
CALENTAR = 900                 # al prender aparecen muchas de golpe: esos minutos no cuentan
_arranque = time.time()


def _ruta():
    return usuarios.DATOS / "horas.json"


def _leer():
    try:
        return {"dias": {}, "avisos": {}, **usuarios.leer(_ruta(), {})}
    except ValueError:
        return {"dias": {}, "avisos": {}}


def anotar(segundos, buenas, ahora=None):
    """Suma el tiempo mirado y las fijas buenas que acaban de aparecer."""
    ahora = ahora or time.time()
    if ahora - _arranque < CALENTAR:
        return
    d, t = _leer(), time.localtime(ahora)
    h = d["dias"].setdefault(time.strftime("%Y-%m-%d", t), {}).setdefault(f"{t.tm_hour:02d}", [0, 0])
    h[0], h[1] = h[0] + segundos, h[1] + buenas
    for dia in sorted(d["dias"])[:-GUARDA]:
        del d["dias"][dia]
    usuarios.escribir(_ruta(), d)


def aprendido(d=None):
    """[{hora, dias, aciertos, seguro, promedio}] de las horas miradas (al menos media hora) suficientes días."""
    d, salida = d or _leer(), []
    for h in range(24):
        vistos = [x[f"{h:02d}"] for x in d["dias"].values() if x.get(f"{h:02d}", [0])[0] >= 1800]
        if len(vistos) >= DIAS_MIN:
            aciertos = sum(n >= PICO for _, n in vistos)
            salida.append({"hora": h, "dias": len(vistos), "aciertos": aciertos, "seguro": aciertos / len(vistos),
                           "promedio": sum(n for _, n in vistos) / len(vistos)})
    return salida


def picos(d=None):
    """Las 3 mejores horas: pasan seguido y traen bastante más que una hora cualquiera."""
    todas = aprendido(d)
    if len(todas) < 6:         # sin otras horas no hay con qué comparar
        return []
    normal = sum(x["promedio"] for x in todas) / len(todas)
    buenas = [x for x in todas if x["seguro"] >= SEGURO and x["promedio"] >= normal * 1.5]
    return sorted(buenas, key=lambda x: (-x["seguro"], -x["promedio"]))[:3]


def _doce(h):
    return f"{h % 12 or 12} {'a. m.' if h < 12 else 'p. m.'}"


def _linea(x):
    return f"{_doce(x['hora'])}: {x['seguro'] * 100:.0f} % (pasó {x['aciertos']} de {x['dias']} días, {x['promedio']:.1f} blancas por día)"


def aviso(ahora=None):
    """El mensaje que toca mandar en este momento, o None. Devuelve (texto, si debe sonar)."""
    ahora = ahora or time.time()
    d, t = _leer(), time.localtime(ahora)
    hoy, ps = time.strftime("%Y-%m-%d", t), picos()
    if not ps:
        return None
    pronto = time.localtime(ahora + ANTES * 60)
    x = next((x for x in ps if x["hora"] == pronto.tm_hour and pronto.tm_hour != t.tm_hour), None)
    if x:
        clave, texto, suena = f"{hoy} pico {x['hora']}", f"ATENTOS: en {ANTES} minutos suelen salir BLANCAS (20 % o más)\n{_linea(x)}", True
    elif t.tm_hour == RESUMEN:
        clave, suena = f"{hoy} noche", False
        texto = "MEJORES HORAS PARA LAS BLANCAS\n" + "\n".join(_linea(x) for x in sorted(ps, key=lambda x: (x["hora"] < RESUMEN, x["hora"])))
    else:
        return None
    if clave in d["avisos"]:
        return None
    d["avisos"] = {k: v for k, v in d["avisos"].items() if ahora - v < 3 * 86400}
    d["avisos"][clave] = ahora
    usuarios.escribir(_ruta(), d)
    return texto, suena


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    d = _leer()
    print(f"Días mirados: {len(d['dias'])} (hacen falta {DIAS_MIN} por hora para empezar a avisar)")
    for x in aprendido(d):
        print(" ", _linea(x), "<- PICO" if x["hora"] in [p["hora"] for p in picos(d)] else "")
