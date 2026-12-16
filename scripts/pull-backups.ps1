# Daily copy of the VPS dumps onto this PC (README, "Backups"): the newest dump and the first one of each of the
# last 8 days, into backups-vps\ (never into backups\, which the local backup service rotates).
#   powershell -File scripts\pull-backups.ps1            copy now
#   powershell -File scripts\pull-backups.ps1 -Install   also run it every day at 09:10 and at sign-in
# After every run, also a failed one: when the newest dump here is older than 26 hours by the time in its name
# (VPS backups stopped, or this copy keeps failing), a warning window opens (scripts\backup-freshness.ps1).
# The key ~\.ssh\cinder_backup_pull can only receive this copy (deploy/vps-setup.sh); it cannot log in.
# Where from: BACKUP_PULL_FROM in .env, e.g. backup-pull@43.201.236.74
param([switch]$Install)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "backup-freshness.ps1")
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

if ($Install) {
  $action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""
  $triggers = @((New-ScheduledTaskTrigger -Daily -At 09:10), (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME))
  # StartWhenAvailable: a run missed while the PC was off happens as soon as it is on
  # the warning window stays until closed
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 12)
  # Interactive: runs only while the owner is signed in, in their session, so the warning window is seen
  $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
  Register-ScheduledTask -TaskName "Cinder bar - copy VPS backups" -Action $action -Trigger $triggers `
    -Settings $settings -Principal $principal -Force | Out-Null
  Write-Host "Scheduled: every day at 09:10 and at sign-in (Task Scheduler: 'Cinder bar - copy VPS backups')."
}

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
  $w = Get-BackupStaleness $dest
  if ($w) { Show-Warning $w }
}

$tar = Join-Path $dest "incoming.tar.partial"
$tarExe = Join-Path $env:SystemRoot "System32\tar.exe" # Windows' own tar and ssh, not ones from Git or elsewhere on PATH
$sshExe = Join-Path $env:SystemRoot "System32\OpenSSH\ssh.exe"
$failed = $false
try {
  $from = (Select-String -Path ".env" -Pattern '^BACKUP_PULL_FROM=(\S+)' | Select-Object -First 1)
  if (-not $from) { throw "set BACKUP_PULL_FROM in .env, e.g. BACKUP_PULL_FROM=backup-pull@43.201.236.74" }
  $from = $from.Matches[0].Groups[1].Value
  # cmd keeps the bytes as they are (a PowerShell pipe would re-encode the archive)
  cmd /c "`"$sshExe`" -T -i `"$key`" -o BatchMode=yes -o ConnectTimeout=30 $from > `"$tar`""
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

  # Keep 30 days here (by the time in the name), but never fewer than the newest 7.
  $cut = (Get-Date).AddDays(-30)
  $dumps = @(Get-ChildItem $dest -Filter "*.dump" | Where-Object { Get-DumpTime $_.Name } | Sort-Object Name -Descending)
  $dumps | Select-Object -Skip 7 | Where-Object { (Get-DumpTime $_.Name) -lt $cut } | ForEach-Object {
    Remove-Item -Force $_.FullName
    Write-Log "rotated: $($_.Name)"
  }
} catch {
  Write-Log "FAILED: $_"
  $failed = $true
} finally {
  Remove-Item -Force -ErrorAction SilentlyContinue $tar
}

# Always, after a failed copy too: one failed day is not an alarm, no fresh dump for 26 hours is.
Test-Fresh
if ($failed) { exit 1 }
