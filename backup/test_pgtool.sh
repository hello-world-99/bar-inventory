#!/bin/sh
# Tests for pgtool.sh: retention tiers, day boundary in TZ, health, a failed off-site copy.
#   docker compose -f docker-compose.yml -f docker-compose.test.yml run --rm backup-tests
# Works in a temporary folder; the only database access is one read-only pg_dump (test "dump").
set -u
PGTOOL=${PGTOOL:-/usr/local/bin/pgtool}
export PGDATABASE=${PGDATABASE:-bar} TZ=Asia/Seoul
fails=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1: expected [$3], got [$2]"; fi; }

new_dir() { d=$(mktemp -d); export BACKUP_DIR="$d"; }
mk() { touch "$BACKUP_DIR/$PGDATABASE-$1.dump"; } # YYYYMMDD-HHMMSS
have() { [ -e "$BACKUP_DIR/$PGDATABASE-$1.dump" ] && echo yes || echo no; }
count() { ls -1 "$BACKUP_DIR"/"$PGDATABASE"-*.dump 2>/dev/null | wc -l | tr -d ' '; }
epoch() { date -d "$1" +%s; } # local time in TZ

NOW=$(epoch '2026-12-16 08:00:00')

# --- the schedule of the VPS (reply 336): every 30 min, all for 48 h, one a day for 30 days
new_dir
export BACKUP_KEEP_ALL_HOURS=48 BACKUP_KEEP_DAYS=30 BACKUP_KEEP_MIN=7
t=$((NOW - 40 * 86400))
while [ "$t" -le "$NOW" ]; do mk "$(date -d "@$t" '+%Y%m%d-%H%M%S')"; t=$((t + 1800)); done
touch "$BACKUP_DIR/notes.txt" "$BACKUP_DIR/bar-old-copy.dump" "$BACKUP_DIR/$PGDATABASE-20261101.dump"
PGTOOL_NOW=$NOW "$PGTOOL" rotate >/dev/null
# 48 h back from 08:00: 96 half-hours + the one at exactly now = 97, minus the dump exactly 48 h old (age not < 48 h)
check "keeps every dump of the last 48 h" "$(ls -1 "$BACKUP_DIR"/"$PGDATABASE"-*.dump | sed 's/.*-\([0-9]\{8\}-[0-9]\{6\}\)\.dump/\1/' \
  | awk -v lo="$(date -d "@$((NOW - 48 * 3600 + 1))" '+%Y%m%d-%H%M%S')" '$0 >= lo' | wc -l | tr -d ' ')" 96
check "48 h ago + 30 min is kept" "$(have "$(date -d "@$((NOW - 48 * 3600 + 1800))" '+%Y%m%d-%H%M%S')")" yes
check "a mid-day dump 3 days ago is deleted" "$(have 20261213-120000)" no
check "the first dump of a day 3 days ago is kept" "$(have 20261213-000000)" yes
check "the first dump of the day 29 days ago is kept" "$(have 20261117-000000)" yes
check "the first dump of the day 31 days ago is deleted" "$(have 20261115-000000)" no
check "dumps older than 30 days are all gone" "$(ls -1 "$BACKUP_DIR" | grep -c '^bar-202611\(0[0-9]\|1[0-5]\)-')" 0
check "files with other names are never deleted" "$(ls "$BACKUP_DIR"/notes.txt "$BACKUP_DIR"/bar-old-copy.dump "$BACKUP_DIR"/bar-20261101.dump 2>/dev/null | wc -l | tr -d ' ')" 3
# 96 dumps younger than 48 h (12-14 08:30 .. 12-16 08:00) + the first dump (00:00) of each day 11-17 .. 12-14 = 28;
# 11-16 00:00 is 30 days 8 h old: gone. + the 2 foreign files whose names also start with bar- and end in .dump
check "total after rotation" "$(count)" $((96 + 28 + 2))
before=$(count)
PGTOOL_NOW=$NOW "$PGTOOL" rotate >/dev/null
check "rotation is idempotent" "$(count)" "$before"

# --- the day is the one in TZ: 23:30 belongs to the day before, 00:05 starts the next one
new_dir
export BACKUP_KEEP_ALL_HOURS=0 BACKUP_KEEP_DAYS=30 BACKUP_KEEP_MIN=0
mk 20261209-233000; mk 20261209-120000; mk 20261210-000500; mk 20261210-003500
PGTOOL_NOW=$NOW "$PGTOOL" rotate >/dev/null
check "first of 12-09 (12:00) kept" "$(have 20261209-120000)" yes
check "23:30 is not the first of 12-10" "$(have 20261209-233000)" no
check "00:05 is the first of 12-10" "$(have 20261210-000500)" yes
check "00:35 deleted" "$(have 20261210-003500)" no

# --- ages are counted in TZ: a dump named 07:00 local is 1 h old at 08:00 local (in UTC it would be 9 h)
new_dir
export BACKUP_KEEP_ALL_HOURS=2 BACKUP_KEEP_DAYS=0 BACKUP_KEEP_MIN=0
mk 20261216-070000; mk 20261216-053000
PGTOOL_NOW=$NOW "$PGTOOL" rotate >/dev/null
check "07:00 local is younger than 2 h" "$(have 20261216-070000)" yes
check "05:30 local is older than 2 h" "$(have 20261216-053000)" no

# --- the newest KEEP_MIN survive however old (backups stopped for months: never delete the last ones)
new_dir
export BACKUP_KEEP_ALL_HOURS=48 BACKUP_KEEP_DAYS=14 BACKUP_KEEP_MIN=3
for d in 01 02 03 04 05; do mk "202606$d-040000"; done
PGTOOL_NOW=$NOW "$PGTOOL" rotate >/dev/null
check "only the newest 3 old dumps left" "$(ls -1 "$BACKUP_DIR" | tr '\n' ' ')" "bar-20260603-040000.dump bar-20260604-040000.dump bar-20260605-040000.dump "

# --- the old daily schedule (PC): one dump a day, 14 days, at least 7
new_dir
export BACKUP_KEEP_ALL_HOURS=48 BACKUP_KEEP_DAYS=14 BACKUP_KEEP_MIN=7
for i in $(seq 0 20); do mk "$(date -d "@$((NOW - i * 86400 - 4 * 3600))" '+%Y%m%d-%H%M%S')"; done
PGTOOL_NOW=$NOW "$PGTOOL" rotate >/dev/null
check "daily: 14 days kept" "$(count)" 14

# --- health
unset BACKUP_KEEP_ALL_HOURS BACKUP_KEEP_DAYS BACKUP_KEEP_MIN
new_dir
export BACKUP_EVERY_MIN=30 R2_BUCKET=
"$PGTOOL" health >/dev/null; check "health: no dumps -> unhealthy" $? 1
touch -d "@$(($(date +%s) - 100 * 60))" "$BACKUP_DIR/bar-20261216-010000.dump"
"$PGTOOL" health >/dev/null; check "health: newest 100 min old, every 30 -> unhealthy" $? 1
touch "$BACKUP_DIR/bar-20261216-073000.dump"
"$PGTOOL" health >/dev/null; check "health: fresh dump, no bucket -> healthy" $? 0
BACKUP_EVERY_MIN=0 "$PGTOOL" health >/dev/null; check "health: daily schedule, fresh dump -> healthy" $? 0
export R2_BUCKET=cinder-backups
"$PGTOOL" health >/dev/null; check "health: bucket set, never copied -> unhealthy" $? 1
date > "$BACKUP_DIR/.offsite-ok"
"$PGTOOL" health >/dev/null; check "health: bucket set, copied -> healthy" $? 0
date > "$BACKUP_DIR/.offsite-failed"
out=$("$PGTOOL" health); check "health: copy failing -> unhealthy" $? 1
case "$out" in *"offsite copy failing"*) ok "health says why" ;; *) bad "health says why: [$out]" ;; esac
rm "$BACKUP_DIR/.offsite-failed"
touch -d "@$(($(date +%s) - 200 * 60))" "$BACKUP_DIR/.offsite-ok"
"$PGTOOL" health >/dev/null; check "health: last good copy too old -> unhealthy" $? 1
date > "$BACKUP_DIR/.offsite-ok"; date > "$BACKUP_DIR/.verify-failed"
"$PGTOOL" health >/dev/null; check "health: monthly restore check failed -> unhealthy" $? 1

# --- a failed off-site copy is recorded, does not stop the dump, and clears after a good one
new_dir
export R2_BUCKET=cinder-backups R2_ACCOUNT_ID= R2_ACCESS_KEY_ID= R2_SECRET_ACCESS_KEY=
"$PGTOOL" offsite >/dev/null 2>&1; check "offsite without keys fails" $? 1
check "offsite failure is recorded" "$([ -s "$BACKUP_DIR/.offsite-failed" ] && echo yes || echo no)" yes
if pg_isready -q 2>/dev/null; then
  "$PGTOOL" dump >/dev/null 2>&1; check "dump succeeds although the off-site copy fails" $? 0
  check "the dump is there" "$(count)" 1
else
  echo "skip dump test: no database"
fi
R2_BUCKET= "$PGTOOL" offsite >/dev/null; check "no bucket: offsite is a no-op" $? 0
check "no bucket: markers cleared" "$(ls -A "$BACKUP_DIR" | grep -c '^\.offsite')" 0

# --- failures inside functions called as `f || …` / `if x=$(f)` are not hidden (reviewer, reply 339 P1)
if pg_isready -q 2>/dev/null; then
  new_dir
  unset R2_BUCKET
  db=nosuchdb_pgtool_test
  touch "$BACKUP_DIR/$db-20261201-040000.dump" "$BACKUP_DIR/$db-20261202-040000.dump"
  PGDATABASE=$db "$PGTOOL" dump >/dev/null 2>&1; rc=$?
  check "dump of a missing database fails" "$([ "$rc" -ne 0 ] && echo yes || echo no)" yes
  check "no new dump, no .partial left" "$(ls -1 "$BACKUP_DIR" | tr '\n' ' ')" "$db-20261201-040000.dump $db-20261202-040000.dump "
  # the daemon's own call: `dump || log` must log FAILED, not "dump ok"
  out=$(PGDATABASE=$db sh -c 'set -eu; "$0" dump || echo "caller saw FAILED"' "$PGTOOL" 2>&1)
  case "$out" in *"dump ok"*) bad "a failed dump is not reported as ok: [$out]" ;; *"caller saw FAILED"*) ok "a failed dump reaches the caller" ;; *) bad "caller: [$out]" ;; esac

  new_dir
  export PGDATABASE=bar_pgtool_test
  echo "not a dump" > "$BACKUP_DIR/broken.dump"
  "$PGTOOL" verify broken.dump >/dev/null 2>&1; rc=$?
  check "verify of a broken file fails" "$([ "$rc" -ne 0 ] && echo yes || echo no)" yes
  check "no scratch database left behind" \
    "$(psql -X -At -d postgres -c "select count(*) from pg_database where datname = 'bar_pgtool_test_restorecheck'")" 0

  # monthly check from the bucket that cannot work: recorded, health goes red
  export R2_BUCKET=cinder-backups R2_ACCOUNT_ID= R2_ACCESS_KEY_ID= R2_SECRET_ACCESS_KEY= BACKUP_EVERY_MIN=30
  "$PGTOOL" offsite-verify >/dev/null 2>&1; rc=$?
  check "offsite-verify without keys fails" "$([ "$rc" -ne 0 ] && echo yes || echo no)" yes
  "$PGTOOL" monthly-verify >/dev/null 2>&1
  check "failed monthly check is recorded" "$([ -s "$BACKUP_DIR/.verify-failed" ] && echo yes || echo no)" yes
  check "failed monthly check: month not marked verified" "$([ -e "$BACKUP_DIR/.verified-month" ] && echo yes || echo no)" no
  touch "$BACKUP_DIR/bar_pgtool_test-20261216-073000.dump"; date > "$BACKUP_DIR/.offsite-ok"
  "$PGTOOL" health >/dev/null; check "health after a failed monthly check -> unhealthy" $? 1
  export PGDATABASE=bar
  unset R2_BUCKET BACKUP_EVERY_MIN
else
  echo "skip failure tests: no database"
fi

if [ "$fails" -gt 0 ]; then echo "$fails FAILED"; exit 1; fi
echo "all passed"
