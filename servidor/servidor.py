"""Servidor de Surebets. Por ahora solo escucha en esta PC (127.0.0.1)."""
import hmac, json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import apuestatotal, buscador, fijas, lector_api, usuarios
from recorrido import Recorrido
from llave import llave
from calculo import ErrorDeDatos, calcular

APP = (Path(__file__).resolve().parent.parent / "app").resolve()
PUERTO = int(os.environ.get("SUREBETS_PUERTO") or 8790)
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json", ".webmanifest": "application/manifest+json",
         ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}
_lock = threading.Lock()
recorrido = Recorrido(buscador.partidos)                       # una sola pestaña por casa
fila1 = Recorrido(buscador.partidos, "ligas")
fila2 = Recorrido(buscador.partidos, "partidos", fila1)
_fallos = {}          # usuario -> horas de los intentos fallidos


def _frenado(nombre):
    with _lock:
        _fallos[nombre] = [t for t in _fallos.get(nombre, []) if t > time.time() - 300]
        return len(_fallos[nombre]) >= 5


_pedidos = {}         # ip -> horas de sus pedidos del último minuto
TOPE_MINUTO = int(os.environ.get("SUREBETS_TOPE_MINUTO") or 240)   # pedidos por IP por minuto


def _demasiados(ip):
    """Frena a una IP que manda demasiados pedidos (bots, ataques). La app pide la lista cada pocos segundos: queda muy lejos."""
    ahora = time.time()
    with _lock:
        lista = [t for t in _pedidos.get(ip, ()) if t > ahora - 60]
        lista.append(ahora)
        _pedidos[ip] = lista
        if len(_pedidos) > 5000:                      # no guardar IPs viejas para siempre
            for k in [k for k, v in _pedidos.items() if not v or v[-1] < ahora - 60]:
                _pedidos.pop(k, None)
        return len(lista) > TOPE_MINUTO


def _ruta_historial(usuario):
    return usuarios.DATOS / "historial" / f"{usuario}.json"


class Manejador(BaseHTTPRequestHandler):
    timeout = 15
    server_version, sys_version = "Surebets", ""

    def _enviar(self, codigo, cuerpo, tipo="application/json"):
        if not isinstance(cuerpo, bytes):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store" if tipo == "application/json" else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _token(self):
        a = self.headers.get("Authorization", "")
        return a[7:] if a.startswith("Bearer ") else ""

    def _es_de_la_pc(self):   # la extensión y la consola de Jeremy
        return hmac.compare_digest(self.headers.get("X-Llave", "").encode(), llave().encode())

    def _ip(self):
        # en la nube llega por el proxy de Dokploy (Traefik), que pone la IP real en X-Forwarded-For
        if os.environ.get("SUREBETS_DETRAS_PROXY") == "1":
            reenviada = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            if reenviada:
                return reenviada
        return self.client_address[0]

    def _frenar_ip(self):
        if self._es_de_la_pc() or not _demasiados(self._ip()):
            return False
        self.close_connection = True
        self._enviar(429, {"error": "Demasiados pedidos. Espera un minuto."})
        return True

    def do_GET(self):
        if self._frenar_ip():
            return
        ruta = unquote(urlsplit(self.path).path)
        if ruta == "/api/configuracion":
            return self._enviar(200, {"configuracion_inicial": not bool(usuarios.lista())})
        if ruta == "/api/admin/usuarios":
            nombre = usuarios.de_token(self._token())
            if not nombre or not usuarios.es_admin(nombre):
                return self._enviar(403, {"error": "Solo un administrador puede gestionar usuarios."})
            return self._enviar(200, {"usuarios": usuarios.lista()})
        if ruta == "/api/lista":
            if not (self._es_de_la_pc() or usuarios.de_token(self._token())):
                return self._enviar(401, {"error": "Sin permiso."})
            qs = parse_qs(urlsplit(self.path).query)
            try:
                minimo = float(qs.get("minimo", ["0"])[0])
            except ValueError:
                minimo = 0.0
            try:
                plata = min(100_000.0, max(1.0, float(qs.get("plata", ["100"])[0])))
            except ValueError:
                plata = 100.0
            pedidas = parse_qs(urlsplit(self.path).query).get("casas", [""])[0].split(",")
            casas = {c for c in pedidas if c in buscador.CASAS} or None
            api = lector_api.estado_api()
            if api["activo"]:
                mirando = api["fase"]
                vacias = api["vacias"]
                ligas = f"{api['ligas']} de {api['total_ligas']}"
            else:
                mirando = " + ".join(x.nombre for x in (recorrido, fila1, fila2) if x.nombre) or "-"
                vacias = {**recorrido.vacias, **fila1.vacias}
                ligas = max(recorrido, fila1, key=lambda x: len(x.toca_liga)).avance()
            return self._enviar(200, {"estado": buscador.estado(), "avisos": buscador.avisos(), "mirando": mirando,
                                      "vacias": vacias, "ligas": ligas, "casas": list(buscador.CASAS),
                                      "actualizado": int(time.time()), "surebets": buscador.buscar(minimo, plata, casas=casas)})
        if ruta == "/api/historial":
            u = usuarios.de_token(self._token())
            if not u:
                return self._enviar(401, {"error": "Vuelve a entrar con tu usuario."})
            with _lock:
                lista = usuarios.leer(_ruta_historial(u), [])
            return self._enviar(200, {"historial": lista[::-1]})
        if "\0" in ruta:
            return self._enviar(404, {"error": "No existe."})
        archivo = (APP / (ruta.lstrip("/") or "index.html")).resolve()
        # solo archivos de app/ con tipo conocido: nada del servidor ni de datos
        if APP not in archivo.parents or archivo.suffix not in TIPOS or not archivo.is_file():
            return self._enviar(404, {"error": "No existe."})
        self._enviar(200, archivo.read_bytes(), TIPOS[archivo.suffix])

    def do_POST(self):
        if self._frenar_ip():
            return
        try:
            largo = int(self.headers.get("Content-Length") or 0)
            if not 0 <= largo <= (300_000 if self.path == "/api/lecturas" else 20_000):
                self.close_connection = True
                return self._enviar(413, {"error": "Demasiados datos."})
            datos = json.loads(self.rfile.read(largo) or b"{}")
            if not isinstance(datos, dict):
                raise ValueError
        except ValueError:
            return self._enviar(400, {"error": "Datos mal escritos."})
        ruta = urlsplit(self.path).path
        if ruta == "/api/configurar":
            try:
                usuarios.crear_admin_inicial(str(datos.get("usuario", "")), str(datos.get("clave", "")))
            except ValueError as e:
                return self._enviar(409 if "ya se completó" in str(e) else 400, {"error": str(e)})
            return self._enviar(201, {"ok": True})
        if ruta == "/api/lecturas":
            if not self._es_de_la_pc():
                return self._enviar(401, {"error": "Sin permiso."})
            try:
                casa, freno = datos.get("casa"), datos.get("bloqueada") is True
                n = buscador.guardar(casa, datos.get("lecturas"), datos.get("oculta"),
                                     error="pide verificar que eres humano: abre VER CASAS" if freno else datos.get("error"))
                r = {"1": fila1, "2": fila2}.get(datos.get("fila"), recorrido).lectura(casa, datos.get("pagina"), datos.get("completa") is True, freno, paso=datos.get("paso"),
                                      trae=n > 0, pronto=buscador.pronto(datos.get("lecturas"))) if datos.get("auto") is True else None
                return self._enviar(200, {"leidos": n, **(r or {})})
            except ValueError as e:
                return self._enviar(400, {"error": str(e)})
        if ruta == "/api/entrar":
            nombre = str(datos.get("usuario", "")).strip().lower()[:20]
            if _frenado(nombre):
                return self._enviar(429, {"error": "Muchos intentos. Espera 5 minutos."})
            token = usuarios.entrar(nombre, str(datos.get("clave", ""))[:100])
            if not token:
                with _lock:
                    _fallos.setdefault(nombre, []).append(time.time())
                return self._enviar(401, {"error": "Usuario o clave incorrectos."})
            todos = usuarios.leer(usuarios.ARCHIVO, {})
            return self._enviar(200, {"token": token, "usuario": nombre,
                                      "rol": todos.get(nombre, {}).get("rol", "usuario")})
        u = usuarios.de_token(self._token())
        if not u:
            return self._enviar(401, {"error": "Vuelve a entrar con tu usuario."})
        if ruta in ("/api/admin/usuarios", "/api/admin/usuarios/bloquear"):
            if not usuarios.es_admin(u):
                return self._enviar(403, {"error": "Solo un administrador puede gestionar usuarios."})
            if ruta == "/api/admin/usuarios" and datos.get("accion") == "crear":
                try:
                    clave = usuarios.crear(datos.get("usuario", ""))
                except ValueError as e:
                    return self._enviar(400, {"error": str(e)})
                return self._enviar(201, {"usuario": str(datos.get("usuario", "")).strip().lower(), "clave": clave})
            if ruta == "/api/admin/usuarios/bloquear":
                nombre = str(datos.get("usuario", "")).strip().lower()
                try:
                    usuarios.bloquear(nombre)
                except KeyError:
                    return self._enviar(404, {"error": "No existe ese usuario."})
                except ValueError as e:
                    return self._enviar(400, {"error": str(e)})
                return self._enviar(200, {"ok": True})
            return self._enviar(400, {"error": "Acción no válida."})
        if ruta == "/api/salir":
            usuarios.salir(self._token())
            return self._enviar(200, {"ok": True})
        if ruta == "/api/calcular":
            try:
                r = calcular(datos)
            except (ErrorDeDatos, OverflowError) as e:
                return self._enviar(400, {"error": str(e) if isinstance(e, ErrorDeDatos) else "Número muy grande."})
            except (TypeError, AttributeError):
                return self._enviar(400, {"error": "Datos mal escritos."})
            if datos.get("guardar"):
                with _lock:
                    lista = usuarios.leer(_ruta_historial(u), [])
                    usuarios.escribir(_ruta_historial(u), (lista + [{"fecha": int(time.time()), "resultado": r}])[-200:])
            return self._enviar(200, r)
        self._enviar(404, {"error": "No existe."})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HOST = os.environ.get("SUREBETS_HOST") or "127.0.0.1"   # en la nube (Docker) va 0.0.0.0
    print(f"Surebets en http://{HOST}:{PUERTO}", flush=True)
    servicio = ThreadingHTTPServer((HOST, PUERTO), Manejador)
    if os.environ.get("SUREBETS_SIN_API") != "1":
        threading.Thread(target=lector_api.vigilar, daemon=True).start()
    if os.environ.get("SUREBETS_SIN_API") != "1":
        threading.Thread(target=apuestatotal.vigilar, daemon=True).start()
    threading.Thread(target=fijas.vigilar, daemon=True).start()
    servicio.serve_forever()
