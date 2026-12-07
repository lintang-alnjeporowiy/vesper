# Buat arsip rilis Vesper untuk VPS (Tahap 18a, SPEC par.9.6). Satu perintah dari mesin dev:
#   powershell -File v2\tools\release.ps1            # cek lengkap (check.ps1, termasuk build web) lalu kemas
#   powershell -File v2\tools\release.ps1 -SkipCheck # hanya build web lalu kemas (lebih cepat)
# Hasil: v2\release\vesper-<yyyyMMdd-HHmm>-<commit>.tar.gz berisi engine (src, tests, pyproject, uv.lock), web\dist,
# cases, deploy, README.md (panduan deploy), VERSION. Build web TIDAK dilakukan di VPS (RAM 1 GB). Salin ke server: lihat v2\README.md (Deploy).
param([switch]$SkipCheck)

$ErrorActionPreference = 'Stop'
$v2 = Split-Path -Parent $PSScriptRoot
Push-Location $v2
try {
    $commit = (git rev-parse --short HEAD).Trim()
    $dirty = (git status --porcelain -- .) -ne $null
    if ($dirty) { Write-Warning 'Ada perubahan belum di-commit di v2/ - rilis diberi akhiran -dirty.' }
    $ver = (Get-Date -Format 'yyyyMMdd-HHmm') + '-' + $commit + $(if ($dirty) { '-dirty' } else { '' })

    if ($SkipCheck) {
        Write-Host '==> build web' -ForegroundColor Cyan
        npm --prefix web run build
        if ($LASTEXITCODE -ne 0) { throw 'build web gagal' }
    } else {
        Write-Host '==> check.ps1 (ruff, pytest, tsc, oxlint, build web)' -ForegroundColor Cyan
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'check.ps1')
        if ($LASTEXITCODE -ne 0) { throw 'check.ps1 gagal - rilis dibatalkan' }
    }
    if (-not (Test-Path 'web\dist\index.html')) { throw 'web\dist\index.html tidak ada' }

    $outDir = Join-Path $v2 'release'
    $stage = Join-Path $outDir "stage\vesper-$ver"
    if (Test-Path (Join-Path $outDir 'stage')) { Remove-Item -Recurse -Force (Join-Path $outDir 'stage') }
    New-Item -ItemType Directory -Force $stage | Out-Null

    Write-Host "==> kemas vesper-$ver" -ForegroundColor Cyan
    New-Item -ItemType Directory -Force (Join-Path $stage 'engine'), (Join-Path $stage 'web') | Out-Null
    foreach ($f in 'pyproject.toml', 'uv.lock', 'README.md') { Copy-Item (Join-Path 'engine' $f) (Join-Path $stage 'engine') }
    foreach ($d in 'src', 'tests') {
        robocopy (Join-Path 'engine' $d) (Join-Path $stage "engine\$d") /E /XD __pycache__ .pytest_cache /XF *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "salin engine\$d gagal" }
    }
    robocopy 'web\dist' (Join-Path $stage 'web\dist') /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'salin web\dist gagal' }
    robocopy 'cases' (Join-Path $stage 'cases') *.json /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'salin cases gagal' }
    robocopy 'deploy' (Join-Path $stage 'deploy') /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw 'salin deploy gagal' }
    $global:LASTEXITCODE = 0

    # skrip shell harus LF (mesin dev Windows bisa menyimpan CRLF bila .gitattributes belum diterapkan)
    Get-ChildItem (Join-Path $stage 'deploy') -Include *.sh, *.service, *.timer, *.conf, *.example -Recurse | ForEach-Object {
        $t = [IO.File]::ReadAllText($_.FullName) -replace "`r`n", "`n"
        [IO.File]::WriteAllText($_.FullName, $t, (New-Object Text.UTF8Encoding $false))
    }
    # panduan deploy ikut di arsip (sesi deploy di mesin lain tidak butuh repo)
    Copy-Item 'README.md' (Join-Path $stage 'README.md')
    $info = "$ver`ncommit $commit`ndibuat $(Get-Date -Format 'yyyy-MM-ddTHH:mm:sszzz')`n"
    [IO.File]::WriteAllText((Join-Path $stage 'VERSION'), $info, (New-Object Text.UTF8Encoding $false))

    $tar = Join-Path $outDir "vesper-$ver.tar.gz"
    tar -czf $tar -C (Join-Path $outDir 'stage') "vesper-$ver"
    if ($LASTEXITCODE -ne 0) { throw 'tar gagal' }
    Remove-Item -Recurse -Force (Join-Path $outDir 'stage')
    $mb = [math]::Round((Get-Item $tar).Length / 1MB, 1)
    Write-Host ''
    Write-Host "Rilis: $tar ($mb MB)" -ForegroundColor Green
    Write-Host 'Salin & pasang (ganti <server> dengan alias SSH Anda):'
    Write-Host "  scp `"$tar`" <server>:/tmp/"
    Write-Host "  ssh <server> `"sudo bash /opt/vesper/current/deploy/update.sh /tmp/vesper-$ver.tar.gz`""
    Write-Host '  (pemasangan pertama: tar -xzf lalu sudo bash vesper-<versi>/deploy/install.sh - lihat README)'
} finally {
    Pop-Location
}
