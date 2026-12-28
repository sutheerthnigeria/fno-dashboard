#!/bin/sh
set -eu
umask 077
BASE=/home/deploy
DATA=$BASE/private-research
PY=$BASE/research-venv/bin/python
"$PY" "$BASE/sync_fo_mirror.py"
existing=$(crontab -l 2>/dev/null || true)
if ! printf '%s\n' "$existing" | grep -q '# private-fo-mirror'; then
  {
    printf '%s\n' "$existing"
    printf '%s\n' '# private-fo-mirror'
    printf '%s\n' "*/20 3-18 * * 1-5 /usr/bin/flock -n $DATA/fo-mirror.lock $PY $BASE/sync_fo_mirror.py >> $DATA/fo-mirror.log 2>&1"
  } | crontab -
fi
if ! printf '%s\n' "$existing" | grep -q '# private-fo-probe'; then
  current=$(crontab -l 2>/dev/null || true)
  {
    printf '%s\n' "$current"
    printf '%s\n' '# private-fo-probe'
    printf '%s\n' "*/5 * * * * /usr/bin/flock -n $DATA/scan.lock $PY $BASE/run_fo_probe_once.py >> $DATA/fo-probe.log 2>&1"
  } | crontab -
fi
export PYTHONPATH=$BASE/nse-audit-venv/lib/python3.14/site-packages
/usr/bin/flock -n "$DATA/web-build.lock" "$PY" "$BASE/research_web_build.py" "$DATA" "$BASE/research_web_template.html"
pattern='^/home/deploy/research-venv/bin/python /home/deploy/research_web_server.py '
pids=$(pgrep -f "$pattern" || true)
if [ -n "$pids" ]; then
  [ "$(printf '%s\n' "$pids" | wc -l)" -eq 1 ] || { echo "Multiple servers found"; exit 1; }
  kill "$pids"
  sleep 2
fi
nohup /usr/bin/flock -n "$DATA/web-server.lock" "$PY" "$BASE/research_web_server.py" "$DATA/research-app.html" >> "$DATA/research-web-server.log" 2>&1 < /dev/null &
sleep 2
curl -fsS http://127.0.0.1:8081/health
echo
