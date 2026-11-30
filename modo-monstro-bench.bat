@echo off
title Modo Monstro Bench - Ryzen 5 4600H (60W/68W 95C + CPU-Z High)
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\xfalc\Scripts\Energia\modo-monstro-bench.ps1"
echo.
pause
