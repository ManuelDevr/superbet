"""Lectores adicionales:
1. Olimpo.bet (Kambi nexuspe — 7.ª casa independiente en Perú: fútbol, UFC/box, básquet, tenis, eSports).
2. Tenis ("deporte": "tenis") y eSports ("deporte": "esports") en Betano, Betsson, DoradoBet, Stake y Olimpo.bet.

Usa solo biblioteca estándar de Python (reutiliza _pool, _betsson, _stake_gql y _altenar_get de lector_api).
Solo guarda en buscador cuando la casa/deporte está habilitada en buscador.CASAS / buscador.DEPORTES.
"""
from concurrent.futures import ThreadPoolExecutor
import re, time

import buscador, lector_api as la

_KAMBI_HOST = "us1.offering-api.kambicdn.com"
_KAMBI_BASE = "/offering/v2018/nexuspe"
_KAMBI_QS = "lang=es_PE&market=PE&client_id=200&channel_id=1"

_HORIZONTE_TENIS = 4 * 86400
_HORIZONTE_ESPORTS = 5 * 86400
_BASURA_TENIS = ("dobles", "doubles", "simulat", "virtual", "srl", "special", "especial")
_BASURA_ESPORTS = ("virtual", "simulat", "special", "especial")


def _kambi_get(ruta):
    sep = "&" if "?" in ruta else "?"
    return la._pool.json(_KAMBI_HOST, f"{_KAMBI_BASE}{ruta}{sep}{_KAMBI_QS}", headers={"User-Agent": "lector-cuotas/1.0"})


def _kambi_cuota(o):
    v = o.get("odds")
    return round(v / 1000.0, 3) if isinstance(v, (int, float)) and v > 1000 else 0.0


def _kambi_linea(o):
    v = o.get("line")
    return v / 1000.0 if isinstance(v, (int, float)) else None


def _kambi_abierto(bo):
    return not bo.get("suspended") and not bo.get("closed")


def _kambi_url(eid):
    return f"https://www.olimpo.bet/deportes#event/{eid}"


# ---------------- 1. OLIMPO.BET (KAMBI nexuspe) ----------------

def _kambi_cat_futbol(en_lbl, home_n, away_n):
    t = la._norm_txt(en_lbl)
    if any(w in t for w in ("player", "minute", "0:00", "interval", "exact", "range", "odd/even", "to win", "most ", "saves", "kick", "own goal")):
        return None, None
    if t.startswith("total cards -") and "half" not in t:      # "Total Cards - Equipo": las de un solo equipo
        quien = t.split("-", 1)[1].strip()
        return ("tarjetas", "local") if quien == home_n else ("tarjetas", "visita") if quien == away_n else (None, None)
    if not t.startswith("total "):
        return None, None
    es_1t = "1st half" in t
    es_2t = "2nd half" in t
    if "goal" in t:
        base = "goles1t" if es_1t else ("goles2t" if es_2t else "goles")
    elif "corner" in t:
        base = "corners1t" if es_1t else ("corners2t" if es_2t else "corners")
    elif "card" in t and "red" not in t:
        base = "tarjetas1t" if es_1t else ("tarjetas2t" if es_2t else "tarjetas")
    elif "shots on target" in t:
        base = "arco"
    elif "total shots" in t or "shots by" in t:
        base = "remates"
    elif "foul" in t:
        base = "faltas"
    elif "offside" in t:
        base = "offsides"
    elif "throw" in t:
        base = "banda"
    else:
        return None, None
    if es_1t and base not in ("goles1t", "corners1t", "tarjetas1t"):
        return None, None
    if es_2t and base not in ("goles2t", "corners2t", "tarjetas2t"):
        return None, None
    if " by " in t:
        if home_n and home_n in t:
            return base, "local"
        if away_n and away_n in t:
            return base, "visita"
        return None, None
    return base, "total"


def parsear_olimpo_futbol(ev, bet_offers, ahora=None):
    ahora = ahora or time.time()
    if ev.get("state") == "STARTED":
        return None
    ts = la._ts_iso(ev.get("start"))
    if not ts or ts <= ahora + 60 or ts > ahora + 10 * 86400:
        return None
    local = (ev.get("homeName") or "").strip()
    visita = (ev.get("awayName") or "").strip()
    if not local or not visita:
        return None
    home_n, away_n = la._norm_txt(local), la._norm_txt(visita)

    mercados = {}
    pares = {}
    hnds = {}
    for bo in bet_offers or []:
        if not _kambi_abierto(bo):
            continue
        crit = bo.get("criterion") or {}
        en = str(crit.get("englishLabel") or crit.get("label") or "")
        en_l = en.lower()
        outs = [o for o in (bo.get("outcomes") or []) if o.get("status") == "OPEN" and _kambi_cuota(o) > 1.0]
        if not outs:
            continue

        if en_l == "full time" and "1x2" not in mercados:
            por = {o.get("type"): _kambi_cuota(o) for o in outs}
            if all(k in por for k in ("OT_ONE", "OT_CROSS", "OT_TWO")):
                mercados["1x2"] = {"cuotas": [por["OT_ONE"], por["OT_CROSS"], por["OT_TWO"]]}
            continue
        if en_l == "both teams to score" and "ambos" not in mercados:
            por = {o.get("type"): _kambi_cuota(o) for o in outs}
            if "OT_YES" in por and "OT_NO" in por:
                mercados["ambos"] = {"cuotas": [por["OT_YES"], por["OT_NO"]]}
            continue
        if en_l == "draw no bet" and "dnb" not in mercados:
            por = {o.get("type"): _kambi_cuota(o) for o in outs}
            if "OT_ONE" in por and "OT_TWO" in por:
                mercados["dnb"] = {"cuotas": [por["OT_ONE"], por["OT_TWO"]]}
            continue
        if en_l == "asian handicap" and len(outs) == 2:
            l0, l1 = _kambi_linea(outs[0]), _kambi_linea(outs[1])
            if l0 is not None and l1 is not None:
                hnds.setdefault("goles", []).append(("local", l0, _kambi_cuota(outs[0])))
                hnds.setdefault("goles", []).append(("visita", l1, _kambi_cuota(outs[1])))
            continue

        base, quien = _kambi_cat_futbol(en, home_n, away_n)
        if not base or not quien:
            continue
        for o in outs:
            lin = la._linea_media(_kambi_linea(o))
            if not lin:
                continue
            ot = o.get("type")
            if ot == "OT_OVER":
                pares.setdefault(f"{base} {quien}", []).append(("mas", lin, _kambi_cuota(o)))
            elif ot == "OT_UNDER":
                pares.setdefault(f"{base} {quien}", []).append(("menos", lin, _kambi_cuota(o)))

    for cat, ps in pares.items():
        la._poner_mas_menos(mercados, cat, ps)
    for cosa, hs in hnds.items():
        la._poner_handicaps(mercados, cosa, hs)
    if not mercados:
        return None
    fecha, hora = la._fecha_hora(ts)
    return {"local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": _kambi_url(ev["id"]), "mercados": mercados}


def parsear_olimpo_ufc_box(ev, bet_offers, ahora=None):
    ahora = ahora or time.time()
    if ev.get("state") == "STARTED":
        return None
    ts = la._ts_iso(ev.get("start"))
    if not ts or ts <= ahora + 60 or ts > ahora + la._HORIZONTE_PELEA:
        return None
    local = la._limpiar_peleador(ev.get("homeName"))
    visita = la._limpiar_peleador(ev.get("awayName"))
    if not local or not visita:
        nm = ev.get("name") or ""
        for sep in (" vs ", " - "):
            if sep in nm:
                a, b = nm.split(sep, 1)
                local, visita = la._limpiar_peleador(a), la._limpiar_peleador(b)
                break
    if not local or not visita:
        return None

    mercados = {}
    asaltos = []
    for bo in bet_offers or []:
        if not _kambi_abierto(bo):
            continue
        crit = bo.get("criterion") or {}
        en_l = str(crit.get("englishLabel") or crit.get("label") or "").lower()
        outs = [o for o in (bo.get("outcomes") or []) if o.get("status") == "OPEN" and _kambi_cuota(o) > 1.0]
        if not outs:
            continue
        por = {o.get("type"): _kambi_cuota(o) for o in outs}
        if en_l in ("bout odds", "draw no bet - bout odds", "match odds", "fight odds", "winner", "to win") and len(outs) == 2 and "pelea" not in mercados:
            if "OT_ONE" in por and "OT_TWO" in por:
                mercados["pelea"] = {"cuotas": [por["OT_ONE"], por["OT_TWO"]]}
        elif en_l in ("bout odds", "match odds", "full time", "fight odds", "bout betting") and len(outs) == 3 and "1x2" not in mercados:
            if all(k in por for k in ("OT_ONE", "OT_CROSS", "OT_TWO")):
                mercados["1x2"] = {"cuotas": [por["OT_ONE"], por["OT_CROSS"], por["OT_TWO"]]}
        elif "total rounds" in en_l:
            for o in outs:
                lin = la._linea_media(_kambi_linea(o))
                if not lin:
                    continue
                if o.get("type") == "OT_OVER":
                    asaltos.append(("mas", lin, _kambi_cuota(o)))
                elif o.get("type") == "OT_UNDER":
                    asaltos.append(("menos", lin, _kambi_cuota(o)))
    la._poner_mas_menos(mercados, "asaltos total", asaltos)
    if not mercados:
        return None
    fecha, hora = la._fecha_hora(ts)
    return {"deporte": "ufc-box", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": _kambi_url(ev["id"]), "mercados": mercados}


def parsear_olimpo_basquet(ev, bet_offers, ahora=None):
    ahora = ahora or time.time()
    if ev.get("state") == "STARTED":
        return None
    ts = la._ts_iso(ev.get("start"))
    if not ts or ts <= ahora + 60 or ts > ahora + la._HORIZONTE_BASQUET:
        return None
    local = (ev.get("homeName") or "").strip()
    visita = (ev.get("awayName") or "").strip()
    if not local or not visita:
        return None
    home_n, away_n = la._norm_txt(local), la._norm_txt(visita)

    mercados = {}
    tot_p, loc_p, vis_p, hnd_p, p1m, p1c = [], [], [], [], [], []
    for bo in bet_offers or []:
        if not _kambi_abierto(bo):
            continue
        crit = bo.get("criterion") or {}
        en_l = la._norm_txt(crit.get("englishLabel") or crit.get("label") or "")
        outs = [o for o in (bo.get("outcomes") or []) if o.get("status") == "OPEN" and _kambi_cuota(o) > 1.0]
        if not outs or "player" in en_l or "odd/even" in en_l:
            continue
        por = {o.get("type"): _kambi_cuota(o) for o in outs}
        if ("including overtime" in en_l or en_l == "match odds") and "moneyline" in en_l or (en_l == "including overtime" and len(outs) == 2):
            if "OT_ONE" in por and "OT_TWO" in por and "ganador" not in mercados:
                mercados["ganador"] = {"cuotas": [por["OT_ONE"], por["OT_TWO"]]}
            continue
        if en_l in ("regular time", "full time") and len(outs) == 3 and "1x2" not in mercados:
            if all(k in por for k in ("OT_ONE", "OT_CROSS", "OT_TWO")):
                mercados["1x2"] = {"cuotas": [por["OT_ONE"], por["OT_CROSS"], por["OT_TWO"]]}
            continue
        if "handicap" in en_l and "including overtime" in en_l and "half" not in en_l and "quarter" not in en_l and len(outs) == 2:
            l0, l1 = _kambi_linea(outs[0]), _kambi_linea(outs[1])
            if l0 is not None and l1 is not None:
                hnd_p.append(("local", l0, _kambi_cuota(outs[0])))
                hnd_p.append(("visita", l1, _kambi_cuota(outs[1])))
            continue
        if "total points" in en_l:
            if "half time" in en_l or "1st half" in en_l:
                dest = p1m
            elif "quarter 1" in en_l or "1st quarter" in en_l:
                dest = p1c
            elif " by " in en_l:
                dest = loc_p if (home_n and home_n in en_l) else (vis_p if (away_n and away_n in en_l) else None)
            elif "quarter" not in en_l and "half" not in en_l:
                dest = tot_p
            else:
                dest = None
            if dest is not None:
                for o in outs:
                    lin = la._linea_media_pts(_kambi_linea(o))
                    if lin:
                        if o.get("type") == "OT_OVER":
                            dest.append(("mas", lin, _kambi_cuota(o)))
                        elif o.get("type") == "OT_UNDER":
                            dest.append(("menos", lin, _kambi_cuota(o)))

    la._poner_mas_menos(mercados, "puntos total", tot_p)
    la._poner_mas_menos(mercados, "puntos local", loc_p)
    la._poner_mas_menos(mercados, "puntos visita", vis_p)
    la._poner_mas_menos(mercados, "puntos1m total", p1m)
    la._poner_mas_menos(mercados, "puntos1c total", p1c)
    la._poner_handicaps(mercados, "puntos", hnd_p)
    if not mercados:
        return None
    fecha, hora = la._fecha_hora(ts)
    return {"deporte": "basquet", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": _kambi_url(ev["id"]), "mercados": mercados}


def parsear_olimpo_tenis(ev, bet_offers, ahora=None):
    ahora = ahora or time.time()
    if ev.get("state") == "STARTED":
        return None
    ts = la._ts_iso(ev.get("start"))
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_TENIS:
        return None
    local = la._limpiar_peleador(ev.get("homeName"))
    visita = la._limpiar_peleador(ev.get("awayName"))
    if not local or not visita or "/" in local or "/" in visita:
        return None

    mercados = {}
    juegos, sets_p, hnd_j = [], [], []
    for bo in bet_offers or []:
        if not _kambi_abierto(bo):
            continue
        crit = bo.get("criterion") or {}
        en_l = la._norm_txt(crit.get("englishLabel") or crit.get("label") or "")
        outs = [o for o in (bo.get("outcomes") or []) if o.get("status") == "OPEN" and _kambi_cuota(o) > 1.0]
        if not outs:
            continue
        por = {o.get("type"): _kambi_cuota(o) for o in outs}
        if en_l == "match odds" and len(outs) == 2 and "ganador" not in mercados:
            if "OT_ONE" in por and "OT_TWO" in por:
                mercados["ganador"] = {"cuotas": [por["OT_ONE"], por["OT_TWO"]]}
        elif en_l == "total games":
            for o in outs:
                lin = la._linea_media(_kambi_linea(o))
                if lin:
                    if o.get("type") == "OT_OVER":
                        juegos.append(("mas", lin, _kambi_cuota(o)))
                    elif o.get("type") == "OT_UNDER":
                        juegos.append(("menos", lin, _kambi_cuota(o)))
        elif en_l == "total sets":
            for o in outs:
                lin = la._linea_media(_kambi_linea(o))
                if lin:
                    if o.get("type") == "OT_OVER":
                        sets_p.append(("mas", lin, _kambi_cuota(o)))
                    elif o.get("type") == "OT_UNDER":
                        sets_p.append(("menos", lin, _kambi_cuota(o)))
        elif en_l == "game handicap" and len(outs) == 2:
            l0, l1 = _kambi_linea(outs[0]), _kambi_linea(outs[1])
            if l0 is not None and l1 is not None:
                hnd_j.append(("local", l0, _kambi_cuota(outs[0])))
                hnd_j.append(("visita", l1, _kambi_cuota(outs[1])))
    la._poner_mas_menos(mercados, "juegos total", juegos)
    la._poner_mas_menos(mercados, "sets total", sets_p)
    la._poner_handicaps(mercados, "juegos", hnd_j)
    if not mercados:
        return None
    fecha, hora = la._fecha_hora(ts)
    return {"deporte": "tenis", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": _kambi_url(ev["id"]), "mercados": mercados}


def parsear_olimpo_esports(ev, bet_offers, ahora=None):
    ahora = ahora or time.time()
    if ev.get("state") == "STARTED":
        return None
    ts = la._ts_iso(ev.get("start"))
    if not ts or ts <= ahora + 60 or ts > ahora + _HORIZONTE_ESPORTS:
        return None
    local = (ev.get("homeName") or "").strip()
    visita = (ev.get("awayName") or "").strip()
    if not local or not visita:
        return None

    mercados = {}
    mapas, hnd_m = [], []
    for bo in bet_offers or []:
        if not _kambi_abierto(bo):
            continue
        crit = bo.get("criterion") or {}
        en_l = la._norm_txt(crit.get("englishLabel") or crit.get("label") or "")
        outs = [o for o in (bo.get("outcomes") or []) if o.get("status") == "OPEN" and _kambi_cuota(o) > 1.0]
        if not outs:
            continue
        por = {o.get("type"): _kambi_cuota(o) for o in outs}
        if en_l == "match odds" and len(outs) == 2 and "ganador" not in mercados:
            if "OT_ONE" in por and "OT_TWO" in por:
                mercados["ganador"] = {"cuotas": [por["OT_ONE"], por["OT_TWO"]]}
        elif en_l == "total maps":
            for o in outs:
                lin = la._linea_media(_kambi_linea(o))
                if lin:
                    if o.get("type") == "OT_OVER":
                        mapas.append(("mas", lin, _kambi_cuota(o)))
                    elif o.get("type") == "OT_UNDER":
                        mapas.append(("menos", lin, _kambi_cuota(o)))
        elif en_l == "map handicap" and len(outs) == 2:
            l0, l1 = _kambi_linea(outs[0]), _kambi_linea(outs[1])
            if l0 is not None and l1 is not None:
                hnd_m.append(("local", l0, _kambi_cuota(outs[0])))
                hnd_m.append(("visita", l1, _kambi_cuota(outs[1])))
    la._poner_mas_menos(mercados, "mapas total", mapas)
    la._poner_handicaps(mercados, "mapas", hnd_m)
    if not mercados:
        return None
    fecha, hora = la._fecha_hora(ts)
    return {"deporte": "esports", "local": local, "visita": visita, "fecha": fecha, "hora": hora,
            "url": _kambi_url(ev["id"]), "mercados": mercados}


def leer_olimpo(deporte="futbol", ahora=None, max_ev=35, guardar=True):
    """Si Olimpo frena (403/429) se respeta la pausa, como en las demás casas."""
    ahora = ahora or time.time()
    activa = "olimpo" in buscador.CASAS
    if activa and la._bloqueada("olimpo", ahora):
        return []
    try:
        return _leer_olimpo(deporte, ahora, max_ev, guardar)
    except la.ErrorHttp as e:
        if activa:
            la._marcar_error("olimpo", e, ahora)
        return []


def _leer_olimpo(deporte="futbol", ahora=None, max_ev=35, guardar=True):
    """Lee Olimpo.bet (Kambi nexuspe) para futbol, ufc-box, basquet, tenis o esports."""
    ahora = ahora or time.time()
    rutas_map = {
        "futbol": ["/listView/football/all/all/all/matches.json?useCombined=true"],
        "ufc-box": ["/listView/ufc_mma/all/all/all/matches.json?useCombined=true",
                    "/listView/boxing/all/all/all/matches.json?useCombined=true"],
        "basquet": ["/listView/basketball/all/all/all/matches.json?useCombined=true"],
        "tenis": ["/listView/tennis/all/all/all/matches.json?useCombined=true"],
        "esports": ["/listView/esports/all/all/all/matches.json?useCombined=true"],
    }
    parser_map = {
        "futbol": parsear_olimpo_futbol,
        "ufc-box": parsear_olimpo_ufc_box,
        "basquet": parsear_olimpo_basquet,
        "tenis": parsear_olimpo_tenis,
        "esports": parsear_olimpo_esports,
    }
    parser = parser_map[deporte]
    eventos, vistos = [], set()
    for ruta in rutas_map[deporte]:
        try:
            d = _kambi_get(ruta)
            for x in d.get("events") or []:
                ev = x.get("event") or {}
                eid = ev.get("id")
                if not eid or eid in vistos or ev.get("state") == "STARTED":
                    continue
                if deporte == "futbol":
                    g_txt = f"{ev.get('group', '')} {ev.get('name', '')}"
                    if "(" in (ev.get("homeName") or "") and "(" in (ev.get("awayName") or ""):
                        continue  # descarta e-soccer (ej. Rayo Vallecano (Shark))
                    if la._es_excluido(g_txt, ("esport", "e-soccer", "efootball", "gt league", "battle", "virtual", "femenin", "women")):
                        continue
                if deporte == "basquet" and la._es_excluido(f"{ev.get('group', '')} {ev.get('name', '')}", la._BASURA_BASQUET):
                    continue
                if deporte == "tenis" and la._es_excluido(f"{ev.get('group', '')} {ev.get('name', '')}", _BASURA_TENIS):
                    continue
                vistos.add(eid)
                eventos.append(ev)
        except la.ErrorHttp:
            raise
        except Exception:
            continue

    eventos.sort(key=lambda e: la._ts_iso(e.get("start")))
    eventos = eventos[:max_ev]

    def uno(ev):
        try:
            time.sleep(0.03)
            det = _kambi_get(f"/betoffer/event/{ev['id']}.json")
            return parser(ev, det.get("betOffers") or [], ahora=ahora)
        except la.ErrorHttp:
            raise
        except Exception:
            return None

    salida = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for res in ex.map(uno, eventos):
            if res:
                salida.append(res)
    if guardar and salida and "olimpo" in buscador.CASAS and (deporte == "futbol" or deporte in buscador.DEPORTES):
        buscador.guardar("olimpo", salida)
    return salida


# ---------------- 2. TENIS ("deporte": "tenis") EN BETANO, BETSSON, DORADOBET, STAKE, OLIMPO ----------------

def _betano_tenis_mas(mercados, lista):
    """Juegos, ventaja de juegos y sets de un partido abierto en Betano."""
    juegos, hnd_j, por = [], [], {}
    for m in lista or []:
        t = (m.get("type") or "").upper()
        sels = [s for s in (m.get("selections") or []) if float(s.get("price") or 0) > 1.0]
        por[t] = sels
        if t == "FTGO":
            for s in sels:
                nm = la._norm_txt(s.get("name") or "")
                juegos.append(("mas" if nm.startswith("mas") else "menos", la._linea_media(s.get("handicap")), float(s["price"])))
        elif t == "TGHC" and len(sels) == 2:
            hnd_j += [(lado, s.get("handicap"), float(s["price"])) for lado, s in zip(("local", "visita"), sels)]
    la._poner_mas_menos(mercados, "juegos total", juegos)
    la._poner_handicaps(mercados, "juegos", hnd_j)
    if not any(str(s.get("name")).replace(" ", "") == "2-0" for s in por.get("BTOF", ())):
        return                     # solo al mejor de 3 sets "gana un set" es lo mismo que +1.5 sets
    si_no = {t: [float(s["price"]) for s in por[t]] for t in ("P1WS", "P2WS", "BPWS") if len(por.get(t, ())) == 2
             and la._norm_txt(por[t][0].get("name")) == "si"}
    if "P1WS" in si_no:
        mercados["hnd sets +1.5"] = {"cuotas": si_no["P1WS"]}
    if "P2WS" in si_no:
        mercados["hnd sets -1.5"] = {"cuotas": si_no["P2WS"][::-1]}
    if "BPWS" in si_no:
        mercados["sets total 2.5"] = {"cuotas": si_no["BPWS"]}


def _en_otra_casa(p, casa):
    """¿Otra casa también tiene ese partido? Solo esos vale la pena abrirlos."""
    if buscador._esquina(p["visita"]) < buscador._esquina(p["local"]):
        p = {**p, "local": p["visita"], "visita": p["local"]}
    with buscador._lock:
        otros = [v for v in buscador._lecturas.values() if v["casa"] != casa and v.get("deporte") == p["deporte"]]
    return any(buscador.mismo_partido(p, v) for v in otros)


def _betano_tenis(ahora=None, max_ev=70, abrir=24):
    ahora = ahora or time.time()
    rutas = []
    try:
        d = la._pool.json("www.betano.pe", "/api/sport/tenis/")
        for rg in (d.get("data") or {}).get("regionGroups") or []:
            for reg in rg.get("regions") or []:
                for lg in reg.get("leagues") or []:
                    u = lg.get("url") or ""
                    nm = f"{reg.get('name', '')} {lg.get('name', '')}"
                    if u and not la._es_excluido(nm, _BASURA_TENIS) and u not in rutas:
                        rutas.append(u)
    except la.ErrorHttp:
        raise
    except Exception:
        return []
    evs, vistos = [], set()
    for u in rutas[:20]:
        try:
            time.sleep(0.05)
            d = la._pool.json("www.betano.pe", "/api" + u)
            for b in (d.get("data") or {}).get("blocks") or []:
                for e in b.get("events") or []:
                    eid = e.get("id")
                    ts = (e.get("startTime") or 0) / 1000.0
                    if eid and eid not in vistos and not e.get("liveNow") and ahora + 60 < ts <= ahora + _HORIZONTE_TENIS:
                        if not la._es_excluido(e.get("name") or "", _BASURA_TENIS):
                            vistos.add(eid)
                            evs.append(e)
        except la.ErrorHttp:
            raise
        except Exception:
            continue
    evs.sort(key=lambda e: e.get("startTime") or 0)
    salida = []
    for e in evs[:max_ev]:
        parts = e.get("participants") or []
        if len(parts) < 2:
            continue
        local, visita = la._limpiar_peleador(parts[0].get("name")), la._limpiar_peleador(parts[1].get("name"))
        if not local or not visita or "/" in local or "/" in visita:
            continue
        mercados = {}
        for m in e.get("markets") or []:
            if (m.get("type") or "").upper() in ("HTOH", "H2HT"):
                sels = [s for s in (m.get("selections") or []) if float(s.get("price") or 0) > 1.0]
                if len(sels) == 2:
                    mercados["ganador"] = {"cuotas": [float(sels[0]["price"]), float(sels[1]["price"])]}
                    break
        if mercados:
            f, h = la._fecha_hora(e["startTime"] / 1000.0)
            u = e.get("url") or ""
            if u.startswith("/") and abrir > 0 and _en_otra_casa({"deporte": "tenis", "local": local, "visita": visita, "fecha": f, "hora": h}, "betano"):
                abrir -= 1
                time.sleep(0.05)
                try:
                    _betano_tenis_mas(mercados, (((la._pool.json("www.betano.pe", "/api" + u).get("data") or {}).get("event")) or {}).get("markets"))
                except la.ErrorHttp:
                    raise
                except Exception:
                    pass
            salida.append({"deporte": "tenis", "local": local, "visita": visita, "fecha": f, "hora": h,
                           "url": ("https://www.betano.pe" + u) if u and not u.startswith("http") else u, "mercados": mercados})
    return salida


def _stake_deporte_simple(sport_slug, deporte_out, horizonte, basura, ahora=None):
    ahora = ahora or time.time()
    q = """query($sport: String!) {
      slugSport(sport: $sport) {
        categoryList(type: active, limit: 15) {
          slug name
          tournamentList(type: active, limit: 15) {
            slug name
            fixtureList(type: active, limit: 20) {
              id name slug
              data { ... on SportFixtureDataMatch { startTime teams { name qualifier } } }
              groups(groups: ["main"]) {
                templates(includeEmpty: false) {
                  extId
                  markets { status specifiers extId outcomes { name odds active } }
                }
              }
            }
          }
        }
      }
    }"""
    salida = []
    try:
        res = la._stake_gql(q, {"sport": sport_slug})
        for c in ((res.get("data") or {}).get("slugSport") or {}).get("categoryList") or []:
            for t in c.get("tournamentList") or []:
                if la._es_excluido(f"{c.get('name', '')} {t.get('name', '')}", basura):
                    continue
                for fx in t.get("fixtureList") or []:
                    data = fx.get("data") or {}
                    ts = la._ts_rfc(data.get("startTime")) or la._ts_iso(data.get("startTime"))
                    if not ts or ts <= ahora + 60 or ts > ahora + horizonte:
                        continue
                    teams = data.get("teams") or []
                    local = next((la._limpiar_peleador(x.get("name")) for x in teams if x.get("qualifier") == "home"), "")
                    visita = next((la._limpiar_peleador(x.get("name")) for x in teams if x.get("qualifier") == "away"), "")
                    if not local or not visita or (deporte_out == "tenis" and ("/" in local or "/" in visita)):
                        continue
                    mercados = {}
                    for g in fx.get("groups") or []:
                        for tpl in g.get("templates") or []:
                            for mk in tpl.get("markets") or []:
                                if mk.get("status") != "active":
                                    continue
                                eid = str(mk.get("extId") or "")
                                outs = [o for o in (mk.get("outcomes") or []) if o.get("active") and float(o.get("odds") or 0) > 1.0]
                                if eid in ("186", "219") and len(outs) == 2 and "ganador" not in mercados:
                                    mercados["ganador"] = {"cuotas": [float(outs[0]["odds"]), float(outs[1]["odds"])]}
                    if mercados:
                        f, h = la._fecha_hora(ts)
                        fslug = fx.get("slug") or ""
                        url = f"https://stake.pe/sports/{sport_slug}/{c.get('slug','')}/{t.get('slug','')}/{fslug}" if fslug else "https://stake.pe/sports"
                        salida.append({"deporte": deporte_out, "local": local, "visita": visita, "fecha": f, "hora": h,
                                       "url": url, "mercados": mercados})
    except Exception:
        pass
    return salida


def _doradobet_deporte_simple(sport_id, deporte_out, horizonte, basura, ahora=None, max_ev=60):
    ahora = ahora or time.time()
    menu = la._altenar_get("doradobet", "GetSportMenu?period=0")
    sp_obj = next((s for s in (menu.get("sports") or []) if s.get("id") == sport_id), {})
    cat_ids = set(sp_obj.get("catIds") or [])
    nombres = {c.get("id"): c.get("name") or "" for c in (menu.get("champs") or [])}
    champ_ids = [cid for cat in (menu.get("categories") or []) if cat.get("id") in cat_ids for cid in (cat.get("champIds") or [])
                 if cid > 0 and not la._es_excluido(nombres.get(cid, ""), basura)]     # los negativos son campeonatos a largo plazo
    if not champ_ids:
        return []
    salida, vistos = [], set()
    for i in range(0, min(len(champ_ids), 42), 6):
        qs = "&".join(f"champIds={c}" for c in champ_ids[i:i + 6])
        try:
            evd = la._altenar_get("doradobet", f"GetEventsByChamp?{qs}")
            cmap = {c["id"]: c["name"] for c in (evd.get("competitors") or []) if c.get("id") and c.get("name")}
            omap = {o["id"]: o for o in (evd.get("odds") or []) if o.get("id") and float(o.get("price") or 0) > 1.0}
            mkts_by_id = {m["id"]: m for m in (evd.get("markets") or []) if m.get("id")}
            for e in evd.get("events") or []:
                eid = e.get("id")
                ts = la._ts_iso(e.get("startDate"))
                if not eid or eid in vistos or not (ahora + 60 < ts <= ahora + horizonte):
                    continue
                if la._es_excluido(e.get("name") or "", basura):
                    continue
                local, visita = la._altenar_equipos(e, cmap)
                local, visita = la._limpiar_peleador(local), la._limpiar_peleador(visita)
                if not local or not visita or (deporte_out == "tenis" and ("/" in local or "/" in visita)):
                    continue
                mercados = {}
                for mid in e.get("marketIds") or []:
                    m = mkts_by_id.get(mid) or {}
                    if m.get("typeId") in (186, 219):
                        oids = list(m.get("oddIds") or []) + [x for r in (m.get("desktopOddIds") or []) for x in r]
                        por = {omap[x].get("typeId"): float(omap[x]["price"]) for x in oids if x in omap and omap[x].get("oddStatus", 0) == 0}
                        if 1 in por and 3 in por:
                            mercados["ganador"] = {"cuotas": [por[1], por[3]]}
                    elif deporte_out == "tenis" and m.get("typeId") in (187, 189) and m.get("sv"):
                        oids = list(m.get("oddIds") or []) or [x for r in (m.get("desktopOddIds") or []) for x in r]
                        por = {omap[x].get("typeId"): float(omap[x]["price"]) for x in oids if x in omap and omap[x].get("oddStatus", 0) == 0}
                        if m["typeId"] == 189 and 12 in por and 13 in por:
                            la._poner_mas_menos(mercados, "juegos total", [("mas", la._linea_media(m["sv"]), por[12]), ("menos", la._linea_media(m["sv"]), por[13])])
                        elif m["typeId"] == 187 and 1714 in por and 1715 in por:
                            lin = la._hnd_media(m["sv"])
                            if lin:
                                mercados[f"hnd juegos {lin}"] = {"cuotas": [por[1714], por[1715]]}
                if mercados:
                    vistos.add(eid)
                    f, h = la._fecha_hora(ts)
                    salida.append({"deporte": deporte_out, "local": local, "visita": visita, "fecha": f, "hora": h,
                                   "url": f"https://doradobet.com/deportes-en-vivo?page=event&eventId={eid}", "mercados": mercados})
                    if len(salida) >= max_ev:
                        return salida
        except la.ErrorHttp:
            raise
        except Exception:
            continue
    return salida


def _betsson_deporte_simple(cat_id, deporte_out, horizonte, basura, ahora=None, max_ev=70, con_1x2=False):
    ahora = ahora or time.time()
    comps = la._betsson.pedir_json(f"/api/sb/v1/competitions?categoryIds={cat_id}")
    sub_ids = [str(c["id"]) for c in (comps or [])
               if c.get("id") and not la._es_excluido(c.get("label") or "", basura)]
    if not sub_ids:
        return []
    eventos, vistos = [], set()
    for i in range(0, min(len(sub_ids), 36), 18):
        q = (f"/api/sb/v1/widgets/events-table-mini/v1?categoryIds={cat_id}"
             f"&subcategoryIds={','.join(sub_ids[i:i + 18])}&eventPhase=Prematch&maxMarketCount=1&page=1&pageSize=40")
        evd = la._betsson.pedir_json(q)
        for e in (evd.get("data") or {}).get("events") or []:
            eid = e.get("id")
            ts = la._ts_iso(e.get("startDate"))
            if eid and eid not in vistos and ahora + 60 < ts <= ahora + horizonte:
                if not la._es_excluido(e.get("label") or "", basura):
                    vistos.add(eid)
                    eventos.append(e)
    eventos.sort(key=lambda e: la._ts_iso(e.get("startDate")))
    eventos = eventos[:max_ev]
    if not eventos:
        return []
    tids = "MW2W,MW3W" if con_1x2 else "MW2W"
    mkts_all, sels_all = [], []
    for i in range(0, len(eventos), 20):
        eids = ",".join(e["id"] for e in eventos[i:i + 20])
        ml = la._betsson.pedir_json(f"/api/sb/v1/widgets/market-list/v1?eventIds={eids}&marketTemplateIds={tids}")
        md = ml.get("data") or {}
        mkts_all.extend(md.get("markets") or [])
        sels_all.extend(md.get("selections") or [])
    sels_by_m = {}
    for s in sels_all:
        if s.get("status") == "Open" and float(s.get("odds") or 0) > 1.0:
            sels_by_m.setdefault(s.get("marketId"), []).append(s)
    mkts_by_ev = {}
    for m in mkts_all:
        if m.get("status") == "Open":
            mkts_by_ev.setdefault(m.get("eventId"), []).append(m)
    salida = []
    for ev in eventos:
        parts = sorted(ev.get("participants") or [], key=lambda p: p.get("sortOrder", 0))
        if len(parts) < 2:
            continue
        local = la._limpiar_peleador(parts[0].get("label"))
        visita = la._limpiar_peleador(parts[1].get("label"))
        if not local or not visita or (deporte_out == "tenis" and ("/" in local or "/" in visita)):
            continue
        mercados = {}
        for m in mkts_by_ev.get(ev["id"], []):
            por = {s.get("selectionTemplateId"): float(s["odds"]) for s in sels_by_m.get(m["id"], [])}
            tid = m.get("marketTemplateId")
            if tid == "MW2W" and "HOME" in por and "AWAY" in por and "ganador" not in mercados:
                mercados["ganador"] = {"cuotas": [por["HOME"], por["AWAY"]]}
            elif con_1x2 and tid == "MW3W" and all(k in por for k in ("HOME", "DRAW", "AWAY")) and "1x2" not in mercados:
                mercados["1x2"] = {"cuotas": [por["HOME"], por["DRAW"], por["AWAY"]]}
        if mercados:
            f, h = la._fecha_hora(la._ts_iso(ev.get("startDate")))
            slug = (ev.get("slug") or "").lstrip("/")
            url = f"https://www.betsson.pe/es/apuestas-deportivas/{slug}" if slug else "https://www.betsson.pe/es/apuestas-deportivas"
            salida.append({"deporte": deporte_out, "local": local, "visita": visita, "fecha": f, "hora": h,
                           "url": url, "mercados": mercados})
    return salida


_ts_tenis = 0.0
_ts_hockey = 0.0
_ts_voley = 0.0


def leer_tenis(ahora=None, guardar=True):
    """Lee Tenis en Olimpo.bet, Betano, Betsson y DoradoBet, cada 80 s. Sin 1xBet ni Stake."""
    global _ts_tenis
    ahora = ahora or time.time()
    if guardar and ahora - _ts_tenis < 80:
        return {}
    _ts_tenis = ahora
    tareas = {
        "olimpo": lambda: leer_olimpo("tenis", ahora=ahora, max_ev=50, guardar=False),
        "betano": lambda: _betano_tenis(ahora=ahora),
        "betsson": lambda: _betsson_deporte_simple(11, "tenis", _HORIZONTE_TENIS, _BASURA_TENIS, ahora=ahora),
        "doradobet": lambda: _doradobet_deporte_simple(68, "tenis", _HORIZONTE_TENIS, _BASURA_TENIS, ahora=ahora),
    }
    tareas = {c: f for c, f in tareas.items() if c in buscador.CASAS and not la._bloqueada(c, ahora)}
    res = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {c: ex.submit(fn) for c, fn in tareas.items()}
        for c, f in futs.items():
            try:
                lista = f.result() or []
            except la.ErrorHttp as e:
                la._marcar_error(c, e, time.time())
                lista = []
            except Exception:
                lista = []
            res[c] = lista
            if guardar and lista and c in buscador.CASAS and "tenis" in buscador.DEPORTES:
                buscador.guardar(c, lista)
    return res


def leer_esports(ahora=None, guardar=True):
    """Lee eSports (CS2/Dota2/LoL/Valorant) en Olimpo.bet y Stake (sin tocar 1xBet)."""
    ahora = ahora or time.time()

    def _stake_esp():
        out = []
        for slug in ("counter-strike-2", "dota-2", "league-of-legends", "valorant"):
            out.extend(_stake_deporte_simple(slug, "esports", _HORIZONTE_ESPORTS, _BASURA_ESPORTS, ahora=ahora))
        return out

    tareas = {
        "olimpo": lambda: leer_olimpo("esports", ahora=ahora, max_ev=25, guardar=False),
        "stake": _stake_esp,
    }
    res = {}
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = {c: ex.submit(fn) for c, fn in tareas.items()}
        for c, f in futs.items():
            try:
                lista = f.result() or []
            except Exception:
                lista = []
            res[c] = lista
            if guardar and lista and c in buscador.CASAS and "esports" in buscador.DEPORTES:
                buscador.guardar(c, lista)
    return res



# ---------------- 3. HOCKEY SOBRE HIELO ("hockey") y VÓLEY ("voley") ----------------

_HORIZONTE_HV = 4 * 86400
_BASURA_HV = ("special", "especial", "virtual", "esport", "cyber", "simulat", "femenin", "women", "u18", "u19", "u20")


def _betano_deporte_simple(sport_slug, deporte_out, horizonte, basura, ahora=None, max_ev=30, con_1x2=False):
    ahora = ahora or time.time()
    rutas = []
    try:
        d = la._pool.json("www.betano.pe", f"/api/sport/{sport_slug}/")
        for rg in (d.get("data") or {}).get("regionGroups") or []:
            for reg in rg.get("regions") or []:
                for lg in reg.get("leagues") or []:
                    u = lg.get("url") or ""
                    nm = f"{reg.get('name', '')} {lg.get('name', '')}"
                    if u and not la._es_excluido(nm, basura) and u not in rutas:
                        rutas.append(u)
    except la.ErrorHttp:
        raise
    except Exception:
        return []
    evs, vistos = [], set()
    for u in rutas[:10]:
        try:
            d = la._pool.json("www.betano.pe", "/api" + u)
            for b in (d.get("data") or {}).get("blocks") or []:
                for e in b.get("events") or []:
                    eid = e.get("id")
                    ts = (e.get("startTime") or 0) / 1000.0
                    if eid and eid not in vistos and not e.get("liveNow") and ahora + 60 < ts <= ahora + horizonte:
                        if not la._es_excluido(e.get("name") or "", basura):
                            vistos.add(eid)
                            evs.append(e)
        except la.ErrorHttp:
            raise
        except Exception:
            continue
    evs.sort(key=lambda e: e.get("startTime") or 0)
    salida = []
    for e in evs[:max_ev]:
        parts = e.get("participants") or []
        if len(parts) < 2:
            continue
        local, visita = (parts[0].get("name") or "").strip(), (parts[1].get("name") or "").strip()
        if not local or not visita:
            continue
        mercados = {}
        for m in e.get("markets") or []:
            t = (m.get("type") or "").upper()
            sels = [s for s in (m.get("selections") or []) if float(s.get("price") or 0) > 1.0]
            if t in ("HTOH", "H2HT") and len(sels) == 2 and "ganador" not in mercados:
                mercados["ganador"] = {"cuotas": [float(sels[0]["price"]), float(sels[1]["price"])]}
            elif con_1x2 and t in ("MRES", "ARD1") and len(sels) == 3 and "1x2" not in mercados:
                mercados["1x2"] = {"cuotas": [float(sels[0]["price"]), float(sels[1]["price"]), float(sels[2]["price"])]}
        if mercados:
            f, h = la._fecha_hora(e["startTime"] / 1000.0)
            u = e.get("url") or ""
            salida.append({"deporte": deporte_out, "local": local, "visita": visita, "fecha": f, "hora": h,
                           "url": ("https://www.betano.pe" + u) if u and not u.startswith("http") else u, "mercados": mercados})
    return salida


def _olimpo_deporte_simple(kambi_sport, deporte_out, horizonte, basura, ahora=None, max_ev=30, con_1x2=False):
    ahora = ahora or time.time()
    d = _kambi_get(f"/listView/{kambi_sport}/all/all/all/matches.json?useCombined=true")
    salida, vistos = [], set()
    for x in d.get("events") or []:
        ev = x.get("event") or {}
        eid = ev.get("id")
        ts = la._ts_iso(ev.get("start"))
        if not eid or eid in vistos or ev.get("state") == "STARTED" or not (ahora + 60 < ts <= ahora + horizonte):
            continue
        if la._es_excluido(f"{ev.get('group', '')} {ev.get('name', '')}", basura):
            continue
        local, visita = (ev.get("homeName") or "").strip(), (ev.get("awayName") or "").strip()
        if not local or not visita or "(F)" in local:          # (F) = mujeres
            continue
        mercados = {}
        for bo in x.get("betOffers") or []:
            if not _kambi_abierto(bo):
                continue
            en_l = la._norm_txt((bo.get("criterion") or {}).get("englishLabel") or "")
            outs = [o for o in (bo.get("outcomes") or []) if o.get("status") == "OPEN" and _kambi_cuota(o) > 1.0]
            por = {o.get("type"): _kambi_cuota(o) for o in outs}
            if len(outs) == 2 and "OT_ONE" in por and "OT_TWO" in por and "ganador" not in mercados:
                if en_l in ("match odds", "including overtime", "including overtime and penalty shootout", "moneyline", "winner"):
                    mercados["ganador"] = {"cuotas": [por["OT_ONE"], por["OT_TWO"]]}
            elif con_1x2 and len(outs) == 3 and all(k in por for k in ("OT_ONE", "OT_CROSS", "OT_TWO")) and "1x2" not in mercados:
                if en_l in ("regular time", "full time", "match odds - regular time"):
                    mercados["1x2"] = {"cuotas": [por["OT_ONE"], por["OT_CROSS"], por["OT_TWO"]]}
        if mercados:
            vistos.add(eid)
            f, h = la._fecha_hora(ts)
            salida.append({"deporte": deporte_out, "local": local, "visita": visita, "fecha": f, "hora": h,
                           "url": _kambi_url(eid), "mercados": mercados})
            if len(salida) >= max_ev:
                break
    return salida


def _correr_deporte_extra(deporte_out, tareas, ahora, guardar):
    tareas = {c: f for c, f in tareas.items() if c in buscador.CASAS and not la._bloqueada(c, ahora)}
    res = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {c: ex.submit(fn) for c, fn in tareas.items()}
        for c, f in futs.items():
            try:
                lista = f.result() or []
            except la.ErrorHttp as e:
                la._marcar_error(c, e, time.time())
                lista = []
            except Exception:
                lista = []
            res[c] = lista
            if guardar and lista and c in buscador.CASAS and deporte_out in buscador.DEPORTES:
                buscador.guardar(c, lista)
    return res


def leer_hockey(ahora=None, guardar=True):
    """Lee Hockey sobre hielo (NHL/KHL/Europa) en Olimpo.bet, Betano, Betsson y DoradoBet cada 90 s."""
    global _ts_hockey
    ahora = ahora or time.time()
    if guardar and ahora - _ts_hockey < 90:
        return {}
    _ts_hockey = ahora
    return _correr_deporte_extra("hockey", {
        "olimpo": lambda: _olimpo_deporte_simple("ice_hockey", "hockey", _HORIZONTE_HV, _BASURA_HV, ahora=ahora, con_1x2=True),
        "betano": lambda: _betano_deporte_simple("hockey-sobre-hielo", "hockey", _HORIZONTE_HV, _BASURA_HV, ahora=ahora, con_1x2=True),
        "betsson": lambda: _betsson_deporte_simple(2, "hockey", _HORIZONTE_HV, _BASURA_HV, ahora=ahora, con_1x2=True),
        "doradobet": lambda: _doradobet_deporte_simple(70, "hockey", _HORIZONTE_HV, _BASURA_HV, ahora=ahora),
    }, ahora, guardar)


def leer_voley(ahora=None, guardar=True):
    """Lee Voleibol en Olimpo.bet, Betano, Betsson y DoradoBet cada 90 s."""
    global _ts_voley
    ahora = ahora or time.time()
    if guardar and ahora - _ts_voley < 90:
        return {}
    _ts_voley = ahora
    return _correr_deporte_extra("voley", {
        "olimpo": lambda: _olimpo_deporte_simple("volleyball", "voley", _HORIZONTE_HV, _BASURA_HV, ahora=ahora),
        "betano": lambda: _betano_deporte_simple("voleibol", "voley", _HORIZONTE_HV, _BASURA_HV, ahora=ahora),
        "betsson": lambda: _betsson_deporte_simple(9, "voley", _HORIZONTE_HV, _BASURA_HV, ahora=ahora),
        "doradobet": lambda: _doradobet_deporte_simple(69, "voley", _HORIZONTE_HV, _BASURA_HV, ahora=ahora),
    }, ahora, guardar)
