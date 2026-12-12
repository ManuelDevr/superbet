"""Al despertar sola, Windows la vuelve a dormir a los 2 minutos: esto lo evita por 8 horas."""
import ctypes, os, time
datos = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "datos")
open(os.path.join(datos, "dormir.log"), "a").write(time.strftime("%d %H:%M:%S") + " tarea de despertar\n")
ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
time.sleep(8 * 3600)
