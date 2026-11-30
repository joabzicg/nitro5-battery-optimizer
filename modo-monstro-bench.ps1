$ErrorActionPreference = 'SilentlyContinue'
$ryzenAdj = 'C:\Users\xfalc\Scripts\Energia\ryzenadj\ryzenadj.exe'
$logPath  = 'C:\Users\xfalc\Scripts\Energia\modo-monstro-bench.log'

$sb = [System.Text.StringBuilder]::new()
function Log([string]$s) {
    Write-Host $s
    [void]$sb.AppendLine($s)
}

Log "=== MODO MONSTRO BENCH (4600H AC MAX SAFE) - $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ==="
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Log "ERRO: rode via modo-monstro-bench.bat (Administrador)."
    $sb.ToString() | Set-Content -Path $logPath -Encoding UTF8
    exit 1
}

# 1. Libera todos os limites SMU seguros para o 4600H na tomada (TjMax AMD = 105C, teto seguro 95C)
Log "`n[1/4] Aplicando SMU Maximo Seguro (60W STAPM / 68W Fast / 80A TDC / 120A EDC / 95C)..."
$out = & $ryzenAdj `
    --stapm-limit=60000 `
    --fast-limit=68000 `
    --slow-limit=60000 `
    --apu-slow-limit=60000 `
    --vrm-current=80000 `
    --vrmmax-current=120000 `
    --vrmsoc-current=28000 `
    --vrmsocmax-current=40000 `
    --tctl-temp=95 `
    --stapm-time=500 `
    --slow-time=10 `
    --max-performance 2>&1 | Out-String
Log $out.Trim()

# 2. Confirma se o silicio Renoir aceita Curve Optimizer (apenas teste informativo seguro)
Log "`n[2/4] Testando se o silicio 4600H (Renoir) aceita Curve Optimizer (--set-coall=0)..."
$coOut = & $ryzenAdj --set-coall=0 2>&1 | Out-String
Log $coOut.Trim()

# 3. Dump SMU atual
Log "`n[3/4] Tabela SMU aplicada:"
$info = & $ryzenAdj --info 2>&1 | Out-String
$info -split "`r?`n" | Where-Object { $_ -match 'STAPM|PPT LIMIT|TDC LIMIT|EDC LIMIT|THM |CCLK' } | ForEach-Object { Log $_.TrimEnd() }

# 4. Abre NitroSense (para colocar ventoinhas no Maximo) e CPU-Z em prioridade ALTA
Log "`n[4/4] Abrindo NitroSense e CPU-Z (prioridade ALTA)..."
Start-Process 'explorer.exe' 'shell:AppsFolder\AcerIncorporated.NitroSenseV31_48frkmn4z8aw4!App'
$cpuzPath = 'C:\Program Files\CPUID\CPU-Z\cpuz.exe'
$existing = Get-Process -Name 'cpuz' -ErrorAction SilentlyContinue
if (-not $existing -and (Test-Path $cpuzPath)) {
    Start-Process -FilePath $cpuzPath
    Start-Sleep -Seconds 3
    $existing = Get-Process -Name 'cpuz' -ErrorAction SilentlyContinue
}
if ($existing) {
    foreach ($p in $existing) {
        $p.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::High
        Log "CPU-Z PID=$($p.Id) colocado em prioridade HIGH!"
    }
}

Log "`n>>> AGORA: No NitroSense, coloque Ventoinhas = MAXIMO (e CoolBoost ON) e clique em Bench CPU no CPU-Z!"
Log ">>> (Quando o teste acabar, o auto-energia.ps1 volta pro perfil normal na proxima reinicializacao ou se preferir deixamos esse teto na tomada.)"
$sb.ToString() | Set-Content -Path $logPath -Encoding UTF8
