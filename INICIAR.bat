@echo off
title Surebets
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File servidor/ventanas.ps1 cerrar >nul 2>&1
start "" pythonw "%~dp0servidor\guardian.py"
:otra
cls
python servidor/buscador.py
timeout /t 5 >nul
goto otra
