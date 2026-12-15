#!/bin/sh
# Backups for the bar inventory database (architecture section 9). Runs inside the `backup` container.
#
#   pgtool.sh daemon            dump on schedule (BACKUP_EVERY_MIN, or daily at BACKUP_AT), and on start if the
#                               newest dump is older than one interval; each dump is then copied off-site (R2_*)
#   pgtool.sh dump              make one dump now (and copy it off-site)
#   pgtool.sh list              list dumps
#   pgtool.sh rotate            apply the retention rules now
#   pgtool.sh offsite           copy dumps of the last 3 days that are not in the bucket yet
#   pgtool.sh offsite-verify    download the newest dump from the bucket and `verify` it
#   pgtool.sh health            exit 1 when backups are stale or the off-site copy is failing (healthcheck)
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
FAILED="$DIR/.offsite-failed"
OK="$DIR/.offsite-ok"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S %Z') $*"; }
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

rotate() {
  t=$(now)
  ls -1 "$DIR"/"$DB"-*.dump 2>/dev/null | sort > "$DIR/.rotate.list" || true
  tail -n "$KEEP_MIN" "$DIR/.rotate.list" > "$DIR/.rotate.keep" # the newest KEEP_MIN: always kept
  # oldest first: the first dump of each day is the one the daily tier keeps
  prev_day=""
  while read -r f; do
    e=$(name_epoch "$f")
    [ -n "$e" ] || continue # not ours: never deleted
    day=$(basename "$f" | sed "s/^$DB-\([0-9]\{8\}\)-.*/\1/")
    first=0
    if [ "$day" != "$prev_day" ]; then first=1; prev_day=$day; fi
    age=$((t - e))
    grep -q -x -F "$f" "$DIR/.rotate.keep" && continue
    [ "$age" -lt $((KEEP_ALL_HOURS * 3600)) ] && continue
    [ "$first" = 1 ] && [ "$age" -lt $((KEEP_DAYS * 86400)) ] && continue
    rm -f "$f" && log "rotated: $(basename "$f")"
  done < "$DIR/.rotate.list"
  rm -f "$DIR/.rotate.list" "$DIR/.rotate.keep"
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

# Copy recent dumps to the bucket. Names are unique and never rewritten (`--immutable`), so a bucket lock
# (retention rule) does not get in the way; anything a failed run missed goes with the next one.
offsite() {
  [ -n "$R2_BUCKET" ] || { rm -f "$FAILED" "$OK"; return 0; }
  if msg=$({ r2_env && timeout "$OFFSITE_TIMEOUT" rclone copy "$DIR" "r2:$R2_BUCKET" \
      --include "$DB-*.dump" --max-age 72h --immutable --retries 3 --low-level-retries 5; } 2>&1); then
    date '+%Y-%m-%d %H:%M:%S %Z' > "$OK"
    rm -f "$FAILED"
    log "offsite ok: r2:$R2_BUCKET"
  else
    { date '+%Y-%m-%d %H:%M:%S %Z'; echo "$msg" | tail -n 5; } > "$FAILED"
    log "offsite FAILED (r2:$R2_BUCKET):"
    echo "$msg" | tail -n 5
    return 1
  fi
}

offsite_verify() {
  [ -n "$R2_BUCKET" ] || { echo "R2_BUCKET is not set" >&2; return 2; }
  r2_env || return 1
  list=$(rclone lsf "r2:$R2_BUCKET" --include "$DB-*.dump" --max-age 72h) || { log "offsite-verify FAILED: cannot list"; return 1; }
  name=$(echo "$list" | sort | tail -n 1)
  [ -n "$name" ] || { log "offsite-verify FAILED: no dump of the last 3 days in r2:$R2_BUCKET"; return 1; }
  tmpd=$(mktemp -d) || return 1
  rclone copyto "r2:$R2_BUCKET/$name" "$tmpd/$name" || { rm -rf "$tmpd"; log "offsite-verify FAILED: download"; return 1; }
  log "offsite-verify: downloaded $name"
  verify_file "$tmpd/$name" || { rm -rf "$tmpd"; log "offsite-verify FAILED: restore of $name"; return 1; }
  rm -rf "$tmpd"
}

health() {
  stale=$(stale_min)
  find "$DIR" -name "$DB-*.dump" -mmin -"$stale" | grep -q . || {
    echo "no dump in the last $stale minutes"
    return 1
  }
  [ -n "$R2_BUCKET" ] || return 0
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
}

# Once a month, after the first scheduled dump: restore the newest dump from the bucket into a scratch database.
monthly_verify() {
  [ -n "$R2_BUCKET" ] || return 0
  month=$(date '+%Y%m')
  [ "$(cat "$DIR/.verified-month" 2>/dev/null || true)" = "$month" ] && return 0
  if out=$(offsite_verify 2>&1); then
    echo "$out"
    echo "$month" > "$DIR/.verified-month"
    rm -f "$DIR/.verify-failed"
  else
    echo "$out"
    { date '+%Y-%m-%d %H:%M:%S %Z'; echo "$out" | tail -n 5; } > "$DIR/.verify-failed"
    log "offsite-verify FAILED, retried with the next dump"
  fi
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
  [ -n "$R2_BUCKET" ] && off="off-site copy to r2:$R2_BUCKET"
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
  offsite-verify) offsite_verify || exit 1 ;;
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
