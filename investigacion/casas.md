# Investigación: Casas de apuestas autorizadas en Perú (MINCETUR)

Fecha: 2026-12-09
Autor: Gemini

Este informe agrupa las principales casas de apuestas deportivas autorizadas en Perú (Ley N.° 31557 / MINCETUR) según la **plataforma tecnológica (motor de sportsbook)** que usan, cómo entregan sus cuotas y cómo manejan los **potenciadores** (cuotas mejoradas / supercuotas).

La meta es seguir la regla del proyecto: **un lector por plataforma, no uno por cada casa**, y planear un lector aparte para potenciadores.

---

## 1. Resumen rápido: casas agrupadas por plataforma

| Plataforma / Motor | Casas en Perú que la usan | Cuántas casas cubres con 1 lector | Dificultad técnica para leer cuotas |
|---|---|---|---|
| **Altenar** | **Apuesta Total**, **Atlantic City (Atlantic Sports)** y otros operadores locales homologados | 2+ (alta cuota de mercado local) | Baja-Media (API JSON REST desde el frontend; a veces requiere headers propios del operador) |
| **Kambi** | **Olimpo.bet** (La Tinka S.A.) y operadores regionales que usen Kambi (ej. Rushbet en LATAM) | 1-2+ | Baja (API JSON pública muy ordenada y documentada por estructura REST) |
| **Betsson Group (Techsson / propia)** | **Betsson**, **Betsafe**, **Inkabet** | 3 casas grandes con un solo grupo/ecosistema | Media (API JSON interna del SPA; revisar diferencias de skin en Inkabet) |
| **Kaizen Gaming (propia)** | **Betano** | 1 (pero es clave por sus **SuperCuotas 0% margen**) | Media (SPA con API JSON + protección antibot moderada) |
| **VirtualSoft** | **DoradoBet** (y operadores andinos/locales con certificación GLI Perú) | 1+ | Baja-Media (API JSON / feed modular) |
| **BetConstruct** | Operadores locales llave en mano / marca blanca homologados en Perú | Varios operadores chicos/medianos | Baja-Media (WebSocket/Swarm API estándar de BetConstruct) |
| **Propia (Bet365)** | **Bet365** (`bet365.pe`, Hillside) | 1 (referencia mundial de cuotas) | Alta (protocolo propio comprimido + antibot fuerte) |
| **Propia (La Tinka / Intralot)** | **Te Apuesto** | 1 (muy usada en Perú) | Media (web propia de La Tinka; requiere inspeccionar endpoints JSON) |
| **Otras propias** | **Coolbet**, **Meridianbet**, **Retabet**, **Stake**, **1xBet** | 1 cada una | Media a Alta según antibot |

> **Nota sobre Solbet:** Solbet cesó operaciones en Perú; no conviene invertir tiempo en integrarla.
> **Verificación de licencias:** El padrón oficial del MINCETUR se actualiza con frecuencia (altas y suspensiones). Conviene verificar el dominio exacto (`.pe`, `.com.pe`, `.bet.pe`) en el portal de la DGJCMT del MINCETUR antes de abrir cuentas nuevas.

---

## 2. Tabla detallada de casas principales en Perú

| Casa | Operador en Perú | Plataforma | Cómo carga las cuotas | Potenciadores (nombre y cómo se ven) |
|---|---|---|---|---|
| **Apuesta Total** | Free Games S.A.C. | **Altenar** | SPA + API JSON (REST pre-partido, WS/polling en vivo) | **Cuota Aumentada** — ícono de **rayo verde** en el sportsbook |
| **Atlantic City** | Atlantic City (Atlantic Sports) | **Altenar** | Misma familia Altenar | Promociones / cuotas mejoradas de Altenar |
| **Olimpo.bet** | La Tinka S.A. | **Kambi** | REST JSON (`eu-api.kambi.com/sws/v2/{operador}/...`) | Cuotas mejoradas / ofertas destacadas de Kambi |
| **Betsson** | Betsson Group | **Propia (Techsson)** | SPA + endpoints JSON internos | **Cuotas Mejoradas** — sección en menú lateral + **flecha naranja hacia arriba** |
| **Betsafe** | Betsson Group | **Propia (Techsson)** | Igual que Betsson | Igual que Betsson (cuotas mejoradas) |
| **Inkabet** | Betsson Group (adquirida en 2021) | **Ecosistema Betsson** | SPA + JSON | Supercuotas y combos temporales en partidos clave / Liga 1 |
| **Betano** | Kaizen Gaming Perú S.A.C. | **Propia (Kaizen)** | SPA + JSON | **SuperCuotas (SC)** — 0% margen en 1X2 pre-partido, marcadas con insignia **SC** |
| **DoradoBet** | Operador local | **VirtualSoft** | SPA + JSON modular | Cuotas especiales en eventos internacionales y sección en vivo |
| **Te Apuesto** | La Tinka S.A. | **Propia / Intralot** | Web/SPA + JSON | Promociones puntuales de Liga 1 y torneos grandes |
| **Bet365** | Hillside (MINCETUR) | **Propia** | Protocolo propio + WebSocket | **Aumento de Apuesta** (*Bet Boost*) — **flechas verdes** con número de mejoras disponibles |
| **Coolbet** | Juegos a Distancia S.A.C. | **Propia** | SPA + JSON | Cuotas competitivas / promociones puntuales |
| **Meridianbet** | Meridian Gaming | **Propia** | SPA + JSON | Promociones / bonos de combinadas |
| **Retabet** | Retabet Perú | **Propia** | SPA + JSON | Cuotas mejoradas puntuales |
| **1xBet** | Terminus Platform Peru S.A.C. | **Propia (1x)** | API JSON pública muy rápida (aunque con cambios frecuentes de dominio/headers) | Acumulador del día / cuotas altas con margen bajo |

---

## 3. Cómo muestran las cuotas (guía técnica para Etapa 2)

En casi todas las casas modernas de Perú las páginas son **SPA (React/Angular)**: el HTML inicial viene vacío y las cuotas llegan en **JSON** por peticiones HTTP (pre-partido) o **WebSockets / SSE** (en vivo). No conviene raspar HTML; conviene leer los endpoints JSON que usa el navegador.

### A. Altenar (Apuesta Total, Atlantic City y otros)
- **Estructura típica:** Jerarquía `Sport -> Category (país/liga) -> Event -> Markets -> Outcomes (id, name, price, active)`.
- **Endpoints comunes:** Rutas tipo `.../GetSports`, `.../GetEvents`, `.../GetEventMarkets` (a través del gateway del operador o dominio de Altenar).
- **Detalles clave:** Suele pedir headers específicos del operador (por ejemplo `Origin`, `Referer` o `X-Tenant` / clave de integración visible en el bundle JS). Las cuotas vienen en decimal directamente.

### B. Kambi (Olimpo.bet y otros)
- **Estructura típica:** Endpoints JSON muy limpios bajo `.../bettingoffer/` (`navigation.json`, `listView/{deporte}/{pais}/{liga}.json`, `event/{eventId}.json`).
- **Respuesta:** Separa `event` (nombre, `englishName`, hora de inicio, `path` con deporte/país/liga) y `betOffers` (mercados con `criterion` y `outcomes` con `oddsDecimal` y `status: "OPEN"`).
- **Ventaja:** Usar `englishName` facilita muchísimo la Etapa 3 (unir partidos entre casas sin confundirse por traducciones).
- **Cuidado:** Kambi filtra por código de operador y geolocalización (desde la PC de Jeremy en Perú no debería haber problema para casas `.pe`).

### C. Betsson Group (Betsson, Betsafe, Inkabet)
- **Ventaja:** Al compartir infraestructura del grupo Betsson, entender una facilita leer las otras dos.
- **Nota:** Entre Betsson y Betsafe las cuotas suelen ser muy parecidas o idénticas (no suelen dar surebets entre sí), pero sí generan muy buenas surebets contra Altenar, Kambi, Betano o VirtualSoft.

### D. Betano (Kaizen Gaming)
- **Ventaja:** Muy importante incluirla porque sus **SuperCuotas (0% comisión)** crean surebets frecuentes contra otras casas peruanas que tienen cuotas ligeramente movidas.
- **Cuidado:** Puede tener Cloudflare o controles de sesión/headers; conviene revisar si los endpoints pre-partido responden directo con headers normales de navegador.

### E. BetConstruct (operadores marca blanca)
- **Estructura típica:** Usa una API estilo WebSocket ("Swarm") muy conocida donde se envía un comando JSON de suscripción por deporte/competencia y devuelve eventos y mercados en tiempo real.

### F. Bet365
- **Recomendación:** Dejarla para el final. Su protocolo propietario y defensas antibot consumen mucho tiempo de mantenimiento, aunque como casa manual para que los primos revisen cuotas o aprovechen *Aumento de Apuesta* es excelente.

---

## 4. Potenciadores (Etapa 5 — rama muy rentable)

Los potenciadores son cuotas infladas por marketing donde la casa regala margen (o paga por encima de la probabilidad real). Al cubrir el resto de resultados en otra casa, suelen dar surebets de **3% a 15%+** sin ser "error de cuota" (por lo que no las anulan por error palpable).

### Los mejores en Perú para vigilar primero
1. **Betano — SuperCuotas (`SC`):**
   - Eliminan el margen (0% comisión) en el mercado **1X2 pre-partido** de partidos grandes cada día.
   - Al estar en 1X2 estándar, son muy fáciles de cruzar con Apuesta Total, Betsson, Inkabet, Olimpo o DoradoBet.
   - **Reglas a mostrar al usuario:** Solo pre-partido; no combinable con otras promos ni pago anticipado.
2. **Apuesta Total — Cuota Aumentada (rayo verde):**
   - Aparecen marcadas con ícono de rayo verde en partidos destacados.
   - Suelen estar en un mercado/bloque fácil de ubicar en el feed de Altenar.
3. **Betsson / Betsafe — Cuotas Mejoradas (flecha naranja):**
   - Tienen una sección propia en el menú lateral. Fácil de vigilar con un lector específico de esa categoría.
4. **Bet365 — Aumento de Apuesta (flechas verdes):**
   - Muy rentables, sobre todo en mercados simples o favoritos; los primos pueden meterlas manualmente en la calculadora con el switch **"Potenciador"** activado.

### Reglas críticas que la app debe recordar con potenciadores
- Casi todos tienen **tope máximo de apuesta** (por ejemplo S/ 50, S/ 100 o S/ 200). Por eso el **modo "Fijo"** de la calculadora es ideal: pones el tope del potenciador como monto fijo y el servidor calcula cuánto cubrir en las otras casas.
- Cada cuenta debe ser de una persona real distinta (nunca multicuentas).
- Verificar siempre que el mercado coincida exactamente (ej. "90 minutos" vs "clasifica", "incluye prórroga" en básquet).

---

## 5. Orden recomendado para la Etapa 2 (lectores de cuotas)

Para conseguir surebets reales lo más rápido posible con el menor esfuerzo de mantenimiento:
1. **Primero — Kambi (Olimpo.bet) + Altenar (Apuesta Total / Atlantic City):** Dos motores distintos con APIs JSON relativamente limpias. Ya con 2 plataformas distintas puedes empezar a probar la unión de partidos (Etapa 3) y el buscador (Etapa 4).
2. **Segundo — Betano (Kaizen) + Betsson/Inkabet:** Agregan gran liquidez local y las mejores fuentes de **potenciadores** (`SuperCuotas` y `Cuotas Mejoradas`).
3. **Tercero — VirtualSoft (DoradoBet) y Te Apuesto:** Amplían cobertura especialmente en fútbol peruano (Liga 1) y sudamericano, donde las casas suelen discrepar más en cuotas.
4. **Opcional / después:** Coolbet, Meridianbet, 1xBet y Bet365 (esta última solo si realmente hace falta automatizarla, por la dificultad técnica).
