"""Avisa cuando sale una fija buena, por Discord (y por Telegram si se conecta). No apuesta ni toca plata: solo manda mensajes.
Discord: el enlace del webhook va en datos/discord.txt. Telegram: la clave del bot, en datos/telegram.txt.
Los dos son secretos: no van a git y nunca se muestran.
python servidor/avisos.py prueba     manda un mensaje de prueba a lo conectado
python servidor/avisos.py conectar   (Telegram) empareja tu chat o tu grupo con un código
python servidor/avisos.py lista      muestra lo conectado   |   quitar <número>"""
import json, re, secrets, sys, time, urllib.error, urllib.request

import buscador, horas, mensaje, usuarios

MINIMO, MINIMO_POTENCIADOR = 5.0, 3.0    # % para avisar
MEJORA = 2.0                             # se vuelve a avisar si sube esto
SEGUIDAS, CAIDA, CALENTAR = 2, 180, 120  # segundos: para confirmarla, para darla por caída, y al prender
PERDIENDO, PRONTO = 40, 60             # si ya daría pérdida clara, y si no se ve y el partido empieza en menos de media hora
QUITADA, SIN_VER = 120, 900              # si la casa quitó la apuesta, y si el partido dejó de verse
REPITE = 3 * 3600                        # si se cayó y vuelve antes de esto, se corrige su tarjeta sin avisar otra vez
MOVER = 3                                # carteles caídos que se mueven por vuelta, para no cansar a Discord
EMPEZO = "Ya empezó."
POR_VUELTA, POR_HORA = 3, 100            # sin límite en la práctica (Jeremy, 2026-12-10): solo frena si algo se malogra
RESUMEN = 7                              # hora del resumen de la madrugada
_arranque = time.time()
_vistas_de = {}                          # lo mismo, de cada canal privado
_vistas = {}                             # (partido, mercado) -> desde cuándo, para confirmarla


class ErrorAviso(Exception):
    pass


def _clave():
    try:
        t = (usuarios.DATOS / "telegram.txt").read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""
    return t if re.fullmatch(r"\d{6,}:[\w-]{30,}", t) else ""


PRIVADOS = {"atoche": ("1xbet",)}         # canal de una sola persona: las casas que NO quiere
EXPIRADAS = "fijas-expiradas"            # adonde pasan las que ya no van (pedido de Ronald: alguien pudo quedar a medias)
APARTE = {*PRIVADOS, EXPIRADAS}          # canales que no reciben fijas nuevas como los demás
CANALES = ("fijas-top", "futbol", "ufc-box", "basquet", "tenis", "hockey", "voley", EXPIRADAS, *PRIVADOS)
EN_PRUEBA = set()                        # casas y deportes nuevos: se leen, pero todavía no se avisan
CARTEL = 5                               # súbelo cuando cambie el dibujo o el texto: los carteles vivos se rehacen solos
TOP = 10.0                               # desde este % va también a fijas-top, de cualquier deporte
_URL = r"https://(?:\w+\.)?discord\.com/api/webhooks/\d+/[\w-]+"


def _webhooks():
    """{canal: enlace}. En datos/discord.txt: una línea por canal, "futbol = https://..." (un enlace solo es el de futbol)."""
    try:
        lineas = (usuarios.DATOS / "discord.txt").read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return {}
    d = {}
    for l in lineas:
        m = re.fullmatch(rf"\s*(?:#?\s*([\w-]+)\s*[=:]\s*)?({_URL})\s*", l)
        if m and (m.group(1) or "futbol") in CANALES:
            d.setdefault(m.group(1) or "futbol", m.group(2))
    return d


def _canales_de(s, w):
    """Dónde va una fija; suena solo en el primero."""
    w = [c for c in w if c not in APARTE]
    l = [c for c in ("fijas-top" if s["porcentaje"] >= TOP else "", s.get("deporte", "futbol")) if c in w]
    return l or list(w)[:1]


def _destinos(d):
    return (d["chats"] if _clave() else []) + [{"id": f"discord:{c}"} for c in CANALES if c in _webhooks() and c not in APARTE]


def _discord(metodo, texto, numero="", llamar=False, foto=None, color=0, descripcion="", canal="futbol"):
    cuerpo = {"content": ("@everyone " if llamar else "") + texto, "username": "Fijas",
              "allowed_mentions": {"parse": ["everyone"] if llamar else []}}
    url = _webhooks()[canal] + (f"/messages/{numero}" if numero else "?wait=true")
    tipo = "application/json"
    if metodo == "DELETE":
        datos = None
    elif foto:                             # la tarjeta va como imagen dentro del mensaje
        if numero:
            cuerpo["attachments"] = [{"id": 0, "filename": "fija.png"}]   # al corregir, quita la foto vieja
        cuerpo["embeds"] = [] if color is None else [{"color": color, "description": descripcion, "image": {"url": "attachment://fija.png"}}]
        raya = "fija" + secrets.token_hex(12)
        tipo = f"multipart/form-data; boundary={raya}"
        datos = (f'--{raya}\r\nContent-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n'
                 f'{json.dumps(cuerpo)}\r\n--{raya}\r\nContent-Disposition: form-data; name="files[0]"; filename="fija.png"\r\n'
                 f'Content-Type: image/png\r\n\r\n').encode() + foto + f"\r\n--{raya}--\r\n".encode()
    else:
        datos = json.dumps(cuerpo).encode()
    pedido = urllib.request.Request(url, datos, method=metodo, headers={
        "Content-Type": tipo, "User-Agent": "DiscordBot (surebets-local, 1.0)"})
    try:
        with urllib.request.urlopen(pedido, timeout=10) as r:
            return numero if metodo == "DELETE" else json.load(r)["id"]
    except urllib.error.HTTPError as e:
        raise ErrorAviso(f"Discord {e.code}") from None
    except (OSError, ValueError, KeyError) as e:
        raise ErrorAviso(f"Discord {type(e).__name__}") from None


def _casa(c):
    return {"1xbet": "1xBet", "apuestatotal": "Apuesta Total", "doradobet": "DoradoBet"}.get(c, c.capitalize())


def _firma(s):
    """Con qué casas y a qué cuotas se hace: si cambia, el cartel se pone al día."""
    return f"{CARTEL} " + " | ".join(" ".join(sorted({p["casa"], *(o["casa"] for o in p.get("otras", ()))})) + f" {p['cuota']:.2f}" for p in s["patas"])


def _lados(s):
    """Las partes de una fija que hay que vigilar. El empate de una pelea no: si cambia, la fija sigue."""
    l = [(p, p.get("lado") or [s["mercado"].removesuffix(" 2 cuentas"), i]) for i, p in enumerate(s["patas"]) if not p.get("empate")]
    return {"casas": [p["casa"] for p, _ in l], "cuotas": [p["cuota"] for p, _ in l], "lados": [x for _, x in l], "nombres": [p["resultado"] for p, _ in l],
            "dibujo": {"patas": [{k: p[k] for k in ("resultado", "casa", "cuota", "potenciador", "tope", "cuenta", "empate", "url") if p.get(k) is not None} for p in s["patas"]],
                       **({"empate": s["empate"]} if s.get("empate") else {})}}     # para volver a dibujarla cuando expire


def _como_era(e):
    """La fija de un aviso, para dibujarla otra vez. De los avisos viejos no se guardó si había supercuota."""
    nombres = e.get("nombres") or buscador.resultados(e["mercado"].removesuffix(" 2 cuentas"), e["local"], e["visita"])
    if not e.get("dibujo") and not len(nombres) == len(e["casas"]) == len(e.get("cuotas") or []):
        raise ValueError("no se guardaron sus partes")
    d = e.get("dibujo") or {"patas": [{"resultado": n, "casa": c, "cuota": q} for n, c, q in zip(nombres, e["casas"], e["cuotas"])]}
    return {**{k: e.get(k) for k in ("local", "visita", "hora", "fecha", "mercado", "porcentaje")}, "deporte": e.get("deporte", "futbol"), **d,
            "patas": [{"potenciador": False, "tope": None, **p} for p in d["patas"]]}


def _cuadro_expirado(e):
    """(texto, imagen) de una fija que ya no va."""
    import tarjeta
    motivo = (e.get("motivo") or "Ya no sale en las casas.").replace("Apuestatotal", "Apuesta Total").replace(" No la apuesten.", "")
    motivo = "Ya no sale en las casas." if motivo == "Ya no sale." else motivo
    sello = "YA EMPEZÓ" if motivo == EMPEZO else "YA NO VA"
    foto = tarjeta.expirada(_como_era(e), sello, "El partido ya empezó." if motivo == EMPEZO else motivo,
                            "" if motivo == EMPEZO else "Si ya pusieron una parte, revisen la otra.")
    por = "" if sello == "YA EMPEZÓ" else f" · {motivo.rstrip('.')}"
    return f"**{sello}** · {e['local']} vs {e['visita']}{por}"[:1900], foto


def _deporte(s):
    """De qué deporte es, para leerlo."""
    if s.get("deporte") == "ufc-box":
        return "Box" if any("/box" in str(p.get("url", "")) for p in s["patas"]) else "UFC"
    return {"basquet": "Básquet", "tenis": "Tenis", "hockey": "Hockey", "voley": "Vóley"}.get(s.get("deporte"), "Fútbol")


def _fija_a_discord(s, llamar, canal, numero=""):
    """Una fija = una línea (porcentaje y quiénes juegan) y su tarjeta. Si no se puede dibujar, va en letras."""
    titulo = f"**NUEVA FIJA** · {s['porcentaje']} % · {s['local']} vs {s['visita']}{mensaje.de_dos(s)} · {_deporte(s)}"
    try:
        import tarjeta
        foto, (r, g, b) = tarjeta.dibujar(s), tarjeta.color(s["porcentaje"])
    except Exception as e:
        print("tarjeta:", type(e).__name__, e, flush=True)
        return _discord("PATCH" if numero else "POST", f"{titulo}\n```text\n{mensaje.texto([s])[:1500]}\n```", llamar=llamar, canal=canal, **({"numero": numero} if numero else {}))
    return _discord("PATCH" if numero else "POST", titulo, llamar=llamar, foto=foto, color=r << 16 | g << 8 | b, canal=canal, **({"numero": numero} if numero else {}))


def _ruta(canal=""):
    return usuarios.DATOS / (f"avisos-{canal}.json" if canal else "avisos.json")


def _leer(canal=""):
    try:
        d = usuarios.leer(_ruta(canal), {})
    except ValueError:
        d = {}
    return {"chats": [], "enviadas": [], "horas": [], "resumen": "", **d}


def _pedir(metodo, espera=10, **datos):
    """Habla con Telegram. La clave va en la dirección, así que los errores nunca la muestran."""
    clave = _clave()
    if not clave:
        raise ErrorAviso("falta la clave del bot en datos/telegram.txt")
    pedido = urllib.request.Request(f"https://api.telegram.org/bot{clave}/{metodo}", json.dumps(datos).encode(),
                                    {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=espera) as r:
            return json.load(r)["result"]
    except urllib.error.HTTPError as e:
        try:
            d = json.load(e)
        except ValueError:
            d = {}
        nuevo = (d.get("parameters") or {}).get("migrate_to_chat_id")
        if nuevo and "chat_id" in datos:   # el grupo pasó a ser "supergrupo": cambió de número
            cambiar = _leer()
            for c in cambiar["chats"]:
                if c["id"] == datos["chat_id"]:
                    c["id"] = nuevo
            usuarios.escribir(_ruta(), cambiar)
            return _pedir(metodo, espera, **{**datos, "chat_id": nuevo})
        raise ErrorAviso(f"{e.code} {d.get('description', '')}") from None
    except (OSError, ValueError) as e:
        raise ErrorAviso(type(e).__name__) from None


def _botones(s):
    """Un botón por casa, que abre el partido."""
    urls = {p["casa"]: p["url"] for p in s["patas"] if str(p.get("url", "")).startswith("https://")}
    return {"inline_keyboard": [[{"text": f"Abrir {c.capitalize()}", "url": u} for c, u in urls.items()]]} if urls else None


def _mandar(chats, texto, botones=None, responder=None, llamar=False, fija=None, solo=None):
    """Devuelve {chat: número de mensaje}. `solo`: únicamente donde se mandó ese aviso."""
    ids, w = {}, _webhooks()
    viejo = lambda x: {("discord:futbol" if k == "discord" else k): v for k, v in (x or {}).items()}
    solo, responder = viejo(solo) if solo else None, viejo(responder)
    tocan = [f"discord:{c}" for c in (_canales_de(fija, w) if fija else [c for c in w if c not in APARTE][:1])]
    if len(chats) == 1:                    # un canal privado recibe todo lo suyo
        tocan = [chats[0]["id"]]
    for c in chats:
        if solo is not None and str(c["id"]) not in solo:
            continue
        if str(c["id"]).startswith("discord:"):
            if solo is None and c["id"] not in tocan:
                continue
            canal, suena = c["id"].split(":")[1], llamar and c["id"] == tocan[0]
            try:
                ids[c["id"]] = (_fija_a_discord(fija, suena, canal) if fija
                                else _discord("POST", texto[:1900], llamar=suena, canal=canal))
            except ErrorAviso as e:
                print("avisos:", e, flush=True)
            continue
        datos = {"chat_id": c["id"], "text": texto[:4000], "link_preview_options": {"is_disabled": True}}
        if botones:
            datos["reply_markup"] = botones
        if responder and responder.get(str(c["id"])):
            datos["reply_parameters"] = {"message_id": responder[str(c["id"])], "allow_sending_without_reply": True}
        try:
            ids[str(c["id"])] = _pedir("sendMessage", **datos)["message_id"]
        except ErrorAviso as e:
            print("avisos:", e, flush=True)
    return ids


def _en_discord(e):
    return any(k.startswith("discord") for k in e["ids"])


def _borrar(e):
    """Quita de Discord los carteles de ese aviso. El que no se pudo borrar queda anotado para la próxima vuelta."""
    for k, numero in list(e["ids"].items()):
        canal = k.partition(":")[2] or "futbol"
        if not k.startswith("discord") or canal not in _webhooks():
            continue
        try:
            _discord("DELETE", "", numero, canal=canal)
        except ErrorAviso as x:
            if str(x) != "Discord 404":    # 404: ya no estaba
                print("avisos:", x, flush=True)
                continue
        del e["ids"][k]


def _mover(e):
    """Pasa un aviso caído al canal de expiradas y recién ahí borra sus carteles. Si no se pudo mandar, no borra nada."""
    if not e.get("movida"):
        try:
            nombres = e.get("nombres") or buscador.resultados(e["mercado"].removesuffix(" 2 cuentas"), e["local"], e["visita"])
        except (ValueError, KeyError, IndexError):
            nombres = []
        if len(nombres) == len(e["casas"]):
            partes = "\n".join(f"• {n} · {_casa(c)} · {q:.2f}" for n, c, q in zip(nombres, e["casas"], e.get("cuotas") or [])) or _apuesta(e)
        else:
            partes = _apuesta(e) + "\nCasas: " + ", ".join(_casa(c) for c in dict.fromkeys(e["casas"]))
        motivo = e.get("motivo") or "Ya no sale."
        medias = "" if motivo == EMPEZO else "\nSi ya pusieron una parte, revisen la otra."
        dia = "/".join(reversed(e["fecha"].split("-"))) if e["fecha"] else ""
        try:
            try:
                titulo, foto = _cuadro_expirado(e)
            except Exception as x:         # si no se puede dibujar, va en letras
                print("tarjeta:", type(x).__name__, x, flush=True)
                foto = None
            e["movida"] = _discord("POST", titulo, foto=foto, color=0x5B6478, canal=EXPIRADAS) if foto else _discord("POST", f"**EXPIRÓ** · {e['local']} vs {e['visita']} · {dia} {e['hora']}\n{partes}\n**{motivo}**{medias}"[:1900],
                                   canal=EXPIRADAS)
        except ErrorAviso as x:
            print("avisos:", x, flush=True)
            return
    _borrar(e)


def _corregir(e, titulo, fija=None):
    """Cambia el mensaje que ya está en Discord. No suena ni agrega otro. Dice si se pudo."""
    bien = True
    for k, numero in e["ids"].items():
        canal = k.partition(":")[2] or "futbol"
        if not k.startswith("discord") or canal not in _webhooks():
            continue
        try:
            if fija:
                _fija_a_discord(fija, False, canal, numero)
            else:
                _discord("PATCH", titulo, numero, canal=canal)
        except ErrorAviso as x:
            print("avisos:", x, flush=True)
            bien = False
    return bien


def buena(s):
    return s["porcentaje"] >= (MINIMO_POTENCIADOR if any(p["potenciador"] for p in s["patas"]) else MINIMO)


def _misma(a, b):
    return a["mercado"] == b["mercado"] and buscador.mismo_partido(a, b)


def _tipo(s):
    return buscador.tipo(s)


def _apuesta(e):
    """Qué apuesta es, en palabras, para no confundirla con otra del mismo partido."""
    try:
        return "Apuesta: " + (e.get("nombres") or buscador.resultados(e["mercado"].removesuffix(" 2 cuentas"), e["local"], e["visita"]))[0]
    except (ValueError, KeyError, IndexError):
        return "Apuesta: " + e["mercado"]


def _ficha(s, ahora, ids):
    return {"firma": _firma(s), "deporte": s.get("deporte", "futbol"), **{k: s[k] for k in ("local", "visita", "hora", "fecha", "mercado", "porcentaje")},
            "cuando": ahora, "viva": ahora, "caida": False, "ids": ids, **_lados(s)}


def _sigue(e, surebets, ahora, avisos):
    """("viva"|"cambio"|"quitada"|"nose"|"empezo", explicación), mirando las cuotas de ahora en cada casa."""
    if e["hora"] and e["fecha"] and buscador._falta([e], ahora) <= 0:
        return "empezo", ""
    if any(_misma(e, s) and s["porcentaje"] > 0 for s in surebets):
        return "viva", ""
    if any(avisos.get(c) for c in e["casas"]):
        return "nose", ""                  # la casa está dando error
    nuevas, viejas = _cuotas_de(e, ahora), e.get("cuotas") or []
    mezcla = [n or v for n, v in zip(nuevas, viejas)]     # lo que no se ve, con la cuota que tenía
    cambios = ", ".join(f"{_casa(c)} bajó de {v:.2f} a {m:.2f}" for c, v, m in zip(e["casas"], viejas, mezcla) if m < v)
    if "" in nuevas:                       # falta ver una casa, pero si la otra ya bajó tanto que se pierde, no hay que esperar
        return ("cambio", cambios + ". No la apuesten.") if cambios and sum(1 / x for x in mezcla) >= 1 else ("nose", "")
    quitadas = [_casa(c) for c in dict.fromkeys(c for c, n in zip(e["casas"], nuevas) if n is None)]
    if quitadas:
        return "quitada", " y ".join(quitadas) + " quitó esa apuesta."
    if sum(1 / x for x in nuevas) < 1:
        return "viva", ""
    return "cambio", (cambios or "Cambió la cuota") + ". No la apuesten."


def _cuotas_de(e, ahora):
    """La cuota de ahora de cada parte de un aviso: el número; None si la casa quitó esa apuesta; "" si no se está viendo (no se sabe)."""
    salida, vistas = [], {}
    for n, casa in enumerate(e["casas"]):
        clave, i = e["lados"][n] if e.get("lados") else (e["mercado"].removesuffix(" 2 cuentas"), n)
        if clave not in vistas:
            vistas[clave] = buscador.mirar({**e, "mercado": clave}, ahora)
        v = vistas[clave]
        salida.append("" if casa not in v else None if v[casa] is None else v[casa][i])
    return salida


def _pierde(e, ahora):
    """¿Con las cuotas de ahora ya se perdería 2 % o más? Entonces se quita rápido."""
    mezcla = [n or v for n, v in zip(_cuotas_de(e, ahora), e.get("cuotas") or [])]
    return bool(mezcla) and sum(1 / x for x in mezcla) >= 1.02


def revisar(surebets, ahora=None, avisos=None, canal=""):
    """Se llama cada pocos segundos con las fijas de ahora. Con `canal`, solo para ese canal privado."""
    ahora = ahora or time.time()
    d = _leer(canal)
    chats = [{"id": f"discord:{canal}"}] if canal else _destinos(d)
    if not chats:
        return
    vistas = _vistas_de.setdefault(canal, {}) if canal else _vistas
    if ahora - _arranque < CALENTAR:       # recién prendido: todavía no leyó todo
        return
    avisos = buscador.avisos() if avisos is None else avisos
    antes = json.dumps(d, sort_keys=True)
    quedan = [e for e in d["enviadas"] if ahora - e["cuando"] < 5 * 86400][-300:]
    for e in d["enviadas"]:                # las muy viejas se olvidan recién cuando su cartel ya se borró
        if not any(e is x for x in quedan) and _en_discord(e) and not canal and EXPIRADAS in _webhooks():
            e["caida"] = True
            quedan.insert(0, e)
    d["enviadas"] = quedan
    d["horas"] = [h for h in d["horas"] if ahora - h < 3600]

    # 1) las que ya avisé: ¿siguen vivas?
    puestas = 0
    for e in d["enviadas"]:
        if e["caida"]:
            continue
        como, detalle = _sigue(e, surebets, ahora, avisos)
        if como == "empezo":
            e["caida"], e["motivo"] = True, EMPEZO
        elif como == "viva":
            if ahora - e["viva"] >= 60:    # no hace falta escribir en el disco a cada rato
                e["viva"] = ahora
            e.pop("mal", None)
            e.pop("nose", None)
            suya = next((s for s in surebets if _misma(e, s) and buena(s)), None)
            if (suya and any(k.startswith("discord") for k in e["ids"]) and puestas < 1 and ahora - e.get("puesta", 0) >= 600
                    and (e.get("dije") or e.get("firma") != _firma(suya))):
                e.pop("dije", None)        # cambió con qué casas se puede, o estaba "sin confirmar": se pone al día sin sonar
                e.update(puesta=ahora, firma=_firma(suya), **_lados(suya))
                if not _corregir(e, "SIGUE VIVA", suya):
                    e.update(puesta=ahora - 540, firma="")     # Discord no quiso: se prueba otra vez en un minuto
                puestas += 1
            if (not suya and e.get("dibujo") and _en_discord(e) and puestas < 1 and ahora - e.get("puesta", 0) >= 600
                    and not str(e.get("firma")).startswith(f"{CARTEL} ")):     # cambió el diseño y ahora no sale en la lista: se rehace como era
                e.update(puesta=ahora, firma=f"{CARTEL} ")
                _corregir(e, "", _como_era(e))
                puestas += 1
            suyo = f"discord:{e.get('deporte', 'futbol')}"
            s = suya
            if s and e["ids"] and suyo not in e["ids"] and any(c["id"] == suyo for c in chats) and not canal:
                e["ids"].update(_mandar(chats, "FIJA NUEVA - ", _botones(s), fija=s, solo={suyo: 0}))   # su canal se conectó después
        elif como == "nose":               # no se ve el partido: no se inventa, solo se pide revisar (una vez)
            e.pop("mal", None)
            e.setdefault("nose", ahora)
            cerca = e["hora"] and e["fecha"] and buscador._falta([e], ahora) < 30
            if ahora - e["nose"] >= (PRONTO if cerca else SIN_VER) and not e.get("dije") and e["ids"]:
                e["dije"] = True
                _corregir(e, "SIN CONFIRMAR: revisen la cuota")     # sin mensaje nuevo
        else:                              # cambió de verdad: se espera a verlo varios minutos seguidos
            e.pop("nose", None)
            e.setdefault("mal", ahora)
            if ahora - e["mal"] >= (PERDIENDO if como == "cambio" and _pierde(e, ahora) else CAIDA if como == "cambio" else QUITADA):
                e["caida"] = e["cayo"] = True
                e["motivo"] = detalle
                e.pop("mal", None)
                if canal or EXPIRADAS not in _webhooks():
                    _corregir(e, f"**YA NO VA** · {e['local']} vs {e['visita']}\n{detalle}")    # sin ese canal, el cartel se queda y lo dice
                tele = {k: v for k, v in e["ids"].items() if not k.startswith("discord")}    # en Discord solo se borra el cartel
                if tele and not e.get("volvio"):
                    _mandar(chats, f"YA NO VA\n{e['local']} vs {e['visita']}\n{_apuesta(e)}\n{detalle}", responder=tele, solo=tele)

    # 2) las nuevas, vistas al menos dos veces
    buenas = [s for s in surebets if buena(s)]
    actuales = {}
    for s in buenas:
        k = (s["local"], s["visita"], s["mercado"])
        actuales[k] = vistas.get(k, ahora)
    vistas.clear()
    vistas.update(actuales)
    listas = [s for s in buenas if ahora - vistas[(s["local"], s["visita"], s["mercado"])] >= SEGUIDAS]

    def ya(s):
        """Ya avisé esa, u otra casi igual del mismo partido, y no mejoró bastante."""
        return any(not e["caida"] and _tipo(e) == _tipo(s) and buscador.mismo_partido(e, s)
                   and s["porcentaje"] < e["porcentaje"] + MEJORA for e in d["enviadas"])

    def vuelve(s):
        """La que se cayó hace poco y volvió sin mejorar: no se avisa de nuevo."""
        mismas = [e for e in d["enviadas"] if ahora - e["cuando"] < REPITE and e["mercado"] == s["mercado"]
                  and buscador.mismo_partido(e, s)]
        if not any(e.get("cayo") for e in mismas) or s["porcentaje"] >= max(e["porcentaje"] for e in mismas) + MEJORA:
            return False
        e = mismas[-1]
        if e["caida"]:
            movida = e.get("movida")
            if _en_discord(e):             # sigue puesto: se corrige el mismo
                _corregir(e, "VOLVIÓ", s)
            else:                          # cartel nuevo, sin sonar
                e["ids"].update(_mandar([c for c in chats if str(c["id"]).startswith("discord:")], "VOLVIÓ - ", fija=s))
            if e["ids"]:
                e.pop("movida", None)
                if movida and EXPIRADAS in _webhooks():
                    try:
                        _discord("DELETE", "", movida, canal=EXPIRADAS)    # ya no está expirada
                    except ErrorAviso as x:
                        print("avisos:", x, flush=True)
                e.update(caida=False, volvio=True, viva=ahora, firma=_firma(s), **_lados(s))
                e.pop("dije", None)
        return True

    nuevas = sorted(mensaje.elegir([s for s in listas if not ya(s) and not vuelve(s)], ahora=ahora), key=lambda s: -s["porcentaje"])
    primera = not d["enviadas"]            # la primera vez solo suena una vez, y las demás se dan por vistas
    for n, s in enumerate(nuevas if primera else nuevas[:POR_VUELTA]):
        if len(d["horas"]) >= POR_HORA and s["porcentaje"] < TOP:     # las moradas y blancas siempre salen
            break
        ids = _mandar(chats, f"FIJA NUEVA - {s['porcentaje']} %\n\n" + mensaje.texto([s]), _botones(s),
                      llamar=not (primera and n), fija=s)
        if ids:
            for e in d["enviadas"]:        # reemplaza a la anterior, sin decir que se cayó
                if not e["caida"] and _tipo(e) == _tipo(s) and buscador.mismo_partido(e, s):
                    e["caida"], e["motivo"] = True, "Salió una mejor del mismo partido."
            d["enviadas"].append(_ficha(s, ahora, ids))
            d["horas"].append(ahora)
    if primera and d["enviadas"]:
        d["enviadas"] += [_ficha(s, ahora, {}) for s in listas if not any(_misma(e, s) for e in d["enviadas"])]

    # en los canales se quedan solo los carteles vivos; los demás pasan a expiradas
    if not canal and EXPIRADAS in _webhooks():
        for e in [e for e in d["enviadas"] if e["caida"] and _en_discord(e)][:MOVER]:
            _mover(e)

    # 3) resumen de la mañana (en Discord no: los carteles vivos ya están ahí)
    chats = [c for c in chats if not str(c["id"]).startswith("discord:")]
    t = time.localtime(ahora)
    hoy = time.strftime("%Y-%m-%d", t)
    if chats and not primera and RESUMEN <= t.tm_hour < RESUMEN + 2 and d["resumen"] != hoy:
        cero = ahora - t.tm_hour * 3600 - t.tm_min * 60 - t.tm_sec
        noche = sum(1 for e in d["enviadas"] if e["cuando"] >= cero)
        vivas = mensaje.elegir(buenas, ahora=ahora)
        if _mandar(chats, f"BUENOS DIAS\nEn la madrugada avisé {noche}.\n"
                   + ("Las mejores de ahora:" if vivas else "Ahora no hay fijas buenas.")):
            d["resumen"] = hoy
            for s in vivas:
                _mandar(chats, "SIGUE VIVA - \n\n" + mensaje.texto([s]), _botones(s), fija=s)

    if json.dumps(d, sort_keys=True) != antes:
        guardado = _leer(canal)            # por si se conectó otro chat mientras tanto
        usuarios.escribir(_ruta(canal), {**d, "chats": guardado["chats"]})


def para_avisar(fuera=()):
    """Las fijas de ahora, sin esas casas y sin lo que está en prueba."""
    casas = [c for c in buscador.CASAS if c not in fuera and c not in EN_PRUEBA]
    return [s for s in buscador.buscar(casas=casas) if s["porcentaje"] > 0 and s.get("deporte") not in EN_PRUEBA]


def revisar_privados():
    """Los canales privados: se busca solo entre las casas que esa persona sí usa."""
    for canal, fuera in PRIVADOS.items():
        if canal in _webhooks():
            try:
                revisar(para_avisar(fuera), canal=canal)
            except Exception as e:         # si falla, los demás canales siguen
                print("avisos", canal, type(e).__name__, e, flush=True)


def picos():
    """Avisa de las horas en que suelen salir más fijas, si ya se aprendió lo suficiente."""
    chats = _destinos(_leer())
    toca = horas.aviso() if chats else None
    if toca:
        _mandar(chats, toca[0], llamar=toca[1])


def conectar():
    try:
        bot = _pedir("getMe")
    except ErrorAviso as e:
        sys.exit(f"No pude entrar al bot: {e}")
    codigo = f"{secrets.randbelow(10 ** 6):06d}"
    print(f"\nBot listo: @{bot['username']}\n\nEn Telegram, en el chat del bot (o en el grupo donde lo agregaste), escribe:\n\n"
          f"    /conectar {codigo}\n\nEspero 15 minutos. No cierres esta ventana.\n", flush=True)
    fin, sigue, hecho = time.time() + 900, 0, False
    while time.time() < fin:
        try:
            novedades = _pedir("getUpdates", espera=35, offset=sigue, timeout=25, allowed_updates=["message"])
        except ErrorAviso as e:
            print("reintentando:", e, flush=True)
            time.sleep(3)
            continue
        for u in novedades:
            sigue = u["update_id"] + 1
            m = u.get("message") or {}
            x = re.match(r"/conectar(?:@\w+)?\s+(\d{6})\s*$", m.get("text") or "")
            if not x or x.group(1) != codigo:
                continue                   # sin el código nadie se puede colar
            c = m["chat"]
            nombre = c.get("title") or c.get("first_name") or "chat"
            d = _leer()
            if c["id"] not in [y["id"] for y in d["chats"]]:
                d["chats"].append({"id": c["id"], "nombre": nombre})
                usuarios.escribir(_ruta(), d)
            _mandar([{"id": c["id"]}], "Conectado. Aquí avisaré las fijas.")
            print(f"Conectado: {nombre}", flush=True)
            hecho = True
        if hecho and not novedades:
            break
    print("Listo." if hecho else "No llegó el código. Vuelve a abrirlo e inténtalo otra vez.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    orden = sys.argv[1] if len(sys.argv) > 1 else "lista"
    d = _leer()
    if orden == "conectar":
        conectar()
    elif orden == "preparar":              # deja el archivo con una línea por canal, sin perder lo que ya había
        w = _webhooks()
        (usuarios.DATOS / "discord.txt").write_text("".join(f"{c} = {w.get(c, '')}\n" for c in CANALES), encoding="utf-8")
    elif orden == "prueba":
        for canal in _webhooks():
            try:
                n = _discord("POST", f"Conectado: este es el canal **{canal}**.", canal=canal)
                _discord("DELETE", "", n, canal=canal)     # solo era para probar
                print("conectado:", canal)
            except ErrorAviso as e:
                print("falló", canal, e)
        for x in d["chats"] if _clave() else []:
            _mandar([x], "Conectado: aquí avisaré las fijas.")
    elif orden == "leyenda":
        import tarjeta
        canal = next(iter(sorted(_webhooks(), key=CANALES.index)))
        print("enviada:", bool(_discord("POST", "**LEYENDA DE COLORES**", foto=tarjeta.leyenda(), color=0x22E07A, canal=canal)))
    elif orden == "bienvenida":            # explica para qué es cada canal conectado
        import tarjeta
        for canal in sys.argv[2:3] or [c for c in _webhooks() if c not in APARTE]:
            _discord("POST", "", foto=tarjeta.cartel(canal), color=None, canal=canal)    # suelta: el recuadro la achica
            _discord("POST", "", foto=tarjeta.chico(tarjeta.bienvenida("verificar")), color=None, canal=canal)
            print("enviada:", canal)
    elif orden == "quitar" and len(sys.argv) > 2:
        d["chats"].pop(int(sys.argv[2]) - 1)
        usuarios.escribir(_ruta(), d)
    print("Discord:", ", ".join(_webhooks()) or "falta el enlace", "· Telegram:", "puesto" if _clave() else "no se usa")
    for n, c in enumerate(_leer()["chats"], 1):
        print(f"{n}. {c['nombre']}")
