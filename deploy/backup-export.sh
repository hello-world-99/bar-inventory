#!/bin/sh
# Forced command of the `backup-pull` ssh key (deploy/vps-setup.sh): writes to stdout a tar of the newest dump
# and the first dump of each of the last 8 days. Takes no input; the client's command line is ignored.
set -eu
cd /opt/cinder/backups
list=$(mktemp)
trap 'rm -f "$list"' EXIT
{
  find . -maxdepth 1 -name '*-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9].dump' -mtime -8 \
    | sed 's|^\./||' | sort | awk '{ d = substr($0, length($0) - 19, 8); if (d != prev) print; prev = d }'
  ls -1 -- *.dump 2>/dev/null | grep -E -- '-[0-9]{8}-[0-9]{6}\.dump$' | sort | tail -n 1
} | sort -u > "$list"
tar -cf - -T "$list"
