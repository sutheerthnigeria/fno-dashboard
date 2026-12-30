#!/bin/sh
set -eu
umask 077
BASE=/home/deploy
DATA=$BASE/private-research
PY=$BASE/research-venv/bin/python
chmod 700 "$BASE/refresh_research_web.sh"
existing=$(crontab -l 2>/dev/null || true)
if ! printf '%s\n' "$existing" | grep -q '# private-research-web'; then
  {
    printf '%s\n' "$existing"
    printf '%s\n' '# private-research-web'
    printf '%s\n' "*/5 * * * * /usr/bin/flock -n $DATA/web-server.lock $PY $BASE/research_web_server.py $DATA/research-app.html >> $DATA/research-web-server.log 2>&1"
    printf '%s\n' "45 14,17 * * 1-5 /usr/bin/flock -n $DATA/web-build.lock $BASE/refresh_research_web.sh >> $DATA/research-web-build.log 2>&1"
  } | crontab -
fi
nohup /usr/bin/flock -n "$DATA/web-server.lock" "$PY" "$BASE/research_web_server.py" "$DATA/research-app.html" >> "$DATA/research-web-server.log" 2>&1 < /dev/null &
echo "Private web service started or already running"
