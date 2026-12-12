@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0servidor/ventanas.ps1" cerrar
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*servidor\guardian.py*' -or $_.CommandLine -like '*servidor/servidor.py*' -or $_.CommandLine -like '*servidor\\servidor.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
