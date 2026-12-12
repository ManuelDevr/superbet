@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0servidor/ventanas.ps1" mostrar
echo Presiona una tecla para volver a esconderlas.
pause >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0servidor/ventanas.ps1" esconder
