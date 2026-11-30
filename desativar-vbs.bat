@echo off
title Desativar VBS + VirtualMachinePlatform (Boost Single/Multi CPU)
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo ==============================================================
echo  DESATIVANDO VBS + CREDENTIAL GUARD + HYPERVISOR (ZEN 2 BOOST)
echo ==============================================================
echo.
echo [1/4] Desabilitando VBS e HVCI no Registro...
reg add "HKLM\SYSTEM\CurrentControlSet\Control\DeviceGuard" /v EnableVirtualizationBasedSecurity /t REG_DWORD /d 0 /f
reg add "HKLM\SYSTEM\CurrentControlSet\Control\DeviceGuard" /v RequirePlatformSecurityFeatures /t REG_DWORD /d 0 /f
reg add "HKLM\SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity" /v Enabled /t REG_DWORD /d 0 /f
reg add "HKLM\SYSTEM\CurrentControlSet\Control\Lsa" /v LsaCfgFlags /t REG_DWORD /d 0 /f

echo.
echo [2/4] Desativando hypervisor no boot (bcdedit)...
bcdedit /set hypervisorlaunchtype off
bcdedit /set vsmlaunchtype Off

echo.
echo [3/4] Desativando recurso VirtualMachinePlatform...
dism /online /disable-feature /featurename:VirtualMachinePlatform /norestart

echo.
echo [4/4] Status atual do bcdedit:
bcdedit /enum {current} | findstr /i "hypervisor vsmlaunch"

echo.
echo ==============================================================
echo  PRONTO! REINICIE O NOTEBOOK para o VBS desligar de verdade.
echo  (Para reverter um dia, basta rodar reativar-vbs.bat)
echo ==============================================================
pause
