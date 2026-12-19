#!/bin/sh
set -eu
umask 077
python app.py
if gunicorn --help | grep -q -- --no-control-socket; then export GUNICORN_CMD_ARGS=--no-control-socket; fi
while sleep 60; do
  python -c 'from app import admin,cleanup
with admin.app_context(): cleanup()'
done &
gunicorn -b 0.0.0.0:8080 --timeout 45 app:guest &
guest=$!
gunicorn -b "${ADMIN_IP}:8787" --timeout 120 app:admin &
admin=$!
trap 'kill "$guest" "$admin"; exit' TERM INT
while kill -0 "$guest" && kill -0 "$admin"; do sleep 2; done
exit 1
