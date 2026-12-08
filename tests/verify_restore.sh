#!/bin/sh
# Run inside the backup container. Restores only into a new verification DB.
set -eu
verify_db="trend_verify_$(date +%s)"
case "$verify_db" in trend_verify_[0-9]*) ;; *) exit 2;; esac
archive=$(find /backups -maxdepth 1 -type f -name 'trend-*.dump' | sort | tail -n 1)
test -n "$archive"
createdb "$verify_db"
trap 'dropdb --if-exists "$verify_db"' EXIT HUP INT TERM
pg_restore --no-owner --dbname="$verify_db" "$archive"
echo "RESTORE PASS: $archive -> isolated $verify_db"
psql -d "$verify_db" -c 'SELECT (SELECT count(*) FROM observations) AS observations, (SELECT count(*) FROM posts) AS posts, (SELECT count(*) FROM events) AS events;'
