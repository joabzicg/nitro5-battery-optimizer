@echo off
title Reativar VBS + VirtualMachinePlatform
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo Reativando VBS + hypervisor + VirtualMachinePlatform...
reg add "HKLM\SYSTEM\CurrentControlSet\Control\DeviceGuard" /v EnableVirtualizationBasedSecurity /t REG_DWORD /d 1 /f
bcdedit /set hypervisorlaunchtype auto
bcdedit /deletevalue vsmlaunchtype 2>nul
dism /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart

echo.
echo Pronto! Reinicie o notebook para reativar.
pause
