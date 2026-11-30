# Vigia de audio INSTANTANEO v2:
# - 0% CPU em idle (bloqueado em AutoResetEvent, zero polling)
# - Ao chegar o 1o glitch, micro-flusher ETW drena a cada 150ms
# - Ao bater 3 glitches em 500ms, executa SoftReset.RunFast (~3-8 ms, imperceptivel!)
# - Se ainda pipocar apos 1.5s, usa SoftReset.Run completo (troca de taxa 25ms)
# Log: %LOCALAPPDATA%\Energia\vigia-audio.log
$Gatilho   = 3     # glitches na janela para disparar
$JanelaMs  = 500   # janela deslizante em ms
$Intervalo = 4     # cooldown minimo (s) entre destravoes

$dir = $PSScriptRoot
$logDir = Join-Path $env:LOCALAPPDATA 'Energia'; New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'vigia-audio.log'
function Log($m) {
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 512KB) { Move-Item $log "$log.old" -Force }
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss.fff')  $m" | Out-File -Append -Encoding utf8 $log
}

Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -match 'vigia-audio\.ps1' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
[System.Diagnostics.Process]::GetCurrentProcess().PriorityClass = 'High'
Add-Type -Path "$dir\GlitchWatch.cs"
Add-Type -Path "$dir\SoftReset.cs"

[GlitchWatch]::TriggerCount = $Gatilho
[GlitchWatch]::WindowMs = $JanelaMs

function Start-Sessao {
    logman stop AudioGlitchVigia -ets 2>$null | Out-Null
    logman start AudioGlitchVigia -ets -rt -bs 4 -nb 2 8 -ft 1 -p '{553ca39b-c608-566d-18ae-7b9a03a39acd}' 0xffffffffffffffff 5 2>$null | Out-Null
    if ([GlitchWatch]::Start('AudioGlitchVigia')) { Log "escutando glitches (instantaneo v2: ${Gatilho} em ${JanelaMs}ms + fast reset)" } else { Log "erro ao escutar: $([GlitchWatch]::Error)" }
}

function Set-AudioDgHigh {
    Get-Process -Name 'audiodg' -ErrorAction SilentlyContinue | ForEach-Object {
        try { if ($_.PriorityClass -ne 'High') { $_.PriorityClass = 'High' } } catch {}
    }
}

Log 'vigia iniciado (instantaneo v2)'
Set-AudioDgHigh
Start-Sessao
$ultimo = [datetime]::MinValue
$consecutivos = 0

while ($true) {
    $disparou = [GlitchWatch]::WaitTrigger(60000)

    if ($disparou) {
        $agora = Get-Date
        $burst = [GlitchWatch]::LastBurst
        $dt = ($agora - $ultimo).TotalSeconds
        if ($dt -ge $Intervalo) {
            try {
                $t0 = [System.Diagnostics.Stopwatch]::StartNew()
                $id = [SoftReset]::DefaultId()
                # Se ja deu fast reset ha menos de 12s e voltou, usa Run completo; senao usa RunFast (~3-8ms)
                if ($dt -lt 12 -and $consecutivos -ge 1) {
                    $r = [SoftReset]::Run($id)
                    $consecutivos = 0
                } else {
                    $r = [SoftReset]::RunFast($id)
                    $consecutivos = 1
                }
                $t0.Stop()
                Log "PIPOCO ($burst/${JanelaMs}ms, tipo $([GlitchWatch]::LastType)) -> $r em $($t0.ElapsedMilliseconds)ms"
            } catch { Log "erro no destravao: $_" }
            $ultimo = Get-Date
            Start-Sleep -Milliseconds 350
            [GlitchWatch]::ResetWindow()
        } else {
            [GlitchWatch]::ResetWindow()
        }
    } else {
        $consecutivos = 0
        Set-AudioDgHigh
        $vivo = (logman query AudioGlitchVigia -ets 2>$null | Out-String) -match 'Executando|Em execu|Running'
        if (-not $vivo -or [GlitchWatch]::Error) { Log "escuta caiu ($([GlitchWatch]::Error)), religando"; [GlitchWatch]::Error = ''; Start-Sessao }
    }
}
