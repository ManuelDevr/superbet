"""Dibuja una fija como tarjeta (PNG): fondo azul oscuro, una columna por casa y todo calculado."""
import io

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

import mensaje

FONDO, CAJA, BORDE = (11, 17, 32), (19, 28, 49), (38, 52, 84)
BLANCO, GRIS, VERDE, AMBAR = (241, 245, 249), (138, 152, 180), (34, 224, 122), (251, 191, 36)
FOSFO = (244, 255, 253)        # blanco fosforescente: se dibuja con brillo alrededor
NIVELES = ((20, FOSFO), (10, (192, 100, 255)), (5, (251, 191, 36)), (0, VERDE))   # blanco, morado, amarillo, verde
CASAS = {"betano": ((255, 80, 10), "BETANO"), "betsson": ((255, 110, 0), "BETSSON"), "stake": ((20, 117, 225), "STAKE"),
         "1xbet": ((28, 110, 190), "1XBET"), "apuestatotal": ((214, 31, 38), "APUESTA TOTAL"),
         "doradobet": ((90, 105, 140), "DORADOBET"), "olimpo": ((0, 130, 100), "OLIMPO")}
E = 2                          # se dibuja al doble para que se vea nítida


def _letra(tam, negrita=False):
    # Windows primero; en la nube (Linux) usa DejaVu, que instala el Dockerfile
    for n in (("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf") if negrita else ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(n, tam * E)
        except OSError:
            pass
    return ImageFont.load_default(tam * E)


def color(pct):
    return next(c for m, c in NIVELES if pct >= m)


def _brillo(im, caja, radio=10, r=12):
    """Resplandor de neón alrededor de una caja."""
    x, y, x2, y2 = (v * E for v in caja)
    luz = Image.new("L", im.size, 0)
    ImageDraw.Draw(luz).rounded_rectangle((x, y, x2, y2), r * E, fill=255)
    luz = luz.filter(ImageFilter.GaussianBlur(radio * E))
    im.paste(Image.new("RGB", im.size, (140, 255, 244)), (0, 0), luz.point(lambda v: int(v * 0.75)))


def _ajustar(d, texto, ancho, tam, negrita=True, minimo=11):
    """Achica la letra hasta que entre; si ni así entra, corta con puntos."""
    while tam > minimo and d.textlength(texto, _letra(tam, negrita)) > ancho * E:
        tam -= 1
    f = _letra(tam, negrita)
    while len(texto) > 3 and d.textlength(texto, f) > ancho * E:
        texto = texto[:-2].rstrip() + "…"
    return texto, f


def _lineas(d, texto, f, ancho, maximo=3):
    salida, linea = [], ""
    for p in texto.split():
        if linea and d.textlength(f"{linea} {p}", f) > ancho * E:
            salida.append(linea)
            linea = p
        else:
            linea = f"{linea} {p}".strip()
    salida.append(linea)
    if len(salida) > maximo:
        salida = salida[:maximo - 1] + [" ".join(salida[maximo - 1:])]
    return salida


def dibujar(s, monto=100):
    plan = mensaje.reparto(s, monto)
    ANCHO, M, SEP, n = 760, 28, 14, len(s["patas"])
    ANCHO_COL = (ANCHO - 2 * M - SEP * (n - 1)) // n
    pie = " · ".join(x for x in ("REVISAR TOPE DEL SUPER AUMENTO" if mensaje.sin_tope(s) else "",
                                 "" if mensaje.segura(s) else "FALTA CONFIRMACIÓN") if x)
    alto = 566 if pie else 520
    im = Image.new("RGB", (ANCHO * E, alto * E), FONDO)
    d = ImageDraw.Draw(im)
    nivel = color(s["porcentaje"])

    def t(x, y, texto, f, c=BLANCO, ancla="la"):
        d.text((x * E, y * E), texto, font=f, fill=c, anchor=ancla)

    def caja(x, y, w, h, relleno=CAJA, borde=BORDE, r=12):
        d.rounded_rectangle((x * E, y * E, (x + w) * E, (y + h) * E), r * E, fill=relleno, outline=borde, width=E)

    if nivel == FOSFO:
        _brillo(im, (0, 0, ANCHO, 6), 9, 0)
        _brillo(im, (ANCHO - M - 150, 30, ANCHO - M, 96), 11)
    d.rectangle((0, 0, ANCHO * E, 6 * E), fill=nivel)
    deporte = {"ufc-box": "UFC Y BOX", "basquet": "BÁSQUET", "tenis": "TENIS", "hockey": "HOCKEY", "voley": "VÓLEY"}.get(s.get("deporte"), "FÚTBOL")
    ejemplo = f"EJEMPLO CON S/ {monto}" if abs(plan["total"] - monto) < 1 else "CALCULADO HASTA EL TOPE"
    t(M, 26, f"{deporte} · {ejemplo}", _letra(13, True), nivel)
    partido, f = _ajustar(d, f"{s['local']} vs {s['visita']}{mensaje.de_dos(s)}", ANCHO - 2 * M - 170, 28, minimo=17)
    t(M, 46, partido, f)
    t(M, 88, mensaje._cuando(s).replace("Sabado", "Sábado").replace("Miercoles", "Miércoles"), _letra(16), GRIS)
    caja(ANCHO - M - 150, 30, 150, 66, (14, 46, 52) if nivel == FOSFO else tuple(v // 5 + 8 for v in nivel), nivel)
    t(ANCHO - M - 75, 63, f"+{s['porcentaje']:.2f}%", _letra(27, True), nivel, "mm")

    y = 126
    caja(M, y, ANCHO - 2 * M, 84)
    tercio = (ANCHO - 2 * M) / 3
    for i, (nom, val, c) in enumerate((("PONEN EN TOTAL", plan["total"], BLANCO), ("COBRAN", plan["total"] + plan["ganancia_minima"], BLANCO),
                                       ("GANAN", plan["ganancia_minima"], VERDE))):
        x = M + 22 + tercio * i
        t(x, y + 16, nom, _letra(12, True), GRIS)
        t(x, y + 36, f"S/ {val:.2f}", _letra(25, True), c)

    y, alto_col = 228, 262
    for i, (p, fila) in enumerate(zip(s["patas"], plan["resultados"])):
        x, w = M + i * (ANCHO_COL + SEP), ANCHO_COL
        c, nombre = CASAS.get(p["casa"], ((90, 105, 140), p["casa"].upper()))
        caja(x, y, w, alto_col)
        caja(x + 16, y + 16, w - 32, 34, c, c, 8)
        t(x + w / 2, y + 33, nombre, _letra(16, True), BLANCO, "mm")
        if p.get("cuenta"):
            t(x + w / 2, y + 60, f"PERSONA {p['cuenta']}", _letra(12, True), AMBAR, "ma")
        fr = _letra(17 if n == 2 else 15, True)
        for k, l in enumerate(_lineas(d, p["resultado"], fr, w - 28)):
            l, fl = _ajustar(d, l, w - 24, 17 if n == 2 else 15)
            t(x + w / 2, y + 80 + k * 22, l, fl, BLANCO, "ma")
        tope = mensaje.buscador.tope_pata(p, s["mercado"], mensaje.time.strftime("%Y-%m-%d"), s["local"], s["visita"])
        t(x + w / 2, y + 148, "SUPER AUMENTO" + (f" · TOPE S/ {tope:g}" if tope else "") if p["potenciador"]
          else "CUOTA NORMAL" if any(q["potenciador"] for q in s["patas"]) else "CUOTA", _letra(11, True),
          AMBAR if p["potenciador"] else GRIS, "ma")
        t(x + w / 2, y + 161, f"{p['cuota']:.2f}", _letra(25, True), AMBAR if p["potenciador"] else BLANCO, "ma")
        caja(x + 16, y + 202, w - 32, 46, (12, 58, 40), VERDE, 9)
        txt, fb = _ajustar(d, f"PONER S/ {fila['apostar']:.2f}", w - 44, 20)
        t(x + w / 2, y + 225, txt, fb, VERDE, "mm")
    if pie:
        caja(M, 506, ANCHO - 2 * M, 38, (56, 42, 10), AMBAR, 9)
        t(ANCHO / 2, 525, pie, _letra(16, True), AMBAR, "mm")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def expirada(s, sello, motivo, ojo=""):
    """La misma tarjeta, pero en gris y abajo por qué ya no va."""
    vieja = Image.open(io.BytesIO(dibujar(s))).convert("RGB")
    gris = Image.blend(ImageOps.grayscale(vieja).convert("RGB"), Image.new("RGB", vieja.size, FONDO), 0.45)
    c, alto = (AMBAR if sello == "YA EMPEZÓ" else (255, 84, 89)), (92 if ojo else 68) * E
    im = Image.new("RGB", (vieja.width, vieja.height + alto), FONDO)
    im.paste(gris)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, im.width, 6 * E), fill=c)
    # por qué
    y = vieja.height
    d.rounded_rectangle((28 * E, y, im.width - 28 * E, y + alto - 16 * E), 9 * E, fill=CAJA, outline=c, width=E)
    texto, f = _ajustar(d, motivo, 660, 20, minimo=13)
    d.text((im.width / 2, y + (26 if ojo else 27) * E), texto, font=f, fill=BLANCO, anchor="mm")
    if ojo:
        d.text((im.width / 2, y + 54 * E), ojo, font=_letra(15), fill=GRIS, anchor="mm")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def leyenda():
    """Qué significa cada color."""
    filas = (("VERDE", "Menos de 5 %"), ("AMARILLO", "5 % a 9.99 %"), ("MORADO", "10 % a 19.99 %"), ("BLANCO", "20 % o más"))
    ANCHO, M, FILA = 480, 24, 52
    im = Image.new("RGB", (ANCHO * E, (72 + FILA * 4 + 14) * E), FONDO)
    d = ImageDraw.Draw(im)
    d.text((M * E, 34 * E), "CUÁNTO PAGA CADA COLOR", font=_letra(20, True), fill=BLANCO, anchor="lm")
    for i, ((nombre, rango), (_, c)) in enumerate(zip(filas, NIVELES[::-1])):
        y = 66 + FILA * i
        if c == FOSFO:
            _brillo(im, (M, y, ANCHO - M, y + 44), 8, 9)
        d.rounded_rectangle((M * E, y * E, (ANCHO - M) * E, (y + 44) * E), 9 * E, fill=CAJA, outline=c, width=E)
        d.rounded_rectangle((M * E, y * E, (M + 12) * E, (y + 44) * E), 6 * E, fill=c)
        d.text(((M + 28) * E, (y + 22) * E), nombre, font=_letra(17, True), fill=c, anchor="lm")
        d.text(((ANCHO - M - 16) * E, (y + 22) * E), rango, font=_letra(17, True), fill=BLANCO, anchor="rm")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


_AZUL = (84, 160, 255)
CANALES = {   # para qué es cada canal: título, frase, color y lo que hay que saber
    "general": ("GENERAL", "Para conversar", _AZUL, ((_AZUL, "Pregunten, opinen y cuenten cómo les fue"), (_AZUL, "Digan aquí si una cuota ya cambió"),
                                                    (_AZUL, "Las fijas salen en los otros canales"))),
    "fijas-top": ("FIJAS TOP", "Fútbol, UFC, box y básquet", FOSFO, ((FOSFO, "BLANCO: gana 20 % o más"), (NIVELES[1][1], "MORADO: gana de 10 % a 19.99 %"))),
    "futbol": ("FÚTBOL", "Todas las fijas buenas de fútbol", VERDE, ((VERDE, "VERDE: gana menos de 5 %"), (NIVELES[2][1], "AMARILLO: gana de 5 % a 9.99 %"),
                                                    (NIVELES[1][1], "MORADO: gana de 10 % a 19.99 %"), (FOSFO, "BLANCO: gana 20 % o más"))),
    "verificar": ("ANTES DE APOSTAR", "Verifiquen siempre", AMBAR, ((AMBAR, "Que las cuotas sigan igual que en el cartel"), (AMBAR, "Pongan todas las partes seguidas"),
                                                    (AMBAR, "En SUPER AUMENTO no pasen el tope"), (AMBAR, "PERSONA 1 y 2: cada uno en su cuenta"),
                                                    (AMBAR, "Si está en gris, ya no entren"))),
    "ufc-box": ("UFC Y BOX", "Las fijas de peleas", (255, 84, 89), (((255, 84, 89), "Muy pronto"),)),
    "basquet": ("BÁSQUET", "Las fijas de básquet", (255, 140, 40), (((255, 140, 40), "Muy pronto"),)),
}


def cartel(canal):
    """El cartel grande de un canal: título y una caja por cada cosa."""
    blanco, morado = ("BLANCO", "20 % o más", FOSFO), ("MORADO", "10 % a 19.99 %", NIVELES[1][1])
    amarillo, verde = ("AMARILLO", "5 % a 9.99 %", NIVELES[2][1]), ("VERDE", "Menos de 5 %", VERDE)
    colores = (verde, amarillo, morado, blanco)
    titulo, frase, c, cajas = {
        "fijas-top": ("FIJAS TOP", "Fútbol, UFC, box, básquet y tenis", FOSFO, (morado, blanco)),
        "futbol": ("FÚTBOL", "Todas las fijas buenas de fútbol", VERDE, colores),
        "general": ("CHAT", "Aquí pueden escribir y conversar", _AZUL, (("PREGUNTEN", "sus dudas", _AZUL), ("AVISEN", "si cambió una cuota", _AZUL), ("CUENTEN", "cómo les fue", _AZUL))),
        "ufc-box": ("UFC Y BOX", "Todas las fijas buenas de peleas", (255, 84, 89), colores),
        "basquet": ("BÁSQUET", "Todas las fijas buenas de básquet", (255, 140, 40), colores),
        "tenis": ("TENIS", "Todas las fijas buenas de tenis", (190, 230, 70), colores),
        "hockey": ("HOCKEY", "Todas las fijas buenas de hockey", (90, 200, 250), colores),
        "voley": ("VÓLEY", "Todas las fijas buenas de vóley", (255, 200, 60), colores),
    }[canal]
    ANCHO, M = 460, 22
    ALTO = 86 if len(cajas) < 3 else 66
    PASO = ALTO + 18
    im = Image.new("RGB", (ANCHO * E, (138 + PASO * len(cajas) + 6) * E), FONDO)
    if c == FOSFO:
        _brillo(im, (0, 0, ANCHO, 8), 10, 0)
    for k, x in enumerate(cajas):
        if x[2] == FOSFO:
            _brillo(im, (M, 138 + PASO * k, ANCHO - M, 138 + PASO * k + ALTO), 10, 14)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, ANCHO * E, 8 * E), fill=c)
    d.text((ANCHO / 2 * E, 58 * E), titulo, font=_letra(52, True), fill=c, anchor="mm")
    d.text((ANCHO / 2 * E, 104 * E), frase, font=_letra(21), fill=BLANCO, anchor="mm")
    for k, (nombre, rango, col) in enumerate(cajas):
        y = 138 + PASO * k
        d.rounded_rectangle((M * E, y * E, (ANCHO - M) * E, (y + ALTO) * E), 14 * E, fill=CAJA, outline=col, width=3 * E)
        d.rounded_rectangle((M * E, y * E, (M + 20) * E, (y + ALTO) * E), 10 * E, fill=col)
        d.text(((M + 38) * E, (y + ALTO / 2) * E), nombre, font=_letra(30 if ALTO > 70 else 27, True), fill=col, anchor="lm")
        texto, f = _ajustar(d, rango, 190, 27 if ALTO > 70 else 24)
        d.text(((ANCHO - M - 16) * E, (y + ALTO / 2) * E), texto, font=f, fill=BLANCO, anchor="rm")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def chico(png, ancho=340):
    """La misma imagen más pequeña."""
    im = Image.open(io.BytesIO(png))
    im = im.resize((ancho, im.height * ancho // im.width), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def bienvenida(canal):
    titulo, frase, c, lineas = CANALES[canal]
    ANCHO, M, FILA = 560, 28, 46
    im = Image.new("RGB", (ANCHO * E, (122 + FILA * len(lineas) + 16) * E), FONDO)
    if c == FOSFO:
        _brillo(im, (0, 0, ANCHO, 6), 9, 0)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, ANCHO * E, 6 * E), fill=c)
    d.text((M * E, 44 * E), titulo, font=_letra(32, True), fill=c, anchor="lm")
    d.text((M * E, 84 * E), frase, font=_letra(18), fill=BLANCO, anchor="lm")
    for i, (color_, texto) in enumerate(lineas):
        y = 114 + FILA * i
        if color_ == FOSFO:
            _brillo(im, (M, y + 10, M + 12, y + 30), 6, 4)
        d.rounded_rectangle((M * E, (y + 8) * E, (M + 12) * E, (y + 32) * E), 5 * E, fill=color_)
        d.text(((M + 28) * E, (y + 20) * E), texto, font=_letra(18, True), fill=BLANCO, anchor="lm")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()
