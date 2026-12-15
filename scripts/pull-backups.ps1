# Daily copy of the VPS dumps onto this PC (README, "Backups"): the newest dump and the first one of each of the
# last 8 days, into backups-vps\ (never into backups\, which the local backup service rotates).
#   powershell -File scripts\pull-backups.ps1            copy now
#   powershell -File scripts\pull-backups.ps1 -Install   also run it every day at 09:00 and at sign-in
# The key ~\.ssh\cinder_backup_pull can only receive this copy (deploy/vps-setup.sh); it cannot log in.
# Where from: BACKUP_PULL_FROM in .env, e.g. backup-pull@43.201.236.74
param([switch]$Install)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

if ($Install) {
  $action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""
  $triggers = @((New-ScheduledTaskTrigger -Daily -At 09:00), (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME))
  # StartWhenAvailable: a run missed while the PC was off happens as soon as it is on
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
  Register-ScheduledTask -TaskName "Cinder bar - copy VPS backups" -Action $action -Trigger $triggers `
    -Settings $settings -Force | Out-Null
  Write-Host "Scheduled: every day at 09:00 and at sign-in (Task Scheduler: 'Cinder bar - copy VPS backups')."
}

$from = (Select-String -Path ".env" -Pattern '^BACKUP_PULL_FROM=(\S+)' | Select-Object -First 1)
if (-not $from) { throw "Set BACKUP_PULL_FROM in .env, e.g. BACKUP_PULL_FROM=backup-pull@43.201.236.74" }
$from = $from.Matches[0].Groups[1].Value
$key = Join-Path $HOME ".ssh\cinder_backup_pull"
$dest = Join-Path $root "backups-vps"
$logFile = Join-Path $dest "pull.log"
New-Item -ItemType Directory -Force $dest | Out-Null
function Write-Log([string]$m) {
  $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m"
  Write-Host $line
  Add-Content -Path $logFile -Value $line -Encoding utf8
}

$tar = Join-Path $dest "incoming.tar.partial"
$tarExe = Join-Path $env:SystemRoot "System32\tar.exe" # Windows' own tar, not one from Git or elsewhere on PATH
try {
  # cmd keeps the bytes as they are (a PowerShell pipe would re-encode the archive)
  cmd /c "ssh -T -i `"$key`" -o BatchMode=yes -o ConnectTimeout=30 $from > `"$tar`""
  if ($LASTEXITCODE -ne 0) { throw "ssh to $from failed (exit $LASTEXITCODE)" }
  $names = @(& $tarExe -tf $tar)
  if ($LASTEXITCODE -ne 0) { throw "the received archive is damaged" }
  if ($names.Count -eq 0) { throw "the VPS sent no dumps" }
  foreach ($n in $names) {
    if ($n -notmatch '^[A-Za-z0-9_]+-\d{8}-\d{6}\.dump$') { throw "unexpected name in the archive: $n" }
  }
  & $tarExe -xf $tar -C $dest
  if ($LASTEXITCODE -ne 0) { throw "could not unpack the archive" }
  Write-Log "ok: $($names.Count) dumps, newest $(($names | Sort-Object)[-1])"
} catch {
  Write-Log "FAILED: $_"
  exit 1
} finally {
  Remove-Item -Force -ErrorAction SilentlyContinue $tar
}

# Keep 30 days here, but never fewer than the newest 7.
$all = @(Get-ChildItem $dest -Filter "*.dump" | Sort-Object Name -Descending)
$cut = (Get-Date).AddDays(-30)
$all | Select-Object -Skip 7 | Where-Object { $_.LastWriteTime -lt $cut } | ForEach-Object {
  Remove-Item -Force $_.FullName
  Write-Log "rotated: $($_.Name)"
}
