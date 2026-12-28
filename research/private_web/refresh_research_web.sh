#!/bin/sh
umask 077
export PYTHONPATH=/home/deploy/nse-audit-venv/lib/python3.14/site-packages
PY=/home/deploy/research-venv/bin/python
DATA=/home/deploy/private-research
"$PY" /home/deploy/refresh_nse_tail.py || exit 1
"$PY" /home/deploy/research_web_build.py "$DATA" /home/deploy/research_web_template.html
