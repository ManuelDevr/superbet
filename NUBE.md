# Surebets en la nube (Dokploy)

Es el mismo programa de la PC de Jeremy: lee las casas reales (Betano, Betsson, Stake, 1xBet, Apuesta Total, DoradoBet). **No hay simulador.**

## Montarlo en Dokploy
1. **Create Service → Compose**, con este repo (rama `nube` o `master` cuando se una) y el archivo `docker-compose.yml`.
2. En **Environment** poner (todas opcionales):
   - `DISCORD` = los webhooks, un canal por parte separado por `;`
     ejemplo: `futbol = https://discord.com/api/webhooks/...; basquet = https://discord.com/api/webhooks/...`
     (los mismos de `datos/discord.txt` de la PC de Jeremy)
   - `TELEGRAM` = la clave del bot, si se usa
   - `LLAVE` = el contenido de `datos/llave-lector.txt` de la PC de Jeremy (para que la extensión o la consola le puedan hablar al servidor de la nube)
   - `SUREBETS_TOPE_MINUTO` = pedidos por minuto por IP antes de frenar (240 por defecto)
3. En **Domains**: el dominio que quieran → servicio `surebets`, puerto **8790**, con HTTPS.
4. **Deploy**.

## Usuarios y primer acceso
Las cuentas se guardan en el volumen `surebets-datos`, así que un rebuild o deploy no las borra. Al abrir el dominio por primera vez, la página muestra un formulario para crear el administrador. Después, el administrador puede abrir **Usuarios** para crear cuentas y bloquear accesos. La clave de cada cuenta nueva se muestra una sola vez: guárdala y compártela de forma segura.

Para volver a mostrar el formulario inicial sin borrar historiales ni configuración, elimina únicamente `/datos/usuarios.json` desde la terminal del contenedor en Dokploy:
```sh
rm -f /datos/usuarios.json
```
Esto cierra las sesiones y elimina las cuentas; sus archivos de historial quedan en `/datos/historial`. No borres el volumen `surebets-datos` si quieres conservar los demás datos.

## Revisar que lee las casas
En los **Logs** del contenedor, o entrando a la página. Si alguna casa sale siempre vacía o con 403, puede que bloquee IPs que no son de Perú: en ese caso la PC de Jeremy puede seguir leyendo y mandar las cuotas al servidor con la `LLAVE` (ruta `/api/lecturas`).

## Diferencias con la PC
- Escucha en `0.0.0.0` (variable `SUREBETS_HOST`); en la PC sigue en `127.0.0.1`.
- Lee la IP real detrás del proxy de Dokploy y frena a la que manda demasiados pedidos (429).
- Lo de Windows (dormir, guardián, ventanas) no corre: Docker la reinicia sola si se cae.
- Hora de Perú (`TZ=America/Lima`).
