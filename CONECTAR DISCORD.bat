@echo off
title Conectar Discord
cd /d "%~dp0"
if not exist datos mkdir datos
python servidor/avisos.py preparar >nul
echo Pega cada enlace despues del signo = de su canal, guarda y cierra el Bloc de notas.
start /wait notepad datos\discord.txt
python servidor/avisos.py prueba
pause
