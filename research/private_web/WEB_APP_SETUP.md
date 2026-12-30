# Private Equity Research Web App

This prototype serves a read-only, loopback-only dashboard from locally staged
data. It never places orders. No market data or credentials are included here.
The scripts currently assume the deploy user and paths under `/home/deploy`.
Review and change those paths before installing on another host.

## Prerequisites

- Linux, Python 3, a virtual environment at `/home/deploy/research-venv`
- PyArrow available to the dashboard build process
- A private directory at `/home/deploy/private-research`, mode 700
- Monthly NSE archive Parquet files under `nse-archive` with the columns used
  by `research_web_build.py`
- Permission to use each source for the intended research workflow

The reference build requires the three staged snapshots. Run the scripts from
this directory with the virtual environment Python.

```sh
DATA=/home/deploy/private-research
PY=/home/deploy/research-venv/bin/python
umask 077
"$PY" symbol_history.py --folder "$DATA/symbol-history" sync
"$PY" corporate_actions_stage.py "$DATA/corporate-actions"
"$PY" annual_financials_stage.py "$DATA/annual-financials-exploratory"
"$PY" build_private_research_index.py "$DATA"
"$PY" refresh_nse_tail.py
"$PY" research_web_build.py "$DATA" research_web_template.html
"$PY" research_web_server.py "$DATA/research-app.html"
```

For a remote VPS, forward the loopback port from your computer

```sh
ssh -N -L 127.0.0.1:8081:127.0.0.1:8081 deploy@YOUR_VPS
```

Open http://127.0.0.1:8081 on your computer. Keep the SSH session open.
The server exposes only the dashboard and a health endpoint.

## Automation

The supplied shell scripts assume the files are installed directly under
`/home/deploy`. Copy the runtime scripts and template there before running
`install_private_research_web.sh` as deploy. It preserves the existing
crontab and adds a service watchdog and weekday rebuilds. Configure the
separate `refresh_research_snapshots.sh` job to run weekly under a lock.
Set `PYTHONPATH` in `refresh_research_web.sh` to the location of PyArrow.
Check the private build logs and source dates regularly.

## Unified F&O workspace

The dashboard includes the existing F&O frontend under `/fo/` in the same
private web workspace. It reads a separate mirror of the public repository's
main branch. The mirror contains published snapshots and does not grant access
to private broker data. The F&O end-of-day date and live quote timestamp may
differ. The chart library is served locally.

For the current VPS layout, clone the mirror before running
`install_fo_integration.sh`

```sh
git clone --depth 1 --filter=blob:none --sparse https://github.com/sutheerthnigeria/fno-dashboard.git /home/deploy/fo-dashboard-mirror
git -C /home/deploy/fo-dashboard-mirror sparse-checkout set site
sh /home/deploy/install_fo_integration.sh
```

Install the runtime scripts under `/home/deploy` first. The installer adds a
weekday mirror refresh under a lock, rebuilds the equity snapshot and restarts
the private web service. The existing public F&O workflow remains independent.
The server allowlists frontend assets and rejects filesystem browsing.

SmartAPI documents active F&O candles and quotes, historical OI for live
contracts, and NSE option Greeks. Expired-contract historical availability is
not guaranteed. FYERS Prime is optional for deeper expired F&O history and
higher limits. Check provider terms and current prices before subscribing.

- [SmartAPI historical and OI documentation](https://smartapi.angelbroking.com/docs/Historical)
- [FYERS expired F&O data](https://support.fyers.in/portal/en/kb/articles/how-do-i-get-data-for-expired-f-o-contracts)
- [FYERS Prime limits and pricing](https://support.fyers.in/portal/en/kb/articles/what-is-fyers-prime)

## Automatic private quote snapshots

`install_quote_refresh.sh` schedules read-only SmartAPI futures snapshots
during market hours and broad equity snapshots after 15:45 IST. The quote
collector shares the existing scan lock and respects its cooldown and budget.
Run the scripts from `/home/deploy` after installing the private web app.
The legacy private bulk-scan cron slots were paused to prevent repeated rate
limits. `pause_legacy_scan_schedule.py` preserves a crontab backup before
making that change. The public F&O workflow is unaffected.

Equity snapshots use last-traded prices as provisional closes and require
same-day trade timestamps and minimum coverage. They have no delivery data.
Official archive rows take precedence when available. The F&O snapshot
contains current futures OI and retains daily observations for same-expiry
comparisons. Published historical charts can still lag. The browser checks
for new dashboard builds every minute.

## Limitations

Prices are unadjusted and ticker continuity is not resolved automatically.
The source archive can lag or omit sessions. Signals are exploratory and
thresholds are unvalidated. The watchlist records only sessions processed
after installation. Annual financials lack publication timestamps and
may include restatements. Quality proxies are heuristic, not validated
sector-aware rankings. Valuation, pledges, verified quarterly filings and
walk-forward validation remain incomplete.

Annual data attribution belongs to
[PhdSatyam/Phddata](https://github.com/PhdSatyam/Phddata), which states
CC BY 4.0. The underlying reports remain their publishers' property.
NSE archive and corporate-action snapshots come via
[Auto-Index-Constituents-Tracker](https://github.com/floyds1995/Auto-Index-Constituents-Tracker).
Verify exchange data rights before use or redistribution. Never commit
downloaded data, generated HTML, databases or credentials.
