#!/bin/sh
# Backups for the bar inventory database (architecture section 9). Runs inside the `backup` container.
#
#   pgtool.sh daemon            dump on schedule (BACKUP_EVERY_MIN, or daily at BACKUP_AT), and on start if the
#                               newest dump is older than one interval; each dump is then copied off-site (R2_*)
#   pgtool.sh dump              make one dump now (and copy it off-site)
#   pgtool.sh list              list dumps
#   pgtool.sh rotate            apply the retention rules now
#   pgtool.sh offsite           copy dumps of the last 3 days that are not in the bucket yet (and the first dump of
#                               each day into daily/), unless the bucket would grow past R2_MAX_BYTES
#   pgtool.sh offsite-verify    download the newest dump from the bucket and `verify` it; the result is recorded like the monthly check
#   pgtool.sh health            exit 1 when backups are stale, the off-site copy is failing or stopped at the cap,
#                               or the bucket nears the cap (healthcheck); always prints the bucket size
#   pgtool.sh verify FILE       restore FILE into a scratch database, print row counts, drop it
#   pgtool.sh restore FILE --yes
#                               restore FILE into a new database and swap it in; the current database is
#                               kept as <db>_before_<timestamp>. Stop the backend first (see README).
#
# Retention (README, "Backups"): every dump younger than BACKUP_KEEP_ALL_HOURS; the first dump of each day
# (in TZ) younger than BACKUP_KEEP_DAYS days; and always the newest BACKUP_KEEP_MIN dumps.
set -eu
# NOTE: `set -e` does not work inside a function called as `f || …` or `if x=$(f)` (daemon, monthly check),
# so every step that can fail is checked explicitly with `|| return 1`.

DIR="${BACKUP_DIR:-/backups}"
DB="${PGDATABASE:?}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
KEEP_ALL_HOURS="${BACKUP_KEEP_ALL_HOURS:-48}"
KEEP_MIN="${BACKUP_KEEP_MIN:-7}"
AT="${BACKUP_AT:-04:00}"
EVERY="${BACKUP_EVERY_MIN:-0}"
R2_BUCKET="${R2_BUCKET:-}"
OFFSITE_TIMEOUT="${OFFSITE_TIMEOUT:-600}"
# Size cap of the bucket (owner, reply 432: never past the free 10 GB). GB = 10^9 bytes, as Cloudflare counts.
R2_MAX_BYTES="${R2_MAX_BYTES:-8000000000}"
R2_WARN_BYTES="${R2_WARN_BYTES:-5000000000}"
# How long the bucket keeps objects: these must match its lifecycle rules in Cloudflare (bar- and daily/);
# the forecast in `health` counts with them. R2_DAILY_DAYS=0: no daily/ copy.
R2_RECENT_DAYS="${R2_RECENT_DAYS:-31}"
R2_DAILY_DAYS="${R2_DAILY_DAYS:-90}"
FAILED="$DIR/.offsite-failed"
OK="$DIR/.offsite-ok"
FULL="$DIR/.offsite-full"
USAGE="$DIR/.offsite-usage" # "<bytes in bucket> <forecast> <newest dump bytes> <counted at, epoch>"
# What `health` found, for the Settings page (backend mounts it read-only): backup.env (numbers only) + problem.txt.
STATUS_DIR="${BACKUP_STATUS_DIR:-/status}"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S %Z') $*"; }
# The R2 account id is in rclone's error texts (the endpoint): never in a file, a log line or the Settings page.
mask() { if [ -n "${R2_ACCOUNT_ID:-}" ]; then sed "s/$R2_ACCOUNT_ID/***/g"; else cat; fi; }
psql_admin() { psql -X -q -v ON_ERROR_STOP=1 -d postgres "$@"; }
now() { echo "${PGTOOL_NOW:-$(date +%s)}"; } # PGTOOL_NOW: tests only

is_uint() { case "$1" in '' | *[!0-9]*) return 1 ;; *) return 0 ;; esac; }

# Minutes without a fresh dump after which `health` fails: three intervals, or 26 hours for a daily dump.
stale_min() {
  if [ "$EVERY" -gt 0 ]; then echo $((EVERY * 3)); else echo 1560; fi
}

dump() {
  ts=$(date '+%Y%m%d-%H%M%S')
  out="$DIR/$DB-$ts.dump"
  tmp="$out.partial"
  pg_dump -Fc -Z 6 -f "$tmp" "$DB" || { rm -f "$tmp"; log "dump FAILED: pg_dump"; return 1; }
  # readable archive, or fail before it counts as a backup
  pg_restore --list "$tmp" >/dev/null || { rm -f "$tmp"; log "dump FAILED: unreadable archive"; return 1; }
  mv "$tmp" "$out" || { rm -f "$tmp"; log "dump FAILED: mv"; return 1; }
  log "dump ok: $(basename "$out") ($(du -h "$out" | cut -f1))"
  rotate
  offsite || true # a failed copy is reported by `health`, the local dump stands
  health > /dev/null 2>&1 || true # Settings shows the new state now, not at the next healthcheck
}

# Epoch of a dump from its name <db>-YYYYMMDD-HHMMSS.dump (local time in TZ); empty for other names.
name_epoch() {
  s=${1##*/}
  s=${s#"$DB"-}
  s=${s%.dump}
  case "$s" in
    [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]) ;;
    *) return 0 ;;
  esac
  date -d "$(echo "$s" | sed 's/^\(....\)\(..\)\(..\)-\(..\)\(..\)\(..\)$/\1-\2-\3 \4:\5:\6/')" +%s 2>/dev/null || true
}

# The first dump of each day (the day in TZ, from the name), oldest first, full paths: the daily tier, both here
# (rotate) and in the bucket (daily/). If 00:00 was missed, 00:30 is the first of its day.
firsts_of_days() {
  prev_day=""
  ls -1 "$DIR"/"$DB"-*.dump 2>/dev/null | sort | while read -r f; do
    [ -n "$(name_epoch "$f")" ] || continue # not ours
    day=$(basename "$f" | sed "s/^$DB-\([0-9]\{8\}\)-.*/\1/")
    [ "$day" != "$prev_day" ] && echo "$f"
    prev_day=$day
  done
}

rotate() {
  t=$(now)
  ls -1 "$DIR"/"$DB"-*.dump 2>/dev/null | sort > "$DIR/.rotate.list" || true
  tail -n "$KEEP_MIN" "$DIR/.rotate.list" > "$DIR/.rotate.keep" # the newest KEEP_MIN: always kept
  firsts_of_days > "$DIR/.rotate.first"
  while read -r f; do
    e=$(name_epoch "$f")
    [ -n "$e" ] || continue # not ours: never deleted
    age=$((t - e))
    grep -q -x -F "$f" "$DIR/.rotate.keep" && continue
    [ "$age" -lt $((KEEP_ALL_HOURS * 3600)) ] && continue
    grep -q -x -F "$f" "$DIR/.rotate.first" && [ "$age" -lt $((KEEP_DAYS * 86400)) ] && continue
    rm -f "$f" && log "rotated: $(basename "$f")"
  done < "$DIR/.rotate.list"
  rm -f "$DIR/.rotate.list" "$DIR/.rotate.keep" "$DIR/.rotate.first"
  # only stale leftovers: a dump running in parallel (manual + scheduled) keeps its own .partial
  find "$DIR" -name '*.partial' -mmin +60 -exec rm -f {} + 2>/dev/null || true
}

newest() { ls -1 "$DIR"/"$DB"-*.dump 2>/dev/null | sort | tail -n 1; }

# rclone reads the remote "r2" from these variables (no config file, nothing on disk).
r2_env() {
  export RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare
  export RCLONE_CONFIG_R2_ACCESS_KEY_ID="${R2_ACCESS_KEY_ID:?set R2_ACCESS_KEY_ID in .env}"
  export RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="${R2_SECRET_ACCESS_KEY:?set R2_SECRET_ACCESS_KEY in .env}"
  export RCLONE_CONFIG_R2_ENDPOINT="https://${R2_ACCOUNT_ID:?set R2_ACCOUNT_ID in .env}.r2.cloudflarestorage.com"
  export RCLONE_CONFIG_R2_NO_CHECK_BUCKET=true # the token may only write objects, not list buckets
}

gb() { awk -v b="$1" 'BEGIN { printf "%.2f GB", b / 1e9 }'; }

# Bytes in the whole bucket (every object, whatever its name) from `rclone size --json`. Parsed strictly (the
# image has no jq): output we do not recognise, or objects without a size, stop the upload instead of passing.
# Only stdout is parsed: rclone writes notices to stderr (v1.76: "Config file ... not found - using defaults").
r2_used() {
  err="$DIR/.offsite.size-err"
  out=$(timeout "$OFFSITE_TIMEOUT" rclone size "r2:$R2_BUCKET" --json 2>"$err") ||
    { echo "cannot count the bucket size: $(tail -n 3 "$err")"; rm -f "$err"; return 1; }
  rm -f "$err"
  out=$(echo "$out" | tr -d ' \t\r\n')
  case "$out" in '{'*'}') ;; *) echo "cannot count the bucket size: unexpected output [$out]"; return 1 ;; esac
  case "$out" in *'"sizeless":0,'* | *'"sizeless":0}') ;; *)
    echo "cannot count the bucket size: objects without a size, or no \"sizeless\" in [$out]"; return 1 ;;
  esac
  b=$(echo "$out" | sed -n 's/.*[{,]"bytes":\([0-9][0-9]*\)[,}].*/\1/p')
  is_uint "$b" && [ "${#b}" -le 15 ] || { echo "cannot count the bucket size: no byte count in [$out]"; return 1; }
  echo "$b"
}

# Recent dumps (last 72 h), names relative to DIR: the list `rclone copy` sends (it skips what is already there).
# The age filter is here, not `--max-age`: rclone refuses any other filter next to --files-from-raw.
recent() { (cd "$DIR" && find . -maxdepth 1 -name "$DB-*.dump" -mmin -4320 | sed 's|^\./||' | sort); }
sum_bytes() { (cd "$DIR" && while read -r n; do stat -c %s "$n"; done) | awk '{ s += $1 } END { print s + 0 }'; }

# One upload: count the bucket, refuse past the cap, copy. Returns 0 ok, 1 failed, 3 stopped at the cap.
offsite_run() {
  for v in "$R2_MAX_BYTES" "$R2_WARN_BYTES" "$R2_RECENT_DAYS" "$R2_DAILY_DAYS"; do
    is_uint "$v" || { echo "R2_MAX_BYTES, R2_WARN_BYTES, R2_RECENT_DAYS, R2_DAILY_DAYS must be whole numbers"; return 1; }
  done
  r2_env || return 1
  used=$(r2_used) || { echo "$used"; return 1; }
  recent > "$DIR/.offsite.recent" || return 1
  : > "$DIR/.offsite.daily"
  if [ "$R2_DAILY_DAYS" -gt 0 ]; then
    firsts_of_days | sed 's|.*/||' | grep -x -F -f "$DIR/.offsite.recent" > "$DIR/.offsite.daily" || true
  fi
  # an upper bound: what is already in the bucket is counted again
  new=$(($(sum_bytes < "$DIR/.offsite.recent") + $(sum_bytes < "$DIR/.offsite.daily")))
  per_day=1
  [ "$EVERY" -gt 0 ] && per_day=$((1440 / EVERY))
  n=$(newest)
  last=0
  [ -n "$n" ] && last=$(stat -c %s "$n")
  forecast=$((last * (per_day * R2_RECENT_DAYS + R2_DAILY_DAYS)))
  echo "$used $forecast $last $(date +%s)" > "$USAGE"
  # Checked on every run from the bucket itself, never from a counter kept here. Two runs at once (a manual
  # `pgtool offsite` during a scheduled one) can both pass: at most one more batch, the margin cap -> 10 GB covers it.
  if [ $((used + new)) -gt "$R2_MAX_BYTES" ]; then
    echo "R2 full: $(gb "$used") in the bucket + $(gb "$new") to send > cap $(gb "$R2_MAX_BYTES"); nothing sent"
    return 3
  fi
  timeout "$OFFSITE_TIMEOUT" rclone copy "$DIR" "r2:$R2_BUCKET" --files-from-raw "$DIR/.offsite.recent" \
    --immutable --retries 3 --low-level-retries 5 || return 1
  if [ -s "$DIR/.offsite.daily" ]; then
    # from the local file, not a server-side copy: daily/ does not depend on the other object
    timeout "$OFFSITE_TIMEOUT" rclone copy "$DIR" "r2:$R2_BUCKET/daily" --files-from-raw "$DIR/.offsite.daily" \
      --immutable --retries 3 --low-level-retries 5 || return 1
  fi
  echo "R2: $(gb "$used") of cap $(gb "$R2_MAX_BYTES") before this upload, forecast $(gb "$forecast")"
}

# Copy recent dumps to the bucket. Names are unique and never rewritten (`--immutable`), so a bucket lock
# (retention rule) does not get in the way; anything a failed run missed goes with the next one. The cap is checked
# here, not in the daemon, so a manual `pgtool offsite` cannot go past it either.
offsite() {
  [ -n "$R2_BUCKET" ] || { rm -f "$FAILED" "$OK" "$FULL" "$USAGE"; return 0; }
  # not `msg=$(…); rc=$?`: under set -e a failing assignment would end the script before the failure is recorded
  if msg=$(offsite_run 2>&1); then rc=0; else rc=$?; fi
  msg=$(printf '%s\n' "$msg" | grep -v 'NOTICE: Config file' || true) # rclone v1.76 says this on every call
  rm -f "$DIR/.offsite.recent" "$DIR/.offsite.daily"
  if [ "$rc" = 0 ]; then
    date '+%Y-%m-%d %H:%M:%S %Z' > "$OK"
    rm -f "$FAILED" "$FULL"
    log "offsite ok: r2:$R2_BUCKET; $msg"
  elif [ "$rc" = 3 ]; then
    { date '+%Y-%m-%d %H:%M:%S %Z'; echo "$msg"; } > "$FULL"
    rm -f "$FAILED"
    log "offsite STOPPED: $msg"
    return 1
  else
    msg=$(echo "$msg" | tail -n 5 | mask)
    { date '+%Y-%m-%d %H:%M:%S %Z'; echo "$msg"; } > "$FAILED"
    rm -f "$FULL" # the current reason, not an old stop; a full bucket shows again at the next good count
    log "offsite FAILED (r2:$R2_BUCKET):"
    echo "$msg"
    return 1
  fi
}

offsite_verify() {
  [ -n "$R2_BUCKET" ] || { echo "R2_BUCKET is not set" >&2; return 2; }
  r2_env || return 1
  # --files-only: without it lsf also lists the folder "daily/", which sorts after "bar-…" and was taken as the dump
  list=$(rclone lsf "r2:$R2_BUCKET" --files-only --include "$DB-*.dump" --max-age 72h) || { log "offsite-verify FAILED: cannot list"; return 1; }
  name=$(echo "$list" | sort | tail -n 1)
  [ -n "$name" ] || { log "offsite-verify FAILED: no dump of the last 3 days in r2:$R2_BUCKET"; return 1; }
  tmpd=$(mktemp -d) || return 1
  rclone copyto "r2:$R2_BUCKET/$name" "$tmpd/$name" || { rm -rf "$tmpd"; log "offsite-verify FAILED: download"; return 1; }
  log "offsite-verify: downloaded $name"
  verify_file "$tmpd/$name" || { rm -rf "$tmpd"; log "offsite-verify FAILED: restore of $name"; return 1; }
  rm -rf "$tmpd"
}

health_check() {
  stale=$(stale_min)
  find "$DIR" -name "$DB-*.dump" -mmin -"$stale" | grep -q . || {
    echo "no dump in the last $stale minutes"
    return 1
  }
  [ -n "$R2_BUCKET" ] || return 0
  used="" forecast="" last="" at=""
  [ -s "$USAGE" ] && read -r used forecast last at < "$USAGE"
  if is_uint "$used" && is_uint "$forecast" && is_uint "$last"; then
    echo "R2: $(gb "$used") of cap $(gb "$R2_MAX_BYTES") (warn at $(gb "$R2_WARN_BYTES")), forecast $(gb "$forecast")" \
      "at $(awk -v b="$last" 'BEGIN { printf "%.2f MB", b / 1e6 }') per dump; counted $(date -d "@$at" '+%Y-%m-%d %H:%M %Z')"
  else
    echo "R2: size not counted yet"
  fi
  if [ -e "$FULL" ]; then
    echo "uploads stopped at the cap since:"
    cat "$FULL"
    return 1
  fi
  if [ -e "$FAILED" ]; then
    echo "offsite copy failing since:"
    cat "$FAILED"
    return 1
  fi
  [ -n "$(find "$OK" -mmin -"$stale" 2>/dev/null)" ] || {
    echo "no successful offsite copy in the last $stale minutes"
    return 1
  }
  if [ -e "$DIR/.verify-failed" ]; then
    echo "monthly restore check from the bucket failed:"
    cat "$DIR/.verify-failed"
    return 1
  fi
  # early signals: uploads still go on, but someone has to act before the cap
  is_uint "$used" && is_uint "$forecast" || return 0 # not counted yet: the checks above already cover a failure
  if [ "$used" -gt "$R2_WARN_BYTES" ]; then
    echo "R2 nearly full: $(gb "$used") in the bucket, warn at $(gb "$R2_WARN_BYTES"), uploads stop at $(gb "$R2_MAX_BYTES")"
    return 1
  fi
  if [ "$forecast" -gt "$R2_MAX_BYTES" ]; then
    echo "R2 forecast $(gb "$forecast") > cap $(gb "$R2_MAX_BYTES"): dumps grew, keep fewer or raise the cap"
    return 1
  fi
}

# The healthcheck: prints what health_check found and leaves it for the Settings page.
health() {
  if out=$(health_check 2>&1); then rc=0; else rc=$?; fi
  out=$(echo "$out" | mask)
  [ -z "$out" ] || echo "$out"
  write_status "$rc" "$out" || true # a status file it cannot write must not turn the healthcheck red
  return "$rc"
}

# backup.env: key=value, whole numbers only, times as epoch seconds; problem.txt: the reason as plain text (without
# the "R2: ..." info line), at most 500 bytes. Each written to a temporary file in the same folder, then renamed.
write_status() { # RC OUTPUT
  [ -d "$STATUS_DIR" ] || return 0
  r2=0
  [ -n "$R2_BUCKET" ] && r2=1
  used="" forecast="" last="" at=""
  if [ -s "$USAGE" ]; then read -r used forecast last at < "$USAGE" || true; fi
  healthy=0
  [ "$1" = 0 ] && healthy=1
  tmp="$STATUS_DIR/.backup.env.$$"
  {
    echo "checked_at=$(now)"
    echo "healthy=$healthy"
    echo "r2=$r2"
    if [ "$r2" = 1 ] && is_uint "$used" && is_uint "$forecast" && is_uint "$at"; then
      echo "used_bytes=$used"
      echo "cap_bytes=$R2_MAX_BYTES"
      echo "warn_bytes=$R2_WARN_BYTES"
      echo "forecast_bytes=$forecast"
      echo "counted_at=$at"
    fi
  } > "$tmp" && chmod 0644 "$tmp" && mv -f "$tmp" "$STATUS_DIR/backup.env" || { rm -f "$tmp"; return 1; }
  tmp="$STATUS_DIR/.problem.txt.$$"
  { [ -z "$2" ] || printf '%s\n' "$2" | grep -v '^R2: ' | head -c 500; } > "$tmp" && chmod 0644 "$tmp" && mv -f "$tmp" "$STATUS_DIR/problem.txt" ||
    { rm -f "$tmp"; return 1; }
}

# Restore the newest dump from the bucket and record the result where health reads it: a good restore clears
# "Problem" (.verify-failed) and counts as this month's check; a failed one sets it. The monthly check and a manual
# `pgtool offsite-verify` both go through here, so a manual check after a fix clears the problem (owner, reply 493).
verify_and_record() {
  month=$(date '+%Y%m')
  if out=$(offsite_verify 2>&1); then
    echo "$out"
    echo "$month" > "$DIR/.verified-month"
    rm -f "$DIR/.verify-failed"
  else
    echo "$out"
    { date '+%Y-%m-%d %H:%M:%S %Z'; echo "$out" | tail -n 5; } > "$DIR/.verify-failed"
    return 1
  fi
}

# Once a month, after the first scheduled dump: restore the newest dump from the bucket into a scratch database.
monthly_verify() {
  [ -n "$R2_BUCKET" ] || return 0
  [ "$(cat "$DIR/.verified-month" 2>/dev/null || true)" = "$(date '+%Y%m')" ] && return 0
  verify_and_record || log "offsite-verify FAILED, retried with the next dump"
}

daemon() {
  case "$AT" in
    [01][0-9]:[0-5][0-9] | 2[0-3]:[0-5][0-9]) ;;
    *) log "BACKUP_AT must be HH:MM, 24-hour, e.g. 04:00 (got '$AT')"; exit 1 ;;
  esac
  is_uint "$EVERY" && [ "$EVERY" -le 1440 ] || { log "BACKUP_EVERY_MIN must be 0..1440 (got '$EVERY')"; exit 1; }
  for v in "$KEEP_DAYS" "$KEEP_ALL_HOURS" "$KEEP_MIN"; do
    is_uint "$v" || { log "BACKUP_KEEP_DAYS, BACKUP_KEEP_ALL_HOURS, BACKUP_KEEP_MIN must be whole numbers"; exit 1; }
  done
  if [ "$EVERY" -gt 0 ]; then sched="every $EVERY minutes"; first=$EVERY; else sched="daily at $AT"; first=1440; fi
  off="no off-site copy"
  [ -n "$R2_BUCKET" ] && off="off-site copy to r2:$R2_BUCKET (cap $(gb "$R2_MAX_BYTES"))"
  log "backup daemon: $sched ($(date +%Z)); keep all for $KEEP_ALL_HOURS h, one a day for $KEEP_DAYS days," \
    "at least $KEEP_MIN dumps; $off; into $DIR"
  until pg_isready -q; do sleep 2; done
  n=$(newest)
  if [ -z "$n" ] || [ -n "$(find "$n" -mmin +"$first")" ]; then dump || log "dump FAILED"; fi
  last=""
  while true; do
    if [ "$EVERY" -gt 0 ]; then
      # slots counted from local midnight, so 30 gives :00 and :30 every hour
      h=$(date '+%H') m=$(date '+%M')
      mins=$((${h#0} * 60 + ${m#0}))
      slot="$(date '+%Y%m%d')-$((mins / EVERY))"
      due=$([ "$last" != "" ] && [ "$slot" != "$last" ] && echo 1 || echo 0)
      [ "$last" = "" ] && last=$slot # the start dump above covers the current slot
    else
      slot=$(date '+%Y%m%d')
      due=$([ "$(date '+%H:%M')" = "$AT" ] && [ "$last" != "$slot" ] && echo 1 || echo 0)
    fi
    if [ "$due" = 1 ]; then
      dump || log "dump FAILED"
      last=$slot
      monthly_verify
    fi
    sleep 20
  done
}

restore_into() { # FILE TARGETDB
  psql_admin -c "DROP DATABASE IF EXISTS \"$2\"" || return 1
  psql_admin -c "CREATE DATABASE \"$2\"" || return 1
  pg_restore --no-owner --exit-on-error -d "$2" "$1" || return 1
}

counts() { # DB
  psql -X -q -t -A -F ' ' -d "$1" -c "
    select 'users', count(*) from users union all
    select 'products', count(*) from products union all
    select 'locations', count(*) from locations union all
    select 'documents', count(*) from stock_documents union all
    select 'movements', count(*) from stock_movements union all
    select 'inventories', count(*) from inventories union all
    select 'balance_mismatches', count(*) from (
      select b.product_id, b.location_id from stock_balances b
      left join stock_movements m on m.product_id = b.product_id and m.location_id = b.location_id
      group by b.product_id, b.location_id, b.qty_base having b.qty_base <> coalesce(sum(m.delta_base), 0)) x"
}

verify_file() { # FILE
  scratch="${DB}_restorecheck"
  restore_into "$1" "$scratch" || { psql_admin -c "DROP DATABASE IF EXISTS \"$scratch\"" || true; return 1; }
  log "restored $(basename "$1") into $scratch:"
  c=$(counts "$scratch") || { psql_admin -c "DROP DATABASE \"$scratch\"" || true; return 1; }
  echo "$c"
  psql_admin -c "DROP DATABASE \"$scratch\"" || return 1
  # restored, but the stock does not add up: not a good backup
  echo "$c" | grep -qx 'balance_mismatches 0' || { log "verify FAILED: balance_mismatches is not 0"; return 1; }
}

need_file() {
  [ -n "${1:-}" ] || { echo "usage: $0 $cmd FILE" >&2; exit 2; }
  case "$1" in /*) f="$1" ;; *) f="$DIR/$(basename "$1")" ;; esac
  [ -f "$f" ] || { echo "no such dump: $f" >&2; exit 2; }
}

cmd="${1:-daemon}"
case "$cmd" in
  daemon) daemon ;;
  # called in a condition, exactly as the daemon calls them (set -e is off inside): the tests then cover that case
  dump) dump || exit 1 ;;
  list) ls -lh "$DIR"/"$DB"-*.dump 2>/dev/null || echo "no dumps in $DIR" ;;
  rotate) rotate ;;
  offsite) offsite ;;
  offsite-verify) # no bucket is a setup error, not a failed check: nothing is recorded
    [ -n "$R2_BUCKET" ] || { echo "R2_BUCKET is not set" >&2; exit 2; }
    verify_and_record || exit 1 ;;
  monthly-verify) monthly_verify ;; # what the daemon runs after a dump; for tests
  health) health ;;
  verify)
    need_file "${2:-}"
    verify_file "$f" || exit 1
    ;;
  restore)
    need_file "${2:-}"
    [ "${3:-}" = "--yes" ] || { echo "This replaces database $DB with $(basename "$f"). Add --yes to confirm." >&2; exit 2; }
    new="${DB}_restoring"
    old="${DB}_before_$(date '+%Y%m%d_%H%M%S')"
    restore_into "$f" "$new"
    psql_admin -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$DB' AND pid <> pg_backend_pid()" >/dev/null
    psql_admin -c "ALTER DATABASE \"$DB\" RENAME TO \"$old\""
    psql_admin -c "ALTER DATABASE \"$new\" RENAME TO \"$DB\""
    log "restored $(basename "$f") into $DB; previous database kept as $old"
    counts "$DB"
    echo "When everything looks right, free the space: docker compose exec backup psql -d postgres -c 'DROP DATABASE \"$old\"'"
    ;;
  *) echo "unknown command: $cmd" >&2; exit 2 ;;
esac
