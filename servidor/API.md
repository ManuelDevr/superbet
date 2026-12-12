# API (para la app)

La app **no calcula nada**: manda lo escrito y muestra la respuesta. El servidor sirve `app/` en `http://127.0.0.1:8790/` (mismo origen). Arrancar: `python servidor/servidor.py`.
Todo es JSON. Error: `{"error": "texto para mostrar tal cual"}`. Con 401, volver a la pantalla de entrada.
Menos `/api/entrar`, todo lleva `Authorization: Bearer <token>`. Mostrar los textos con `textContent`, nunca `innerHTML`.

- `POST /api/entrar` `{usuario, clave}` → `{token, usuario}` (dura 30 días). 401 mal, 429 muchos intentos.
- `POST /api/salir` → `{ok}`
- `POST /api/calcular` → ver abajo. Con `guardar: true` queda en el historial (solo al tocar "Guardar").
- `GET /api/historial` → `{historial: [{fecha (segundos), resultado}]}`, lo más nuevo primero.
- `GET /api/lista?minimo=0&plata=100` → `{estado, avisos, mirando, vacias, ligas, casas, actualizado, surebets}` (acepta `Authorization: Bearer <token>` o `X-Llave`).

Pedido de calcular:
```json
{"cuotas": [3.04, 4, 4.5], "nombres": ["Arsenal", "Empate", "Real Madrid"],
 "modo": "fijo", "fijo": {"resultado": 0, "monto": 70}, "redondeo": 0.1, "personas": 2, "potenciador": true}
```
`modo` es `"total"` (con `"total": 200`) o `"fijo"` (posición desde 0). `redondeo`: 0, 0.1, 0.5, 1, 5, 10.

Respuesta: `es_surebet`, `porcentaje`, `porcentaje_real` (con redondeo: mostrar este), `total`, `ganancia_minima`, `ganancia_maxima`, `resultados[{nombre, cuota, apostar, cobra, ganancia}]`, `nivel` (`no`, `verde`, `amarillo`, `rojo`, `potenciador`), `mensaje`, `personas[{persona, pone, gana_minimo}]`.

Pedido de calcular, opcional en las peleas: `"empate": {"resultado": 1, "devuelven": [0, 2]}` (si sale el resultado 1, las casas de las apuestas 0 y 2 devuelven la plata). Copiar tal cual el `empate` que trae la fija.

- Las peleas traen el empate como una pata más, en el centro (`patas[].empate: true`), y `empate` en la fija. `patas[].cuenta` (1 o 2): son dos personas.
- Un `1x2` puede venir en 2 patas (gana uno, y el otro con +0.5) cuando eso deja más que las 3 de siempre.
- `patas[].otras`: `[{casa, cuota, url, porcentaje}]`. Otras casas donde esa parte también deja al menos 1 % (cuota normal, dejando igual las demás partes).
