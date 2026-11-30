#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Registra o NitroPower.exe nativo (WPF + System Tray) na inicializacao do Windows
    como tarefa elevada (Admin), liberando controle instantaneo de SMU/RyzenAdj sem UAC.
#>
$ErrorActionPreference = 'Stop'
$base = $PSScriptRoot
$exe  = Join-Path $base 'NitroPower.exe'
if (-not (Test-Path $exe)) { throw "NitroPower.exe nao encontrado em $exe" }

# Encerra instancia antiga em Python (tray_app.py) ou NitroPower.exe anterior
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*NitroPower*tray_app.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-Process -Name 'NitroPower' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

$a = New-ScheduledTaskAction -Execute $exe -Argument '--tray' -WorkingDirectory $base
$t = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$p = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName 'NitroPower' -Action $a -Trigger $t -Principal $p -Settings $s -Description 'NitroPower.exe nativo (WPF + bandeja ao vivo + controle fino SMU/energia).' -Force | Out-Null
Start-ScheduledTask -TaskName 'NitroPower'
Write-Host "OK! NitroPower.exe nativo registrado elevado no logon e rodando na bandeja!" -ForegroundColor Green
