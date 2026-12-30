#!/bin/sh
set -eu
umask 077
BASE=/home/deploy
DATA=$BASE/private-research
chmod 700 "$BASE/refresh_private_quotes.sh"
existing=$(crontab -l 2>/dev/null || true)
if ! printf '%s\n' "$existing" | grep -q '# private-smartapi-quotes'; then
  {
    printf '%s\n' "$existing"
    printf '%s\n' '# private-smartapi-quotes'
    printf '%s\n' "*/20 4-10 * * 1-5 $BASE/refresh_private_quotes.sh fo >> $DATA/quote-refresh.log 2>&1"
    printf '%s\n' "10 11,13,16,18 * * 1-5 $BASE/refresh_private_quotes.sh fo >> $DATA/quote-refresh.log 2>&1"
    printf '%s\n' "50 11,14,17 * * 1-5 $BASE/refresh_private_quotes.sh equity >> $DATA/quote-refresh.log 2>&1"
    printf '%s\n' "20 13,16,18 * * 1-5 $BASE/refresh_private_quotes.sh equity >> $DATA/quote-refresh.log 2>&1"
  } | crontab -
fi
echo "Private quote refresh scheduled"
