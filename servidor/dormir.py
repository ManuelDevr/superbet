"""Suspende la PC hasta las 4:50. --ya: al momento. Sin eso: espera a que nadie la use 5 minutos."""
import ctypes, os, sys, time


class Ultimo(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint), ("t", ctypes.c_uint)]


def quieta():
    u = Ultimo(ctypes.sizeof(Ultimo))
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(u))
    return ((ctypes.windll.kernel32.GetTickCount() - u.t) & 0xFFFFFFFF) / 1000


os.chdir(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "datos"))
while "--ya" not in sys.argv:
    if not "0200" <= time.strftime("%H%M") < "0440":
        sys.exit()                 # ya casi es hora: no dormirla
    if quieta() > 300:
        break
    time.sleep(20)
open("dormir.log", "a").write(time.strftime("%d %H:%M:%S") + " a dormir\n")
r = ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
open("dormir.log", "a").write(time.strftime("%d %H:%M:%S") + f" despierta ({r})\n")
