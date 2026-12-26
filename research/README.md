# NSE equity desk

Review an offline HTML report in 15 minutes. F&O Pages, its three workflows and existing indicator studies are independent. No broker session or order entry. The source can be public. Keep reports, market history and financial records private.

## Try it now

From the repository root on Python 3.12 or newer, with Node for syntax checking:

```sh
python -m pip install -r research/requirements.txt
python -m unittest discover -s research
node --check research/app.js
python research/archive.py ../historical-review.html
```

Open the new file in a browser. The offline replay uses existing F&O daily summaries, a smaller universe without financials. Use a new filename each time. For the actual EQ scan run `python research/run.py ../private-research` with a private folder outside the checkout, or use Actions below. Without an authorized broad feed, the job reads the last 150 existing repository sessions for the F&O subset. It makes no new exchange website requests. Live scans require permission to retrieve and store the inputs. The [NSE usage policy](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/NSE_DataUsageandSharingPolicy.pdf) and each vendor's terms apply. An accessible URL alone doesn't grant reuse rights.

## One-time hosted setup

1. Review the feature branch. Only the default branch runs scheduled scans. After a maintainer merges, enable Actions in the source repository. Keep the existing Pages configuration.
2. Create a **private** repository under your account, for example `equity-vault`. Initialize it with a README on its default branch. Restrict membership and keep Pages off. The repository name appears in public workflow logs. Use this storage only if your license permits private cloud processing and versioned storage, including backups.
3. Create a fine-grained GitHub personal access token scoped only to that private repository, Contents read/write and Metadata read. Allow the bot to push to its default branch. In the **source** repository go to Settings → Secrets and variables → Actions. Add repository secret `RESEARCH_TOKEN` and repository variable `RESEARCH_STORE` with value `owner/equity-vault`. Rotate the token before expiration. No token belongs in source, input files, issues or logs.
4. Optional secrets are below. No subscription is needed for the code or archive replay. Review any workflow changes before merging. Users with write access to the source can change code that handles secrets.
5. Actions → Equity research → Run workflow on the default branch. With REPORT_BASE the first run seeks 150 sessions, two reports per session. It may take several runs if throttled. Completed daily files survive normal failures. A missing store variable skips the scan. A public destination fails the visibility checks. PR tests get no vault access.
6. In the private repository open `desk/report.html`, use Download raw file and open locally. Bookmark that private GitHub file. No manual input exports. The public Pages site never loads it. The standalone report has an F&O link. Avoid uploading the report to a public HTML preview service.
7. Weekday jobs run at 19:45 and 22:45 IST, subject to Actions delays. Enable GitHub Actions failure notifications for the scheduling account. Inspect both test and scan jobs. PR tests are offline. A skipped scan or failed run does not refresh the last good report. Check the report date before use. A hard timeout may prevent checkpointing. Monitor storage growth and GitHub scheduling, including inactivity suspension on public repositories.

## Data and recovery

- [NSE reports](https://www.nseindia.com/all-reports) supply the full delivery report and closing index file. Only traded EQ rows with valid OHLC, prior close and volume enter the panel. This is a series filter, not a security master. It can include funds and omit other series, suspended shares and recent IPOs. The validator checks dates, duplicates, OHLC, delivery range, Nifty and a 1,000-row floor. Nifty 50 is a price index.
- Set both `REPORT_BASE` and `REPORT_TOKEN` for broad EQ coverage via an authorized HTTPS feed. [NSE restricts scripted website downloads](https://archives.nseindia.com/content/circulars/WEB45032.pdf). This workflow does not scrape exchange websites or change how the legacy F&O jobs operate. Bearer GET under that base must return NSE-format CSV at `/products/content/sec_bhavdata_full_DDMMYYYY.csv` and `/content/indices/ind_close_all_DDMMYYYY.csv`. No redirects. See test_reports for headers. Keep API keys out of URLs. The same base also accepts optional `/api/holidays-master?type=trading` (JSON CM array of tradingDate in DD-Mon-YYYY), `/api/corporates-corporateActions?index=equities` (JSON array of symbol, exDate, subject), and `/IndexConstituent/ind_nifty500list.csv` (Symbol and Industry). Missing metadata is reported. When REPORT_BASE is unset the F&O archive must be at most four calendar days old.
- Current Nifty 500 industry membership plus repository mappings give partial coverage. Groups with fewer than three eligible names have no median. The corporate action calendar is informational. Exchange JSON and CSV availability can change. No automatic split, dividend, merger or rights adjustment. Prior close resets above 2.5% and close moves over 25% quarantine a symbol within the 41-session window. Smaller events can still distort signals.
- The CM holiday calendar skips confirmed dates. Weekends, including special sessions, are excluded. The download client retries transient failures twice. An unknown missing latest weekday or four consecutive failures stops the build. Earlier gaps are retried and flagged, not silently declared holidays. Historical holiday calendars may be incomplete. Gaps compress the time axis. Poor coverage and failed configured financial refreshes produce a report and a failed job. Optional metadata warnings appear in the report. A report older than 90 hours shows a stale label. Check Actions for failures even before that threshold.
- Confirm provider access, calendar and secret expiry, then rerun. Daily gzip snapshots are immutable. Same-session reruns preserve the first recorded scores. To repair a bad historical snapshot, back up the private store, remove the affected daily cache file and restore state.gz from before the affected session in the private store, then rerun. Automatic replay only reaches the last 110 scored sessions. Avoid overwriting older weekly records. Git history retains previous versions.

## BSE comparison

The optional NSE vs BSE tab compares end-of-day closing prices and BSE's share of combined traded quantity for dual listings. It never changes NSE scores or adds BSE-only stocks. Today's candidates come first. A difference of at least 1% is highlighted for manual review, not treated as executable arbitrage.

Use an authorized delivery service. [BSE Market Data](https://marketdata.bseindia.com/) describes equity and corporate products. Confirm access and usage rights before purchasing anything. No direct vendor entitlement or specific API layout is assumed. Set GitHub secrets EXCHANGE_BASE and EXCHANGE_TOKEN to an HTTPS adapter that accepts Bearer GET for both files under the base path:

- `BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip`
- `BhavCopy_BSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip`

Each response contains one UDiFF CSV or its plain bytes. Required fields are TradDt (ISO), Src (NSE or BSE), ISIN, TckrSymb, SctySrs, ClsPric and TtlTradgVol. See research/smoke.py for fictional rows. Only unique same-day ISIN matches with positive volume, NSE EQ series and a corroborating NSE panel close are displayed. A configured comparison failure leaves the NSE report usable and marks the job degraded. No credentials means no BSE rows. Tests use synthetic pairs. Live BSE access has not been verified.

## Optional financial adapter

[TradingView](https://www.tradingview.com/support/solutions/43000474413-i-need-access-to-your-api-in-order-to-get-data-or-indicator-values/) does not offer a general indicator/data API through the chart subscription. Use chart links for review. [StockEdge prohibits automated use and scraping](https://stockedge.com/terms), including via a logged-in session. Confirm permitted use with the provider under its [terms](https://stockedge.com/terms). No session scraping, passwords or daily exports.

For investment scores and earnings setups, connect an authorized normalized feed. A vendor or your own adapter must supply actual filing dates, historical vintages, and consistently defined trailing metrics. Buy coverage only if you cannot obtain these inputs under existing rights. For stronger validation also seek delisting proceeds, historical industry membership and action-adjusted OHLC with adjustment dates. Those require additional modeling beyond this adapter.

Set Actions secrets `FUND_URL` and `FUND_TOKEN`. The scanner performs one HTTPS GET with Authorization Bearer and expects a complete JSON array, not a delta. Return at least three quarterly periods per issuer, ideally five or more plus history for the replay window. Retain originals and separately dated revisions. Example fictional row:

```json
{"symbol":"EXAMPLE","sector":"Industrials","kind":"industrial","period":"2026-06-30","published":"2026-08-07","roce":18,"revenue_growth":12,"eps_growth":17,"cfo_profit":0.96,"net_debt_ebitda":1.1,"pe":23,"pledge":0,"dilution":1,"governance":false}
```

Use ISO dates, numeric values, percentage points for annualized returns on capital, YoY growth, pledged promoter stake and YoY share count dilution. Use multiples for conversion, leverage and valuation. Governance is a provider-reviewed adverse flag. Use the multiple observable at publication, never today's valuation on historical rows. For `bank` or `nbfc` replace roce, cfo_profit, net_debt_ebitda and pe with roe, capital_ratio, gnpa (all percentages) and pb (multiple). Use lender income growth for revenue_growth. Unsupported financial businesses such as insurers need separate models and should be omitted. Missing values must be null, not zero.

Records become eligible the day **after** publication. The latest known version for each period wins. Periods older than 190 days at the latest observation, nonpositive multiples, missing inputs and unsupported kinds are excluded. Rank within sector and kind using equal-weight midrank percentiles of the recent return-on-capital floor, revenue and EPS growth, EPS acceleration, inverse valuation, historical median/current multiple, negative pledge and dilution, and conversion and negative leverage or capital and negative GNPA. Adverse governance and cohorts below three receive no rank. Scores ≥65 enter persistent research. Subsequent declines are marked Review and unavailable names Stale. A short history or thin cohort can produce unstable rankings.

## Daily review

1. Check Health, dates, alerts, breadth and the industry table. Regime is advancing above 55% positive 20-session returns with positive Nifty, defensive below 45% with negative Nifty, otherwise mixed.
2. Review the top three Today rows. Expand points, check Actions and follow chart links. Today's high plus ₹0.01 and two simple ATR14 below that are research references, not valid tick or execution guarantees.
3. Check New this week by status. Each Monday starts a book. The first qualifying snapshot fixes reasons and levels. Later sessions append scores even after disqualification. Missing bars/history are marked Missing. A low touching the original stop takes precedence over a high touching the trigger. Both events are terminal for setup tracking. Improving means a higher score since the previous session. Unresolved entries expire at rollover. The lookback selector preserves past books.
4. Review persistent research separately. Confirm financial disclosures before drawing conclusions.

## Hypotheses and replay

Industry-relative momentum is motivated by [Moskowitz and Grinblatt](https://afajof.org/issue/volume-54-issue-4/). All thresholds here are exploratory. Independent setup tags may overlap. A breakout closes above the prior 20-session high. A contraction has five-day average true range below 65% of the previous 15 near the prior high. A pullback reclaims a rising 20-day mean and improves on yesterday. Rotation requires an industry median over Nifty by three points and a leader above its mean. Earnings requires ranked EPS growth above 15% with over five points of acceleration and price above its mean.

Qualification needs a tag, ₹5 crore prior median daily close × volume, positive risk up to 10%, and 60/100. Points use clipped linear scales for 20-day excess return vs Nifty (0–35), excess vs industry (0–20), volume relative to prior median (0–20), delivery percentage-point change vs prior median (0–15) and close position (0–10). Missing industry or delivery earns zero. Relative factors are correlated. Thresholds and weights have not been optimized or validated.

Each five-session block ranks at close using only preceding and current bars. Up to five equal 20% slots per setup enter on a next-session trigger at the worse of open and trigger. Unfilled slots stay cash. Charge 20 bp each side (illustrative 10 bp friction plus 10 bp slippage), gap through stops at open, assume a stop after entry on ambiguous candles, exit at fifth close. Missing or discontinuous bars after entry write off that slot. This conservative stress rule is not a measured delisting return. No taxes by instrument, capacity model, dividends or intraday path reconstruction. Turnover is summed gross traded notional divided by block-start capital. Drawdown uses daily marks, expectancy is mean net trade return, and win rate counts positive closed trades.

After four training blocks choose the highest summed prior block return with at least three completed trades, otherwise cash. Refit every block. Compare matching close-to-close Nifty periods. The walk-forward row is exploratory out-of-sample selection, not independent validation. Historical reported membership helps with survivorship but missing listings, current sector labels, coverage changes, missing exits and corporate actions limit inference. Do not tune on the displayed test and call it validated.

Archive replay at c04868a through 2026-12-24 used 296 F&O sessions, 47 forward blocks and 96 trades. Net return −11.17%, Nifty −2.30%, maximum drawdown −13.65%, win rate 40.6%, expectancy −0.60%, turnover 38.29×. This subset underperformed and provides no evidence of profitability.
