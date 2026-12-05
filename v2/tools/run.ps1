# Jalankan Vesper untuk dipakai (Tahap 13a): satu perintah, satu port. FastAPI menyajikan API (/api) dan build web (/).
# Pemakaian (dari mana saja; atau klik dua kali v2\Vesper.cmd):
#   powershell -File v2\tools\run.ps1               # http://127.0.0.1:8000, buka browser
#   powershell -File v2\tools\run.ps1 -Port 8080    # port lain
#   powershell -File v2\tools\run.ps1 -Rebuild      # paksa build ulang web
#   powershell -File v2\tools\run.ps1 -Lan          # bisa dibuka perangkat lain di jaringan yang sama
# Pertama kali: memasang Python 3.13 + paket engine (uv) dan paket web (npm), lalu membangun web (~1-2 menit).
# Berikutnya: build web hanya diulang bila kode web atau berkas kasus berubah. Ctrl+C untuk berhenti.
# Untuk mengembangkan (hot reload): tools\dev.ps1.
param(
    [int]$Port = 8000,
    [switch]$Rebuild,
    [switch]$NoBrowser,
    [switch]$Lan
)

$ErrorActionPreference = 'Stop'
$v2 = Split-Path -Parent $PSScriptRoot

function Test-PortBusy([int]$P) {
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect('127.0.0.1', $P)
        $c.Close()
        return $true
    } catch {
        return $false
    }
}

function Assert-Command([string]$Name, [string]$Hint) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) { throw "'$Name' tidak ditemukan di PATH. $Hint" }
}

# Build web perlu diulang? (index.html build lebih tua dari kode web, konfigurasi, atau berkas kasus yang dibundel)
function Test-WebStale {
    $index = Join-Path $v2 'web\dist\index.html'
    if (-not (Test-Path $index)) { return $true }
    $built = (Get-Item $index).LastWriteTimeUtc
    $sources = @(
        Get-ChildItem (Join-Path $v2 'web\src') -Recurse -File
        Get-ChildItem (Join-Path $v2 'web\public') -Recurse -File -ErrorAction SilentlyContinue
        Get-ChildItem (Join-Path $v2 'cases') -Filter '*.json' -File
        Get-Item (Join-Path $v2 'web\index.html'), (Join-Path $v2 'web\package.json'), (Join-Path $v2 'web\vite.config.ts')
    )
    return [bool]($sources | Where-Object { $_.LastWriteTimeUtc -gt $built } | Select-Object -First 1)
}

Assert-Command 'uv' 'Pasang uv: https://docs.astral.sh/uv/ (lihat v2\README.md, bagian Menjalankan di Windows).'
if (Test-PortBusy $Port) { throw "Port $Port sudah dipakai (Vesper lain atau dev server?). Coba -Port 8080." }

Push-Location $v2
try {
    if (-not (Test-Path 'engine\.venv')) {
        Write-Host '== Memasang engine (uv sync, pertama kali)' -ForegroundColor Cyan
        uv sync --project engine
        if ($LASTEXITCODE) { throw 'uv sync gagal (lihat pesan di atas).' }
    }
    if ($Rebuild -or (Test-WebStale)) {
        Assert-Command 'npm' 'Pasang Node.js LTS: https://nodejs.org (lihat v2\README.md).'
        if (-not (Test-Path 'web\node_modules')) {
            Write-Host '== Memasang paket web (npm ci, pertama kali)' -ForegroundColor Cyan
            npm --prefix web ci
            if ($LASTEXITCODE) { throw 'npm ci gagal (lihat pesan di atas).' }
        }
        Write-Host '== Membangun web (vite build)' -ForegroundColor Cyan
        npm --prefix web run build
        if ($LASTEXITCODE) { throw 'Build web gagal (lihat pesan di atas).' }
    }

    $bind = if ($Lan) { '0.0.0.0' } else { '127.0.0.1' }
    $url = "http://127.0.0.1:$Port/"
    Write-Host ''
    Write-Host "== Vesper  $url   (API: ${url}docs - Ctrl+C untuk berhenti)" -ForegroundColor Green
    if ($Lan) {
        $ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
               Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } | Select-Object -First 1).IPAddress
        if ($ip) { Write-Host "   jaringan: http://${ip}:$Port/ (izinkan di Windows Firewall bila diminta)" -ForegroundColor Green }
    }
    if (-not $NoBrowser) {
        # buka browser setelah server siap, tanpa menahan jendela ini
        Start-Job -ScriptBlock {
            param($u, $p)
            for ($i = 0; $i -lt 120; $i++) {
                try { $c = New-Object System.Net.Sockets.TcpClient; $c.Connect('127.0.0.1', $p); $c.Close(); Start-Process $u; return } catch { Start-Sleep -Milliseconds 500 }
            }
        } -ArgumentList $url, $Port | Out-Null
    }
    uv run --project engine uvicorn tpt_api.app:app --host $bind --port $Port --log-level warning
}
finally {
    Get-Job | Remove-Job -Force -ErrorAction SilentlyContinue
    Pop-Location
}
