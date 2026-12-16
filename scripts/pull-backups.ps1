# Daily copy of the VPS dumps onto this PC (README, "Backups"): the newest dump and the first one of each of the
# last 8 days, into backups-vps\ (never into backups\, which the local backup service rotates).
#   powershell -File scripts\pull-backups.ps1            copy now
#   powershell -File scripts\pull-backups.ps1 -Install   also run it every day at 09:10 and at sign-in
# When the newest copied dump is older than 24 hours (VPS backups stopped, or this copy keeps failing),
# a warning window opens on this PC.
# The key ~\.ssh\cinder_backup_pull can only receive this copy (deploy/vps-setup.sh); it cannot log in.
# Where from: BACKUP_PULL_FROM in .env, e.g. backup-pull@43.201.236.74
param([switch]$Install)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

if ($Install) {
  $action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""
  $triggers = @((New-ScheduledTaskTrigger -Daily -At 09:10), (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME))
  # StartWhenAvailable: a run missed while the PC was off happens as soon as it is on
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 12) # the warning window stays until closed
  Register-ScheduledTask -TaskName "Cinder bar - copy VPS backups" -Action $action -Trigger $triggers `
    -Settings $settings -Force | Out-Null
  Write-Host "Scheduled: every day at 09:10 and at sign-in (Task Scheduler: 'Cinder bar - copy VPS backups')."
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

# A window the owner sees: the scheduled task runs in their session. Off with BAR_NO_POPUP=1 (tests).
function Show-Warning([string]$m) {
  Write-Log "WARNING: $m"
  if (-not $env:BAR_NO_POPUP) {
    (New-Object -ComObject WScript.Shell).Popup(
      "Bar backups: $m`n`nSee backups-vps\pull.log and README, 'Backups'.", 0, "Bar backups", 0x30) | Out-Null
  }
}
function Test-Fresh {
  $newest = Get-ChildItem $dest -Filter "*.dump" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
  if (-not $newest) { Show-Warning "there is no copy of the VPS database on this PC yet."; return }
  $age = (Get-Date) - $newest.LastWriteTime
  if ($age.TotalHours -gt 24) {
    Show-Warning ("the newest copy of the VPS database is {0:N0} hours old ({1})." -f $age.TotalHours, $newest.Name)
  }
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
  Test-Fresh # one failed day is not an alarm; no fresh dump for 24 hours is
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

Test-Fresh
