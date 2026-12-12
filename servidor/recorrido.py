"""Decide qué página mira cada casa: las tres ven lo mismo a la vez, para comparar cuotas del mismo momento.
Un país, un partido (primero los que dan ganancia y los más próximos), otro país... Cuando ya dio la vuelta a todos,
solo repite los países que toca y el resto del tiempo mira partidos. Despacio: cada paso dura de 12 a 110 segundos.
Hay dos filas a la vez: una pasa por las ligas y otra por los partidos (cada una con su pestaña por casa)."""
import threading, time

B, S, K = "https://www.betano.pe/sport/futbol/", "https://www.betsson.pe/es/apuestas-deportivas/futbol/", "https://stake.pe/sports/soccer/"
# copas aparte; lo demás por país: la página del país trae todas sus divisiones (en Betano son pestañas).
# nombre, betano, betsson, stake ("" = esa casa no lo tiene)
_TODAS = [(n, {c: u for c, u in (("betano", b and (B + (b[3:] if b.startswith("../") else "campeonatos/" + b) + "/?bt=matchresult")), ("betsson", s and S + s),
                                ("stake", k and K + k)) if u}) for n, b, s, k in (
    tuple(x.strip() for x in fila.split("|")) for fila in """
Champions | champions-league/188566 | champions-league/uefa-champions-league | international-clubs/uefa-champions-league
Europa League | uefa-europa-league/188567 | europa-league/uefa-europa-league | international-clubs/uefa-europa-league
Conference | uefa-conference-league/189602 | conference-league/uefa-conference-league | international-clubs/uefa-conference-league
LaLiga | ../espana/laliga/5 | espana/espana-la-liga | spain/la-liga
Premier | ../inglaterra/premier-league/1 | inglaterra/inglaterra-premier-league | england/premier-league
Serie A | ../italia/serie-a/1635 | italia/italia-serie-a | italy/serie-a
Ligue 1 | ../francia/ligue-1/215 | francia/francia-ligue-1 | france/ligue-1
Bundesliga | ../alemania/bundesliga/216 | alemania/alemania-bundesliga | germany/bundesliga
Eredivisie | paises-bajos/11376 | paises-bajos/paises-bajos-eredivisie | netherlands/eredivisie
Portugal 1 | portugal/11382 | portugal/portugal-primeira-liga | portugal/liga-portugal
Perú | peru/11380 | peru | peru
Turquía | turquia/11384 | turquia | turkiye
Inglaterra | inglaterra/1 | inglaterra | england
España | espana/2 | espana | spain
Italia | italia/87 | italia | italy
Alemania | alemania/24 | alemania | germany
Francia | francia/23 | francia | france
Portugal | portugal/11382 | portugal | portugal
Países Bajos | paises-bajos/11376 | paises-bajos | netherlands
Argentina | argentina/11319 | argentina | argentina
Brasil | brasil/10004 | brasil | brazil
México | mexico/11375 | mexico | mexico
Colombia | colombia/11333 | colombia | colombia
Ecuador | ecuador/11340 | ecuador | ecuador
Chile | chile/11331 | chile | chile
EE. UU. | ee-uu/11387 | usa | usa
Escocia | escocia/91 | escocia | scotland
Bélgica | belgica/11324 | belgica | belgium
Amistosos | internacional/11364 | internacionales | international
Arabia Saudita | arabia-saudita/11462 | arabia-saudita | saudi-arabia
Australia | australia/11321 | australia | australia
Austria | austria/11322 | austria | austria
Suiza | suiza/11394 | suiza | switzerland
Grecia | grecia/90 | grecia | greece
Dinamarca | dinamarca/11339 | dinamarca | denmark
Noruega | noruega/11378 | noruega | norway
Polonia | polonia/11381 | polonia | poland
República Checa | republica-checa/11338 | republica-checa | czechia
Eslovaquia | eslovaquia/11392 | slovakia | slovakia
Croacia | croacia/11334 | croacia | croatia
Serbia | serbia/11389 | serbia | serbia
Rumanía | rumania/11383 | rumania | romania
Hungría | hungria/11363 | hungria | hungary
Bulgaria | bulgaria/11328 | bulgaria |
Ucrania | ucrania/11386 | ukraine | ukraine
Chipre | chipre/11336 | chipre | cyprus
Israel | israel/11429 | israel | israel
Irlanda del Norte | irlanda-del-norte/11377 | irlanda-del-norte | northern-ireland
Japón | japon/11372 | japon | japan
Corea del Sur | corea-del-sur/11373 | corea-del-sur | republic-of-korea
Egipto | egipto/11485 | egipto | egypt
Emiratos | emiratos-arabes-unidos/11445 | uae | united-arab-emirates
Catar | catar/11447 | qatar | qatar
India | india/11369 | india | india
Indonesia | indonesia/11412 | indonesia | indonesia
Tailandia | tailandia/11425 | tailandia | thailand
Irak | irak/11490 | irak | iraq
Irán | | iran | iran
Líbano | libano/11497 | libano | lebanon
Túnez | tunez/188478 | tunez | tunisia
Costa Rica | costa-rica/11453 | costa-rica | costa-rica
Guatemala | guatemala/11434 | guatemala | guatemala
Honduras | honduras/11526 | | honduras
Uzbekistán | | uzbekistan | uzbekistan
Bolivia | bolivia/11325 | bolivia |
Albania | albania/11317 | albania |
Armenia | armenia/11427 | armenia |
Azerbaiyán | azerbaiyan/11428 | azerbaiyan |
Bosnia | bosnia-y-herzegovina/11478 | bosnia-y-herzegovina |
Malta | malta/11491 | malta |
Montenegro | montenegro/11517 | montenegro |
Argelia | argelia/11474 | argelia |
Botsuana | botsuana/188886 | botsuana |
Camerún | camerun/188502 | camerun |
Kenia | kenia/188472 | kenia |
Uganda | uganda/188506 | uganda |
""".strip().splitlines())]
# copas europeas, ligas top, Turquía, Sudamérica/Norteamérica y divisiones con gran volumen de mercados de estadísticas
ACTIVAS = (
    "Turquía", "Champions", "Europa League", "Conference", "Amistosos",
    "LaLiga", "Premier", "Serie A", "Ligue 1", "Bundesliga", "Eredivisie", "Portugal 1",
    "Perú", "Argentina", "Brasil", "México", "Colombia", "Chile", "EE. UU.",
    "Inglaterra", "España", "Escocia", "Bélgica", "Arabia Saudita",
)
LIGAS = [next(x for x in _TODAS if x[0] == n) for n in ACTIVAS]
HOY, LEJOS, VACIA = 10 * 60, 30 * 60, 2 * 3600     # cada cuánto se repite: si juega hoy o mañana, si no, y si no hay partidos
MIN, MAX, MAX_LIGA, CASTIGO = 12, 75, 110, 30 * 60


def _camino(u):
    return str(u).split("?")[0].rstrip("/")


class Recorrido:
    def __init__(self, partidos, solo=None, otra=None):
        self.solo = solo                  # "ligas", "partidos" o None (las dos cosas)
        self.partidos = partidos          # función: [(nombre, {casa: url}, mejor porcentaje, minutos que faltan)]
        self.lock = threading.Lock()
        self.toca_liga, self.seguidos = {}, 0     # liga -> desde cuándo se puede volver a mirar
        self.con, self.pronto = set(), False
        self.inicio, self.nombre, self.urls, self.listas = 0, "", {}, set()
        self.visto, self.bloqueo, self.vacias = {}, {}, {}
        if otra:                          # si una casa pide verificar, paran las dos filas
            self.visto, self.bloqueo = otra.visto, otra.bloqueo

    def _paso(self, casa):
        return f"{self.inicio:.0f} {self.urls[casa]}"

    def _siguiente(self, ahora):
        if self.nombre.startswith("liga "):
            n = self.nombre[5:]
            self.vacias[n] = sorted(set(self.urls) - self.con)
            self.toca_liga[n] = ahora + (VACIA if len(self.con) < 2 else HOY if self.pronto else LEJOS)
        n, urls = min(LIGAS, key=lambda x: self.toca_liga.get(x[0], 0))
        hay_liga = self.toca_liga.get(n, 0) <= ahora
        elegido = None
        if self.solo == "partidos" or (self.nombre and not (self.solo == "ligas" and hay_liga) and (self.seguidos < 1 or not hay_liga)):
            def turco(p):                 # ahí salen las mejores de tarjetas, aunque falten días
                return any("/turquia/" in u or "/turkiye/" in u for u in p[1].values())

            def toca(p):                  # los que dan ganancia, cada 3 min; los que casi, cada 8
                return self.visto.get(p[0], 0) + (180 if p[2] > 0 else 480 if p[2] > -1 else 1200 if p[3] < 1440 or turco(p) else 7200)
            elegido = min((p for p in self.partidos() if toca(p) <= ahora),
                          key=lambda p: (p[2] <= 0, p[3] > 240, not turco(p), p[3] > 1440, p[3] > 2880, toca(p)), default=None)
        if elegido:
            self.seguidos += 1
            self.visto[elegido[0]] = ahora
            self.nombre, self.urls = "partido " + elegido[0], dict(elegido[1])
            if "stake" in self.urls:
                self.urls["stake"] += "/markets/all"
        elif self.solo == "partidos":     # aún no hay partidos conocidos: espera donde está
            self.nombre, self.urls = "", {}
        else:                             # si no toca nada, igual sigue por la liga más atrasada
            self.seguidos = 0
            self.nombre, self.urls = "liga " + n, dict(urls)
        self.con, self.pronto = set(), False
        self.inicio, self.listas = ahora, set()

    def avance(self):
        return f"{len(self.toca_liga)} de {len(LIGAS)}"

    def lectura(self, casa, pagina, con_cuotas, bloqueada, ahora=None, paso=None, trae=False, pronto=False):
        """La casa informa dónde está; devuelve a dónde debe ir (o None)."""
        ahora = ahora or time.time()
        with self.lock:
            if bloqueada:                  # no se insiste: se deja quieta media hora
                self.bloqueo[casa] = ahora + CASTIGO
            activas = {c for c in self.urls if self.bloqueo.get(c, 0) <= ahora}
            mia = casa in self.urls and (_camino(pagina).startswith(_camino(self.urls[casa]).removesuffix("/markets/all"))
                                         or (casa == "betano" and paso == self._paso(casa)))     # sus pestañas cambian la dirección
            if mia:
                self.pronto |= pronto
                if con_cuotas:
                    self.listas.add(casa)
                if trae:
                    self.con.add(casa)
            lleva, tope = ahora - self.inicio, MAX_LIGA if self.nombre.startswith("liga ") else MAX
            if lleva >= tope or (lleva >= MIN and activas <= self.listas):
                self._siguiente(ahora)
            u = self.urls.get(casa)
            if not u or self.bloqueo.get(casa, 0) > ahora:
                return None
            return {"ir": u, "paso": self._paso(casa)}
