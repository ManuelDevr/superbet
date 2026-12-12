#!/bin/sh
# Arranque en la nube. Las claves no van en el código: llegan como variables de Dokploy
# y aquí se escriben en /datos, donde el servidor las busca (igual que datos/ en la PC).
set -e
mkdir -p "$SUREBETS_DATOS"

# DISCORD: una línea por canal, separadas por ";"  ->  futbol = https://...; basquet = https://...
if [ -n "$DISCORD" ]; then
  printf '%s\n' "$DISCORD" | tr ';' '\n' | sed 's/^ *//' > "$SUREBETS_DATOS/discord.txt"
fi
if [ -n "$TELEGRAM" ]; then
  printf '%s\n' "$TELEGRAM" > "$SUREBETS_DATOS/telegram.txt"
fi
# LLAVE: la misma llave-lector.txt de la PC, para que la extensión o la consola puedan mandar/leer
if [ -n "$LLAVE" ]; then
  printf '%s' "$LLAVE" > "$SUREBETS_DATOS/llave-lector.txt"
fi

exec python servidor/servidor.py
