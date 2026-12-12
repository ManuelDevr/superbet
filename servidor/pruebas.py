import json, os, tempfile, threading, unittest, urllib.error, urllib.request
os.environ["SUREBETS_DATOS"] = tempfile.mkdtemp()
import buscador, servidor, usuarios
from llave import llave
from calculo import ErrorDeDatos, calcular


class Calculo(unittest.TestCase):
    def test_ejemplo_de_los_primos(self):
        r = calcular({"cuotas": [3.04, 4, 4.5], "modo": "fijo", "fijo": {"resultado": 0, "monto": 70},
                      "redondeo": 0.1, "personas": 2})
        self.assertEqual([x["apostar"] for x in r["resultados"]], [70, 53.2, 47.3])
        self.assertEqual((r["total"], r["ganancia_minima"], r["personas"][0]["pone"]), (170.5, 42.3, 85.25))
        self.assertEqual(r["nivel"], "rojo")

    def test_no_es_surebet(self):
        r = calcular({"cuotas": [1.8, 1.9], "total": 100})
        self.assertFalse(r["es_surebet"]); self.assertEqual(r["nivel"], "no")

    def test_redondeo_que_arruina_la_ganancia(self):
        r = calcular({"cuotas": [1.5, 3.2], "total": 20, "redondeo": 10})
        self.assertGreater(r["porcentaje"], 0)      # en teoría sí, con esos montos no
        self.assertFalse(r["es_surebet"]); self.assertEqual(r["nivel"], "no")
        with self.assertRaises(ErrorDeDatos):
            calcular({"cuotas": [2.01, 2.01], "total": 7, "redondeo": 5})

    def test_no_se_pasa_de_la_plata(self):
        for paso in (0, .1, .5, 1, 5):
            for total in (50, 99, 100, 173, 200):
                r = calcular({"cuotas": [2.1, 2.05], "total": total, "redondeo": paso})
                self.assertLessEqual(r["total"], total + 0.011, (paso, total))

    def test_datos_malos(self):
        for d in ({}, {"cuotas": [2]}, {"cuotas": ["x", 2], "total": 5}, {"cuotas": [1, 2], "total": 5},
                  {"cuotas": [2, 3], "total": "nan"}, {"cuotas": [2, 3], "modo": "otro"}):
            with self.assertRaises(ErrorDeDatos):
                calcular(d)


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = servidor.ThreadingHTTPServer(("127.0.0.1", 0), servidor.Manejador)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def ir(self, ruta, datos=None, token=""):
        req = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_port}{ruta}",
                                     None if datos is None else json.dumps(datos).encode(),
                                     {"Authorization": "Bearer " + token})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_flujo(self):
        clave = usuarios.crear("primo")
        cuenta = {"cuotas": [2.1, 2.1], "total": 200, "guardar": True}
        self.assertEqual(self.ir("/api/calcular", cuenta)[0], 401)
        self.assertEqual(self.ir("/api/entrar", {"usuario": "primo", "clave": "mala"})[0], 401)
        t = self.ir("/api/entrar", {"usuario": "primo", "clave": clave})[1]["token"]
        self.assertEqual(self.ir("/api/calcular", cuenta, t)[1]["ganancia_minima"], 10)
        self.assertEqual(len(self.ir("/api/historial", token=t)[1]["historial"]), 1)
        st_l, d_l = self.ir("/api/lista?minimo=0", token=t)
        self.assertEqual(st_l, 200)
        self.assertIn("1xbet", d_l["casas"])
        for malo in ({"cuotas": [2, 3], "modo": "fijo", "fijo": "x"}, {"cuotas": [2, 3], "nombres": 5, "total": 9}):
            self.assertEqual(self.ir("/api/calcular", malo, t)[0], 400)
        usuarios.bloquear("primo")
        self.assertEqual(self.ir("/api/calcular", cuenta, t)[0], 401)

    def test_no_entrega_el_servidor(self):
        for r in ("/../servidor/calculo.py", "/%2e%2e/servidor/API.md", "/..%5cdatos%5cusuarios.json", "/%00"):
            self.assertEqual(self.ir(r)[0], 404)

    def test_freno(self):
        for _ in range(5):
            self.ir("/api/entrar", {"usuario": "nadie", "clave": "x"})
        self.assertEqual(self.ir("/api/entrar", {"usuario": "nadie", "clave": "x"})[0], 429)

    def test_lecturas_piden_llave(self):
        self.assertEqual(self.ir("/api/lecturas", {"casa": "betano", "lecturas": []})[0], 401)
        self.assertEqual(self.ir("/api/lista")[0], 401)


class Buscar(unittest.TestCase):
    def setUp(self):
        buscador._lecturas.clear()

    def pon(self, casa, local, visita, cuotas, hora="15:00", t=1000, **k):
        return buscador.guardar(casa, [{"local": local, "visita": visita, "hora": hora,
                                       "mercados": {k.pop("clave", "1x2"): {"cuotas": cuotas, **k}}}], ahora=t)

    def test_encuentra_y_cuota_minima(self):
        self.pon("betano", "Arsenal FC", "Real Madrid", [3.04, 3.2, 2.5])
        self.pon("betsson", "Arsenal", "Real Madrid", [2.0, 4.0, 3.1])
        self.pon("stake", "Arsenal FC", "Real Madrid CF", [1.75, 3.6, 4.5], hora="", boost=[False, False, True], base=[1.75, 3.6, 3.0])
        s = buscador.buscar(ahora=1010)[0]
        self.assertEqual([p["casa"] for p in s["patas"]], ["betano", "betsson", "stake"])
        self.assertAlmostEqual(s["porcentaje"], 24.82, 1)
        self.assertEqual(s["patas"][1]["cuota_minima"], 2.23)
        self.assertTrue(any("hora" in d for d in s["dudas"]) and any("mejorada" in d or "TOPE" in d for d in s["dudas"]))
        self.assertIn("SUREBET 1", buscador.en_texto([s]))

    def test_un_solo_potenciador_por_casa(self):
        self.pon("betano", "Arsenal FC", "Real Madrid", [2.32, 3.8, 3.05])
        self.pon("stake", "Arsenal FC", "Real Madrid", [3.15, 3.8, 4.5], boost=[True, False, True], base=[2.1, 3.8, 3.0])
        dos, s = buscador.buscar(ahora=1010)
        self.assertEqual([p["potenciador"] for p in s["patas"]], [True, False, False])
        self.assertAlmostEqual(s["porcentaje"], 10.07, 2)
        # con dos primos, cada uno con su cuenta: los dos potenciadores
        self.assertEqual([p.get("cuenta") for p in dos["patas"]], [1, None, 2])
        self.assertAlmostEqual(dos["porcentaje"], 24.56, 1)
        self.assertIn("CON DOS CUENTAS", buscador.en_texto([dos]))
        hoy = __import__("time").mktime((2026, 12, 9, 12, 0, 0, 0, 0, -1))
        dos = buscador._analizar([dict(v, mercados={"1x2": {**v["mercados"]["1x2"], "visto": hoy}}) for v in buscador._grupos()[0]],
                                 "1x2", 100, hoy, cuentas=2)
        texto = [d for d in dos["dudas"] if d.startswith("TOPE")]
        self.assertEqual(len(texto), 1)
        print(texto[0])

    def test_cuotas_viejas_no(self):
        self.pon("betano", "Uno", "Dos", [3.0, 3.2, 2.5]); self.pon("stake", "Uno", "Dos", [2.0, 4.0, 3.1], t=1100)
        self.assertEqual(buscador.buscar(-99, ahora=1105), [])      # no son del mismo momento
        self.pon("betano", "Uno", "Dos", [3.0, 3.2, 2.5], t=1100)
        self.assertEqual(len(buscador.buscar(-99, ahora=1105)), 1)
        self.assertEqual(buscador.buscar(-99, ahora=1500), [])

    def test_mas_menos(self):
        self.pon("betano", "Uno", "Dos", [2.1, 1.75], clave="corners total 8.5")
        self.pon("stake", "Uno", "Dos", [1.7, 2.05], clave="corners total 8.5")
        self.pon("betsson", "Uno", "Dos", [1.2, 4.0], clave="corners total 7.5")   # otra línea: nunca se mezcla
        s = buscador.buscar(ahora=1010)
        self.assertEqual(len(s), 1)
        self.assertEqual([p["resultado"] for p in s[0]["patas"]], ["Más de 8.5 córners", "Menos de 8.5 córners"])
        self.assertAlmostEqual(s[0]["porcentaje"], 3.73, 2)
        self.assertEqual(self.pon("stake", "Uno", "Dos", [1.7, 2.05], clave="goles total 2"), 0)   # sin .5 puede empatar

    def test_una_casa_sola_con_ganancia_es_mala_lectura(self):
        self.assertEqual(self.pon("stake", "Uno", "Dos", [4, 4, 4]), 0)

    def test_no_mezcla(self):
        self.assertEqual(buscador.parecido("Barcelona", "Barcelona Femenino"), 0)
        self.assertEqual(buscador.parecido("Perú Sub 20", "Perú"), 0)
        self.assertLess(buscador.parecido("Manchester United", "Manchester City"), .8)
        self.assertLess(buscador.parecido("Real Madrid", "Real Sociedad"), .8)
        x = {"local": "Uno", "visita": "Dos", "hora": "15:00"}
        self.assertFalse(buscador.mismo_partido(x, {**x, "hora": "18:00"}))

    def test_tarjetas_por_equipo(self):
        self.pon("betsson", "Trabzonspor", "Fenerbahce", [1.3, 3.1], clave="tarjetas local 2.5")
        self.pon("betano", "Trabzonspor", "Fenerbahce", [2.25, 1.55], clave="tarjetas local 2.5")
        self.pon("stake", "Trabzonspor", "Fenerbahce", [3.0, 1.3], clave="tarjetas visita 2.5")   # otro equipo
        s = buscador.buscar(ahora=1010)
        self.assertEqual(len(s), 1)
        self.assertAlmostEqual(s[0]["porcentaje"], 30.37, 2)           # la de la captura del grupo VIP
        self.assertEqual(s[0]["patas"][0]["resultado"], "Más de 2.5 tarjetas de Trabzonspor")
        self.assertTrue(any("contar distinto" in d for d in s[0]["dudas"]))

    def test_une_nombres_reales(self):
        for a, b in (("Inter de Milán", "Inter"), ("FC Porto", "Porto"), ("Como 1907", "Como"), ("Lille OSC", "Lille"),
                     ("FK Bodo/Glimt", "Bodø/Glimt"), ("Real Betis Balompié", "Real Betis"), ("VfB Stuttgart", "Stuttgart")):
            self.assertGreaterEqual(buscador.parecido(a, b), .8, (a, b))


class Recorre(unittest.TestCase):
    def test_turnos_y_bloqueo(self):
        from recorrido import Recorrido
        r = Recorrido(lambda: [("Uno vs Dos", {"betano": "https://www.betano.pe/cuotas-de-partido/x/",
                                               "stake": "https://stake.pe/sports/soccer/a/b/1-x"}, -1, 60)])
        u = r.lectura("stake", "", False, False, ahora=101000)["ir"]
        self.assertIn("turkiye", u)
        self.assertIsNone(r.lectura("betsson", "", False, True, ahora=101003))     # pidió verificación: se deja quieta
        r.lectura("stake", u, True, False, ahora=101005)
        self.assertIn("turquia", r.lectura("betano", r.urls["betano"], True, False, ahora=101006)["ir"])
        self.assertIn("/markets/all", r.lectura("stake", u, True, False, ahora=101031)["ir"])
        self.assertIsNone(r.lectura("betsson", "", True, False, ahora=101035))

    def test_recorrido_pasa_por_todas(self):
        from recorrido import LIGAS, Recorrido
        r, t, vistas = Recorrido(lambda: []), 101000, []
        for _ in range(len(LIGAS) + 3):
            r.lectura("stake", "", False, False, ahora=t)
            vistas.append(r.nombre)
            t += 120
        self.assertEqual(set(vistas[:len(LIGAS)]), {"liga " + n for n, _ in LIGAS})
        self.assertIn("liga LaLiga", vistas)

    def test_fijas_se_guardan_una_vez_y_con_limite(self):
        import fijas
        s = {"local": "Uno", "visita": "Dos", "hora": "12:00", "fecha": "12-12", "mercado": "ambos", "porcentaje": 5.0, "segundos": 3,
             "patas": [{"resultado": "x", "casa": "stake", "cuota": 2.0}]}
        self.assertEqual(fijas.anotar([s], ahora=1e9), 1)
        self.assertEqual(fijas.anotar([{**s, "porcentaje": 3.0}], ahora=1e9 + 60), 1)
        self.assertEqual((fijas._lista[0]["maximo"], fijas._lista[0]["porcentaje"]), (5.0, 3.0))
        self.assertEqual(fijas.anotar([{**s, "mercado": "goles total 2.5"}], ahora=1e9 + 60), 2)
        self.assertEqual(fijas.anotar([], ahora=1e9 + 31 * 86400), 0)
        muchas = [{**s, "mercado": f"goles total {n}.5"} for n in range(fijas.MAXIMO + 20)]
        self.assertEqual(fijas.anotar(muchas, ahora=2e9), fijas.MAXIMO)
        self.assertLess(fijas._ruta().stat().st_size, 1_000_000)

    def test_fechas_distintas_no_se_mezclan(self):
        a = {"local": "Uno", "visita": "Dos", "hora": "12:00", "fecha": "12-12"}
        self.assertTrue(buscador.mismo_partido(a, {**a}))
        self.assertFalse(buscador.mismo_partido(a, {**a, "fecha": "12-19"}))
        self.assertTrue(buscador.mismo_partido({**a, "fecha": "12-31"}, {**a, "fecha": "01-01"}))


class LectorApi(unittest.TestCase):
    def test_parsear_betano_supercuotas_y_estadisticas(self):
        import lector_api
        ahora = 1_700_000_000.0
        ev = {
            "startTime": (ahora + 7200) * 1000,
            "url": "/cuotas-de-partido/uno-dos/99/",
            "participants": [{"name": "Uno FC"}, {"name": "Dos SC"}],
            "markets": [
                {"typeId": 1, "name": "Resultado del partido",
                 "selections": [{"name": "1", "price": 2.0}, {"name": "X", "price": 3.2}, {"name": "2", "price": 3.8}]},
                {"typeId": 2850, "name": "Resultado del partido SuperCuotas",
                 "selections": [{"name": "1", "price": 2.15}, {"name": "X", "price": 3.4}, {"name": "2", "price": 4.0}]},
                {"typeId": 15, "name": "Ambos equipos anotan",
                 "selections": [{"name": "Sí", "price": 1.8}, {"name": "No", "price": 1.95}]},
                {"typeId": 65, "name": "Tarjetas Totales Más/Menos",
                 "selections": [{"name": "Más de 4.5", "price": 1.9}, {"name": "Menos 4.5", "price": 1.85},
                                {"name": "Más de 4.0", "price": 1.5}, {"name": "Menos 4.0", "price": 2.5}]},
                {"typeId": 68, "name": "Uno FC Tarjetas Totales Más/Menos",
                 "selections": [{"name": "Más de 1.5", "price": 1.65}, {"name": "Menos 1.5", "price": 2.15}]},
                {"typeId": 4629, "name": "Total de Faltas Cometidas", "suspended": True,
                 "selections": [{"name": "Más de 22.5", "price": 1.9}, {"name": "Menos 22.5", "price": 1.9}]},
            ],
        }
        p = lector_api.parsear_evento_betano(ev, ahora=ahora)
        self.assertEqual(p["mercados"]["1x2"]["cuotas"], [2.15, 3.4, 4.0])     # SuperCuotas reemplaza al 1x2 normal
        self.assertEqual(p["mercados"]["ambos"]["cuotas"], [1.8, 1.95])
        self.assertEqual(p["mercados"]["tarjetas total 4.5"]["cuotas"], [1.9, 1.85])
        self.assertNotIn("tarjetas total 4.0", p["mercados"])                   # sin .5 se descarta
        self.assertEqual(p["mercados"]["tarjetas local 1.5"]["cuotas"], [1.65, 2.15])
        self.assertNotIn("faltas total 22.5", p["mercados"])                    # suspendido se descarta
        self.assertIsNone(lector_api.parsear_evento_betano({**ev, "liveNow": True}, ahora=ahora))

    def test_parsear_betsson_estadisticas_y_linea_25(self):
        import lector_api
        ahora = 1_700_000_000.0
        evs = [{"id": "e1", "phase": "Prematch", "startDate": "2026-12-12T17:30:00Z", "slug": "futbol/turquia/e1",
                "participants": [{"label": "Visita", "sortOrder": 2}, {"label": "Local", "sortOrder": 1}]}]
        mkts = [
            {"id": "m1", "eventId": "e1", "marketTemplateId": "MW3W", "status": "Open", "lineValue": ""},
            {"id": "m2", "eventId": "e1", "marketTemplateId": "MTG2W25", "status": "Open", "lineValue": "2.5"},
            {"id": "m3", "eventId": "e1", "marketTemplateId": "COU", "status": "Open", "lineValue": "3.5"},
            {"id": "m4", "eventId": "e1", "marketTemplateId": "ACOU", "status": "Closed", "lineValue": "1.5"},
        ]
        sels = [
            {"id": "s1", "marketId": "m1", "selectionTemplateId": "AWAY", "odds": 4.0, "status": "Open"},
            {"id": "s2", "marketId": "m1", "selectionTemplateId": "HOME", "odds": 1.9, "status": "Open"},
            {"id": "s3", "marketId": "m1", "selectionTemplateId": "DRAW", "odds": 3.5, "status": "Open"},
            {"id": "s4", "marketId": "m2", "selectionTemplateId": "OVER", "odds": 1.8, "status": "Open"},
            {"id": "s5", "marketId": "m2", "selectionTemplateId": "UNDER", "odds": 2.0, "status": "Open"},
            {"id": "s6", "marketId": "m3", "selectionTemplateId": "OVER", "odds": 1.75, "status": "Open"},
            {"id": "s7", "marketId": "m3", "selectionTemplateId": "UNDER", "odds": 2.1, "status": "Open"},
            {"id": "s8", "marketId": "m4", "selectionTemplateId": "OVER", "odds": 1.5, "status": "Open"},
            {"id": "s9", "marketId": "m4", "selectionTemplateId": "UNDER", "odds": 2.4, "status": "Open"},
        ]
        boosts = {"s2": {"conditions": {"oddsLimit": {"minOdds": 1.5, "maxOdds": 5.0}},
                         "bonusData": {"type": "Multiplier", "boostedOdds": 20.0}}}
        res = lector_api.parsear_betsson(evs, mkts, sels, ahora=ahora, boosts=boosts)
        self.assertEqual(len(res), 1)
        self.assertEqual((res[0]["local"], res[0]["visita"]), ("Local", "Visita"))
        self.assertEqual(res[0]["mercados"]["1x2"]["cuotas"], [2.3, 3.5, 4.0])
        self.assertEqual(res[0]["mercados"]["1x2"]["base"], [1.9, 3.5, 4.0])
        self.assertEqual(res[0]["mercados"]["1x2"]["boost"], [True, False, False])
        self.assertEqual(res[0]["mercados"]["goles total 2.5"]["cuotas"], [1.8, 2.0])
        self.assertEqual(res[0]["mercados"]["tarjetas total 3.5"]["cuotas"], [1.75, 2.1])
        self.assertNotIn("tarjetas visita 1.5", res[0]["mercados"])

    def test_parsear_betsson_plantillas_alternas_estadisticas(self):
        import lector_api
        ahora = 1_700_000_000.0
        evs = [{"id": "e2", "phase": "Prematch", "startDate": "2026-12-12T17:30:00Z", "slug": "futbol/europa/e2",
                "participants": [{"label": "Omonia", "sortOrder": 1}, {"label": "Celtic", "sortOrder": 2}]}]
        mkts = [
            {"id": "m1", "eventId": "e2", "marketTemplateId": "TSTOUM", "status": "Open", "lineValue": "8.5"},
            {"id": "m2", "eventId": "e2", "marketTemplateId": "TNOFM", "status": "Open", "lineValue": "21.5"},
            {"id": "m3", "eventId": "e2", "marketTemplateId": "STSOOU", "status": "Open", "lineValue": "2.5"},
            {"id": "m4", "eventId": "e2", "marketTemplateId": "OHOUMNM", "status": "Open", "lineValue": "1.5"},
        ]
        sels = [
            {"id": "s1", "marketId": "m1", "selectionTemplateId": "OVER", "odds": 1.85, "status": "Open"},
            {"id": "s2", "marketId": "m1", "selectionTemplateId": "UNDER", "odds": 1.95, "status": "Open"},
            {"id": "s3", "marketId": "m2", "selectionTemplateId": "OVER", "odds": 1.8, "status": "Open"},
            {"id": "s4", "marketId": "m2", "selectionTemplateId": "UNDER", "odds": 2.0, "status": "Open"},
            {"id": "s5", "marketId": "m3", "selectionTemplateId": "OVER", "odds": 1.6, "status": "Open"},
            {"id": "s6", "marketId": "m3", "selectionTemplateId": "UNDER", "odds": 2.25, "status": "Open"},
            {"id": "s7", "marketId": "m4", "selectionTemplateId": "OVER", "odds": 2.1, "status": "Open"},
            {"id": "s8", "marketId": "m4", "selectionTemplateId": "UNDER", "odds": 1.7, "status": "Open"},
        ]
        res = lector_api.parsear_betsson(evs, mkts, sels, ahora=ahora)
        self.assertEqual(res[0]["mercados"]["arco total 8.5"]["cuotas"], [1.85, 1.95])
        self.assertEqual(res[0]["mercados"]["faltas total 21.5"]["cuotas"], [1.8, 2.0])
        self.assertEqual(res[0]["mercados"]["offsides total 2.5"]["cuotas"], [1.6, 2.25])
        self.assertEqual(res[0]["mercados"]["offsides local 1.5"]["cuotas"], [2.1, 1.7])

    def test_parsear_1xbet_principal_y_subjuegos(self):
        import lector_api
        ahora = 1_700_000_000.0
        ev = {
            "I": 774476472, "LI": 118593, "O1": "Omonia Nicosia", "O2": "Celtic", "S": ahora + 7200,
            "GE": [
                {"G": 1, "E": [[{"T": 1, "C": 3.4}], [{"T": 2, "C": 3.5}], [{"T": 3, "C": 2.1}]]},
                {"G": 19, "E": [[{"T": 180, "C": 1.75}], [{"T": 181, "C": 2.05}]]},
                {"G": 17, "E": [[{"T": 9, "P": 2.5, "C": 1.85}, {"T": 9, "P": 2, "C": 1.4}],
                                [{"T": 10, "P": 2.5, "C": 1.95}, {"T": 10, "P": 2, "C": 2.9}]]},
            ],
        }
        subjuegos = [
            ("offsides", {"GE": [
                {"G": 15, "E": [[{"T": 11, "P": 1.5, "C": 1.64}], [{"T": 12, "P": 1.5, "C": 2.07}]]},
                {"G": 17, "E": [[{"T": 9, "P": 2.5, "C": 1.42, "B": True}], [{"T": 10, "P": 2.5, "C": 2.55}]]},
            ]}),
            ("meta", {"GE": [
                {"G": 62, "E": [[{"T": 13, "P": 7.5, "C": 2.0}], [{"T": 14, "P": 7.5, "C": 1.68}]]},
            ]}),
        ]
        p = lector_api.parsear_1xbet(ev, ahora=ahora, subjuegos=subjuegos)
        self.assertEqual(p["url"], "https://pe.1xbet.com/es/line/football/118593/774476472")
        self.assertEqual(p["mercados"]["1x2"]["cuotas"], [3.4, 3.5, 2.1])
        self.assertEqual(p["mercados"]["ambos"]["cuotas"], [1.75, 2.05])
        self.assertEqual(p["mercados"]["goles total 2.5"]["cuotas"], [1.85, 1.95])
        self.assertNotIn("goles total 2.0", p["mercados"])
        self.assertEqual(p["mercados"]["offsides local 1.5"]["cuotas"], [1.64, 2.07])
        self.assertNotIn("offsides total 2.5", p["mercados"])   # bloqueado (B=True) se descarta
        self.assertEqual(p["mercados"]["meta visita 7.5"]["cuotas"], [2.0, 1.68])
        # Filtra agregados sintéticos "Locales vs Visitantes"
        self.assertIsNone(lector_api.parsear_1xbet({**ev, "O1": "Locales", "O2": "Visitantes"}, ahora=ahora))

    def test_handicaps_banda_y_primer_tiempo_en_todas_las_casas(self):
        import lector_api
        ahora = 1_700_000_000.0
        # 1) Betano: handicap offsides (-1.5/+1.5) y goles 1er tiempo
        ev_b = {
            "startTime": (ahora + 7200) * 1000, "url": "/cuotas-de-partido/real-madrid-arsenal/1/",
            "participants": [{"name": "Real Madrid"}, {"name": "Arsenal"}],
            "markets": [
                {"typeId": 4114, "name": "Hándicap - Total de Offsides", "selections": [
                    {"name": "Real Madrid -1.5", "handicap": -1.5, "price": 3.7},
                    {"name": "Arsenal +1.5", "handicap": 1.5, "price": 1.25},
                    {"name": "Real Madrid 0.0", "handicap": 0.0, "price": 1.9},
                    {"name": "Arsenal 0.0", "handicap": 0.0, "price": 1.9},
                ]},
                {"typeId": 14, "name": "Goles en Primer Tiempo", "selections": [
                    {"name": "Más de 1.5", "price": 2.4}, {"name": "Menos 1.5", "price": 1.55},
                ]},
            ],
        }
        pb = lector_api.parsear_evento_betano(ev_b, ahora=ahora)
        self.assertEqual(pb["mercados"]["hnd offsides -1.5"]["cuotas"], [3.7, 1.25])
        self.assertNotIn("hnd offsides +0.0", pb["mercados"])
        self.assertEqual(pb["mercados"]["goles1t total 1.5"]["cuotas"], [2.4, 1.55])

        # 2) 1xBet: handicap offsides (mismo signo desde local) + saques de banda + 1er tiempo
        ev_x = {
            "I": 999, "LI": 118587, "O1": "Real Madrid", "O2": "Arsenal", "S": ahora + 7200,
            "GE": [{"G": 1, "E": [[{"T": 1, "C": 2.1}], [{"T": 2, "C": 3.4}], [{"T": 3, "C": 3.5}]]}],
        }
        sgs_x = [
            ("offsides", {"GE": [{"G": 2, "E": [[{"T": 7, "P": -1.5, "C": 2.6}], [{"T": 8, "P": 1.5, "C": 1.53}]]}]}),
            ("banda", {"GE": [{"G": 17, "E": [[{"T": 9, "P": 35.5, "C": 1.85}], [{"T": 10, "P": 35.5, "C": 1.95}]]}]}),
            ("goles1t", {"GE": [{"G": 17, "E": [[{"T": 9, "P": 1.5, "C": 2.1}], [{"T": 10, "P": 1.5, "C": 1.72}]]}]}),
        ]
        px = lector_api.parsear_1xbet(ev_x, ahora=ahora, subjuegos=sgs_x)
        self.assertEqual(px["mercados"]["hnd offsides -1.5"]["cuotas"], [2.6, 1.53])
        self.assertEqual(px["mercados"]["banda total 35.5"]["cuotas"], [1.85, 1.95])
        self.assertEqual(px["mercados"]["goles1t total 1.5"]["cuotas"], [2.1, 1.72])

        # Verifica que buscador cruza hnd offsides -1.5 (3.70 vs 1.53 = +8.23%!) y formatea bien los resultados
        buscador._lecturas.clear()
        buscador.guardar("betano", [pb], ahora=ahora)
        buscador.guardar("1xbet", [px], ahora=ahora)
        sbs = buscador.buscar(0, ahora=ahora + 5)
        hnd_sb = next(s for s in sbs if s["mercado"] == "hnd offsides -1.5")
        self.assertAlmostEqual(hnd_sb["porcentaje"], 8.24, 1)
        self.assertEqual([p["resultado"] for p in hnd_sb["patas"]],
                         ["Real Madrid -1.5 fueras de juego", "Arsenal +1.5 fueras de juego"])

    def test_parsear_altenar_apuestatotal_doradobet_y_boosts(self):
        import lector_api
        ahora = 1_700_000_000.0
        ev = {"id": 18349842, "startDate": "2026-12-12T17:45:00Z",
              "competitors": [{"id": 1, "name": "Omonia"}, {"id": 2, "name": "Celtic"}]}
        mkts = [
            {"id": 10, "typeId": 1, "desktopOddIds": [[101, 102, 103]]},
            {"id": 20, "typeId": 16, "desktopOddIds": [[201, 202, 203, 204]]},
            {"id": 30, "typeId": 15730, "sv": "1.5|4753", "desktopOddIds": [[301, 302]]},
            {"id": 40, "typeId": 177, "sv": "4.5", "desktopOddIds": [[401, 402]]},
        ]
        odds = [
            {"id": 101, "typeId": 1, "name": "Omonia", "price": 3.1, "oddStatus": 0},
            {"id": 102, "typeId": 2, "name": "Empate", "price": 3.75, "oddStatus": 0},
            {"id": 103, "typeId": 3, "name": "Celtic", "price": 2.15, "oddStatus": 0},
            {"id": 201, "typeId": 1714, "name": "Omonia (+1.5)", "price": 1.25, "sv": "+1.5", "oddStatus": 0},
            {"id": 202, "typeId": 1715, "name": "Celtic (-1.5)", "price": 3.6, "sv": "+1.5", "oddStatus": 0},
            {"id": 203, "typeId": 1714, "name": "Omonia (+0.25)", "price": 1.9, "sv": "+0.25", "oddStatus": 0},
            {"id": 204, "typeId": 1715, "name": "Celtic (-0.25)", "price": 1.9, "sv": "+0.25", "oddStatus": 0},
            {"id": 301, "typeId": 12, "name": "Más de 1.5", "price": 2.08, "sv": "1.5|4753", "oddStatus": 0},
            {"id": 302, "typeId": 13, "name": "Menos de 1.5", "price": 1.62, "sv": "1.5|4753", "oddStatus": 0},
            {"id": 401, "typeId": 12, "name": "Más de 4.5", "price": 1.8, "sv": "4.5", "oddStatus": 0},
            {"id": 402, "typeId": 13, "name": "Menos de 4.5", "price": 1.9, "sv": "4.5", "oddStatus": 0},
        ]
        boosts = [
            {"isBB": False, "odds": [{"marketId": 10, "selectionId": 101}], "boostInfo": {"price": 3.5}},
            {"isBB": True, "odds": [{"marketId": 10, "selectionId": 103}], "boostInfo": {"price": 5.0}},
        ]
        p = lector_api.parsear_altenar("doradobet", ev, mkts, odds, boosts_raw=boosts, ahora=ahora)
        self.assertEqual(p["url"], "https://doradobet.com/deportes-en-vivo?page=event&eventId=18349842")
        self.assertEqual(p["mercados"]["1x2"]["cuotas"], [3.5, 3.75, 2.15])
        self.assertEqual(p["mercados"]["1x2"]["boost"], [True, False, False])
        self.assertEqual(p["mercados"]["hnd goles +1.5"]["cuotas"], [1.25, 3.6])
        self.assertNotIn("hnd goles +0.25", p["mercados"])
        self.assertEqual(p["mercados"]["offsides local 1.5"]["cuotas"], [2.08, 1.62])
        self.assertEqual(p["mercados"]["corners1t total 4.5"]["cuotas"], [1.8, 1.9])

    def test_parsear_stake_graphql(self):
        import lector_api
        ahora = 1_700_000_000.0
        fix = {
            "slug": "123-uno-dos", "status": "active",
            "data": {"startTime": "Sat, 12 Dec 2026 17:30:00 GMT", "competitors": [{"name": "Uno"}, {"name": "Dos"}]},
            "groups": [{"templates": [
                {"extId": "1", "markets": [{"extId": "1", "status": "active", "specifiers": "", "outcomes": [
                    {"id": "o1", "extId": "1", "name": "Uno", "odds": 1.51, "active": True},
                    {"id": "o2", "extId": "2", "name": "empate", "odds": 4.6, "active": True},
                    {"id": "o3", "extId": "3", "name": "Dos", "odds": 5.0, "active": True},
                ]}]},
                {"extId": "139", "markets": [{"extId": "139", "status": "active", "specifiers": "total=4.5", "outcomes": [
                    {"id": "o4", "extId": "12", "name": "más de 4.5", "odds": 2.2, "active": True},
                    {"id": "o5", "extId": "13", "name": "menos de 4.5", "odds": 1.65, "active": True},
                ]}]},
                {"extId": "18", "markets": [{"extId": "18", "status": "active", "specifiers": "total=2.75", "outcomes": [
                    {"id": "o6", "extId": "12", "name": "más de 2.75", "odds": 1.9, "active": True},
                    {"id": "o7", "extId": "13", "name": "menos de 2.75", "odds": 1.9, "active": True},
                ]}]},
            ]}],
        }
        boosts = {"o1": ("PERCENTAGE", 20.0), "o3": ("FIXED_PRICE", 6.0)}
        p = lector_api.parsear_fixture_stake(fix, "spain", "la-liga", ahora=ahora, boosts=boosts)
        self.assertEqual(p["mercados"]["1x2"]["cuotas"], [1.81, 4.6, 6.0])
        self.assertEqual(p["mercados"]["1x2"]["base"], [1.51, 4.6, 5.0])
        self.assertEqual(p["mercados"]["1x2"]["boost"], [True, False, True])
        self.assertEqual(p["mercados"]["tarjetas total 4.5"]["cuotas"], [2.2, 1.65])
        self.assertNotIn("goles total 2.75", p["mercados"])

    def test_guardar_admite_muchos_mercados_y_no_pisa_boost_fresco(self):
        buscador._lecturas.clear()
        mkts = {f"goles total {n}.5": {"cuotas": [1.9, 1.9]} for n in range(1, 80)}
        buscador.guardar("betano", [{"local": "Alfa", "visita": "Beta", "hora": "12:00", "mercados": mkts}], ahora=5000)
        self.assertEqual(len(buscador._lecturas[("betano", "Alfa", "Beta")]["mercados"]), 79)
        buscador.guardar("stake", [{"local": "Alfa", "visita": "Beta", "hora": "12:00",
                                    "mercados": {"1x2": {"cuotas": [2.4, 3.3, 3.5], "base": [2.0, 3.3, 3.5], "boost": [True, False, False]}}}], ahora=5000)
        buscador.guardar("stake", [{"local": "Alfa", "visita": "Beta", "hora": "12:00",
                                    "mercados": {"1x2": {"cuotas": [2.0, 3.3, 3.5]}}}], ahora=5030)
        self.assertEqual(buscador._lecturas[("stake", "Alfa", "Beta")]["mercados"]["1x2"]["cuotas"][0], 2.4)

    def test_parsear_ufc_box_y_basquet_multicasa(self):
        import lector_api, time
        ahora = time.time()
        fut_ms = int((ahora + 7200) * 1000)
        fut_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ahora + 7200))
        # Betano UFC
        p_bt = lector_api.parsear_betano_ufc_box({
            "startTime": fut_ms, "url": "/cuotas-de-partido/a-b/1/",
            "participants": [{"name": "Roque Moreira"}, {"name": "Nilson Rojas"}],
            "markets": [
                {"type": "H2HT", "selections": [{"name": "Roque Moreira", "price": 1.47}, {"name": "Nilson Rojas", "price": 2.7}]},
                {"type": "RDOU", "selections": [{"name": "Más de 2.5", "price": 2.02, "handicap": 2.5},
                                                {"name": "Menos de 2.5", "price": 1.75, "handicap": 2.5}]},
            ],
        }, ahora=ahora)
        self.assertEqual(p_bt["deporte"], "ufc-box")
        self.assertEqual(p_bt["mercados"]["pelea"]["cuotas"], [1.47, 2.7])
        self.assertEqual(p_bt["mercados"]["asaltos total 2.5"]["cuotas"], [2.02, 1.75])
        # Stake UFC limpia "Apellido, Nombre"
        p_st = lector_api.parsear_stake_ufc_box({
            "slug": "1-brady-bonfim",
            "data": {"startTime": fut_iso, "teams": [{"name": "Brady, Sean", "qualifier": "home"}, {"name": "Gabriel Bonfim", "qualifier": "away"}]},
            "groups": [{"templates": [{"extId": "186", "markets": [{"extId": "186", "status": "active", "outcomes": [
                {"name": "Brady, Sean", "odds": 2.24, "active": True}, {"name": "Gabriel Bonfim", "odds": 1.6, "active": True}
            ]}]}]}],
        }, "mma", "ufc", "ufc-fn", ahora=ahora)
        self.assertEqual(p_st["local"], "Sean Brady")
        self.assertEqual(p_st["mercados"]["pelea"]["cuotas"], [2.24, 1.6])
        # 1xBet Basquet: ganador OT (101), 1x2 reg (2766), puntos total 3 dígitos (17), hnd puntos (2)
        p_xb = lector_api.parsear_1xbet_basquet({
            "I": 999, "S": int(ahora + 7200), "O1": "Miami Heat", "O2": "Cleveland Cavaliers",
            "GE": [
                {"G": 101, "E": [[{"T": 401, "C": 1.8}], [{"T": 402, "C": 2.05}]]},
                {"G": 2766, "E": [[{"T": 3653, "C": 1.88}], [{"T": 3654, "C": 14.0}], [{"T": 3655, "C": 2.12}]]},
                {"G": 17, "E": [[{"T": 9, "C": 1.9, "P": 235.5}], [{"T": 10, "C": 1.9, "P": 235.5}]]},
                {"G": 2, "E": [[{"T": 7, "C": 1.92, "P": -1.5}], [{"T": 8, "C": 1.92, "P": 1.5}]]},
            ],
        }, ahora=ahora)
        self.assertEqual(p_xb["deporte"], "basquet")
        self.assertEqual(p_xb["mercados"]["ganador"]["cuotas"], [1.8, 2.05])
        self.assertEqual(p_xb["mercados"]["1x2"]["cuotas"], [1.88, 14.0, 2.12])
        self.assertEqual(p_xb["mercados"]["puntos total 235.5"]["cuotas"], [1.9, 1.9])
        self.assertEqual(p_xb["mercados"]["hnd puntos -1.5"]["cuotas"], [1.92, 1.92])


if __name__ == "__main__":
    unittest.main()
