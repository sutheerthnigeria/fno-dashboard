# Weekly equity discovery

The daily workflow scans NSE cash-market EQ bhavcopies after the existing F&O build.
It initializes approximately 400 calendar days of daily closes and volumes on the first
run, then fetches the most recent 10 calendar days to recover missed runs. The initial
run can take several minutes and is subject to NSE network access. Data is cached in
data/equity_discovery/ and published candidates in site/data/weekly.json.

## Rules

All candidates require average 20-session close times volume of at least ₹1 crore
(a liquidity proxy). Each rule is independently recorded.

- Near 52W high + volume + relative strength: within 3% of the trailing 252-session
  closing high, volume at least 1.5 times the prior 20-session average, and positive
  21-session return relative to Nifty 50.
- Trend continuation: above 50- and 200-session averages, relative return above
  2 percentage points and RSI between 50 and 70.
- Pullback watch: above 200-session average, RSI 40–50 and positive relative return.
- Long-term price strength: above the 200-session average and within 20% of the
  trailing closing high. If 3-year CAGR is available it must be at least 12%.

RSI uses simple rolling 14-session gains and losses. Prices are bhavcopy closes;
corporate actions can distort returns and indicators. Verify adjusted charts before
using any signal. Relative strength needs an aligned Nifty history from market.json.
Missing metrics do not pass rules that require them. Long-term results are technical
research leads and require financial, valuation and governance analysis.

## Weekly behavior

Weeks start Monday using the NSE trading date. A symbol is retained after its first
signal even if it stops qualifying. First and last signal dates and daily reasons
are preserved. Reruns do not duplicate dates. Twelve weeks are retained. Review
statuses are stored locally in the browser per week and category.

## Run locally

    python pipeline/equity_discovery.py --bootstrap
    python -m unittest discover -s tests -p "test_weekly_discovery.py"

For optional three-year CAGR coverage, run with --backfill-days 1200. This downloads
many more archives and may take a long time. It does not reconstruct past signals.
The dashboard is a research aid, with no orders or automated execution. Non-F&O
symbols may lack sector metadata and do not have existing F&O detail pages.


## Optional financial data

Populate data/discovery_fundamentals.csv with verified company data and its
availability date (YYYY-MM-DD). Use consolidated figures consistently where
available. Debt/equity is a ratio, ROCE and revenue CAGR are percentages, and PE
is a multiple. Rows older than 180 days or dated in the future are excluded.
The financial quality screen requires ROCE >= 15%, debt/equity between 0 and 1,
3Y revenue CAGR >= 10%, and positive PE. It does not establish fair value.
These thresholds are starting assumptions and should be tested. Sector-specific
analysis is essential, especially for financial companies. No financial data is
included by default. Record data availability dates to avoid look-ahead bias.
