#!/bin/sh
set -u
mkdir -p /backups
while true; do
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  file="/backups/trend-${stamp}.dump"
  if pg_dump --format=custom --no-owner --file="${file}.tmp"; then
    mv "${file}.tmp" "$file"
    echo "{\"level\":\"INFO\",\"event\":\"backup.completed\",\"at\":\"${stamp}\",\"file\":\"${file}\"}"
    find /backups -maxdepth 1 -type f -name 'trend-*.dump' -mtime +7 -delete
  else
    echo "{\"level\":\"ERROR\",\"event\":\"backup.failed\",\"at\":\"${stamp}\"}" >&2
  fi
  sleep 86400
done
