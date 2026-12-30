#!/bin/sh
set -eu
umask 077
BASE=/home/deploy
DATA=$BASE/private-research
PY=$BASE/research-venv/bin/python
mode=$1
/usr/bin/flock -n "$DATA/scan.lock" "$PY" "$BASE/collect_private_market_quotes.py" "$mode" || exit 1
if [ "$mode" = equity ]; then
  day=$(TZ=Asia/Kolkata date +%F)
  snapshot="$DATA/angel-market/$day.json"
  [ -f "$snapshot" ] || exit 0
  [ "$snapshot" -nt "$DATA/research-app.html" ] || exit 0
  export PYTHONPATH=$BASE/nse-audit-venv/lib/python3.14/site-packages
  /usr/bin/flock -n "$DATA/web-build.lock" "$PY" "$BASE/research_web_build.py" "$DATA" "$BASE/research_web_template.html"
fi
