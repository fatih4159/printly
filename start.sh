#!/bin/sh
set -eu
umask 077
python app.py
ADMIN_IP=$(python lan.py)
if gunicorn --help | grep -q -- --no-control-socket; then export GUNICORN_CMD_ARGS=--no-control-socket; fi
while sleep 60; do
  python -c 'from app import admin,cleanup
with admin.app_context(): cleanup()'
done &
set -- -b 0.0.0.0:8080
if [ "${PRINTLY_TUNNEL:-}" = 1 ]; then set -- "$@" -b 127.0.0.1:8081; fi
gunicorn "$@" --timeout 45 app:guest &
guest=$!
gunicorn -b "${ADMIN_IP}:8787" --timeout 120 app:admin &
admin=$!
echo "Printly Admin: http://${ADMIN_IP}:8787/login (Start siehe Gunicorn Listening at)"
trap 'kill "$guest" "$admin"; exit' TERM INT
while kill -0 "$guest" 2>/dev/null && kill -0 "$admin" 2>/dev/null; do sleep 2; done
exit 1
