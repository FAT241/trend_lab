#!/usr/bin/env bash
set -euo pipefail
project=/mnt/new_images/trend-lab
cd "$project"
printf '\nDang khoi dong Trend Lab...\n'
if ! systemctl is-active --quiet trend-lab; then
  sudo systemctl start trend-lab
fi
docker compose up -d --no-build
ready=0
for ((attempt=0; attempt<45; attempt++)); do
  if curl -fsS --max-time 2 http://127.0.0.1:8080/healthz >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if (( ! ready )); then
  printf '\nWeb chua san sang. Kiem tra: docker compose logs --tail 50 web\n' >&2
  exit 1
fi
ip=$(ip -4 route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}')
base="http://${ip:-192.168.242.129}:8080"
verify_tunnel() {
  local tries=$1 cid started candidate reply i
  cid=$(docker compose ps -q cloudflared)
  [[ -n "$cid" ]] || return 1
  started=$(docker inspect -f '{{.State.StartedAt}}' "$cid") || return 1
  for ((i=0; i<tries; i++)); do
    candidate=$(docker logs --since "$started" "$cid" 2>&1 |
      sed -nE 's@.*https://([a-z0-9-]+\.trycloudflare\.com)[[:space:]]*\|.*@https://\1@p' | tail -n 1)
    if [[ -n "$candidate" ]]; then
      reply=$(curl -fsS --connect-timeout 2 --max-time 4 "$candidate/healthz" 2>/dev/null) || reply=''
      if [[ "$reply" == '{"status":"ok"}' ]]; then printf '%s' "$candidate"; return 0; fi
    fi
    sleep 2
  done
  return 1
}
# Serialize tunnel recovery when multiple terminals run start simultaneously.
exec 9<"$project/deploy"
flock 9
public_url=''
if ! public_url=$(verify_tunnel 3); then
  printf 'Link Cloudflare chua truy cap duoc. Dang ket noi lai tunnel...\n'
  if docker compose up -d --no-deps --force-recreate cloudflared; then
    public_url=$(verify_tunnel 15) || public_url=''
  fi
fi
if ! docker compose exec -T web python - "$public_url" <<'PY'
import sys
from app.db import connect,runtime
with connect() as db:runtime(db,'public_url',dict(url=sys.argv[1]))
PY
then printf 'Chua cap nhat duoc link thong bao; server van tiep tuc chay.\n'; fi
flock -u 9
exec 9<&-
printf '\n=====================================================\n'
printf '  TREND LAB DANG CHAY\n'
printf '=====================================================\n'
if [[ -n "$public_url" ]]; then
  printf '  LINK GUI BAN BE: %s/\n' "$public_url"
  printf '  Link doi khi tunnel khoi dong lai; Ctrl+C khong tat tunnel.\n'
else
  printf '  Link Cloudflare chua san sang. Xem: docker compose logs cloudflared\n'
fi
printf '  Giao dien:   %s/\n' "$base"
printf '  Du lieu:     %s/data\n' "$base"
printf '  Blog AI:     %s/blog\n' "$base"
printf '  Nhat ky:     %s/logs\n' "$base"
printf '  Quan tri:    %s/admin\n' "$base"
printf '\nMo cac link tren bang Chrome/Edge tren Windows.\n'
printf 'Project van chay khi dong CMD hoac thoat SSH.\n'
printf 'Ctrl+C: thoat xem log, KHONG tat server.\n'
printf 'Trang thai kiem tra moi 30 giay; theo doi lay mau video moi 5 phut, kiem tra bang pho bien moi 5 phut.\n\n'
docker compose ps

python3 -u - <<'PY' &
import json,time,urllib.request
from datetime import datetime
while True:
    stamp=datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %z')
    try:
        with urllib.request.urlopen('http://127.0.0.1:8080/api/status',timeout=8) as response:
            status=json.load(response)
        counts=status['counts']
        online=sum(bool(worker['online']) for worker in status['workers'])
        print(f"[{stamp}] [TRANG THAI] Web OK | dich vu online {online}/{len(status['workers'])} | mau {counts['observations']} | cho {counts['pending']} | dang xu ly {counts['running']} | het luot thu {counts['dead']} | mau video moi: {'CO' if status['live_fresh'] else 'CHUA CO'}",flush=True)
    except Exception as error:
        print(f'[{stamp}] [CANH BAO] Khong doc duoc trang thai server: {type(error).__name__}',flush=True)
    time.sleep(30)
PY
status_pid=$!
cleanup() {
  kill "$status_pid" 2>/dev/null || true
  wait "$status_pid" 2>/dev/null || true
  printf '\nDa thoat xem log. Server van chay nen; go start de xem lai.\n'
}
trap cleanup EXIT
trap 'exit 0' INT TERM
docker compose logs --follow --tail 8 --timestamps
