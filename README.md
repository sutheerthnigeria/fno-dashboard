# F&O Research Dashboard

A free website covering every NSE stock-futures stock: market pulse, OI buildup map, screener, sector view, and a page per stock (derivatives, price statistics, charts, goods-and-services tree).

## Equity research

See [the private NSE equity desk](research/README.md) for the optional daily scan, weekly watchlists, financial feed contract and offline archive replay. The F&O site runs independently.

## How it works

```
NSE end-of-day files ──► pipeline/fetch_nse.py ──► data/raw/        (not kept)
                                   │
StockEdge CSVs (optional) ─────────┤
                                   ▼
                         pipeline/build.py ──► data/daily/*.csv.gz  (one small summary per day, kept)
                                   │
                                   ▼
                         site/data/*.json  ──► site/ (index.html, app.js) ──► GitHub Pages
```

A GitHub Actions job (`.github/workflows/daily.yml`) runs at 19:10 and 22:10 IST on weekdays, downloads that day's NSE files, rebuilds the JSON and redeploys the site. Nothing has to run on your laptop.

### NSE files used (all public)
| Folder | File | Gives |
|---|---|---|
| fo | `BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip` | Futures and options OI, prices, expiries, lot sizes |
| cm | `BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip` | Cash-market OHLC, volume |
| deliv | `sec_bhavdata_full_DDMMYYYY.csv` | Delivery quantity and % |
| index | `ind_close_all_DDMMYYYY.csv` | Nifty 50 close (for beta and relative strength) |

### Metrics computed per stock per day
Futures OI (all expiries), OI change, OI trend (Long Buildup / Short Buildup / Short Covering / Long Unwinding / Neutral, "Agg." when |OI change| ≥ 5%), rollover %, basis %, days to expiry, call OI, put OI, PCR, max pain and highest call/put OI strikes (near expiry), volume and delivery vs 20-day average, returns (1W–1Y), 50/200-DMA, RSI(14), 20-day annualised volatility, 120-day beta vs Nifty, 1-month return vs Nifty, distance from 52-week high/low.

## One-time setup (free)

1. Create a free account at github.com.
2. Create a new **public** repository (e.g. `fno-dashboard`). GitHub Pages is free only for public repositories; the data in it is public NSE data.
3. Upload the contents of this folder to it (GitHub web: *Add file → Upload files*, drag everything in; or use GitHub Desktop).
   Then add the daily job: *Add file → Create new file*, name it `.github/workflows/daily.yml`, and paste in the contents of `daily-workflow.yml`.
4. In the repo: **Settings → Pages → Source: GitHub Actions**.
5. **Settings → Actions → General → Workflow permissions: Read and write**.
6. **Actions tab → Daily data update → Run workflow**, set days to `400` the first time to backfill ~16 months. Later runs are automatic.
7. The site appears at `https://<your-username>.github.io/fno-dashboard/`.

If NSE blocks GitHub's servers (the job will say "no F&O files present"), use the laptop route below and push the result.

## Run on your laptop instead

```
pip install -r requirements.txt
run_local.bat 400      # first time: backfill; later just run_local.bat
```
Opens the site at http://localhost:8765.

## StockEdge files
Put Derivative Analytics CSVs in `data/stockedge/`. They add sector, industry, market-cap category and StockEdge's own OI-trend label. They are git-ignored so your paid data is never published; only a small `data/sectors.csv` (symbol → sector) is kept so the cloud build has sector names.

## Goods-and-services trees
One JSON file per stock in `data/valuechain/` (see `MARUTI.json`). Each item can have `weight`, `driver` (price to track), `fno` (linked F&O symbols) and `other` (non-F&O companies), and `children` for the next level.

## Testing without NSE
```
FNO_ROOT=/tmp/demo python pipeline/make_demo_data.py --days 300   # simulated files
FNO_ROOT=/tmp/demo python pipeline/build.py --demo                 # site shows a DEMO banner
```

## Long-horizon price history, per-stock risk/return metrics, and indicator backtests

`data/daily/` only goes back to when this dashboard started tracking F&O (Oct 2025) — not
enough for a 5-year return, a real CAGR, or a 400-day EMA. `pipeline/fetch_price_history.py`
fills that gap by walking NSE's own cash-market and index archives day by day (as far back as
`--years` asks for; NSE's cash bhavcopy only exists as UDiFF from 29 Jul 2024 and in an older
legacy format before that, both handled), and caches one compact JSON per symbol under
`data/price_history/` (not the raw per-day files — those are parsed in-memory and discarded).

```
Actions tab → Price history backfill → Run workflow → years: 6   (one-time; later runs are incremental)
```

From that history:
- `pipeline/stock_metrics.py` → `data/stock_metrics.json`: annualised volatility, daily std
  dev, 1Y/3Y/5Y returns, 3Y/5Y/since-inception CAGR, beta and correlation vs Nifty 50 (trailing
  2 years), max drawdown, 52-week high/low. Merged into each stock's page (new "Long-term risk
  & returns" section) and a few columns on the screener. Anything that needs more history than
  has been backfilled yet is reported as `null`, not guessed.
- `pipeline/indicator_backtest.py` → `research/indicator_backtest_*.csv` + `_summary.json`: a
  parameter sweep against NIFTY 50 answering "which number is actually best for this
  indicator" — SMA/EMA for every period 1–400, 52-week-high/low event study, and an RSI(14)
  threshold grid — each split chronologically into a train half (where the "best" parameter is
  chosen) and a test half (where that choice is checked, not re-optimized). Read the module
  docstring before trusting a single number out of it: sweeping 400 periods and keeping the
  best one is a multiple-comparisons problem, and the summary reports the median edge across
  *all* periods alongside the best one specifically so a lone lucky period doesn't read as a
  real effect.

`daily.yml` keeps `data/price_history/` current incrementally (one more day each run); the
indicator sweep and the deep multi-year backfill are run manually via the `price_history.yml`
workflow since they're one-off/occasional, not part of the daily refresh.

## Option chain
`pipeline/build.py` now also writes a strike-wise CE/PE chain (near 3 expiries, from the same day's NSE F&O file) to `site/data/optionchain/<SYM>.json`. It shows up automatically as an "Option chain" section on each stock's page — OI, OI change and close price per strike, call and put side by side, with the strike nearest the current price highlighted. This is a daily EOD snapshot (same schedule as the rest of the pipeline), not live.

## Live data (optional, needs an Angel One SmartAPI key)

The daily pipeline above only updates after NSE publishes its end-of-day files (evening IST). If you also want the site to move *during* market hours, there's a second, separate layer using your own Angel One SmartAPI key:

```
NSE/StockEdge/TV (as above) ──► daily.yml (evening) ──► EOD pipeline (unchanged)

Angel One SmartAPI ──► pipeline/fetch_live.py ─────────► site/data/live.json          (public: just prices)
                   └──► pipeline/fetch_positions.py ───► site/data/positions.enc.json (your positions — encrypted)
                                   │
                   .github/workflows/live.yml runs both every ~15 min during market hours
```

### Setup
1. Get a SmartAPI key: create a free app at [smartapi.angelone.in](https://smartapi.angelone.in) (needs an existing Angel One trading account), note your **API key** and **client code**, and turn on "External TOTP" in your Angel One security settings to get a **TOTP secret** (the seed, not a 6-digit code) and your **MPIN**.
2. Add four repo secrets (Settings → Secrets and variables → Actions): `SMARTAPI_KEY`, `SMARTAPI_CLIENT_CODE`, `SMARTAPI_MPIN`, `SMARTAPI_TOTP_SECRET`. This alone turns on **live prices** — a small live badge appears next to each stock's price on its page.
3. For **your own positions/orders/holdings** too: this repo is public, so plaintext positions can't go in `site/data/` directly — anyone could read them. Instead `fetch_positions.py` encrypts them (AES-256-GCM, passphrase-derived key) before writing, and the site only decrypts them in your browser, after you type the passphrase in on the "🔒 My Positions" page — the passphrase is never sent anywhere, and the decrypted data is never saved (reload the page and you'll need to re-enter it). To turn this on, invent a strong, new passphrase (not your Angel One MPIN/password) and add it as a 5th secret: `POSITIONS_PASSPHRASE`. **If you forget this passphrase there is no recovery** — generate a new one and let the next workflow run re-encrypt with it.
4. Run the "Live intraday quotes" workflow once manually (Actions tab → Run workflow) to test, instead of waiting for the next 15-minute mark.

### Limits
- This is a periodic refresh (~15 min), not tick-by-tick streaming. SmartAPI's quote endpoint only allows ~10 requests/second, which a free scheduled job fits comfortably; true live ticking would need an always-on process (e.g. a small always-free cloud VM running the SmartAPI WebSocket client), which free schedulers like GitHub Actions can't do since they don't hold connections open between runs.
- The encrypted positions file is still *visible* in the public repo (as unreadable ciphertext) — if that's ever not acceptable, the real fix is GitHub Pro + an organization-owned repo with private Pages publishing, not a workaround here.
