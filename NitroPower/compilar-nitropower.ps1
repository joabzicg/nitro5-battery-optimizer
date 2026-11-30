# Compila o NitroPower.exe nativo (C# WPF + System Tray + libryzenadj.dll in-process) usando .NET 4.8 do Windows
$ErrorActionPreference = 'Stop'
$base = $PSScriptRoot
$fx   = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319'
$wpf  = "$fx\WPF"
$exe  = Join-Path $base 'NitroPower.exe'

# Copia as DLLs do RyzenAdj (se ja baixadas pelo instalar.ps1 na pasta pai)
$ryDir = Join-Path (Split-Path $base -Parent) 'ryzenadj'
if (Test-Path $ryDir) {
    foreach ($f in @('libryzenadj.dll','WinRing0x64.dll','WinRing0x64.sys','inpoutx64.dll')) {
        $src = Join-Path $ryDir $f
        if (Test-Path $src) { Copy-Item $src -Destination $base -Force }
    }
}

$args = @(
    '/nologo', '/target:winexe', '/optimize+', '/platform:x64',
    "/win32manifest:$base\NitroPower.manifest",
    "/out:$exe",
    "/r:$wpf\PresentationFramework.dll",
    "/r:$wpf\PresentationCore.dll",
    "/r:$wpf\WindowsBase.dll",
    "/r:$fx\System.Xaml.dll",
    "/r:$fx\System.Windows.Forms.dll",
    "/r:$fx\System.Drawing.dll",
    "/r:$fx\System.Management.dll",
    "$base\NitroPower.cs"
)
if (Test-Path (Join-Path $base 'nitropower.ico')) {
    $args = @("/win32icon:$base\nitropower.ico") + $args
}

& "$fx\csc.exe" @args
if ($LASTEXITCODE -ne 0) { throw "Falha ao compilar NitroPower.exe" }
Write-Host "OK: $exe compilado ($([math]::Round((Get-Item $exe).Length/1KB,1)) KB)!" -ForegroundColor Green
