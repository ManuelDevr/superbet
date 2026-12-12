"""Usuarios de la app. Jeremy los maneja desde la consola:
  python servidor/usuarios.py crear <nombre>     (imprime una clave nueva, una sola vez)
  python servidor/usuarios.py bloquear <nombre>  (corta el acceso al instante)
  python servidor/usuarios.py lista
"""
import hashlib, hmac, json, os, secrets, sys, threading, time
from pathlib import Path

DATOS = Path(os.environ.get("SUREBETS_DATOS") or Path(__file__).resolve().parent.parent / "datos")
ARCHIVO = DATOS / "usuarios.json"
SESION_DURA = 30 * 24 * 3600
_lock = threading.RLock()


def leer(ruta, vacio):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return vacio


def escribir(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)


def _huella(clave, sal):
    return hashlib.pbkdf2_hmac("sha256", clave.encode(), bytes.fromhex(sal), 200_000).hex()


def _ficha(token):   # en disco solo queda la huella del token
    return hashlib.sha256(token.encode()).hexdigest()


def crear(nombre):
    nombre = nombre.strip().lower()
    if not nombre.isalnum() or len(nombre) > 20:
        raise ValueError("El nombre: solo letras y números, hasta 20.")
    with _lock:
        todos = leer(ARCHIVO, {})
        if nombre in todos:
            raise ValueError("Ya existe ese usuario.")
        clave, sal = secrets.token_urlsafe(8), secrets.token_hex(16)
        todos[nombre] = {"sal": sal, "huella": _huella(clave, sal), "activo": True, "sesiones": {}}
        escribir(ARCHIVO, todos)
    return clave


def bloquear(nombre):
    with _lock:
        todos = leer(ARCHIVO, {})
        todos[nombre]["activo"] = False
        todos[nombre]["sesiones"] = {}
        escribir(ARCHIVO, todos)


def entrar(nombre, clave):
    """Token nuevo, o None si el usuario o la clave están mal."""
    nombre = str(nombre).strip().lower()
    u = leer(ARCHIVO, {}).get(nombre)
    huella = _huella(str(clave), u["sal"] if u else "00" * 16)   # mismo tiempo exista o no
    if not u or not u["activo"] or not hmac.compare_digest(huella, u["huella"]):
        return None
    token = secrets.token_urlsafe(32)
    with _lock:
        todos = leer(ARCHIVO, {})
        if not todos.get(nombre, {}).get("activo"):
            return None
        vivas = {k: v for k, v in todos[nombre]["sesiones"].items() if v > time.time()}
        vivas[_ficha(token)] = time.time() + SESION_DURA
        todos[nombre]["sesiones"] = dict(list(vivas.items())[-5:])
        escribir(ARCHIVO, todos)
    return token


def de_token(token):
    if not token:
        return None
    ficha = _ficha(token)
    with _lock:
        for nombre, u in leer(ARCHIVO, {}).items():
            if u["activo"] and u["sesiones"].get(ficha, 0) > time.time():
                return nombre
    return None


def salir(token):
    with _lock:
        todos = leer(ARCHIVO, {})
        for u in todos.values():
            u["sesiones"].pop(_ficha(token), None)
        escribir(ARCHIVO, todos)


if __name__ == "__main__":
    orden, resto = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    if orden == "crear" and resto:
        try:
            print("Clave (guárdala, no se vuelve a mostrar):", crear(resto[0]))
        except ValueError as e:
            sys.exit(str(e))
    elif orden == "bloquear" and resto:
        if resto[0].lower() not in leer(ARCHIVO, {}):
            sys.exit("No existe ese usuario.")
        bloquear(resto[0].lower())
        print("Bloqueado.")
    elif orden == "lista":
        for n, u in leer(ARCHIVO, {}).items():
            print(n, "activo" if u["activo"] else "BLOQUEADO")
    else:
        print(__doc__)
