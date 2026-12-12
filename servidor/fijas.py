"""Guarda las fijas que se encuentran: cada una una sola vez, como máximo 30 días y 1000 fijas (menos de 1 MB en disco).
Verlas: python servidor/fijas.py"""
import sys, threading, time

import avisos, buscador, horas, usuarios

DIAS, MAXIMO, CADA, AVISA = 30, 1000, 21, 3      # guarda cada 21 s (para no gastar el disco) y avisa cada 3
_lock = threading.Lock()
_lista = None


def _ruta():
    return usuarios.DATOS / "fijas.json"


def _cargar():
    try:
        return usuarios.leer(_ruta(), [])
    except ValueError:          # archivo dañado: se aparta, no se pierde
        _ruta().replace(_ruta().with_suffix(".danado"))
        return []


def anotar(surebets, ahora=None, buenas=None):
    """Suma las nuevas y actualiza las repetidas. En `buenas` deja las que recién llegaron a ser buenas."""
    global _lista
    ahora = ahora or time.time()
    with _lock:
        if _lista is None:
            _lista = _cargar()
        for s in surebets:
            vista = round(ahora - s["segundos"])
            f = next((x for x in _lista if x["mercado"] == s["mercado"] and buscador.mismo_partido(x, s)
                      and ahora - x["ultima"] < 10 * 86400), None)
            es = s["porcentaje"] >= horas.BUENA
            estreno = es and not (f or {}).get("buena")
            if estreno and buenas is not None and not any(buscador.mismo_partido(b, s) and b["mercado"].split()[0] == s["mercado"].split()[0] for b in buenas):
                buenas.append(s)   # tiros 14.5 y 15.5 del mismo partido cuentan como una
            patas = [{k: p[k] for k in ("resultado", "casa", "cuota")} for p in s["patas"]]
            if f is None:
                f = {"deporte": s.get("deporte", "futbol"), "primera": vista, "maximo": s["porcentaje"], **{k: s[k] for k in ("local", "visita", "hora", "fecha", "mercado")}}
                _lista.append(f)
            f.update(ultima=vista, porcentaje=s["porcentaje"], maximo=max(f["maximo"], s["porcentaje"]), patas=patas,
                     buena=es or f.get("buena", False), hora=s["hora"] or f["hora"], fecha=s["fecha"] or f["fecha"])
        limpia = sorted((x for x in _lista if ahora - x["ultima"] < DIAS * 86400), key=lambda x: x["ultima"])[-MAXIMO:]
        cambio = bool(surebets) or len(limpia) != len(_lista)
        _lista = limpia
        if cambio:
            usuarios.escribir(_ruta(), _lista)
        return len(_lista)


def vigilar():
    vuelta = 0
    while True:
        try:
            vivas = [s for s in buscador.buscar() if s["porcentaje"] > 0]
            if vuelta % (CADA // AVISA) == 0:
                buenas = []
                anotar(vivas, buenas=buenas)
                horas.anotar(CADA, len(buenas))
            avisos.revisar(avisos.para_avisar())
            avisos.revisar_privados()
            avisos.picos()
        except Exception as e:  # nunca tumba el servidor
            print("fijas:", e, flush=True)
        vuelta += 1
        time.sleep(AVISA)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    lista = _cargar()
    hoy = [x for x in lista if time.localtime(x["ultima"])[:3] == time.localtime()[:3]]
    print(f"Fijas guardadas: {len(lista)} · vistas hoy: {len(hoy)}\n")
    for x in sorted(lista, key=lambda x: -x["ultima"])[:40]:
        h = lambda t: time.strftime("%d/%m %H:%M", time.localtime(t))
        print(f"{x['maximo']} %  {x['local']} vs {x['visita']}  ({h(x['primera'])} a {h(x['ultima'])})")
        for p in x["patas"]:
            print(f"    {p['resultado']}: {p['casa'].capitalize()} {p['cuota']:.2f}")
