@echo off
rem Vesper: jalankan lokal (API + web di satu port, http://127.0.0.1:8000). Klik dua kali, atau dari terminal:
rem   Vesper.cmd            Vesper.cmd -Port 8080            Vesper.cmd -Rebuild            Vesper.cmd -Lan
rem Panduan instalasi: README.md di folder ini (Menjalankan di Windows).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\run.ps1" %*
if errorlevel 1 pause
