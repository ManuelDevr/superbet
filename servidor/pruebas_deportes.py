"""Pruebas de UFC/box y básquet: python servidor/pruebas_deportes.py"""
import time, unittest
import avisos, buscador as b, tarjeta

HOY = time.strftime("%m-%d", time.localtime(time.time() + 86400))


def x(local, visita, deporte, hora="20:00", **m):
    return {"local": local, "visita": visita, "deporte": deporte, "hora": hora, "fecha": HOY,
            "mercados": {k.replace("_", " "): {"cuotas": c} for k, c in m.items()}}


class Deportes(unittest.TestCase):
    def setUp(self):
        b._lecturas.clear(); b._hecho.clear()

    def test_pelea_al_reves_y_otra_hora(self):
        b.guardar("betano", [x("Ilia Topuria", "Justin Gaethje", "ufc-box", "18:00", pelea=[2.2, 1.6])])
        b.guardar("betsson", [x("Justin Gaethje", "Ilia Topuria", "ufc-box", "22:00", pelea=[2.3, 1.55])])
        s, = b.buscar(0)
        self.assertEqual(s["deporte"], "ufc-box")
        self.assertEqual({p["resultado"]: (p["casa"], p["cuota"]) for p in s["patas"]},
                         {"Gana Ilia Topuria": ("betano", 2.2), "Gana Justin Gaethje": ("betsson", 2.3)})
        self.assertTrue(tarjeta.dibujar(s))
        w = {"fijas-top": 1, "futbol": 1, "ufc-box": 1}
        self.assertEqual(avisos._canales_de({**s, "porcentaje": 6}, w), ["ufc-box"])
        f = avisos._ficha(s, time.time(), {})
        self.assertEqual(b.mirar(f), {"betano": [1.6, 2.2], "betsson": [2.3, 1.55]})

    def test_empate_pagado_no_se_junta_con_el_que_no(self):
        b.guardar("betano", [x("Ana", "Beto", "ufc-box", pelea=[2.2, 1.6])])
        b.guardar("betsson", [x("Ana", "Beto", "ufc-box", **{"1x2": [1.6, 15, 2.4]})])
        self.assertEqual(b.buscar(0), [])

    def test_no_se_juntan_deportes(self):
        b.guardar("betano", [x("Real Madrid", "Barcelona", "basquet", **{"1x2": [2.2, 12, 1.65]})])
        b.guardar("betsson", [x("Real Madrid", "Barcelona", "futbol", **{"1x2": [1.6, 12, 2.6]})])
        self.assertEqual(b.buscar(0), [])
        self.assertEqual(len(b._lecturas), 2)

    def test_tenis_handicap_al_reves(self):
        """Si una casa pone primero al otro jugador, su -3.5 es el +3.5 del nuestro."""
        t = time.time()
        f = time.strftime("%m-%d", time.localtime(t))
        base = {"deporte": "tenis", "hora": "23:00", "fecha": f}
        b.guardar("betano", [{**base, "local": "Federico Cina", "visita": "Joel Schwaerzler", "mercados": {"hnd juegos -3.5": {"cuotas": [2.2, 1.6]}}}], ahora=t)
        b.guardar("olimpo", [{**base, "local": "Schwaerzler Joel", "visita": "Cina Federico", "mercados": {"hnd juegos +3.5": {"cuotas": [2.1, 1.7]}}}], ahora=t)
        s = [x for x in b.buscar(0, ahora=t) if x["mercado"].startswith("hnd juegos")]
        self.assertEqual(len(s), 1)
        self.assertEqual({(p["casa"], p["cuota"]) for p in s[0]["patas"]}, {("betano", 2.2), ("olimpo", 2.1)})
        self.assertIn("Cina -3.5 juegos", " ".join(p["resultado"] for p in s[0]["patas"]))

    def test_basquet(self):
        b.guardar("betano", [x("Lakers", "Celtics", "basquet", ganador=[2, 1.7])] and
                  [{**x("Lakers", "Celtics", "basquet"), "mercados": {"puntos total 220.5": {"cuotas": [2.2, 1.6]}, "goles total 2.5": {"cuotas": [2, 1.7]}}}])
        b.guardar("betsson", [{**x("Lakers", "Celtics", "basquet"), "mercados": {"puntos total 220.5": {"cuotas": [1.6, 2.2]}}}])
        s, = b.buscar(0)
        self.assertEqual(s["patas"][0]["resultado"], "Más de 220.5 puntos")

    def test_handicap_de_doradobet(self):
        import lector_api
        ahora = time.time()
        ev = {"id": 1, "name": "Miami Heat vs. Cleveland Cavaliers", "competitorIds": [1, 2],
              "startDate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ahora + 3600))}
        o = [(1, 1714, "-1.5", 1.87), (2, 1715, "-1.5", 1.95), (3, 1714, "+1.5", 1.69), (4, 1715, "+1.5", 2.125)]
        p = lector_api.parsear_altenar_basquet("doradobet", ev, [{"typeId": 223, "oddIds": [1, 2, 3, 4]}],
            [{"id": i, "typeId": t, "sv": s, "price": c, "oddStatus": 0} for i, t, s, c in o], {1: "Miami Heat", 2: "Cleveland Cavaliers"}, ahora)
        self.assertEqual({k: m["cuotas"] for k, m in p["mercados"].items()}, {"hnd puntos -1.5": [1.87, 1.95], "hnd puntos +1.5": [1.69, 2.125]})

    def test_apuesta_total(self):
        import apuestatotal as a
        e = {"_id": "9", "SportId": "2", "StartEventDate": (time.time() + 9000) * 1000,
             "Participants": [{"_id": "1", "Name": "Heat", "VenueRole": "Home"}, {"_id": "2", "Name": "Cavs", "VenueRole": "Away"}]}
        def m(cod, *s, **k):
            return {"EventId": "9", "MarketType": {"_id": cod}, **k,
                    "Selections": [{"OutcomeType": t, "Points": p, "DisplayOdds": {"Decimal": str(c)}} for t, p, c in s]}
        p, = a.leer([e], [m("ML0", ("Local", None, 1.77), ("Visita", None, 1.96)),
                          m("HC0", ("Local", -1.5, 1.84), ("Visita", 1.5, 1.9), ("Local", -2, 1.9), ("Visita", 2, 1.8)),
                          m("OU677", ("Más de", 114.5, 1.54), ("Menos de", 114.5, 2.29), ParticipantMapping="2")])
        self.assertEqual(p["deporte"], "basquet")
        self.assertEqual({k: x["cuotas"] for k, x in p["mercados"].items()},
                         {"ganador": [1.77, 1.96], "hnd puntos -1.5": [1.84, 1.9], "puntos visita 114.5": [1.54, 2.29]})

    def test_potenciador_de_pelea(self):
        import mensaje
        b.guardar("stake", [{**x("Charles Oliveira", "Diego Lopes", "ufc-box"), "mercados": {"pelea": {"cuotas": [2.4, 3.36], "base": [1.6, 2.24], "boost": [True, True]}}}])
        b.guardar("betsson", [x("Charles Oliveira", "Diego Lopes", "ufc-box", pelea=[1.6, 2.3])])
        una = next(s for s in b.buscar(0) if s["mercado"] == "pelea")
        self.assertEqual([(p["casa"], p["cuota"]) for p in una["patas"]], [("stake", 2.4), ("betsson", 2.3)])
        self.assertEqual([s["mercado"] for s in mensaje.elegir(b.buscar(0))], ["pelea 2 cuentas", "pelea"])
        self.assertEqual(round(mensaje.reparto(una)["resultados"][0]["apostar"]), 110)
        import avisos
        dos = next(s for s in b.buscar(0) if s["mercado"] == "pelea 2 cuentas")
        self.assertEqual([(p["casa"], p["cuota"], p["cuenta"]) for p in dos["patas"]], [("stake", 2.4, 1), ("stake", 3.36, 2)])
        self.assertAlmostEqual(dos["porcentaje"], 40, delta=0.1)
        plan = mensaje.reparto(dos)
        self.assertEqual(round(plan["resultados"][0]["apostar"]), 110)
        self.assertLessEqual(max(r["apostar"] for r in plan["resultados"]), 110.01)
        self.assertNotEqual(avisos._tipo(dos), avisos._tipo(una))          # salen las dos, ninguna borra a la otra

    def test_deporte_desconocido_no_rompe(self):
        self.assertEqual(b.guardar("betano", [x("A a", "B b", "tenis", pelea=[2, 1.7])]), 0)


class Nuevos(unittest.TestCase):
    def test_tenis_y_olimpo(self):
        import lector_extra as x
        for texto, va in (("Goalkeeper Saves (Settled using Opta data)", (None, None)), ("Total Cards - Lille", ("tarjetas", "local")),
                          ("Total Cards", ("tarjetas", "total")), ("Total Goals by Lille", ("goles", "local")), ("Total Goals - 1st Half", ("goles1t", "total")),
                          ("Total Goal Kicks", (None, None))):
            self.assertEqual(x._kambi_cat_futbol(texto, "lille", "nantes"), va, texto)
        b._lecturas.clear(); t = time.time()
        f = time.strftime("%m-%d", time.localtime(t + 86400))
        b.guardar("betano", [{"deporte": "tenis", "local": "Federico Cina", "visita": "Joel Schwaerzler", "hora": "10:00", "fecha": f, "mercados": {"ganador": {"cuotas": [1.6, 2.2]}}}], ahora=t)
        b.guardar("olimpo", [{"deporte": "tenis", "local": "Schwaerzler Joel", "visita": "Cina Federico", "hora": "11:00", "fecha": f, "mercados": {"ganador": {"cuotas": [1.9, 1.75]}}}], ahora=t)
        s = b.buscar(-50, ahora=t)
        self.assertEqual(len(s), 1); p = {q["resultado"]: q["cuota"] for q in s[0]["patas"]}
        self.assertEqual(sorted(p.values()), [1.75, 2.2]); b._lecturas.clear()


class Mirar(unittest.TestCase):
    def test_lista_sin_detalle_no_es_quitada(self):
        b._lecturas.clear(); t = time.time()
        x = {"local": "Riga FC", "visita": "Atalanta", "hora": "", "fecha": ""}
        e = {**x, "mercado": "faltas total 22.5", "casas": ["1xbet"]}
        b.guardar("1xbet", [{**x, "mercados": {"1x2": {"cuotas": [5.0, 4.0, 1.6]}, "goles total 2.5": {"cuotas": [1.8, 2.0]}}}], ahora=t)
        self.assertEqual(b.mirar(e, t), {})                          # solo la lista: no se sabe
        b.guardar("1xbet", [{**x, "mercados": {"remates total 22.5": {"cuotas": [1.8, 2.0]}}}], ahora=t)
        self.assertEqual(b.mirar(e, t), {"1xbet": None})             # se leyó por dentro y no está
        b._lecturas.clear()


class Topes(unittest.TestCase):
    def test_tope_de_la_casa(self):
        import mensaje
        b._lecturas.clear()
        t = time.time()
        x = {"local": "Anthony Joshua", "visita": "Tyson Fury", "hora": "20:00", "fecha": time.strftime("%m-%d", time.localtime(t + 86400)), "deporte": "ufc-box"}
        b.guardar("stake", [{**x, "local": "Tyson Fury", "visita": "Anthony Joshua", "mercados": {"pelea": {
            "cuotas": [1.58, 5.0], "base": [1.58, 2.28], "boost": [False, True], "tope": [None, 110.0], "pago_max": [None, 11000.0]}}}], ahora=t)
        b.guardar("1xbet", [{**x, "mercados": {"pelea": {"cuotas": [2.3, 1.59]}}}], ahora=t)
        s = b.buscar(1, ahora=t)[0]
        p = next(p for p in s["patas"] if p["casa"] == "stake")
        self.assertEqual((p["resultado"], p["tope"]), ("Gana Anthony Joshua", 110.0))
        self.assertFalse(mensaje.sin_tope(s)); self.assertAlmostEqual(mensaje.reparto(s)["total"], 455.9, delta=0.3)
        self.assertEqual(b._topes({"tope": ["x", 70.0], "pago_max": [None, 100]}, [2.0, 5.0], [True, True]), [None, 20.0])
        b._lecturas.clear()


class Empate(unittest.TestCase):
    def setUp(self):
        b._lecturas.clear(); b._hecho.clear()
        self.t = time.time()
        self.x = {"local": "Anthony Joshua", "visita": "Tyson Fury", "hora": "20:00", "fecha": time.strftime("%m-%d", time.localtime(self.t + 86400)), "deporte": "ufc-box"}

    tearDown = setUp

    def joshua(self, **mas):
        x, t = self.x, self.t
        b.guardar("stake", [{**x, "url": "https://stake.pe/sports/boxing/a/b/c", "mercados": {
            "pelea": {"cuotas": [5.0, 1.61], "base": [2.34, 1.61], "boost": [True, False], "tope": [110.0, None]}, "1x2": {"cuotas": [2.44, 20.0, 1.6]}}}], ahora=t)
        b.guardar("betano", [{**x, "mercados": {"pelea": {"cuotas": [2.37, 1.55]}, "empate": {"cuotas": [15.0]}, **mas}}], ahora=t)
        b.guardar("apuestatotal", [{**x, "mercados": {"pelea": {"cuotas": [2.3, 1.56]}}}], ahora=t, fuente="kmianko")
        return [s for s in b.buscar(1, ahora=t) if s["mercado"].startswith("pelea")]

    def test_lo_minimo_para_ganar_lo_maximo(self):
        import avisos, mensaje, tarjeta
        s, = self.joshua()
        # los dos peleadores donde más pagan (Stake, uno cada persona) y el empate en otra casa
        self.assertEqual([(p["resultado"], p["casa"], p["cuota"], p.get("cuenta")) for p in s["patas"]],
                         [("Gana Anthony Joshua", "stake", 5.0, 1), ("Empate (Forma del triunfo)", "betano", 15.0, 1), ("Gana Tyson Fury", "stake", 1.61, 2)])
        # si empatan, Stake devuelve lo de los dos: el empate solo cubre la ganancia
        plan = mensaje.reparto(s)
        self.assertEqual([r["apostar"] for r in plan["resultados"]], [110.0, 6.6, 341.6])
        self.assertAlmostEqual(plan["ganancia_minima"], 91.78, 2)
        self.assertAlmostEqual(s["porcentaje"], 20.04, 2)
        a, e, f = (r["apostar"] for r in plan["resultados"])
        for cobra in (a * 5, f * 1.61, e * 15 + a + f):             # gane quien gane o si empatan
            self.assertGreaterEqual(round(cobra - plan["total"], 2), 91.78)
        self.assertEqual(len(mensaje.elegir([s])), 1)               # se avisa
        self.assertGreater(len(tarjeta.dibujar(s)), 1000)
        # lo que se vigila son los peleadores
        ficha = avisos._ficha(s, self.t, {})
        self.assertEqual((ficha["casas"], ficha["cuotas"], ficha["lados"]), (["stake", "stake"], [5.0, 1.61], [["pelea", 0], ["pelea", 1]]))
        self.assertEqual(avisos._sigue(ficha, [], self.t, {})[0], "viva")
        b.guardar("stake", [{**self.x, "mercados": {"pelea": {"cuotas": [2.34, 1.61]}}}], ahora=self.t + 130)
        self.assertEqual(avisos._sigue(ficha, [], self.t + 131, {}), ("cambio", "Stake bajó de 5.00 a 2.34. No la apuesten."))

    def test_una_casa_que_no_se_sabe_si_devuelve(self):
        import mensaje
        x, t = self.x, self.t
        b.guardar("stake", [{**x, "url": "https://stake.pe/sports/mma/a", "mercados": {"pelea": {"cuotas": [2.43, 2.2], "base": [1.62, 2.2], "boost": [True, False], "tope": [110.0, None]}, "1x2": {"cuotas": [1.57, 80, 2.12]}}}], ahora=t)
        b.guardar("betano", [{**x, "mercados": {"pelea": {"cuotas": [1.65, 2.25]}}}], ahora=t)
        s, = [s for s in b.buscar(1, ahora=t) if s["mercado"] == "pelea"]
        self.assertEqual([p["casa"] for p in s["patas"]], ["stake", "stake", "betano"])      # el empate, donde lo haya
        self.assertEqual(s["empate"], {"resultado": 1, "devuelven": [0]})                    # Betano en UFC no se sabe
        r = mensaje.reparto(s)["resultados"]
        self.assertGreaterEqual(r[1]["apostar"] * 80 + r[0]["apostar"], r[2]["cobra"] - 0.5)  # aunque Betano no devuelva

    def test_empate_que_no_conviene(self):
        x, t = self.x, self.t
        b.guardar("stake", [{**x, "mercados": {"pelea": {"cuotas": [2.1, 1.9], "base": [1.6, 1.9], "boost": [True, False]}, "1x2": {"cuotas": [1.55, 6, 1.85]}}}], ahora=t)
        b.guardar("doradobet", [{**x, "mercados": {"pelea": {"cuotas": [1.6, 2.0]}}}], ahora=t)
        s, = [s for s in b.buscar(0.1, ahora=t) if s["mercado"] == "pelea"]
        self.assertNotIn("empate", s); self.assertEqual(len(s["patas"]), 2)                  # cubrirlo se comería la ganancia

    def test_empate_de_betano(self):
        import lector_api
        ev = {"startTime": (self.t + 9000) * 1000, "url": "/x/", "participants": [{"name": "Tyson Fury"}, {"name": "Anthony Joshua"}], "markets": [
            {"type": "HTOH", "name": "Ganador", "selections": [{"name": "Tyson Fury", "price": 1.55}, {"name": "Anthony Joshua", "price": 2.37}]},
            {"type": "X119", "name": "Forma del Triunfo", "selections": [{"name": "Tyson Fury por KO", "price": 2.5}, {"name": "Empate", "price": 15}]},
            {"type": "X119", "name": "Forma del Triunfo (15-way)", "selections": [{"name": "Empate o Empate técnico", "price": 14}]}]}
        self.assertEqual(lector_api.parsear_betano_ufc_box(ev)["mercados"], {"pelea": {"cuotas": [1.55, 2.37]}, "empate": {"cuotas": [15.0]}})


class Doble(unittest.TestCase):
    def test_gana_contra_mas_medio(self):
        import avisos, mensaje
        b._lecturas.clear(); b._hecho.clear()
        t = time.time()
        x = {"local": "Independiente Santa Fe", "visita": "Bucaramanga", "hora": "18:30", "fecha": time.strftime("%m-%d", time.localtime(t + 86400))}
        b.guardar("stake", [{**x, "mercados": {"1x2": {"cuotas": [2.78, 3.4, 3.8], "base": [1.85, 3.4, 3.8], "boost": [True, False, False], "tope": [30.0, None, None]}}}], ahora=t)
        b.guardar("betano", [{**x, "mercados": {"1x2": {"cuotas": [1.9, 3.45, 3.7]}, "hnd goles -0.5": {"cuotas": [1.9, 1.95]}}}], ahora=t)
        b.guardar("doradobet", [{**x, "mercados": {"1x2": {"cuotas": [1.88, 3.3, 4.0]}}}], ahora=t)
        s, = [s for s in b.buscar(1, ahora=t) if s["mercado"] == "1x2"]
        self.assertEqual([(p["resultado"], p["casa"], p["cuota"]) for p in s["patas"]],
                         [("Gana Independiente Santa Fe", "stake", 2.78), ("Bucaramanga +0.5 (gana o empata)", "betano", 1.95)])
        self.assertAlmostEqual(s["porcentaje"], 14.61, 2)                                    # con el empate aparte daba 11.16
        plan = mensaje.reparto(s)
        self.assertEqual([r["apostar"] for r in plan["resultados"]], [30.0, 42.8]); self.assertGreater(plan["ganancia_minima"], 10.5)
        e = avisos._ficha(s, t, {})
        self.assertEqual(e["lados"], [["1x2", 0], ["hnd goles -0.5", 1]])
        self.assertEqual(avisos._sigue(e, [], t, {})[0], "viva")
        b.guardar("betano", [{**x, "mercados": {"hnd goles -0.5": {"cuotas": [2.4, 1.5]}}}], ahora=t)
        self.assertEqual(avisos._sigue(e, [], t, {}), ("cambio", "Betano bajó de 1.95 a 1.50. No la apuesten."))
        # si el empate aparte paga más, se queda el de tres
        b.guardar("doradobet", [{**x, "mercados": {"1x2": {"cuotas": [1.88, 3.3, 4.9]}}}], ahora=t)
        s, = [s for s in b.buscar(1, ahora=t) if s["mercado"] == "1x2"]
        self.assertEqual(len(s["patas"]), 3)
        b._lecturas.clear(); b._hecho.clear()


class Bajo(unittest.TestCase):
    def test_bajo_una_casa_y_la_otra_no_se_ve(self):
        import avisos
        b._lecturas.clear()
        t = time.time()
        x = {"local": "Srikar Doni", "visita": "Sajal Kesarwani", "hora": "", "fecha": time.strftime("%m-%d", time.localtime(t + 86400)), "deporte": "tenis"}
        e = {**x, "mercado": "ganador", "casas": ["betsson", "olimpo"], "cuotas": [1.55, 3.3]}
        self.assertEqual(avisos._sigue(e, [], t, {})[0], "nose")               # no se ve ninguna: no se inventa
        b.guardar("betsson", [{**x, "mercados": {"ganador": {"cuotas": [1.25, 3.55]}}}], ahora=t)
        como, por = avisos._sigue(e, [], t, {})
        self.assertEqual(como, "cambio"); self.assertIn("Betsson bajó de 1.55 a 1.25", por)
        self.assertTrue(avisos._pierde(e, t))
        b.guardar("betsson", [{**x, "mercados": {"ganador": {"cuotas": [1.54, 2.2]}}}], ahora=t)
        self.assertEqual(avisos._sigue(e, [], t, {})[0], "nose")               # bajó poquito y sigue ganando
        b._lecturas.clear()


if __name__ == "__main__":
    unittest.main()
