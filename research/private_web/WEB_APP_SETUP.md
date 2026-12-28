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
