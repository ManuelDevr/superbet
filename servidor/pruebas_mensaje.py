import os, tempfile, unittest
os.environ.setdefault("SUREBETS_DATOS", tempfile.mkdtemp())
import avisos as telegram
import fijas, horas, mensaje


def f(mercado, pct, local="Uno", cuotas=(2.3, 2.3)):
    return {"local": local, "visita": "Dos", "hora": "", "fecha": "", "mercado": mercado, "porcentaje": pct,
            "patas": [{"casa": c, "resultado": c, "cuota": q, "potenciador": False} for c, q in zip(("betano", "betsson", "stake"), cuotas)]}


class Mensaje(unittest.TestCase):
    def test_elige(self):
        l = [f("remates total 14.5", 9), f("remates total 15.5", 8), f("tarjetas total 3.5", 20), f("offsides total 2.5", 7),
             f("goles total 2.5", 2, "Perro"), f("goles total 2.5", 0.5, "Gato")]
        r = mensaje.elegir(l)
        self.assertEqual([x["mercado"] for x in r], ["goles total 2.5", "tarjetas total 3.5", "remates total 14.5"])
        t = mensaje.texto(r)
        self.assertEqual(t.count("Falta confirmacion"), 2)
        self.assertIn("PONER S/ 50.00", t)

    def test_no_repite_lo_mandado(self):
        l = [f("goles total 2.5", 5)]
        mensaje.anotar(l)
        m = mensaje.usuarios.leer(mensaje._ruta(), [])
        self.assertEqual(mensaje.elegir(l, m), [])
        self.assertEqual(len(mensaje.elegir([f("goles total 2.5", 8)], m)), 1)     # mejoró

    def test_por_fecha_y_ganancia(self):
        ahora = mensaje.time.mktime((2026, 12, 9, 12, 0, 0, 0, 0, -1))
        l = [{**f("ambos", p), "fecha": d} for p, d in ((20, "12-14"), (3, "12-10"), (7, "12-10"), (9, ""))]
        self.assertEqual([s["porcentaje"] for s in mensaje.por_fecha(l, ahora)], [7, 3, 20, 9])
        self.assertEqual([s["porcentaje"] for s in mensaje.filtrar_dia(l, "manana", ahora)], [3, 7])
        self.assertEqual([s["porcentaje"] for s in mensaje.filtrar_dia(l, "14/12", ahora)], [20])

    def test_tope_de_betsson(self):
        s = f("goles1t total 0.5", 20.32, cuotas=(3.02, 2.0))      # betano 3.02, betsson 2.00 con super aumento
        s["patas"][1]["potenciador"] = True
        self.assertGreater(mensaje.reparto(s)["total"], 99)          # otra promoción: no se sabe su tope
        self.assertTrue(mensaje.sin_tope(s)); self.assertIn("Revisar el tope", mensaje.texto([s]))
        s["local"], s["visita"] = "Milan", "Sunderland AFC"
        self.assertFalse(mensaje.sin_tope(s))
        r = mensaje.reparto(s)
        self.assertEqual([x["apostar"] for x in r["resultados"]][1], 20)
        self.assertAlmostEqual(r["total"], 33.2, delta=0.2)

    def test_dos_cuentas_y_tope(self):
        s = f("1x2 2 cuentas", 6.78, cuotas=(1.81, 4.6, 6.0))
        for p, c, n in zip(s["patas"], ("stake", "betsson", "stake"), (1, None, 2)):
            p["casa"], p["potenciador"] = c, n is not None
            if n:
                p["cuenta"] = n
        self.assertEqual(len(mensaje.elegir([s, {**s, "mercado": "1x2", "porcentaje": 4}])), 1)
        self.assertIn("PERSONA 2 - STAKE", mensaje.texto([s]))
        if mensaje.time.strftime("%Y-%m-%d") <= mensaje.buscador.TOPES["stake"][1]:
            self.assertIn("PONER S/ 70.00", mensaje.texto([s]))


class Telegram(unittest.TestCase):
    def setUp(self):
        self.enviados, self.t = [], 1796900000.0
        (telegram.usuarios.DATOS / "telegram.txt").write_text("123456789:" + "A" * 35, encoding="utf-8")
        telegram.usuarios.escribir(telegram._ruta(), {"chats": [{"id": 7, "nombre": "x"}], "resumen": ""})
        telegram._arranque, telegram.RESUMEN = 0, 99
        telegram._vistas.clear()
        self.real, self.mirar = telegram._pedir, telegram.buscador.mirar
        telegram.buscador.mirar = lambda e, ahora: {c: [1.5] * 3 for c in e["casas"]}      # las cuotas bajaron
        telegram._pedir = lambda m, espera=10, **d: (self.enviados.append(d["text"]), {"message_id": len(self.enviados)})[1]

    def tearDown(self):
        telegram._pedir, telegram.buscador.mirar = self.real, self.mirar

    def vuelta(self, *l, seg=20, **k):
        self.t += seg
        telegram.revisar(list(l), ahora=self.t, avisos=k.get("avisos", {}))

    def test_avisos(self):
        a, b = f("goles total 2.5", 6), f("tarjetas total 3.5", 9, "Otro")
        self.vuelta(a); self.assertEqual(self.enviados, [])              # una sola lectura no basta
        self.vuelta(a); self.assertEqual(len(self.enviados), 1)          # la primera vez, todas juntas
        self.assertIn("FIJA NUEVA", self.enviados[0])
        self.vuelta(a); self.assertEqual(len(self.enviados), 1)          # no repite
        self.vuelta(a, b, f("ambos", 2, "Chica")); self.vuelta(a, b)
        self.assertEqual(len(self.enviados), 2); self.assertIn("FIJA NUEVA - 9", self.enviados[1])
        self.vuelta(a, b, f("tarjetas total 4.5", 8, "Otro")); self.vuelta(a, b, f("tarjetas total 4.5", 8, "Otro"))
        self.assertEqual(len(self.enviados), 2)                          # casi la misma
        self.vuelta(b, seg=100, avisos={"betano": "error"}); self.vuelta(b, seg=200, avisos={"betano": "error"})
        self.assertEqual(len(self.enviados), 2)                          # casa sin leer: no se sabe
        telegram.buscador.mirar = lambda e, ahora: {"betano": [2.3, 2.3]}          # una casa perdió el partido
        self.vuelta(b, seg=200); self.vuelta(b, seg=200)
        self.assertEqual(len(self.enviados), 2)
        telegram.buscador.mirar = lambda e, ahora: {c: [2.3, 2.3] for c in e["casas"]}    # sigue dando ganancia
        self.vuelta(b, seg=400); self.vuelta(b, seg=400)
        self.assertEqual(len(self.enviados), 2)
        telegram.buscador.mirar = lambda e, ahora: {c: [1.5, 1.5] for c in e["casas"]}    # ahora sí bajó
        self.vuelta(b, seg=100); self.assertEqual(len(self.enviados), 2)
        self.vuelta(b, seg=100); self.vuelta(b, seg=100)
        self.assertEqual(len(self.enviados), 3); self.assertIn("YA NO VA", self.enviados[2])
        self.assertIn("bajó de 2.30 a 1.50", self.enviados[2])
        for _ in range(30):
            self.vuelta(b, *[f("ambos", 9, n * 9) for n in "abcdefghijklmnopqrst"], seg=20)
        self.assertLessEqual(len(self.enviados), 3 + telegram.POR_HORA)  # sin spam

    def test_canal_privado(self):
        (telegram.usuarios.DATOS / "telegram.txt").unlink()
        dc = telegram.usuarios.DATOS / "discord.txt"
        dc.write_text("futbol = https://discord.com/api/webhooks/2/b\natoche = https://discord.com/api/webhooks/3/c", encoding="utf-8")
        real, buscar, vistos, pedidas = telegram._discord, telegram.buscador.buscar, [], []
        telegram._discord = lambda m, x, n="", canal="", **k: (vistos.append(canal), "9")[1]
        a, b = f("goles total 2.5", 12), f("corners total 9.5", 7, "Otro")
        telegram.buscador.buscar = lambda *x, casas=None, **k: (pedidas.append(casas), [b])[1]
        hora = telegram.time.time
        try:
            for seg in (0, 20):
                telegram.time.time = lambda: self.t + seg
                telegram.revisar([a], ahora=self.t + seg); telegram.revisar_privados()
            self.assertEqual(vistos, ["futbol", "atoche"])               # la de todos no va al privado, ni al revés
            self.assertNotIn("1xbet", pedidas[0]); self.assertIn("olimpo", pedidas[0])
            vistos.clear()                                               # con solo el privado conectado, lo de todos no se cuela
            dc.write_text("atoche = https://discord.com/api/webhooks/3/c", encoding="utf-8")
            telegram.revisar([f("ambos", 15, "Nuevo")], ahora=self.t + 60); telegram.revisar([f("ambos", 15, "Nuevo")], ahora=self.t + 90)
            self.assertEqual(vistos, [])
        finally:
            telegram._discord, telegram.buscador.buscar, telegram.time.time = real, buscar, hora
            dc.unlink()

    def test_va_y_viene(self):
        (telegram.usuarios.DATOS / "telegram.txt").unlink()
        (telegram.usuarios.DATOS / "discord.txt").write_text("futbol = https://discord.com/api/webhooks/2/b\nfijas-expiradas = https://discord.com/api/webhooks/4/d", encoding="utf-8")
        real, vistos = telegram._discord, []
        telegram._discord = lambda m, x, n="", llamar=False, numero="", canal="", **k: (vistos.append((m, x[:8], llamar, n or numero, canal)), "9" if canal == "futbol" else "77")[1]
        try:
            a, mejor = f("goles total 2.5", 6), f("goles total 2.5", 9)
            self.vuelta(a); self.vuelta(a)
            for _ in range(3):
                for _ in range(3): self.vuelta(seg=100)
                self.vuelta(a); self.vuelta(a)
            self.assertEqual([v[0] for v in vistos], ["POST"] + ["POST", "DELETE", "POST", "DELETE"] * 3)
            self.assertEqual(vistos[1], ("POST", "**YA NO ", False, "", "fijas-expiradas"))   # primero pasa al otro canal
            self.assertEqual(vistos[2], ("DELETE", "", False, "9", "futbol"))                 # y recién se borra
            self.assertEqual(vistos[3], ("POST", "**NUEVA ", False, "", "futbol"))            # vuelve con cartel nuevo, sin sonar
            self.assertEqual(vistos[4], ("DELETE", "", False, "77", "fijas-expiradas"))       # y sale de expiradas
            self.assertEqual(sum(v[2] for v in vistos[1:]), 0)
            self.vuelta(mejor); self.vuelta(mejor)
            self.assertEqual([(v[0], v[4]) for v in vistos[-3:]], [("POST", "futbol"), ("POST", "fijas-expiradas"), ("DELETE", "futbol")])   # si mejora, sí avisa, y mueve el anterior
            def falla(m, *x, **k):
                vistos.append((m,))
                raise telegram.ErrorAviso(self.error)
            telegram._discord, self.error = falla, "Discord 429"
            for _ in range(4): self.vuelta(seg=100)
            ids = lambda: [e["ids"] for e in telegram._leer()["enviadas"] if e["ids"]]
            self.assertEqual(len(ids()), 1)                              # no se pudo borrar: se vuelve a intentar
            self.assertNotIn(("DELETE",), vistos)                        # y si no pasó al otro canal, no se borra
            telegram._discord, self.error = lambda m, *x, **k: "77" if m == "POST" else falla(m), "Discord 404"
            self.vuelta(seg=100)
            self.assertEqual(ids(), [])                                  # ya no estaba: listo
            n = len(vistos); self.vuelta(seg=100); self.assertEqual(len(vistos), n)
        finally:
            telegram._discord = real
            (telegram.usuarios.DATOS / "discord.txt").unlink()

    def test_discord(self):
        (telegram.usuarios.DATOS / "telegram.txt").unlink()
        dc, pedidos = telegram.usuarios.DATOS / "discord.txt", []
        dc.write_text("https://discord.com/api/webhooks/123/abc-DEF_1", encoding="utf-8")
        real, telegram._discord = telegram._discord, lambda m, x, n="", llamar=False, foto=None, **k: (pedidos.append((m, x, n, llamar, foto)), "55")[1]
        try:
            a = f("goles total 2.5", 6)
            self.vuelta(a); self.vuelta(a)
            self.assertEqual([(m, l) for m, _, _, l, _ in pedidos], [("POST", True)])
            self.assertTrue(pedidos[0][4].startswith(b"\x89PNG"))
            self.vuelta(seg=100); self.vuelta(seg=100); self.vuelta(seg=100)
            self.assertEqual([m for m, *_ in pedidos], ["POST", "PATCH"])   # sin el canal de expiradas, no se borra: dice YA NO VA
            self.assertEqual(pedidos[1][2], "55")
            for malo in ("https://malo.com/api/webhooks/1/a", "http://discord.com/api/webhooks/1/a", "hola", "otro = https://discord.com/api/webhooks/1/a"):
                dc.write_text(malo, encoding="utf-8")
                self.assertEqual(telegram._webhooks(), {})
            # un canal por deporte, y las de 10 % o más también en fijas-top; suena una sola vez
            dc.write_text("fijas-top = https://discord.com/api/webhooks/1/a\nfutbol = https://discord.com/api/webhooks/2/b\nufc-box = \n", encoding="utf-8")
            self.assertEqual(list(telegram._webhooks()), ["fijas-top", "futbol"])
            vistos = []
            telegram._discord = lambda m, x, n="", llamar=False, canal="", **k: (vistos.append((canal, llamar)), "9")[1]
            ds = telegram._destinos({"chats": []})
            ids = telegram._mandar(ds, "FIJA NUEVA - x", llamar=True, fija=f("goles total 2.5", 12))
            self.assertEqual(vistos, [("fijas-top", True), ("futbol", False)])
            vistos.clear(); telegram._mandar(ds, "FIJA NUEVA - x", llamar=True, fija=f("goles total 2.5", 6))
            self.assertEqual(vistos, [("futbol", True)])
            vistos.clear(); telegram._mandar(ds, "YA NO VA", responder=ids, solo=ids)
            self.assertEqual([c for c, _ in vistos], ["fijas-top", "futbol"])
            vistos.clear(); telegram._mandar(ds, "YA NO VA", responder={"discord": "1"}, solo={"discord": "1"})
            self.assertEqual([c for c, _ in vistos], ["futbol"])
        finally:
            telegram._discord = real
            dc.unlink()

    def test_mirar_cuotas_de_ahora(self):
        b = telegram.buscador
        b._lecturas.clear()
        e = {"local": "Uno", "visita": "Dos", "hora": "", "fecha": "", "mercado": "ambos", "casas": ["betano", "betsson"]}
        self.assertEqual(self.mirar(e, 1000), {})
        b.guardar("betano", [{"local": "Uno", "visita": "Dos", "mercados": {"ambos": {"cuotas": [1.9, 1.8]}}}], ahora=1000)
        b.guardar("betsson", [{"local": "Uno", "visita": "Dos", "mercados": {"goles total 2.5": {"cuotas": [1.9, 1.8]}}}], ahora=1000)
        self.assertEqual(self.mirar(e, 1010), {"betano": [1.9, 1.8], "betsson": None})
        self.assertEqual(self.mirar(e, 2000), {})
        b._lecturas.clear()

    def test_sin_conectar_o_recien_prendido(self):
        telegram._arranque = self.t
        self.vuelta(f("ambos", 9)); self.vuelta(f("ambos", 9))
        telegram._arranque = 0
        telegram.usuarios.escribir(telegram._ruta(), {})
        self.vuelta(f("ambos", 9)); self.vuelta(f("ambos", 9))
        self.assertEqual(self.enviados, [])

    def test_errores_no_muestran_la_clave(self):
        telegram._pedir = self.real
        viejo = telegram.urllib.request.urlopen
        def falla(*a, **k):
            raise telegram.urllib.error.URLError("https://api.telegram.org/bot123456789:secreto")
        telegram.urllib.request.urlopen = falla
        try:
            with self.assertRaises(telegram.ErrorAviso) as e:
                telegram._pedir("getMe")
            self.assertNotIn("secreto", str(e.exception))
        finally:
            telegram.urllib.request.urlopen = viejo


class Horas(unittest.TestCase):
    def setUp(self):
        horas._arranque = 0

    def tearDown(self):
        horas.usuarios.escribir(horas._ruta(), {})

    def base(self, dias):
        # a las 5 a. m. hay pico 4 de cada 5 días; el resto del día casi nada
        horas.usuarios.escribir(horas._ruta(), {"dias": {f"2026-12-{n + 1:02d}": {f"{h:02d}": [3600, (6 if n % 5 else 0) if h == 5 else n % 2]
                                                         for h in range(24)} for n in range(dias)}})

    def test_aprende_el_pico(self):
        self.base(4)
        self.assertEqual(horas.picos(), [])                 # pocos días: no inventa
        self.base(10)
        self.assertEqual([(p["hora"], p["seguro"]) for p in horas.picos()], [(5, 0.8)])
        t = horas.time.mktime((2026, 12, 20, 4, 50, 10, 0, 0, -1))
        texto, suena = horas.aviso(t)
        self.assertIn("5 a. m.: 80 % (pasó 8 de 10 días", texto); self.assertTrue(suena)
        self.assertIsNone(horas.aviso(t + 20))              # una sola vez
        self.assertIsNone(horas.aviso(t - 3600))
        texto, suena = horas.aviso(horas.time.mktime((2026, 12, 20, 22, 0, 10, 0, 0, -1)))
        self.assertIn("MEJORES HORAS", texto); self.assertFalse(suena)

    def test_horas_apagadas_no_cuentan(self):
        self.base(10)
        d = horas._leer()
        for x in list(d["dias"].values())[:7]:
            x["05"] = [60, 0]                               # esos días la PC estaba apagada
        self.assertNotIn(5, [x["hora"] for x in horas.aprendido(d)])

    def test_cuenta_buenas_una_vez(self):
        fijas._lista, b = [], []
        s = {**f("tarjetas total 3.5", 21, "Nuevo"), "segundos": 1}
        fijas.anotar([s, {**s, "mercado": "tarjetas total 4.5"}, {**s, "mercado": "ambos", "porcentaje": 3}], ahora=3e9, buenas=b)
        self.assertEqual(len(b), 1)
        b = []
        fijas.anotar([s], ahora=3e9 + 60, buenas=b)
        self.assertEqual(b, [])
        fijas._lista = []
        horas.anotar(20, 2, ahora=3e9); horas.anotar(20, 1, ahora=3e9 + 20)
        self.assertEqual([list(x.values()) for x in horas._leer()["dias"].values()], [[[40, 3]]])


if __name__ == "__main__":
    unittest.main()
