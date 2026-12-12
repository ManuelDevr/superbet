"""Prende el servidor al encender la PC y lo vuelve a prender si se cae."""
import os, socket, subprocess, sys, time

CARPETA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHON = os.path.join(os.path.dirname(sys.executable), "python.exe")

candado = socket.socket()          # que no haya dos guardianes
try:
    candado.bind(("127.0.0.1", 8791))
except OSError:
    sys.exit()


def prendido():
    try:
        socket.create_connection(("127.0.0.1", 8790), 3).close()
        return True
    except OSError:
        return False


hijo = None
while True:
    vivo = hijo is not None and hijo.poll() is None
    if not vivo and not prendido():
        with open(os.path.join(CARPETA, "datos", "servidor.log"), "w") as log:
            hijo = subprocess.Popen([PYTHON, "servidor/servidor.py"], cwd=CARPETA, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
    time.sleep(20)
