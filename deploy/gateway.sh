#!/bin/sh
set -eu
peer=100.107.92.5:8080
upstream=/tmp/trend-upstream.conf

write_upstream() {
  if [ "$1" = online ]; then
    printf 'server %s max_fails=1 fail_timeout=30s;\nserver web:8080 backup resolve;\n' "$peer"
  else
    printf 'server web:8080 resolve;\n'
  fi
}

write_upstream offline > "$upstream"
(
  previous=offline
  while sleep 15; do
    current=offline
    if [ "$(wget -T 3 -qO- "http://$peer/healthz" 2>/dev/null)" = '{"status":"ok"}' ]; then
      current=online
    fi
    if [ "$current" != "$previous" ]; then
      write_upstream "$current" > "$upstream.new"
      mv "$upstream.new" "$upstream"
      if nginx -t && nginx -s reload; then
        echo "Trend Lab gateway: node 4 $current"
        previous=$current
      fi
    fi
  done
) &
exec nginx -g 'daemon off;'
