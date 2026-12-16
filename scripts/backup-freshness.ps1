# Is the newest copy of the VPS database on this PC fresh enough? Used by pull-backups.ps1, tested by
# test-backup-freshness.ps1. The age comes from the time in the file name (<db>-YYYYMMDD-HHMMSS.dump, the VPS time
# zone, Asia/Seoul, the same as this PC), not from the file date: that one depends on how tar unpacked it.

function Get-DumpTime([string]$name) {
  if ($name -match '^[A-Za-z0-9_]+-(\d{8}-\d{6})\.dump$') {
    try { return [datetime]::ParseExact($Matches[1], 'yyyyMMdd-HHmmss', [Globalization.CultureInfo]::InvariantCulture) }
    catch { return $null }
  }
  return $null
}

# $null when fine, otherwise the text of the warning.
function Get-BackupStaleness([string]$dir, [datetime]$now = (Get-Date), [double]$maxHours = 26) {
  $newest = $null
  foreach ($f in @(Get-ChildItem -Path $dir -Filter '*.dump' -File -ErrorAction SilentlyContinue)) {
    $t = Get-DumpTime $f.Name
    if ($t -and (-not $newest -or $t -gt $newest.Time)) { $newest = @{ Name = $f.Name; Time = $t } }
  }
  if (-not $newest) { return "there is no copy of the VPS database on this PC (folder $dir)." }
  $age = ($now - $newest.Time).TotalHours
  if ($age -gt $maxHours) {
    return ("no new copy of the VPS database since {0:yyyy-MM-dd HH:mm} ({1:N0} hours): the server stopped making " +
      "backups or this PC cannot fetch them. Check https://cinderbar.app and backups-vps\pull.log.") -f $newest.Time, $age
  }
  return $null
}
