#!/bin/sh
# Private, best-effort snapshots. Existing snapshots survive failed fetches.
umask 077
PY=/home/deploy/research-venv/bin/python
HOMEBASE=/home/deploy
DATA=/home/deploy/private-research
status=0
"$PY" "$HOMEBASE/symbol_history.py" --folder "$DATA/symbol-history" sync || status=1
"$PY" "$HOMEBASE/corporate_actions_stage.py" "$DATA/corporate-actions" || status=1
"$PY" "$HOMEBASE/annual_financials_stage.py" "$DATA/annual-financials-exploratory" || status=1
if [ "$status" -eq 0 ]; then
    "$PY" "$HOMEBASE/build_private_research_index.py" "$DATA" || status=1
fi
exit "$status"
