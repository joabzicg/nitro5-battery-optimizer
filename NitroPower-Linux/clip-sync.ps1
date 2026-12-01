# clip-sync.ps1 - Windows side of clip-sync (shared clipboard with the Ubuntu laptop over Tailscale).
# Ctrl+C here, Ctrl+V there (and back): text, images, files and folders.
#
# Install once (copies itself to %LOCALAPPDATA%\clip-sync and starts hidden with Windows):
#   powershell -NoProfile -ExecutionPolicy Bypass -File clip-sync.ps1 -Install
param([switch]$Install)

$ServerIP = '__SERVER_IP__'
$Port = __PORT__
$Token = '__TOKEN__'
$Version = '__VERSION__'
$MaxFiles = 2GB
$AppDir = Join-Path $env:LOCALAPPDATA 'clip-sync'
$LogFile = Join-Path $AppDir 'clip-sync.log'
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null

if ($Install) {
    $dst = Join-Path $AppDir 'clip-sync.ps1'
    if ($PSCommandPath -ne $dst) { Copy-Item -LiteralPath $PSCommandPath -Destination $dst -Force }
    $vbs = Join-Path ([Environment]::GetFolderPath('Startup')) 'clip-sync.vbs'
    $cmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "' + $dst + '"'
    Set-Content -Path $vbs -Encoding ASCII -Value ('CreateObject("WScript.Shell").Run "' + $cmd.Replace('"', '""') + '", 0, False')
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
        Where-Object { $_.CommandLine -like '*clip-sync.ps1*' -and $_.CommandLine -notlike '*-Install*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Process wscript.exe -ArgumentList ('"' + $vbs + '"')
    Write-Host 'clip-sync instalado e rodando (inicia sozinho com o Windows).'
    return
}

# One instance only: older copies (including pre-update versions) are stopped.
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
    Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*clip-sync.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Add-Type -AssemblyName System.Windows.Forms, System.Drawing, System.IO.Compression, System.IO.Compression.FileSystem
Add-Type -Namespace ClipSync -Name Native -MemberDefinition '[DllImport("user32.dll")] public static extern uint GetClipboardSequenceNumber();'

$script:netStream = $null

function Log($m) {
    try { Add-Content -Path $LogFile -Value ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) } catch {}
    # Mirror to the Ubuntu journal so problems on this side are visible there too
    if ($script:netStream) { try { Send-Frame $script:netStream @{ type = 'log'; msg = [string]$m } } catch {} }
}

function Read-Exact($stream, [long]$n) {
    $buf = New-Object byte[] $n
    $off = 0
    while ($off -lt $n) {
        $r = $stream.Read($buf, $off, [int][Math]::Min($n - $off, 1048576))
        if ($r -le 0) { throw 'conexao fechada' }
        $off += $r
    }
    return , $buf
}

function Send-Frame($stream, $header, [byte[]]$payload, [string]$file) {
    if ($file) { $size = (Get-Item -LiteralPath $file).Length }
    elseif ($payload) { $size = $payload.Length }
    else { $size = 0 }
    $header['size'] = $size
    $h = [Text.Encoding]::UTF8.GetBytes(($header | ConvertTo-Json -Compress))
    $len = [BitConverter]::GetBytes([uint32]$h.Length)
    [Array]::Reverse($len)
    $stream.Write($len, 0, 4)
    $stream.Write($h, 0, $h.Length)
    if ($file) {
        $fs = [IO.File]::OpenRead($file)
        try { $fs.CopyTo($stream) } finally { $fs.Dispose() }
    } elseif ($size) {
        $stream.Write($payload, 0, $payload.Length)
    }
    $stream.Flush()
}

function Set-Clip([scriptblock]$sb) {
    for ($i = 0; $i -lt 10; $i++) {
        try { & $sb; return } catch { Start-Sleep -Milliseconds 60 }
    }
    Log 'nao consegui escrever na area de transferencia'
}

function Get-LocalClip {
    $do = [Windows.Forms.Clipboard]::GetDataObject()
    if ($null -eq $do) { return $null }
    if ($do.GetDataPresent([Windows.Forms.DataFormats]::FileDrop)) {
        return @{ kind = 'files'; paths = [string[]]$do.GetData([Windows.Forms.DataFormats]::FileDrop) }
    }
    $hasImg = $do.GetDataPresent('PNG') -or $do.GetDataPresent([Windows.Forms.DataFormats]::Bitmap)
    $text = $null
    if ($do.GetDataPresent([Windows.Forms.DataFormats]::UnicodeText)) {
        $text = [string]$do.GetData([Windows.Forms.DataFormats]::UnicodeText)
    }
    # Text first (Excel/Word cells also carry a picture); "copy image" in a browser carries the URL as text.
    $urlOnly = $text -and ($text.Trim() -notmatch "`n") -and ($text.Trim() -match '^https?://')
    if ($text -and -not ($hasImg -and $urlOnly)) { return @{ kind = 'text'; text = $text } }
    if ($hasImg) {
        if ($do.GetDataPresent('PNG')) {
            $ms = $do.GetData('PNG')
            if ($ms -is [IO.MemoryStream]) { return @{ kind = 'image'; data = $ms.ToArray() } }
        }
        $img = [Windows.Forms.Clipboard]::GetImage()
        if ($img) {
            $ms = New-Object IO.MemoryStream
            $img.Save($ms, [Drawing.Imaging.ImageFormat]::Png)
            return @{ kind = 'image'; data = $ms.ToArray() }
        }
    }
    return $null
}

function New-ClipZip([string[]]$paths) {
    $total = 0
    foreach ($p in $paths) {
        if (Test-Path -LiteralPath $p -PathType Container) {
            $total += [long](Get-ChildItem -LiteralPath $p -Recurse -File -Force | Measure-Object Length -Sum).Sum
        } else {
            $total += (Get-Item -LiteralPath $p).Length
        }
    }
    if ($total -gt $MaxFiles) { throw ('{0:N0} MB passa do limite de 2 GB' -f ($total / 1MB)) }
    $zip = Join-Path $env:TEMP ('clip-sync-' + [guid]::NewGuid().ToString('N') + '.zip')
    $za = [IO.Compression.ZipFile]::Open($zip, 'Create')
    try {
        foreach ($p in $paths) {
            $base = Split-Path -Leaf $p
            if (Test-Path -LiteralPath $p -PathType Container) {
                $root = (Get-Item -LiteralPath $p).FullName.TrimEnd('\')
                $null = $za.CreateEntry($base + '/')
                foreach ($f in Get-ChildItem -LiteralPath $p -Recurse -Force) {
                    $rel = $base + '/' + $f.FullName.Substring($root.Length + 1).Replace('\', '/')
                    if ($f.PSIsContainer) { $null = $za.CreateEntry($rel + '/') }
                    else { $null = [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($za, $f.FullName, $rel, 'NoCompression') }
                }
            } else {
                $null = [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($za, $p, $base, 'NoCompression')
            }
        }
    } finally { $za.Dispose() }
    return @{ zip = $zip; names = @($paths | ForEach-Object { Split-Path -Leaf $_ }) }
}

function Send-Local($stream) {
    $c = $null
    for ($i = 0; $i -lt 5 -and -not $c; $i++) {
        try { $c = Get-LocalClip } catch { Start-Sleep -Milliseconds 60 }
    }
    if (-not $c) { return }
    switch ($c.kind) {
        'text' {
            Send-Frame $stream @{ type = 'text' } ([Text.Encoding]::UTF8.GetBytes([string]$c.text))
            Log ('-> Ubuntu: texto ({0} caracteres)' -f $c.text.Length)
        }
        'image' {
            Send-Frame $stream @{ type = 'image' } $c.data
            Log ('-> Ubuntu: imagem ({0} KB)' -f [int]($c.data.Length / 1KB))
        }
        'files' {
            try { $z = New-ClipZip $c.paths } catch { Log "arquivos nao enviados: $_"; return }
            try { Send-Frame $stream @{ type = 'files'; names = $z.names } $null $z.zip }
            finally { Remove-Item -LiteralPath $z.zip -Force -ErrorAction SilentlyContinue }
            Log ('-> Ubuntu: arquivos ' + ($z.names -join ', '))
        }
    }
}

function Receive-One($stream) {
    $lb = Read-Exact $stream 4
    [Array]::Reverse($lb)
    $hl = [BitConverter]::ToUInt32($lb, 0)
    $hdr = [Text.Encoding]::UTF8.GetString((Read-Exact $stream $hl)) | ConvertFrom-Json
    $size = [long]$hdr.size
    switch ($hdr.type) {
        'text' {
            $t = [Text.Encoding]::UTF8.GetString((Read-Exact $stream $size)) -replace "(?<!`r)`n", "`r`n"
            if ($t) { Set-Clip { [Windows.Forms.Clipboard]::SetText($t) } }
            Log ('<- Ubuntu: texto ({0} caracteres)' -f $t.Length)
        }
        'image' {
            $png = Read-Exact $stream $size
            $img = [Drawing.Image]::FromStream((New-Object IO.MemoryStream(, $png)))
            $do = New-Object Windows.Forms.DataObject
            $do.SetImage($img)
            $do.SetData('PNG', $false, (New-Object IO.MemoryStream(, $png)))
            Set-Clip { [Windows.Forms.Clipboard]::SetDataObject($do, $true) }
            Log ('<- Ubuntu: imagem ({0} KB)' -f [int]($png.Length / 1KB))
        }
        'files' {
            $recvRoot = Join-Path $env:TEMP 'clip-sync'
            Get-ChildItem -LiteralPath $recvRoot -Directory -ErrorAction SilentlyContinue |
                Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-3) } |
                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
            $zip = Join-Path $env:TEMP ('clip-sync-in-' + [guid]::NewGuid().ToString('N') + '.zip')
            $fs = [IO.File]::Create($zip)
            try {
                $left = $size
                $buf = New-Object byte[] 1048576
                while ($left -gt 0) {
                    $r = $stream.Read($buf, 0, [int][Math]::Min($left, $buf.Length))
                    if ($r -le 0) { throw 'conexao fechada no meio do arquivo' }
                    $fs.Write($buf, 0, $r)
                    $left -= $r
                }
            } finally { $fs.Dispose() }
            $dest = Join-Path $recvRoot (Get-Date -Format 'yyyyMMdd-HHmmss')
            New-Item -ItemType Directory -Force -Path $dest | Out-Null
            try { [IO.Compression.ZipFile]::ExtractToDirectory($zip, $dest) } finally { Remove-Item -LiteralPath $zip -Force }
            $col = New-Object Collections.Specialized.StringCollection
            foreach ($n in @($hdr.names)) {
                $p = Join-Path $dest $n
                if ($n -and (Test-Path -LiteralPath $p)) { [void]$col.Add($p) }
            }
            if ($col.Count) { Set-Clip { [Windows.Forms.Clipboard]::SetFileDropList($col) } }
            Log ('<- Ubuntu: arquivos ' + (@($hdr.names) -join ', '))
        }
        'update' {
            # New version pushed by the Ubuntu side: replace the installed copy and restart through the startup launcher
            $code = Read-Exact $stream $size
            [IO.File]::WriteAllBytes((Join-Path $AppDir 'clip-sync.ps1'), $code)
            Log ('atualizando para a versao ' + $hdr.version)
            Start-Process wscript.exe -ArgumentList ('"' + (Join-Path ([Environment]::GetFolderPath('Startup')) 'clip-sync.vbs') + '"')
            [Environment]::Exit(0)
        }
        default { if ($size) { $null = Read-Exact $stream $size } }
    }
    $script:lastSeq = [ClipSync.Native]::GetClipboardSequenceNumber()
}

Log 'clip-sync iniciado'
while ($true) {
    $client = $null
    try {
        $client = New-Object Net.Sockets.TcpClient
        $client.Connect($ServerIP, $Port)
        $client.Client.SetSocketOption([Net.Sockets.SocketOptionLevel]::Socket, [Net.Sockets.SocketOptionName]::KeepAlive, $true)
        $client.ReceiveTimeout = 30000  # a stalled transfer must not freeze the loop forever
        $stream = $client.GetStream()
        Send-Frame $stream @{ type = 'hello'; token = $Token; host = $env:COMPUTERNAME; version = $Version }
        $script:netStream = $stream
        Log "conectado no Ubuntu ($ServerIP)"
        $script:lastSeq = [ClipSync.Native]::GetClipboardSequenceNumber()
        $lastPing = Get-Date
        while ($true) {
            while ($stream.DataAvailable) { Receive-One $stream }
            $seq = [ClipSync.Native]::GetClipboardSequenceNumber()
            if ($seq -ne $script:lastSeq) {
                Start-Sleep -Milliseconds 80
                Send-Local $stream
                $script:lastSeq = [ClipSync.Native]::GetClipboardSequenceNumber()
            }
            if (((Get-Date) - $lastPing).TotalSeconds -gt 20) {
                Send-Frame $stream @{ type = 'ping' }
                $lastPing = Get-Date
            }
            Start-Sleep -Milliseconds 200
        }
    } catch {
        $script:netStream = $null
        Log ('desconectado: ' + $_.Exception.Message)
    } finally {
        $script:netStream = $null
        if ($client) { $client.Close() }
    }
    Start-Sleep -Seconds 3
}
