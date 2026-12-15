# Prints the current public link (service `tunnel`). A quick tunnel gets a new address on every restart.
Set-Location (Split-Path -Parent $PSScriptRoot)
$id = docker compose ps -q tunnel 2>$null
if (-not $id) {
  Write-Host "The public link is off: put COMPOSE_PROFILES=tunnel into .env and run start.bat"
  exit 1
}
# only this run of the container: after `docker compose restart tunnel` the log still holds the previous address
$since = docker inspect -f '{{.State.StartedAt}}' $id
$log = (docker compose logs --since $since tunnel 2>&1 | Out-String)
$found = [regex]::Matches($log, 'https://[a-z0-9-]+\.trycloudflare\.com')
if ($found.Count -gt 0) {
  Write-Host ("Public link: " + $found[$found.Count - 1].Value)
} elseif ($log -match 'Registered tunnel connection') {
  Write-Host "A named tunnel is running: the link is the address set up in Cloudflare."
} else {
  Write-Host "The tunnel is starting or cannot reach Cloudflare. Wait a minute and run this again;"
  Write-Host "if it does not help: docker compose restart tunnel"
  exit 1
}
