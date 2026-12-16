# Tests for backup-freshness.ps1:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test-backup-freshness.ps1
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "backup-freshness.ps1")
$fails = 0
function Check([string]$what, [bool]$cond) {
  if ($cond) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:fails++ }
}
$now = [datetime]'2026-12-16 09:10:00'
$dir = Join-Path ([IO.Path]::GetTempPath()) ("freshness-" + [guid]::NewGuid())
New-Item -ItemType Directory $dir | Out-Null
try {
  Check "empty folder -> warning" ($null -ne (Get-BackupStaleness $dir $now))
  Check "missing folder -> warning" ($null -ne (Get-BackupStaleness (Join-Path $dir "nope") $now))

  New-Item -ItemType File (Join-Path $dir "notes.dump"), (Join-Path $dir "bar-2026121-0900.dump"), (Join-Path $dir "pull.log") | Out-Null
  Check "only foreign names -> warning" ($null -ne (Get-BackupStaleness $dir $now))

  $f = New-Item -ItemType File (Join-Path $dir "bar-20261216-090009.dump")
  Check "dump of 09:00 today -> quiet" ($null -eq (Get-BackupStaleness $dir $now))
  # the file date says nothing: a fresh name with an old date is fresh, an old name with a new date is old
  $f.LastWriteTime = $now.AddDays(-10)
  Check "old file date, fresh name -> quiet" ($null -eq (Get-BackupStaleness $dir $now))
  Remove-Item $f.FullName

  $g = New-Item -ItemType File (Join-Path $dir "bar-20261215-070000.dump")
  $g.LastWriteTime = $now
  $w = Get-BackupStaleness $dir $now
  Check "26 h 10 min old name, new file date -> warning" ($null -ne $w)
  Check "warning names the time of the newest copy" ($w -like "*2026-12-15 07:00*")
  New-Item -ItemType File (Join-Path $dir "bar-20261215-071100.dump") | Out-Null
  Check "25 h 59 min -> quiet (threshold 26 h)" ($null -eq (Get-BackupStaleness $dir $now))
  Check "the newest counts, not the first" ($null -eq (Get-BackupStaleness $dir $now 26))
  Check "custom threshold 24 h -> warning" ($null -ne (Get-BackupStaleness $dir $now 24))
  New-Item -ItemType File (Join-Path $dir "bar-20261399-999999.dump") | Out-Null
  Check "impossible date in a name is ignored" ($null -eq (Get-BackupStaleness $dir $now))
} finally {
  Remove-Item -Recurse -Force $dir
}
if ($fails) { Write-Host "$fails FAILED"; exit 1 }
Write-Host "all passed"
