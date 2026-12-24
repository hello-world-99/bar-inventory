#!/bin/sh
# Tests for pgtool.sh: retention tiers, day boundary in TZ, health, a failed off-site copy, the R2 size cap.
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

# --- the R2 size cap (owner, reply 432): rclone is a stub that answers `size` from FAKE_SIZE and logs every call
fake=$(mktemp -d)
cat > "$fake/rclone" <<'STUB'
#!/bin/sh
echo "$*" >> "$FAKE_LOG"
prev=""
for a in "$@"; do [ "$prev" = --files-from-raw ] && sed 's/^/  sent /' "$a" >> "$FAKE_LOG"; prev=$a; done
# like the real rclone (v1.76, seen on the VPS 2026-12-23): --files-from-raw next to any other filter is refused
case " $* " in *" --files-from-raw "*) case " $* " in *" --max-age "*|*" --min-age "*|*" --include "*|*" --exclude "*|*" --filter "*)
  echo 'CRITICAL: Failed to initialise global options: failed to reload "filter" options: the usage of --files-from-raw overrides all other filters' >&2; exit 1 ;; esac ;; esac
# like rclone v1.76 in the image (reviewer, reply 438): this notice on stderr on every call
echo '2026/12/20 08:46:44 NOTICE: Config file "/root/.config/rclone/rclone.conf" not found - using defaults' >&2
case "$1" in
  # size: the JSON with "fs" on stdout
  size)
    [ -n "${FAKE_SIZE_RC:-}" ] && { printf 'Failed to size: "https://%s.r2.cloudflarestorage.com"\tdenied\n' "$R2_ACCOUNT_ID" >&2; exit "$FAKE_SIZE_RC"; }
    printf '%s\n' "$FAKE_SIZE" ;;
  # lsf without -R lists folders too ("daily/") unless --files-only (seen on the VPS 2026-12-23)
  lsf) case " $* " in *" --files-only "*) ;; *) echo "daily/" ;; esac
    for f in ${FAKE_LSF:-}; do echo "$f"; done ;;
  # copyto: the file in FAKE_COPY_FROM when set (a real dump), else something that is not a dump
  copyto) mkdir -p "$(dirname "$3")" && if [ -n "${FAKE_COPY_FROM:-}" ]; then cp "$FAKE_COPY_FROM" "$3"; else echo "not a dump" > "$3"; fi ;;
esac
exit 0
STUB
chmod +x "$fake/rclone"
r2() { # run pgtool with the stub, a bucket and keys; every 30 min, recent 31 days, daily 90 days
  PATH="$fake:$PATH" FAKE_LOG="$BACKUP_DIR/../rclone-$$.log" R2_BUCKET=cinder-backups R2_ACCOUNT_ID=acc0unt1d \
    R2_ACCESS_KEY_ID=k R2_SECRET_ACCESS_KEY=s BACKUP_EVERY_MIN=30 "$PGTOOL" "$@"
}
copies() { cat "$BACKUP_DIR/../rclone-$$.log" 2>/dev/null | grep -c '^copy'; }
sent() { cat "$BACKUP_DIR/../rclone-$$.log" 2>/dev/null | sed -n 's/^  sent //p' | tr '\n' ' '; }
new_r2() { new_dir; rm -f "$BACKUP_DIR/../rclone-$$.log"; }
sz() { printf '{"count":3,"bytes":%s,"sizeless":0,"fs":"r2:cinder-backups"}' "$1"; }
mkb() { head -c "$2" /dev/zero > "$BACKUP_DIR/$PGDATABASE-$1.dump"; } # NAME BYTES, mtime now
today=$(date '+%Y%m%d')

new_r2
mkb "$today-000000" 100000; mkb "$today-003000" 100000
FAKE_SIZE=$(sz 180000000) r2 offsite >/dev/null; check "cap: well below -> offsite ok" $? 0
check "cap: recent and daily/ both copied" "$(copies)" 2
grep -q "^copy $BACKUP_DIR r2:cinder-backups/daily --files-from-raw" "$BACKUP_DIR/../rclone-$$.log"; check "daily/ is copied from the local file" $? 0
check "cap: recent gets both, daily/ only the first of the day" "$(sent)" "bar-$today-000000.dump bar-$today-003000.dump bar-$today-000000.dump "
check "cap: no list files left behind" "$(ls -A "$BACKUP_DIR" | grep -c '^\.offsite\.')" 0
out=$(FAKE_SIZE=$(sz 180000000) r2 health); check "cap: below warn -> healthy" $? 0
case "$out" in *"R2: 0.18 GB of cap 8.00 GB (warn at 5.00 GB), forecast 0.16 GB at 0.10 MB per dump"*) ok "health always prints the bucket size" ;;
  *) bad "health prints the size: [$out]" ;; esac

# which dump is the daily one: the same rule as the local daily tier; 00:00 missed -> 00:30
new_r2
mkb "$today-003000" 10; mkb "$today-010000" 10
FAKE_SIZE=$(sz 0) r2 offsite >/dev/null
check "daily/: 00:00 missed -> 00:30 is the daily one" "$(sent)" "bar-$today-003000.dump bar-$today-010000.dump bar-$today-003000.dump "
FAKE_SIZE=$(sz 0) R2_DAILY_DAYS=0 r2 offsite >/dev/null
check "R2_DAILY_DAYS=0: no daily/ copy" "$(grep -c "^copy .*/daily" "$BACKUP_DIR/../rclone-$$.log")" 1

new_r2
mkb "$today-000000" 100000
FAKE_SIZE=$(sz 5200000000) r2 offsite >/dev/null; check "warn: uploads go on" $? 0
check "warn: copied" "$(copies)" 2
out=$(FAKE_SIZE=$(sz 5200000000) r2 health); check "warn: 5.2 GB -> unhealthy" $? 1
case "$out" in *"R2 nearly full: 5.20 GB"*) ok "warn says why" ;; *) bad "warn says why: [$out]" ;; esac

new_r2
mkb "$today-000000" 100000; mkb "$today-003000" 100000
FAKE_SIZE=$(sz 7999900000) r2 offsite >/dev/null 2>&1; check "cap: used + new > cap -> offsite fails" $? 1
check "cap: rclone copy not called" "$(copies)" 0
check "cap: stop recorded" "$([ -s "$BACKUP_DIR/.offsite-full" ] && echo yes || echo no)" yes
check "cap: the local dumps stay" "$(count)" 2
out=$(r2 health); check "cap: health -> unhealthy" $? 1
case "$out" in *"uploads stopped at the cap"*) ok "cap: health says why" ;; *) bad "cap: health says why: [$out]" ;; esac
FAKE_SIZE=$(sz 7000000000) r2 offsite >/dev/null; check "cap: room again (lifecycle) -> uploads resume" $? 0
check "cap: stop cleared" "$([ -e "$BACKUP_DIR/.offsite-full" ] && echo yes || echo no)" no
# a manual `pgtool offsite` is the same function: the cap holds there too (the daemon calls it from dump)
FAKE_SIZE=$(sz 9000000000) r2 offsite >/dev/null 2>&1; check "cap: a manual offsite above the cap fails" $? 1
check "cap: a manual offsite above the cap copies nothing" "$(copies)" 2
if pg_isready -q 2>/dev/null; then
  FAKE_SIZE=$(sz 9000000000) r2 dump >/dev/null 2>&1; check "cap: the dump itself still succeeds" $? 0
  check "cap: the new dump is there" "$(count)" 3
else
  echo "skip cap dump test: no database"
fi

# a count we cannot trust: no upload, a plain failure
for case_ in "rc" "empty" "text" "sizeless"; do
  new_r2
  mkb "$today-000000" 10
  case "$case_" in
    rc) FAKE_SIZE_RC=1 FAKE_SIZE= r2 offsite >/dev/null 2>&1 ;;
    empty) FAKE_SIZE= r2 offsite >/dev/null 2>&1 ;;
    text) FAKE_SIZE='{"count":3,"bytes":"many","sizeless":0}' r2 offsite >/dev/null 2>&1 ;;
    sizeless) FAKE_SIZE='{"count":3,"bytes":10,"sizeless":1}' r2 offsite >/dev/null 2>&1 ;;
  esac
  check "count fails ($case_): offsite fails" $? 1
  check "count fails ($case_): nothing copied" "$(copies)" 0
  check "count fails ($case_): failure recorded" "$([ -s "$BACKUP_DIR/.offsite-failed" ] && echo yes || echo no)" yes
  FAKE_SIZE=$(sz 0) r2 health >/dev/null; check "count fails ($case_): health -> unhealthy" $? 1
done

# forecast: a dump grown to 6 MB x (48 x 31 + 90) = 9.47 GB > 8 GB, although the bucket is nearly empty
new_r2
mkb "$today-000000" 6000000
FAKE_SIZE=$(sz 50000000) r2 offsite >/dev/null; check "forecast: uploads go on" $? 0
out=$(r2 health); check "forecast > cap -> unhealthy" $? 1
case "$out" in *"R2 forecast 9.47 GB > cap 8.00 GB"*) ok "forecast says why" ;; *) bad "forecast says why: [$out]" ;; esac
FAKE_SIZE=$(sz 50000000) R2_RECENT_DAYS=7 R2_DAILY_DAYS=0 r2 offsite >/dev/null
R2_RECENT_DAYS=7 R2_DAILY_DAYS=0 r2 health >/dev/null; check "forecast uses R2_RECENT_DAYS/R2_DAILY_DAYS (6 MB x 336 = 2 GB) -> healthy" $? 0
# --- the status for the Settings page (reviewer, reply 438): numbers only in backup.env, the reason in problem.txt
st=$(mktemp -d)
val() { sed -n "s/^$1=//p" "$st/backup.env"; }
new_r2
mkb "$today-000000" 100000
BACKUP_STATUS_DIR=$st R2_BUCKET= BACKUP_EVERY_MIN=30 "$PGTOOL" health >/dev/null; check "status: no bucket, healthy -> rc 0" $? 0
check "status: no bucket -> healthy=1 r2=0, no R2 numbers" "$(grep -c . "$st/backup.env") $(val healthy) $(val r2)" "3 1 0"
check "status: healthy -> empty problem.txt" "$(wc -c < "$st/problem.txt" | tr -d ' ')" 0
case "$(val checked_at)" in *[!0-9]* | '') bad "status: checked_at is epoch [$(val checked_at)]" ;; *) ok "status: checked_at is epoch" ;; esac
check "status: files are 0644" "$(stat -c %a "$st/backup.env") $(stat -c %a "$st/problem.txt")" "644 644"
check "status: no temporary files left" "$(ls -A "$st" | tr '\n' ' ')" "backup.env problem.txt "
FAKE_SIZE=$(sz 180000000) r2 offsite >/dev/null
BACKUP_STATUS_DIR=$st r2 health >/dev/null; check "status: R2 counted -> healthy" $? 0
check "status: R2 numbers" "$(val healthy) $(val r2) $(val used_bytes) $(val cap_bytes) $(val warn_bytes) $(val forecast_bytes)" \
  "1 1 180000000 8000000000 5000000000 157800000"
case "$(val counted_at)" in *[!0-9]* | '') bad "status: counted_at is epoch [$(val counted_at)]" ;; *) ok "status: counted_at is epoch" ;; esac
# a failure whose text has the account id (the endpoint), quotes and a tab
FAKE_SIZE_RC=1 r2 offsite >/dev/null 2>&1
BACKUP_STATUS_DIR=$st r2 health >/dev/null; check "status: failing -> unhealthy" $? 1
check "status: failing -> healthy=0" "$(val healthy)" 0
grep -q 'offsite copy failing' "$st/problem.txt"; check "status: the reason is in problem.txt" $? 0
grep -q '"https://\*\*\*.r2.cloudflarestorage.com"' "$st/problem.txt"; check "status: quotes kept as text, account id masked" $? 0
check "status: the account id is nowhere" "$(cat "$st/problem.txt" "$BACKUP_DIR/.offsite-failed" | grep -c acc0unt1d)" 0
check "status: the R2 info line is not a problem" "$(grep -c '^R2: ' "$st/problem.txt")" 0
# a stop at the cap, then a failure: the failure is what health says now (reviewer, reply 438, observation 2)
FAKE_SIZE=$(sz 9000000000) r2 offsite >/dev/null 2>&1
FAKE_SIZE_RC=1 r2 offsite >/dev/null 2>&1
check "cap then failure: .offsite-full cleared" "$([ -e "$BACKUP_DIR/.offsite-full" ] && echo yes || echo no)" no
head -c 2000 /dev/zero | tr '\0' x > "$BACKUP_DIR/.offsite-failed"
BACKUP_STATUS_DIR=$st r2 health >/dev/null
check "status: problem.txt is at most 500 bytes" "$(wc -c < "$st/problem.txt" | tr -d ' ')" 500
rm -rf "$st"

# offsite-verify takes the newest dump, not the folder daily/ (first run on the VPS, 2026-12-23)
new_r2
out=$(FAKE_LSF="bar-20261223-150000.dump bar-20261223-153000.dump" r2 offsite-verify 2>&1)
case "$out" in *"downloaded bar-20261223-153000.dump"*) ok "offsite-verify downloads the newest dump" ;;
  *) bad "offsite-verify picks the newest dump: [$out]" ;; esac
grep -q '^lsf .*--files-only' "$BACKUP_DIR/../rclone-$$.log"; check "offsite-verify lists files only" $? 0
# rclone's config notice stays out of the log line
new_r2
mkb "$today-000000" 10
out=$(FAKE_SIZE=$(sz 0) r2 offsite 2>&1)
case "$out" in *"offsite ok"*NOTICE*|*NOTICE*"offsite ok"*) bad "offsite ok line without the rclone notice: [$out]" ;;
  *"offsite ok"*) ok "offsite ok line without the rclone notice" ;; *) bad "offsite ok: [$out]" ;; esac

# a manual offsite-verify records its result like the monthly check (owner, reply 493): a good restore clears
# "Problem" and marks the month; a failed one sets "Problem". Needs Postgres for a real restore.
if pg_isready -q 2>/dev/null; then
  okdb=bar_pgtool_vok
  psql -X -q -d postgres -c "DROP DATABASE IF EXISTS $okdb" -c "CREATE DATABASE $okdb" >/dev/null
  psql -X -q -d "$okdb" -c "
    create table users (id int); create table products (id int); create table locations (id int);
    create table stock_documents (id int); create table inventories (id int);
    create table stock_movements (product_id int, location_id int, delta_base numeric);
    create table stock_balances (product_id int, location_id int, qty_base numeric);
    insert into users values (1);" >/dev/null
  new_r2
  PGDATABASE=$okdb "$PGTOOL" dump >/dev/null 2>&1
  good=$(ls "$BACKUP_DIR"/$okdb-*.dump 2>/dev/null | tail -n 1)
  check "verify setup: a real dump of the small database" "$([ -s "$good" ] && echo yes || echo no)" yes
  date > "$BACKUP_DIR/.verify-failed"
  PGDATABASE=$okdb FAKE_COPY_FROM=$good FAKE_LSF=$(basename "$good") r2 offsite-verify >/dev/null 2>&1
  check "manual offsite-verify: a good restore succeeds" $? 0
  check "manual offsite-verify: a good restore clears .verify-failed" "$([ -e "$BACKUP_DIR/.verify-failed" ] && echo yes || echo no)" no
  check "manual offsite-verify: a good restore marks the month" "$(cat "$BACKUP_DIR/.verified-month" 2>/dev/null)" "$(date '+%Y%m')"
  rm -f "$BACKUP_DIR/.verified-month"
  PGDATABASE=$okdb FAKE_LSF=$okdb-20261224-090000.dump r2 offsite-verify >/dev/null 2>&1
  check "manual offsite-verify: a broken download fails" $? 1
  check "manual offsite-verify: a failed restore sets .verify-failed" "$([ -s "$BACKUP_DIR/.verify-failed" ] && echo yes || echo no)" yes
  check "manual offsite-verify: a failed restore does not mark the month" "$([ -e "$BACKUP_DIR/.verified-month" ] && echo yes || echo no)" no
  psql -X -q -d postgres -c "DROP DATABASE IF EXISTS $okdb" >/dev/null
else
  echo "skip manual offsite-verify checks: no postgres"
fi

rm -rf "$fake"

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
  check "offsite-verify without keys is recorded" "$([ -s "$BACKUP_DIR/.verify-failed" ] && echo yes || echo no)" yes
  rm -f "$BACKUP_DIR/.verify-failed" # the monthly check must record its own failure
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
