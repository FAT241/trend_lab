#!/bin/sh
set -eu
umask 077
mkdir -p "$HOME" /tmp/.X11-unix
Xvfb :99 -screen 0 1366x768x24 -nolisten tcp &
xvfb_pid=$!
sleep 1
openbox >/tmp/openbox.log 2>&1 &
wm_pid=$!
x11vnc -display :99 -localhost -rfbport 5900 -rfbauth /run/secrets/browser_vnc -forever -shared -quiet >/tmp/vnc.log 2>&1 &
vnc_pid=$!
websockify --web=/usr/share/novnc 6080 127.0.0.1:5900 >/tmp/websockify.log 2>&1 &
proxy_pid=$!
python -m app.browser_session &
app_pid=$!
cleanup() {
  kill "$app_pid" "$proxy_pid" "$vnc_pid" "$wm_pid" "$xvfb_pid" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' INT TERM
while kill -0 "$app_pid" && kill -0 "$proxy_pid" && kill -0 "$vnc_pid" && kill -0 "$xvfb_pid"; do sleep 2; done
exit 1
