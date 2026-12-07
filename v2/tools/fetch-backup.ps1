# Unduh cadangan database Vesper terbaru dari VPS ke mesin ini (Tahap 18a) - salinan di luar VPS.
#   powershell -File v2\tools\fetch-backup.ps1 -Server <alias-ssh> [-Dest D:\cadangan\vesper]
# Syarat: user SSH Anda anggota grup vesper (install.sh --admin-user <user>) sehingga boleh membaca /var/lib/vesper/backup.
param(
    [Parameter(Mandatory = $true)][string]$Server,
    [string]$Dest = (Join-Path $env:USERPROFILE 'vesper-cadangan')
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $Dest | Out-Null
$latest = (ssh $Server 'ls -1t /var/lib/vesper/backup/vesper-*.db.gz 2>/dev/null | head -1').Trim()
if (-not $latest) { throw 'tidak ada cadangan di server (atau user SSH bukan anggota grup vesper)' }
scp "${Server}:$latest" $Dest
if ($LASTEXITCODE -ne 0) { throw 'scp gagal' }
Write-Host "Tersimpan: $(Join-Path $Dest (Split-Path $latest -Leaf))" -ForegroundColor Green
